"""Aides financières attribuées par la Région Île-de-France aux entreprises (data.iledefrance.fr, Licence Ouverte 2.0).

Jeu bêta FIGÉ au 02/07/2018 : décisions 2016-2017 (3 731 lignes), SIREN et SIRET des bénéficiaires, montant attribué en texte
(« 55 000,00 € »), type de décision `Affectation` (octroi) ou `Désaffectation` (annulation, montant négatif) : les désaffectations
sont nettées par `nettoyage` contre l'octroi correspondant au lieu d'être jetées. Un export par semaine (décision « téléchargement ciblé »),
sans effet utile après la première lecture (jeu figé). Jamais les colonnes de raison sociale ni `benef_beef_nom` ; `objectif` = libellé
de la procédure (programme), pas le libellé du dossier (souvent nominatif).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c
from . import _export as x
from .. import nettoyage

NAME = "idf_entreprises"
REGION = "11"


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "dossier_montant_attribue_subvention", "annee_d_attribution")
    date = x.dates(x.colonne(d, "dossier_date_deliberation_attribution"))
    siren = x.colonne(d, "benef_code_siren_entreprise").where(x.colonne(d, "benef_code_siren_entreprise").notna(),
                                                              x.colonne(d, "benef_code_siret_etablissement"))
    proc = x.colonne(d, "libelle_procedure").astype("string")
    cat = x.colonne(d, "benef_type_d_entreprise").astype("string")
    montant = d["dossier_montant_attribue_subvention"].map(nettoyage.parse_montant_texte)
    desaffecte = x.colonne(d, "dossier_type_de_decision").astype("string").str.startswith("D").fillna(False).astype(bool)
    montant = montant.where(~desaffecte | (montant <= 0), -montant)           # une désaffectation est toujours un montant négatif
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME, "dispositif_source": "Région Île-de-France - aides aux entreprises", "dispositif_libelle": proc,
        "annee": x.annee_depuis(date, d["annee_d_attribution"]), "date_octroi": date, "montant_eur": montant,
        "montant_type": "subvention", "siren": siren.map(c.siren_from), "region_code": REGION, "instrument": "subvention",
        "categorie": cat.where(cat.isin(["PME", "ETI", "GE"])), "objectif": proc, "source_url": source_url, "source_sha256": sha256})
    out = c.identifier_lignes(out, NAME, d[[col for col in ("dossier_id_iris", "benef_code_siret_etablissement", "dossier_date_deliberation_attribution",
                                                            "dossier_montant_attribue_subvention", "dossier_type_de_decision", "libelle_procedure")
                                            if col in d.columns]])
    sans_annee = int(out["annee"].isna().sum())               # date de décision illisible : écartée et comptée
    out, dropped = c.keep_valid_amounts(out[out["annee"].notna()])
    return c.finish(out, dropped + sans_annee)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "idf_entreprises.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
