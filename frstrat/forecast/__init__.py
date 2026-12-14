"""Prévision des aides : banc de test temporel, références naïves et modèle A (grille)."""
from __future__ import annotations

from pathlib import Path

import yaml

from frstrat.config import CONFIG


def load_reglages(chemin: Path | None = None) -> dict:
    """Réglages de config/fr/forecast.yaml."""
    with open(chemin or CONFIG / "forecast.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)
