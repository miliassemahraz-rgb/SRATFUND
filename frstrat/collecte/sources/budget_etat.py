"""Budget de l'État par mission, programme et action : LFI 2015 à 2026 et PLF 2016 à 2027 (jeux ouverts, Licence Ouverte).

Sources (toutes publiées par les ministères économiques et financiers ; accès par les exports et pièces jointes documentés de
data.economie.gouv.fr, listés comme ressources sur data.gouv.fr ; décision « téléchargement ciblé » de `SOURCES.md`) :

- `csv_hist` et `json_hist` (HF-103, approuvée) : LFI 2015 à 2020 et PLF 2016 à 2020, budget général, formats variés décrits colonne
  par colonne dans `settings.yaml` (voir `parse_hist`) ;
- `csv_lfi` : LFI 2021 et 2022 (CSV `crédits AE/CP`, une ligne par action × sous-action × catégorie) ; porte aussi le PLF de
  l'année (colonnes `PLF`), d'où deux étapes par jeu ;
- `ods_lfi_amd` : LFI 2023 (PLF + amendements) ; LFI = PLF + amendements, T2 et hors T2 ;
- `ods_plf` : PLF 2024 et PLF 2025 (AE et CP par action) ;
- `ods_budget_vert` : « budget vert » des PLF 2024, 2025 et 2026 : CP seulement (pas d'AE), lignes « Crédits budgétaires », avec la LFI
  de l'année précédente (LFI 2023, 2024, 2025) et le PLF de l'année (PLF 2024, 2025, 2026). C'est le seul accès ouvert aux crédits
  votés 2024 et 2025 et au PLF 2026 ; son périmètre (lignes classées par le budget vert) est plus étroit que celui des jeux complets ;
- `ods_operateurs` : « PAP Opérateurs - Subventions LFI N-1 et PLF N » du PLF 2027 : subventions versées aux opérateurs par programme,
  LFI 2026 et PLF 2027, AE et CP (SCSP, dotations en fonds propres, subventions d'investissement, transferts).

Aucun jeu ouvert ne publie les crédits PAR PROGRAMME du PLF 2027 ni de la LFI 2026 (constaté le 17/12/2026, voir `SOURCES.md` § 9) :
le seul accès à ces deux exercices est le périmètre « subventions aux opérateurs ». Chaque ligne porte donc son `perimetre`
(`credits_programme`, `budget_vert`, `subventions_operateurs`) et deux lignes ne se comparent que dans un même périmètre.

Schéma normalisé : annee, etape (plf|lfi), perimetre, mission, programme_code, programme_libelle, action, action_libelle, operateur,
ae, cp (euros), jeu, source_url, licence, publie_le (date de création du jeu sur data.gouv.fr, à défaut de dernière modification).
`www.budget.gouv.fr` n'est pas utilisé (défi JavaScript Incapsula, rien n'est contourné).
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import BUDGET_ETAT_COLUMNS, SchemaError, validate

from . import _common as c

NAME = "budget_etat"
LICENCES = {"lov2": "Licence Ouverte 2.0", "fr-lo": "Licence Ouverte 1.0", "odc-odbl": "Open Database License (ODbL)",
            "notspecified": "Non spécifiée par le producteur (data.gouv.fr et data.economie.gouv.fr)"}
CLES = ["annee", "etape", "perimetre", "mission", "programme_code", "programme_libelle", "action", "action_libelle", "operateur"]
_ESPACES = re.compile(r"[\s\u00a0\u202f]")


# ---------------------------------------------------------------------------------------------------------------
# Outils

def _num(v) -> float:
    """Nombre d'un CSV français (« 533 092 043 », virgule décimale) ; vide ou illisible -> NaN."""
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
        return float("nan")
    t = _ESPACES.sub("", str(v)).replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return float("nan")


def _prog(v) -> str | None:
    """Code programme en chaîne d'entier (« 181 », jamais « 181.0 ») ; None si absent."""
    try:
        f = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else str(int(f))


