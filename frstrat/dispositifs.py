"""Référentiel des dispositifs : rattachement des aides à un dispositif et rapport de revue.

`config/fr/dispositifs.yaml` liste les dispositifs et leurs règles de rattachement (expressions régulières
insensibles à la casse sur une colonne de la table des aides, pour une source donnée). La première règle qui
correspond l'emporte (ordre des entrées du fichier, puis ordre des règles). Une aide sans règle est rattachée à
`autre:<source>`.

Dispositifs régionaux (`subv_regions`) : ils ne sont pas listés dans le référentiel. `assign` rattache une subvention
dont `dispositif_libelle` est renseigné à `reg<code région>:<slug du libellé>` quand ce libellé porte au moins
`min_aides_dispositif` aides (réglage de `collecte.sources.subv_regions`) ; sinon à `autre:subv_regions`, comme toute
source sans dispositif net. `etendre(refs, aides)` ajoute au référentiel une entrée par dispositif régional observé
(famille `autre`, opérateur « Région <nom> », `region_code`), pour les panneaux, les éditions déduites et les libellés.

Commande : `python -m frstrat.dispositifs [--version V] [--out CHEMIN]` écrit `results/fr/REVUE_DISPOSITIFS.md`
(à faire valider par le commanditaire). Le rapport ne contient que des agrégats et des noms de programme :
aucun SIREN, aucun nom de bénéficiaire.
"""
from __future__ import annotations

import argparse
import re
import unicodedata
import warnings
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from frstrat.config import CONFIG, RESULTS, YEARS, settings

FAMILLES = ("innovation", "industrie_decarbonation", "energie", "numerique", "recherche", "territoires",
            "export", "emploi_formation", "autre")
CHEMIN = CONFIG / "dispositifs.yaml"
_CLES = ("id", "nom", "famille", "operateur", "programmes_lfi", "regles", "debut", "fin")
_SIREN = re.compile(r"\b\d{9}\b")


def load(chemin: Path | None = None) -> list[dict]:
    """Lit et valide le référentiel (famille connue, id unique, expressions régulières valides)."""
    p = Path(chemin) if chemin is not None else CHEMIN
    with open(p, encoding="utf-8") as f:
        refs = yaml.safe_load(f) or []
    vus: set[str] = set()
    for r in refs:
        manque = [k for k in _CLES if k not in r]
        if manque:
            raise ValueError(f"Dispositif « {r.get('id', '?')} » : clé(s) absente(s) : {', '.join(manque)}.")
        if r["famille"] not in FAMILLES:
            raise ValueError(f"Dispositif « {r['id']} » : famille inconnue « {r['famille']} » "
                             f"(attendu : {', '.join(FAMILLES)}).")
        if r["id"] in vus:
            raise ValueError(f"Identifiant de dispositif en doublon : « {r['id']} ».")
        vus.add(r["id"])
        for g in r["regles"]:
            try:
                re.compile(g["motif"], re.IGNORECASE)
            except re.error as e:
                raise ValueError(f"Dispositif « {r['id']} » : expression régulière invalide "
                                 f"« {g['motif']} » ({e}).") from e
    return refs


SOURCE_REGIONALE = "subv_regions"
SOURCE_H2020 = "cordis_h2020"
SOURCE_ANNEXE = "annexe_jaune"
SOURCE_UE = "fonds_ue_regions"
# HF-107 : famille par fonds (FEDER, développement régional : territoires ; FTJ : transition de l'industrie ; FSE et IEJ : emploi)
FAMILLE_UE = {"FEDER": "territoires", "REACT-EU": "territoires", "FTJ": "industrie_decarbonation", "FSE": "emploi_formation",
              "IEJ": "emploi_formation"}
CORRESPONDANCE_H2020 = CONFIG / "h2020_correspondance.yaml"
_SLUG_MAX = 60


