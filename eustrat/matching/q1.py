"""Q1 : la stratégie est-elle déclinée en appels ? Matching priorités x appels.

1. Présélection : pour chaque appel, les k priorités les plus proches (embeddings).
2. Classification : une requête par appel évalue ses k priorités candidates (score 0-1, justification, citations
   des deux côtés). Les citations sont vérifiées ; un lien sans citation vérifiable est déclassé.
3. Catégories par seuils (config) ; appel « orphelin » si aucune priorité n'atteint le seuil « partiel ».
4. Confiance par lien : accord embeddings/LLM, stabilité sur répétition (échantillon), qualité des entrées.
Un score élevé indique une correspondance de contenu, pas une causalité.
"""
from __future__ import annotations

import hashlib
import json
import random

import numpy as np
import pandas as pd

from ..config import PROCESSED, RESULTS, settings
from ..embed import embed
from ..llm import LLM, json_batch
from ..taxonomy.extract import quote_ok
from ..taxonomy.freeze import current

SYSTEM = """You assess whether European Union funding calls implement policy priorities declared by the European
Commission. You compare the text of one call with several candidate priorities, each described and supported by
quotes from Commission documents. You judge content only: what the call funds and expects, against what the
priority pursues. Shared vocabulary or a shared sector is not enough. You never invent text: quotes from the call
must be copied verbatim from the call text."""

USER = """CALL {topic_id} ({programme}, opening {opening_date})
Title: {title}
Text:
{text}

CANDIDATE PRIORITIES
{priorities}

For each candidate priority, return:
- priority_id;
- score between 0 and 1, using this scale: 1.0 the call's main purpose directly implements the priority;
  0.7 the call explicitly and substantially contributes to it; 0.4 partial or indirect contribution (secondary
  objective, enabling activity); 0.1 same field but a different aim; 0.0 unrelated;
- justification in French, at most 40 words, stating what in the call matches or does not match;
- call_quote: a verbatim excerpt of the call text (at most 250 characters) supporting the score, or an empty string
  when the score is below 0.4;
- evidence_id: the identifier of the priority quote that best matches the call (one of the [E...] given for that
  priority)."""

SCHEMA = {
    "type": "object",
    "properties": {"assessments": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "priority_id": {"type": "string"}, "score": {"type": "number"},
            "justification": {"type": "string"}, "call_quote": {"type": "string"},
            "evidence_id": {"type": "string"},
        },
        "required": ["priority_id", "score", "justification", "call_quote", "evidence_id"],
        "additionalProperties": False}}},
    "required": ["assessments"], "additionalProperties": False,
}

PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]
MAX_CALL_CHARS = 6000


def call_text(r) -> str:
    parts = [r.expected_outcome, r.objective, r.scope] if (r.expected_outcome or r.scope or r.objective) \
        else [r.description]
    return "\n\n".join(p for p in parts if p)[:MAX_CALL_CHARS]


def priority_block(p: dict, n_evidence: int = 3) -> tuple[str, dict]:
    ev = p["evidence"][:n_evidence]
    ids = {f"E{p['priority_id']}-{i + 1}": e for i, e in enumerate(ev)}
    lines = [f"[{p['priority_id']}] {p['name_en']}: {p['description_en']}"]
    lines += [f"  [{k}] \"{e['quote']}\" ({e['doc_title']}, {e['date']})" for k, e in ids.items()]
    return "\n".join(lines), ids


def preselect(calls: pd.DataFrame, priorities: list[dict], k: int) -> pd.DataFrame:
    pv = embed([f"{p['name_en']}. {p['description_en']}" for p in priorities], kind="query")
    cv = embed([f"{r.title}. {call_text(r)[:1500]}" for r in calls.itertuples()], kind="passage")
    sim = cv @ pv.T
    rows = []
    for i, r in enumerate(calls.itertuples()):
        order = np.argsort(-sim[i])[:k]
        pct = (sim[i].argsort().argsort() / (len(priorities) - 1)) if len(priorities) > 1 else np.ones(1)
        for rank, j in enumerate(order, 1):
            rows.append({"topic_id": r.topic_id, "priority_id": priorities[j]["priority_id"], "rank": rank,
                         "similarity": float(sim[i, j]), "sim_percentile": float(pct[j])})
    return pd.DataFrame(rows)


