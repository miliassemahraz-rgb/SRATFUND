"""Indicateurs de contexte Eurostat (J6, H-28) : API de diffusion JSON-stat, UE-27, séries annuelles.
Licence : réutilisation libre avec mention de la source (Eurostat, CC BY 4.0)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.parse import urlencode

import pandas as pd
import yaml

from ..config import CONFIG_DIR, PROCESSED, RAW
from ..http import SourceError, fetch

API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?{query}"


def config() -> dict:
    return yaml.safe_load((CONFIG_DIR / "forecast_indicators.yaml").read_text(encoding="utf-8"))


def parse_jsonstat(payload: dict) -> pd.DataFrame:
    """Une seule série (toutes dimensions sauf le temps fixées) → couples (year, value) ; valeurs absentes omises."""
    ids, sizes = payload["id"], payload["size"]
    t = ids.index("time")
    times = payload["dimension"]["time"]["category"]["index"]
    stride = 1
    for s in sizes[t + 1:]:
        stride *= s
    rows = []
    for label, pos in sorted(times.items(), key=lambda kv: kv[1]):
        v = payload["value"].get(str(pos * stride))
        if v is not None:
            rows.append((int(str(label)[:4]), float(v)))
    df = pd.DataFrame(rows, columns=["year", "value"])
    return df.groupby("year", as_index=False).value.mean()   # séries semestrielles : moyenne annuelle


def fetch_indicators(run) -> pd.DataFrame:
    frames = []
    for ind in config()["indicateurs"]:
        url = API.format(dataset=ind["dataset"], query=urlencode({"geo": "EU27_2020", **ind["filters"]}))
        f = fetch(url, save_to=RAW / "eurostat" / f"{ind['id']}.json")
        df = parse_jsonstat(json.loads(f.content))
        if df.empty:
            raise SourceError(f"Eurostat {ind['id']} : série vide ({url})")
        run.input(f"eurostat_{ind['id']}", url=url, sha256=f.sha256, fetched_at=f.fetched_at)
        frames.append(df.assign(indicator=ind["id"], famille=ind["famille"], dataset=ind["dataset"], url=url,
                                fetched_at=f.fetched_at))
    out = pd.concat(frames, ignore_index=True)
    out.to_parquet(PROCESSED / "context.parquet", index=False)
    return out
