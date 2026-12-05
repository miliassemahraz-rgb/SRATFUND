"""Signaux de programmation (J6) : appels déjà annoncés pour 2027-2028 et proposition de budget 2028-2034.

- Appels programmés : topics du portail F&T dont l'ouverture tombe en 2027 ou 2028, classés avec la méthode Q1
  et la taxonomie figée v1 (dossier results/forecast/programmation ; les résultats Q1 validés ne sont pas touchés).
- Budget 2028-2034 : textes de la proposition de la Commission (config/mff_2028_2034.yaml), engagements
  rattachés aux priorités v1 sans en créer (assign), et enveloppes par instrument. Une enveloppe n'est retenue
  que si sa citation est retrouvée mot à mot dans le texte ; sinon elle est « non chiffrée ».
"""
from __future__ import annotations

import hashlib
import json
import re

import pandas as pd
import yaml

from ..config import CONFIG_DIR, PROCESSED, RESULTS, settings
from ..llm import LLM, json_batch
from ..matching.q1 import run_q1
from ..sources import ft
from ..taxonomy.extract import quote_ok
from .envelopes import dedup_envelopes

WINDOW = ("2027-01-01", "2028-12-31")
PROG_DIR = RESULTS / "forecast" / "programmation"
MFF_DIR = RESULTS / "forecast" / "mff"
MFF_PROCESSED = PROCESSED / "mff"
COLS = ["topic_id", "programme", "opening_date", "budget_eur"]


def _save(df: pd.DataFrame) -> None:
    PROG_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(PROCESSED / "calls_programmed.parquet", index=False)
    df[COLS].to_parquet(PROG_DIR / "calls.parquet", index=False)


def programmed_calls(run) -> pd.DataFrame:
    calls = ft.collect_calls(WINDOW[0], run=run)
    if calls.empty:
        return pd.DataFrame(columns=COLS)
    d = calls.opening_date.astype(str).str[:10]
    from .history import prepare
    calls = prepare(calls[(d >= WINDOW[0]) & (d <= WINDOW[1])].reset_index(drop=True), "programmation 2027-2028")
    _save(calls)
    if not calls.empty:
        run_q1(run, calls=calls, out_dir=PROG_DIR, tag="q1-programmation")
    return calls[COLS]


# --- Enveloppes de la proposition 2028-2034 -------------------------------------------------------------------

SYSTEM = """You read legislative proposals and communications of the European Commission on the EU budget
2028-2034. You extract only the financial envelopes the text itself proposes for a named programme, fund or
instrument. You never compute, convert or infer an amount: each envelope must be supported by a verbatim quote."""

USER = """Document: {title} ({doc_id})

Numbered passages:
{passages}

List every financial envelope proposed for a named programme, fund, instrument or policy window for 2028-2034.
For each give:
- unit_id: the passage identifier (exactly as shown);
- instrument: the programme, fund or window name as written (English);
- amount_eur: the amount in euro as a plain number (e.g. 409000000000 for EUR 409 billion), in current prices
  as stated;
- quote: a verbatim excerpt of that passage (at most 300 characters) containing the amount, copied character for
  character.
Return an empty list if there is none."""

SCHEMA = {
    "type": "object",
    "properties": {"envelopes": {"type": "array", "items": {
        "type": "object",
        "properties": {"unit_id": {"type": "string"}, "instrument": {"type": "string"},
                       "amount_eur": {"type": "number"}, "quote": {"type": "string"}},
        "required": ["unit_id", "instrument", "amount_eur", "quote"], "additionalProperties": False}}},
    "required": ["envelopes"], "additionalProperties": False,
}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + str(SCHEMA)).encode()).hexdigest()[:12]
MONEY = re.compile(r"(?:EUR|€)\s*\d|\d\s*(?:billion|million)", re.I)


def extract_envelopes(units: pd.DataFrame, titles: dict, run, llm: LLM | None = None,
                      max_chars: int = 12000) -> pd.DataFrame:
    """Enveloppes citées. Seules les unités qui mentionnent un montant sont envoyées au modèle."""
    from ..taxonomy.extract import chunks
    cfg = settings()
    model, effort = cfg["llm"]["models"]["extraction"], cfg["llm"]["effort"]["extraction"]
    llm = llm or LLM(run)
    run.record["models"]["mff-envelopes"] = {"model": model, "effort": effort}
    run.record["prompts"]["mff-envelopes"] = PROMPT_VERSION
    u = units[units.text.str.contains(MONEY)]
    items, texts = [], dict(zip(units.unit_id, units.text))
    for doc_id, du in u.groupby("doc_id", sort=False):
        for i, part in enumerate(chunks(du, max_chars)):
            passages = "\n".join(f"[{x.unit_id}] {x.text}" for x in part)
            items.append((f"{doc_id}|{i}", SYSTEM, USER.format(title=titles.get(doc_id, doc_id), doc_id=doc_id,
                                                              passages=passages)))
    res = json_batch(llm, purpose="mff-envelopes", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items, max_tokens=4000)
    rows = []
    for cid, out in res.items():
        if not isinstance(out, dict):
            run.warn(f"mff-envelopes {cid} : {out}")
            continue
        for e in out["envelopes"]:
            uid = e["unit_id"].strip().strip("[]").strip()   # le prompt affiche « [id] texte »
            ok = uid in texts and quote_ok(e["quote"], texts[uid])
            rows.append({"doc_id": cid.split("|")[0], "unit_id": uid, "instrument": e["instrument"],
                         "amount_eur": float(e["amount_eur"]) if ok else None, "quote": e["quote"] if ok else None,
                         "statut": "chiffrée" if ok else "non chiffrée"})
    return pd.DataFrame(rows, columns=["doc_id", "unit_id", "instrument", "amount_eur", "quote", "statut"]
                        ).astype({"amount_eur": object})