def _requests(calls, cands, pmap, variant: int = 0):
    """variant > 0 : mêmes candidats dans un autre ordre (test de stabilité, clé de cache distincte)."""
    items, evid = [], {}
    for r in calls.itertuples():
        pids = cands[cands.topic_id == r.topic_id].sort_values("rank").priority_id.tolist()
        if variant:
            random.Random(f"{r.topic_id}-{variant}").shuffle(pids)
        blocks = []
        for pid in pids:
            b, ids = priority_block(pmap[pid])
            blocks.append(b)
            evid.update(ids)
        user = USER.format(topic_id=r.topic_id, programme=r.programme, opening_date=r.opening_date, title=r.title,
                           text=call_text(r), priorities="\n\n".join(blocks))
        items.append((f"{r.topic_id}|v{variant}", SYSTEM, user))
    return items, evid


def category(score: float, has_quote: bool) -> str:
    t = settings()["verdicts"]
    if score >= t["declined"] and has_quote:
        return "décliné"
    if score >= t["partial"] and has_quote:
        return "partiellement décliné"
    return "non décliné"


def run_q1(run, llm: LLM | None = None, stability_share: float = 0.05, allow_draft: bool = False,
           limit: int | None = None, calls: pd.DataFrame | None = None, out_dir=None, tag: str = "q1",
           version: str | None = None) -> dict:
    """`calls`, `out_dir`, `tag` : classer d'autres appels (appels d'origine de Q2, H-23) avec la même méthode,
    sans toucher aux résultats Q1 validés."""
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["classification"], cfg["llm"]["effort"]["classification"]
    tax = current(allow_draft=allow_draft)
    run.record["models"]["q1"] = {"model": model, "effort": effort, "taxonomy": tax["version"],
                                  "taxonomy_sha256": tax.get("sha256")}
    run.record["prompts"]["q1"] = PROMPT_VERSION
    priorities = tax["priorities"]
    pmap = {p["priority_id"]: p for p in priorities}

    calls = pd.read_parquet(PROCESSED / "calls.parquet") if calls is None else calls
    excluded = calls[~calls.has_text]
    calls = calls[calls.has_text].reset_index(drop=True)
    if limit:          # essai de la chaîne sur un échantillon fixe
        calls = calls.sample(n=min(limit, len(calls)), random_state=0).reset_index(drop=True)
    cands = preselect(calls, priorities, cfg["verdicts"]["preselection_k"])

    items, evid = _requests(calls, cands, pmap)
    res = json_batch(llm, purpose=f"{tag}-classify", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items)

    # Répétition sur un échantillon (ordre des candidats permuté) pour mesurer la stabilité
    sample = calls.sample(frac=stability_share, random_state=0) if stability_share else calls.iloc[:0]
    rep_items, _ = _requests(sample, cands, pmap, variant=1)
    rep = json_batch(llm, purpose=f"{tag}-stability", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=rep_items) if rep_items else {}

    texts = {r.topic_id: f"{r.title}\n{call_text(r)}" for r in calls.itertuples()}
    rows, failed = [], []
    for cid, out in res.items():
        tid = cid.split("|")[0]
        if isinstance(out, Exception):
            failed.append({"topic_id": tid, "raison": str(out)})
            continue
        allowed = set(cands[cands.topic_id == tid].priority_id)
        for a in out["assessments"]:
            if a["priority_id"] not in allowed:
                continue
            q_ok = bool(a["call_quote"]) and quote_ok(a["call_quote"], texts[tid])
            e = evid.get(a["evidence_id"]) if a["evidence_id"].startswith(f"E{a['priority_id']}-") else None
            score = float(min(1, max(0, a["score"])))
            rows.append({"topic_id": tid, "priority_id": a["priority_id"], "score": score,
                         "justification": a["justification"], "call_quote": a["call_quote"] if q_ok else "",
                         "call_quote_verified": q_ok,
                         "priority_quote": e["quote"] if e else None, "priority_doc": e["doc_id"] if e else None,
                         "priority_doc_url": e["url"] if e else None, "priority_doc_date": e["date"] if e else None})
    links = pd.DataFrame(rows).merge(cands, on=["topic_id", "priority_id"], how="left")

    # Stabilité : écart absolu de score entre passage principal et répétition
    rep_scores = {}
    for cid, out in rep.items():
        if not isinstance(out, Exception):
            for a in out["assessments"]:
                rep_scores[(cid.split("|")[0], a["priority_id"])] = float(a["score"])
    links["repeat_score"] = [rep_scores.get((t, p)) for t, p in zip(links.topic_id, links.priority_id)]

    links["category"] = [category(s, q) for s, q in zip(links.score, links.call_quote_verified)]
    # Confiance : moyenne des composantes disponibles, chacune dans [0, 1]
    agree = 1 - (links.score - links.sim_percentile).abs()
    stab = 1 - (links.score - links.repeat_score).abs()
    quality = (calls.set_index("topic_id").description.str.len().clip(upper=3000) / 3000).reindex(links.topic_id).to_numpy()
    quality = quality * np.where(links.call_quote_verified | (links.score < cfg["verdicts"]["partial"]), 1, 0.5)
    comp = pd.DataFrame({"accord": agree, "stabilite": stab, "qualite": quality})
    links["confidence"] = comp.mean(axis=1, skipna=True).round(3)
    links = links.merge(calls[["topic_id", "call_id", "programme", "title", "opening_date", "opening_year",
                               "window", "budget_eur", "budget_shared", "url"]], on="topic_id", how="left")
    links["priority_name_fr"] = links.priority_id.map(lambda p: pmap[p]["name_fr"])
    links["domain_fr"] = links.priority_id.map(lambda p: pmap[p]["domain_fr"])

    summary = summarise(links, calls, priorities, cfg)
    stability = {"échantillon": len(rep_items), "écart_moyen": float((links.score - links.repeat_score).abs().mean())
                 if links.repeat_score.notna().any() else None,
                 "accord_catégorie": float((links.dropna(subset=["repeat_score"]).apply(
                     lambda r: category(r.score, r.call_quote_verified) == category(r.repeat_score, r.call_quote_verified),
                     axis=1)).mean()) if links.repeat_score.notna().any() else None}
    out = out_dir or RESULTS / "q1" / (version or tax["version"])
    out.mkdir(parents=True, exist_ok=True)
    links.to_parquet(out / "links.parquet", index=False)
    summary["calls"].to_parquet(out / "calls_summary.parquet", index=False)
    summary["priorities"].to_parquet(out / "priorities_summary.parquet", index=False)
    meta = {"run_id": run.id, "taxonomy": tax["version"], "prompt_version": PROMPT_VERSION, "model": model,
            "calls_analysed": len(calls), "calls_excluded_no_text": len(excluded), "calls_failed": len(failed),
            "failures": failed[:50], "stability": stability, "thresholds": cfg["verdicts"],
            "sample": limit}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    run.count(tag, {k: v for k, v in meta.items() if k not in ("failures",)})
    return {"links": links, **summary, "meta": meta}