def _action(prog: str, v) -> str | None:
    """Code d'action complet « 181-12 » (certains jeux ne donnent que « 12 »)."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    t = str(v).strip()
    if not t or t.lower() == "nan":
        return None
    return t if "-" in t else f"{prog}-{t.zfill(2)}"


def _txt(v) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    t = str(v).strip()
    return t or None


def _lignes(lst: list[dict]) -> pd.DataFrame:
    return pd.DataFrame(lst, columns=[*CLES, "ae", "cp"])


def _somme(d: pd.DataFrame) -> pd.DataFrame:
    """Agrège sous-actions, titres, catégories et budgets (BG, BA, CAS, CCF) au niveau action (ou opérateur)."""
    if d.empty:
        return d
    d = d.copy()
    for k in CLES:
        d[k] = d[k].astype("object").where(d[k].notna(), "")
    g = d.groupby(CLES, as_index=False, sort=False)[["ae", "cp"]].sum(min_count=1)
    for k in CLES[3:]:
        g[k] = g[k].replace("", pd.NA)
    return g


# ---------------------------------------------------------------------------------------------------------------
# Analyseurs de format (sans réseau) : chacun renvoie les lignes des étapes qu'il porte

def parse_csv_lfi(raw: bytes, annee: int) -> pd.DataFrame:
    """CSV « crédits AE/CP » des LFI 2021 et 2022 (point-virgule, cp1252, milliers séparés par des espaces)."""
    d = pd.read_csv(io.StringIO(c.decode_bytes(raw)), sep=";", dtype=str)
    col = {c.norm_col(x): x for x in d.columns}
    exig = ["mission", "programme", "libelleprogramme", "action", "libelleaction", "aet2ht2lfi", "cpt2ht2lfi",
            "aet2plf", "aeht2plf", "cpt2plf", "cpht2plf"]
    manque = [k for k in exig if k not in col]
    if d.empty or manque:
        raise SchemaError(f"Budget LFI {annee} : colonnes attendues introuvables ({manque or 'jeu vide'} ; colonnes : {list(d.columns)}).")
    n = lambda k: d[col[k]].map(_num)
    prog = d[col["programme"]].map(_prog)
    base = pd.DataFrame({"annee": annee, "perimetre": "credits_programme", "mission": d[col["mission"]].map(_txt),
                         "programme_code": prog, "programme_libelle": d[col["libelleprogramme"]].map(_txt),
                         "action": [_action(p, a) if p else None for p, a in zip(prog, d[col["action"]])],
                         "action_libelle": d[col["libelleaction"]].map(_txt), "operateur": None})
    lfi = base.assign(etape="lfi", ae=n("aet2ht2lfi"), cp=n("cpt2ht2lfi"))
    plf = base.assign(etape="plf", ae=n("aet2plf") + n("aeht2plf"), cp=n("cpt2plf") + n("cpht2plf"))
    out = pd.concat([lfi, plf], ignore_index=True).dropna(subset=["programme_code"])
    return _somme(out[[*CLES, "ae", "cp"]])


def parse_ods_lfi_amd(rows: list[dict], annee: int) -> pd.DataFrame:
    """LFI 2023 : PLF 2023 et amendements, chacun en T2 et hors T2 ; LFI = PLF + amendements."""
    d = pd.DataFrame(rows)
    y = annee
    cols = {k: f"{k}_{y}" for k in ("ae_t2_plf", "ae_hors_t2_plf", "cp_t2_plf", "cp_hors_t2_plf", "ae_t2_amendements",
                                    "ae_hors_t2_amendements", "cp_t2_amendements", "cp_hors_t2_amendements")}
    manque = [v for v in cols.values() if v not in d.columns]
    if d.empty or "programme" not in d.columns or manque:
        raise SchemaError(f"Budget LFI {annee} : champs attendus introuvables ({manque}).")
    z = lambda k: pd.to_numeric(d[cols[k]], errors="coerce")
    prog = d["programme"].map(_prog)
    base = pd.DataFrame({"annee": annee, "perimetre": "credits_programme", "mission": d["mission"].map(_txt),
                         "programme_code": prog, "programme_libelle": d["libelle_programme"].map(_txt),
                         "action": [_action(p, a) if p else None for p, a in zip(prog, d["action"])],
                         "action_libelle": d["libelle_action"].map(_txt), "operateur": None})
    plf = base.assign(etape="plf", ae=z("ae_t2_plf") + z("ae_hors_t2_plf"), cp=z("cp_t2_plf") + z("cp_hors_t2_plf"))
    lfi = base.assign(etape="lfi",
                      ae=z("ae_t2_plf") + z("ae_hors_t2_plf") + z("ae_t2_amendements") + z("ae_hors_t2_amendements"),
                      cp=z("cp_t2_plf") + z("cp_hors_t2_plf") + z("cp_t2_amendements") + z("cp_hors_t2_amendements"))
    out = pd.concat([lfi, plf], ignore_index=True).dropna(subset=["programme_code"])
    return _somme(out[[*CLES, "ae", "cp"]])


_AE = ("autorisation_engagement", "ae", "ae_plf")
_CP = ("credit_de_paiement", "cp", "cp_plf")


def parse_ods_plf(rows: list[dict], annee: int) -> pd.DataFrame:
    """PLF 2024 (`ae_plf`, `cp_plf`) et PLF 2025 (`autorisation_engagement`, `credit_de_paiement`), par action."""
    d = pd.DataFrame(rows)
    ae = next((k for k in _AE if k in d.columns), None)
    cp = next((k for k in _CP if k in d.columns), None)
    if d.empty or "programme" not in d.columns or ae is None or cp is None:
        raise SchemaError(f"Budget PLF {annee} : champs attendus introuvables (colonnes : {list(d.columns)}).")
    prog = d["programme"].map(_prog)
    mission = d["libelle_mission"] if "libelle_mission" in d.columns else d["mission"]
    out = pd.DataFrame({"annee": annee, "etape": "plf", "perimetre": "credits_programme", "mission": mission.map(_txt),
                        "programme_code": prog, "programme_libelle": d["libelle_programme"].map(_txt) if "libelle_programme" in d.columns else None,
                        "action": [_action(p, a) if p else None for p, a in zip(prog, d["action"])],
                        "action_libelle": d["libelle_action"].map(_txt) if "libelle_action" in d.columns else None,
                        "operateur": None, "ae": pd.to_numeric(d[ae], errors="coerce"), "cp": pd.to_numeric(d[cp], errors="coerce")})
    return _somme(out.dropna(subset=["programme_code"]))


def parse_ods_budget_vert(rows: list[dict]) -> pd.DataFrame:
    """Budget vert d'un PLF : CP de la LFI de l'année précédente et du PLF de l'année, lignes « Crédits budgétaires » seulement
    (les dépenses fiscales et taxes affectées ne sont pas des crédits de programme). Pas d'AE."""
    d = pd.DataFrame(rows)
    lfi = next((k for k in d.columns if re.fullmatch(r"lfi_\d{4}_cp.*", k)), None) if not d.empty else None
    plf = next((k for k in d.columns if re.fullmatch(r"plf_\d{4}_cp.*", k)), None) if not d.empty else None
    cact = next((k for k in d.columns if k.startswith("code_action")), None) if not d.empty else None
    lact = next((k for k in d.columns if k.startswith("action_si_credit")), None) if not d.empty else None
    if d.empty or lfi is None or plf is None or cact is None or "numero_programme" not in d.columns:
        raise SchemaError(f"Budget vert : champs attendus introuvables (colonnes : {list(d.columns)}).")
    d = d[d["type_depense"].astype("string").str.strip() == "Crédits budgétaires"]
    prog = d["numero_programme"].map(_prog)
    morceaux = []
    for col, etape in ((lfi, "lfi"), (plf, "plf")):
        annee = int(re.search(r"(\d{4})", col).group(1))
        morceaux.append(pd.DataFrame({
            "annee": annee, "etape": etape, "perimetre": "budget_vert", "mission": d["mission"].map(_txt),
            "programme_code": prog, "programme_libelle": d["programme"].map(_txt),
            "action": [_action(p, a) if p else None for p, a in zip(prog, d[cact])],
            "action_libelle": d[lact].map(_txt) if lact else None, "operateur": None,
            "ae": float("nan"), "cp": pd.to_numeric(d[col], errors="coerce")}))
    return _somme(pd.concat(morceaux, ignore_index=True).dropna(subset=["programme_code"]))