def charger_correspondance_h2020(chemin: Path | None = None) -> list[dict]:
    """Table de correspondance Horizon 2020 -> Horizon Europe (`config/fr/h2020_correspondance.yaml`, HF-91). Chaque ligne a
    un statut (`proposee` ou `approuvee`) : seules les lignes approuvées rattachent une forme H2020 à un dispositif
    d'Horizon Europe. `ValueError` si une ligne est incomplète ou sans justification."""
    p = Path(chemin) if chemin is not None else CORRESPONDANCE_H2020
    with open(p, encoding="utf-8") as f:
        tab = yaml.safe_load(f) or []
    vus: set[str] = set()
    for e in tab:
        manque = [k for k in ("h2020", "statut", "correspondance", "famille", "justification") if e.get(k) in (None, "")]
        if manque or "cible" not in e:
            raise ValueError(f"Correspondance H2020 « {e.get('h2020', '?')} » : champ(s) manquant(s) {manque or ['cible']}.")
        if e["statut"] not in ("proposee", "approuvee") or e["famille"] not in FAMILLES:
            raise ValueError(f"Correspondance H2020 « {e['h2020']} » : statut ou famille invalide.")
        if e["h2020"] in vus:
            raise ValueError(f"Correspondance H2020 en doublon : « {e['h2020']} ».")
        vus.add(e["h2020"])
    return tab


def _slug(libelle) -> str:
    t = unicodedata.normalize("NFKD", str(libelle)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:_SLUG_MAX].strip("-")


def _regions() -> tuple[dict[str, str], int]:
    """({« Région Normandie »: « 28 », ...}, `min_aides_dispositif`) d'après la configuration de la source."""
    cfg = (settings().get("collecte", {}).get("sources", {}) or {}).get(SOURCE_REGIONALE) or {}
    return {j["nom"]: str(j["code"]) for j in cfg.get("jeux", [])}, int(cfg.get("min_aides_dispositif", 20))


def _ids_regionaux(out: pd.DataFrame) -> pd.Series:
    """`reg<code>:<slug>` pour les subventions régionales à libellé fréquent ; NA ailleurs."""
    res = pd.Series(pd.NA, index=out.index, dtype="string")
    if "dispositif_libelle" not in out.columns or "dispositif_source" not in out.columns:
        return res
    codes, minimum = _regions()
    est = (out["source"].astype("string") == SOURCE_REGIONALE) & out["dispositif_libelle"].notna()
    code = out["dispositif_source"].astype("string").map(codes)
    slug = out["dispositif_libelle"].map(lambda x: _slug(x) if pd.notna(x) else "")
    ident = "reg" + code + ":" + slug
    ok = est & code.notna() & (slug != "")
    ident = ident.where(ok)
    n = ident.groupby(ident).transform("size")
    return ident.where(ok & (n >= minimum))


def _min_annexe() -> int:
    cfg = (settings().get("collecte", {}).get("sources", {}) or {}).get(SOURCE_ANNEXE) or {}
    return int(cfg.get("min_aides_dispositif", 20))


def _ids_annexe(out: pd.DataFrame) -> pd.Series:
    """`annexe:programme-<NNN>` : un dispositif par programme budgétaire (LOLF) de l'annexe jaune, quand le programme porte au
    moins `min_aides_dispositif` aides ; NA ailleurs (le reste va dans `autre:annexe_jaune`, HF-96)."""
    res = pd.Series(pd.NA, index=out.index, dtype="string")
    if "dispositif_libelle" not in out.columns:
        return res
    est = (out["source"].astype("string") == SOURCE_ANNEXE) & out["dispositif_libelle"].notna()
    slug = out["dispositif_libelle"].map(lambda x: _slug(x) if pd.notna(x) else "")
    ident = ("annexe:" + slug).where(est & (slug != ""))
    n = ident.groupby(ident).transform("size")
    return ident.where(n >= _min_annexe())


def _ids_ue(out: pd.DataFrame) -> pd.Series:
    """`ue:<fonds>:<code région>` pour les opérations des listes de fonds européens (HF-107) ; NA ailleurs."""
    res = pd.Series(pd.NA, index=out.index, dtype="string")
    if "dispositif_libelle" not in out.columns or "region_code" not in out.columns:
        return res
    code = out["region_code"].astype("string")
    est = (out["source"].astype("string") == SOURCE_UE) & out["dispositif_libelle"].notna() & code.notna()
    slug = out["dispositif_libelle"].map(lambda x: _slug(x) if pd.notna(x) else "")
    return ("ue:" + slug + ":" + code).where(est & (slug != ""))