def summarise(links: pd.DataFrame, calls: pd.DataFrame, priorities: list[dict], cfg) -> dict:
    linked = links[links.category != "non décliné"].copy()
    # Budget pondéré : le budget d'un appel est réparti entre ses priorités liées au prorata des scores (additif)
    tot = linked.groupby("topic_id").score.transform("sum")
    linked["budget_weighted_eur"] = linked.budget_eur * linked.score / tot
    rank = {"décliné": 2, "partiellement décliné": 1, "non décliné": 0}
    best = (links.assign(_r=links.category.map(rank)).sort_values(["_r", "score"], ascending=False)
            .drop_duplicates("topic_id"))
    cs = calls[["topic_id", "programme", "window", "opening_year", "budget_eur"]].merge(
        best[["topic_id", "priority_id", "score", "category"]], on="topic_id", how="left")
    # orphelin : aucun lien validé (score au-dessus du seuil partiel ET citation de l'appel vérifiée)
    cs["orphan"] = ~cs.topic_id.isin(set(linked.topic_id))
    pr = []
    for p in priorities:
        lp = linked[linked.priority_id == p["priority_id"]]
        l = lp[lp.window == "2024-2026"]          # période étudiée ; le témoin 2023 est compté à part
        c = lp[lp.window == "témoin 2023"]
        pr.append({"priority_id": p["priority_id"], "domain_fr": p["domain_fr"], "name_fr": p["name_fr"],
                   "first_declared": p["first_declared"],
                   "n_calls_declined": int((l.category == "décliné").sum()),
                   "n_calls_partial": int((l.category == "partiellement décliné").sum()),
                   "n_calls_2024_2026": len(l),
                   "n_calls_control_2023": len(c),
                   "n_calls_control_2023_declined": int((c.category == "décliné").sum()),
                   "budget_weighted_eur": float(l.budget_weighted_eur.sum(skipna=True)),
                   "budget_linked_calls_eur_non_additive": float(l.budget_eur.sum(skipna=True)),
                   "covered": bool((l.category == "décliné").any())})
    return {"calls": cs, "priorities": pd.DataFrame(pr)}


