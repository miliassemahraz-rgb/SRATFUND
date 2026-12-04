"""Q2 : les entreprises financées relèvent-elles des priorités déclarées ? (cahier des charges § 3, décision H-21)

Deux signaux, calculés séparément puis comparés, au niveau du projet puis agrégés par entreprise :
1. Signal « appel d'origine » : les priorités que l'appel du projet décline (liens Q1 validés, sans nouveau calcul).
2. Signal « activité » : les priorités que sert l'objectif du projet (description CORDIS / F&T), classé comme Q1 :
   présélection par embeddings, puis une requête par projet ; la citation du projet est vérifiée mot à mot.
L'activité d'une entreprise, dans nos sources, est ce qu'elle fait dans ses projets financés (sites et bases
d'entreprises hors périmètre). Un désaccord entre les signaux est une information, pas une erreur.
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
from .origin import DIRECT

EIC_OPEN = r"^HORIZON-EIC-20\d\d-ACCELERATOR(?:-\d+-)?OPEN"
from .q1 import category, priority_block

SYSTEM = """You assess whether an EU-funded research or innovation project serves policy priorities declared by the
European Commission. You compare the description of one project with several candidate priorities, each described
and supported by quotes from Commission documents. You judge what the project actually does and delivers, against
what the priority pursues. Shared vocabulary or a shared sector is not enough. You never invent text: quotes from
the project must be copied verbatim from the project description."""

USER = """PROJECT {project_id} {acronym} ({programme}, signed {signature_date})
Title: {title}
Description:
{text}

CANDIDATE PRIORITIES
{priorities}

For each candidate priority, return:
- priority_id;
- score between 0 and 1, using this scale: 1.0 the project's main purpose directly serves the priority;
  0.7 the project explicitly and substantially contributes to it; 0.4 partial or indirect contribution (secondary
  objective, enabling activity); 0.1 same field but a different aim; 0.0 unrelated;
- justification in French, at most 30 words;
- project_quote: a verbatim excerpt of the project description (at most 250 characters) supporting the score, or
  an empty string when the score is below 0.4;
- evidence_id: the identifier of the priority quote that best matches the project (one of the [E...] given)."""

SCHEMA = {
    "type": "object",
    "properties": {"assessments": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "priority_id": {"type": "string"}, "score": {"type": "number"},
            "justification": {"type": "string"}, "project_quote": {"type": "string"},
            "evidence_id": {"type": "string"},
        },
        "required": ["priority_id", "score", "justification", "project_quote", "evidence_id"],
        "additionalProperties": False}}},
    "required": ["assessments"], "additionalProperties": False,
}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]
MAX_CHARS = 4000
LINKED = ("décliné", "partiellement décliné")

# Comparaison des deux signaux pour un projet
STATUS = {
    "concordant": "l'activité du projet sert au moins une des priorités de son appel",
    "réorienté": "l'activité sert d'autres priorités que celles de l'appel",
    "hors priorités": "l'appel décline des priorités, l'activité n'en sert aucune",
    "appel orphelin, activité alignée": "l'appel ne décline aucune priorité, l'activité en sert",
    "sans priorité": "ni l'appel ni l'activité ne relèvent d'une priorité",
    "attribution directe": "bénéficiaire désigné ou convention spécifique (IBA, SGA) : pas d'appel ouvert",
    "appel non analysé": "l'appel d'origine n'a pas pu être analysé (texte absent ou échec ; signal absent)",
}


def project_text(r) -> str:
    return (r.objective or "")[:MAX_CHARS]


def scope() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Projets 2024-2026 avec au moins une entreprise UE-27 et une description exploitable ; participations."""
    projects = pd.read_parquet(PROCESSED / "projects.parquet")
    parts = pd.read_parquet(PROCESSED / "company_participations.parquet")
    p = projects[projects.project_id.isin(set(parts.project_id))].copy()
    p["has_text"] = p.objective.fillna("").str.len() > 200
    return p, parts