def _etendre_ue(refs: list[dict], aides: pd.DataFrame) -> list[dict]:
    a = aides[aides["dispositif_id"].astype("string").str.match(r"^ue:", na=False)]
    if a.empty:
        return refs
    cfg = (settings().get("collecte", {}).get("sources", {}) or {}).get(SOURCE_UE) or {}
    noms = {str(j["code"]): j["nom"] for j in cfg.get("jeux", [])}
    connus = {r["id"] for r in refs}
    nouveaux = []
    for did, g in a.groupby("dispositif_id", sort=True):
        if did in connus:
            continue
        code = str(did).rsplit(":", 1)[1]
        lib = g["dispositif_libelle"].dropna().astype(str)
        fonds = lib.value_counts().index[0] if len(lib) else str(did).split(":")[1].upper()
        region = noms.get(code, "Région")
        nouveaux.append({"id": str(did), "nom": f"Fonds européens {fonds} - {region}", "famille": FAMILLE_UE.get(fonds, "autre"),
                         "operateur": region, "region_code": code, "programmes_lfi": [], "regles": [], "debut": None, "fin": None})
    return refs + nouveaux


def _ids_h2020(out: pd.DataFrame, correspondance: list[dict] | None) -> pd.Series:
    """`h2020:<slug de la forme de financement>` pour les aides CORDIS Horizon 2020 ; la `cible` d'Horizon Europe quand la
    correspondance de la forme est APPROUVÉE (une correspondance « proposée » ne change rien). NA ailleurs."""
    res = pd.Series(pd.NA, index=out.index, dtype="string")
    if "dispositif_source" not in out.columns:
        return res
    est = (out["source"].astype("string") == SOURCE_H2020) & out["dispositif_source"].notna()
    forme = out["dispositif_source"].astype("string")
    ident = ("h2020:" + forme.map(lambda x: _slug(x) if pd.notna(x) else "")).where(est)
    ident = ident.where(ident != "h2020:")
    approuvees = {e["h2020"]: e["cible"] for e in (correspondance or []) if e["statut"] == "approuvee" and e.get("cible")}
    if approuvees:
        cible = forme.map(approuvees)
        ident = cible.where(est & cible.notna(), ident)
    return ident


def etendre(refs: list[dict], aides: pd.DataFrame, correspondance_h2020: list[dict] | None = None) -> list[dict]:
    """`refs` + une entrée par dispositif régional (`reg<code>:<slug>`), par fonds européen et région (`ue:<fonds>:<code>`, HF-107) et par forme de financement Horizon 2020
    (`h2020:<slug>`) présents dans `aides` (porteuse de `dispositif_id`)."""
    if "dispositif_id" not in aides.columns or "dispositif_libelle" not in aides.columns:
        return refs
    refs = _etendre_h2020(refs, aides, correspondance_h2020)
    refs = _etendre_annexe(refs, aides)
    refs = _etendre_ue(refs, aides)
    a = aides[aides["dispositif_id"].astype("string").str.match(r"^reg\d+:", na=False)]
    connus = {r["id"] for r in refs}
    nouveaux = []
    codes = {v: k for k, v in _regions()[0].items()}
    for did, g in a.groupby("dispositif_id", sort=True):
        if did in connus:
            continue
        lib = g["dispositif_libelle"].dropna().astype(str)
        nom = lib.value_counts().index[0] if len(lib) else did
        code = str(did)[3:].split(":", 1)[0]
        nouveaux.append({"id": str(did), "nom": nom, "famille": "autre", "operateur": codes.get(code, "Région"),
                         "region_code": code, "programmes_lfi": [], "regles": [], "debut": None, "fin": None})
    return refs + nouveaux


