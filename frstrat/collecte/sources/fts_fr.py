"""FTS (Financial Transparency System de la Commission européenne) : subventions directes de l'UE à des bénéficiaires
français, un classeur Excel par exercice (`<année>_FTS_dataset_en.xlsx`, même adresse que le lecteur d'eu-strat,
`eustrat.sources.fts`). Réutilisation autorisée par la Commission, avec mention de la source.
Règles de correspondance (décisions C6) :
- Retenus : pays du bénéficiaire = France et type de contrat « Action Grant », « Operating Grant » ou « Prizes »
  (subventions et prix ; les marchés, études, informatique et frais administratifs sont des contrats, pas des aides) ;
- écartés : Horizon Europe, Horizon 2020 et Euratom (déjà dans `cordis_fr` et `cordis_h2020`, ce serait un double compte) ; montants nuls ou négatifs ;
- `annee` = exercice budgétaire (`Year`) ; `date_octroi` : NA ; `montant_eur` = montant contractualisé du
  bénéficiaire (`Beneficiary's contracted amount (EUR)`), `montant_type` = `subvention` ;
- `dispositif_source` = nom du programme sans son code (« Erasmus+ », « Programme for Environment and Climate Action
  (LIFE) », « Connecting Europe Facility (CEF) - Transport »...), `instrument` = type de contrat ;
  `objectif` = objet de la subvention ;
- `siren` : numéro de TVA `FRkk<SIREN>` -> 9 chiffres ; NA si absent (« - », organismes publics surtout) ;
  `beneficiaire_type` : « Private Persons » -> `personne_physique` (siren `masque`), « Private Companies » : NA (Sirene
  tranche : le type FTS mêle sociétés et associations), organismes publics, États membres, régions -> `public` ;
- `aide_id` = `fts_fr:<empreinte>` calculée après concaténation des exercices : exercice, engagement juridique, ligne
  budgétaire, TVA, nom du bénéficiaire (haché, jamais publié), projet et montant, plus un rang.
Un exercice absent (non publié) est sauté et signalé ; un classeur dont les colonnes ont changé arrête la source.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from eustrat.http import SourceError, fetch
from eustrat.runlog import Run
from eustrat.sources.fts import URL
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c
from .cordis_fr import siren_from_vat

NAME = "fts_fr"
CONTRATS = ("Action Grant", "Operating Grant", "Prizes")
EXCLUS_PROGRAMMES = re.compile(r"Horizon Europe|Horizon 2020|Euratom", re.I)
COLONNES = ("Year", "Reference of the Legal Commitment (LC)", "Reference (Budget)", "Name of beneficiary",
            "VAT number of beneficiary", "Beneficiary country", "Beneficiary’s contracted amount (EUR)", "Project ID",
            "Subject of grant or contract", "Programme name", "Beneficiary type", "Type of contract*")


def programme(nom) -> object:
    if pd.isna(nom):
        return pd.NA
    return re.sub(r"^[0-9A-Za-z]+(\.[0-9A-Za-z]+)* - ", "", str(nom)).strip()


def _type(t) -> object:
    t = "" if pd.isna(t) else str(t)
    if t == "Private Persons":
        return "personne_physique"
    if t in ("Other public bodies", "Member States", "Regions-Provinces Member States"):
        return "public"
    return pd.NA


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    """Un classeur annuel FTS -> aides (sans `aide_id` définitif : voir `assemble`)."""
    try:
        d = pd.read_excel(io.BytesIO(raw), dtype=str, engine="openpyxl", usecols=list(COLONNES))
    except ValueError as e:
        raise SchemaError(f"FTS : colonnes attendues absentes ou classeur illisible ({str(e)[:120]}).") from e
    d = d[(d["Beneficiary country"] == "France") & d["Type of contract*"].isin(CONTRATS)]
    d = d[~d["Programme name"].fillna("").str.contains(EXCLUS_PROGRAMMES)].copy()
    btype = d["Beneficiary type"].map(_type).astype("string")
    siren = d["VAT number of beneficiary"].map(siren_from_vat).astype("string")
    siren = siren.mask((btype == "personne_physique").fillna(False).astype(bool), "masque")
    cle = (d["Year"].fillna("") + "|" + d["Reference of the Legal Commitment (LC)"].fillna("") + "|"
           + d["Reference (Budget)"].fillna("") + "|" + d["VAT number of beneficiary"].fillna("") + "|"
           + d["Name of beneficiary"].fillna("") + "|" + d["Project ID"].fillna("") + "|"
           + d["Beneficiary’s contracted amount (EUR)"].fillna(""))
    out = pd.DataFrame({
        "_cle": cle,
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": d["Programme name"].map(programme),
        "annee": pd.to_numeric(d["Year"], errors="coerce"),
        "montant_eur": pd.to_numeric(d["Beneficiary’s contracted amount (EUR)"], errors="coerce"),
        "montant_type": "subvention",
        "siren": siren,
        "beneficiaire_type": btype,
        "instrument": d["Type of contract*"],
        "objectif": d["Subject of grant or contract"],
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out, dropped = c.keep_valid_amounts(out, strictly_positive=True)
    bad = out["annee"].isna()
    dropped += int(bad.sum())
    out = out[~bad].copy()
    out.attrs["dropped"] = dropped
    return out


def assemble(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatène les exercices et calcule les `aide_id` (après concaténation : pas de collision entre classeurs)."""
    from frstrat.schema import AIDES_COLUMNS
    dropped = sum(f.attrs.get("dropped", 0) for f in frames)
    frames = [f for f in frames if len(f)]
    if not frames:
        return c.finish(pd.DataFrame({k: pd.Series(dtype="object") for k in AIDES_COLUMNS}), dropped)
    d = pd.concat(frames, ignore_index=True)
    d["aide_id"] = c.stable_ids(NAME, d[["_cle"]])
    return c.finish(d.drop(columns="_cle"), dropped)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    frames, manquants = [], []
    for an in cfg["annees"]:
        url = URL.format(year=an)
        try:
            f = fetch(url, save_to=Path(raw_dir) / "fts" / f"{an}_FTS_dataset_en.xlsx")
        except SourceError as e:
            manquants.append(an)
            run.warn(f"{NAME} : exercice {an} indisponible ({'refus ou erreur HTTP' if 'HTTP' in str(e) else 'réseau'}).")
            continue
        run.input(f"{NAME}_{an}", url=url, sha256=f.sha256, fetched_at=f.fetched_at, bytes=len(f.content))
        frames.append(parse(f.content, url, f.sha256))
    if not frames:
        raise SourceError("fts_fr : aucun exercice disponible.")
    run.input(f"{NAME}_schema", colonnes=sorted(COLONNES))
    df = assemble(frames)
    run.count(f"{NAME}.exercices_lus", len(frames))
    run.count(f"{NAME}.exercices_absents", len(manquants))
    c.report_dropped(run, NAME, df)
    return df
