"""Lauréats du concours d'innovation i-Nov (État, opéré par Bpifrance et l'ADEME ; HF-107, approuvée le 30/12/2026).

Jeu `fr-esr-laureats-concours-i-nov` de data.enseignementsup-recherche.gouv.fr (ministère chargé de la recherche, Licence Ouverte 2.0),
export documenté limité aux colonnes utiles (`select=`) : le nom de l'entreprise, les textes du projet et les coordonnées ne sont pas
demandés. Règles :
- `montant_eur` = `subvention` (absente : écartée et comptée ; `montantprojet`, coût total, n'est pas un montant d'aide) ;
- `annee` = année de `datepublication` (publication des résultats de la vague, donnée au 1er janvier) ; `date_octroi` : NA ;
- `siren` = `siren` ; `beneficiaire_type` = entreprise (concours réservé aux start-ups et PME ; Sirene fait foi) ;
- `region_code` = code INSEE de `reg_nom` ; `dispositif_libelle` = `thematique` ; `dispositif_source` = « Concours i-Nov ».
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c

NAME = "inov_laureats"
COLONNES = ["siren", "subvention", "montantprojet", "datepublication", "vague", "thematique", "reg_nom", "dep_nom"]
REGIONS = {"Guadeloupe": "01", "Martinique": "02", "Guyane": "03", "La Réunion": "04", "Mayotte": "06", "Île-de-France": "11",
           "Centre-Val de Loire": "24", "Bourgogne-Franche-Comté": "27", "Normandie": "28", "Hauts-de-France": "32", "Grand Est": "44",
           "Pays de la Loire": "52", "Bretagne": "53", "Nouvelle-Aquitaine": "75", "Occitanie": "76", "Auvergne-Rhône-Alpes": "84",
           "Provence-Alpes-Côte d'Azur": "93", "Corse": "94"}


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = pd.DataFrame(json.loads(raw))
    manque = [x for x in COLONNES if x not in d.columns]
    if d.empty or manque:
        raise SchemaError(f"i-Nov : champs attendus introuvables ({manque or 'jeu vide'}).")
    cle = d[["siren", "vague", "datepublication", "subvention", "montantprojet"]]
    annee = pd.to_numeric(d["datepublication"].astype("string").str[:4], errors="coerce")
    out = pd.DataFrame({
        "aide_id": pd.NA, "source": NAME, "dispositif_source": "Concours i-Nov", "dispositif_libelle": d["thematique"],
        "annee": annee, "montant_eur": pd.to_numeric(d["subvention"], errors="coerce"), "montant_type": "subvention",
        "instrument": "subvention", "siren": d["siren"].map(c.siren_from), "region_code": d["reg_nom"].map(REGIONS),
        "beneficiaire_type": "entreprise", "source_url": source_url, "source_sha256": sha256,
    })
    out = c.identifier_lignes(out, NAME, cle)
    out, sans_montant = c.keep_valid_amounts(out)
    sans_date = out["annee"].isna()
    return c.finish(out[~sans_date], sans_montant + int(sans_date.sum()))


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "inov_laureats.json", params={"select": ",".join(COLONNES)})
    run.record["inputs"][NAME]["colonnes"] = list(COLONNES)
    d = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, d)
    return d
