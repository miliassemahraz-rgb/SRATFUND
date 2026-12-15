"""Chargement de la configuration et chemins du projet fr-strat."""
from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "config" / "fr"
DATA = ROOT / "data" / "fr"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
RESULTS = ROOT / "results" / "fr"   # sorties versionnées dans git (version AAAA-MM)

YEARS = range(2022, 2027)            # historique 2022-2026
HORIZONS = (2027, 2028, 2029)        # années prévues
AS_OF_BACKTEST = date(2024, 12, 31)  # information datée au plus tard de ce jour pour le test passé


@lru_cache
def settings() -> dict:
    with open(CONFIG / "settings.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def liens() -> dict:
    """Liens croisés des deux tableaux de bord (`config/fr/tableau.yaml`) ; `{}` si le fichier est absent."""
    try:
        with open(CONFIG / "tableau.yaml", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except OSError:
        return {}
    return {k: str(v or "").strip() for k, v in (cfg.get("liens") or {}).items()}
