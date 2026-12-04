"""Appels d'origine des projets de Q2 absents de Q1 (décision H-23, proposée).

Le signal « appel » de Q2 vient des liens Q1. Une partie des projets 2024-2026 vient d'appels que Q1 ne couvre pas :
1. topics ouverts avant 2023 (identifiant « 2023 » mais ouverture en 2022) : fiche du portail, comme Q1 ;
2. EIC Accelerator : CORDIS emploie d'autres identifiants que le portail, et les fiches 2025-2026 n'ont pas de
   texte. Le texte vient du programme de travail EIC de l'année (section Accelerator Open, ou section du défi) ;
3. attributions directes (IBA, SGA : bénéficiaire désigné, convention spécifique) : pas d'appel ouvert, donc pas
   de signal « appel ». Statut propre, sans classement.
Ces appels sont classés avec la méthode Q1 (mêmes prompt, seuils, présélection) dans un dossier séparé : les
résultats Q1 validés (J2) ne changent pas.
"""
from __future__ import annotations

import re

import pandas as pd

from ..config import PROCESSED, RAW, RESULTS
from ..http import fetch

DIRECT = re.compile(r"(^|-)(IBA|SGA)(-|$)", re.I)
EIC_ACC = re.compile(r"^HORIZON-EIC-(20\d\d)-ACCELERATOR(?:-\d+-)?(OPEN|CHALLENGES)(?:-0?(\d+)([A-Z])?)?", re.I)
EIC_WP = {
    2023: "https://eic.ec.europa.eu/system/files/2023-08/EIC-WP2023-amended.pdf",
    2024: "https://eic.ec.europa.eu/system/files/2023-12/EIC-workprogramme-2024.pdf",
    2025: "https://eic.ec.europa.eu/document/download/5e1eb75f-e437-477f-9ee9-ef54ff6387fd_en?filename=EIC%20Work%20Programme%202025.pdf",
    2026: "https://eic.ec.europa.eu/system/files/2025-11/EIC-Work-Programme-2026.pdf",
}
EIC_PART = {2023: "IV", 2024: "IV", 2025: "IV", 2026: "V"}   # partie « EIC Accelerator » de chaque programme
MAX = 12000
OUT = lambda version: RESULTS / "q2" / version / "origin"


def kind(topic_id: str) -> str:
    if DIRECT.search(topic_id):
        return "attribution directe"
    if EIC_ACC.match(topic_id):
        return "EIC Accelerator"
    return "portail"


_wp_cache: dict[int, str] = {}


def _wp(year: int) -> str:
    if year not in _wp_cache:
        from ..corpus.collect import pdf_to_text
        f = fetch(EIC_WP[year], save_to=RAW / "eic" / f"wp{year}.pdf")
        _wp_cache[year] = pdf_to_text(f.content)
    return _wp_cache[year]


def _heading(text: str, num: str) -> tuple[int, str] | None:
    """Dernière occurrence d'un titre numéroté (la première est la table des matières)."""
    hits = list(re.finditer(rf"(?m)^\s*{re.escape(num)}\s+(\S[^\n]*)$", text))
    hits = [h for h in hits if not re.search(r"\.{5,}", h.group(1))]
    return (hits[-1].start(), hits[-1].group(1).strip()) if hits else None


def _subpart(body: str, letter: str) -> str:
    """Défi en plusieurs volets (« A. … », « B. … ») : introduction commune + volet demandé."""
    marks = list(re.finditer(r"(?m)^\s*([A-E])\. \S", body))
    if not marks or letter not in [m.group(1) for m in marks]:
        return body
    intro = body[:marks[0].start()]
    i = [m.group(1) for m in marks].index(letter)
    end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
    return intro + body[marks[i].start():end]


