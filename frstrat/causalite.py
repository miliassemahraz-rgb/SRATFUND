"""Étude de causalité (HF-109, approuvée le 30/12/2026) : contexte -> ouverture d'appels (A) ; priorités budgétaires -> appels et aides (B).

Tous les réglages sont dans `config/fr/causalite.yaml`, fixés avant toute mesure ; la méthode et ses limites sont dans
`frstrat/docs/CAUSALITE.md`. « Antériorité prédictive » n'est PAS une preuve de cause. Rien ici n'alimente une prévision
ni le classement.

Commande : `python -m frstrat.causalite` écrit `results/fr/<version>/causalite.json` et `causalite_tests.parquet`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
import yaml
from scipy import optimize, stats
from statsmodels.stats.multitest import multipletests

from frstrat.config import CONFIG, PROCESSED, RESULTS

DETECTE = "antériorité prédictive détectée"
FRAGILE = "signal fragile"
AUCUN = "pas d'antériorité détectée"
NON_TESTABLE = "non testable"


def charger_reglages(chemin: Path | None = None) -> dict:
    return yaml.safe_load(Path(chemin or CONFIG / "causalite.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------------------------------------------
# Outils communs

def q_bh(p: list[float], seuil: float) -> list[float]:
    """q de Benjamini-Hochberg ; les p manquantes (tests non testables) ne comptent pas dans la famille."""
    q = np.full(len(p), np.nan)
    ok = [i for i, v in enumerate(p) if v is not None and np.isfinite(v)]
    if ok:
        q[ok] = multipletests([p[i] for i in ok], alpha=seuil, method="fdr_bh")[1]
    return q.tolist()


def verdict(testable: bool, q: float, seuil_fdr: float, placebo_p: float | None, seuil_placebo: float,
            second_controle: bool | None) -> str:
    """Grille fixée. `second_controle` : gain hors échantillon > 0 (A) ou signe stable entre moitiés (B)."""
    if not testable:
        return NON_TESTABLE
    if not (np.isfinite(q) and q <= seuil_fdr):
        return AUCUN
    placebo_ok = placebo_p is not None and np.isfinite(placebo_p) and placebo_p >= seuil_placebo
    return DETECTE if placebo_ok and bool(second_controle) else FRAGILE


# ---------------------------------------------------------------------------------------------------------------
# Étude A : séries

def dernier_mois_complet(date_collecte) -> pd.Period:
    return pd.Period(pd.Timestamp(date_collecte), freq="M") - 1


def _compte_mensuel(dates: pd.Series, debut: pd.Period, fin: pd.Period) -> pd.Series:
    idx = pd.period_range(debut, fin, freq="M")
    return dates.dt.to_period("M").value_counts().reindex(idx, fill_value=0).astype(float)


def series_aap(aap: pd.DataFrame, fin: pd.Period, par: dict) -> list[dict]:
    """Séries cibles : nombre mensuel d'appels ouverts par origine, puis par famille (nationale + régionale).

    Une série commence au premier mois portant un appel (de l'origine, ou du groupe pour les familles) et s'arrête au
    dernier mois complet ; les ouvertures postérieures (appels futurs ou mois en cours) sont ignorées."""
    a = aap.copy()
    a["date_ouverture"] = pd.to_datetime(a["date_ouverture"])
    a["source"] = a["source"].astype(str)
    a["famille"] = a["famille"].astype("string").fillna("autre")
    a = a[a["date_ouverture"].notna() & (a["date_ouverture"].dt.to_period("M") <= fin)]
    out = []
    for origine, sources in par["origines"].items():
        g = a[a["source"].isin(sources)]
        y = None if g.empty else _compte_mensuel(g["date_ouverture"], g["date_ouverture"].min().to_period("M"), fin)
        out.append({"cible": origine, "origine": origine, "famille": None, "y": y,
                    "sources_datees": sorted(g["source"].unique())})
    groupe = [s for o in par["origines_par_famille"] for s in par["origines"][o]]
    g = a[a["source"].isin(groupe)]
    if len(g):
        debut = g["date_ouverture"].min().to_period("M")
        for fam, h in g.groupby("famille"):
            y = _compte_mensuel(h["date_ouverture"], debut, fin)
            actifs = int((y > 0).sum())
            out.append({"cible": f"famille:{fam}", "origine": "nationale+regionale", "famille": str(fam),
                        "y": y if actifs >= par["min_mois_actifs_famille"] else None,
                        "mois_actifs": actifs, "sources_datees": sorted(h["source"].unique())})
    return out


def decalage_publication(delai_jours, par: dict) -> int:
    p = par["publication"]
    k = p["decalage_minimal_mois"]
    if delai_jours is not None and pd.notna(delai_jours):
        k = max(k, math.ceil(float(delai_jours) / p["jours_par_mois"]))
    return int(k)


def transformer(x: pd.Series, mois: int = 12) -> pd.Series:
    """Variation log sur `mois` mois si la série est strictement positive, sinon différence (index mensuel continu)."""
    x = x.sort_index()
    x = x.reindex(pd.period_range(x.index[0], x.index[-1], freq="M")).astype(float)
    if (x.dropna() > 0).all():
        x = np.log(x)
    return x - x.shift(mois)


def indicateurs_mensuels(contexte_long: pd.DataFrame, par: dict) -> list[dict]:
    c = contexte_long[contexte_long["frequence"].astype(str) == "M"]
    out = []
    for sid, g in c.groupby("serie_id"):
        idx = pd.PeriodIndex(g["periode"].astype(str), freq="M")
        x = pd.Series(pd.to_numeric(g["valeur"], errors="coerce").to_numpy(float), index=idx).sort_index()
        delai = g["delai_publication_jours"].iloc[0] if "delai_publication_jours" in g else None
        out.append({"id": str(sid), "libelle": str(g["libelle"].iloc[0]), "x": transformer(x, par["difference_mois"]),
                    "decalage_publication": decalage_publication(delai, par)})
    return out


def aligner(x: pd.Series, index: pd.PeriodIndex, decalage: int) -> np.ndarray:
    """Valeur de la période t - `decalage` pour chaque mois t (decalage négatif : valeur future, pour le placebo)."""
    return x.reindex(index - decalage).to_numpy(float)


# ---------------------------------------------------------------------------------------------------------------
# Étude A : modèle

def matrice_base(y: pd.Series, par: dict) -> pd.DataFrame:
    """Constante, indicatrices de mois, tendance, lags de log(1 + compte). NaN tant que les lags n'existent pas."""
    X = pd.DataFrame({"const": 1.0}, index=y.index)
    for m in range(2, 13):
        X[f"mois_{m}"] = (y.index.month == m).astype(float)
    X["tendance"] = np.arange(len(y), dtype=float) / 12.0
    ly = np.log1p(y)
    for lag in par["retards_propres"]:
        X[f"lag_{lag}"] = ly.shift(lag)
    return X


def _ajuste(y, X, alpha: float | None):
    famille = sm.families.Poisson() if alpha is None else sm.families.NegativeBinomial(alpha=alpha)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sm.GLM(y, X, family=famille).fit(maxiter=200)


def choisir_loi(y: np.ndarray, X0: np.ndarray, seuil: float) -> tuple[float | None, float]:
    """(alpha, déviance/ddl) du modèle sans indicateur : alpha None = Poisson ; sinon binomiale négative, alpha estimé par
    maximum de vraisemblance sur ce modèle et gardé pour le modèle avec indicateur."""
    r = _ajuste(y, X0, None)
    ratio = float(r.deviance / max(r.df_resid, 1))
    if ratio <= seuil:
        return None, ratio
    opt = optimize.minimize_scalar(lambda la: -_ajuste(y, X0, math.exp(la)).llf, bounds=(math.log(1e-4), math.log(50.0)),
                                   method="bounded", options={"xatol": 1e-4})
    return float(math.exp(opt.x)), ratio


def tester(y: pd.Series, X: pd.DataFrame, z: np.ndarray, par: dict) -> dict:
    """Test du rapport de vraisemblance (1 ddl) de l'indicateur `z` ajouté au modèle de base, sur l'échantillon commun."""
    ok = X.notna().all(axis=1).to_numpy() & np.isfinite(z) & y.notna().to_numpy()
    n = int(ok.sum())
    if n < par["min_observations"]:
        return {"testable": False, "n_obs": n, "motif": f"{n} observations communes (< {par['min_observations']})"}
    yy, X0, zz = y.to_numpy(float)[ok], X.to_numpy(float)[ok], z[ok]
    sd = float(np.std(zz, ddof=1))
    if yy.sum() <= 0 or not sd > 0:
        return {"testable": False, "n_obs": n, "motif": "série cible nulle ou indicateur constant"}
    alpha, ratio = choisir_loi(yy, X0, par["seuil_surdispersion"])
    r0 = _ajuste(yy, X0, alpha)
    r1 = _ajuste(yy, np.column_stack([X0, zz]), alpha)
    lr = max(0.0, 2.0 * float(r1.llf - r0.llf))
    b, se = float(r1.params[-1]), float(r1.bse[-1])
    return {"testable": True, "n_obs": n, "motif": "", "loi": "poisson" if alpha is None else "binomiale_negative",
            "deviance_ddl": ratio, "alpha": alpha, "p": float(stats.chi2.sf(lr, 1)), "lr": lr, "coef": b,
            "ecart_type_indicateur": sd, "rapport_taux": math.exp(b * sd),
            "ic_bas": math.exp((b - 1.959964 * se) * sd), "ic_haut": math.exp((b + 1.959964 * se) * sd),
            "debut": str(y.index[ok][0]), "fin": str(y.index[ok][-1])}


def matrice_horizon(y: pd.Series, h: int, par: dict) -> pd.DataFrame:
    """Matrice du modèle direct à l'horizon h (ligne = mois visé t) : seulement de l'information connue en t - h.
    Chaque lag propre devient max(lag, h) (dernier compte connu) ; les colonnes identiques sont fusionnées."""
    X = matrice_base(y, {**par, "retards_propres": []})
    ly = np.log1p(y)
    for lag in sorted({max(int(r), h) for r in par["retards_propres"]}):
        X[f"lag_{lag}"] = ly.shift(lag)
    return X


def _predire(r, X: np.ndarray) -> float:
    return math.exp(float(np.clip(X @ np.asarray(r.params), -20.0, 20.0)))


def hors_echantillon(y: pd.Series, x: pd.Series, retard: int, decalage: int, par: dict) -> dict:
    """Origine glissante annuelle (fin décembre Y-1), prévision DIRECTE : un modèle par horizon h de 1 à 12, sans et avec
    l'indicateur, erreur absolue moyenne. Aux horizons h > `retard`, l'indicateur n'est pas connu à l'origine : il est
    neutre (les deux prévisions sont celles du modèle sans indicateur).

    `divergent` : une erreur moyenne supérieure au plus grand compte mensuel observé ; le gain est alors non exploitable
    (`gain` = None)."""
    z = aligner(x, y.index, retard + decalage)
    he = par["hors_echantillon"]
    obs, sans, avec, origines, previsions = [], [], [], [], []
    for an in sorted(set(y.index.year)):
        debut = pd.Period(f"{an}-01", freq="M")
        if debut not in y.index:
            continue
        o = y.index.get_loc(debut)
        p0, p1 = [], []
        for h in range(1, min(he["horizon_max_mois"], len(y) - o) + 1):
            t = o + h - 1
            X = matrice_horizon(y, h, par)
            ok = X.notna().all(axis=1).to_numpy() & np.isfinite(z)
            ok[o:] = False
            if ok.sum() < par["min_observations"]:
                break
            yy, X0, zz = y.to_numpy(float)[ok], X.to_numpy(float)[ok], z[ok]
            if yy.sum() <= 0 or not np.std(zz) > 0:
                break
            alpha, _ = choisir_loi(yy, X0, par["seuil_surdispersion"])
            ligne = X.to_numpy(float)[t]
            p0.append(_predire(_ajuste(yy, X0, alpha), ligne))
            if h <= retard and np.isfinite(z[t]):
                p1.append(_predire(_ajuste(yy, np.column_stack([X0, zz]), alpha), np.append(ligne, z[t])))
            else:
                p1.append(p0[-1])
        if len(p0) == 0 or len(p0) < min(he["horizon_max_mois"], len(y) - o):
            continue
        obs += list(y.to_numpy(float)[o:o + len(p0)])
        sans += p0
        avec += p1
        origines.append(int(an))
        previsions.append({"origine": int(an), "sans": p0, "avec": p1})
    res = {"gain": None, "mae_sans": None, "mae_avec": None, "divergent": False, "origines": origines,
           "previsions": previsions}
    if len(origines) >= he["min_origines"]:
        o_ = np.array(obs)
        m0, m1 = float(np.mean(np.abs(o_ - sans))), float(np.mean(np.abs(o_ - avec)))
        div = bool(max(m0, m1) > float(y.max()))
        res.update({"mae_sans": m0, "mae_avec": m1, "divergent": div, "gain": None if div else m0 - m1})
    return res


def dates_imputees(aap: pd.DataFrame, par: dict) -> tuple[pd.DataFrame, dict]:
    """Étude A : pour une source dont plus de `part_max` des dates d'ouverture tombent le jour conventionnel (1er janvier),
    les appels datés de ce jour sont retirés. Renvoie (catalogue filtré, bilan par source). B1 garde tout."""
    r = par["dates_imputees"]
    d = pd.to_datetime(aap["date_ouverture"])
    conv = (d.dt.month == r["mois"]) & (d.dt.day == r["jour"])
    src = aap["source"].astype(str)
    bilan, retirer = {}, pd.Series(False, index=aap.index)
    for s in sorted(src.unique()):
        m = src == s
        n, n_dates, n_conv = int(m.sum()), int(d[m].notna().sum()), int(conv[m].sum())
        part = n_conv / n_dates if n_dates else None
        applique = part is not None and part > r["part_max"]
        if applique:
            retirer |= m & conv
        bilan[s] = {"n_appels": n, "n_dates": n_dates, "n_1er_janvier": n_conv, "part_1er_janvier": part,
                    "n_retires_etude_a": n_conv if applique else 0}
    return aap[~retirer], bilan


def etude_a(series: list[dict], indicateurs: list[dict], par: dict) -> list[dict]:
    """Un test par cible x indicateur x retard, puis correction BH sur l'ensemble et verdict."""
    tests = []
    for s in series:
        for ind in indicateurs:
            for L in par["retards_mois"]:
                t = {"etude": "A", "cible": s["cible"], "origine": s["origine"], "famille": s["famille"],
                     "indicateur": ind["id"], "retard_mois": L, "decalage_publication_mois": ind["decalage_publication"]}
                y = s["y"]
                if y is None:
                    motif = (f"{s['mois_actifs']} mois avec au moins un appel (< {par['min_mois_actifs_famille']})"
                             if s["famille"] else "aucun appel daté")
                    tests.append({**t, "testable": False, "motif": motif, "n_obs": 0})
                    continue
                X = matrice_base(y, par)
                k = ind["decalage_publication"]
                res = tester(y, X, aligner(ind["x"], y.index, L + k), par)
                t.update(res)
                if res["testable"]:
                    plac = tester(y, X, aligner(ind["x"], y.index, -L), par)     # période de référence t + L (futur)
                    hs = hors_echantillon(y, ind["x"], L, k, par)
                    t.update({"placebo_p": plac.get("p"), "placebo_rapport_taux": plac.get("rapport_taux"),
                              "placebo_n_obs": plac["n_obs"], "gain_hors_echantillon": hs["gain"],
                              "mae_sans": hs["mae_sans"], "mae_avec": hs["mae_avec"], "n_origines": len(hs["origines"])})
                    t["hors_echantillon_divergent"] = hs["divergent"]
                tests.append(t)
    q = q_bh([t.get("p") for t in tests], par["seuil_fdr"])
    for t, qq in zip(tests, q):
        gain = t.get("gain_hors_echantillon")
        t["q_bh"] = qq
        t["verdict"] = verdict(t["testable"], qq, par["seuil_fdr"], t.get("placebo_p"), par["seuil_placebo"],
                               gain is not None and gain > 0)
        t["alerte_artefact"] = bool(t["origine"] == par["origine_controle_negatif"] and np.isfinite(qq) and qq <= par["seuil_fdr"])
    return tests


# ---------------------------------------------------------------------------------------------------------------
# Étude B : signal et cibles

def signal_familles(variations: pd.DataFrame, correspondances: dict, famille_de: dict) -> pd.DataFrame:
    """Famille x année Y : somme des CP du PLF Y / somme des CP de la LFI Y-1 - 1 (moyenne pondérée par la LFI Y-1),
    sur les programmes des dispositifs de la famille, chaque programme compté une fois par famille."""
    progs: dict[str, set] = {}
    for did, e in correspondances.items():
        fam = famille_de.get(did)
        if fam and e.get("programmes"):
            progs.setdefault(fam, set()).update(str(p) for p in e["programmes"])
    v = variations[variations["var_cp"].notna()]
    lignes = []
    for fam, pp in sorted(progs.items()):
        for an, g in v[v["programme_code"].astype(str).isin(pp)].groupby("annee"):
            base = float(g["cp_base"].sum())
            if base > 0:
                lignes.append({"famille": fam, "annee": int(an), "signal": float(g["cp_cible"].sum()) / base - 1.0,
                               "n_programmes": int(len(g))})
    return pd.DataFrame(lignes, columns=["famille", "annee", "signal", "n_programmes"])


def cible_appels(aap: pd.DataFrame, familles: list[str], date_collecte, par: dict) -> pd.DataFrame:
    """Nombre d'appels nationaux et régionaux ouverts par famille et par année COMPLÈTE (l'année de la première ouverture
    collectée, si elle ne commence pas en janvier, et l'année de collecte non révolue sont exclues)."""
    a = aap[aap["source"].astype(str).isin(par["sources_appels"])].copy()
    a["d"] = pd.to_datetime(a["date_ouverture"])
    a = a[a["d"].notna()]
    debut, fin = par["annees_appels"]
    premier = a["d"].min()
    debut = max(debut, premier.year + (premier.month > 1))
    fin = min(fin, (dernier_mois_complet(date_collecte) + 1).year - 1)
    annees = range(debut, fin + 1)
    c = a.groupby([a["famille"].astype("string").fillna("autre"), a["d"].dt.year]).size()
    return pd.DataFrame([{"famille": f, "annee": y, "cible": float(c.get((f, y), 0))} for f in familles for y in annees],
                        columns=["famille", "annee", "cible"])


def cible_montants(panel: pd.DataFrame, par: dict) -> pd.DataFrame:
    """Variation log des montants par famille, Y contre Y-1, sur les seuls dispositifs complets les deux années."""
    debut, fin = par["annees_montants"]
    p = panel[panel["complete"].astype(bool) & panel["annee"].between(debut, fin)]
    p = p[["dispositif_id", "famille", "annee", "montant"]]
    avant = p[["dispositif_id", "annee", "montant"]].assign(annee=lambda d: d["annee"] + 1)
    m = p.merge(avant, on=["dispositif_id", "annee"], suffixes=("", "_avant"))
    g = m.groupby(["famille", "annee"])[["montant", "montant_avant"]].sum()
    g = g[(g["montant"] > 0) & (g["montant_avant"] > 0)]
    out = (np.log(g["montant"]) - np.log(g["montant_avant"])).rename("cible").reset_index()
    return out.astype({"annee": int})


# ---------------------------------------------------------------------------------------------------------------
# Étude B : estimation à effets fixes

def coef_effets_fixes(y: np.ndarray, x: np.ndarray, familles: np.ndarray, annees: np.ndarray, loi: str) -> float:
    """Coefficient de x avec effets fixes famille et année ; NaN si x n'est pas identifié."""
    D = np.column_stack([pd.get_dummies(familles).to_numpy(float),
                         pd.get_dummies(annees).to_numpy(float)[:, 1:]])
    res = x - D @ np.linalg.lstsq(D, x, rcond=None)[0]
    if not float(res @ res) > 1e-12:
        return float("nan")
    if loi == "ols":
        ry = y - D @ np.linalg.lstsq(D, y, rcond=None)[0]
        return float(res @ ry / (res @ res))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            r = sm.GLM(y, np.column_stack([D, x]), family=sm.families.Poisson()).fit(maxiter=100)
        except (ValueError, np.linalg.LinAlgError):
            return float("nan")
    return float(r.params[-1])


def permutation_p(y, x, familles, annees, loi: str, n: int, graine: int) -> float:
    """p bilatérale : x permuté entre les années à l'intérieur de chaque famille."""
    obs = coef_effets_fixes(y, x, familles, annees, loi)
    if not np.isfinite(obs):
        return float("nan")
    rng = np.random.default_rng(graine)
    groupes = [np.flatnonzero(familles == f) for f in np.unique(familles)]
    extremes = valides = 0
    for _ in range(n):
        xp = x.copy()
        for g in groupes:
            xp[g] = x[rng.permutation(g)]
        b = coef_effets_fixes(y, xp, familles, annees, loi)
        if np.isfinite(b):
            valides += 1
            extremes += abs(b) >= abs(obs) - 1e-12
    return float((1 + extremes) / (1 + valides))


def bootstrap_familles(y, x, familles, annees, loi: str, n: int, graine: int, niveau: float) -> tuple[float, float]:
    """IC percentile : familles tirées avec remise (une famille tirée deux fois a deux effets fixes distincts)."""
    rng = np.random.default_rng(graine)
    groupes = [np.flatnonzero(familles == f) for f in np.unique(familles)]
    bs = []
    for _ in range(n):
        tir = rng.integers(0, len(groupes), len(groupes))
        idx = np.concatenate([groupes[i] for i in tir])
        fam = np.concatenate([np.full(len(groupes[i]), j) for j, i in enumerate(tir)])
        b = coef_effets_fixes(y[idx], x[idx], fam, annees[idx], loi)
        if np.isfinite(b):
            bs.append(b)
    if not bs:
        return float("nan"), float("nan")
    a = (1 - niveau) / 2
    return float(np.quantile(bs, a)), float(np.quantile(bs, 1 - a))


def _echantillon(dep: pd.DataFrame, reg: pd.DataFrame, loi: str) -> pd.DataFrame:
    """Jointure (famille, année) de `dep` (colonne `dep`) et `reg` (colonne `x`) ; en Poisson, familles sans appel retirées."""
    d = dep.merge(reg, on=["famille", "annee"]).dropna(subset=["dep", "x"]).sort_values(["famille", "annee"])
    if loi == "poisson" and len(d):
        d = d[d.groupby("famille")["dep"].transform("sum") > 0]
    return d.reset_index(drop=True)


def _assez(d: pd.DataFrame, par: dict) -> bool:
    return d["famille"].nunique() >= par["min_familles"] and d["annee"].nunique() >= par["min_annees"]


def _arrays(d: pd.DataFrame):
    return d["dep"].to_numpy(float), d["x"].to_numpy(float), d["famille"].to_numpy(str), d["annee"].to_numpy(int)


def _simple(d: pd.DataFrame, loi: str, par: dict, graine: int) -> dict:
    """Coefficient et p de permutation d'un contrôle (placebo ou causalité inverse)."""
    base = {"n_obs": int(len(d)), "n_familles": int(d["famille"].nunique()), "n_annees": int(d["annee"].nunique())}
    if not _assez(d, par):
        return {**base, "testable": False, "coef": None, "p": None}
    a = _arrays(d)
    return {**base, "testable": True, "coef": coef_effets_fixes(*a, loi), "p": permutation_p(*a, loi, par["permutations"], graine)}


def test_b(nom: str, cible: pd.DataFrame, signal: pd.DataFrame, loi: str, par: dict, graine: int) -> dict:
    dep = cible.rename(columns={"cible": "dep"})
    sig = signal[["famille", "annee", "signal"]].rename(columns={"signal": "x"})
    d = _echantillon(dep, sig, loi)
    t = {"etude": "B", "cible": nom, "indicateur": "variation_cp_plf_contre_lfi", "loi": loi, "n_obs": int(len(d)),
         "n_familles": int(d["famille"].nunique()), "n_annees": int(d["annee"].nunique()),
         "familles": sorted(d["famille"].unique()), "annees": sorted(int(a) for a in d["annee"].unique())}
    if not _assez(d, par):
        return {**t, "testable": False,
                "motif": f"{t['n_familles']} familles et {t['n_annees']} années (minimum {par['min_familles']} et {par['min_annees']})"}
    a = _arrays(d)
    b = coef_effets_fixes(*a, loi)
    if not np.isfinite(b):
        return {**t, "testable": False, "motif": "signal non identifié avec les effets fixes"}
    bas, haut = bootstrap_familles(*a, loi, par["bootstrap"], graine, par["niveau_ic"])
    sd = float(np.std(a[1], ddof=1))
    t.update({"testable": True, "motif": "", "coef": b, "ic_bas": bas, "ic_haut": haut, "ecart_type_indicateur": sd,
              "p": permutation_p(*a, loi, par["permutations"], graine)})
    if loi == "poisson":
        t["rapport_taux"] = math.exp(b * sd)
    annees = t["annees"]
    moities = []
    for part in (annees[:len(annees) // 2], annees[len(annees) // 2:]):
        e = d[d["annee"].isin(part)]
        if loi == "poisson":
            e = e[e.groupby("famille")["dep"].transform("sum") > 0]
        moities.append(coef_effets_fixes(*_arrays(e), loi) if len(e) else float("nan"))
    t["coef_premiere_moitie"], t["coef_seconde_moitie"] = moities
    t["signe_stable"] = bool(np.isfinite(moities).all() and moities[0] * moities[1] > 0)
    decale = sig.assign(annee=sig["annee"] - 1)                      # placebo : signal de Y+1
    plac = _simple(_echantillon(dep, decale, loi), loi, par, graine)
    t.update({"placebo_coef": plac["coef"], "placebo_p": plac["p"], "placebo_n_obs": plac["n_obs"]})
    return t


def causalite_inverse(montants: pd.DataFrame, signal: pd.DataFrame, par: dict, graine: int) -> dict:
    """signal(Y) expliqué par la variation des montants versés en Y-1."""
    dep = signal[["famille", "annee", "signal"]].rename(columns={"signal": "dep"})
    reg = montants.assign(annee=montants["annee"] + 1).rename(columns={"cible": "x"})
    r = _simple(_echantillon(dep, reg, "ols"), "ols", par, graine)
    r["alerte"] = bool(r["testable"] and r["p"] is not None and r["p"] < par["seuil_placebo"])
    return r


def etude_b(signal: pd.DataFrame, appels: pd.DataFrame, montants: pd.DataFrame, par: dict, graine: int) -> dict:
    tests = [test_b("B1_nombre_appels", appels, signal, "poisson", par, graine),
             test_b("B2_variation_montants", montants, signal, "ols", par, graine)]
    q = q_bh([t.get("p") for t in tests], par["seuil_fdr"])
    for t, qq in zip(tests, q):
        t["q_bh"] = qq
        t["verdict"] = verdict(t["testable"], qq, par["seuil_fdr"], t.get("placebo_p"), par["seuil_placebo"],
                               t.get("signe_stable"))
    return {"tests": tests, "causalite_inverse": causalite_inverse(montants, signal, par, graine)}


# ---------------------------------------------------------------------------------------------------------------
# Sorties

def _fr(v: float) -> str:
    return f"{v:+.3f}".replace(".", ",")


def mention(modele: str, gain: float | None = None, divergent: bool = False) -> str:
    if divergent:
        return modele.format(fiabilite="non exploitable (prévisions hors échantillon divergentes)")
    fiab = "non applicable" if gain is None or not np.isfinite(gain) else (
        f"gain hors échantillon de {_fr(gain)} appel par mois (erreur absolue moyenne)")
    return modele.format(fiabilite=fiab)


def _propre(o):
    """Objet sérialisable en JSON strict : NaN et infinis -> null."""
    if isinstance(o, dict):
        return {str(k): _propre(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_propre(v) for v in o]
    if isinstance(o, (bool, np.bool_)):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, (float, np.floating)):
        return float(o) if np.isfinite(o) else None
    return o


def _compte_verdicts(tests: list[dict]) -> dict:
    return {v: sum(t["verdict"] == v for t in tests) for v in (DETECTE, FRAGILE, AUCUN, NON_TESTABLE)}


def resume_phrase(tests: list[dict]) -> str:
    n = sum(t["testable"] for t in tests)
    d, f = (sum(t["verdict"] == v for t in tests) for v in (DETECTE, FRAGILE))
    tete = "Aucune antériorité prédictive détectée" if d == 0 else f"Antériorité prédictive détectée dans {d} test(s)"
    if f:
        tete += f", {f} signal(aux) fragile(s)"
    return f"{tete} ({n} tests évaluables, {len(tests) - n} non testables)."


def executer(dossier: Path, panel: Path | None = None, collecte_base: Path | None = None,
             version_collecte: str | None = None, sortie: Path | None = None) -> Path:
    """Calcule les deux études pour le dossier de résultats `dossier` et y écrit `causalite.json` et
    `causalite_tests.parquet` (ou dans `sortie`)."""
    from frstrat import budget_etat, dispositifs
    from frstrat.collecte import lecture

    cfg = charger_reglages()
    meta = Path(dossier) / "meta.json"
    vc = version_collecte or (json.loads(meta.read_text(encoding="utf-8")).get("version_collecte") if meta.is_file() else None)
    manifeste = lecture.manifest(vc, collecte_base)
    vc = manifeste.get("version", vc)
    aap = lecture.load("aap", vc, collecte_base)
    ctx = lecture.load("contexte_long", vc, collecte_base)
    chemin_panel = Path(panel or PROCESSED / "panel.parquet")
    panel_t = pd.read_parquet(chemin_panel)

    par_a = cfg["etude_a"]
    fin = dernier_mois_complet(manifeste["date"])
    aap_a, imputees = dates_imputees(aap, par_a)
    series = series_aap(aap_a, fin, par_a)
    inds = indicateurs_mensuels(ctx, par_a)
    a = etude_a(series, inds, par_a)

    famille_de = {r["id"]: r["famille"] for r in dispositifs.load()}
    famille_de.update(dict(zip(panel_t["dispositif_id"], panel_t["famille"])))
    signal = signal_familles(budget_etat.variations_programmes(lecture.load("budget_etat", vc, collecte_base)),
                             budget_etat.charger_correspondances(), famille_de)
    par_b = cfg["etude_b"]
    appels = cible_appels(aap, sorted(signal["famille"].unique()), manifeste["date"], par_b)
    b = etude_b(signal, appels, cible_montants(panel_t, par_b), par_b, cfg["graine"])

    modele = cfg["mention"]
    for t in a:
        t["mention"] = mention(modele, t.get("gain_hors_echantillon"), t.get("hors_echantillon_divergent", False))
    for t in b["tests"]:
        t["mention"] = mention(modele)
    b["causalite_inverse"]["mention"] = mention(modele)
    neg = [t for t in a if t["origine"] == par_a["origine_controle_negatif"]]
    res = {
        "regle": cfg["regle"], "statut": cfg["statut"], "version_collecte": vc, "date_collecte": manifeste["date"],
        "dernier_mois_complet": str(fin), "sha256_panel": hashlib.sha256(chemin_panel.read_bytes()).hexdigest(),
        "affichage_seulement": True, "mention": mention(modele), "resume": resume_phrase(a + b["tests"]),
        "dates_imputees": imputees,
        "etude_a": {"mention": mention(modele), "n_tests": len(a), "n_testables": sum(t["testable"] for t in a),
                    "verdicts": _compte_verdicts(a),
                    "indicateurs": [{"id": i["id"], "libelle": i["libelle"],
                                     "decalage_publication_mois": i["decalage_publication"]} for i in inds],
                    "series": [{"cible": s["cible"], "sources_datees": s["sources_datees"],
                                "debut": None if s["y"] is None else str(s["y"].index[0]),
                                "n_mois": 0 if s["y"] is None else len(s["y"]),
                                "n_appels": None if s["y"] is None else int(s["y"].sum()),
                                "mois_actifs": s.get("mois_actifs")} for s in series],
                    "tests": a},
        "controle_negatif": {"mention": mention(modele), "origine": par_a["origine_controle_negatif"],
                             "n_testables": sum(t["testable"] for t in neg),
                             "n_p_nominale_sous_0_05": sum(t.get("p", 1.0) < 0.05 for t in neg),
                             "n_alertes_artefact": sum(t["alerte_artefact"] for t in neg),
                             "alertes": [{k: t[k] for k in ("indicateur", "retard_mois", "q_bh", "rapport_taux", "verdict")}
                                         for t in neg if t["alerte_artefact"]]},
        "etude_b": {"mention": mention(modele), "n_tests": len(b["tests"]), "verdicts": _compte_verdicts(b["tests"]),
                    "signal": signal.to_dict("records"), **b},
    }
    out_dir = Path(sortie or dossier)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "causalite.json"
    out.write_text(json.dumps(_propre(res), ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    table = pd.DataFrame([{k: v for k, v in t.items() if k not in ("familles", "annees")} for t in a + b["tests"]])
    table.to_parquet(out_dir / "causalite_tests.parquet", index=False)
    print(f"Écrit : {out}")
    print("Étude A :", len(a), "tests", res["etude_a"]["verdicts"])
    print("Étude B :", len(b["tests"]), "tests", res["etude_b"]["verdicts"])
    return out


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(prog="python -m frstrat.causalite", description="Étude de causalité (HF-109).")
    ap.add_argument("--version", default=None, help="version des résultats (results/fr/CURRENT par défaut)")
    ap.add_argument("--panel", default=None, help="panel de la stratégie (data/fr/processed/panel.parquet par défaut)")
    ap.add_argument("--out", default=None, help="dossier de sortie (results/fr/<version> par défaut)")
    args = ap.parse_args(argv)
    version = args.version or (RESULTS / "CURRENT").read_text(encoding="utf-8").strip().rstrip(".")
    return executer(RESULTS / version, panel=args.panel, sortie=args.out)


if __name__ == "__main__":
    main()
