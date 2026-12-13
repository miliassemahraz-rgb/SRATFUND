"""Lissage exponentiel (SES, Holt amorti) sur les aides par priorité (H-37).

Module exploratoire : non retenu par le test d'adoption ; un score n'établit
aucun lien de cause à effet. Calcul pur en numpy sur une matrice
priorités x années ; aucun appel à C (`run.forecast`, `backtest.run_backtest`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import models as M

YEARS = tuple(range(2021, 2027))
GRID_AB = tuple(round(0.1 * i, 1) for i in range(1, 10))
GRID_PHI = (0.8, 0.9, 0.98)
MIN_YEARS = 3


def ses(Y: np.ndarray, alpha: float) -> tuple[np.ndarray, np.ndarray]:
    """SES : l_0 = y_0 ; erreurs à un pas pour t = 1…T-1. Renvoie (niveau final, erreurs)."""
    Y = np.asarray(Y, dtype=float)
    level = Y[:, 0].copy()
    errs = []
    for t in range(1, Y.shape[1]):
        errs.append(Y[:, t] - level)
        level = alpha * Y[:, t] + (1 - alpha) * level
    return level, np.column_stack(errs)


def holt(Y: np.ndarray, alpha: float, beta: float, phi: float):
    """Holt amorti : l_0 = y_0, b_0 = y_1 - y_0 ; erreurs pour t = 2…T-1."""
    Y = np.asarray(Y, dtype=float)
    level = Y[:, 0].copy()
    trend = Y[:, 1] - Y[:, 0]
    errs = []
    for t in range(1, Y.shape[1]):
        f = level + phi * trend
        if t >= 2:
            errs.append(Y[:, t] - f)
        new = alpha * Y[:, t] + (1 - alpha) * f
        trend = beta * (new - level) + (1 - beta) * phi * trend
        level = new
    return level, trend, np.column_stack(errs)


def holt_forecast(level, trend, phi: float, h: int) -> np.ndarray:
    """level + (phi + … + phi^h) * trend."""
    return np.asarray(level) + sum(phi ** k for k in range(1, h + 1)) * np.asarray(trend)


def tune(Y: np.ndarray) -> dict:
    """Règle SES et Holt séparément sur la grille (somme des carrés ; égalité : premier)."""
    Y = np.asarray(Y, dtype=float)
    best_s, p_s = np.inf, None
    for a in GRID_AB:
        sse = float((ses(Y, a)[1] ** 2).sum())
        if sse < best_s - 1e-12:
            best_s, p_s = sse, {"alpha": a}
    best_h, p_h = np.inf, None
    for a in GRID_AB:
        for b in GRID_AB:
            for p in GRID_PHI:
                sse = float((holt(Y, a, b, p)[2] ** 2).sum())
                if sse < best_h - 1e-12:
                    best_h, p_h = sse, {"alpha": a, "beta": b, "phi": p}
    return {"ses": p_s, "holt": p_h, "sse_ses": best_s, "sse_holt": best_h}


def panel_from(aides: dict[int, pd.Series], years=YEARS, index=None) -> pd.DataFrame:
    """Matrice priorités x années de log1p(aides / 1e6), 0 si absent."""
    idx = set(index) if index is not None else set()
    for s in aides.values():
        idx |= set(s.index)
    idx = sorted(idx)
    cols = {t: np.log1p(aides[t].reindex(idx).fillna(0.0).astype(float) / 1e6) if t in aides
            else pd.Series(0.0, index=idx) for t in years}
    return pd.DataFrame(cols, index=pd.Index(idx))


def panel(index=None) -> pd.DataFrame:
    return panel_from({t: M.target(t) for t in YEARS}, index=index)


def eligible(P: pd.DataFrame, last: int) -> pd.Index:
    """Priorités avec au moins MIN_YEARS années financées (> 0) jusqu'à `last`."""
    cols = [c for c in P.columns if c <= last]
    return P.index[(P[cols] > 0).sum(axis=1) >= MIN_YEARS]
