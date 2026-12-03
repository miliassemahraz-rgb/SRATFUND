"""Étape 2 de la taxonomie : regroupement des engagements et construction d'une hiérarchie domaines > priorités.

1. Embeddings des engagements, regroupement en groupes thématiques (k-moyennes, graine fixe).
2. Le LLM (modèle « taxonomy ») organise les groupes en domaines et priorités ; chaque groupe est placé une fois
   ou exclu avec une raison. Le placement est vérifié ; les groupes oubliés repassent une fois au LLM.
3. Chaque priorité garde ses passages sources (citations exactes, document, date, URL).
La taxonomie produite a le statut « proposée » : elle n'est utilisée qu'après validation (taxonomy-validate).
"""
from __future__ import annotations

import hashlib
import json
from datetime import date

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans

from ..config import PROCESSED, RESULTS, settings
from ..embed import embed
from ..llm import LLM

SYSTEM = """You build a taxonomy of the policy priorities declared by the European Commission for 2024-2026.
You receive groups of extracted policy statements (objectives, measures, commitments), each group with an identifier,
its size, the number of distinct source documents and representative statements. You organise them into a two-level
hierarchy: domains (broad areas) and priorities (a specific declared policy aim that funding calls could implement).
Rules:
- Stay faithful to the statements: name only what they say, do not add priorities absent from the input.
- A priority must be specific enough to decide whether a given research or innovation call serves it, and broad
  enough to gather several statements. Merge near-duplicates; split groups that mix unrelated aims only by assigning
  the whole group to its dominant priority.
- Exclude groups that are not policy priorities (procedural, institutional housekeeping, background) with a reason.
- Every group identifier must appear exactly once: either in one priority or in the excluded list."""

USER = """There are {n} groups. Target: {dmin} to {dmax} domains and {pmin} to {pmax} priorities in total.

For each priority give: an identifier (P01, P02, ...), a short English name, a French name, an English description of
2 to 3 sentences written so it can be compared with the text of funding calls (what is pursued, by which means, for
whom), and the list of group identifiers it gathers. Domains have an identifier (D01, D02, ...), an English name and
a French name.

Groups:
{groups}"""

