"""Subventions attribuées par la Caisse des Dépôts depuis le 01/01/2018 (opendata.caissedesdepots.fr, Licence Ouverte 2.0).

Schéma SCDL, seuil de publication de 23 000 € (`seuil_publication_eur`), nature = attribué. Distinct de `cdc_laureats` (plan de relance,
agrégé, table `contexte`). Pièges : `idbeneficiaire` stocké en nombre (zéro de tête perdu : restauré si la clé de Luhn le confirme),
`dateconvention` au format AAAA-MM (premier jour du mois). Un export CSV par semaine (décision « téléchargement ciblé »).
Jamais `nombeneficiaire`.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c
from . import _export as x

NAME = "cdc_subventions"


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "idbeneficiaire", "montant", "dateconvention")
    date = x.dates(d["dateconvention"])
    nature = x.colonne(d, "nature").astype("string")
    out = pd.DataFrame({
        "aide_id": c.stable_ids(NAME, d[[col for col in ("referencedecision", "idbeneficiaire", "dateconvention", "montant", "objet")
                                         if col in d.columns]]),
        "source": NAME, "dispositif_source": "Caisse des Dépôts - subventions", "annee": x.annee_depuis(date), "date_octroi": date,
        "montant_eur": d["montant"].map(c.parse_montant), "siren": d["idbeneficiaire"].map(c.siren_from), "instrument": nature,
        "montant_type": pd.Series("subvention", index=d.index).where(~nature.str.contains("avance|prêt|pret", case=False, na=False), "avance"),
        "objectif": x.colonne(d, "objet"), "source_url": source_url, "source_sha256": sha256})
    sans_annee = int(out["annee"].isna().sum())               # date de décision illisible : écartée et comptée
    out, dropped = c.keep_valid_amounts(out[out["annee"].notna()])
    return c.finish(out, dropped + sans_annee)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "cdc_subventions.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
