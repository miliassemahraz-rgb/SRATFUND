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
    """Budget indicatif du topic et drapeau « enveloppe partagée » (voir budget_envelopes)."""
    b, shared, _ = budget_envelopes(m, topic_id)
    return b, shared


def budget_envelopes(m: dict, topic_id: str) -> tuple[float | None, bool, list[dict]]:
    """Lecture du budget d'un topic dans `budgetTopicActionMap` (clé = ligne budgétaire).

    Quand plusieurs topics d'une même ligne portent le même montant, ce montant est une enveloppe commune
    (ex. Fonds pour l'innovation 2023 : 4 Md€ pour cinq topics), pas un budget par topic. Dans ce cas :
    - budget du topic = part égale de l'enveloppe (estimation, H-19), drapeau `shared` ;
    - l'enveloppe est renvoyée avec son identifiant pour que les totaux la comptent une seule fois.
    """
    raw = _first(m, "budgetOverview")
    if not raw:
        return None, False, []
    try:
        bo = json.loads(raw)
    except json.JSONDecodeError:
        return None, False, []
    total, shared, found, envs = 0.0, False, False, []
    for key, actions in (bo.get("budgetTopicActionMap") or {}).items():
        # les fiches donnent tantôt une liste d'actions, tantôt une action seule
        actions = [actions] if isinstance(actions, dict) else [a for a in (actions or []) if isinstance(a, dict)]
        tid = lambda a: str(a.get("action", "")).split(" - ")[0].strip().upper()
        mine = [a for a in actions if tid(a) == topic_id.upper()]
        if not mine:
            continue
        topics = {tid(a) for a in actions}
        maps = {json.dumps(a.get("budgetYearMap") or {}, sort_keys=True) for a in actions}
        common = len(topics) > 1 and len(maps) == 1
        for year, v in (mine[0].get("budgetYearMap") or {}).items():
            try:
                amount = float(v)
            except (TypeError, ValueError):
                continue
            found = True
            if common:
                shared = True
                total += amount / len(topics)
                envs.append({"envelope": f"{key}:{year}", "amount": amount, "topics": len(topics)})
            else:
                total += amount
                envs.append({"envelope": f"{key}:{year}:{topic_id.upper()}", "amount": amount, "topics": 1})
    return (total if found else None), shared, envs


CALL_DOC_LINK = re.compile(r'href="([^"]+\.pdf)"[^>]*>\s*Call document', re.I)
_call_docs: dict = {}


def call_document_text(td: dict, topic_id: str, run=None) -> tuple[dict, str | None]:
    """H-20 : fiche sans description (Fonds pour l'innovation depuis 2024). Le texte vient du document d'appel PDF
    lié dans la fiche : section 2 (objectifs, activités, impact attendu), bloc propre au topic quand le document en a
    un, sinon la section entière. Renvoie ({objective, scope, expected outcome}, url du PDF)."""
    from ..corpus.collect import pdf_to_text
    m = CALL_DOC_LINK.search(td.get("conditions") or "")
    if not m:
        return {}, None
    url = m.group(1)
    if url not in _call_docs:
        d = RAW / "ft" / "call_docs"
        d.mkdir(parents=True, exist_ok=True)
        cache = d / url.rsplit("/", 1)[1]
        try:
            data = cache.read_bytes() if cache.exists() else fetch(url, save_to=cache).content
            _call_docs[url] = pdf_to_text(data)
        except SourceError as e:
            if run is not None:
                run.warn(f"topic {topic_id} : document d'appel indisponible ({e})")
            _call_docs[url] = ""
        if run is not None and _call_docs[url]:
            run.input(f"call_doc {cache.name}", url=url)
    text = _call_docs[url]
    # dernière occurrence : la première est la table des matières
    a = ([m for m in re.finditer(r"\n\s*2\.\s+Objectives", text)] or [None])[-1]
    if not a:
        return {}, url
    b = re.search(r"\n\s*3\.\s+Available budget", text[a.end():])
    sec2 = text[a.start():a.end() + b.start() if b else a.start() + 20000]
    # en-têtes de blocs : identifiants de topics en début de ligne suivis d'un tiret
    heads = [(h.start(), h.group(1)) for h in re.finditer(r"(?m)^\s*(INNOVFUND-\d{4}-[A-Z0-9-]+?)\s*[–-]\s", sec2)]
    blocks, i = [], 0
    while i < len(heads):
        j = i
        while j + 1 < len(heads) and heads[j + 1][0] - heads[j][0] < 400:
            j += 1
        end = heads[j + 1][0] if j + 1 < len(heads) else len(sec2)
        blocks.append(({h[1].upper() for h in heads[i:j + 1]}, sec2[heads[i][0]:end]))
        i = j + 1
    own = next((body for ids, body in blocks if topic_id.upper() in ids), None) or sec2
    def part(name, stop):
        mm = re.search(name + r"(.*?)(?=" + stop + r"|$)", own, re.S | re.I)
        return re.sub(r"[ \t]+", " ", mm.group(1)).strip() if mm else ""
    out = {"objective": part(r"\nObjectives?\s*\n", r"\nActivities that can be funded|\nExpected impact"),
           "scope": part(r"\nActivities that can be funded[^\n]*\n", r"\nExpected impact"),
           "expected outcome": part(r"\nExpected impact\s*\n", r"\nINNOVFUND-|\Z")}
    if not any(out.values()):
        out = {"scope": re.sub(r"[ \t]+", " ", own).strip()}
    return out, url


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


