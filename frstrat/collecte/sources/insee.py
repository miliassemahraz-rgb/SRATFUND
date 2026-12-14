"""INSEE BDM : indicateur du climat des affaires, tous secteurs (série 001565530, SDMX XML, sans jeton).

Les observations sont mensuelles. Pour tenir dans le schéma `contexte` (année, valeur), on publie la MOYENNE
ANNUELLE depuis 2018 (`indicateur_id` = `insee.climat_affaires`). Une année incomplète (année en cours) est la
moyenne des mois disponibles, ce que dit `unite` (« indice, moyenne de N mois »). `date_publication` = date de
dernière mise à jour de la série (attribut LAST_UPDATE).
Défaillances d'entreprises, Webstat : identifiants non retrouvés en J0, non collectés (voir SOURCES.md § 2.9).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError, validate

NAME = "insee_climat"
SINCE = 2018


def parse(raw: bytes, source_url: str) -> pd.DataFrame:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise SchemaError(f"INSEE : XML illisible ({e}).") from e
    series = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Series"]
    if len(series) != 1:
        raise SchemaError(f"INSEE : une série attendue, {len(series)} trouvée(s).")
    s = series[0]
    obs = [(o.get("TIME_PERIOD"), o.get("OBS_VALUE")) for o in s if o.tag.rsplit("}", 1)[-1] == "Obs"]
    m = pd.DataFrame(obs, columns=["periode", "valeur"])
    m["valeur"] = pd.to_numeric(m["valeur"], errors="coerce")
    m = m.dropna()
    m["annee"] = m["periode"].str[:4].astype(int)
    m = m[m["annee"] >= SINCE]
    if m.empty:
        raise SchemaError(f"INSEE : aucune observation depuis {SINCE}.")
    g = m.groupby("annee")["valeur"].agg(["mean", "count"]).reset_index()
    upd = pd.to_datetime(s.get("LAST_UPDATE"), errors="coerce")
    df = pd.DataFrame({
        "indicateur_id": "insee.climat_affaires", "annee": g["annee"], "valeur": g["mean"].round(2),
        "unite": g["count"].map(lambda n: "indice (100 = moyenne longue)" if n == 12
                                else f"indice, moyenne de {n} mois"),
        "date_publication": upd, "source_url": source_url})
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = fetch(cfg["url"], save_to=Path(raw_dir) / "insee_climat.xml")
    df = parse(f.content, cfg["url"])
    run.input(NAME, url=cfg["url"], sha256=f.sha256, fetched_at=f.fetched_at, colonnes=["TIME_PERIOD", "OBS_VALUE"])
    run.count(f"{NAME}.lignes", len(df))
    return df
