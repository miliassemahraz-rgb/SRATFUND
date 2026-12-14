"""Poids d'entropie de Shannon (poids objectifs, contrôle des poids AHP).

Normalisation min-max dans le bon sens (un critère de coût est retourné), `p_ij = r_ij / Σ_i r_ij`,
`e_j = −(1 / ln m) Σ p_ij ln p_ij`, divergence `d_j = 1 − e_j`, poids `w_j = d_j / Σ d`. Une colonne constante n'informe
pas : divergence 0, poids 0. Les valeurs manquantes sont ignorées colonne par colonne.
"""
from __future__ import annotations

import numpy as np


def normaliser(X, sens) -> np.ndarray:
    X = np.asarray(X, dtype=float)
    sens = np.asarray(sens, dtype=float)
    mn, mx = np.nanmin(X, axis=0), np.nanmax(X, axis=0)
    etendue = np.where(mx > mn, mx - mn, np.nan)
    r = np.where(sens > 0, (X - mn) / etendue, (mx - X) / etendue)
    return np.where(np.isnan(etendue) & ~np.isnan(X), 0.0, r)      # colonne constante : toutes à 0


def detail(X, sens) -> dict[str, np.ndarray]:
    r = normaliser(X, sens)
    m_j = np.sum(~np.isnan(r), axis=0)
    somme = np.nansum(r, axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        p = r / somme
        plogp = np.where(p > 0, p * np.log(p), 0.0)
        e = -np.nansum(plogp, axis=0) / np.log(m_j)
    e = np.where((somme > 0) & (m_j > 1), e, 1.0)               # colonne sans information : entropie maximale
    d = np.clip(1.0 - e, 0.0, None)
    return {"entropie": e, "divergence": d}


def poids(X, sens) -> np.ndarray:
    d = detail(X, sens)["divergence"]
    s = d.sum()
    return d / s if s > 0 else np.full(len(d), 1.0 / len(d))
