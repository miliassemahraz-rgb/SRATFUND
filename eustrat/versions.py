"""Version de résultats affichée (J5, H-26).

`results/CURRENT` désigne la version publiée : la v1 validée par le commanditaire, puis les versions mensuelles
AAAA-MM publiées automatiquement. Sans ce fichier, la version affichée est celle de la taxonomie figée.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .config import RESULTS
from .taxonomy.freeze import current


def results_version() -> str:
    f = RESULTS / "CURRENT"
    if f.exists() and f.read_text(encoding="utf-8").strip():
        return f.read_text(encoding="utf-8").strip()
    return current()["version"]


def publish(version: str) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "CURRENT").write_text(version + "\n", encoding="utf-8")


def stamp(d: Path) -> dict | None:
    """Tampon d'une version : VALIDATED (revue humaine) prime sur PUBLISHED (publication automatique)."""
    for name, kind in (("VALIDATED", "validée"), ("PUBLISHED", "publiée automatiquement")):
        f = Path(d) / name
        if f.exists():
            return {**json.loads(f.read_text(encoding="utf-8")), "kind": kind}
    return None


def monthly_version(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"
