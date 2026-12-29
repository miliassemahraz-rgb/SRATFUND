"""Collecte du corpus politique : communications (CELLAR), PDF de la Commission, discours (salle de presse).

Les textes complets sont conservés localement pour le traitement (politique de réutilisation de la Commission) ;
les sorties publiées n'en reprennent que de courts extraits cités avec leur source.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

import pandas as pd
import yaml
import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from pypdf import PdfReader

from ..config import CONFIG_DIR, PROCESSED, RAW
from ..http import SourceError, fetch, fetch_json

CELLAR = "https://publications.europa.eu/resource/celex/{celex}"
PRESS_SEARCH = "https://ec.europa.eu/commission/presscorner/api/search"
PRESS_DOC = "https://ec.europa.eu/commission/presscorner/api/documents"
PRESS_PAGE = "https://ec.europa.eu/commission/presscorner/detail/en/{ref}"

RAW_DIR = RAW / "policy"
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
TEXT_DIR = PROCESSED / "corpus_text"


def html_to_text(html: bytes | str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["script", "style", "head"]):
        t.decompose()
    blocks = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "td"]):
        if el.find(["p", "li", "td"]):      # éviter les doublons de blocs imbriqués
            continue
        txt = re.sub(r"\s+", " ", el.get_text(" ")).strip()
        if txt:
            blocks.append(txt)
    return "\n\n".join(blocks)


def pdf_to_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, 1):
        t = page.extract_text() or ""
        pages.append(f"[[page {i}]]\n{t}")
    return "\n\n".join(pages)


MANIFESTATIONS = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT ?celex ?type ?item WHERE {
 VALUES ?celex { %s }
 ?w cdm:resource_legal_id_celex ?celex . ?e cdm:expression_belongs_to_work ?w ;
   cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> .
 ?m cdm:manifestation_manifests_expression ?e ; cdm:manifestation_type ?type .
 ?item cdm:item_belongs_to_manifestation ?m .
 FILTER(STR(?type) IN ("xhtml", "html", "pdf"))
}"""


def cellar_items(celexes: list[str]) -> dict[str, dict[str, list[str]]]:
    """Fichiers anglais disponibles par document et par format, via le point SPARQL de CELLAR."""
    from .candidates import SPARQL
    out: dict[str, dict[str, list[str]]] = {}
    for i in range(0, len(celexes), 40):
        values = " ".join(f'"{c}"^^xsd:string' for c in celexes[i:i + 40])
        d = fetch_json(SPARQL, params={"query": MANIFESTATIONS % values},
                       headers={"Accept": "application/sparql-results+json"})
        for b in d["results"]["bindings"]:
            out.setdefault(b["celex"]["value"], {}).setdefault(b["type"]["value"], []).append(b["item"]["value"])
    return out


def fetch_cellar(celex: str, items: dict[str, list[str]]) -> tuple[str, dict]:
    for kind in ("xhtml", "html", "pdf"):
        urls = items.get(kind)
        if not urls:
            continue
        # le document principal est DOC_1 ; les annexes suivent (DOC_2…) et sont ajoutées à la suite
        urls = sorted(set(urls), key=lambda u: int(re.search(r"DOC_(\d+)", u).group(1)) if "DOC_" in u else 0)
        texts, metas = [], []
        for n, url in enumerate(urls, 1):
            f = fetch(url.replace("http://", "https://"), save_to=RAW_DIR / "cellar" / f"{celex}_{n}.{kind}")
            texts.append(pdf_to_text(f.content) if kind == "pdf" else html_to_text(f.content))
            metas.append(f.meta())
        if any(t.strip() for t in texts):
            return "\n\n".join(texts), {"format": kind, "files": metas, "url": CELLAR.format(celex=celex)}
    raise SourceError(f"CELLAR : aucun texte anglais (xhtml, html ou pdf) pour {celex}")


