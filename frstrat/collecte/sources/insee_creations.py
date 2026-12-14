"""INSEE : créations d'entreprises (Melodi, jeu DS_SIDE_CREA_ENT_SERIES, zip de CSV, sans jeton, Licence Ouverte 2.0).

Le fichier `..._data.csv` donne des séries mensuelles et trimestrielles du nombre de nouvelles unités légales
enregistrées (`SIDE_MEASURE` = BURE), par activité, forme légale et zone géographique.
Règles de correspondance (table `contexte`, annuel) :
- on ne garde que France entière (`GEO_OBJECT` = FRANCE), mensuel (`FREQ` = M), brut (`SEASONAL_ADJUST` = N) :
  la somme des 12 mois d'une année civile donne le nombre annuel de créations ;
- seules les années COMPLÈTES (12 mois présents) depuis 2018 sont publiées : une somme partielle serait prise
  pour une baisse ; l'année en cours est donc absente tant qu'elle n'est pas terminée ;
- `insee.creations_entreprises` : activité `_T` (total), forme légale `_T` ;
- `insee.creations_micro` : total des activités, forme légale `MICRO` (micro-entrepreneurs) ;
- `insee.creations_activite.<code>` : forme légale `_T`, partition en neuf postes d'activité (BE, FZ, GI, JZ, KZ,
  LZ, MN, OQ, RU) ; les autres regroupements (qui se recouvrent) sont écartés ;
- `unite` = « créations d'entreprises (unités légales) » ; `date_publication` vide (le fichier n'en porte pas).
Les créations par département et région du fichier ne sont pas retenues (hors contexte national).
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError, validate

from . import _common as c

NAME = "insee_creations"
SINCE = 2018
ACTIVITES = ("BE", "FZ", "GI", "JZ", "KZ", "LZ", "MN", "OQ", "RU")
UNITE = "créations d'entreprises (unités légales)"
REQUIRED = {"ACTIVITY", "FREQ", "GEO_OBJECT", "LEGAL_FORM", "SEASONAL_ADJUST", "TIME_PERIOD", "OBS_VALUE"}


def _lire(raw: bytes) -> pd.DataFrame:
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise SchemaError("INSEE créations : le fichier n'est pas un zip.") from e
    noms = [n for n in z.namelist() if n.lower().endswith("_data.csv")]
    if len(noms) != 1:
        raise SchemaError(f"INSEE créations : un fichier *_data.csv attendu, {len(noms)} trouvé(s).")
    d = pd.read_csv(io.BytesIO(z.read(noms[0])), sep=";", dtype=str, encoding="utf-8-sig")
    manque = REQUIRED - set(d.columns)
    if manque:
        raise SchemaError(f"INSEE créations : colonnes absentes {sorted(manque)}.")
    return d


def parse(raw: bytes, source_url: str) -> pd.DataFrame:
    d = _lire(raw)
    d = d[(d["GEO_OBJECT"] == "FRANCE") & (d["FREQ"] == "M") & (d["SEASONAL_ADJUST"] == "N")].copy()
    d["valeur"] = pd.to_numeric(d["OBS_VALUE"], errors="coerce")
    d = d.dropna(subset=["valeur"])
    d["annee"] = pd.to_numeric(d["TIME_PERIOD"].str[:4], errors="coerce")
    d = d.dropna(subset=["annee"])
    d["annee"] = d["annee"].astype(int)
    d = d[d["annee"] >= SINCE]
    series = {"insee.creations_entreprises": (d["ACTIVITY"] == "_T") & (d["LEGAL_FORM"] == "_T"),
              "insee.creations_micro": (d["ACTIVITY"] == "_T") & (d["LEGAL_FORM"] == "MICRO")}
    for a in ACTIVITES:
        series[f"insee.creations_activite.{a}"] = (d["ACTIVITY"] == a) & (d["LEGAL_FORM"] == "_T")
    frames = []
    for ind, masque in series.items():
        s = d[masque].drop_duplicates(subset=["TIME_PERIOD"])
        g = s.groupby("annee")["valeur"].agg(["sum", "count"])
        g = g[g["count"] == 12]                     # années complètes seulement
        if g.empty:
            continue
        frames.append(pd.DataFrame({"indicateur_id": ind, "annee": g.index, "valeur": g["sum"].astype(float).values,
                                    "unite": UNITE, "date_publication": pd.NaT, "source_url": source_url}))
    if not frames or not any(f["indicateur_id"].iloc[0] == "insee.creations_entreprises" for f in frames):
        raise SchemaError("INSEE créations : aucune année complète pour le total des créations.")
    df = pd.concat(frames, ignore_index=True)
    df["date_publication"] = pd.to_datetime(df["date_publication"])
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "insee_creations.zip")
    df = parse(f.content, url)
    run.count(f"{NAME}.lignes", len(df))
    return df
