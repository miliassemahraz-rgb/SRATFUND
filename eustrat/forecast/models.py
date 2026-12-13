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


def fit_b(panel: pd.DataFrame, features: list[str] | None = None):
    """Ridge sur les signaux normalisés ; alpha choisi par validation croisée groupée par domaine."""
    from sklearn.linear_model import Ridge
    from sklearn.model_selection import GroupKFold
    cols = features or FEATURES
    X, y, g = panel[cols].to_numpy(float), panel["y"].to_numpy(float), panel["domain_fr"].to_numpy()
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


def growth_ref(before: pd.Series, after: pd.Series) -> pd.Series:
    """Croissances observées (log du rapport) entre deux années, sur les priorités financées les deux années et
    dont le budget de départ dépasse la médiane (les petits budgets donnent des rapports extrêmes), bornées aux
    quantiles 10 % et 90 % : les budgets annuels par priorité sont très volatils."""
    b, a = before.astype(float).align(after.astype(float), join="outer", fill_value=0.0)
    f = (b > 0) & (a > 0)
    f &= b >= (b[f].median() if f.any() else 0)
    r = np.log(a[f] / b[f])
    return r.clip(*np.quantile(r, [0.1, 0.9])) if len(r) else r


def predict_budget(score: pd.Series, current: pd.Series, ref: pd.Series, shrink: float = 1.0) -> pd.Series:
    """Montant prévu : la k-ième priorité du classement reçoit la k-ième croissance observée (ref), ramenée vers
    la médiane en proportion de `shrink` (la corrélation de rang obtenue au réglage : un classement imparfait
    ne justifie pas les croissances extrêmes), appliquée à son propre budget actuel."""
    g = np.sort(ref.dropna().to_numpy(float))[::-1]
    if len(g) == 0:
        g = np.zeros(1)
    k = (score.rank(ascending=False, method="first").to_numpy() - 1) / max(1, len(score) - 1)
    lg = g[np.clip(np.round(k * (len(g) - 1)).astype(int), 0, len(g) - 1)]
    lg = np.median(g) + max(0.0, min(1.0, shrink)) * (lg - np.median(g))
    cur = current.reindex(score.index).astype(float).fillna(0.0)
    return pd.Series(cur.to_numpy() * np.exp(lg), index=score.index)


def classes(g: pd.Series) -> pd.Series:
    return pd.qcut(g.rank(method="first"), 4, labels=False)


def metrics(pred: pd.Series, y: pd.Series, base: pd.Series | None = None, band: tuple | None = None,
            ref: pd.Series | None = None, shrink: float = 1.0) -> dict:
    """pred : score (plus haut = plus de budget) ; y : budget réel ; base : budget de l'année de référence ;
    ref : croissances observées (growth_ref) ; band : quantiles (q10, q90) de l'erreur relative."""
    y = y.reindex(pred.index).astype(float).fillna(0.0)
    top_p = set(pred.sort_values(ascending=False).index[:20])
    top_y = set(y.sort_values(ascending=False).index[:20])
    out = {"spearman": _spearman(pred, y), "precision_top20": len(top_p & top_y) / max(1, min(20, len(pred)))}
    if base is not None and ref is not None:
        b = base.reindex(pred.index).astype(float).fillna(0.0)
        pb = predict_budget(pred, b, ref, shrink)
        f = b > 0
        real_g, pred_g = np.log1p(y / 1e6) - np.log1p(b / 1e6), np.log1p(pb / 1e6) - np.log1p(b / 1e6)
        out["tendance_exacte"] = float((classes(real_g[f]) == classes(pred_g[f])).mean()) if f.sum() >= 4 else 0.0
        # croissance seule (le classement des budgets est dominé par leur taille actuelle)
        out["spearman_croissance"] = _spearman(pred_g[f], real_g[f]) if f.sum() >= 3 else 0.0
        k = min(20, int(f.sum()))
        out["precision_top20_hausse"] = (len(set(pred_g[f].nlargest(k).index) & set(real_g[f].nlargest(k).index))
                                         / max(1, k))
        out["n_base"] = int(f.sum())
        if band is not None:
            hi = pb * (1 + band[1])
            out["sous_haut_fourchette"] = float((y[f] <= hi[f]).mean()) if f.any() else 0.0
    return out


def relative_errors(pred: pd.Series, y: pd.Series, base: pd.Series, ref: pd.Series, shrink: float = 1.0
                    ) -> pd.Series:
    pb = predict_budget(pred, base, ref, shrink)
    f = pb > 0
    return (y.reindex(pred.index).astype(float).fillna(0.0)[f] - pb[f]) / pb[f]


# --- J6 refonte : croissance à un an (cible), références naïves, métriques de croissance ---

def _lg(y: pd.Series) -> pd.Series:
    return np.log1p(y.astype(float) / 1e6)


def growth(o: int) -> pd.Series:
    """Croissance des aides déclinées de o à o+1, sur les priorités financées en o."""
    b = target(o)
    b = b[b > 0]
    a = target(o + 1).reindex(b.index).fillna(0.0)
    return _lg(a) - _lg(b)


def past_growth(o: int) -> pd.Series | None:
    """Croissance de o−1 à o ; None si aucune donnée n'existe pour o−1 (jamais une croissance inventée à 0)."""
    prev = target(o - 1)
    if prev.empty:
        return None
    b, a = prev.astype(float).align(target(o).astype(float), join="outer", fill_value=0.0)
    return _lg(a) - _lg(b)


