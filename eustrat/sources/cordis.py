"""CORDIS : projets Horizon Europe et participants (fichier ouvert mensuel)."""
from __future__ import annotations

import io
import re
import zipfile

import pandas as pd

from ..config import RAW
from ..http import fetch

URL = "https://cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip"
PROJECT_URL = "https://cordis.europa.eu/project/id/{pid}"


def read_cordis_csv(text: str) -> tuple[pd.DataFrame, int]:
    """Lecture robuste : tous les champs sont entre guillemets et séparés par ";", mais les résumés contiennent
    des guillemets non échappés (constat C-01). On découpe sur '";"' et on recolle les lignes multiples."""
    lines = text.split("\n")
    header = lines[0].strip().strip('"').split('";"')
    recs, buf = [], ""
    start = re.compile(r'^"[^"]*";"')
    for ln in lines[1:]:
        if start.match(ln) and buf:
            recs.append(buf)
            buf = ln
        else:
            buf = (buf + "\n" + ln) if buf else ln
    if buf.strip():
        recs.append(buf)
    rows, bad = [], 0
    for r in recs:
        r = r.rstrip("\r\n")
        parts = r[1:-1].split('";"') if r.startswith('"') and r.endswith('"') else None
        if parts is None or len(parts) != len(header):
            bad += 1
            continue
        rows.append(parts)
    return pd.DataFrame(rows, columns=header).replace("", pd.NA), bad


_memo: dict = {}


def collect(run) -> tuple[pd.DataFrame, pd.DataFrame]:
    if "r" in _memo:
        return _memo["r"]
    f = fetch(URL, save_to=RAW / "cordis" / "cordis-HORIZONprojects-csv.zip")
    run.input("cordis", url=URL, sha256=f.sha256, fetched_at=f.fetched_at)
    z = zipfile.ZipFile(io.BytesIO(f.content))
    p, bp = read_cordis_csv(z.read("project.csv").decode("utf-8"))
    o, bo = read_cordis_csv(z.read("organization.csv").decode("utf-8"))
    if bp or bo:
        run.warn(f"CORDIS : lignes illisibles projets={bp} organisations={bo}")
    expected = {"id", "topics", "masterCall", "objective", "ecSignatureDate", "ecMaxContribution"}
    if not expected <= set(p.columns):
        raise RuntimeError(f"CORDIS : format modifié, colonnes manquantes {expected - set(p.columns)}")
    projects = pd.DataFrame({
        "project_id": p["id"], "source": "CORDIS", "programme": "HORIZON", "acronym": p["acronym"],
        "title": p["title"], "objective": p["objective"].fillna(""), "topic_id": p["topics"],
        "call_id": p["subCall"].fillna(p["masterCall"]), "signature_date": p["ecSignatureDate"],
        "start_date": p["startDate"], "end_date": p["endDate"],
        "eu_contribution_eur": pd.to_numeric(p["ecMaxContribution"], errors="coerce"),
        "keywords": p["keywords"].fillna(""), "url": p["id"].map(lambda x: PROJECT_URL.format(pid=x)),
    })
    parts = pd.DataFrame({
        "project_id": o["projectID"], "pic": o["organisationID"], "name": o["name"],
        "activity_type": o["activityType"], "sme": o["SME"].map({"true": True, "false": False}),
        "country": o["country"], "role": o["role"],
        "eu_contribution_eur": pd.to_numeric(o["ecContribution"], errors="coerce"),
        "status": o["active"], "vat": o["vatNumber"], "source": "CORDIS",
    })
    _memo["r"] = (projects, parts)
    return projects, parts