REPAIR = """The following groups were not placed. Assign each to one existing priority identifier or exclude it with a
reason. Existing priorities:
{priorities}

Groups:
{groups}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "domains": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "domain_id": {"type": "string"}, "name_en": {"type": "string"}, "name_fr": {"type": "string"},
                "priorities": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "priority_id": {"type": "string"}, "name_en": {"type": "string"},
                        "name_fr": {"type": "string"}, "description_en": {"type": "string"},
                        "group_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["priority_id", "name_en", "name_fr", "description_en", "group_ids"],
                    "additionalProperties": False}},
            },
            "required": ["domain_id", "name_en", "name_fr", "priorities"], "additionalProperties": False}},
        "excluded": {"type": "array", "items": {
            "type": "object", "properties": {"group_id": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["group_id", "reason"], "additionalProperties": False}},
    },
    "required": ["domains", "excluded"], "additionalProperties": False,
}

REPAIR_SCHEMA = {
    "type": "object",
    "properties": {"placements": {"type": "array", "items": {
        "type": "object",
        "properties": {"group_id": {"type": "string"}, "priority_id": {"type": ["string", "null"]},
                       "reason": {"type": "string"}},
        "required": ["group_id", "priority_id", "reason"], "additionalProperties": False}}},
    "required": ["placements"], "additionalProperties": False,
}

PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + REPAIR + json.dumps(SCHEMA)).encode()).hexdigest()[:12]


def cluster(commitments: pd.DataFrame, vecs: np.ndarray) -> np.ndarray:
    n = len(commitments)
    k = int(min(400, max(20, round(n / 30))))
    km = KMeans(n_clusters=k, n_init=10, random_state=0).fit(vecs)
    return km.labels_


def describe_groups(c: pd.DataFrame, vecs: np.ndarray, labels: np.ndarray, per_group: int = 8) -> list[dict]:
    groups = []
    for g in sorted(set(labels)):
        idx = np.where(labels == g)[0]
        centroid = vecs[idx].mean(0)
        order = idx[np.argsort(-(vecs[idx] @ centroid))]
        sub = c.iloc[idx]
        groups.append({"group_id": f"G{g:03d}", "size": len(idx), "n_docs": sub.doc_id.nunique(),
                       "statements": [c.iloc[i].statement for i in order[:per_group]]})
    return groups


def _fmt(groups):
    return "\n".join(f"{g['group_id']} (size {g['size']}, {g['n_docs']} documents): " + " | ".join(g["statements"])
                     for g in groups)


def build_taxonomy(run, version: str = "v1", llm: LLM | None = None) -> dict:
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["taxonomy"], cfg["llm"]["effort"]["taxonomy"]
    run.record["models"]["taxonomy"] = {"model": model, "effort": effort, "embeddings": cfg["embeddings"]["model"]}
    run.record["prompts"]["taxonomy"] = PROMPT_VERSION

    c = pd.read_parquet(PROCESSED / "commitments.parquet")
    manifest = pd.read_parquet(PROCESSED / "corpus_manifest.parquet").set_index("doc_id")
    vecs = embed(c.statement.tolist(), kind="query")
    labels = cluster(c, vecs)
    c["group_id"] = [f"G{g:03d}" for g in labels]
    groups = describe_groups(c, vecs, labels)
    n = len(groups)

    out = llm.json(purpose="taxonomy-build", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                   system=SYSTEM, schema=SCHEMA, max_tokens=64000,
                   user=USER.format(n=n, dmin=6, dmax=15, pmin=max(20, n // 8), pmax=max(40, n // 3),
                                    groups=_fmt(groups)))

    placed = {}
    for d in out["domains"]:
        for p in d["priorities"]:
            for gid in p["group_ids"]:
                placed.setdefault(gid, []).append(p["priority_id"])
    excluded = {e["group_id"]: e["reason"] for e in out["excluded"]}
    dup = {g: ps for g, ps in placed.items() if len(ps) > 1}
    for g, ps in dup.items():                 # placement multiple : on garde le premier, on le signale
        run.warn(f"groupe {g} placé dans plusieurs priorités {ps} : conservé dans {ps[0]}")
        placed[g] = ps[:1]
    missing = [g for g in groups if g["group_id"] not in placed and g["group_id"] not in excluded]
    if missing:
        plist = "\n".join(f"{p['priority_id']}: {p['name_en']}" for d in out["domains"] for p in d["priorities"])
        rep = llm.json(purpose="taxonomy-repair", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                       system=SYSTEM, schema=REPAIR_SCHEMA, max_tokens=16000,
                       user=REPAIR.format(priorities=plist, groups=_fmt(missing)))
        valid = {p["priority_id"] for d in out["domains"] for p in d["priorities"]}
        for pl in rep["placements"]:
            if pl["priority_id"] in valid:
                placed[pl["group_id"]] = [pl["priority_id"]]
            else:
                excluded[pl["group_id"]] = pl["reason"]
    still = [g["group_id"] for g in groups if g["group_id"] not in placed and g["group_id"] not in excluded]
    for g in still:
        excluded[g] = "non placé par le modèle après deux passes"
        run.warn(f"groupe {g} non placé après deux passes")

    group_to_priority = {g: ps[0] for g, ps in placed.items()}
    c["priority_id"] = c.group_id.map(group_to_priority)
    c["date"] = c.doc_id.map(manifest["date"])
    c["doc_title"] = c.doc_id.map(manifest["title"])
    c["doc_type"] = c.doc_id.map(manifest["type"])
    c["url"] = c.doc_id.map(manifest["url"])

    priorities = []
    for d in out["domains"]:
        for p in d["priorities"]:
            ev = c[c.priority_id == p["priority_id"]]
            if ev.empty:
                run.warn(f"priorité {p['priority_id']} sans engagement : retirée")
                continue
            pv = embed([p["description_en"]], kind="query")[0]
            ev_vecs = vecs[ev.index.to_numpy()]
            top = ev.iloc[np.argsort(-(ev_vecs @ pv))[:10]]
            priorities.append({
                "priority_id": p["priority_id"], "domain_id": d["domain_id"], "domain_en": d["name_en"],
                "domain_fr": d["name_fr"], "name_en": p["name_en"], "name_fr": p["name_fr"],
                "description_en": p["description_en"], "group_ids": sorted(set(ev.group_id)),
                "n_commitments": len(ev), "n_documents": ev.doc_id.nunique(),
                "first_declared": str(ev.date.min()), "doc_types": ev.doc_type.value_counts().to_dict(),
                "evidence": [{"commitment_id": r.commitment_id, "doc_id": r.doc_id, "doc_title": r.doc_title,
                              "date": r.date, "unit_id": r.unit_id, "quote": r.quote, "url": r.url}
                             for r in top.itertuples()],
            })

    tax = {
        "version": version, "status": "proposée", "created": date.today().isoformat(), "run_id": run.id,
        "models": {"extraction": cfg["llm"]["models"]["extraction"], "taxonomy": model,
                   "embeddings": cfg["embeddings"]["model"]},
        "prompt_version": PROMPT_VERSION,
        "corpus": {"documents": int(manifest.status.eq("ok").sum()), "commitments": len(c),
                   "commitments_in_priorities": int(c.priority_id.notna().sum()), "groups": n,
                   "groups_excluded": len(excluded)},
        "excluded_groups": [{"group_id": g, "reason": r, "size": int((c.group_id == g).sum()),
                             "examples": c[c.group_id == g].statement.head(3).tolist()} for g, r in excluded.items()],
        "priorities": priorities,
    }
    outdir = RESULTS / "taxonomy" / version
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "taxonomy.json").write_text(json.dumps(tax, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    c.drop(columns=["doc_title"]).to_parquet(outdir / "commitments_assigned.parquet", index=False)
    write_review(tax, outdir / "REVUE.md")
    run.output("taxonomy", path=str(outdir), priorities=len(priorities))
    run.count("priorities", len(priorities))
    run.count("groups_excluded", len(excluded))
    return tax


def write_review(tax: dict, path) -> None:
    """Document de validation pour le commanditaire (français)."""
    lines = [f"# Taxonomie des priorités {tax['version']} : à valider", "",
             f"Statut : **{tax['status']}**. Créée le {tax['created']} (exécution {tax['run_id']}).", "",
             f"Corpus : {tax['corpus']['documents']} documents, {tax['corpus']['commitments']} engagements extraits, "
             f"dont {tax['corpus']['commitments_in_priorities']} rattachés à une priorité. "
             f"{tax['corpus']['groups_excluded']} groupes sur {tax['corpus']['groups']} exclus (liste en fin de document).", "",
             *([f"Passe de récupération : {tax['recovery']['examined']} engagements exclus réexaminés un par un, "
                f"{tax['recovery']['recovered']} rattachés à une priorité existante, "
                f"{tax['recovery']['left_excluded']} laissés exclus (aucune priorité créée ni modifiée).", ""]
               if tax.get("recovery") else []),
             "Pour valider : `python -m eustrat taxonomy-validate --version " + tax["version"] + "`. "
             "Pour corriger : modifier `taxonomy.json` (noms, descriptions, fusions) puis valider.", ""]
    dom = None
    for p in tax["priorities"]:
        if p["domain_id"] != dom:
            dom = p["domain_id"]
            lines += [f"## {p['domain_id']} {p['domain_fr']}", ""]
        lines += [f"### {p['priority_id']} {p['name_fr']}", "",
                  f"*{p['name_en']}* : {p['description_en']}", "",
                  f"{p['n_commitments']} engagements, {p['n_documents']} documents, première mention : "
                  f"{p['first_declared']}.", ""]
        for e in p["evidence"][:3]:
            lines.append(f"- « {e['quote']} » ({e['doc_title']}, {e['date']}, [{e['doc_id']}]({e['url']}))")
        lines.append("")
    lines += ["## Groupes exclus", ""]
    for g in tax["excluded_groups"]:
        lines.append(f"- {g['group_id']} ({g['size']} engagements) : {g['reason']}. Exemples : "
                     + " | ".join(g["examples"]))
    path.write_text("\n".join(lines), encoding="utf-8")