def baselines(o: int, index) -> dict[str, pd.Series]:
    """Références naïves : stabilité (croissance nulle), prolongement et retour vers la moyenne de o−1 → o."""
    out = {"stabilite": pd.Series(0.0, index=index)}
    pg = past_growth(o)
    if pg is not None:
        pg = pg.reindex(index).fillna(0.0)       # année o−1 observée : absente = rien reçu, croissance mesurée
        out["prolongement"] = pg
        out["retour_moyenne"] = -pg
    return out


def _top_prob(s: pd.Series, k: int) -> pd.Series:
    """Probabilité d'être parmi les k plus grands, les égalités à la frontière tirées au hasard."""
    if k <= 0:
        return pd.Series(0.0, index=s.index)
    thr = s.sort_values(ascending=False).iloc[k - 1]
    above, tied = s > thr, s == thr
    return above.astype(float) + tied * (k - above.sum()) / tied.sum()


def growth_metrics(pred: pd.Series, real: pd.Series) -> dict:
    """pred : croissance prévue (ou score, plus haut = plus de hausse) ; real : croissance réelle sur la base."""
    pred = pred.reindex(real.index).astype(float).fillna(0.0)
    n = len(real)
    k = min(20, n)
    prec = float((_top_prob(pred, k) * _top_prob(real.astype(float), k)).sum() / k) if k else 0.0
    out = {"spearman_croissance": _spearman(pred, real), "precision_top20_hausse": prec,
           "tendance_exacte": float((classes(pred) == classes(real)).mean()) if n >= 4 else 0.0, "n_base": int(n)}
    return out


FEATURES_B_GROWTH = FEATURES + ["croissance_passee"]


def tune_a_growth(folds: list[tuple[pd.DataFrame, pd.Series]], short_term: bool = True) -> dict:
    """Poids de A qui maximisent la moyenne, sur les plis, de la corrélation de rang avec la croissance réelle
    (chaque pli : signaux à l'origine, croissance réelle sur ses priorités financées). Même contrainte que
    tune_a en court terme : programmation ≥ politique."""
    fms = [(family_means(s.reindex(g.index)), g) for s, g in folds]
    best, best_s = None, -2.0
    for w in weight_grid():
        if short_term and w["programmation"] < w["politique"]:
            continue
        s = float(np.mean([_spearman(sum(fm[f] * v for f, v in w.items()), g) for fm, g in fms]))
        if s > best_s + 1e-12:
            best, best_s = w, s
    return {k: float(v) for k, v in best.items()}


def fit_b_growth(panel: pd.DataFrame):
    """Ridge sur la croissance (colonne y), avec la croissance passée en plus des signaux ; les lignes sans
    croissance passée sont exclues."""
    return fit_b(panel[panel["croissance_passee"].notna()], FEATURES_B_GROWTH)


# --- H-33 : variable « appels programmés de l'an prochain » (prog_suivante), candidats B+ et C ---

FEATURES_BPLUS = FEATURES_B_GROWTH + ["prog_suivante"]


def fit_bplus_growth(panel: pd.DataFrame):
    """B+ : le ridge de B avec prog_suivante en plus ; mêmes lignes (croissance passée connue)."""
    return fit_b(panel[panel["croissance_passee"].notna()], FEATURES_BPLUS)


def score_c(sig: pd.DataFrame) -> pd.Series:
    """C : la croissance suit les appels déjà programmés. Aucun paramètre, rien n'est appris."""
    return sig["prog_suivante"]


def score_r(connus: pd.Series, aides_ip: pd.DataFrame, kappa_p: dict, rm: pd.Series | None,
            stab: bool = False) -> pd.DataFrame:
    """R : mélange de C et du retour vers la moyenne pondéré par la couverture à asof ; aucun paramètre appris.

    κ_p plafonné dans [0, 1] (None ou absent : 1, un programme sans aide n'entre dans aucune part) ;
    Â_i = connus_i + Σ_p (1 − κ_p)·aides_ip ; κ_i = Σ_p s_ip·κ_p (s_ip = aides_ip / aides_i) ;
    score = log1p(Â_i/1e6) − log1p(aides_i/1e6) + (1 − κ_i)·RM_i. Unité M€ : κ = 1 donne exactement C.
    Priorité non financée (aides_i = 0) : κ_i et part de référence NaN, terme RM nul, score = C.
    `rm` absent ou `stab` : terme RM nul (R-stab, la part non couverte prend la stabilité)."""
    idx = connus.index.union(aides_ip.index)
    con = connus.reindex(idx).astype(float).fillna(0.0)
    a = aides_ip.reindex(idx).astype(float).fillna(0.0)
    k = pd.Series({p: 1.0 if kappa_p.get(p) is None else min(1.0, max(0.0, float(kappa_p[p]))) for p in a.columns},
                  dtype=float)
    tot = a.sum(axis=1)
    funded = tot > 0
    a_hat = con + (a * (1.0 - k)).sum(axis=1)
    kappa_i = (a * k).sum(axis=1).where(funded, np.nan) / tot.where(funded, np.nan)
    gap = np.log1p(a_hat / 1e6) - np.log1p(tot / 1e6)
    if rm is None or stab:
        term = pd.Series(0.0, index=idx)
    else:
        term = (1.0 - kappa_i) * rm.reindex(idx).astype(float).fillna(0.0)
    return pd.DataFrame({"score": gap + term.fillna(0.0), "couverture_priorite": kappa_i,
                         "part_reference_naive": 1.0 - kappa_i}, index=idx)
