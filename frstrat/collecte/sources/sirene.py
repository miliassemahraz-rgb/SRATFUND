"""Sirene via l'API ouverte recherche-entreprises : incrémental, cache JSON par SIREN.

Chaque SIREN a un fichier `<cache_dir>/<siren>.json` = {"fetched": date, "row": ligne ENTREPRISES_COLUMNS}.
Un SIREN absent du cache ou plus vieux que `cache_jours` (90) est redemandé, au plus `max_new` par exécution
(jamais vus d'abord, puis les plus anciens). Un SIREN que l'API ne renvoie pas est enregistré avec des champs NA
pour ne pas être redemandé avant l'échéance.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from eustrat.http import fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import ENTREPRISES_COLUMNS, validate

NAME = "sirene"
CACHE_DAYS = 90


def _s(v):
    return None if v is None or v == "" else str(v)


def parse_result(js: dict) -> dict:
    nj = _s(js.get("nature_juridique"))
    return {
        "siren": _s(js.get("siren")),
        "naf": _s(js.get("activite_principale")),
        "section_naf": _s(js.get("section_activite_principale")),
        "tranche_effectif": _s(js.get("tranche_effectif_salarie")),
        "categorie": _s(js.get("categorie_entreprise")),
        "region_code": _s((js.get("siege") or {}).get("region")),
        "date_creation": _s(js.get("date_creation")),
        "nature_juridique": nj,
        "personne_physique": None if nj is None else nj.startswith("1"),   # None = inconnu (masqué en aval)
    }


def _empty_row(siren: str) -> dict:
    return {**{k: None for k in ENTREPRISES_COLUMNS}, "siren": siren}


def _default_fetch(siren: str) -> dict:
    return fetch_json(settings()["collecte"]["sources"][NAME]["url"], params={"q": siren})


def _read(p: Path) -> dict | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        date.fromisoformat(d["fetched"])
        return d
    except (OSError, ValueError, KeyError, TypeError):
        return None   # cache illisible : redemandé


def update(run: Run, sirens: set[str], cache_dir: Path, max_new: int, today: date,
           fetch: Callable[[str], dict] | None = None) -> pd.DataFrame:
    fetch = fetch or _default_fetch
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    limit = today - timedelta(days=CACHE_DAYS)
    todo = []   # (jamais vu ? 0 : 1, date de collecte, siren)
    for s in sorted(sirens):
        d = _read(cache_dir / f"{s}.json")
        if d is None:
            todo.append((0, "", s))
        elif date.fromisoformat(d["fetched"]) < limit:
            todo.append((1, d["fetched"], s))
    todo.sort()
    for _, _, s in todo[:max(max_new, 0)]:
        res = [r for r in fetch(s).get("results", []) if str(r.get("siren")) == s]
        row = parse_result(res[0]) if res else _empty_row(s)
        (cache_dir / f"{s}.json").write_text(
            json.dumps({"fetched": today.isoformat(), "row": row}, ensure_ascii=False), encoding="utf-8")
    run.count("sirene_restants", max(len(todo) - max(max_new, 0), 0))
    rows = []
    for p in sorted(cache_dir.glob("*.json")):
        d = _read(p)
        if d:
            rows.append(d["row"])
    df = pd.DataFrame(rows, columns=list(ENTREPRISES_COLUMNS))
    df["date_creation"] = pd.to_datetime(df["date_creation"], errors="coerce")
    df["personne_physique"] = df["personne_physique"].astype("boolean")
    return validate(df, ENTREPRISES_COLUMNS, "entreprises").reset_index(drop=True)


def cache_to_parquet(cache_dir: Path, path: Path) -> int:
    """Sérialise le cache JSON (un fichier par SIREN) en un Parquet (siren, fetched, row JSON). Retourne le nombre."""
    recs = []
    for p in sorted(Path(cache_dir).glob("*.json")):
        d = _read(p)
        if d:
            recs.append({"siren": p.stem, "fetched": d["fetched"], "row": json.dumps(d["row"], ensure_ascii=False)})
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(recs, columns=["siren", "fetched", "row"]).to_parquet(path, index=False)
    return len(recs)


def parquet_to_cache(path: Path, cache_dir: Path) -> int:
    """Restaure le cache JSON depuis le Parquet (sans écraser les fichiers déjà présents). Retourne le nombre écrit."""
    path = Path(path)
    if not path.is_file():
        return 0
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for r in pd.read_parquet(path).itertuples(index=False):
        p = cache_dir / f"{r.siren}.json"
        if not p.exists():
            p.write_text(json.dumps({"fetched": r.fetched, "row": json.loads(r.row)}, ensure_ascii=False),
                         encoding="utf-8")
            n += 1
    return n