def preselect(projects: pd.DataFrame, priorities: list[dict], k: int) -> pd.DataFrame:
    pv = embed([f"{p['name_en']}. {p['description_en']}" for p in priorities], kind="query")
    xv = embed([f"{r.title}. {project_text(r)[:1500]}" for r in projects.itertuples()], kind="passage")
    sim = xv @ pv.T
    rank_pct = sim.argsort(axis=1).argsort(axis=1) / max(1, len(priorities) - 1)
    rows = []
    for i, r in enumerate(projects.itertuples()):
        for rank, j in enumerate(np.argsort(-sim[i])[:k], 1):
            rows.append({"project_id": r.project_id, "priority_id": priorities[j]["priority_id"], "rank": rank,
                         "similarity": float(sim[i, j]), "sim_percentile": float(rank_pct[i, j])})
    return pd.DataFrame(rows)


def _requests(projects, cands, pmap, variant: int = 0):
    items, evid = [], {}
    by = cands.sort_values("rank").groupby("project_id").priority_id.apply(list).to_dict()
    for r in projects.itertuples():
        pids = list(by.get(r.project_id, []))
        if variant:
            random.Random(f"{r.project_id}-{variant}").shuffle(pids)
        blocks = []
        for pid in pids:
            b, ids = priority_block(pmap[pid], n_evidence=2)
            blocks.append(b)
            evid.update(ids)
        user = USER.format(project_id=r.project_id, acronym=r.acronym or "", programme=r.programme,
                           signature_date=r.signature_date, title=r.title, text=project_text(r),
                           priorities="\n\n".join(blocks))
        items.append((f"{r.project_id}|v{variant}", SYSTEM, user))
    return items, evid


def run_q2(run, llm: LLM | None = None, stability_share: float = 0.05, limit: int | None = None,
           version: str | None = None, q1_version: str | None = None) -> dict:
    """`version` : dossier de sortie (AAAA-MM en mise à jour mensuelle) ; `q1_version` : Q1 lu. Un Q1 du même mois,
    pas encore tamponné, est accepté : la mise à jour mensuelle les publie ensemble (J5)."""
    from ..versions import stamp
    cfg = settings()
    llm = llm or LLM(run)
    model, effort = cfg["llm"]["models"]["classification"], cfg["llm"]["effort"]["classification"]
    tax = current()
    version = version or tax["version"]
    q1_version = q1_version or version
    q1_dir = RESULTS / "q1" / q1_version
    if stamp(q1_dir) is None and not (q1_version == version and version != tax["version"]):
        raise RuntimeError("Q1 doit être validé (J2) avant Q2")
    run.record["models"]["q2"] = {"model": model, "effort": effort, "taxonomy": tax["version"]}
    run.record["prompts"]["q2"] = PROMPT_VERSION
    priorities = tax["priorities"]
    pmap = {p["priority_id"]: p for p in priorities}

    allp, parts = scope()
    excluded = allp[~allp.has_text]
    projects = allp[allp.has_text].reset_index(drop=True)
    if limit:
        projects = projects.sample(n=min(limit, len(projects)), random_state=0).reset_index(drop=True)
    cands = preselect(projects, priorities, cfg["verdicts"]["preselection_k"])

    items, evid = _requests(projects, cands, pmap)
    res = json_batch(llm, purpose="q2-activity", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=items)
    sample = projects.sample(frac=stability_share, random_state=0) if stability_share else projects.iloc[:0]
    rep_items, _ = _requests(sample, cands, pmap, variant=1)
    rep = json_batch(llm, purpose="q2-stability", model=model, effort=effort, prompt_version=PROMPT_VERSION,
                     schema=SCHEMA, items=rep_items) if rep_items else {}

    texts = {r.project_id: f"{r.title}\n{project_text(r)}" for r in projects.itertuples()}
    rows, failed = [], []
    for key, out in res.items():
        pid_ = key.split("|")[0]
        if isinstance(out, Exception):
            failed.append({"project_id": pid_, "raison": str(out)})
            continue
        allowed = set(cands[cands.project_id == pid_].priority_id)
        for a in out["assessments"]:
            if a["priority_id"] not in allowed:
                continue
            q_ok = bool(a["project_quote"]) and quote_ok(a["project_quote"], texts[pid_])
            e = evid.get(a["evidence_id"]) if a["evidence_id"].startswith(f"E{a['priority_id']}-") else None
            rows.append({"project_id": pid_, "priority_id": a["priority_id"],
                         "score": float(min(1, max(0, a["score"]))), "justification": a["justification"],
                         "project_quote": a["project_quote"] if q_ok else "", "project_quote_verified": q_ok,
                         "priority_quote": e["quote"] if e else None, "priority_doc": e["doc_id"] if e else None,
                         "priority_doc_url": e["url"] if e else None, "priority_doc_date": e["date"] if e else None})
    act = pd.DataFrame(rows).merge(cands, on=["project_id", "priority_id"], how="left")
    rep_scores = {(k.split("|")[0], a["priority_id"]): float(a["score"])
                  for k, out in rep.items() if not isinstance(out, Exception) for a in out["assessments"]}
    act["repeat_score"] = [rep_scores.get((p, q)) for p, q in zip(act.project_id, act.priority_id)]
    act["category"] = [category(s, q) for s, q in zip(act.score, act.project_quote_verified)]
    agree = 1 - (act.score - act.sim_percentile).abs()
    stab = 1 - (act.score - act.repeat_score).abs()
    quality = np.where(act.project_quote_verified | (act.score < cfg["verdicts"]["partial"]), 1.0, 0.5)
    act["confidence"] = pd.DataFrame({"a": agree, "s": stab, "q": quality}).mean(axis=1, skipna=True).round(3)
    act["priority_name_fr"] = act.priority_id.map(lambda p: pmap[p]["name_fr"])
    act["domain_fr"] = act.priority_id.map(lambda p: pmap[p]["domain_fr"])

    out = RESULTS / "q2" / version
    out.mkdir(parents=True, exist_ok=True)
    act.to_parquet(out / "activity_links.parquet", index=False)  # écrit avant les synthèses
    q1, q1_calls = call_signal(q1_version)
    summary = summarise(projects, parts, act, q1, q1_calls)
    for name, df in summary.items():
        df.to_parquet(out / f"{name}.parquet", index=False)
    stability = {"échantillon": len(rep_items),
                 "écart_moyen": float((act.score - act.repeat_score).abs().mean()) if act.repeat_score.notna().any()
                 else None,
                 "accord_catégorie": float((act.dropna(subset=["repeat_score"]).apply(
                     lambda r: category(r.score, r.project_quote_verified)
                     == category(r.repeat_score, r.project_quote_verified), axis=1)).mean())
                 if act.repeat_score.notna().any() else None}
    meta = {"run_id": run.id, "taxonomy": tax["version"], "prompt_version": PROMPT_VERSION, "model": model,
            "projects_in_scope": len(allp), "projects_analysed": len(projects),
            "projects_excluded_no_text": len(excluded), "projects_failed": len(failed), "failures": failed[:50],
            "stability": stability, "thresholds": cfg["verdicts"], "sample": limit,
            "q1_version": q1_version, "q1_validated": stamp(q1_dir)}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    run.count("q2", {k: v for k, v in meta.items() if k not in ("failures", "q1_validated")})
    return {"activity": act, **summary, "meta": meta}


