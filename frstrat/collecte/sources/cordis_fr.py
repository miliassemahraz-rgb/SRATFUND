"""CORDIS Horizon Europe : participants français privés à but lucratif (zip `cordis-HORIZONprojects-csv.zip`).

Lit `organization.csv` (participants) et `project.csv` (projets) avec `eustrat.sources.cordis.read_cordis_csv`.
Règles de correspondance (décisions C2) :
- Retenus : `country == "FR"` et `activityType == "PRC"`, avec `ecContribution` > 0 (les partenaires associés et
  tiers sans financement UE, `ecContribution` vide ou nul, ne sont pas des bénéficiaires d'aide : écartés et
  comptés dans `attrs['dropped']`).
- `aide_id` = `cordis_fr:<empreinte>` de projet, organisation, rôle, ordre et montant (`projectID` +
  `organisationID` se répètent 22 fois pour les PRC français) + rang.
- `siren` : numéro de TVA `FRkk<SIREN>` -> 9 derniers chiffres (`FR12383474814` -> `383474814`) ; NA si le
  numéro est absent ou mal formé.
- `annee` = année de `ecSignatureDate` du projet (signature de la convention de subvention) = `date_octroi`.
- `montant_eur` = `ecContribution` ; `montant_type` = `subvention` ; `dispositif_source` = `fundingScheme`
  (ex. HORIZON-RIA) ; `instrument` = `fundingScheme` ; `objectif` = `title` du projet.
- `categorie` : `SME == "true"` -> `PME` ; `SME == "false"` : NA (ETI ou GE non distinguées) ;
  `beneficiaire_type` = `entreprise` (PRC) ; `region_code` : NA (le fichier donne un code NUTS, pas un code région).
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from eustrat.sources.cordis import read_cordis_csv
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c

NAME = "cordis_fr"
_VAT = re.compile(r"^FR[0-9A-Z]{2}(\d{9})$")


def siren_from_vat(vat) -> object:
    """`FR12383474814` -> `383474814` ; NA si le format n'est pas `FRkk<9 chiffres>`."""
    if vat is None or pd.isna(vat):
        return pd.NA
    m = _VAT.match(re.sub(r"\s", "", str(vat)).upper())
    return m.group(1) if m else pd.NA


def parse(raw: bytes, source_url: str, sha256: str, name: str = NAME, annee_min: int | None = None) -> pd.DataFrame:
    """Archive CORDIS -> aides de la source `name` (Horizon Europe par défaut ; `cordis_h2020` réutilise ce parseur).
    `annee_min` : une signature antérieure est écartée et comptée dans `attrs['hors_fenetre']`."""
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
        org, bad_o = read_cordis_csv(z.read("organization.csv").decode("utf-8-sig"))
        pr, bad_p = read_cordis_csv(z.read("project.csv").decode("utf-8-sig"))
    except (zipfile.BadZipFile, KeyError) as e:
        raise SchemaError(f"CORDIS : archive inattendue ({e}).") from e
    fr = org[(org["country"] == "FR") & (org["activityType"] == "PRC")].copy()
    for col in ("startDate", "endDate"):          # absentes d'anciens extraits : période inconnue, pas d'étalement
        if col not in pr.columns:
            pr[col] = pd.NA
    fr = fr.merge(pr[["id", "ecSignatureDate", "startDate", "endDate", "fundingScheme", "title"]], left_on="projectID", right_on="id",
                  how="left")
    date = pd.to_datetime(fr["ecSignatureDate"], errors="coerce")
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": name,
        "dispositif_source": fr["fundingScheme"],
        "annee": date.dt.year,
        "date_octroi": date,
        "montant_eur": pd.to_numeric(fr["ecContribution"], errors="coerce"),
        "montant_type": "subvention",
        "siren": fr["vatNumber"].map(siren_from_vat),
        "categorie": fr["SME"].map({"true": "PME"}),
        "beneficiaire_type": "entreprise",
        "instrument": fr["fundingScheme"],
        "objectif": fr["title"],
        "source_url": source_url,
        "source_sha256": sha256,
        "date_debut": pd.to_datetime(fr["startDate"], errors="coerce"),   # période du projet, pour l'étalement (HF-99)
        "date_fin": pd.to_datetime(fr["endDate"], errors="coerce"),
    })
    out = c.identifier_lignes(out, name, fr[["projectID", "organisationID", "role", "order", "ecContribution"]])
    out, dropped = c.keep_valid_amounts(out, strictly_positive=True)
    bad_date = out["annee"].isna()
    dropped += int(bad_date.sum())
    out = out[~bad_date]
    avant = out["annee"] < annee_min if annee_min is not None else pd.Series(False, index=out.index)
    res = c.finish(out[~avant], dropped)
    res.attrs["hors_fenetre"] = int(avant.sum())
    res.attrs["lignes_illisibles"] = bad_o + bad_p
    return res


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "cordis_horizon.zip")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    if df.attrs.get("lignes_illisibles"):
        run.warn(f"cordis_fr : {df.attrs['lignes_illisibles']} ligne(s) illisible(s) dans le zip.")
    return df
