"""Subventions de la Région Occitanie (data.laregion.fr, Licence Ouverte 2.0), décisions votées en commission permanente depuis 2018.

Seuls les tiers dont le cumul annuel atteint 23 000 € sont publiés (seuil légal) : la série sous-estime les petites aides et n'est pas
comparable à celle des Régions sans seuil (`seuil_publication_eur` = 23 000, `nature_montant` = vote : montant VOTÉ, pas versé).
Accès : export CSV du jeu (portail Opendatasoft, `robots.txt` : Disallow /api, décision « téléchargement ciblé » de SOURCES.md :
une requête par semaine). Colonnes lues : `idbeneficiaire` (SIRET, lu en texte), `objet`, `date_de_decision`, `referencedecision`,
`montant_vote`, `annee_decision`. Jamais `nombeneficiaire` (nom). `mt_vote_pour_le_tiers_sur_l_annee` (cumul annuel) n'est pas lu.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c
from . import _export as x

NAME = "occitanie_subventions"
REGION = "76"


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "idbeneficiaire", "montant_vote", "date_de_decision")
    date = x.dates(d["date_de_decision"])
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME, "dispositif_source": "Région Occitanie - subventions", "annee": x.annee_depuis(date, x.colonne(d, "annee_decision")),
        "date_octroi": date, "montant_eur": d["montant_vote"].map(c.parse_montant), "montant_type": "subvention",
        "siren": d["idbeneficiaire"].map(c.siren_from), "region_code": REGION, "instrument": "subvention",
        "objectif": x.colonne(d, "objet"), "source_url": source_url, "source_sha256": sha256})
    out = c.identifier_lignes(out, NAME, d[["referencedecision", "idbeneficiaire", "date_de_decision", "montant_vote", "objet"]])
    sans_annee = int(out["annee"].isna().sum())               # date de décision illisible : écartée et comptée
    out, dropped = c.keep_valid_amounts(out[out["annee"].notna()])
    return c.finish(out, dropped + sans_annee)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "occitanie_subventions.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
