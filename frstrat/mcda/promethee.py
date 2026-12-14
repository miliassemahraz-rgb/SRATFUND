"""PROMETHEE II : fonction de préférence linéaire (type V) avec seuils q (indifférence) et p (préférence).

`P_j(a, b) = 0` si `d ≤ q`, `1` si `d ≥ p`, `(d − q) / (p − q)` entre les deux, où `d = sens_j · (x_aj − x_bj)`.
`π(a, b) = Σ_j w_j P_j(a, b)` ; `φ+(a) = moyenne_b π(a, b)`, `φ−(a) = moyenne_b π(b, a)`, `φ = φ+ − φ−`.
Valeur manquante : pour une paire dont l'une des options n'a pas la valeur du critère, la préférence sur ce critère est
comptée 0 et le poids est renormalisé sur les critères disponibles pour la paire.
Seuils par défaut : q = quantile 10 %, p = quantile 90 % des écarts absolus entre options, critère par critère.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import rankdata

QUANTILES = (0.10, 0.90)


def seuils_defaut(X, quantiles: tuple[float, float] = QUANTILES) -> tuple[np.ndarray, np.ndarray]:
    X = np.asarray(X, dtype=float)
    n, m = X.shape
    iu = np.triu_indices(n, 1)
    q, p = np.zeros(m), np.zeros(m)
    for j in range(m):
        e = np.abs(X[iu[0], j] - X[iu[1], j])
        e = e[~np.isnan(e)]
        if e.size:
            q[j], p[j] = np.quantile(e, quantiles[0]), np.quantile(e, quantiles[1])
    return q, np.maximum(p, q)


def preferences(X, poids, sens, q, p) -> np.ndarray:
    """Matrice π (n × n) avec gestion des valeurs manquantes par paire."""
    X = np.asarray(X, dtype=float)
    w = np.asarray(poids, dtype=float)
    d = (X[:, None, :] - X[None, :, :]) * np.asarray(sens, dtype=float)
    ok = ~np.isnan(d)
    d = np.where(ok, d, 0.0)
    larg = np.where(p > q, p - q, 1.0)
    P = np.where(d <= q, 0.0, np.where(d >= p, 1.0, (d - q) / larg))
    P = np.where(ok, P, 0.0)
    wp = (w * ok).sum(axis=2)
    pi = (P * w).sum(axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        pi = np.where(wp > 0, pi / wp, 0.0)
    np.fill_diagonal(pi, 0.0)
    return pi


def flux(X, poids, sens, q=None, p=None) -> np.ndarray:
    """φ net seul (rapide, pour les tirages Monte Carlo)."""
    X = np.asarray(X, dtype=float)
    n = X.shape[0]
    if q is None or p is None:
        q, p = seuils_defaut(X)
    pi = preferences(X, poids, sens, np.asarray(q, float), np.asarray(p, float))
    return (pi.sum(axis=1) - pi.sum(axis=0)) / (n - 1)


def classer(X, poids, sens, q=None, p=None) -> dict[str, np.ndarray]:
    X = np.asarray(X, dtype=float)
    n = X.shape[0]
    if q is None or p is None:
        q, p = seuils_defaut(X)
    pi = preferences(X, np.asarray(poids, float), sens, np.asarray(q, float), np.asarray(p, float))
    den = max(n - 1, 1)
    plus, moins = pi.sum(axis=1) / den, pi.sum(axis=0) / den
    phi = plus - moins
    return {"phi_plus": plus, "phi_moins": moins, "phi": phi,
            "rang": rankdata(-phi, method="min").astype(int),
            "criteres_manquants": np.isnan(X).sum(axis=1).astype(int), "q": np.asarray(q), "p": np.asarray(p)}
