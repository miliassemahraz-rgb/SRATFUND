"""Lecture des tables produites par le pipeline (DuckDB sur les fichiers Parquet). Rien n'est recalculé ici :
le tableau de bord affiche ce que le pipeline a produit, et dit ce qui manque."""
from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

from ..config import PROCESSED, RESULTS, RUNS

EU_PROGRAMMES = ["HORIZON", "DIGITAL", "LIFE", "INNOVFUND", "EDF", "EDIP", "EDIRPA"]
PROGRAMME_NAMES = {"HORIZON": "Horizon Europe", "DIGITAL": "Europe numérique", "LIFE": "LIFE",
                   "INNOVFUND": "Fonds pour l'innovation", "EDF": "Fonds européen de la défense",
                   "EDIP": "EDIP (défense)", "EDIRPA": "EDIRPA (défense)"}


# EUSTRAT_APP_DATA : lire les tables d'un autre dossier (aperçu, tests) sans toucher aux données du pipeline
APP_DATA = Path(os.environ.get("EUSTRAT_APP_DATA") or PROCESSED)


def _table(name: str) -> Path:
    p = APP_DATA / f"{name}.parquet"
    return p if p.exists() or APP_DATA == PROCESSED else PROCESSED / f"{name}.parquet"


def has(name: str) -> bool:
    return _table(name).exists()


@st.cache_data(show_spinner=False)
def load(name: str, _mtime: float = 0.0) -> pd.DataFrame:
    p = _table(name)
    if not p.exists():
        return pd.DataFrame()
    return duckdb.sql(f"SELECT * FROM read_parquet('{p.as_posix()}')").df()


def table(name: str) -> pd.DataFrame:
    """Recharge automatiquement quand le pipeline réécrit le fichier."""
    p = _table(name)
    return load(name, p.stat().st_mtime if p.exists() else 0.0)


def last_run(step: str) -> dict | None:
    files = sorted(RUNS.glob("*.json"), reverse=True) if RUNS.exists() else []
    for f in files:
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if r.get("step") == step and r.get("status") == "ok":
            return r
    return None


def taxonomy() -> dict | None:
    """Taxonomie validée (pointeur CURRENT) ; à défaut la dernière proposée, marquée comme telle."""
    base = RESULTS / "taxonomy"
    cur = base / "CURRENT"
    if cur.exists():
        f = base / cur.read_text().strip() / "taxonomy.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
    drafts = sorted(base.glob("*/taxonomy.json")) if base.exists() else []
    return json.loads(drafts[-1].read_text(encoding="utf-8")) if drafts else None


def q1_links() -> pd.DataFrame:
    base = RESULTS / "q1"
    files = sorted(base.glob("*/links.parquet")) if base.exists() else []
    return pd.read_parquet(files[-1]) if files else pd.DataFrame()


def milestones() -> list[dict]:
    """État d'avancement J0 à J5, déduit des fichiers produits (aucune saisie manuelle)."""
    tax = taxonomy()
    tax_ok = bool(tax) and tax.get("status") == "validée"
    q1 = not q1_links().empty
    out = [
        {"code": "J0", "name": "Faisabilité des sources", "state": "fait"},
        {"code": "J1", "name": "Taxonomie des priorités",
         "state": "fait" if tax_ok else ("à valider" if tax else "en cours")},
        {"code": "J2", "name": "Priorités et appels (Q1)", "state": "fait" if q1 else "en attente"},
        {"code": "J3", "name": "Priorités et entreprises (Q2)", "state": "en attente"},
        {"code": "J4", "name": "Tableau de bord, rapport, exports", "state": "maquette"},
        {"code": "J5", "name": "Mise à jour mensuelle", "state": "en attente"},
    ]
    return out


def freshness() -> str | None:
    r = last_run("ingest")
    if not r:
        return None
    return (r.get("ended_at") or r.get("started_at") or "")[:10]
