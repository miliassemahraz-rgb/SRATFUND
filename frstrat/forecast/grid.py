"""Modèle A : grille de scores pondérés (Task 7).

score = moyenne pondérée des signaux du panel (poids d'un signal manquant redistribué au prorata sur les autres) ;
croissance annuelle g = a × (score − 0,5), amortie de 50 % par année au-delà de la première ; montant central =
base × Π(1 + g_k). Les poids et `a` sont réglés par le banc de test temporel (backtest.regler_grille).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from frstrat.forecast import load_reglages
from frstrat.forecast.baselines import historique
from frstrat.panel import SIGNAUX


def score(signaux: pd.DataFrame, poids: dict) -> pd.Series:
    """Score 0-1 par ligne ; un signal manquant voit son poids redistribué sur les autres ; NA si tous manquent."""
    cols = [c for c in poids if c in signaux.columns and poids[c] > 0]
    if not cols:
        return pd.Series(np.nan, index=signaux.index, dtype="float64")
    w = np.array([poids[c] for c in cols], float)
    x = signaux[cols].to_numpy(float)
    ok = ~np.isnan(x)
    num = np.where(ok, x, 0.0) @ w
    den = ok @ w
    with np.errstate(invalid="ignore", divide="ignore"):
        s = np.where(den > 0, num / den, np.nan)
    return pd.Series(s, index=signaux.index, dtype="float64")


def tendance(g: float, seuils: dict | None = None) -> str:
    """Libellé de tendance d'une croissance annuelle g."""
    s = seuils or load_reglages()["seuils_tendance"]
    if g is None or np.isnan(g):
        return "indéterminée"
    if g >= s["forte_hausse"]:
        return "forte hausse"
    if g >= s["hausse"]:
        return "hausse"
    if g > s["baisse"]:
        return "stable"
    if g > s["forte_baisse"]:
        return "baisse"
    return "forte baisse"


def prevoir_h1(panel: pd.DataFrame, base_year: int, poids: dict, a: float) -> pd.DataFrame:
    """Prévision de l'année base_year + 1 : colonnes de `historique` + `score`, `g`, `central`."""
    d = historique(panel, base_year)
    d["score"] = score(d, poids).to_numpy()
    d["g"] = a * (d["score"].fillna(0.5) - 0.5)       # sans signal : croissance nulle
    d["central"] = d["base"] * (1.0 + d["g"])
    return d


def _confiance(row, g: float) -> str:
    """Haute si les signaux budget et réglementation ont le signe de g, moyenne si un seul, basse sinon."""
    n = 0
    for s in ("s_budget", "s_reglementation"):
        v = row[s]
        if not np.isnan(v) and g != 0 and np.sign(v - 0.5) == np.sign(g):
            n += 1
    return {2: "haute", 1: "moyenne", 0: "basse"}[n]


def forecast(panel: pd.DataFrame, poids: dict, base_year: int, horizons=None, erreurs: pd.Series | None = None,
             a: float | None = None) -> pd.DataFrame:
    """Prévision par dispositif et horizon (années civiles).

    `erreurs` : erreurs relatives (réel − prévu) / prévu du test sur le passé ; fourchette = quantiles 10 % et 90 %
    élargis par √h, h = horizon − base_year. Dispositif avec moins de 2 années complètes : `teste = False`,
    fourchette manquante."""
    par = load_reglages()
    horizons = list(horizons if horizons is not None else par["horizons"])
    a = par["a_depart"] if a is None else a
    d = prevoir_h1(panel, base_year, poids, a)
    q_bas, q_haut = par["quantiles_fourchette"]
    fourchette = None
    if erreurs is not None:
        e = pd.Series(erreurs).dropna()
        if len(e) >= par["min_erreurs_fourchette"]:
            fourchette = (float(e.quantile(q_bas)), float(e.quantile(q_haut)))
    lignes = []
    for _, r in d.iterrows():
        for an in horizons:
            h = an - base_year
            facteur = 1.0
            for k in range(1, h + 1):
                facteur *= 1.0 + r["g"] * par["amortissement"] ** (k - 1)
            central = r["base"] * facteur
            bas = haut = float("nan")
            if r["teste"] and fourchette is not None:
                bas = max(0.0, central * (1.0 + fourchette[0] * np.sqrt(h)))
                haut = central * (1.0 + fourchette[1] * np.sqrt(h))
            lignes.append({"dispositif_id": r["dispositif_id"], "horizon": an, "tendance": tendance(r["g"], par["seuils_tendance"]),
                           "montant_central": central, "montant_bas": bas, "montant_haut": haut,
                           "score": r["score"], "confiance": _confiance(r, r["g"]), "teste": bool(r["teste"])})
    return pd.DataFrame(lignes, columns=["dispositif_id", "horizon", "tendance", "montant_central", "montant_bas",
                                          "montant_haut", "score", "confiance", "teste"])
