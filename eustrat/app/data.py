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

# libellés courts pour les en-têtes de colonnes (matrices)
PROGRAMME_SHORT = {"Horizon Europe": "Horizon Europe", "Europe numérique": "Europe numérique", "LIFE": "LIFE",
                   "Fonds pour l'innovation": "Fonds innovation", "Fonds européen de la défense": "Défense (FED)",
                   "EDIP (défense)": "EDIP", "EDIRPA (défense)": "EDIRPA"}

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


def q1_dir() -> Path | None:
    """Résultats Q1 de la version publiée (results/CURRENT, sinon celle de la taxonomie), sinon les plus récents."""
    base = RESULTS / "q1"
    v = _version()
    if v and (base / v / "links.parquet").exists():
        return base / v
    files = sorted(base.glob("*/links.parquet")) if base.exists() else []
    return files[-1].parent if files else None


@st.cache_data(show_spinner=False)
def _q1(name: str, _mtime: float) -> pd.DataFrame:
    return pd.read_parquet(q1_dir() / f"{name}.parquet")


def q1(name: str = "links") -> pd.DataFrame:
    """links, calls_summary ou priorities_summary ; vide si Q1 n'a pas encore tourné."""
    d = q1_dir()
    if not d or not (d / f"{name}.parquet").exists():
        return pd.DataFrame()
    return _q1(name, (d / f"{name}.parquet").stat().st_mtime)


def q1_links() -> pd.DataFrame:
    return q1("links")


def q1_meta() -> dict:
    d = q1_dir()
    f = d / "meta.json" if d else None
    return json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else {}


def _version() -> str | None:
    """Version de résultats affichée ; None tant qu'aucune taxonomie n'est validée ni aucune version publiée."""
    from ..versions import results_version
    try:
        return results_version()
    except RuntimeError:
        tax = taxonomy()
        return tax["version"] if tax else None


def stamp(d: Path | None) -> dict | None:
    from ..versions import stamp as _stamp
    return _stamp(d) if d else None


def q2_dir() -> Path | None:
    v = _version()
    d = RESULTS / "q2" / v if v else None
    return d if d and (d / "companies_summary.parquet").exists() else None


def q2(name: str = "companies_summary") -> pd.DataFrame:
    """activity_links, projects_summary, companies_summary ou company_priorities ; vide avant Q2."""
    d = q2_dir()
    if not d or not (d / f"{name}.parquet").exists():
        return pd.DataFrame()
    return _q2(name, (d / f"{name}.parquet").stat().st_mtime)


@st.cache_data(show_spinner=False)
def _q2(name: str, _mtime: float) -> pd.DataFrame:
    return pd.read_parquet(q2_dir() / f"{name}.parquet")


def q2_meta() -> dict:
    d = q2_dir()
    f = d / "meta.json" if d else None
    return json.loads(f.read_text(encoding="utf-8")) if f and f.exists() else {}


def milestones() -> list[dict]:
    """État d'avancement J0 à J6, déduit des fichiers produits (aucune saisie manuelle)."""
    tax = taxonomy()
    tax_ok = bool(tax) and tax.get("status") == "validée"
    q1 = not q1_links().empty
    out = [
        {"code": "J0", "name": "Faisabilité des sources", "state": "fait"},
        {"code": "J1", "name": "Taxonomie des priorités",
         "state": "fait" if tax_ok else ("à valider" if tax else "en cours")},
        {"code": "J2", "name": "Priorités et appels (Q1)",
         "state": ("fait" if stamp(q1_dir()) else "à valider") if q1
         else ("en cours" if tax_ok else "en attente")},
        {"code": "J3", "name": "Priorités et entreprises (Q2)",
         "state": ("fait" if stamp(q2_dir()) else
                   ("en cours" if q2_meta().get("sample") else "à valider")) if q2_dir()
         else ("en cours" if q1 and stamp(q1_dir()) else "en attente")},
        {"code": "J4", "name": "Tableau de bord, rapport, exports", "state": "fait"},
        {"code": "J5", "name": "Mise à jour mensuelle",
         "state": "fait" if any((RESULTS / "updates").glob("*-*/journal.json")) else "en attente"},
        {"code": "J6", "name": "Prévisions et stratégie",
         "state": ("fait" if forecast_validated() else "à valider") if forecast_dir() else "en cours"},
    ]
    return out


def forecast_validated() -> bool:
    """J6 validé seulement si le tampon VALIDATED porte l'empreinte (sha256) du backtest.json publié : des résultats
    qui ne sont plus ceux validés repassent « à valider » (décision du commanditaire du 5/12/2026)."""
    import hashlib
    v, bt = RESULTS / "forecast" / "VALIDATED", RESULTS / "forecast" / "backtest.json"
    if not v.exists() or not bt.exists():
        return False
    try:
        sha = json.loads(v.read_text(encoding="utf-8")).get("sha256_backtest")
    except (OSError, json.JSONDecodeError):
        return False
    return bool(sha) and sha == hashlib.sha256(bt.read_bytes()).hexdigest()


def freshness() -> str | None:
    r = last_run("ingest")
    if not r:
        return None
    return (r.get("ended_at") or r.get("started_at") or "")[:10]


def forecast_dir() -> Path | None:
    """Prévisions J6 de la version publiée (results/forecast/<version>), sinon None."""
    v = _version()
    d = RESULTS / "forecast" / v if v else None
    return d if d and (d / "forecast.parquet").exists() else None


@st.cache_data(show_spinner=False)
def _fc(path: str, _mtime: float) -> pd.DataFrame:
    return pd.read_parquet(path)


def forecast(name: str = "forecast") -> pd.DataFrame:
    """forecast, forecast_a, forecast_b, signals, segments ou opportunities ; vide avant la prévision."""
    d = forecast_dir()
    p = d / f"{name}.parquet" if d else None
    return _fc(str(p), p.stat().st_mtime) if p and p.exists() else pd.DataFrame()


def causalite() -> dict:
    """causalite.json de la version publiée ; {} s'il manque."""
    d = forecast_dir()
    p = d / "causalite.json" if d else None
    return json.loads(p.read_text(encoding="utf-8")) if p and p.exists() else {}


def mff_envelopes() -> pd.DataFrame:
    """Enveloppes 2028-2034 dédoublonnées (results/forecast/mff), sans total ; vide avant forecast-sources."""
    p = RESULTS / "forecast" / "mff" / "envelopes_dedup.parquet"
    return _fc(str(p), p.stat().st_mtime) if p.exists() else pd.DataFrame()


def forecast_meta() -> dict:
    d = forecast_dir()
    out = json.loads((d / "meta.json").read_text(encoding="utf-8")) if d and (d / "meta.json").exists() else {}
    bt = RESULTS / "forecast" / "backtest.json"
    if bt.exists():
        out["backtest"] = json.loads(bt.read_text(encoding="utf-8"))
    return out
