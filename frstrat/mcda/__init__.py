"""Aide à la décision multicritère de fr-strat : AHP, entropie, PROMETHEE II, TOPSIS, robustesse.

Les fonctions travaillent sur des tableaux numpy (options en lignes, critères en colonnes, `sens` = +1 ou −1 par
critère). `charger_config` lit `config/fr/mcda.yaml` ; `en_table` met un résultat en `DataFrame`.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import yaml

from frstrat.config import CONFIG

CHEMIN = CONFIG / "mcda.yaml"


def charger_config(chemin: Path | None = None) -> dict:
    with open(Path(chemin) if chemin is not None else CHEMIN, encoding="utf-8") as f:
        return yaml.safe_load(f)


def en_table(resultat: dict, index=None, **colonnes) -> pd.DataFrame:
    """Résultat de `promethee.classer` ou `topsis.classer` → DataFrame (les vecteurs de même longueur que l'index)."""
    d = {k: v for k, v in resultat.items() if getattr(v, "ndim", 0) == 1 and len(v) == len(index if index is not None else v)}
    out = pd.DataFrame(d, index=index)
    for k, v in colonnes.items():
        out[k] = v
    return out
