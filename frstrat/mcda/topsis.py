"""TOPSIS : normalisation vectorielle, solutions idéale et anti-idéale, coefficient de proximité.

`r_ij = x_ij / √Σ_i x_ij²` ; `v_ij = w_j r_ij` ; `S+_i`, `S−_i` = distances euclidiennes à l'idéal et à l'anti-idéal
(meilleure / pire valeur de chaque critère selon son sens) ; `C_i = S−_i / (S+_i + S−_i)`.
Valeur manquante : le critère est écarté pour l'option et ses poids sont renormalisés sur les critères disponibles.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import rankdata


def coefficients(X, poids, sens) -> np.ndarray:
    X = np.asarray(X, dtype=float)
    w = np.asarray(poids, dtype=float)
    sens = np.asarray(sens, dtype=float)
    norme = np.sqrt(np.nansum(X ** 2, axis=0))
    r = X / np.where(norme > 0, norme, 1.0)
    ideal = np.where(sens > 0, np.nanmax(r, axis=0), np.nanmin(r, axis=0))
    anti = np.where(sens > 0, np.nanmin(r, axis=0), np.nanmax(r, axis=0))
    ok = ~np.isnan(r)
    wp = (w * ok).sum(axis=1, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        wn = np.where(wp > 0, w * ok / wp, 0.0)               # poids renormalisés par option
    r0 = np.where(ok, r, 0.0)
    sp = np.sqrt((((r0 - np.where(ok, ideal, 0.0)) * wn) ** 2).sum(axis=1))
    sm = np.sqrt((((r0 - np.where(ok, anti, 0.0)) * wn) ** 2).sum(axis=1))
    with np.errstate(divide="ignore", invalid="ignore"):
        c = np.where(sp + sm > 0, sm / (sp + sm), 0.0)
    return np.where(wp[:, 0] > 0, c, np.nan)


def classer(X, poids, sens) -> dict[str, np.ndarray]:
    X = np.asarray(X, dtype=float)
    c = coefficients(X, poids, sens)
    return {"c": c, "rang": rankdata(-np.nan_to_num(c, nan=-1.0), method="min").astype(int),
            "criteres_manquants": np.isnan(X).sum(axis=1).astype(int)}
