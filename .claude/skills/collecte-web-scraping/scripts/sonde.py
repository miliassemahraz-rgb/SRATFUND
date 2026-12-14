"""Sonde d'une source : robots.txt, une requête via eustrat.http, résumé du contenu.

    .venv/bin/python .claude/skills/collecte-web-scraping/scripts/sonde.py URL [--html] [--sep ;]

N'envoie qu'une requête de données (plus robots.txt), au débit et avec le User-Agent du projet.
Le brut est enregistré dans data/fr/raw/sondes/ pour être rejoué hors ligne.
"""
from __future__ import annotations

import argparse
import io
import sys
import urllib.robotparser
import zipfile
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

import frstrat.collecte  # noqa: E402,F401  (User-Agent fr-strat)
from eustrat.http import SourceError, fetch  # noqa: E402
from frstrat.config import settings  # noqa: E402


def robots_ok(url: str, ua: str) -> str:
    p = urlparse(url)
    rp = urllib.robotparser.RobotFileParser()
    try:
        f = fetch(f"{p.scheme}://{p.netloc}/robots.txt", allow_status=(200, 404, 410))
    except SourceError as e:
        return f"robots.txt illisible ({e}) : vérifier à la main"
    if f.status != 200:
        return "pas de robots.txt (aucune restriction déclarée)"
    rp.parse(f.content.decode("utf-8", "replace").splitlines())
    return "autorisé" if rp.can_fetch(ua, url) else (
        "exploration interdite par robots.txt : téléchargement ciblé admis seulement pour une URL publiée "
        "comme accès officiel au jeu (voir SKILL.md § 2)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--html", action="store_true", help="lister les tableaux HTML")
    ap.add_argument("--sep", default=None, help="séparateur CSV (détecté sinon)")
    a = ap.parse_args()

    ua = settings()["http"]["user_agent"]
    print("robots.txt :", robots_ok(a.url, ua))
    name = Path(urlparse(a.url).path).name or "index"
    out = ROOT / "data/fr/raw/sondes" / f"{urlparse(a.url).netloc}_{name}"
    try:
        f = fetch(a.url, save_to=out, allow_status=(200, 401, 403, 404, 429))
    except SourceError as e:
        print("échec :", e)
        return 1
    print(f"statut {f.status} · {f.content_type} · {len(f.content):,} octets · sha256 {f.sha256[:16]}…")
    print("brut :", out)
    if f.status != 200:
        print("Accès refusé ou absent : ne pas contourner (voir SKILL.md § 4).")
        return 2

    import pandas as pd
    body = f.content
    if body[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(body))
        print("zip :", ", ".join(z.namelist()[:20]))
        return 0
    ctype = f.content_type.lower()
    if a.html or "html" in ctype:
        try:
            tables = pd.read_html(io.BytesIO(body))
        except ValueError:
            tables = []
        print(f"{len(tables)} tableau(x) HTML")
        for i, t in enumerate(tables[:5]):
            print(f"-- tableau {i} : {t.shape}, colonnes {list(t.columns)[:12]}")
        return 0
    if "json" in ctype:
        import json
        d = json.loads(body)
        keys = list(d)[:20] if isinstance(d, dict) else f"liste de {len(d)}"
        print("JSON, clés :", keys)
        return 0
    head = body[:65536].decode("utf-8-sig", "replace").split("\n", 1)[0]
    sep = a.sep or (";" if head.count(";") > head.count(",") else ",")
    df = pd.read_csv(io.BytesIO(body), sep=sep, dtype=str, encoding="utf-8-sig", nrows=5)
    print("colonnes :", list(df.columns))
    print(df.head().to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
