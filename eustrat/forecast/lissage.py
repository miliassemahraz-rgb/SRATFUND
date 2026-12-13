"""Lissage exponentiel (SES, Holt amorti) sur les aides par priorité (H-37).

Module exploratoire : non retenu par le test d'adoption ; un score n'établit
aucun lien de cause à effet. Calcul pur en numpy sur une matrice
priorités x années ; aucun appel à C (`run.forecast`, `backtest.run_backtest`).
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from . import backtest as B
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


TARGETS = (2023, 2024, 2025, 2026)
MEASURE_LABELS = {"spearman_croissance": "Corrélation de rang (croissance)",
                  "precision_top20_hausse": "Top 20 des hausses",
                  "tendance_exacte": "Tendance exacte"}


def _hist(P: pd.DataFrame, o: int, idx) -> np.ndarray:
    return P.loc[idx, [c for c in P.columns if c <= o]].to_numpy(dtype=float)


def fold_predictions(P: pd.DataFrame, o: int, params: dict) -> dict[str, pd.Series]:
    """Croissance prévue ŷ_{o+1} − y_o par SES et Holt sur les priorités éligibles à l'origine o."""
    idx = eligible(P, o)
    Y = _hist(P, o, idx)
    last = P.loc[idx, o].to_numpy(dtype=float)
    level_s, _ = ses(Y, params["ses"]["alpha"])
    h = params["holt"]
    level_h, trend_h, _ = holt(Y, h["alpha"], h["beta"], h["phi"])
    f_h = holt_forecast(level_h, trend_h, h["phi"], 1)
    return {"SES": pd.Series(level_s - last, index=idx), "Holt": pd.Series(f_h - last, index=idx)}


def c_scores_backtest(o: int) -> pd.Series:
    """Scores de C à l'origine o (lecture seule, même C que H-33)."""
    return B._sig(f"{o}-12-31")["prog_suivante"]


def fiabilite(P: pd.DataFrame, c_scores: Callable[[int], pd.Series]) -> tuple[pd.DataFrame, dict]:
    """Fiabilité indicative sur les plis (cible = o+1), sans décision d'adoption."""
    rows, plis, omis = [], {}, {}
    for cible in TARGETS:
        o = cible - 1
        if o - 2020 < MIN_YEARS:
            omis[cible] = "historique de moins de 3 points"
            continue
        elig = eligible(P, o)
        g = M.growth(o)
        idx = g.index.intersection(elig)
        if len(idx) == 0:
            omis[cible] = "aucune priorité évaluable"
            continue
        params = tune(_hist(P, o, elig))
        preds = fold_predictions(P, o, params)
        real = g.loc[idx]
        methods = {k: ("lissage", v.reindex(idx)) for k, v in preds.items()}
        methods["C"] = ("modèle", c_scores(o).reindex(idx).fillna(0.0))
        for k, v in M.baselines(o, idx).items():
            methods[k] = ("référence", v)
        n = int(len(idx))
        plis[cible] = {"parametres": {"ses": params["ses"], "holt": params["holt"]}, "n_base": n}
        for k, (typ, pred) in methods.items():
            m = M.growth_metrics(pred, real)
            for mes in B.MEASURES:
                rows.append({"cible": cible, "methode": k, "type": typ, "mesure": MEASURE_LABELS[mes],
                             "valeur": float(m[mes]), "n_base": n})
    cols = ["cible", "methode", "type", "mesure", "valeur", "n_base"]
    tab = pd.DataFrame(rows, columns=cols)
    if not tab.empty:
        avg = (tab.groupby(["methode", "type", "mesure"], sort=False)
               .agg(valeur=("valeur", "mean"), n_base=("n_base", "mean")).reset_index())
        avg["n_base"] = avg["n_base"].round().astype(int)
        avg.insert(0, "cible", "moyenne")
        tab = pd.concat([tab, avg[cols]], ignore_index=True)
    return tab, {"plis": plis, "plis_omis": omis}
