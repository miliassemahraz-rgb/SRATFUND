"""Entreprises individuelles au nom d'une personne physique (décision H-22, proposée).

Le cahier des charges exclut toute donnée sur des personnes physiques. Certains participants de type PRC sont des
entrepreneurs individuels enregistrés sous leur propre nom (« KRIETSCH FLORIAN »). Ils restent dans les comptes
(ce sont des entreprises financées) mais leur nom n'apparaît dans aucune sortie : il est remplacé par un libellé
neutre construit sur le PIC.
"""
from __future__ import annotations

import hashlib
import json

import pandas as pd

from ..config import PROCESSED, settings
from ..llm import LLM, json_batch

SYSTEM = """You classify names of organisations registered as private companies in EU research funding records.
Decide for each name whether it is the personal name of a natural person (a sole trader registered under their own
first and last name, with no business name), or a business name. A surname combined with a legal form, a brand, an
activity or a place is a business name. Answer only from the name."""
USER = """For each entry, return its id and person=true only when the name is a natural person's own name.

{names}"""
SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {"id": {"type": "string"}, "person": {"type": "boolean"}},
    "required": ["id", "person"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]
PATH = PROCESSED / "natural_persons.parquet"
BATCH = 100


def detect(run, llm: LLM | None = None) -> pd.DataFrame:
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["classification"], cfg["llm"]["effort"]["classification"]
    parts = pd.read_parquet(PROCESSED / "company_participations.parquet")
    names = parts.drop_duplicates("pic")[["pic", "name"]].fillna("").sort_values("pic").reset_index(drop=True)
    items = []
    for i in range(0, len(names), BATCH):
        chunk = names.iloc[i:i + BATCH]
        lines = "\n".join(f"{r.pic}: {r.name}" for r in chunk.itertuples())
        items.append((f"persons|{i}", SYSTEM, USER.format(names=lines)))
    res = json_batch(llm, purpose="natural-persons", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items)
    flags, failed = {}, 0
    for out in res.values():
        if isinstance(out, Exception):
            failed += 1
            continue
        flags.update({str(x["id"]): bool(x["person"]) for x in out["items"]})
    names["natural_person"] = names.pic.astype(str).map(flags)
    names["checked"] = names.natural_person.notna()
    names["natural_person"] = names.natural_person.fillna(False).astype(bool)
    names[["pic", "natural_person", "checked"]].to_parquet(PATH, index=False)
    run.count("natural_persons", {"names": len(names), "persons": int(names.natural_person.sum()),
                                  "unchecked": int((~names.checked).sum()), "failed_batches": failed})
    return names


def flags() -> set:
    """PIC des entreprises individuelles au nom d'une personne (vide si la détection n'a pas tourné)."""
    if not PATH.exists():
        return set()
    d = pd.read_parquet(PATH)
    return set(d[d.natural_person].pic.astype(str))


def mask(df: pd.DataFrame, name_col: str = "name", pic_col: str = "pic") -> pd.DataFrame:
    """Remplace le nom des entreprises individuelles par un libellé neutre."""
    f = flags()
    if not f or name_col not in df:
        return df
    df = df.copy()
    hit = df[pic_col].astype(str).isin(f)
    df.loc[hit, name_col] = "Entreprise individuelle (PIC " + df.loc[hit, pic_col].astype(str) + ")"
    return df
