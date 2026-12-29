"""Variante « modèle retenu + Δθ » (H-38, spec § 7) : incrément Δθ et réestimation de θ par pli, sans fuite.

Spec : docs/superpowers/specs/2026-12-29-causalite-design.md. Estimation causale sous hypothèses
(tendances parallèles, pas d'autre changement simultané propre aux priorités entrées).
"""
from __future__ import annotations

import pandas as pd

from . import causalite as C

SUFFIXE = "+causal"
HORIZON_VARIANTE = "2027-2028"
SEUIL_RECUL_2026 = 0.02
_TOL = 1e-9


def delta_theta(theta: dict[int, float | None], e: int) -> float:
    """θ_e − θ_{e−1} (θ_{−1} = 0) pour e ∈ {0, 1, 2} ; 0 hors de ces délais ou si l'un des deux effets manque.

    Choix de Claude (spec § 7) : seul l'incrément de l'année est ajouté, pas l'effet cumulé.
    """
    if e not in C.DELAIS_APRES:
        return 0.0
    current, previous = theta[e], theta[e - 1] if e > 0 else 0.0
    if current is None or previous is None:
        return 0.0
    return float(current - previous)


def delta_for(E: pd.Series, target_year: int, theta: dict) -> pd.Series:
    """Δθ par priorité au délai e = `target_year` − E_i ; 0 pour les jamais entrées et les entrées avant 2022.

    Choix de Claude (spec § 7) : incrément de l'année seulement.
    """
    values = [0.0 if pd.isna(g) or g < min(C.VAGUES) else delta_theta(theta, target_year - int(g)) for g in E]
    return pd.Series(values, index=E.index, dtype=float)


def fold_theta(com: pd.DataFrame, o: int, index) -> dict:
    """θ réestimé avec les seules données connues fin `o` (cible Y = o + 1), sans fuite.

    Engagements datés au plus tard au 31/12/`o`, budgets des années ≤ `o`. Seules les priorités de `index`
    comptent, comme traitées ou témoins. Estimation ponctuelle (ni rééchantillonnage ni placebos par pli) ;
    le minimum de témoins s'applique. Choix de Claude (spec § 7) : incrément de l'année seulement.
    """
    E = C.entry_years(com, index, asof=f"{o}-12-31").annee
    Y = C.outcome_panel(index, last=o).loc[E.index]          # le panneau peut dépasser `index`
    est = C.estimate(Y, E)
    cells = est["cases"]
    return {"theta": {e: est["delais"][e]["effet"] for e in C.DELAIS_APRES},
            "estimable": bool((cells.estimable.astype(bool) & (cells.e >= 0)).any()),
            "annees_entree": E}
