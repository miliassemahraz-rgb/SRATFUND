"""Rattachement d'engagements nouveaux (textes 2021-2023, proposition de budget 2028-2034) aux priorités figées v1.

Même méthode et même invite que la passe de récupération (taxonomy/recover.py, H-11) : présélection des 5
priorités les plus proches par embeddings, puis le modèle choisit l'une d'elles ou « none ». Aucune priorité n'est
créée : un engagement sans priorité est marqué « hors taxonomie ». Rien n'est écrit dans la taxonomie validée.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import PROCESSED, RESULTS, settings
from ..embed import embed
from ..llm import LLM, json_batch
from ..taxonomy.recover import K, PER_REQUEST, PROMPT_VERSION, SCHEMA, SYSTEM, USER

HIST_PROCESSED = PROCESSED / "historique"
HIST_RESULTS = RESULTS / "taxonomy" / "v1" / "historique"


def assign(commitments: pd.DataFrame, tax: dict, run, llm: LLM | None = None, purpose: str = "forecast-assign"
           ) -> pd.DataFrame:
    cfg = settings()
    model, effort = cfg["llm"]["models"]["classification"], cfg["llm"]["effort"]["classification"]  # comme recover
    llm = llm or LLM(run)
    run.record["models"][purpose] = {"model": model, "effort": effort}
    run.record["prompts"][purpose] = PROMPT_VERSION
    c = commitments.reset_index(drop=True).copy()
    pri = tax["priorities"]
    pids = [p["priority_id"] for p in pri]
    pv = embed([f"{p['name_en']}. {p['description_en']}" for p in pri], kind="query")
    tv = embed(c.statement.tolist(), kind="query")
    cand = np.argsort(-(tv @ pv.T), axis=1)[:, :K]
    items = []
    for i in range(0, len(c), PER_REQUEST):
        part = c.iloc[i:i + PER_REQUEST]
        used = sorted({pids[j] for r in range(i, i + len(part)) for j in cand[r]})
        pdesc = "\n".join(f"[{p['priority_id']}] {p['name_en']}: {p['description_en']}" for p in pri
                          if p["priority_id"] in used)
        lines = "\n".join(f"[{r.commitment_id}] ({', '.join(pids[j] for j in cand[i + k])}) {r.statement}"
                          for k, r in enumerate(part.itertuples()))
        items.append((f"{purpose}{i:05d}", SYSTEM, USER.format(priorities=pdesc, items=lines)))
    res = json_batch(llm, purpose=purpose, model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items, max_tokens=4000)
    allowed = {r.commitment_id: {pids[j] for j in cand[k]} for k, r in enumerate(c.itertuples())}
    assigned = {}
    for out in res.values():
        if not isinstance(out, dict):
            run.warn(f"{purpose} : {out}")
            continue
        for d in out["decisions"]:
            if d["commitment_id"] in allowed and d["priority_id"] in allowed[d["commitment_id"]]:
                assigned[d["commitment_id"]] = d["priority_id"]   # hors candidats ou « none » : non rattaché
    c["priority_id"] = c.commitment_id.map(assigned)
    c["exclusion_reason"] = np.where(c.priority_id.isna(), "hors taxonomie", None)
    return c
