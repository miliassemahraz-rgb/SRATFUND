"""Robustesse du classement par Monte Carlo, et concordance entre classements (tau de Kendall).

À chaque tirage : poids ~ Dirichlet(concentration × poids centraux) et valeur de chaque critère tirée uniformément dans
[X_bas, X_haut] (valeur unique si les deux sont égaux). Sorties par option : rang médian, probabilité d'être dans le
top k, libellé « robuste » si P ≥ 0,7. Les ex æquo d'un tirage sont départagés par l'ordre des lignes.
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
                graine: int = GRAINE, methode: str = "promethee", seuil: float = SEUIL_ROBUSTE) -> pd.DataFrame:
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
    out.attrs.update({"n": n, "top_k": k, "concentration": concentration, "graine": graine, "methode": methode})
    return out