def _budget_detail(bo: dict | None, topic_id: str) -> tuple[float | None, bool, list[dict]]:
    if not bo:
        return None, False, []
    return budget_envelopes({"budgetOverview": [json.dumps(bo)]}, topic_id)


def collect_calls(since: str, run=None, only: set | None = None) -> pd.DataFrame:
    """Appels de la Commission (type 1) des 5 programmes ouverts depuis `since`.
    Liste : fichier statique du portail. Texte et budget : fiche détaillée de chaque topic, mise en cache
    (seuls les nouveaux topics sont téléchargés lors des mises à jour).
    `only` : identifiants à retenir quelle que soit leur date d'ouverture (appels d'origine des projets, H-23)."""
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
        if only is not None:
            if tid.upper() not in only:
                continue
        elif start < since:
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
        text_source = "fiche"
        if not td.get("description"):
            doc, doc_url = call_document_text(td, tid, run)
            if doc:
                sec, text_source = doc, doc_url
        budget, shared, envs = _budget_detail(td.get("budgetOverviewJSONItem"), tid)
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
            "budget_eur": budget, "budget_shared": shared, "budget_envelopes": json.dumps(envs),
            "keywords": _lit(it.get("keywords")) or [], "tags": _lit(it.get("tags")) or [],
            "url": TOPIC_URL.format(id=tid.lower()), "text_source": text_source,
        })
    if run is not None:
        run.count("calls_detail_failures", failed)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["opening_year"] = df.opening_date.str[:4].astype(int)
    df["programme"] = df.apply(lambda r: "EDIP" if str(r.topic_id).startswith("EDF-EDIP")
                               else ("EDIRPA" if str(r.topic_id).startswith("EDF-EDIRPA") else r.programme), axis=1)
    return df


_projects_memo: dict = {}
PROJECT_PAGE = 20          # pages courtes : l'API renvoie des 504 sur les pages lourdes (participants inclus)
PROJECT_RETRIES = 4       # ~7 min d attente cumulée par page avant de déclarer la source indisponible


def _search_cached(abbr: str, run=None) -> list[dict]:
    """Recherche paginée des projets d'un programme, chaque page mise en cache sur disque.
    Une interruption (504, coupure) ne fait perdre que la page en cours : la reprise relit les pages acquises."""
    import time
    d = RAW / "ft" / "projects" / abbr
    d.mkdir(parents=True, exist_ok=True)
    query = json.dumps({"bool": {"must": [{"terms": {"programAbbreviation": [abbr]}}]}})
    out, page, total = [], 1, None
    while True:
        f = d / f"p{page:04d}.json"
        if f.exists():
            body = json.loads(f.read_text(encoding="utf-8"))
        else:
            body = None
            for attempt in range(PROJECT_RETRIES):
                try:
                    files = {"query": (None, query, "application/json"),
                             "languages": (None, '["en"]', "application/json")}
                    r = fetch(API, method="POST", files=files, params={
                        "apiKey": "SEDIA_NONH2020_PROD", "text": "***", "pageSize": PROJECT_PAGE, "pageNumber": page})
                    body = json.loads(r.content)
                    break
                except (SourceError, json.JSONDecodeError) as e:
                    wait = min(600, 30 * 2 ** attempt)
                    if run is not None:
                        run.warn(f"projets {abbr} page {page} : {e} ; nouvel essai dans {wait} s")
                    time.sleep(wait)
            if body is None:
                raise SourceError(f"projets {abbr} : page {page} indisponible après {PROJECT_RETRIES} essais (reprise possible)")
            f.write_text(json.dumps(body), encoding="utf-8")
        res = body.get("results", [])
        total = body.get("totalResults", total or 0)
        out += res
        if not res or page * PROJECT_PAGE >= total:
            break
        page += 1
    ids = {_first(x["metadata"], "projectId") for x in out}
    if run is not None:
        run.count(f"projets_{abbr}", {"annoncés": total, "reçus": len(out), "distincts": len(ids)})
        if total and len(ids) < total:
            run.warn(f"projets {abbr} : {len(ids)} distincts pour {total} annoncés (pagination instable)")
    return out


def collect_projects(run=None) -> tuple[pd.DataFrame, pd.DataFrame]:
    if "r" in _projects_memo:
        return _projects_memo["r"]
    projects, parts = [], []
    for prog, abbr in PROJECT_PROGRAMMES.items():
        res = _search_cached(abbr, run)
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
    parts_df = pd.DataFrame(parts).drop_duplicates(["project_id", "pic", "role"]) if parts else pd.DataFrame()
    _projects_memo["r"] = (pd.DataFrame(projects).drop_duplicates("project_id"), parts_df)
    return _projects_memo["r"]


def envelope_total(calls: pd.DataFrame) -> float:
    """Budget total d'un ensemble d'appels : chaque enveloppe commune n'est comptée qu'une fois (H-19).
    Une enveloppe partagée avec des topics hors de l'ensemble est comptée pour la part de ces topics présents."""
    if calls.empty or "budget_envelopes" not in calls:
        return float(calls.get("budget_eur", pd.Series(dtype=float)).sum())
    rows = [e for v in calls.budget_envelopes.dropna() for e in json.loads(v)]
    if not rows:
        return 0.0
    e = pd.DataFrame(rows)
    present = e.groupby("envelope").size()            # topics de l'ensemble qui partagent l'enveloppe
    first = e.drop_duplicates("envelope").set_index("envelope")
    return float((first.amount * (present / first.topics).clip(upper=1)).sum())
