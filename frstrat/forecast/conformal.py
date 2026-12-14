"""Intervalles de prédiction conformes (split conformal), Task 8a, décision D5.

Résidus en échelle log : r = log((réel + 1) / (prévu + 1)) pour les prévisions à un an du test glissant. Bornes
bilatérales de niveau 1 − α avec correction de population finie : borne haute = statistique d'ordre
⌈(n+1)(1−α/2)⌉, basse = ⌊(n+1)α/2⌋ (hors des n valeurs : l'extrémité, intervalle conservateur), asymétriques,
élargies par √h pour un horizon de h années (hypothèse HF-23, non vérifiée au-delà d'un an). Fourchette =
central × exp(q_bas) … central × exp(q_haut) : toujours strictement positive. Couverture vérifiée sur données simulées.
"""
from __future__ import annotations

import math

import numpy as np

from frstrat.forecast import load_reglages


def residu_log(reel, prevu):
    """log((réel + 1) / (prévu + 1))."""
    return np.log1p(np.asarray(reel, float)) - np.log1p(np.asarray(prevu, float))


def intervalle(residus_log, alpha: float = 0.2, h: int = 1, min_erreurs: int | None = None) -> tuple[float, float]:
    """Renvoie (q_bas, q_haut) déjà multipliés par √h : bornes = central × exp(q_bas) et central × exp(q_haut).

    (nan, nan) s'il y a moins de `min_erreurs_fourchette` résidus (réglage forecast.yaml)."""
    x = np.asarray(residus_log, float)
    r = np.sort(x[np.isfinite(x)])
    mini = load_reglages()["min_erreurs_fourchette"] if min_erreurs is None else min_erreurs
    if r.size < max(1, mini):
        return float("nan"), float("nan")
    n = r.size
    k_haut = min(n, math.ceil((n + 1) * (1.0 - alpha / 2.0)))
    k_bas = max(1, math.floor((n + 1) * alpha / 2.0))
    e = float(np.sqrt(max(h, 1)))
    return float(r[k_bas - 1]) * e, float(r[k_haut - 1]) * e
