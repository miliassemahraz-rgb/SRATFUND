"""Portail Funding & Tenders : appels (topics) et projets hors Horizon Europe, via l'API de recherche publique."""
from __future__ import annotations

import json
import re

import pandas as pd

from ..config import RAW
from ..corpus.collect import html_to_text
from ..http import SourceError, fetch

API = "https://api.tech.ec.europa.eu/search-api/prod/rest/search"
TOPIC_URL = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/{id}"
PROJECT_URL = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/projects-details/{prog}/{call}/{pid}"

# Codes de programme (cadre 2021-2027) relevés en phase 0
PROGRAMMES = {"HORIZON": "43108390", "DIGITAL": "43152860", "LIFE": "43252405", "INNOVFUND": "43089234",
              "EDF": "44181033"}
PROJECT_PROGRAMMES = {"DIGITAL": "DIGITAL", "LIFE": "LIFE2027", "INNOVFUND": "INNOVFUND", "EDF": "EDF"}
STATUS = {"31094501": "à venir", "31094502": "ouvert", "31094503": "clos"}
PAGE = 50


def search(query: dict, api_key: str, text: str = "***", sort: dict | None = None):
    """Parcourt toutes les pages d'une recherche ; renvoie la liste des résultats bruts."""
    out, page = [], 1
    while True:
        files = {"query": (None, json.dumps(query), "application/json"),
                 "languages": (None, '["en"]', "application/json")}
        if sort:
            files["sort"] = (None, json.dumps(sort), "application/json")
        f = fetch(API, method="POST", params={"apiKey": api_key, "text": text, "pageSize": PAGE, "pageNumber": page},
                  files=files)
        d = json.loads(f.content)
        res = d.get("results", [])
        out += res
        total = d.get("totalResults", 0)
        if not res or page * PAGE >= total:
            break
        page += 1
        if page * PAGE > 10000:
            raise SourceError(f"recherche F&T au-delà de 10 000 résultats ({total}) : découper la requête")
    return out


def _first(m, k):
    v = m.get(k)
    return v[0] if isinstance(v, list) and v else (v if not isinstance(v, list) else None)


def _sections(html: str) -> dict:
    """Découpe la description d'un topic en sections (Expected Outcome, Scope, Objective…)."""
    parts = re.split(r'<span class="topicdescriptionkind">\s*([^<:]+):?\s*</span>', html or "")
    sec = {"preamble": html_to_text(parts[0])} if parts[0].strip() else {}
    for name, body in zip(parts[1::2], parts[2::2]):
        sec[name.strip().lower()] = html_to_text(body)
    return sec


def _budget(m: dict, topic_id: str) -> tuple[float | None, bool]:
    """Budget indicatif du topic (somme des années). Renvoie aussi un drapeau « budget partagé entre topics »."""
    raw = _first(m, "budgetOverview")
    if not raw:
        return None, False
    try:
        bo = json.loads(raw)
    except json.JSONDecodeError:
        return None, False
    total, shared, found = 0.0, False, False
    for actions in (bo.get("budgetTopicActionMap") or {}).values():
        # les fiches détaillées donnent tantôt une liste d'actions, tantôt une action seule
        actions = [actions] if isinstance(actions, dict) else [a for a in (actions or []) if isinstance(a, dict)]
        mine = [a for a in actions if str(a.get("action", "")).startswith(topic_id)]
        if mine and len(mine) < len(actions):
            shared = True
        for a in mine:
            for v in (a.get("budgetYearMap") or {}).values():
                try:
                    total += float(v)
                    found = True
                except (TypeError, ValueError):
                    pass
    return (total if found else None), shared


LIST_URL = "https://ec.europa.eu/info/funding-tenders/opportunities/data/referenceData/grantsTenders.json"
DETAIL_URL = "https://ec.europa.eu/info/funding-tenders/opportunities/data/topicDetails/{id}.json"
LIST_PROGRAMMES = {"HORIZON": "HORIZON", "DIGITAL": "DIGITAL", "LIFE2027": "LIFE", "INNOVFUND": "INNOVFUND",
                   "EDF": "EDF"}
PREFIXES = {"HORIZON-": "HORIZON", "DIGITAL-": "DIGITAL", "LIFE-": "LIFE", "INNOVFUND-": "INNOVFUND", "EDF-": "EDF"}


def _lit(v):
    """Le fichier statique sérialise certains champs en représentation Python ; lecture sûre."""
    import ast
    if isinstance(v, (dict, list)) or v is None:
        return v
    try:
        return ast.literal_eval(v)
    except (ValueError, SyntaxError):
        return None


def _programme(item) -> str | None:
    fp = _lit(item.get("frameworkProgramme")) or {}
    prog = LIST_PROGRAMMES.get(fp.get("abbreviation")) if isinstance(fp, dict) else None
    if prog is None:      # programme absent du fichier : déduit du préfixe de l'identifiant
        prog = next((v for k, v in PREFIXES.items() if str(item.get("identifier", "")).upper().startswith(k)), None)
    return prog


def _budget_detail(bo: dict | None, topic_id: str) -> tuple[float | None, bool]:
    if not bo:
        return None, False
    return _budget({"budgetOverview": [json.dumps(bo)]}, topic_id)


