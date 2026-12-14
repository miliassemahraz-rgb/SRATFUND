"""Eurostat (API de diffusion, JSON-stat 2.0) : séries annuelles de contexte pour la France, depuis 2018.

Chaque jeu est interrogé avec des filtres qui ne laissent qu'UNE série annuelle (toutes les dimensions sauf le
temps ont une seule modalité ; sinon `SchemaError`, jamais de série mélangée) :
- `nama_10_gdp` : PIB en volume, B1GQ, CLV10_MEUR (millions d'euros, prix chaînés 2010) ;
- `sts_inpr_a` : production industrielle (B-D), corrigée des jours ouvrables (CA), indice I21 (2021 = 100) ;
- `irt_lt_mcby_a` : taux d'intérêt à long terme (critère de convergence), en % ;
- `rd_e_gerdtot` : dépense intérieure de R&D, tous secteurs (TOTAL), MIO_EUR.
`indicateur_id` = `eurostat.<jeu>` ; `date_publication` = date de mise à jour du jeu. `nrg_pc_205` (prix de
l'électricité, semestriel) n'est pas collecté : pas de filtre sûr relevé en J0.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.http import SourceError, fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError, CONTEXTE_COLUMNS, validate

NAME = "eurostat"
SINCE = 2018
FILTERS: dict[str, dict[str, str]] = {
    "nama_10_gdp": {"unit": "CLV10_MEUR", "na_item": "B1GQ"},
    "sts_inpr_a": {"indic_bt": "PRD", "nace_r2": "B-D", "s_adj": "CA", "unit": "I21"},
    "irt_lt_mcby_a": {},
    "rd_e_gerdtot": {"sectperf": "TOTAL", "unit": "MIO_EUR"},
}


def parse(js: dict, code: str, source_url: str) -> pd.DataFrame:
    """JSON-stat d'une série annuelle -> table `contexte`."""
    dims = js.get("id") or []
    sizes = js.get("size") or []
    if not dims or dims[-1] != "time" or any(n != 1 for n in sizes[:-1]):
        raise SchemaError(f"Eurostat {code} : le jeu ne renvoie pas une série annuelle unique "
                          f"(dimensions {dict(zip(dims, sizes))}).")
    times = js["dimension"]["time"]["category"]["index"]
    unit_dim = js["dimension"].get("unit", {}).get("category", {}).get("label", {})
    unite = next(iter(unit_dim.values()), "%" if code.startswith("irt_") else "")
    pub = pd.to_datetime(js.get("updated"), utc=True, errors="coerce")
    pub = pub.tz_convert(None) if pd.notna(pub) else pd.NaT
    rows = []
    for t, pos in times.items():
        v = js.get("value", {}).get(str(pos))
        if v is not None and str(t).isdigit() and int(t) >= SINCE:
            rows.append({"indicateur_id": f"eurostat.{code}", "annee": int(t), "valeur": float(v), "unite": unite,
                         "date_publication": pub, "source_url": source_url})
    if not rows:
        raise SchemaError(f"Eurostat {code} : aucune valeur annuelle depuis {SINCE}.")
    df = pd.DataFrame(rows)
    df["date_publication"] = pd.to_datetime(df["date_publication"])
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    import json
    cfg = settings()["collecte"]["sources"][NAME]
    frames = []
    for code in cfg["datasets"]:
        params = {"geo": cfg.get("geo", "FR"), "sinceTimePeriod": str(SINCE), "format": "JSON", "lang": "EN",
                  **FILTERS.get(code, {})}
        f = fetch(f"{cfg['url']}/{code}", params=params, save_to=Path(raw_dir) / f"eurostat_{code}.json")
        try:
            js = json.loads(f.content)
        except json.JSONDecodeError as e:
            raise SourceError(f"eurostat {code} : réponse non JSON") from e
        run.input(f"{NAME}:{code}", url=f.final_url, sha256=f.sha256, fetched_at=f.fetched_at,
                  colonnes=list(js.get("id", [])))
        frames.append(parse(js, code, f.final_url))
    df = pd.concat(frames, ignore_index=True)
    run.count(f"{NAME}.lignes", len(df))
    return df
