"""INSEE BDM : défaillances d'entreprises, France entière, tous secteurs (série 001656164, SDMX XML, sans jeton).

Identifiant trouvé dans le flux `DEFAILLANCES-ENTREPRISES` (`api.insee.fr/series/BDM/V1/dataflow`) : nombre de
défaillances par date de jugement, données brutes, trimestriel, France (REF_AREA = FE), tous secteurs.
Règles de correspondance (table `contexte`, annuel) :
- `indicateur_id` = `insee.defaillances_entreprises`, `valeur` = somme des quatre trimestres de l'année civile ;
- seules les années COMPLÈTES (quatre trimestres) depuis 2018 sont publiées (une somme partielle passerait pour
  une baisse) ; l'année en cours est donc absente tant que ses quatre trimestres ne sont pas parus ;
- `unite` = « défaillances d'entreprises (jugements) » ; `date_publication` = LAST_UPDATE de la série.
Les séries par secteur et par département du même flux ne sont pas collectées.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError, validate

NAME = "insee_defaillances"
SINCE = 2018
INDICATEUR = "insee.defaillances_entreprises"
UNITE = "défaillances d'entreprises (jugements)"


def parse(raw: bytes, source_url: str) -> pd.DataFrame:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise SchemaError(f"INSEE défaillances : XML illisible ({e}).") from e
    series = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Series"]
    if len(series) != 1:
        raise SchemaError(f"INSEE défaillances : une série attendue, {len(series)} trouvée(s).")
    s = series[0]
    if s.get("FREQ") != "T":
        raise SchemaError(f"INSEE défaillances : série trimestrielle attendue (FREQ = {s.get('FREQ')}).")
    obs = [(o.get("TIME_PERIOD"), o.get("OBS_VALUE")) for o in s if o.tag.rsplit("}", 1)[-1] == "Obs"]
    m = pd.DataFrame(obs, columns=["periode", "valeur"])
    m["valeur"] = pd.to_numeric(m["valeur"], errors="coerce")
    m = m.dropna().drop_duplicates(subset=["periode"])
    m["annee"] = pd.to_numeric(m["periode"].str[:4], errors="coerce")
    m = m.dropna(subset=["annee"])
    m["annee"] = m["annee"].astype(int)
    g = m[m["annee"] >= SINCE].groupby("annee")["valeur"].agg(["sum", "count"])
    g = g[g["count"] == 4]
    if g.empty:
        raise SchemaError(f"INSEE défaillances : aucune année complète depuis {SINCE}.")
    df = pd.DataFrame({"indicateur_id": INDICATEUR, "annee": g.index, "valeur": g["sum"].astype(float).values,
                       "unite": UNITE, "date_publication": pd.to_datetime(s.get("LAST_UPDATE"), errors="coerce"),
                       "source_url": source_url})
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = fetch(cfg["url"], params={"startPeriod": f"{SINCE}-Q1"}, save_to=Path(raw_dir) / "insee_defaillances.xml")
    df = parse(f.content, cfg["url"])
    run.input(NAME, url=cfg["url"], sha256=f.sha256, fetched_at=f.fetched_at, colonnes=["TIME_PERIOD", "OBS_VALUE"])
    run.count(f"{NAME}.lignes", len(df))
    return df
