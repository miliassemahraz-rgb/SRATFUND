"""Calibration des probabilités par découpage temporel (Task 8b ; HF-28).

`CalibratedClassifierCV` avec des découpages **expansifs par période** (le calibrateur est ajusté sur des périodes
postérieures à celles de l'estimateur : jamais de validation aléatoire) ; méthode `sigmoid` (Platt) sous 1000 exemples,
sinon `isotonic`. Les probabilités finales sont la moyenne des sous-modèles calibrés.
"""
from __future__ import annotations

import numpy as np
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import TimeSeriesSplit


def splits_par_periode(periodes, n_splits: int):
    """Découpages expansifs : liste de (indices d'apprentissage, indices de test), les périodes de test suivent
    toujours celles d'apprentissage. `periodes` : une valeur par ligne (ordre quelconque)."""
    p = np.asarray(periodes)
    uniques = np.unique(p)
    n = min(n_splits, len(uniques) - 1)
    if n < 1:
        return []
    out = []
    for tr, te in TimeSeriesSplit(n_splits=n).split(uniques):
        out.append((np.flatnonzero(np.isin(p, uniques[tr])), np.flatnonzero(np.isin(p, uniques[te]))))
    return out


def methode(n_exemples: int, seuil: int = 1000) -> str:
    return "sigmoid" if n_exemples < seuil else "isotonic"


def calibrer(estimateur, X, y, periodes, *, n_splits: int = 3, seuil_isotone: int = 1000):
    """Renvoie (modèle calibré ajusté, méthode). Les découpages dont l'apprentissage ou le calibrage n'ont pas les
    deux classes sont écartés ; s'il n'en reste aucun, l'estimateur ajusté seul est renvoyé (méthode « aucune »)."""
    y = np.asarray(y)
    valides = [(tr, te) for tr, te in splits_par_periode(periodes, n_splits)
               if len(np.unique(y[tr])) == 2 and len(np.unique(y[te])) == 2]
    if not valides:
        base = clone(estimateur).fit(X, y)
        return base, "aucune"
    m = methode(len(y), seuil_isotone)
    cal = CalibratedClassifierCV(clone(estimateur), method=m, cv=valides, ensemble=True)
    cal.fit(X, y)
    return cal, m