def mff_config() -> dict:
    return yaml.safe_load((CONFIG_DIR / "mff_2028_2034.yaml").read_text(encoding="utf-8"))


def mff_signals(run) -> pd.DataFrame:
    """Collecte (CELLAR), segmentation, engagements rattachés aux priorités v1, enveloppes citées."""
    from ..corpus.collect import TEXT_DIR, cellar_items, fetch_cellar
    from ..corpus.segment import segment_all
    from ..http import SourceError
    MFF_PROCESSED.mkdir(parents=True, exist_ok=True)
    MFF_DIR.mkdir(parents=True, exist_ok=True)
    docs = mff_config()["documents"]
    items = cellar_items([d["celex"] for d in docs])
    rows = []
    for d in docs:
        try:
            text, meta = fetch_cellar(d["celex"], items.get(d["celex"], {}))
            (TEXT_DIR / f"{d['celex']}.txt").write_text(text, encoding="utf-8")
            rows.append({"doc_id": d["celex"], "type": d["type"], "title": d["title"], "date": d["date"],
                         "url": meta["url"], "format": meta["format"], "n_chars": len(text), "status": "ok"})
        except SourceError as e:
            run.warn(f"budget 2028-2034 : {d['celex']} non collecté ({e})")
            rows.append({"doc_id": d["celex"], "type": d["type"], "title": d["title"], "date": d["date"],
                         "url": None, "format": None, "n_chars": 0, "status": f"échec : {e}"})
    man = pd.DataFrame(rows)
    man_p, units_p = MFF_PROCESSED / "manifest.parquet", MFF_PROCESSED / "units.parquet"
    man.to_parquet(man_p, index=False)
    units = segment_all(manifest_path=man_p, units_path=units_p)
    out, reuse = _mff_commitments(run)
    env = extract_envelopes(units, dict(zip(man.doc_id, man.title)), run)
    env.to_parquet(MFF_DIR / "envelopes.parquet", index=False)          # brut, pour l'audit
    dedup = dedup_envelopes(env, docs).assign(document=lambda x: x.doc_id.map(dict(zip(man.doc_id, man.title))))
    dedup.to_parquet(MFF_DIR / "envelopes_dedup.parquet", index=False)
    meta = {"run_id": run.id, "documents": int((man.status == "ok").sum()),
            "documents_echec": man.loc[man.status != "ok", "doc_id"].tolist(), "engagements": len(out),
            "rattaches": int(out.priority_id.notna().sum()), "enveloppes_chiffrees": int((env.statut == "chiffrée").sum()),
            "enveloppes_non_chiffrees": int((env.statut != "chiffrée").sum()),
            "enveloppes_dedoublonnees": len(dedup)}
    if reuse:
        meta["reextraction"] = {"run_id": run.id, **reuse}
    (MFF_DIR / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("mff", meta)
    return out


def _mff_commitments(run) -> tuple[pd.DataFrame, dict | None]:
    """Engagements des textes déjà collectés et segmentés (data/processed/mff), rattachés aux priorités v1 ; un
    rattachement antérieur est réutilisé (seuls les engagements nouveaux passent au modèle)."""
    from ..taxonomy.extract import extract_commitments
    from ..taxonomy.freeze import current
    from . import assign as A
    man_p, units_p, com_p = (MFF_PROCESSED / f for f in ("manifest.parquet", "units.parquet", "commitments.parquet"))
    out_p = MFF_DIR / "commitments_assigned.parquet"
    old = pd.read_parquet(out_p) if out_p.exists() else None
    man = pd.read_parquet(man_p)
    com = extract_commitments(run, units_path=units_p, manifest_path=man_p, out_path=com_p)
    com["commitment_id"] = "M" + com.commitment_id.astype(str)
    m = man.set_index("doc_id")
    com["date"], com["doc_type"], com["url"] = com.doc_id.map(m.date), com.doc_id.map(m.type), com.doc_id.map(m.url)
    out, reuse = A.assign_reusing(com, old, current(), run, purpose="mff-assign")
    out.to_parquet(out_p, index=False)
    return out, reuse


def mff_commitments(run) -> pd.DataFrame:
    """Réextraction des seuls engagements du budget 2028-2034 (ni collecte, ni enveloppes) ; meta.json mis à jour
    pour les engagements, les champs des enveloppes sont gardés tels quels."""
    out, reuse = _mff_commitments(run)
    p = MFF_DIR / "meta.json"
    meta = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    meta.update({"engagements": len(out), "rattaches": int(out.priority_id.notna().sum())})
    if reuse:
        meta["reextraction"] = {"run_id": run.id, **reuse}
    p.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("mff", meta)
    return out
