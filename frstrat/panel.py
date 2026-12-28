"""Panel dispositif × année et signaux normalisés (Task 6).

Une ligne par dispositif × année (2022-2026) : montants observés, indicateur d'année complète et six signaux
normalisés entre 0 et 1 (rang centile parmi les dispositifs de la même année), construits uniquement avec de
l'information connue à la date `as_of` (pas de fuite d'information).

Règles de datation (hypothèses HF-13 à HF-17, voir frstrat/docs/HYPOTHESES.md) : le signal de la ligne d'année Y
utilise l'information connue à `min(as_of, 31 décembre Y)` ; une valeur annuelle de l'année y est réputée publiée
si y <= année(as_of) - 1 ; le PLF de l'année N est publié le 1er octobre de N-1 ; une version d'eu-strat Q1 est
datée de la date du fichier PUBLISHED si elle existe, sinon du dernier jour du mois de son dossier.

Commande : `python -m frstrat.panel [--as-of AAAA-MM-JJ]` écrit `data/fr/processed/panel.parquet` et imprime un résumé.
"""
from __future__ import annotations

import argparse
import calendar
import json
import re
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from frstrat.config import CONFIG, PROCESSED, ROOT

SIGNAUX = ("s_tendance", "s_budget", "s_reglementation", "s_contexte", "s_programmation", "s_europe")
TYPES_REGL = ("creation", "prolongation", "renforcement", "reduction", "suppression", "fin_programmee")
_VERSION_Q1 = re.compile(r"^(\d{4})-(\d{2})$")


# ---------------------------------------------------------------------------------------------------------------
# Chargement de la configuration