def parse_ods_operateurs(rows: list[dict], annee: int) -> pd.DataFrame:
    """Subventions aux opérateurs : LFI de l'année N-1 et PLF de l'année N (`lfi_n_1_*`, `plf_n_*`), par programme × opérateur."""
    d = pd.DataFrame(rows)
    lfi_ae = [k for k in d.columns if re.fullmatch(r"lfi_n_1_ae_.*", k)]
    lfi_cp = [k for k in d.columns if re.fullmatch(r"lfi_n_1_cp_.*", k)]
    plf_ae = [k for k in d.columns if re.fullmatch(r"plf_n_ae_.*", k)]
    plf_cp = [k for k in d.columns if re.fullmatch(r"plf_n_cp_.*", k)]
    if d.empty or "programme" not in d.columns or not (lfi_ae and lfi_cp and plf_ae and plf_cp):
        raise SchemaError(f"Subventions aux opérateurs {annee} : champs attendus introuvables (colonnes : {list(d.columns)}).")
    s = lambda cols: d[cols].apply(pd.to_numeric, errors="coerce").sum(axis=1, min_count=1)
    prog = d["programme"].map(_prog)
    base = pd.DataFrame({"perimetre": "subventions_operateurs", "mission": d["mission"].map(_txt), "programme_code": prog,
                         "programme_libelle": d["libelle_programme"].map(_txt), "action": None, "action_libelle": None,
                         "operateur": d["operateur"].map(_txt)})
    lfi = base.assign(annee=annee - 1, etape="lfi", ae=s(lfi_ae), cp=s(lfi_cp))
    plf = base.assign(annee=annee, etape="plf", ae=s(plf_ae), cp=s(plf_cp))
    out = pd.concat([lfi, plf], ignore_index=True).dropna(subset=["programme_code"])
    return _somme(out[[*CLES, "ae", "cp"]])



