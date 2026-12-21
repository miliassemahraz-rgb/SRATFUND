"""Cellules famille × section NAF × catégorie, par semestre (Task 8b ; HF-26 à HF-29).

Une cellule = (famille du dispositif, section de la NAF rév. 2, catégorie d'entreprise). Les aides dont la NAF ou la
catégorie est absente ne sont pas jetées : leur modalité est « inconnue » (56 % de NA sur `naf`, 76 % sur `categorie`).
Une période = un semestre (`AAAA-S1`, `AAAA-S2`) ; une aide sans date d'octroi (Fonds Vert, FTS : année seule) est
datée du 31 décembre de son année, donc affectée au S2 (HF-26 : S1 et S2 ne s'y distinguent pas).

`build(aides, panel_builder, as_of)` renvoie une ligne par cellule × période `t` terminée à `as_of` : variables
connues à la fin de `t` (retards, pente, part de primo-bénéficiaires, signaux de la famille, indicatrices), cibles de
la période suivante `t+1` (`y_finance`, `y_hausse`, NaN si `t+1` n'est pas observée) et rien d'autre : aucune aide
datée après `as_of` n'entre dans une variable.

Commande : `python -m frstrat.forecast.cells` (orchestre classif, calibration, correlations, activites ; écrit
data/fr/processed/{forecast_cellules,activites,correlations}.parquet et modeles_cellules.json).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import time
from datetime import date, datetime
from pathlib import Path

# Petits jeux de données : un seul fil de calcul évite la contention (très lent sinon sur une machine partagée).
for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from frstrat.forecast import load_reglages  # noqa: E402
from frstrat.panel import SIGNAUX  # noqa: E402

# Section de la NAF rév. 2 (INSEE) à partir de la division (deux premiers chiffres du code).
_SECTIONS = [(1, 3, "A"), (5, 9, "B"), (10, 33, "C"), (35, 35, "D"), (36, 39, "E"), (41, 43, "F"), (45, 47, "G"),
             (49, 53, "H"), (55, 56, "I"), (58, 63, "J"), (64, 66, "K"), (68, 68, "L"), (69, 75, "M"),
             (77, 82, "N"), (84, 84, "O"), (85, 85, "P"), (86, 88, "Q"), (90, 93, "R"), (94, 96, "S"),
             (97, 98, "T"), (99, 99, "U")]
SECTIONS = [s for _, _, s in _SECTIONS] + ["inconnue"]
CATEGORIES = ["PME", "ETI", "GE", "inconnue"]
FAMILLES = ["innovation", "industrie_decarbonation", "energie", "numerique", "recherche", "territoires", "export",
            "emploi_formation", "autre"]
VARIABLES_CONTINUES = ["n_l0", "n_l1", "m_l0", "m_l1", "pente_n", "part_primo", *SIGNAUX]
INCONNUE = "inconnue"


def section_naf(naf) -> str:
    """Section (lettre) d'un code NAF (« 62.01Z » → « J ») ; « inconnue » si le code est absent ou illisible."""
    if naf is None or (not isinstance(naf, str) and pd.isna(naf)):
        return INCONNUE
    t = str(naf).strip()[:2]
    if not t.isdigit():
        return INCONNUE
    d = int(t)
    for lo, hi, s in _SECTIONS:
        if lo <= d <= hi:
            return s
    return INCONNUE


def division_naf(naf) -> str:
    """Division (deux chiffres) d'un code NAF ; « inconnue » si absente."""
    if naf is None or (not isinstance(naf, str) and pd.isna(naf)):
        return INCONNUE
    t = str(naf).strip()[:2]
    return t if t.isdigit() and section_naf(t) != INCONNUE else INCONNUE


def colonnes_structurelles() -> list[str]:
    """Indicatrices (famille, section, catégorie) et semestre cible."""
    return [f"fam_{x}" for x in FAMILLES] + [f"sec_{x}" for x in SECTIONS] + [f"cat_{x}" for x in CATEGORIES] + ["cible_S2"]


# ---------------------------------------------------------------------------------------------------------------
# Périodes (indice entier = 2 × année + (0 pour S1, 1 pour S2))

def idx_periode(annee: int, semestre: int) -> int:
    return 2 * int(annee) + (int(semestre) - 1)


def idx_depuis_texte(t: str) -> int:
    a, s = str(t).split("-S")
    return idx_periode(int(a), int(s))


def texte_periode(i: int) -> str:
    return f"{i // 2}-S{i % 2 + 1}"


