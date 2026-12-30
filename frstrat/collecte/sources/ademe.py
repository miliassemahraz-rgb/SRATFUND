"""ADEME, aides financières (export CSV data-fair, Licence Ouverte 2.0).

Règles de correspondance (décisions C2) :
- `aide_id` = `ademe:<empreinte>` : le fichier n'a pas d'identifiant unique (`referenceDecision` revient sur
  plusieurs lignes : 5 034 répétitions) ; empreinte de référence de décision, SIRET, date, montant et objet,
  plus un rang pour les lignes strictement identiques.
- `annee` = année de `dateConvention` (date de la convention d'aide) ; `date_octroi` = cette date.
- `siren` = 9 premiers chiffres de `idBeneficiaire` (SIRET) ; NA si absent ou mal formé.
- `montant_type` d'après `nature` : « aide en numéraire » -> `subvention` (hypothèse : le fichier ne sépare pas
  subvention et avance remboursable ; seule valeur présente aujourd'hui) ; une nature contenant « avance »,
  « prêt » ou « garantie » -> `avance`, `pret`, `garantie` ; autre -> `autre`.
- `dispositif_source` = `dispositifAide` (NA pour environ 30 % des lignes) ; `instrument` = `nature` ;
  `objectif` = `objet`. `beneficiaire_type` : NA (le fichier n'a pas de forme juridique ; Sirene la fournit en C3).
- Les noms de bénéficiaires ne sont pas conservés. Lignes sans montant ou à montant négatif : écartées.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c

NAME = "ademe"


def _montant_type(nature) -> str:
    n = "" if pd.isna(nature) else str(nature).lower()
    if "avance" in n:
        return "avance"
    if "prêt" in n or "pret" in n:
        return "pret"
    if "garantie" in n:
        return "garantie"
    if "numéraire" in n or "numeraire" in n or "subvention" in n:
        return "subvention"
    return "autre"


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig")
    date = pd.to_datetime(d["dateConvention"], errors="coerce")
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": d["dispositifAide"],
        "annee": date.dt.year,
        "date_octroi": date,
        "montant_eur": pd.to_numeric(d["montant"], errors="coerce"),
        "montant_type": d["nature"].map(_montant_type),
        "siren": d["idBeneficiaire"].map(c.siren_from),
        "instrument": d["nature"],
        "objectif": d["objet"],
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out = c.identifier_lignes(out, NAME, d[["referenceDecision", "idBeneficiaire", "dateConvention", "montant", "objet"]])
    out, dropped = c.keep_valid_amounts(out)
    bad_date = out["annee"].isna()
    dropped += int(bad_date.sum())
    return c.finish(out[~bad_date], dropped)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "ademe_aides.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