def evident_cases(run, n: int = 20, llm: LLM | None = None, allow_draft: bool = False) -> dict:
    """Contrôle automatique : pour n priorités tirées au hasard, un appel fictif est construit à partir de leurs
    propres citations. L'outil doit le rattacher à cette priorité (catégorie « décliné »). Taux de réussite publié."""
    cfg = settings()
    llm = llm or LLM(run)
    tax = current(allow_draft=allow_draft)
    priorities = tax["priorities"]
    pmap = {p["priority_id"]: p for p in priorities}
    picks = random.Random(0).sample(priorities, min(n, len(priorities)))
    fake = pd.DataFrame([{
        "topic_id": f"EVIDENT-{p['priority_id']}", "programme": "TEST", "opening_date": "2025-01-01",
        "title": p["name_en"], "expected_outcome": " ".join(e["quote"] for e in p["evidence"][3:8]) or
        " ".join(e["quote"] for e in p["evidence"]), "objective": "", "scope": "", "description": ""} for p in picks])
    cands = preselect(fake, priorities, cfg["verdicts"]["preselection_k"])
    items, _ = _requests(fake, cands, pmap)
    res = json_batch(llm, purpose="q1-evident", model=cfg["llm"]["models"]["classification"],
                     effort=cfg["llm"]["effort"]["classification"], prompt_version=PROMPT_VERSION, schema=SCHEMA,
                     items=items)
    ok, in_presel = 0, 0
    for p in picks:
        tid = f"EVIDENT-{p['priority_id']}"
        in_presel += p["priority_id"] in set(cands[cands.topic_id == tid].priority_id)
        out = res.get(f"{tid}|v0")
        if isinstance(out, dict):
            s = {a["priority_id"]: a["score"] for a in out["assessments"]}
            ok += s.get(p["priority_id"], 0) >= cfg["verdicts"]["declined"]
    result = {"cas": len(picks), "présélection_correcte": in_presel, "classés_décliné": ok,
              "taux_réussite": ok / len(picks) if picks else None}
    run.count("evident_cases", result)
    return result