def collect_calls(since: str, run=None) -> pd.DataFrame:
    """Appels de la Commission (type 1) des 5 programmes ouverts depuis `since`.
    Liste : fichier statique du portail. Texte et budget : fiche détaillée de chaque topic, mise en cache
    (seuls les nouveaux topics sont téléchargés lors des mises à jour)."""
    from datetime import datetime, timezone
    f = fetch(LIST_URL, save_to=RAW / "ft" / "grantsTenders.json")
    if run is not None:
        run.input("ft_list", url=LIST_URL, sha256=f.sha256, fetched_at=f.fetched_at)
    items = json.loads(f.content)["fundingData"]["GrantTenderObj"]
    detail_dir = RAW / "ft" / "topics"
    detail_dir.mkdir(parents=True, exist_ok=True)
    rows, seen, failed = [], set(), 0
    for it in items:
        if str(it.get("type")) != "1":
            continue
        prog = _programme(it)
        tid = it.get("identifier")
        ms = it.get("plannedOpeningDateLong") or it.get("publicationDateLong")
        if not prog or not tid or tid in seen or not ms:
            continue
        start = datetime.fromtimestamp(int(ms) / 1000, timezone.utc).date().isoformat()
        if start < since:
            continue
        seen.add(tid)
        cache = detail_dir / f"{tid}.json"
        if cache.exists():
            td = json.loads(cache.read_text(encoding="utf-8"))
        else:
            try:
                d = fetch(DETAIL_URL.format(id=tid.lower()), save_to=cache)
                td = json.loads(d.content)
            except (SourceError, json.JSONDecodeError) as e:
                failed += 1
                if run is not None:
                    run.warn(f"topic {tid} : fiche indisponible ({e})")
                continue
        td = td.get("TopicDetails", td)
        sec = _sections(td.get("description") or "")
        budget, shared = _budget_detail(td.get("budgetOverviewJSONItem"), tid)
        dl = _lit(it.get("deadlineDatesLong")) or []
        status = _lit(it.get("status")) or {}
        rows.append({
            "topic_id": tid, "call_id": it.get("callIdentifier"), "programme": prog, "type": "topic",
            "title": it.get("title"), "call_title": it.get("callTitle"),
            "expected_outcome": sec.get("expected outcome", ""), "scope": sec.get("scope", ""),
            "objective": sec.get("objective", ""), "description": "\n\n".join(v for v in sec.values() if v),
            "opening_date": start,
            "deadline_date": datetime.fromtimestamp(int(dl[0]) / 1000, timezone.utc).date().isoformat() if dl else "",
            "status": status.get("abbreviation") if isinstance(status, dict) else None,
            "budget_eur": budget, "budget_shared": shared,
            "keywords": _lit(it.get("keywords")) or [], "tags": _lit(it.get("tags")) or [],
            "url": TOPIC_URL.format(id=tid.lower()),
        })
    if run is not None:
        run.count("calls_detail_failures", failed)
    df = pd.DataFrame(rows)
    df["opening_year"] = df.opening_date.str[:4].astype(int)
    df["programme"] = df.apply(lambda r: "EDIP" if str(r.topic_id).startswith("EDF-EDIP")
                               else ("EDIRPA" if str(r.topic_id).startswith("EDF-EDIRPA") else r.programme), axis=1)
    return df


_projects_memo: dict = {}


def collect_projects() -> tuple[pd.DataFrame, pd.DataFrame]:
    if "r" in _projects_memo:
        return _projects_memo["r"]
    projects, parts = [], []
    for prog, abbr in PROJECT_PROGRAMMES.items():
        res = search({"bool": {"must": [{"terms": {"programAbbreviation": [abbr]}}]}}, api_key="SEDIA_NONH2020_PROD")
        (RAW / "ft" / f"projects_{prog}.json").write_text(json.dumps(res), encoding="utf-8")
        for x in res:
            m = x["metadata"]
            pid = _first(m, "projectId")
            if not pid:
                continue
            call = _first(m, "callIdentifier")
            projects.append({
                "project_id": pid, "source": "F&T", "programme": prog, "acronym": _first(m, "acronym"),
                "title": _first(m, "title"), "objective": _first(m, "objective") or "",
                "topic_id": _first(m, "topicAbbreviation"), "call_id": call,
                "signature_date": (_first(m, "ecSignatureDate") or "")[:10],
                "start_date": (_first(m, "startDate") or "")[:10], "end_date": (_first(m, "endDate") or "")[:10],
                "eu_contribution_eur": pd.to_numeric(_first(m, "euContributionAmount"), errors="coerce"),
                "keywords": "; ".join(m.get("freeKeywords") or []),
                "url": PROJECT_URL.format(prog=abbr, call=call, pid=pid),
            })
            for p in json.loads(_first(m, "participants") or "[]"):
                cc = ((p.get("postalAddress") or {}).get("countryCode") or {}).get("abbreviation")
                parts.append({
                    "project_id": pid, "pic": str(p.get("pic")), "name": p.get("legalName"),
                    "activity_type": p.get("type"), "sme": p.get("sme"), "country": cc,
                    "role": p.get("role"), "eu_contribution_eur": pd.to_numeric(p.get("eucontribution"), errors="coerce"),
                    "status": p.get("status"), "source": "F&T",
                })
    _projects_memo["r"] = (pd.DataFrame(projects).drop_duplicates("project_id"), pd.DataFrame(parts))
    return _projects_memo["r"]