def _tableau_hist(raw: bytes, fmt: str) -> pd.DataFrame:
    """Lignes brutes d'un jeu historique : CSV point-virgule (lignes de titre éventuelles avant l'en-tête, repérée comme la
    première ligne qui nomme un programme) ou export JSON Opendatasoft. Colonnes renommées par `norm_col`."""
    if fmt == "json_hist":
        d = pd.DataFrame(json.loads(raw)).astype("object")
        d = d.where(d.notna(), None).astype(str).replace("None", "")
    else:
        lignes = c.decode_bytes(raw).splitlines()
        i = next((k for k, l in enumerate(lignes[:15]) if any(c.norm_col(x) in ("programme", "codeprogramme") for x in l.split(";"))), None)
        if i is None:
            raise SchemaError("Budget historique : en-tête introuvable (aucune colonne « Programme » dans les 15 premières lignes).")
        d = pd.read_csv(io.StringIO("\n".join(lignes[i:])), sep=";", dtype=str, keep_default_na=False)
    d.columns = [c.norm_col(x) for x in d.columns]
    return d.loc[:, [x for x in d.columns if x]]


def parse_hist(raw: bytes, jeu: dict) -> pd.DataFrame:
    """Jeux historiques (LFI et PLF 2015 à 2020) aux formats variés, décrits dans `settings.yaml` : `colonnes` (programme, action,
    et facultatifs mission, programme_libelle, action_libelle, type_budget), `etapes` (liste de {etape, annee, ae, cp} : noms de
    colonnes normalisés, une liste de noms est sommée) et `type_budget` (valeurs gardées, facultatif). Tous les titres (T2 et hors T2)
    sont comptés, comme dans les jeux 2021 et suivants ; agrégation au niveau action (ou programme si le jeu n'a pas d'action)."""
    d = _tableau_hist(raw, jeu["format"])
    col = jeu["colonnes"]
    besoin = [col["programme"]] + [x for e in jeu["etapes"] for k in ("ae", "cp") for x in ([e[k]] if isinstance(e[k], str) else e[k])]
    manque = [x for x in besoin if x not in d.columns]
    if d.empty or manque:
        raise SchemaError(f"Budget {jeu['id']} : colonnes attendues introuvables ({manque or 'jeu vide'} ; colonnes : {list(d.columns)}).")
    if jeu.get("type_budget"):
        tb = d[col["type_budget"]].map(lambda v: c.norm_col(v))
        d = d[tb.isin([c.norm_col(v) for v in jeu["type_budget"]])]
    prog = d[col["programme"]].map(_prog)
    act = d[col["action"]] if col.get("action") in d.columns else pd.Series(None, index=d.index)
    txt = lambda k: d[col[k]].map(_txt) if col.get(k) in d.columns else pd.Series(None, index=d.index, dtype="object")
    base = pd.DataFrame({"perimetre": "credits_programme", "mission": txt("mission"), "programme_code": prog,
                         "programme_libelle": txt("programme_libelle"),
                         "action": [_action(p, a) if p else None for p, a in zip(prog, act)],
                         "action_libelle": txt("action_libelle"), "operateur": None})
    # libellés donnés sur la première ligne d'un groupe seulement (CSV 2016-2018) : reportés sur toutes les lignes du même
    # programme / de la même action avant l'agrégation, sinon une même action serait coupée en deux lignes
    for k, cle in (("action_libelle", ["programme_code", "action"]), ("programme_libelle", ["programme_code"]), ("mission", ["programme_code"])):
        g = base["programme_code"].fillna("").astype(str) + ("|" + base["action"].fillna("").astype(str) if len(cle) > 1 else "")
        base[k] = base.groupby(g)[k].transform(lambda x: x.dropna().iloc[0] if x.notna().any() else None)
    somme = lambda noms: sum(d[x].map(_num).fillna(0.0) for x in ([noms] if isinstance(noms, str) else noms))
    parts = []
    for e in jeu["etapes"]:
        ae, cp = somme(e["ae"]), somme(e["cp"])
        vide = (d[[x for x in ([e["cp"]] if isinstance(e["cp"], str) else e["cp"])]].apply(lambda s: s.map(_num)).isna().all(axis=1))
        parts.append(base.assign(annee=int(e["annee"]), etape=e["etape"], ae=ae.where(~vide), cp=cp.where(~vide)))
    out = pd.concat(parts, ignore_index=True).dropna(subset=["programme_code"]).dropna(subset=["ae", "cp"], how="all")
    return _somme(out[[*CLES, "ae", "cp"]])

