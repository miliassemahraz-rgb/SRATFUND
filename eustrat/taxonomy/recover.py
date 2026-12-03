"""Passe de récupération (décision du commanditaire, 3/12/2026).

Les groupes exclus par la construction sont souvent hétérogènes : des engagements substantiels y côtoient des
engagements de procédure. Cette passe reprend chaque engagement exclu, un par un :
- présélection des 5 priorités existantes les plus proches (embeddings) ;
- le LLM rattache l'engagement à l'une d'elles ou le laisse exclu, avec une raison.
Aucune priorité n'est créée, renommée ni redécrite : seuls les rattachements changent. Les statistiques et
les citations de chaque priorité sont recalculées. La taxonomie reste « proposée » jusqu'à validation.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from ..config import RESULTS, settings
from ..embed import embed
from ..llm import LLM, json_batch
from .build import write_review

SYSTEM = """You assign European Commission policy commitments to an existing taxonomy of policy priorities.
For each commitment you get up to five candidate priorities. Assign it to the single candidate whose aim it
directly serves. Leave it unassigned ("none") when it is purely procedural (evaluation, report, consultation,
calendar, institutional housekeeping), too generic to serve one specific aim, or when no candidate fits.
Never choose a priority that is not among the candidates of that commitment."""

USER = """Candidate priorities:
{priorities}

Commitments (each with its candidate priority ids):
{items}

Return one decision per commitment id."""

SCHEMA = {
    "type": "object",
    "properties": {"decisions": {"type": "array", "items": {
        "type": "object",
        "properties": {"commitment_id": {"type": "string"}, "priority_id": {"type": "string"},
                       "reason": {"type": "string"}},
        "required": ["commitment_id", "priority_id", "reason"], "additionalProperties": False}}},
    "required": ["decisions"], "additionalProperties": False,
}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]
PER_REQUEST = 15
K = 5


def recover(run, version: str = "v1", llm: LLM | None = None) -> dict:
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["classification"], cfg["llm"]["effort"]["classification"]
    run.record["models"]["taxonomy_recover"] = {"model": model, "effort": effort}
    run.record["prompts"]["taxonomy_recover"] = PROMPT_VERSION
    base = RESULTS / "taxonomy" / version
    tax = json.loads((base / "taxonomy.json").read_text(encoding="utf-8"))
    if tax["status"] == "validée":
        raise RuntimeError(f"taxonomie {version} déjà validée : la récupération doit précéder la validation")
    c = pd.read_parquet(base / "commitments_assigned.parquet")
    pri = tax["priorities"]
    pids = [p["priority_id"] for p in pri]
    pv = embed([f"{p['name_en']}. {p['description_en']}" for p in pri], kind="query")

    todo = c[c.priority_id.isna()].reset_index()
    tv = embed(todo.statement.tolist(), kind="query")
    cand = np.argsort(-(tv @ pv.T), axis=1)[:, :K]
    items = []
    for i in range(0, len(todo), PER_REQUEST):
        part = todo.iloc[i:i + PER_REQUEST]
        used = sorted({pids[j] for r in range(i, i + len(part)) for j in cand[r]})
        pdesc = "\n".join(f"[{p['priority_id']}] {p['name_en']}: {p['description_en']}" for p in pri
                          if p["priority_id"] in used)
        lines = "\n".join(f"[{r.commitment_id}] ({', '.join(pids[j] for j in cand[i + k])}) {r.statement}"
                          for k, r in enumerate(part.itertuples()))
        items.append((f"rec{i:05d}", SYSTEM, USER.format(priorities=pdesc, items=lines)))
    res = json_batch(llm, purpose="taxonomy-recover", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items, max_tokens=4000)

    allowed = {r.commitment_id: {pids[j] for j in cand[k]} for k, r in enumerate(todo.itertuples())}
    assigned, reasons, invalid, failed = {}, {}, 0, 0
    for cid, out in res.items():
        if not isinstance(out, dict):
            failed += 1
            run.warn(f"{cid} : {out}")
            continue
        for d in out["decisions"]:
            if d["commitment_id"] not in allowed:
                continue
            if d["priority_id"] in allowed[d["commitment_id"]]:
                assigned[d["commitment_id"]] = d["priority_id"]
            elif d["priority_id"].lower() != "none":
                invalid += 1        # priorité hors candidats : refusée, l'engagement reste exclu
            reasons[d["commitment_id"]] = d["reason"]
    mask = c.commitment_id.isin(assigned)
    c.loc[mask, "priority_id"] = c.loc[mask, "commitment_id"].map(assigned)
    c["recovered"] = mask
    c["exclusion_reason"] = np.where(c.priority_id.isna(), c.commitment_id.map(reasons), None)

    # statistiques et citations recalculées (mêmes règles qu'à la construction)
    cv = embed(c.statement.tolist(), kind="query")
    for p, v in zip(pri, pv):
        ev = c[c.priority_id == p["priority_id"]]
        top = ev.iloc[np.argsort(-(cv[ev.index.to_numpy()] @ v))[:10]]
        p.update({"n_commitments": len(ev), "n_documents": int(ev.doc_id.nunique()),
                  "n_recovered": int(ev.recovered.sum()), "first_declared": str(ev.date.min()),
                  "doc_types": ev.doc_type.value_counts().to_dict(),
                  "evidence": [{"commitment_id": r.commitment_id, "doc_id": r.doc_id, "doc_title": p_title(r),
                                "date": r.date, "unit_id": r.unit_id, "quote": r.quote, "url": r.url}
                               for r in top.itertuples()]})
    tax["corpus"]["commitments_in_priorities"] = int(c.priority_id.notna().sum())
    tax["recovery"] = {"run_id": run.id, "model": model, "prompt_version": PROMPT_VERSION,
                       "examined": len(todo), "recovered": int(mask.sum()), "left_excluded": int(len(todo) - mask.sum()),
                       "invalid_choices_refused": invalid, "failed_requests": failed}
    (base / "taxonomy.json").write_text(json.dumps(tax, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    c.to_parquet(base / "commitments_assigned.parquet", index=False)
    write_review(tax, base / "REVUE.md")
    run.count("taxonomy_recover", tax["recovery"])
    return tax["recovery"]


_titles: dict = {}


def p_title(r) -> str:
    if not _titles:
        from ..config import PROCESSED
        m = pd.read_parquet(PROCESSED / "corpus_manifest.parquet")
        _titles.update(dict(zip(m.doc_id, m.title)))
    return _titles.get(r.doc_id, "")