def _etendre_annexe(refs: list[dict], aides: pd.DataFrame) -> list[dict]:
    a = aides[aides["dispositif_id"].astype("string").str.match(r"^annexe:", na=False)]
    connus = {r["id"] for r in refs}
    nouveaux = []
    for did, g in a.groupby("dispositif_id", sort=True):
        if did in connus:
            continue
        lib = g["dispositif_libelle"].dropna().astype(str)
        prog = (lib.value_counts().index[0] if len(lib) else str(did)[8:]).replace("Programme ", "programme ")
        nouveaux.append({"id": str(did), "nom": f"Annexe jaune - {prog}", "famille": "autre", "operateur": "État (annexe jaune associations)",
                         "programmes_lfi": [], "regles": [], "debut": None, "fin": None})
    return refs + nouveaux


def _etendre_h2020(refs: list[dict], aides: pd.DataFrame, correspondance: list[dict] | None) -> list[dict]:
    a = aides[aides["dispositif_id"].astype("string").str.match(r"^h2020:", na=False)]
    if a.empty:
        return refs
    famille = {e["h2020"]: e["famille"] for e in (correspondance if correspondance is not None else _corr_defaut())}
    connus = {r["id"] for r in refs}
    nouveaux = []
    for did, g in a.groupby("dispositif_id", sort=True):
        if did in connus:
            continue
        forme = g["dispositif_source"].dropna().astype(str)
        forme = forme.value_counts().index[0] if len(forme) else str(did)[6:]
        nouveaux.append({"id": str(did), "nom": f"Horizon 2020 - {forme}", "famille": famille.get(forme, "recherche"),
                         "operateur": "Commission européenne (CORDIS)", "programmes_lfi": [], "regles": [],
                         "debut": None, "fin": 2022})
    return refs + nouveaux


def _corr_defaut() -> list[dict]:
    try:
        return charger_correspondance_h2020()
    except OSError:
        return []


def assign(aides: pd.DataFrame, refs: list[dict], correspondance_h2020: list[dict] | None = None) -> pd.DataFrame:
    """Renvoie une copie de `aides` avec `dispositif_id` (première règle qui correspond, sinon `autre:<source>`).
    Les aides `cordis_h2020` vont au dispositif distinct `h2020:<forme>` (HF-91), sauf correspondance approuvée."""
    out = aides.copy()
    src = out["source"].astype("string")
    ident = pd.Series(pd.NA, index=out.index, dtype="string")
    libre = pd.Series(True, index=out.index)
    for r in refs:
        for g in r["regles"]:
            if g["champ"] not in out.columns:
                continue
            col = out[g["champ"]].astype("string")
            with warnings.catch_warnings():       # groupes de capture sans effet ici
                warnings.simplefilter("ignore", UserWarning)
                trouve = col.str.contains(g["motif"], case=False, regex=True).fillna(False)
            ok = libre & (src == g["source"]) & trouve
            ident[ok] = r["id"]
            libre &= ~ok
    ident = ident.where(ident.notna(), _ids_regionaux(out))
    if (src == SOURCE_ANNEXE).any():
        ident = ident.where(ident.notna(), _ids_annexe(out))
    if (src == SOURCE_UE).any():
        ident = ident.where(ident.notna(), _ids_ue(out))
    if (src == SOURCE_H2020).any():
        corr = correspondance_h2020 if correspondance_h2020 is not None else _corr_defaut()
        ident = ident.where(ident.notna(), _ids_h2020(out, corr))
    out["dispositif_id"] = ident.where(ident.notna(), "autre:" + src)
    return out


def _libelle(aides: pd.DataFrame) -> pd.Series:
    """Libellé d'affichage : dispositif_source, sinon « (non renseigné) <instrument> » ; sans SIREN."""
    ds = aides["dispositif_source"].astype("string") if "dispositif_source" in aides else \
        pd.Series(pd.NA, index=aides.index, dtype="string")
    ins = aides["instrument"].astype("string") if "instrument" in aides else \
        pd.Series(pd.NA, index=aides.index, dtype="string")
    lib = ds.where(ds.notna(), "(non renseigné) " + ins.fillna("instrument inconnu"))
    return lib.str.replace(_SIREN, "[nombre]", regex=True).str.replace("|", "/", regex=False)


