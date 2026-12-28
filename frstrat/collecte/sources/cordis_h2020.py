"""CORDIS Horizon 2020 (2014-2020) : participants français privés à but lucratif, pour allonger l'historique (HF-91).

Jeu CORDIS distinct d'Horizon Europe : `https://cordis.europa.eu/data/cordis-h2020projects-csv.zip` (même mode de
téléchargement que `cordis_fr` ; le zip contient `project.csv` et `organization.csv`, même structure ; le zip
`cordis-h2020organizations-csv.zip` n'existe pas, HTTP 404). Licence : réutilisation autorisée par la Commission
européenne, avec mention de la source (décision 2011/833/UE).
Mêmes règles de lecture que `cordis_fr` (pays FR, type d'activité PRC, contribution UE > 0, SIREN extrait du numéro de TVA,
année = année de signature de la convention, noms et coordonnées jamais lus) mais SOURCE DISTINCTE `cordis_h2020` :
Horizon 2020 et Horizon Europe sont des programmes différents, leurs formes de financement (`RIA`, `IA`, `SME-1`, `ERC-STG`...)
n'ont pas les mêmes noms ni les mêmes règles. Aucune fusion automatique : le rattachement à un dispositif d'Horizon Europe
passe par la table de correspondance `config/fr/h2020_correspondance.yaml` (19 lignes approuvées le
28/12/2026, 19 partielles proposées : sans ligne approuvée avec une cible, la forme de financement H2020 reste un dispositif
distinct, `h2020:<forme>`, et ne sert pas d'historique à Horizon Europe).
Fenêtre : signatures depuis `annee_min` (2016 par défaut, paramètre de configuration) ; l'année est celle de la signature
(les dernières conventions H2020 sont signées jusqu'en 2022 environ).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c
from . import cordis_fr

NAME = "cordis_h2020"


def parse(raw: bytes, source_url: str, sha256: str, annee_min: int = 2016) -> pd.DataFrame:
    return cordis_fr.parse(raw, source_url, sha256, name=NAME, annee_min=annee_min)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = c.download(run, NAME, cfg["url"], raw_dir, "cordis_h2020.zip")
    df = parse(f.content, cfg["url"], f.sha256, int(cfg.get("annee_min", 2016)))
    c.report_dropped(run, NAME, df)
    run.count(f"{NAME}.hors_fenetre", df.attrs.get("hors_fenetre", 0))
    if df.attrs.get("lignes_illisibles"):
        run.warn(f"{NAME} : {df.attrs['lignes_illisibles']} ligne(s) illisible(s) dans le zip.")
    return df