def call_signal(version: str) -> tuple[pd.DataFrame, set]:
    """Liens appel-priorité : Q1 validé, plus les appels d'origine classés en complément (H-23, colonne origin)."""
    from .origin import OUT
    d = RESULTS / "q1" / version
    links = pd.read_parquet(d / "links.parquet").assign(origin=False)
    calls = set(pd.read_parquet(d / "calls_summary.parquet").topic_id)
    o = OUT(version)
    if (o / "links.parquet").exists():
        links = pd.concat([links, pd.read_parquet(o / "links.parquet").assign(origin=True)], ignore_index=True)
        calls |= set(pd.read_parquet(o / "calls_summary.parquet").topic_id)
    # EIC Accelerator Open : « aucune priorité thématique prédéfinie » (programme de travail) ; appel sans thème,
    # ses liens partiels (issus de la liste des défis citée pour l'éligibilité) sont écartés (H-23, 4/12/2026)
    open_eic = links.topic_id.str.match(EIC_OPEN)
    links.loc[open_eic, "category"] = "non décliné"
    return links, calls


def summarise(projects: pd.DataFrame, parts: pd.DataFrame, act: pd.DataFrame, q1: pd.DataFrame,
              q1_calls: set) -> dict:
    """Comparaison des signaux par projet, puis agrégation par entreprise (pondérée par sa contribution UE)."""
    q1_only = set(q1.topic_id[~q1.origin]) if "origin" in q1 else set(q1.topic_id)
    call_sig = q1[q1.category.isin(LINKED)].groupby("topic_id").priority_id.apply(set).to_dict()
    act_sig = act[act.category.isin(LINKED)].groupby("project_id").priority_id.apply(set).to_dict()
    analysed = set(act.project_id)
    rows = []
    for r in projects[projects.project_id.isin(analysed)].itertuples():
        a, c = act_sig.get(r.project_id, set()), call_sig.get(r.topic_id, set())
        if DIRECT.search(str(r.topic_id)):
            status = "attribution directe"
        elif r.topic_id not in q1_calls:
            status = "appel non analysé"
        elif c and a & c:
            status = "concordant"
        elif c and a:
            status = "réorienté"
        elif c:
            status = "hors priorités"
        elif a:
            status = "appel orphelin, activité alignée"
        else:
            status = "sans priorité"
        rows.append({"project_id": r.project_id, "acronym": r.acronym, "title": r.title, "programme": r.programme,
                     "topic_id": r.topic_id, "signature_date": r.signature_date,
                     "eu_contribution_eur": r.eu_contribution_eur, "status": status, "activity_aligned": bool(a),
                     "call_source": "Q1" if r.topic_id in q1_only else ("complément" if r.topic_id in q1_calls
                                                                         else None),
                     "activity_priorities": sorted(a), "call_priorities": sorted(c),
                     "shared_priorities": sorted(a & c), "url": r.url})
    ps = pd.DataFrame(rows)

    # entreprises : chaque participation porte la contribution UE de l'entreprise sur le projet
    cp = parts[parts.project_id.isin(set(ps.project_id))].drop(columns=["status"], errors="ignore").merge(
        ps[["project_id", "status", "activity_aligned"]], on="project_id")
    cp["amount"] = cp.eu_contribution_eur.fillna(0)
    comp = cp.groupby(["pic"]).agg(name=("name", "first"), country=("country", "first"), sme=("sme", "first"),
                                   n_projects=("project_id", "nunique"), eu_contribution_eur=("amount", "sum"))
    for st_ in STATUS:
        comp[f"eur_{st_}"] = cp[cp.status == st_].groupby("pic").amount.sum()
        comp[f"n_{st_}"] = cp[cp.status == st_].groupby("pic").project_id.nunique()
    num = [c for c in comp.columns if c not in ("name", "country", "sme")]
    comp[num] = comp[num].fillna(0)
    comp["sme"] = comp.sme.map(lambda x: None if pd.isna(x) else bool(x)).astype("boolean")
    comp = comp.reset_index()
    tot = comp.eu_contribution_eur.where(comp.eu_contribution_eur > 0)
    # part alignée : signal « activité » seul, quel que soit le statut de l'appel (attributions directes comprises)
    covered = cp[cp.activity_aligned].groupby("pic").amount.sum().reindex(comp.pic).fillna(0).to_numpy()
    comp["share_activity_aligned"] = (covered / tot).round(3)
    comp["share_concordant"] = (comp.eur_concordant / tot).round(3)
    # profil dominant : le statut qui porte le plus de contribution (à défaut, le plus de projets)
    eur_cols = [f"eur_{s}" for s in STATUS]
    n_cols = [f"n_{s}" for s in STATUS]
    comp["profile"] = np.where(comp.eu_contribution_eur > 0, comp[eur_cols].idxmax(axis=1).str[4:],
                               comp[n_cols].idxmax(axis=1).str[2:])

    # entreprise × priorité, pour chaque signal (montant de la participation, réparti également entre les
    # priorités liées du projet pour rester additif)
    def spread(sig: dict, key: str, label: str):
        out = []
        for r in ps.itertuples():
            pr = sig.get(getattr(r, key), set())
            for p in pr:
                out.append({"project_id": r.project_id, "priority_id": p, "weight": 1 / len(pr), "signal": label})
        return pd.DataFrame(out)
    w = pd.concat([spread(act_sig, "project_id", "activité"), spread(call_sig, "topic_id", "appel")])
    cpp = cp[["pic", "project_id", "amount"]].merge(w, on="project_id")
    cpp["eur"] = cpp.amount * cpp.weight
    company_priorities = cpp.groupby(["pic", "priority_id", "signal"]).agg(
        eur=("eur", "sum"), n_projects=("project_id", "nunique")).reset_index()
    return {"projects_summary": ps, "companies_summary": comp, "company_priorities": company_priorities}
