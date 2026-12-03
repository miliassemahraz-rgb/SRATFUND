"""Prévision du coût d'API avant de lancer une étape (aucun appel au LLM).

Hypothèses de calcul, volontairement prudentes :
- 3,5 caractères par jeton en entrée ;
- sortie : extraction 1 500 jetons par lot de texte, classification 900 jetons par requête,
  construction de la taxonomie 30 000 jetons ;
- Batch API (-50 %) pour les classifications de masse.
"""
from __future__ import annotations

import pandas as pd

from .config import PROCESSED, settings

CHARS_PER_TOKEN = 3.5
PRIORITY_BLOCK_CHARS = 900      # nom, description et trois citations d'une priorité


def _usd(model: str, tin: float, tout: float, batch: bool = False) -> float:
    p = settings()["llm"]["pricing_usd_per_mtok"][model]
    return (tin * p["input"] + tout * p["output"]) / 1e6 * (0.5 if batch else 1.0)


def forecast() -> pd.DataFrame:
    cfg = settings()
    m = cfg["llm"]["models"]
    rows = []
    units_f = PROCESSED / "corpus_units.parquet"
    if units_f.exists():
        from .taxonomy.extract import SYSTEM, USER, chunks
        units = pd.read_parquet(units_f)
        n, chars = 0, 0
        for _, du in units.groupby("doc_id", sort=False):
            for part in chunks(du, cfg["taxonomy"]["extraction_chunk_chars"]):
                n += 1
                chars += len(SYSTEM) + len(USER) + sum(len(u.text) + 12 for u in part)
        tin, tout = chars / CHARS_PER_TOKEN, n * 1500
        rows.append(("J1 extraction des engagements", m["extraction"], n, tin, tout, _usd(m["extraction"], tin, tout)))
        # construction : environ 600 groupes résumés (~250 caractères chacun) + passe de réparation
        tin, tout = (600 * 250 * 2) / CHARS_PER_TOKEN, 30000
        rows.append(("J1 construction de la taxonomie", m["taxonomy"], 2, tin, tout, _usd(m["taxonomy"], tin, tout)))
    k = cfg["verdicts"]["preselection_k"]
    calls_f = PROCESSED / "calls.parquet"
    if calls_f.exists():
        from .matching.q1 import SYSTEM, USER, call_text
        calls = pd.read_parquet(calls_f)
        calls = calls[calls.get("has_text", True)] if "has_text" in calls else calls
        chars = sum(len(SYSTEM) + len(USER) + len(call_text(r)) + k * PRIORITY_BLOCK_CHARS for r in calls.itertuples())
        n = len(calls) * 1.05     # + 5 % de répétitions (stabilité)
        tin, tout = chars * 1.05 / CHARS_PER_TOKEN, n * 900
        rows.append(("J2 Q1 priorités → appels", m["classification"], int(n), tin, tout,
                     _usd(m["classification"], tin, tout, batch=True)))
    proj_f = PROCESSED / "projects.parquet"
    if proj_f.exists():
        proj = pd.read_parquet(proj_f)
        if "in_period" in proj:
            proj = proj[proj.in_period]
        chars = sum(3000 + min(len(str(o)), 4000) + k * PRIORITY_BLOCK_CHARS for o in proj.objective.fillna(""))
        tin, tout = chars / CHARS_PER_TOKEN, len(proj) * 900
        rows.append(("J3 Q2 priorités → projets (borne haute)", m["classification"], len(proj), tin, tout,
                     _usd(m["classification"], tin, tout, batch=True)))
    df = pd.DataFrame(rows, columns=["étape", "modèle", "requêtes", "jetons_entrée", "jetons_sortie", "usd"])
    return df


def report() -> str:
    df = forecast()
    cap = settings()["llm"]["budget_cap_eur"] * settings()["llm"]["eur_to_usd"]
    out = df.assign(jetons_entrée=df.jetons_entrée.round(-3).astype(int),
                    jetons_sortie=df.jetons_sortie.round(-3).astype(int), usd=df.usd.round(2)).to_string(index=False)
    return f"{out}\nTOTAL prévu {df.usd.sum():.2f} USD / plafond {cap:.2f} USD (marge {cap - df.usd.sum():.2f} USD)"