def fin_periode(i: int) -> date:
    return date(i // 2, 6, 30) if i % 2 == 0 else date(i // 2, 12, 31)


def idx_de_date(d: date) -> int:
    return 2 * d.year + (1 if d.month > 6 else 0)


def _en_date(x) -> date:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return datetime.strptime(str(x)[:10], "%Y-%m-%d").date()


def derniere_periode_observee(as_of: date, par: dict) -> int:
    """Dernière période terminée à `as_of`, bornée par la dernière année complète des sources (HF-13)."""
    p = idx_de_date(as_of)
    fin = p if as_of >= fin_periode(p) else p - 1
    borne = par.get("derniere_annee_complete")
    return min(fin, 2 * int(borne) + 1) if borne else fin


def periodes_horizons(as_of: date, fin: int, horizons) -> dict:
    """Périodes cibles de chaque horizon : « prochains_6_mois » = le semestre qui suit celui de `as_of` ; une année
    = ses deux semestres. Les périodes <= `fin` (déjà observées) sont écartées."""
    out = {}
    for h in horizons:
        if h == "prochains_6_mois":
            out[h] = [idx_de_date(as_of) + 1]
        else:
            out[h] = [idx_periode(int(h), 1), idx_periode(int(h), 2)]
        if min(out[h]) <= fin:
            raise ValueError(f"Horizon {h} : période déjà observée (dernière période observée : {texte_periode(fin)}).")
    return out


# ---------------------------------------------------------------------------------------------------------------
# Construction

def _prepare(aides: pd.DataFrame, as_of: date, par: dict, refs) -> pd.DataFrame:
    a = aides[~aides["source"].astype("string").isin(par["exclure_sources"])].copy()
    if "famille" not in a.columns:
        from frstrat import dispositifs
        refs = refs if refs is not None else dispositifs.load()
        a["famille"] = a["dispositif_id"].map({r["id"]: r["famille"] for r in refs})
    a["famille"] = a["famille"].astype("string").where(lambda s: s.isin(FAMILLES), "autre").astype(str)
    d = pd.to_datetime(a["date_octroi"], errors="coerce") if "date_octroi" in a.columns else \
        pd.Series(pd.NaT, index=a.index, dtype="datetime64[ns]")
    an = pd.to_numeric(a["annee"], errors="coerce") if "annee" in a.columns else pd.Series(np.nan, index=a.index)
    repli = pd.to_datetime(an.map(lambda y: f"{int(y)}-12-31" if pd.notna(y) else None), errors="coerce")
    a["_date"] = d.fillna(repli)          # repli annuel : 31 décembre (S2)
    a = a[a["_date"].notna() & (a["_date"] <= pd.Timestamp(as_of))].copy()
    a["_idx"] = a["_date"].dt.year * 2 + (a["_date"].dt.month > 6).astype(int)
    a["section_naf"] = a["naf"].map(section_naf) if "naf" in a.columns else INCONNUE
    cat = a["categorie"].astype("string").str.strip().str.upper() if "categorie" in a.columns else \
        pd.Series(pd.NA, index=a.index, dtype="string")
    a["categorie"] = cat.where(cat.isin(CATEGORIES[:-1]), INCONNUE).astype(str)
    a["_montant"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    s = a["siren"].astype("string") if "siren" in a.columns else pd.Series(pd.NA, index=a.index, dtype="string")
    a["_ident"] = s.notna() & (s != "masque")
    return a


def _signaux_famille(panel: pd.DataFrame) -> dict:
    """Moyenne des signaux par (famille, année) sur les dispositifs du panel (NaN ignorés)."""
    if panel is None or not len(panel):
        return {}
    cols = [s for s in SIGNAUX if s in panel.columns]
    g = panel.groupby(["famille", "annee"])[cols].mean()
    return {(f, int(y)): row.to_dict() for (f, y), row in g.iterrows()}


def _pente(v: np.ndarray) -> float:
    """Pente (par période) d'une régression linéaire sur 2 à 4 valeurs ; NaN si moins de 2 valeurs."""
    v = v[~np.isnan(v)]
    if len(v) < 2:
        return float("nan")
    x = np.arange(len(v), dtype=float)
    x -= x.mean()
    return float((x * (v - v.mean())).sum() / (x ** 2).sum())


def build(aides: pd.DataFrame, panel_builder, as_of, *, reglages: dict | None = None, refs=None) -> pd.DataFrame:
    """Table cellule × période (voir l'en-tête du module). `panel_builder(as_of)` renvoie le panel dispositif × année
    (colonnes `famille`, `annee`, signaux). Aucune aide datée après `as_of` n'est lue ; les périodes `t` renvoyées
    sont celles terminées à `as_of` (et <= dernière année complète) ; la cible de `t` est NaN si `t+1` n'est pas
    observée (ligne de prévision)."""
    par = reglages if reglages is not None else load_reglages()["cellules"]
    as_of = _en_date(as_of)
    a = _prepare(aides, as_of, par, refs)
    p0 = idx_depuis_texte(par["periode_debut"])
    fin = derniere_periode_observee(as_of, par)
    a = a[(a["_idx"] >= p0) & (a["_idx"] <= fin)].copy()
    cles = ["famille", "section_naf", "categorie"]
    colonnes = (cles + ["periode", "periode_idx", "periode_cible", "cible_idx", "actif", *VARIABLES_CONTINUES,
                        "n_l2", "n_l3", "n_cible", "montant_cible", "y_finance", "y_hausse"] + colonnes_structurelles())
    vide = pd.DataFrame(columns=colonnes)
    vide.attrs.update({"fin": fin, "non_modelisees": {"cellules": 0, "aides": 0}, "n_aides": 0})
    if a.empty or fin < p0 + 2:
        return vide

    # primo-bénéficiaire : première période d'apparition du SIREN, tous dispositifs confondus
    a["_premiere"] = a["siren"].where(a["_ident"]).map(a[a["_ident"]].groupby("siren")["_idx"].min())
    a["_primo"] = a["_ident"] & (a["_idx"] == a["_premiere"])

    taille = a.groupby(cles).size()
    gardees = taille[taille >= par["min_aides_cellule"]].index
    n_rejet = int(taille[~taille.index.isin(gardees)].sum())
    a = a.set_index(cles).loc[gardees].reset_index() if len(gardees) else a.iloc[0:0]
    if a.empty:
        vide.attrs["non_modelisees"] = {"cellules": int(len(taille)), "aides": n_rejet}
        return vide

    periodes = np.arange(p0, fin + 1)
    nper = len(periodes)
    cellules = pd.MultiIndex.from_frame(a[cles].drop_duplicates().sort_values(cles).reset_index(drop=True))
    pos_c = pd.Series(np.arange(len(cellules)), index=cellules)

    g = a.groupby(cles + ["_idx"]).agg(n=("_montant", "size"), m=("_montant", "sum"), p=("_primo", "sum"),
                                       i=("_ident", "sum")).reset_index()
    ic = pos_c.reindex(pd.MultiIndex.from_frame(g[cles])).to_numpy()
    jp = (g["_idx"].to_numpy() - p0).astype(int)
    N, M, P, I = (np.zeros((len(cellules), nper)) for _ in range(4))
    for arr, col in ((N, "n"), (M, "m"), (P, "p"), (I, "i")):
        arr[ic, jp] = g[col].to_numpy(float)
    actif = np.cumsum(N > 0, axis=1) > 0
    LN, LM = np.log1p(N), np.log1p(M)

    sig = _signaux_famille(panel_builder(as_of))
    fac = par["facteur_hausse"]
    lignes = []
    for j in range(2, nper):
        t = int(periodes[j])
        annee_sig = t // 2 if t % 2 == 1 else t // 2 - 1       # information connue à la fin de t (HF-27)
        nxt = j + 1 if j + 1 < nper else None
        den = I[:, j] + I[:, j - 1]
        primo = np.divide(P[:, j] + P[:, j - 1], den, out=np.full(len(den), np.nan), where=den > 0)
        for k, (f, s, c) in enumerate(cellules):
            sg = sig.get((f, annee_sig), {})
            fen = LN[k, max(0, j - 3):j + 1]
            r = {"famille": f, "section_naf": s, "categorie": c, "periode": texte_periode(t), "periode_idx": t,
                 "periode_cible": texte_periode(t + 1), "cible_idx": t + 1, "actif": bool(actif[k, j]),
                 "n_l0": LN[k, j], "n_l1": LN[k, j - 1], "m_l0": LM[k, j], "m_l1": LM[k, j - 1],
                 "pente_n": _pente(fen), "part_primo": primo[k],
                 "n_l2": LN[k, j - 2], "n_l3": LN[k, j - 3] if j >= 3 else np.nan}
            for sname in SIGNAUX:
                v = sg.get(sname, np.nan)
                r[sname] = float(v) if v is not None else np.nan
            if nxt is not None:
                r["n_cible"], r["montant_cible"] = N[k, nxt], M[k, nxt]
                r["y_finance"] = float(N[k, nxt] >= par["min_aides"])
                moy = (M[k, j] + M[k, j - 1]) / 2.0
                r["y_hausse"] = float(M[k, nxt] > moy * fac)
            else:
                r["n_cible"] = r["montant_cible"] = r["y_finance"] = r["y_hausse"] = np.nan
            r["cible_S2"] = float((t + 1) % 2 == 1)
            for x in FAMILLES:
                r[f"fam_{x}"] = float(f == x)
            for x in SECTIONS:
                r[f"sec_{x}"] = float(s == x)
            for x in CATEGORIES:
                r[f"cat_{x}"] = float(c == x)
            lignes.append(r)
    out = pd.DataFrame(lignes, columns=colonnes)
    out.attrs.update({"fin": fin, "non_modelisees": {"cellules": int(len(taille) - len(gardees)), "aides": n_rejet},
                      "n_aides": int(len(a)), "n_cellules": int(len(cellules))})
    return out


def colonnes_variables(cells: pd.DataFrame) -> list[str]:
    """Variables candidates : continues + structurelles non constantes sur `cells`."""
    st = [c for c in colonnes_structurelles() if c in cells.columns and cells[c].nunique(dropna=True) > 1]
    return [c for c in VARIABLES_CONTINUES if c in cells.columns] + st


# ---------------------------------------------------------------------------------------------------------------
# Exécution réelle

def _nettoyer(x):
    if isinstance(x, dict):
        return {str(k): _nettoyer(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nettoyer(v) for v in x]
    if isinstance(x, np.ndarray):
        return _nettoyer(x.tolist())
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if math.isnan(x) or math.isinf(x) else float(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def main(argv: list[str] | None = None) -> Path:
    from frstrat import dispositifs, panel
    from frstrat.collecte import lecture
    from frstrat.config import PROCESSED
    from frstrat.forecast import activites, classif
    ap = argparse.ArgumentParser(prog="python -m frstrat.forecast.cells",
                                 description="Probabilités par cellule famille × section NAF × catégorie.")
    ap.add_argument("--as-of", default=None, help="date de coupure AAAA-MM-JJ (défaut : aujourd'hui)")
    ap.add_argument("--out", default=None, help="dossier de sortie (défaut : data/fr/processed)")
    ap.add_argument("--bootstrap", type=int, default=None, help="nombre de tirages (défaut : config)")
    args = ap.parse_args(argv)
    t0 = time.time()
    par = load_reglages()["cellules"]
    if args.bootstrap is not None:
        par = {**par, "bootstrap": {**par["bootstrap"], "n": args.bootstrap}}
    as_of = _en_date(args.as_of) if args.as_of else date.today()
    out = Path(args.out) if args.out else PROCESSED
    out.mkdir(parents=True, exist_ok=True)

    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load_aides_series(), refs)
    refs = dispositifs.etendre(refs, aides)
    ctx, bud, regl = lecture.load("contexte"), lecture.load("budget"), panel.load_reglementation()
    cache = {}

    def builder(d):
        if d not in cache:
            cache[d] = panel.build(aides, ctx, bud, regl, refs, d)
        return cache[d]

    cells = build(aides, builder, as_of, reglages=par, refs=refs)
    print(f"Cellules : {cells.attrs['n_cellules']} ({cells.attrs['non_modelisees']['cellules']} écartées sous "
          f"{par['min_aides_cellule']} aides), périodes {cells['periode'].min()} à {texte_periode(cells.attrs['fin'])}, "
          f"{len(cells)} lignes ({int(cells['y_finance'].notna().sum())} avec cible).")
    res = classif.executer(cells, as_of, par)
    prev = res["previsions"]
    prev.to_parquet(out / "forecast_cellules.parquet", index=False)
    res["correlations"].to_parquet(out / "correlations.parquet", index=False)
    act = activites.agreger(aides, cells, res, as_of, par)
    act.to_parquet(out / "activites.parquet", index=False)
    meta = {"as_of": as_of.isoformat(), "version_collecte": lecture.manifest().get("version"),
            "duree_s": round(time.time() - t0, 1), **res["meta"]}
    (out / "modeles_cellules.json").write_text(json.dumps(_nettoyer(meta), ensure_ascii=False, indent=2,
                                                          allow_nan=False), encoding="utf-8")
    print(classif.resume(meta, prev, act))
    print(f"\nÉcrit dans {out} ({meta['duree_s']} s).")
    return out


if __name__ == "__main__":
    main()
