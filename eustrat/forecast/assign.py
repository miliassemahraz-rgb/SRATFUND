"""Rattachement d'engagements nouveaux (textes 2021-2023, proposition de budget 2028-2034) aux priorités figées v1.

Même méthode et même invite que la passe de récupération (taxonomy/recover.py, H-11) : présélection des 5
priorités les plus proches par embeddings, puis le modèle choisit l'une d'elles ou « none ». Aucune priorité n'est
créée : un engagement sans priorité est marqué « hors taxonomie ». Rien n'est écrit dans la taxonomie validée.
"""
from __future__ import annotations

import re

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


# --- Réextraction : rattachements existants réutilisés --------------------------------------------------------

REUSE_KEYS = ["doc_id", "unit_id", "statement", "quote"]   # même passage, même énoncé, même citation


def reuse_assignments(new: pd.DataFrame, old: pd.DataFrame, keys: list[str] = REUSE_KEYS
                      ) -> tuple[pd.DataFrame, dict]:
    """Rapproche une extraction rejouée d'une extraction déjà rattachée.

    Un engagement identique à un ancien (clés `keys`, doublons appariés dans l'ordre) reprend la ligne ancienne
    entière : identifiant, priorité et champs de revue. Les autres sont numérotés à la suite des anciens
    identifiants (même préfixe, même largeur), sans priorité, marqués `added_reextraction`. Un ancien engagement
    absent de l'extraction rejouée est conservé (aucune référence cassée) et compté."""
    def occ(d):
        return d[keys].assign(_n=d.groupby(keys, dropna=False).cumcount()).apply(tuple, axis=1)
    o = old.reset_index(drop=True).copy()
    n = new.reset_index(drop=True).copy()
    o_key, n_key = occ(o), occ(n)
    matched = n_key.isin(set(o_key))
    o["added_reextraction"] = False
    fresh = n[~matched.to_numpy()].drop(columns=["commitment_id"], errors="ignore")
    m = re.match(r"^(.*?)(\d+)$", str(o.commitment_id.iloc[0])) if len(o) else None
    prefix, width = (m.group(1), len(m.group(2))) if m else ("C", 6)
    start = int(o.commitment_id.str.extract(r"(\d+)$")[0].astype(int).max()) if len(o) else 0
    fresh.insert(0, "commitment_id", [f"{prefix}{i:0{width}d}" for i in range(start + 1, start + 1 + len(fresh))])
    fresh["added_reextraction"] = True
    out = pd.concat([o, fresh], ignore_index=True)
    stats = {"avant": len(o), "apres": len(out), "reutilises": int(matched.sum()), "nouveaux": len(fresh),
             "anciens_absents": int((~o_key.isin(set(n_key))).sum())}
    return out, stats


def assign_reusing(commitments: pd.DataFrame, old: pd.DataFrame | None, tax: dict, run, llm: LLM | None = None,
                   purpose: str = "forecast-assign") -> tuple[pd.DataFrame, dict | None]:
    """`assign`, mais seuls les engagements absents de `old` (sortie d'un rattachement antérieur) passent au modèle."""
    if old is None:
        return assign(commitments, tax, run, llm=llm, purpose=purpose), None
    out, stats = reuse_assignments(commitments, old)
    add = out.added_reextraction.to_numpy(dtype=bool)
    if add.any():
        got = assign(out[add].drop(columns=["priority_id", "exclusion_reason"], errors="ignore"), tax, run,
                     llm=llm, purpose=purpose).set_index("commitment_id")
        ids = out.loc[add, "commitment_id"]
        out.loc[add, "priority_id"] = ids.map(got.priority_id).to_numpy()
        out.loc[add, "exclusion_reason"] = ids.map(got.exclusion_reason).to_numpy()
    stats["nouveaux_rattaches"] = int(out.loc[add, "priority_id"].notna().sum())
    return out, stats


V1_DIR = RESULTS / "taxonomy" / "v1"
EXTRACT_COLS = ["commitment_id", "doc_id", "unit_id", "kind", "statement", "theme", "quote", "model",
                "prompt_version", "run_id"]


def reextract_v1(run, base=V1_DIR, processed=PROCESSED) -> dict:
    """Réextraction du corpus v1 (textes et passages inchangés, réponses d'extraction en cache) après correction de
    l'extraction. La taxonomie figée (taxonomy.json : priorités, descriptions, citations) n'est pas touchée.
    Les engagements déjà rattachés gardent identifiant, groupe, priorité et champs de revue ; les engagements
    ajoutés sont numérotés à la suite, rattachés comme l'historique (assign), sans groupe, `added_reextraction`."""
    import json
    from ..taxonomy.extract import extract_commitments
    from ..taxonomy.freeze import current
    out_p = base / "commitments_assigned.parquet"
    old = pd.read_parquet(out_p)
    com = extract_commitments(run, units_path=processed / "corpus_units.parquet",
                              manifest_path=processed / "corpus_manifest.parquet",
                              out_path=processed / "commitments.parquet")
    out, st = assign_reusing(com, old, current(), run, purpose="taxonomy-reextract")
    add = out.added_reextraction.to_numpy(dtype=bool)
    m = pd.read_parquet(processed / "corpus_manifest.parquet").set_index("doc_id")
    for col, src in (("date", "date"), ("doc_type", "type"), ("url", "url")):
        out.loc[add, col] = out.loc[add, "doc_id"].map(m[src]).to_numpy()
    out.loc[add, "group_id"] = None
    out["recovered"] = out.recovered.where(~add, False).astype(bool)
    out = out[[*old.columns, "added_reextraction"]]
    out.to_parquet(out_p, index=False)
    out[EXTRACT_COLS].to_parquet(processed / "commitments.parquet", index=False)   # mêmes identifiants qu'en sortie
    pids = {p["priority_id"] for p in current()["priorities"]}
    meta = {"run_id": run.id, "objet": "réextraction après correction des identifiants de passage entre crochets ; "
            "taxonomie (taxonomy.json) inchangée", "engagements": len(out),
            "rattaches": int(out.priority_id.notna().sum()),
            "priorites_hors_taxonomie": sorted(set(out.priority_id.dropna()) - pids),
            "reextraction": {"run_id": run.id, **st}}
    (base / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("taxonomy_reextract", meta)
    return st