def find_speeches(search_text: str, title_pattern: str, start: str, end: str) -> list[dict]:
    found, page = {}, 1
    while page <= 5:
        d = fetch_json(PRESS_SEARCH, params={"language": "en", "text": search_text, "pagesize": 50,
                                             "pagenumber": page})
        for x in d.get("docuLanguageListResources", []):
            if x.get("refCode", "").startswith("SPEECH/") and re.search(title_pattern, x.get("title") or "", re.I) and start <= (x.get("eventDate") or "") <= end:
                found[x["refCode"]] = {"ref": x["refCode"], "title": x["title"], "date": x["eventDate"]}
        if page * 50 >= d.get("totalNumber", 0):
            break
        page += 1
    return list(found.values())


def fetch_speech(ref: str) -> tuple[str, dict]:
    f = fetch(PRESS_DOC, params={"reference": ref, "language": "en"},
              save_to=RAW_DIR / "press" / f"{ref.replace('/', '_')}.json")
    d = json.loads(f.content)
    html = (d.get("docuLanguageResource") or {}).get("htmlContent", "")
    return html_to_text(html), {"format": "press-json", "files": [f.meta()], "url": PRESS_PAGE.format(
        ref=ref.lower().replace("/", "_"))}


def collect_one(d: dict, items: dict) -> tuple[str, dict]:
    """Télécharge un document, écrit son texte et rend (texte, ligne de manifeste « ok »). Lève SourceError."""
    if d["source"] == "cellar":
        text, meta = fetch_cellar(d["celex"], items.get(d["celex"], {}))
    elif d["source"] == "press":
        text, meta = fetch_speech(d["ref"])
    else:
        f = fetch(d["url"], save_to=RAW_DIR / "pdf" / f"{d['doc_id']}.pdf")
        text, meta = pdf_to_text(f.content), {"format": "pdf", "files": [f.meta()], "url": d["url"]}
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    (TEXT_DIR / f"{d['doc_id']}.txt").write_text(text, encoding="utf-8")
    sha = ";".join(x["sha256"][:16] for x in meta["files"])
    row = {**{k: d.get(k) for k in ("doc_id", "type", "title", "date")}, "url": meta["url"],
           "format": meta["format"], "sha256": sha, "n_chars": len(text), "status": "ok",
           "fetched_at": meta["files"][0]["fetched_at"]}
    return text, row


def collect(start: str, end: str, run, candidates_csv: Path = CONFIG_DIR / "corpus_candidates.csv",
            fixed_yaml: Path = CONFIG_DIR / "corpus_fixed.yaml",
            manifest_path: Path = PROCESSED / "corpus_manifest.parquet") -> pd.DataFrame:
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    fixed = yaml.safe_load(Path(fixed_yaml).read_text(encoding="utf-8"))
    cand = pd.read_csv(candidates_csv, dtype=str)
    docs = []
    for d in fixed["documents"]:
        docs.append({**d})
    for r in cand[cand.decision == "inclure"].itertuples():
        kind = "programme_de_travail" if "work programme" in r.subject.lower() else "communication"
        docs.append({"doc_id": r.celex, "type": kind, "title": r.subject, "date": r.date, "source": "cellar",
                     "celex": r.celex})
    sp = fixed["speeches"]
    for s in find_speeches(sp["search_text"], sp["title_pattern"], start, end):
        docs.append({"doc_id": s["ref"].replace("/", "_"), "type": "discours", "title": s["title"],
                     "date": s["date"][:10], "source": "press", "ref": s["ref"]})
    for m in fixed.get("mission_letters") or []:
        docs.append({**m, "type": "lettre_de_mission", "source": "pdf"})
    # un texte listé à la fois dans le yaml et dans les candidats retenus n'est collecté qu'une fois (yaml prioritaire)
    seen: set[str] = set()
    docs = [d for d in docs if not (d["doc_id"] in seen or seen.add(d["doc_id"]))]

    items = cellar_items([d["celex"] for d in docs if d["source"] == "cellar"])
    rows = []
    for d in docs:
        try:
            rows.append(collect_one(d, items)[1])
        except SourceError as e:
            run.warn(f"document {d['doc_id']} non collecté : {e}")
            rows.append({**{k: d.get(k) for k in ("doc_id", "type", "title", "date")}, "url": d.get("url"),
                         "status": f"échec : {e}"})
    df = pd.DataFrame(rows)
    df.to_parquet(manifest_path, index=False)
    return df
