"""ADEME « Programmes d'État » : projets du PIA et de France 2030 financés par l'ADEME (data.ademe.fr, Licence Ouverte 2.0).

Jeu `meiumzclegltc9gw3srk8dz5` (5 268 lignes = bénéficiaires de projets, contractualisation de 2010 à 2026, mis à jour tous les deux mois).
Accès : UNE requête de lignes (CSV, colonnes choisies une à une) par semaine : `data.ademe.fr` déclare `Disallow: /` dans `robots.txt` ;
même décision « téléchargement ciblé » que `ademe` (SOURCES.md). Jamais `tiers_nom` (nom), ni `nom_du_projet` (parfois nominatif),
ni les colonnes de contact du jeu « projets ».

SUBVENTION ET AVANCE REMBOURSABLE SONT SÉPARÉES : une ligne de bénéficiaire donne jusqu'à DEUX aides, la subvention (`nature_montant` =
attribue, `montant_type` = subvention) et l'avance remboursable (`nature_montant` = avance_remboursable, `montant_type` = avance). Seule la
subvention entre dans les séries de prévision (config/fr/nettoyage.yaml, `natures_exclues_series`) ; `montant_aide_modalite` (somme des
deux) n'est jamais lu.
Recouvrement avec `ademe` (aides financières de l'ADEME) : 1 040 lignes ont le même SIREN, la même année et le même montant (± 1 %) ;
le dédoublonnage inter-sources (`dedup.py`, priorité à `ademe`) les retire de cette source. Aucune ligne n'est jamais ajoutée deux fois.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c
from .. import nettoyage

NAME = "ademe_programmes_etat"
SELECTION = ("dossier_code,pia_france_2030_reporting,aap_objet_reporting,date_contractualisation,date_engagement_juridique,siret,siren,0_code_naf,"
             "tiers_type_detail,montant_subvention_modalite,montant_avance_remboursable_modalite,tiers_region_code,dossier_statut_technique")
TYPES = {"petite ou moyenne entreprise": ("entreprise", "PME"), "entreprise de taille intermediaire": ("entreprise", "ETI"),
         "grande entreprise": ("entreprise", "GE"), "administration": ("public", None), "collectivite": ("collectivite", None),
         "epic": ("public", None), "association": ("association", None)}


def _naf(v) -> object:
    """« 45.31.Z » ou « 4531Z » -> « 45.31Z » ; NA si le code n'est pas de la NAF rév. 2."""
    if v is None or pd.isna(v):
        return pd.NA
    m = re.fullmatch(r"(\d{2})\.?(\d{2})\.?([A-Za-z])", str(v).strip().replace(" ", ""))
    return f"{m.group(1)}.{m.group(2)}{m.group(3).upper()}" if m else pd.NA


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = pd.read_csv(io.StringIO(c.decode_bytes(raw)), dtype=str)
    d.columns = [c.norm_col(x) for x in d.columns]
    besoin = ("dossiercode", "datecontractualisation", "montantsubventionmodalite", "montantavanceremboursablemodalite")
    manque = [x for x in besoin if x not in d.columns]
    if manque:
        raise SchemaError(f"{NAME} : colonnes attendues absentes : {manque} (reçues : {list(d.columns)}).")
    col = lambda n: d[n] if n in d.columns else pd.Series(pd.NA, index=d.index, dtype="object")      # noqa: E731
    date = pd.to_datetime(col("datecontractualisation").map(nettoyage.parse_date_texte))
    ej = pd.to_datetime(col("dateengagementjuridique").map(nettoyage.parse_date_texte))
    date = date.where(date.notna(), ej)
    siren = col("siren").map(c.siren_from)
    siren = siren.where(siren.notna(), col("siret").map(c.siren_from))
    typ = col("tierstypedetail").astype("string").str.lower().str.normalize("NFKD").str.encode("ascii", "ignore").str.decode("ascii")
    bt = typ.map(lambda t: TYPES.get(t, (pd.NA, None))[0] if isinstance(t, str) else pd.NA)
    cat = typ.map(lambda t: TYPES.get(t, (None, None))[1] if isinstance(t, str) else None)
    base = pd.DataFrame({
        "code": col("dossiercode"), "source": NAME, "dispositif_source": "Programmes d'État ADEME - " + col("piafrance2030reporting").fillna("PIA/France 2030"),
        "dispositif_libelle": col("aapobjetreporting").astype("string"), "annee": date.dt.year.astype("Int64"), "date_octroi": date,
        "siren": siren, "naf": col("0codenaf").map(_naf), "region_code": col("tiersregioncode").astype("string").str.strip(),
        "categorie": cat, "beneficiaire_type": bt, "source_url": source_url, "source_sha256": sha256,
        "sub": col("montantsubventionmodalite").map(c.parse_montant), "av": col("montantavanceremboursablemodalite").map(c.parse_montant)})
    lignes = []
    for montant, mtype, nature, instr in (("sub", "subvention", "attribue", "subvention"), ("av", "avance", "avance_remboursable", "avance remboursable")):
        x = base[base[montant].notna()].copy()
        x["montant_eur"], x["montant_type"], x["nature_montant"], x["instrument"] = x[montant], mtype, nature, instr
        x["aide_id"] = c.stable_ids(NAME, x[["code", "siren", "montant_eur", "montant_type", "date_octroi"]].astype(str))
        lignes.append(x.drop(columns=["code", "sub", "av"]))
    out = pd.concat(lignes, ignore_index=True)
    sans_annee = int(out["annee"].isna().sum())
    out, dropped = c.keep_valid_amounts(out[out["annee"].notna()])
    return c.finish(out, dropped + sans_annee)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    url = f"{cfg['url']}?format=csv&size=10000&select={SELECTION}"
    f = c.download(run, NAME, url, raw_dir, "ademe_programmes_etat.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
