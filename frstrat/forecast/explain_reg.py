"""Explications des modèles de montants (Task 8a, décision D6).

- importance par permutation (sklearn.inspection.permutation_importance) : hausse de l'erreur quadratique quand la
  variable est mélangée ;
- coefficients standardisés du ridge ;
- trois variables principales par prévision : contribution ridge (coefficient × valeur standardisée) ou dépendance
  partielle signée pour le gradient boosting.
"""
from __future__ import annotations

import pandas as pd
from sklearn.inspection import permutation_importance

from frstrat.forecast import load_reglages
from frstrat.forecast.features import COLONNES


def importance_permutation(modele, X: pd.DataFrame, y, n_repeats: int | None = None,
                           random_state: int | None = None) -> pd.DataFrame:
    """Importance de chaque variable de base ; colonnes `variable`, `importance`, `ecart_type`, triées."""
    par = load_reglages()["modeles_dispositifs"]["permutation"]
    r = permutation_importance(modele, X[list(COLONNES)], pd.Series(y).to_numpy(float), scoring="neg_mean_squared_error",
                               n_repeats=par["n_repeats"] if n_repeats is None else n_repeats,
                               random_state=par["random_state"] if random_state is None else random_state)
    out = pd.DataFrame({"variable": list(COLONNES), "importance": r.importances_mean, "ecart_type": r.importances_std})
    return out.sort_values("importance", ascending=False, kind="stable").reset_index(drop=True)


def coefficients_standardises(ridge) -> pd.DataFrame:
    c = ridge.coefficients_standardises
    out = pd.DataFrame({"variable": c.index, "coefficient": c.to_numpy()})
    return out.reindex(out["coefficient"].abs().sort_values(ascending=False, kind="stable").index).reset_index(drop=True)


def top_variables(modele, X: pd.DataFrame, k: int | None = None) -> list[list[str]]:
    """Par ligne de X, les k variables de plus forte contribution (valeur absolue), « variable (+0,12) » en points de log."""
    k = load_reglages()["modeles_dispositifs"]["top_variables"] if k is None else k
    c = modele.contributions(X[list(COLONNES)])
    res = []
    for _, ligne in c.iterrows():
        top = ligne.reindex(ligne.abs().sort_values(ascending=False, kind="stable").index)[:k]
        res.append([f"{v} ({x:+.2f})" for v, x in top.items() if abs(x) > 1e-9])
    return res
