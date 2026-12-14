"""Budget de l'État par programme : PLF 2023, 2024 et 2025 (Opendatasoft de data.economie.gouv.fr).

Accès : export JSON officiel de chaque jeu (trois requêtes par exécution). `robots.txt` du portail déclare
`Disallow: /api/` ; téléchargement ciblé admis par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`,
« Décision robots.txt »).
Un jeu = un exercice. Les lignes (action, sous-action, titre, budget général et annexes) sont agrégées par
programme : `ae_eur` = somme des autorisations d'engagement, `cp_eur` = somme des crédits de paiement, `etape` = PLF.
Noms de champs relevés sur les jeux réels (J0 puis C4) :
- plf25... : `exercice`, `programme`, `autorisation_engagement`, `credit_de_paiement` ;
- plf-2024... : pas d'exercice (déduit du nom du jeu), `programme`, `ae_plf`, `cp_plf` ;
- plf-2023... : `exercice`, `programme`, `ae`, `cp`.
Tous les types de budget (BG, BA, CAS, CCF) sont sommés : un numéro de programme n'existe que dans un type.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import BUDGET_COLUMNS, SchemaError, validate

NAME = "budget_plf"
_AE = ("autorisation_engagement", "ae", "ae_plf")
_CP = ("credit_de_paiement", "cp", "cp_plf")


def _year_of(dataset: str) -> int | None:
    m = re.search(r"plf-?(\d{4}|\d{2})(?!\d)", dataset)
    if not m:
        return None
    y = int(m.group(1))
    return y + 2000 if y < 100 else y


def parse(rows: list[dict], dataset: str, source_url: str) -> pd.DataFrame:
    d = pd.DataFrame(rows)
    ae = next((c for c in _AE if c in d.columns), None)
    cp = next((c for c in _CP if c in d.columns), None)
    if d.empty or "programme" not in d.columns or ae is None or cp is None:
        raise SchemaError(f"Budget {dataset} : champs attendus introuvables (colonnes : {list(d.columns)}).")
    if "exercice" in d.columns:
        d["_an"] = pd.to_numeric(d["exercice"], errors="coerce")
    else:
        d["_an"] = _year_of(dataset)
    d = d.dropna(subset=["programme", "_an"])
    d["_prog"] = pd.to_numeric(d["programme"], errors="coerce").dropna().astype(int).astype(str)
    d = d.dropna(subset=["_prog"])
    d["_ae"] = pd.to_numeric(d[ae], errors="coerce")
    d["_cp"] = pd.to_numeric(d[cp], errors="coerce")
    g = d.groupby(["_prog", "_an"], as_index=False)[["_ae", "_cp"]].sum(min_count=1)
    out = pd.DataFrame({"programme": g["_prog"], "annee": g["_an"].astype(int), "etape": "PLF",
                        "ae_eur": g["_ae"], "cp_eur": g["_cp"], "source_url": source_url})
    return validate(out, BUDGET_COLUMNS, "budget").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    frames = []
    for ds in cfg["datasets"]:
        url = f"{cfg['url']}/{ds}/exports/json"
        f = fetch(url, save_to=Path(raw_dir) / f"budget_{ds}.json")
        rows = json.loads(f.content)
        cols = sorted({k for r in rows for k in r})
        run.input(f"{NAME}:{ds}", url=url, sha256=f.sha256, fetched_at=f.fetched_at, colonnes=cols)
        frames.append(parse(rows, ds, url))
    df = pd.concat(frames, ignore_index=True)
    run.count(f"{NAME}.lignes", len(df))
    return df
