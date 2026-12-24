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


# ---------------------------------------------------------------------------------------------------------------
# Fourchette par classe de taille (conforme « Mondrian », HF-105, statut approuvé)

def classe_taille(dernier, seuils_eur) -> np.ndarray:
    """Indice de classe (0 = sous le premier seuil ; un montant égal à un seuil va dans la classe du dessus).
    `dernier` : montant de la dernière année complète connue à l'origine. -1 s'il est inconnu."""
    x = np.atleast_1d(np.asarray(dernier, float))
    k = np.searchsorted(np.asarray(seuils_eur, float), x, side="right")
    return np.where(np.isfinite(x), k, -1).astype(int)


def libelles_classes(seuils_eur) -> list[str]:
    m = [f"{s / 1e6:g}".replace(".", ",") for s in seuils_eur]
    return [f"< {m[0]} M€", *(f"{a} à {b} M€" for a, b in zip(m, m[1:])), f"≥ {m[-1]} M€"]


def bornes_par_taille(residus_log, dernier_residus, dernier, reglage: dict | None, alpha: float = 0.2, h: int = 1):
    """(q_bas, q_haut, classe, repli), tableaux alignés sur `dernier` (les prévisions à encadrer).

    Les quantiles de chaque classe viennent de `intervalle` sur les seuls résidus de cette classe (`dernier_residus` :
    montant connu à l'origine de la prévision dont vient chaque résidu). Une classe de moins de `min_erreurs_classe`
    résidus reprend la largeur globale (toutes classes) et `repli` vaut True. Sans `reglage` ou sans montants des
    résidus : largeur globale pour tous, `classe` = -1."""
    res = np.asarray(residus_log, float)
    d = np.atleast_1d(np.asarray(dernier, float))
    lo, hi = intervalle(res, alpha, h)
    bas, haut = np.full(d.shape, lo), np.full(d.shape, hi)
    classes, repli = np.full(d.shape, -1), np.zeros(d.shape, bool)
    if not reglage or dernier_residus is None or len(dernier_residus) != res.size:
        return bas, haut, classes, repli
    seuils, mini = reglage["seuils_eur"], int(reglage["min_erreurs_classe"])
    cr = classe_taille(dernier_residus, seuils) if res.size else np.zeros(0, int)
    classes = classe_taille(d, seuils)
    for k in np.unique(classes):
        ici = classes == k
        r = res[(cr == k) & np.isfinite(res)]
        if k >= 0 and r.size >= mini:
            bas[ici], haut[ici] = intervalle(r, alpha, h, min_erreurs=mini)
        else:
            repli[ici] = True
    return bas, haut, classes, repli