def unassigned_report(aides: pd.DataFrame, top: int = 50) -> pd.DataFrame:
    """Top des couples source × libellé non rattachés, par montant (colonnes source, libelle, n_aides, montant_eur)."""
    na = aides[aides["dispositif_id"].astype("string").str.startswith("autre:").fillna(False)]
    d = pd.DataFrame({"source": na["source"].astype("string"), "libelle": _libelle(na),
                      "montant_eur": na["montant_eur"].astype(float)})
    g = d.groupby(["source", "libelle"], sort=False).agg(n_aides=("montant_eur", "size"),
                                                          montant_eur=("montant_eur", "sum")).reset_index()
    return g.sort_values(["montant_eur", "n_aides"], ascending=False, kind="stable").head(top).reset_index(drop=True)


def _m(x: float) -> str:
    return f"{x / 1e6:,.1f}".replace(",", " ")


def _pct(a: float, b: float) -> str:
    return f"{100 * a / b:.1f} %" if b else "n/a"


def rapport(aides: pd.DataFrame, refs: list[dict], version: str = "", annees=YEARS) -> str:
    """Texte Markdown de la revue (agrégats seulement)."""
    cols = [c for c in ("source", "dispositif_source", "dispositif_libelle", "instrument", "annee", "montant_eur") if c in aides.columns]
    a = aides[cols].copy()
    a["annee"] = pd.to_numeric(a["annee"], errors="coerce")
    a = a[a["annee"].between(min(annees), max(annees))]
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    a = assign(a, refs)
    refs = etendre(refs, a)
    a["rattache"] = ~a["dispositif_id"].str.startswith("autre:")
    a["renseigne"] = a["dispositif_source"].notna() if "dispositif_source" in a else False

    def taux(g: pd.DataFrame) -> dict:
        r = g[g["renseigne"]]
        return {"n": len(g), "n_ratt": int(g["rattache"].sum()), "m": g["montant_eur"].sum(),
                "m_ratt": g.loc[g["rattache"], "montant_eur"].sum(), "n_ren": len(r),
                "n_ren_ratt": int(r["rattache"].sum()), "m_ren": r["montant_eur"].sum(), "m_ren_ratt": r.loc[r["rattache"], "montant_eur"].sum()}

    L = [f"# Revue des dispositifs fr-strat{(' - collecte ' + version) if version else ''}", "",
         f"Rapport généré le {date.today().isoformat()} ; aides {min(annees)}-{max(annees)}. À faire valider par le "
         "commanditaire au jalon J1. Agrégats seulement : aucun SIREN, aucun nom de bénéficiaire.", "",
         "## Taux de rattachement", "",
         "Un dispositif est « rattaché » quand une règle de `config/fr/dispositifs.yaml` le reconnaît ; sinon "
         "l'aide va dans `autre:<source>`. Taux sur les lignes dont `dispositif_source` est renseigné : "
         "colonnes « renseignées ».", "",
         "| Source | Aides | Rattachées (nombre) | Rattachées (montant) | Montant M EUR | "
         "Renseignées (nombre) | Rattachées parmi les renseignées (nombre) | "
         "Rattachées parmi les renseignées (montant) |", "|---|---|---|---|---|---|---|---|"]
    lignes = [("**Toutes sources**", taux(a))] + [(f"`{s}`", taux(g)) for s, g in a.groupby("source", sort=True)]
    for nom, t in lignes:
        L.append(f"| {nom} | {t['n']} | {_pct(t['n_ratt'], t['n'])} | {_pct(t['m_ratt'], t['m'])} | {_m(t['m'])} | "
                 f"{_pct(t['n_ren'], t['n'])} | "
                 f"{_pct(t['n_ren_ratt'], t['n_ren'])} | "
                 f"{_pct(t['m_ren_ratt'], t['m_ren'])} |")
    L += ["", "## Dispositifs", "",
          "| Identifiant | Nom | Famille | Opérateur | Aides | Montant M EUR | Années observées |",
          "|---|---|---|---|---|---|---|"]
    g = a.groupby("dispositif_id").agg(n=("montant_eur", "size"), m=("montant_eur", "sum"),
                                       a0=("annee", "min"), a1=("annee", "max"))
    for r in refs:
        if r["id"] in g.index:
            x = g.loc[r["id"]]
            ann = f"{int(x.a0)}-{int(x.a1)}" if x.a0 != x.a1 else str(int(x.a0))
            L.append(f"| `{r['id']}` | {r['nom']} | {r['famille']} | {r['operateur']} | {int(x.n)} | {_m(x.m)} | {ann} |")
        else:
            L.append(f"| `{r['id']}` | {r['nom']} | {r['famille']} | {r['operateur']} | 0 | 0.0 | "
                     "référence seulement (pas de données ouvertes rattachées) |")
    L += ["", "Aides par famille :", "", "| Famille | Dispositifs | Aides | Montant M EUR |", "|---|---|---|---|"]
    fam = {r["id"]: r["famille"] for r in refs}
    a["famille"] = a["dispositif_id"].map(fam).fillna("non rattaché")
    nfam = pd.Series([r["famille"] for r in refs]).value_counts()
    for f, x in a.groupby("famille").agg(n=("montant_eur", "size"), m=("montant_eur", "sum")).iterrows():
        L.append(f"| {f} | {int(nfam.get(f, 0))} | {int(x.n)} | {_m(x.m)} |")
    top = unassigned_report(a)
    L += ["", "## Non rattachés : top 50 des couples source × libellé, par montant", "",
          "| Source | Libellé (dispositif_source, sinon instrument) | Aides | Montant M EUR |", "|---|---|---|---|"]
    for _, r in top.iterrows():
        L.append(f"| `{r['source']}` | {r['libelle']} | {int(r['n_aides'])} | {_m(r['montant_eur'])} |")
    L += ["", "## Limites", "",
          "Le dispositif n'est renseigné que pour une partie des lignes de certaines sources (ADEME notamment) : les "
          "lignes sans `dispositif_source` ne peuvent pas être rattachées et restent dans `autre:<source>`. Les "
          "règles sont des expressions régulières sur des libellés de source : un libellé nouveau ou reformulé n'est "
          "pas reconnu tant que le référentiel n'est pas mis à jour. Les `programmes_lfi` et les familles sont des "
          "choix de rattachement à valider. Les dispositifs sans données ouvertes (CIR, CII, i-Nov, France 2030 "
          "par opérateur) figurent comme références seulement."]
    txt = "\n".join(L) + "\n"
    return _SIREN.sub("[nombre]", txt)