def parse(jeu: dict, content: bytes) -> pd.DataFrame:
    """Lignes normalisées d'un jeu de `settings.yaml` (clé `format`)."""
    f, an = jeu["format"], int(jeu["annee"])
    if f == "csv_lfi":
        return parse_csv_lfi(content, an)
    if f in ("csv_hist", "json_hist"):
        return parse_hist(content, jeu)
    rows = json.loads(content)
    if f == "ods_lfi_amd":
        return parse_ods_lfi_amd(rows, an)
    if f == "ods_plf":
        return parse_ods_plf(rows, an)
    if f == "ods_budget_vert":
        return parse_ods_budget_vert(rows)
    if f == "ods_operateurs":
        return parse_ods_operateurs(rows, an)
    raise SchemaError(f"Budget : format de jeu inconnu « {f} ».")


def _colonnes_brutes(jeu: dict, content: bytes) -> list[str]:
    if jeu["format"] in ("csv_lfi", "csv_hist"):
        return list(_tableau_hist(content, "csv_hist").columns) if jeu["format"] == "csv_hist" else c.raw_columns(content)
    return sorted({k for r in json.loads(content) for k in r})


# ---------------------------------------------------------------------------------------------------------------
# Métadonnées et finition

def licence_et_date(meta: dict | None, defaut: str) -> tuple[str, str | None]:
    """(licence, date de mise en ligne AAAA-MM-JJ) lues dans les métadonnées data.gouv.fr d'un jeu ; à défaut, la licence de la
    configuration (la source officielle déclare la Licence Ouverte 2.0) et pas de date."""
    if not meta:
        return defaut, None
    lic = LICENCES.get(str(meta.get("license") or ""), defaut if not meta.get("license") else str(meta["license"]))
    d = str(meta.get("created_at") or meta.get("last_modified") or "")[:10]
    return lic, (d if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else None)


