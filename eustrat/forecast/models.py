"""Modèle A (grille de signaux pondérée, poids lisibles) et modèle B (régression ridge), métriques (J6).

Ni l'un ni l'autre n'établit de causalité : un score élevé dit qu'une priorité ressemble, sur les signaux
mesurés, à celles qui ont reçu plus d'appels l'année suivante, pas qu'elle en recevra.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd

FAMILIES = {"politique": ["pol_n", "pol_docs", "pol_pente", "pol_poids"],
            "aides": ["aide_budget", "aide_croissance", "aide_ecart"],
            "programmation": ["prog_budget", "mff_poids"],
            "contexte": ["eco", "soc", "geo"]}
FEATURES = [c for f in FAMILIES.values() for c in f]
ALPHAS = [0.1, 1, 10, 100]


def target(year: int) -> pd.Series:
    """Budget pondéré des appels « déclinés » ouverts dans l'année (liens Q1 v1, plus l'historique 2021-2022)."""
    from ..config import RESULTS
    from .history import HIST
    from .signals import _read, _weighted
    cols = ["topic_id", "priority_id", "score", "category", "opening_date", "budget_eur"]
    links = pd.concat([_read(RESULTS / "q1" / "v1" / "links.parquet", cols), _read(HIST / "links.parquet", cols)],
                      ignore_index=True).drop_duplicates(["topic_id", "priority_id"])
    links = links[links.opening_date.astype(str).str[:4] == str(year)]
    return _weighted(links).groupby("priority_id").w.sum().astype(float)


def family_means(sig: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({f: sig[[c for c in cols if c in sig]].mean(axis=1) for f, cols in FAMILIES.items()})


def score_a(sig: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    fm = family_means(sig)
    return sum(fm[f] * w for f, w in weights.items())


def _spearman(a: pd.Series, b: pd.Series) -> float:
    a, b = a.align(b, join="inner")
    if len(a) < 3 or a.nunique() < 2 or b.nunique() < 2:
        return 0.0
    return float(a.rank().corr(b.rank()))


def weight_grid(step: float = 0.1, floor: float = 0.05):
    vals = np.round(np.arange(step, 1.0, step), 10)
    for w in itertools.product(vals, repeat=4):
        if abs(sum(w) - 1) < 1e-9 and min(w) >= floor:
            yield dict(zip(FAMILIES, w))


def tune_a(sig: pd.DataFrame, y: pd.Series, short_term: bool = True) -> dict:
    """Poids qui maximisent le Spearman sur y ; en court terme, programmation ≥ politique (spec)."""
    fm = family_means(sig)
    y = y.reindex(fm.index).fillna(0.0)
    best, best_s = None, -2.0
    for w in weight_grid():
        if short_term and w["programmation"] < w["politique"]:
            continue
        s = _spearman(sum(fm[f] * v for f, v in w.items()), y)
        if s > best_s + 1e-12:
            best, best_s = w, s
    return {k: float(v) for k, v in best.items()}


def fit_b(panel: pd.DataFrame):
    """Ridge sur les signaux normalisés ; alpha choisi par validation croisée groupée par domaine."""
    from sklearn.linear_model import Ridge
    from sklearn.model_selection import GroupKFold
    X, y, g = panel[FEATURES].to_numpy(float), panel["y"].to_numpy(float), panel["domain_fr"].to_numpy()
    k = min(5, len(set(g)))
    best, best_err = ALPHAS[0], np.inf
    for a in ALPHAS:
        err = []
        for tr, te in GroupKFold(n_splits=k).split(X, y, g):
            m = Ridge(alpha=a).fit(X[tr], y[tr])
            err.append(np.mean((m.predict(X[te]) - y[te]) ** 2))
        if np.mean(err) < best_err:
            best, best_err = a, float(np.mean(err))
    return Ridge(alpha=best).fit(X, y), best


def to_budget(score: pd.Series, reference: pd.Series) -> pd.Series:
    """Montant prévu : la k-ième priorité du classement reçoit la k-ième valeur de la distribution de référence
    (budgets de la dernière année connue). Le modèle classe, il ne chiffre pas seul."""
    ref = np.sort(reference.reindex(score.index).fillna(0.0).to_numpy())[::-1]
    order = score.rank(ascending=False, method="first").astype(int) - 1
    return pd.Series(ref[order.to_numpy()], index=score.index)


def classes(g: pd.Series) -> pd.Series:
    return pd.qcut(g.rank(method="first"), 4, labels=False)


def metrics(pred: pd.Series, y: pd.Series, base: pd.Series | None = None, band: tuple | None = None) -> dict:
    """pred : score (plus haut = plus de budget) ; y : budget réel ; base : budget de l'année de référence ;
    band : quantiles (q10, q90) de l'erreur en log, pour la fourchette."""
    y = y.reindex(pred.index).astype(float).fillna(0.0)
    top_p = set(pred.sort_values(ascending=False).index[:20])
    top_y = set(y.sort_values(ascending=False).index[:20])
    out = {"spearman": _spearman(pred, y), "precision_top20": len(top_p & top_y) / max(1, min(20, len(pred)))}
    if base is not None:
        b = base.reindex(pred.index).astype(float).fillna(0.0)
        pb = to_budget(pred, b)
        real_g, pred_g = np.log1p(y) - np.log1p(b), np.log1p(pb) - np.log1p(b)
        out["tendance_exacte"] = float((classes(real_g) == classes(pred_g)).mean())
        if band is not None:
            lo, hi = np.expm1(np.log1p(pb) + band[0]), np.expm1(np.log1p(pb) + band[1])
            out["couverture"] = float(((y >= lo) & (y <= hi)).mean())
    return out


def log_errors(pred: pd.Series, y: pd.Series, base: pd.Series) -> pd.Series:
    pb = to_budget(pred, base.reindex(pred.index).fillna(0.0))
    return np.log1p(y.reindex(pred.index).fillna(0.0)) - np.log1p(pb)
