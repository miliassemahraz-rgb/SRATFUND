"""Étape 1 de la taxonomie : extraction des engagements (objectifs, mesures, engagements) dans les textes politiques.

Chaque engagement garde l'identifiant de l'unité source et une citation exacte, vérifiée mot à mot.
Une citation introuvable dans l'unité invalide l'engagement (compté dans le journal, jamais corrigé en silence).
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

import pandas as pd

from ..config import PROCESSED, settings
from ..llm import LLM, json_batch

SYSTEM = """You analyse official policy documents of the European Commission to extract the policy priorities it declares.
You extract only what the Commission itself states it will pursue: objectives (a target state or result), measures
(a concrete action, instrument, law, funding line or plan) and commitments (a pledge to act). You ignore background,
diagnosis, statistics, descriptions of past achievements, procedural text and statements attributed to other actors.
You never invent content: every item must be supported by a verbatim quote copied exactly from the passage it cites."""

USER = """Document: {title}
Type: {doctype} | Date: {date} | Identifier: {doc_id}

Numbered passages (each line starts with the passage identifier in square brackets):
{passages}

Extract every declared objective, measure or commitment found in these passages. For each item give:
- unit_id: the identifier of the passage containing it (exactly as shown);
- kind: "objective", "measure" or "commitment";
- statement: a self-contained restatement in English, at most 30 words, understandable without the document;
- theme: a short topic label (2 to 6 words, English);
- quote: a verbatim excerpt of that passage (at most 300 characters) that supports the item, copied character for
  character, without ellipsis.
Return an empty list if the passages contain no such item."""

SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "unit_id": {"type": "string"},
            "kind": {"type": "string", "enum": ["objective", "measure", "commitment"]},
            "statement": {"type": "string"},
            "theme": {"type": "string"},
            "quote": {"type": "string"},
        },
        "required": ["unit_id", "kind", "statement", "theme", "quote"],
        "additionalProperties": False,
    }}},
    "required": ["items"],
    "additionalProperties": False,
}

PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + str(SCHEMA)).encode()).hexdigest()[:12]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    s = re.sub(r"-\s+", "-", s)          # césures de PDF
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_ok(quote: str, unit_text: str) -> bool:
    q = norm(quote).strip(" .\"'")
    return len(q) >= 15 and q in norm(unit_text)


def chunks(units: pd.DataFrame, max_chars: int):
    buf, size = [], 0
    for u in units.itertuples():
        line = f"[{u.unit_id}] {u.text}"
        if buf and size + len(line) > max_chars:
            yield buf
            buf, size = [], 0
        buf.append(u)
        size += len(line) + 1
    if buf:
        yield buf


def extract_commitments(run, limit_docs: int | None = None, llm: LLM | None = None,
                        units_path=PROCESSED / "corpus_units.parquet",
                        manifest_path=PROCESSED / "corpus_manifest.parquet",
                        out_path=PROCESSED / "commitments.parquet") -> pd.DataFrame:
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["extraction"], cfg["llm"]["effort"]["extraction"]
    units = pd.read_parquet(units_path)
    manifest = pd.read_parquet(manifest_path).set_index("doc_id")
    doc_ids = list(units.doc_id.unique())[:limit_docs] if limit_docs else list(units.doc_id.unique())
    run.record["models"]["extraction"] = {"model": model, "effort": effort}
    run.record["prompts"]["extraction"] = PROMPT_VERSION
    rows, rejected, refused = [], 0, 0
    # toutes les requêtes d'abord, puis traitement groupé (Batch API ou relais Claude Code en parallèle)
    items, ctx = [], {}
    for doc_id in doc_ids:
        meta = manifest.loc[doc_id]
        du = units[units.doc_id == doc_id]
        texts = dict(zip(du.unit_id, du.text))
        for i, part in enumerate(chunks(du, cfg["taxonomy"]["extraction_chunk_chars"])):
            passages = "\n".join(f"[{u.unit_id}] {u.text}" for u in part)
            cid = f"{doc_id}|{i}"
            items.append((cid, SYSTEM, USER.format(title=meta.title, doctype=meta.type, date=meta.date,
                                                  doc_id=doc_id, passages=passages)))
            ctx[cid] = (doc_id, texts)
    out = json_batch(llm, purpose="taxonomy-extract", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items, max_tokens=8000)
    for cid, _, _ in items:          # ordre des documents conservé : identifiants stables d'une exécution à l'autre
        doc_id, texts = ctx[cid]
        res = out.get(cid)
        if not isinstance(res, dict):
            refused += 1
            run.warn(f"{cid} : {res}")
            continue
        for it in res["items"]:
            it["unit_id"] = it["unit_id"].strip().strip("[]").strip()   # le prompt affiche « [id] texte »
            if it["unit_id"] not in texts or not quote_ok(it["quote"], texts[it["unit_id"]]):
                rejected += 1
                continue
            rows.append({"doc_id": doc_id, **it, "model": model, "prompt_version": PROMPT_VERSION,
                         "run_id": run.id})
    df = pd.DataFrame(rows)
    if not df.empty:
        df.insert(0, "commitment_id", [f"C{i:06d}" for i in range(1, len(df) + 1)])
    df.to_parquet(out_path, index=False)
    run.count("commitments", len(df))
    run.count("rejected_bad_quote", rejected)
    run.count("failed_chunks", refused)
    run.count("documents", len(doc_ids))
    return df
