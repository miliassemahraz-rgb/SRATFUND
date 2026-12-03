"""Chargement de la configuration et chemins du projet."""
from __future__ import annotations

import hashlib
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA = ROOT / "data"
RAW = DATA / "raw"
PROCESSED = DATA / "processed"
CACHE = DATA / "cache"
RUNS = DATA / "runs"
RESULTS = ROOT / "results"   # sorties versionnées dans git (taxonomie figée, agrégats)


@lru_cache
def settings() -> dict:
    with open(CONFIG_DIR / "settings.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def settings_hash() -> str:
    return hashlib.sha256((CONFIG_DIR / "settings.yaml").read_bytes()).hexdigest()[:16]


def ensure_dirs() -> None:
    for d in (RAW, PROCESSED, CACHE, RUNS, RESULTS):
        d.mkdir(parents=True, exist_ok=True)