def load_reglages(chemin: Path | None = None) -> dict:
    with open(chemin or CONFIG / "panel.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def annees_du_panel(par: dict) -> list[int]:
    """Années du panel : liste explicite `annees` si présente, sinon `annee_debut` à `annee_fin` (HF-91, début configurable)."""
    if par.get("annees"):
        return [int(a) for a in par["annees"]]
    return list(range(int(par["annee_debut"]), int(par["annee_fin"]) + 1))


def load_indicateurs(chemin: Path | None = None) -> tuple[list[dict], dict]:
    """Renvoie (indicateurs, table familles -> priorités de l'UE)."""
    with open(chemin or CONFIG / "indicateurs.yaml", encoding="utf-8") as f:
        d = yaml.safe_load(f) or {}
    ind = d.get("indicateurs") or []
    for i in ind:
        if i.get("sens") not in (1, -1):
            raise ValueError(f"Indicateur « {i.get('id', '?')} » : `sens` doit valoir +1 ou -1.")
        if not str(i.get("justification", "")).strip():
            raise ValueError(f"Indicateur « {i.get('id', '?')} » : justification absente.")
    return ind, d.get("europe") or {}


def load_reglementation(chemin: Path | None = None) -> list[dict]:
    """Événements réglementaires validés : URL officielle et citation obligatoires, `type` et `effet` admis."""
    with open(chemin or CONFIG / "reglementation.yaml", encoding="utf-8") as f:
        ev = yaml.safe_load(f) or []
    out = []
    for e in ev:
        ident = f"{e.get('dispositif_id', '?')} {e.get('date', '?')}"
        manque = [k for k in ("date", "dispositif_id", "type", "effet", "source_url", "citation") if e.get(k) in (None, "")]
        if manque:
            raise ValueError(f"Événement réglementaire « {ident} » : champ(s) manquant(s) : {', '.join(manque)} "
                             "(source_url et citation sont obligatoires).")
        if e["type"] not in TYPES_REGL:
            raise ValueError(f"Événement « {ident} » : type inconnu « {e['type']} » (attendu : {', '.join(TYPES_REGL)}).")
        if e["effet"] not in (-2, -1, 0, 1, 2):
            raise ValueError(f"Événement « {ident} » : effet hors de -2..2.")
        if not str(e["source_url"]).startswith("https://"):
            raise ValueError(f"Événement « {ident} » : source_url doit être une URL https officielle.")
        d = e["date"] if isinstance(e["date"], date) else datetime.strptime(str(e["date"]), "%Y-%m-%d").date()
        out.append({**e, "date": d})
    return out


# ---------------------------------------------------------------------------------------------------------------
# Outils de datation et de normalisation

def date_publication_plf(annee: int, params: dict) -> date:
    """Le PLF de l'année N est publié le 1er octobre de N-1 (HF-14)."""
    return date(annee - 1, params["mois"], params["jour"])


def _en_date(x) -> date:
    return x.date() if isinstance(x, (pd.Timestamp, datetime)) else x


def centile(s: pd.Series) -> pd.Series:
    """Rang centile 0-1 parmi les valeurs non manquantes ; 0,5 s'il n'y a qu'une valeur ; NA reste NA."""
    v = s.dropna()
    if v.empty:
        return pd.Series(np.nan, index=s.index, dtype="float64")
    if len(v) == 1:
        return s.where(s.isna(), 0.5).astype("float64")
    r = (v.rank(method="average") - 1) / (len(v) - 1)
    return r.reindex(s.index).astype("float64")


def _pente(annees: list[int], montants: list[float]) -> float:
    return float(np.polyfit(np.asarray(annees, float), np.log1p(np.asarray(montants, float)), 1)[0])


def _versions_q1(dossier: Path) -> list[tuple[date, Path]]:
    """Versions d'eu-strat Q1 (dossiers AAAA-MM contenant priorities_summary.parquet), datées de leur fichier PUBLISHED (champ `date`) sinon du dernier jour du mois."""
    if not dossier.is_dir():
        return []
    out = []
    for p in sorted(dossier.iterdir()):
        m = _VERSION_Q1.match(p.name)
        if m and (p / "priorities_summary.parquet").is_file():
            a, mo = int(m.group(1)), int(m.group(2))
            if 1 <= mo <= 12:
                d = date(a, mo, calendar.monthrange(a, mo)[1])
                pub = p / "PUBLISHED"       # date de publication réelle si elle est enregistrée
                if pub.is_file():
                    try:
                        d = datetime.strptime(str(json.loads(pub.read_text(encoding="utf-8"))["date"]), "%Y-%m-%d").date()
                    except (ValueError, KeyError, TypeError):
                        pass
                out.append((d, p))
    return out


def _poids_europe(chemin: Path, cibles: list[str]) -> float:
    """Part du budget pondéré des priorités reliées (domaine ou identifiant) dans le total ; NaN si total nul."""
    d = pd.read_parquet(chemin / "priorities_summary.parquet")
    tot = float(d["budget_weighted_eur"].sum())
    if tot <= 0:
        return float("nan")
    ok = d["domain_fr"].isin(cibles) | d["priority_id"].isin(cibles)
    return float(d.loc[ok, "budget_weighted_eur"].sum()) / tot


# ---------------------------------------------------------------------------------------------------------------
# Censure à gauche des sources étalées

SOURCE_RACCORDEE = "cordis_h2020"     # programme clos dont l'historique est raccordé à son successeur (HF-91)


def debut_non_censure(aides: pd.DataFrame, par: dict) -> dict[str, int]:
    """HF-106 (approuvée le 28/12/2026) : pour chaque source étalée listée dans `censure_a_gauche.sources`, première année
    complète = première année de signature collectée + durée médiane des projets collectés (arrondie à l'entier
    supérieur). Avant, les projets signés avant la collecte manquent à la série. La durée est mesurée sur les lignes
    d'aide de la source qui portent une période exploitable."""
    etalees = set((par.get("etalement") or {}).get("sources") or [])
    visees = [s for s in (par.get("censure_a_gauche") or {}).get("sources") or [] if s in etalees]
    res: dict[str, int] = {}
    for s in visees:
        a = aides[aides["source"].astype("string") == s]
        if a.empty or not {"date_debut", "date_fin"} <= set(a.columns):
            continue
        deb = pd.to_datetime(a["date_debut"], errors="coerce")
        fin = pd.to_datetime(a["date_fin"], errors="coerce")
        duree = ((fin - deb).dt.days / 365.25)[fin > deb]
        signature = pd.to_numeric(a["annee"], errors="coerce").min()
        if len(duree) and pd.notna(signature):
            res[s] = int(signature) + int(np.ceil(duree.median()))
    return res


# ---------------------------------------------------------------------------------------------------------------
# Construction du panel

def build(aides: pd.DataFrame, contexte: pd.DataFrame, budget: pd.DataFrame, regl: list[dict],
          refs: list[dict], as_of: date, *, indicateurs: list[dict] | None = None, europe: dict | None = None,
          reglages: dict | None = None, brut_out: dict | None = None) -> pd.DataFrame:
    """Panel dispositif × année. `aides` doit porter `dispositif_id` (sinon rattachement par `refs`).

    Les paramètres facultatifs (indicateurs, table europe, réglages) sont lus dans config/fr/ par défaut.
    `brut_out` (dict, facultatif) reçoit sous la clé `brut` les signaux AVANT normalisation en rang centile
    (dispositif_id, annee, signaux) ; utilisé par les scénarios (Task 9), sans effet sur le panel renvoyé."""
    as_of = _en_date(as_of)
    par = reglages if reglages is not None else load_reglages()
    if indicateurs is None or europe is None:
        ind0, eu0 = load_indicateurs()
        indicateurs = ind0 if indicateurs is None else indicateurs
        europe = eu0 if europe is None else europe
    annees = annees_du_panel(par)

    a = aides
    if "dispositif_id" not in a.columns:
        from frstrat import dispositifs
        a = dispositifs.assign(a, refs)
    a = a[~a["source"].astype("string").isin(par["exclure_sources"])].copy()
    a["annee"] = pd.to_numeric(a["annee"], errors="coerce")
    # Comptes (aides, bénéficiaires) à l'année de signature ; montants étalés sur la période financée (HF-99).
    signes = a[a["annee"].isin(annees)].copy()
    sources_etalees = (par.get("etalement") or {}).get("sources") or []
    if sources_etalees:
        from frstrat import etalement
        a = etalement.etaler(a, sources_etalees)
    a = a[a["annee"].isin(annees)].copy()
    a["annee"] = a["annee"].astype(int)
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    a["dispositif_id"] = a["dispositif_id"].astype(str)
    a["source"] = a["source"].astype(str)
    famille = {r["id"]: r["famille"] for r in refs}
    prog = {r["id"]: [str(x) for x in (r.get("programmes_lfi") or [])] for r in refs}

    ids = sorted(a["dispositif_id"].unique())
    grille = pd.MultiIndex.from_product([ids, annees], names=["dispositif_id", "annee"])
    sirens = a["siren"].astype("string") if "siren" in a.columns else pd.Series(pd.NA, index=a.index, dtype="string")
    a["_siren"] = sirens.where(sirens.notna() & (sirens != "masque"))
    signes["annee"] = signes["annee"].astype(int)
    signes["dispositif_id"] = signes["dispositif_id"].astype(str)
    s_sir = signes["siren"].astype("string") if "siren" in signes.columns else pd.Series(pd.NA, index=signes.index, dtype="string")
    signes["_siren"] = s_sir.where(s_sir.notna() & (s_sir != "masque"))
    g = pd.concat([a.groupby(["dispositif_id", "annee"])["montant_eur"].sum().rename("montant"),
                   signes.groupby(["dispositif_id", "annee"]).agg(n_aides=("montant_eur", "size"),
                                                                  n_beneficiaires=("_siren", "nunique"))], axis=1)
    p = g.reindex(grille).fillna(0).reset_index()
    # Un net négatif (ajustements négatifs sans aide à compenser, HF-94) n'est pas un financement négatif :
    # le montant annuel d'un dispositif est borné à 0, ce qui évite aussi les log1p invalides.
    p["montant"] = p["montant"].clip(lower=0.0)
    p["n_aides"] = p["n_aides"].astype(int)
    p["n_beneficiaires"] = p["n_beneficiaires"].astype(int)
    p["famille"] = p["dispositif_id"].map(famille).fillna("autre")

    # source principale : celle qui porte le plus de montant
    ms = a.groupby(["dispositif_id", "source"])["montant_eur"].sum().reset_index()
    ms = ms.sort_values(["dispositif_id", "montant_eur", "source"], ascending=[True, False, True])
    princ = ms.drop_duplicates("dispositif_id").set_index("dispositif_id")["source"]
    p["source_principale"] = p["dispositif_id"].map(princ)

    derniere = par.get("complete") or {}

    exclues = {str(k): {int(y) for y in v} for k, v in (par.get("annees_exclues") or {}).items()}

    # Première année publiée par source (HF-101, approuvée) : avant qu'une source publie, ses dispositifs ne sont pas observés ;
    # un zéro y serait une absence de données, pas une absence d'aides. Ces années sont marquées incomplètes.
    premiere: dict[str, int] = {}
    if (par.get("debut_par_source") or "") == "auto":
        pos = a[a["montant_eur"] > 0]
        premiere = {str(k): int(v) for k, v in pos.groupby("source")["annee"].min().items()}
    premiere.update({str(k): int(v) for k, v in (par.get("premiere_annee") or {}).items()})
    # Censure à gauche de l'étalement (HF-106) : les projets signés avant la première année collectée manquent.
    for src, an in debut_non_censure(aides, par).items():
        premiere[src] = max(an, premiere.get(src, an))

    # HF-107 : première et dernière années propres à une région d'une source à plusieurs listes (dispositifs `ue:<fonds>:<région>`).
    par_region = {str(c): int(v) for m in (par.get("premiere_annee_region") or {}).values() for c, v in (m or {}).items()}

    fin_region = {str(c): int(v) for m in (par.get("derniere_annee_region") or {}).values() for c, v in (m or {}).items()}

    def _dans_la_region(did: str, an: int) -> bool:
        if not did.startswith("ue:"):
            return True
        code = did.rsplit(":", 1)[1]
        return par_region.get(code, an) <= an <= fin_region.get(code, an)

    def _complete(src: str, an: int) -> bool:
        borne = derniere.get(src)
        debut = premiere.get(src)
        return (an <= as_of.year - 1 and (borne is None or an <= borne) and an not in exclues.get(src, set())
                and (debut is None or an >= debut))
    # Série raccordée (correspondance Horizon 2020 approuvée, HF-91) : un dispositif alimenté par `cordis_h2020` ET par
    # une autre source a une année complète si au moins une de ses sources la déclare complète. Les autres dispositifs
    # suivent leur seule source principale.
    sources = a.groupby("dispositif_id")["source"].agg(lambda s: sorted(set(s)))
    raccordes = {d: s for d, s in sources.items() if SOURCE_RACCORDEE in s and len(s) > 1}
    p["complete"] = [any(_complete(x, an) for x in raccordes.get(d, [s])) and _dans_la_region(d, an)
                     for d, s, an in zip(p["dispositif_id"], p["source_principale"], p["annee"])]

    # --- signaux bruts par ligne ---
    ctx_serie = {}
    if len(contexte):
        c = contexte.copy()
        c["annee"] = pd.to_numeric(c["annee"], errors="coerce")
        c["valeur"] = pd.to_numeric(c["valeur"], errors="coerce")
        for iid, gg in c.dropna(subset=["annee", "valeur"]).groupby("indicateur_id"):
            ctx_serie[str(iid)] = gg.groupby(gg["annee"].astype(int))["valeur"].mean().sort_index()

    def _variation_ctx(iid: str, borne: int) -> float:
        s = ctx_serie.get(iid)
        if s is None:
            return float("nan")
        s = s[s.index <= borne]
        if len(s) < 2 or s.index[-1] - s.index[-2] != 1 or s.iloc[-2] <= 0:
            return float("nan")
        return float(s.iloc[-1] / s.iloc[-2] - 1.0)

    plf = {}
    if len(budget):
        b = budget[budget["etape"].astype("string") == "PLF"]
        for (pr, an), gg in b.groupby([b["programme"].astype(str), pd.to_numeric(b["annee"]).astype(int)]):
            plf[(pr, an)] = float(pd.to_numeric(gg["cp_eur"], errors="coerce").sum(min_count=1))
    plf_annees = sorted({an for (_, an) in plf})

    def _variation_budget(did: str, cut: date) -> float:
        pr = prog.get(did, [])
        pub = [n for n in plf_annees if date_publication_plf(n, par["plf_publication"]) <= cut]
        if not pr or len(pub) < 2:
            return float("nan")
        n1, n0 = pub[-1], pub[-2]
        commun = [x for x in pr if (x, n1) in plf and (x, n0) in plf
                  and not np.isnan(plf[(x, n1)]) and not np.isnan(plf[(x, n0)])]
        if not commun:
            return float("nan")
        old = sum(plf[(x, n0)] for x in commun)
        new = sum(plf[(x, n1)] for x in commun)
        return float(new / old - 1.0) if old > 0 else float("nan")

    def _score_regl(did: str, cut: date) -> float:
        if not regl:
            return float("nan")
        duree = par["duree_effet_annees"]
        total = 0
        for e in regl:
            if e["dispositif_id"] != did or e["date"] > cut:
                continue
            fin = date(e["date"].year + duree, e["date"].month, min(e["date"].day, 28))
            if cut < fin:
                total += e["effet"]
        return float(np.clip(0.5 + total / (2 * par["echelle_reglementation"]), 0.0, 1.0))

    ctx_par_famille: dict[str, list[dict]] = {}
    for i in indicateurs:
        for f in i["familles"]:
            ctx_par_famille.setdefault(f, []).append(i)

    versions = _versions_q1(Path(par["q1_dir"]) if Path(par["q1_dir"]).is_absolute() else ROOT / par["q1_dir"])
    sources_eu = set(par.get("sources_europeennes") or [])
    cache_eu: dict[tuple[Path, str], float] = {}

    montants = p.set_index(["dispositif_id", "annee"])["montant"]
    compl = p.set_index(["dispositif_id", "annee"])["complete"]
    brut = {s: [] for s in SIGNAUX}
    for did, an, fam, src in zip(p["dispositif_id"], p["annee"], p["famille"], p["source_principale"]):
        cut = min(as_of, date(an, 12, 31))
        # tendance : pente sur les années complètes <= an, depuis la première année avec un montant
        ys = [y for y in annees if y <= an and compl[(did, y)]]
        pos = [y for y in ys if montants[(did, y)] > 0]
        ys = [y for y in ys if pos and y >= min(pos)]
        brut["s_tendance"].append(_pente(ys, [montants[(did, y)] for y in ys]) if len(ys) >= 2 else float("nan"))
        brut["s_budget"].append(_variation_budget(did, cut))
        brut["s_reglementation"].append(_score_regl(did, cut))
        borne = min(an, as_of.year - 1)
        vs = [i["sens"] * _variation_ctx(i["id"], borne) for i in ctx_par_famille.get(fam, [])]
        vs = [v for v in vs if not np.isnan(v)]
        brut["s_contexte"].append(float(np.mean(vs)) if vs else float("nan"))
        brut["s_programmation"].append(float("nan"))     # aucune source validée (HF-16)
        w = float("nan")
        if src in sources_eu and fam in (europe or {}):
            ok = [(d_, ch) for d_, ch in versions if d_ <= cut]
            if ok:
                ch = ok[-1][1]
                cle = (ch, fam)
                if cle not in cache_eu:
                    cache_eu[cle] = _poids_europe(ch, list(europe[fam]))
                w = cache_eu[cle]
        brut["s_europe"].append(w)

    for s in SIGNAUX:
        p[s] = np.asarray(brut[s], dtype="float64")
    if brut_out is not None:
        brut_out["brut"] = p[["dispositif_id", "annee", *SIGNAUX]].copy()
    # normalisation : rang centile parmi les dispositifs de la même année (la réglementation est déjà sur 0-1)
    for s in SIGNAUX:
        if s == "s_reglementation":
            continue
        p[s] = p.groupby("annee")[s].transform(centile)
    cols = ["dispositif_id", "annee", "famille", "source_principale", "montant", "n_aides", "n_beneficiaires",
            "complete", *SIGNAUX]
    return p[cols].sort_values(["dispositif_id", "annee"]).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------------------
# Commande

def resume(p: pd.DataFrame, aides: pd.DataFrame | None = None) -> str:
    L = [f"Panel : {p['dispositif_id'].nunique()} dispositifs, années {p['annee'].min()}-{p['annee'].max()}, "
         f"{len(p)} lignes ; années complètes : {int(p['complete'].sum())} lignes.", "",
         "Part de valeurs manquantes par signal :"]
    for s in SIGNAUX:
        L.append(f"  {s} : {100 * p[s].isna().mean():.0f} %")
    if aides is not None and "dispositif_id" in aides:
        nomme = ~aides["dispositif_id"].astype(str).str.startswith("autre:")
        m = pd.to_numeric(aides["montant_eur"], errors="coerce").fillna(0)
        L += ["", f"Aides rattachées à un dispositif nommé : {100 * nomme.mean():.1f} % du nombre, "
                  f"{100 * m[nomme].sum() / m.sum():.1f} % du montant (hors source exclue : voir panel.yaml)."]
    an = int(p["annee"].max()) - 1
    top = p[p["annee"] == an].nlargest(10, "montant")
    L += ["", f"Dix dispositifs par montant {an} (M EUR) :"]
    for _, r in top.iterrows():
        L.append(f"  {r['dispositif_id']} : {r['montant'] / 1e6:,.1f}".replace(",", " "))
    return "\n".join(L)


def main(argv: list[str] | None = None) -> Path:
    from frstrat import dispositifs
    from frstrat.collecte import lecture
    ap = argparse.ArgumentParser(prog="python -m frstrat.panel", description="Construit le panel dispositif × année.")
    ap.add_argument("--as-of", default=None, help="date AAAA-MM-JJ de l'information (aujourd'hui par défaut)")
    ap.add_argument("--out", default=None, help="fichier de sortie (data/fr/processed/panel.parquet par défaut)")
    args = ap.parse_args(argv)
    as_of = datetime.strptime(args.as_of, "%Y-%m-%d").date() if args.as_of else date.today()
    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load_aides_series(), refs)
    refs = dispositifs.etendre(refs, aides)
    p = build(aides, lecture.load("contexte"), lecture.load("budget"), load_reglementation(), refs, as_of)
    out = Path(args.out) if args.out else PROCESSED / "panel.parquet"
    out.parent.mkdir(parents=True, exist_ok=True)
    p.to_parquet(out, index=False)
    print(f"Panel écrit : {out} (as_of {as_of.isoformat()})")
    print(resume(p, aides[~aides["source"].astype("string").isin(load_reglages()["exclure_sources"])]))
    return out


if __name__ == "__main__":
    main()