def finir(parts: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatène les jeux, complète les libellés manquants (un jeu sans libellé hérite de celui d'un autre jeu du même
    programme/action) et valide au schéma."""
    df = pd.concat([p for p in parts if len(p)], ignore_index=True)
    for col, cle in (("programme_libelle", ["programme_code"]), ("mission", ["programme_code"]),
                     ("action_libelle", ["programme_code", "action"])):
        connu = df.dropna(subset=[col]).drop_duplicates(cle, keep="last").set_index(cle)[col]
        if len(connu):
            idx = pd.MultiIndex.from_frame(df[cle]) if len(cle) > 1 else pd.Index(df[cle[0]])
            df[col] = df[col].where(df[col].notna(), pd.Series(connu.reindex(idx).to_numpy(), index=df.index))
    df["publie_le"] = pd.to_datetime(df["publie_le"], errors="coerce")
    return validate(df, BUDGET_ETAT_COLUMNS, "budget_etat").sort_values(
        ["annee", "etape", "perimetre", "programme_code", "action", "operateur"], na_position="last").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    parts = []
    for jeu in cfg["jeux"]:
        url = jeu["url"]
        f = fetch(url, save_to=Path(raw_dir) / f"budget_etat_{jeu['id']}.{'csv' if jeu['format'] in ('csv_lfi', 'csv_hist') else 'json'}")
        run.input(f"{NAME}:{jeu['id']}", url=url, sha256=f.sha256, fetched_at=f.fetched_at, bytes=len(f.content),
                  colonnes=_colonnes_brutes(jeu, f.content))
        meta = None
        if jeu.get("datagouv"):           # métadonnées officielles du jeu : licence et date de mise en ligne (échec non bloquant)
            try:
                m = fetch(f"{cfg['datagouv']}/{jeu['datagouv']}/")
                meta = json.loads(m.content)
            except Exception as e:
                run.warn(f"{NAME}:{jeu['id']} : métadonnées data.gouv.fr indisponibles ({type(e).__name__}).")
        lic, pub = licence_et_date(meta, cfg["licence"])
        d = parse(jeu, f.content)
        d["jeu"], d["source_url"], d["licence"], d["publie_le"] = jeu["id"], url, lic, pub
        parts.append(d)
    veille_lfi_suivante(run, cfg)
    df = finir(parts)
    run.count(f"{NAME}.lignes", len(df))
    return df


def veille_lfi_suivante(run: Run, cfg: dict) -> None:
    """Une requête : la LFI de l'année du PLF est-elle publiée en données ouvertes ? (jeu au titre « loi de finances initiale
    pour <année> »). Information du journal d'exécution seulement ; un nouveau jeu se déclare à la main dans `settings.yaml`."""
    an = int(cfg["annee_plf"]) if cfg.get("annee_plf") else None
    if not an:
        return
    try:
        r = fetch(f"{cfg['datagouv']}/", params={"q": f"loi de finances initiale {an}", "organization": cfg.get("organisation"),
                                                   "page_size": 20})
        titres = [x.get("title", "") for x in json.loads(r.content).get("data", [])]
    except Exception as e:
        run.warn(f"{NAME} : veille LFI {an} indisponible ({type(e).__name__}).")
        return
    trouves = [t for t in titres if re.search(rf"\b(lfi|loi de finances initiale)\b.*\b{an}\b", t, re.I)
               and not re.search(r"\bplf\b|projet", t, re.I)]
    run.count(f"{NAME}.jeux_lfi_{an}_publies", len(trouves))
    if trouves:
        run.warn(f"{NAME} : un jeu de la LFI {an} semble publié ({trouves[0]}) : à déclarer dans `settings.yaml`.")
