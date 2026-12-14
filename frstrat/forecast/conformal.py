"""Intervalles de prédiction conformes (split conformal), Task 8a, décision D5.

À partir des résidus relatifs (réel − prévu) / prévu des prévisions à un an du test glissant, bornes bilatérales
de niveau 1 − α avec la correction de population finie : la borne haute est la statistique d'ordre
⌈(n+1)(1−α/2)⌉ (soit le quantile de niveau (n+1)(1−α/2)/n), la basse ⌊(n+1)α/2⌋ ; hors des n valeurs, on
prend l'extrémité (intervalle conservateur). Les bornes sont asymétriques (les erreurs relatives le sont : −100 %
au plus bas, sans plafond au plus haut) et élargies par √h pour un horizon de h années (hypothèse HF-23 : l'erreur
croît comme la racine de l'horizon, non vérifiée au-delà d'un an). Sans hypothèse de loi ; la couverture est vérifiée
sur données simulées (`test_conformal_coverage_synthetic`).
"""
from __future__ import annotations

import math

import numpy as np

from frstrat.forecast import load_reglages


def intervalle(residus_relatifs, alpha: float = 0.2, h: int = 1, min_erreurs: int | None = None) -> tuple[float, float]:
    """Renvoie (bas, haut), écarts relatifs : fourchette = central × (1 + bas) … central × (1 + haut).

    (nan, nan) s'il y a moins de `min_erreurs_fourchette` résidus (réglage forecast.yaml)."""
    r = np.sort(np.asarray(residus_relatifs, float)[np.isfinite(np.asarray(residus_relatifs, float))])
    mini = load_reglages()["min_erreurs_fourchette"] if min_erreurs is None else min_erreurs
    if r.size < max(1, mini):
        return float("nan"), float("nan")
    n = r.size
    k_haut = min(n, math.ceil((n + 1) * (1.0 - alpha / 2.0)))
    k_bas = max(1, math.floor((n + 1) * alpha / 2.0))
    e = float(np.sqrt(max(h, 1)))
    return float(r[k_bas - 1]) * e, float(r[k_haut - 1]) * e