def _aides_publiees(version: str | None) -> tuple[pd.DataFrame, str]:
    """Table des aides publiée ; si `dispositif_source` y est surtout vide (collecte antérieure à la conservation
    du dispositif sur les lignes masquées), relit les fichiers par source (colonnes utiles seulement)."""
    from frstrat.collecte import lecture
    a = lecture.load_aides_series(version)
    v = version or lecture._resolve(None, lecture.BASE)
    if a["dispositif_source"].notna().mean() >= 0.5:
        return a, v
    dossier = lecture.BASE / v / "aides"
    cols = ["source", "dispositif_source", "dispositif_libelle", "instrument", "annee", "montant_eur"]
    parts = [pd.read_parquet(p, columns=cols) for p in sorted(dossier.glob("*.parquet"))]
    if not parts:
        return a, v
    print("Avertissement : dispositif_source surtout vide dans la table publiée ; lecture des fichiers par source.")
    return pd.concat(parts, ignore_index=True), v


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(prog="python -m frstrat.dispositifs", description=__doc__.split("\n\n")[0])
    ap.add_argument("--version", default=None, help="version de la collecte (dernière par défaut)")
    ap.add_argument("--out", default=None, help="fichier de sortie (results/fr/REVUE_DISPOSITIFS.md par défaut)")
    args = ap.parse_args(argv)
    aides, version = _aides_publiees(args.version)
    out = Path(args.out) if args.out else RESULTS / "REVUE_DISPOSITIFS.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(rapport(aides, load(), version=version), encoding="utf-8")
    print(f"Revue écrite : {out}")
    return out


if __name__ == "__main__":
    main()
