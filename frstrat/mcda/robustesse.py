"""Robustesse du classement par Monte Carlo, et concordance entre classements (tau de Kendall).

À chaque tirage : poids ~ Dirichlet(concentration × poids centraux) et valeur de chaque critère tirée uniformément dans
[X_bas, X_haut] (valeur unique si les deux sont égaux). Sorties par option : rang médian, probabilité d'être dans le
top k, libellé « robuste » si P ≥ 0,7. Les ex æquo d'un tirage sont départagés par l'ordre des lignes.

Paliers (HF-82, en complément de la règle ci-dessus, qui reste inchangée) : à partir des mêmes rangs simulés, P(top 20) et
P(top 40) donnent le palier A (P(top 20) ≥ 0,7), B (P(top 40) ≥ 0,7) ou C ; `palier` est vide quand le groupe compte
au plus autant d'options que le niveau A (le palier ne départagerait rien).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import kendalltau

from frstrat.mcda import promethee, topsis

SEUIL_ROBUSTE = 0.7
GRAINE = 20261214


def kendall(r1, r2) -> float:
    """Tau-b de Kendall entre deux classements (ou deux séries de scores) de mêmes options."""
    a, b = np.asarray(r1, float), np.asarray(r2, float)
    if a.shape != b.shape or a.ndim != 1:
        raise ValueError("Les deux classements doivent porter sur les mêmes options (même longueur).")
    return float(kendalltau(a, b).statistic)


def monte_carlo(X_bas, X_haut, poids, sens, n: int = 2000, concentration: float = 50.0, top_k: int = 10,
                graine: int = GRAINE, methode: str = "promethee", seuil: float = SEUIL_ROBUSTE,
                paliers: dict | None = None, seuil_palier: float = SEUIL_ROBUSTE) -> pd.DataFrame:
    """`paliers` : {« A »: 20, « B »: 40} (rang maximal de chaque palier, du plus exigeant au plus large) ; ajoute les
    colonnes `p_top_<rang>` et `palier`. Sans `paliers`, sortie identique à celle d'avant."""
    if methode not in ("promethee", "topsis"):
        raise ValueError(f"méthode inconnue « {methode} » (attendu : promethee, topsis).")
    index = X_bas.index if isinstance(X_bas, pd.DataFrame) else None
    bas, haut = np.asarray(X_bas, float), np.asarray(X_haut, float)
    w0, sens = np.asarray(poids, float), np.asarray(sens, float)
    centre = (bas + haut) / 2
    q, p = promethee.seuils_defaut(centre)             # seuils fixés une fois, sur les valeurs centrales
    alpha = np.maximum(concentration * w0, 1e-3)
    rng = np.random.default_rng(graine)
    nopt = bas.shape[0]
    k = min(top_k, nopt)
    rangs = np.empty((n, nopt), dtype=int)
    for t in range(n):
        w = rng.dirichlet(alpha)
        X = bas + rng.random(bas.shape) * (haut - bas)
        if methode == "promethee":
            score = promethee.flux(X, w, sens, q, p)
        else:
            score = np.nan_to_num(topsis.coefficients(X, w, sens), nan=-1.0)
        ordre = np.argsort(-score, kind="stable")
        rangs[t, ordre] = np.arange(1, nopt + 1)
    p_top = (rangs <= k).mean(axis=0)
    out = pd.DataFrame({"rang_median": np.median(rangs, axis=0),
                        "rang_p10": np.quantile(rangs, 0.10, axis=0), "rang_p90": np.quantile(rangs, 0.90, axis=0),
                        "p_top_k": p_top,
                        "label": np.where(p_top >= seuil, "robuste", "non robuste")}, index=index)
    if paliers:
        out = out.join(_paliers(rangs, paliers, seuil_palier, index))
    out.attrs.update({"n": n, "top_k": k, "concentration": concentration, "graine": graine, "methode": methode})
    return out


def _paliers(rangs: np.ndarray, niveaux: dict, seuil: float, index) -> pd.DataFrame:
    """Colonnes `p_top_<k>` (k = rang maximal de chaque palier) et `palier` : le premier palier (dans l'ordre des rangs
    croissants) dont P(top k) atteint `seuil`, sinon « C » ; vide si le groupe n'a pas plus d'options que le premier niveau."""
    nopt = rangs.shape[1]
    ordre = sorted(niveaux.items(), key=lambda kv: kv[1])
    cols = {f"p_top_{k}": (rangs <= k).mean(axis=0) for _, k in ordre}
    palier = np.full(nopt, "C", dtype=object)
    for nom, k in reversed(ordre):
        palier = np.where(cols[f"p_top_{k}"] >= seuil, nom, palier)
    if nopt <= ordre[0][1]:
        palier = np.full(nopt, None, dtype=object)
    return pd.DataFrame({**cols, "palier": palier}, index=index)
