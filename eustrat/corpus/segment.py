"""Découpage des textes du corpus en unités (paragraphes), avec position exacte dans le texte source (traçabilité)."""
from __future__ import annotations

import re

import pandas as pd

from ..config import PROCESSED
from .collect import TEXT_DIR

MIN_UNIT_CHARS = 60      # en dessous : titre ou fragment, conservé comme intitulé de section
MAX_UNIT_CHARS = 2500    # au-delà : découpage aux fins de phrase

_BULLET = re.compile(r"^\s*([•\-–▪●○]|\(?[a-z0-9ivx]{1,3}[.)])\s+")
_PAGE = re.compile(r"^\[\[page (\d+)\]\]$")
_SENT_END = re.compile(r"[.:;!?»”\"]\s*$")


def _pdf_paragraphs(text: str):
    """Regroupe les lignes PDF en paragraphes ; renvoie (début, fin, page)."""
    page, start, end = None, None, None
    pos = 0
    for line in text.split("\n"):
        lstart, lend = pos, pos + len(line)
        pos = lend + 1
        m = _PAGE.match(line.strip())
        if m:
            if start is not None:
                yield start, end, page
                start = None
            page = int(m.group(1))
            continue
        s = line.strip()
        if not s:
            if start is not None:
                yield start, end, page
                start = None
            continue
        if start is not None and _BULLET.match(line):
            yield start, end, page
            start = None
        if start is None:
            start = lstart + (len(line) - len(line.lstrip()))
        end = lend
        if _SENT_END.search(s) and len(s) < 70:   # ligne courte terminée : fin de paragraphe probable
            yield start, end, page
            start = None
    if start is not None:
        yield start, end, page


def _block_paragraphs(text: str):
    for m in re.finditer(r"[^\n]+(?:\n(?!\n)[^\n]+)*", text):
        yield m.start(), m.end(), None


def _split_long(text: str, start: int, end: int):
    if end - start <= MAX_UNIT_CHARS:
        yield start, end
        return
    chunk_start = start
    for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z])", text[start:end]):
        cut = start + m.start()
        if cut - chunk_start >= MAX_UNIT_CHARS * 0.6:
            yield chunk_start, cut
            chunk_start = start + m.end()
    yield chunk_start, end


def segment_text(doc_id: str, text: str, is_pdf: bool) -> list[dict]:
    paras = _pdf_paragraphs(text) if is_pdf else _block_paragraphs(text)
    units, section = [], None
    for start, end, page in paras:
        raw = text[start:end]
        clean = re.sub(r"\s+", " ", raw).strip()
        if len(clean) < MIN_UNIT_CHARS:
            if clean and not re.fullmatch(r"[\d\s.,/()-]+", clean):
                section = clean[:150]
            continue
        for s, e in _split_long(text, start, end):
            units.append({"doc_id": doc_id, "unit_id": f"{doc_id}#{len(units) + 1:04d}", "section": section,
                          "page": page, "start": s, "end": e, "text": re.sub(r"\s+", " ", text[s:e]).strip()})
    return units


def segment_all(manifest_path=PROCESSED / "corpus_manifest.parquet",
                units_path=PROCESSED / "corpus_units.parquet") -> pd.DataFrame:
    manifest = pd.read_parquet(manifest_path)
    rows = []
    for d in manifest[manifest.status == "ok"].itertuples():
        text = (TEXT_DIR / f"{d.doc_id}.txt").read_text(encoding="utf-8")
        rows += segment_text(d.doc_id, text, is_pdf=(d.format == "pdf"))
    df = pd.DataFrame(rows)
    df.to_parquet(units_path, index=False)
    return df