def eic_section(year: int, part: str, n: int | None, letter: str | None = None) -> tuple[str, str] | None:
    """(titre, texte) de la section Accelerator Open (n=None) ou du défi n du programme de travail."""
    t, P = _wp(year), EIC_PART[year]
    num = f"{P}.1" if n is None else f"{P}.2.{n}"
    h = _heading(t, num)
    if not h:
        return None
    start, title = h
    after = t.index("\n", start) + 1                                     # après la ligne de titre
    end = len(t)
    nxt = f"{P}.2" if n is None else f"{P}.2.{n + 1}"
    e = _heading(t[after:], nxt)
    if e:
        end = min(end, after + e[0])
    nxt_part = "V" if P == "IV" else "VI"
    m = re.search(rf"(?m)^\s*{nxt_part}\.\d", t[after:])
    if m:
        end = min(end, after + m.start())
    body = t[start:end]
    b = re.search(r"Indicative budget[^\n]*", body)                    # fin du défi
    if n is not None and b:
        body = body[:b.end()]
    if letter:
        body = _subpart(body, letter.upper())
    body = re.sub(r"(?m)^\s*\d{1,3}\s*$", "", body)                      # numéros de page
    return title, re.sub(r"\n{3,}", "\n\n", body).strip()[:MAX]


def collect(topic_ids: list[str], run=None) -> pd.DataFrame:
    """Table d'appels (colonnes de calls.parquet) pour les topics d'origine à compléter."""
    from ..sources.ft import collect_calls, TOPIC_URL
    rows = []
    portal = [t for t in topic_ids if kind(t) == "portail"]
    if portal:
        pc = collect_calls("1900-01-01", run, only={t.upper() for t in portal})
        if not pc.empty:
            pc["has_text"] = pc.description.str.len() > 200
            pc["window"] = "complément Q2 (ouvert avant 2023)"
            pc["origin_kind"] = "portail, ouvert avant 2023"
            rows.append(pc)
    eic = []
    for t in topic_ids:
        m = EIC_ACC.match(t)
        if not m or kind(t) != "EIC Accelerator":
            continue
        year, part, n = int(m.group(1)), m.group(2).upper(), m.group(3)
        if year not in EIC_WP:
            continue
        sec = eic_section(year, part, None if part == "OPEN" else int(n), m.group(4))
        if not sec:
            if run is not None:
                run.warn(f"{t} : section introuvable dans le programme de travail EIC {year}")
            continue
        title, body = sec
        eic.append({"topic_id": t, "call_id": f"HORIZON-EIC-{year}-ACCELERATOR", "programme": "HORIZON",
                    "type": "topic", "title": f"EIC Accelerator {year} : {title}", "call_title": f"EIC Accelerator {year}",
                    "expected_outcome": "", "scope": "", "objective": "", "description": body,
                    "opening_date": f"{year}", "deadline_date": "", "status": None, "budget_eur": None,
                    "budget_shared": False, "budget_envelopes": "[]", "keywords": [], "tags": [],
                    "url": EIC_WP[year], "text_source": EIC_WP[year], "opening_year": year,
                    "has_text": len(body) > 200, "window": "complément Q2 (EIC Accelerator)",
                    "origin_kind": "programme de travail EIC"})
    if eic:
        rows.append(pd.DataFrame(eic))
    df = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
    if not df.empty:
        df.to_parquet(PROCESSED / "calls_origin.parquet", index=False)
    return df


def missing_topics(version: str) -> pd.DataFrame:
    """Topics d'origine des projets Q2 sans signal « appel » dans Q1, avec leur nature."""
    ps = pd.read_parquet(RESULTS / "q2" / version / "projects_summary.parquet")
    q1_calls = set(pd.read_parquet(RESULTS / "q1" / version / "calls_summary.parquet").topic_id)
    m = ps[~ps.topic_id.isin(q1_calls)].groupby("topic_id").agg(projets=("project_id", "count")).reset_index()
    m["kind"] = m.topic_id.map(kind)
    return m


def run_origin(run, version: str | None = None) -> dict:
    from ..taxonomy.freeze import current
    from .q1 import run_q1
    tax = current()
    version = version or tax["version"]
    miss = missing_topics(version)
    todo = miss[miss.kind != "attribution directe"].topic_id.tolist()
    calls = collect(todo, run)
    out = OUT(version)
    res = run_q1(run, calls=calls, out_dir=out, tag="q2-origin") if not calls.empty else {"meta": {}}
    found = set(calls.topic_id) if not calls.empty else set()
    miss["collected"] = miss.topic_id.isin(found)
    out.mkdir(parents=True, exist_ok=True)
    miss.to_parquet(out / "missing_topics.parquet", index=False)
    return {"missing": miss, "calls": calls, "meta": res["meta"]}
