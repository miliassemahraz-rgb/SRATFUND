"""Interface de lecture : seule entrée de la plateforme fr-strat vers les données collectées."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from frstrat.config import DATA

BASE = DATA / "collecte"
_VERSION = re.compile(r"^\d{4}-S\d{2}$")
TABLES = ("aides", "entreprises", "contexte", "budget")


def _base(base) -> Path:
    return Path(base) if base is not None else BASE


def versions(base: Path | None = None) -> list[str]:
    b = _base(base)
    return sorted(p.name for p in b.iterdir() if p.is_dir() and _VERSION.match(p.name)) if b.is_dir() else []


def _resolve(version: str | None, base: Path) -> str:
    if version is not None:
        if not (base / version).is_dir():
            raise FileNotFoundError(f"Version « {version} » introuvable dans {base} (disponibles : {versions(base)}).")
        return version
    latest = base / "LATEST"
    if not latest.is_file():
        raise FileNotFoundError(f"Aucune collecte publiée dans {base} : lancer `python -m frstrat.collecte`.")
    return latest.read_text(encoding="utf-8").strip()


def load(table: str, version: str | None = None, base: Path | None = None) -> pd.DataFrame:
    """Table publiée (`aides`, `entreprises`, `contexte`, `budget`) de la version donnée (dernière par défaut)."""
    if table not in TABLES:
        raise ValueError(f"Table inconnue « {table} » (attendu : {', '.join(TABLES)}).")
    b = _base(base)
    p = b / _resolve(version, b) / f"{table}.parquet"
    if not p.is_file():
        raise FileNotFoundError(f"Table « {table} » absente de la version {p.parent.name}.")
    return pd.read_parquet(p)


def manifest(version: str | None = None, base: Path | None = None) -> dict:
    b = _base(base)
    p = b / _resolve(version, b) / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8"))
