"""Fonds Vert (data.gouv, jeu `66a215a463a9da4fb801b8cf`, un CSV par année, Licence Ouverte 2.0).

Trois millésimes aux colonnes différentes (2023 : `siren`, `nom_demarche_ds`, pas de forme juridique ;
2024 : `siret_beneficiaire`, `forme juridique_beneficiaire` avec espace ; 2025 : même chose avec « _ »).
Règles de correspondance (décisions C2) :
- `annee` = année du fichier (aucune colonne de date) : déduite de `source_url` (motif `20xx`) ou du paramètre
  `annee` ; `date_octroi` : NA.
- `aide_id` = `fonds_vert:<empreinte>` : `numero_dossier_ds` se répète (81 fois en 2023, 161 en 2024, et vide
  113 fois) ; empreinte de l'année, dossier, engagement juridique, SIRET, montant et projet + rang.
- `siren` : 9 chiffres de `siren` (2023) ou 9 premiers chiffres de `siret_beneficiaire` ; sinon NA.
- `montant_eur` = `montant_engage` ; `montant_type` = `subvention`.
- `dispositif_source` = `demarche` (2024-2025) ou `nom_demarche_ds` (2023) ; `instrument` = `subvention` ;
  `objectif` = `nom_du_projet` ; `region_code` : NA (seul le nom de région est donné).
- `beneficiaire_type` d'après la forme juridique (tableau ordonné `_TYPES`) : communes, intercommunalités,
  syndicats, départements, régions, métropoles, SDIS, CCAS -> `collectivite` ; établissements publics, services
  de l'État, organismes consulaires, GIP, hôpitaux -> `public` ; associations -> `association` ; sociétés
  (SA, SAS, SARL, SCOP, SCI, GAEC...) -> `entreprise` ; « Entrepreneur individuel » -> `personne_physique`
  et `siren` = `masque` (masquage dès la source) ; le reste -> `autre`. 2023 : pas de forme juridique -> NA.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pandas as pd

from eustrat.http import fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c

NAME = "fonds_vert"

# (motif sur la forme juridique en minuscules, type) ; premier motif qui correspond
_TYPES = [
    (r"entrepreneur individuel|artisan|exploitant agricole|profession libérale|personne physique",
     "personne_physique"),
    (r"^association|^fondation", "association"),
    (r"syndicat patronal", "autre"),
    (r"^(autre )?collectivit|^commune|^communaut|^syndicat|^département|^région|^métropole|^pôle|"
     r"service départemental d'incendie|^centre (intercommunal|communal) d'action sociale|"
     r"^institution interdépartementale|^régie d'une collectivité|^collectivité", "collectivite"),
    (r"^(autre )?(établissement public|service déconcentré)|^organisme consulaire|^groupement d'intérêt public|"
     r"^établissement d'hospitalisation|^établissement public", "public"),
    (r"^(autre )?(sa |sas|sarl|société|s\.a\.|groupement agricole|groupement d'intérêt économique)|"
     r"^autre personne (morale )?de droit privé|^autre sa|^autre sarl", "entreprise"),
]


def beneficiaire_type(forme) -> object:
    if pd.isna(forme):
        return pd.NA
    f = str(forme).strip().lower()
    for pat, t in _TYPES:
        if re.search(pat, f):
            return t
    return "autre"


def parse(raw: bytes, source_url: str, sha256: str, annee: int | None = None) -> pd.DataFrame:
    if annee is None:
        m = re.search(r"(20\d\d)", source_url.rsplit("/", 1)[-1]) or re.search(r"(20\d\d)", source_url)
        if not m:
            raise SchemaError(f"Fonds Vert : année introuvable pour {source_url} (passer `annee`).")
        annee = int(m.group(1))
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig")
    d = d.rename(columns={"forme juridique_beneficiaire": "forme_juridique_beneficiaire",
                          "nom_demarche_ds": "demarche", "nom_beneficiaire_principal": "raison_sociale_beneficiaire"})
    n = len(d)
    na = pd.Series(pd.NA, index=d.index, dtype="string")
    ident = d["siret_beneficiaire"] if "siret_beneficiaire" in d else d["siren"]
    forme = d["forme_juridique_beneficiaire"] if "forme_juridique_beneficiaire" in d else na
    btype = forme.map(beneficiaire_type).astype("string")
    siren = ident.map(c.siren_from).astype("string")
    siren = siren.mask((btype == "personne_physique").fillna(False).astype(bool), "masque")
    ej = d["numero_ej"] if "numero_ej" in d else na
    parts = pd.DataFrame({"a": str(annee), "dossier": d["numero_dossier_ds"], "ej": ej, "id": ident,
                          "montant": d["montant_engage"], "projet": d["nom_du_projet"]})
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": d["demarche"] if "demarche" in d else na,
        "annee": annee,
        "montant_eur": pd.to_numeric(d["montant_engage"], errors="coerce"),
        "montant_type": "subvention",
        "siren": siren,
        "beneficiaire_type": btype,
        "instrument": "subvention",
        "objectif": d["nom_du_projet"],
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out = c.identifier_lignes(out, NAME, parts)
    assert len(out) == n
    out, dropped = c.keep_valid_amounts(out)
    return c.finish(out, dropped)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    meta = fetch_json(cfg["url"])
    frames = []
    for res in meta.get("resources", []):
        url = res.get("url") or ""
        if (res.get("format") or "").lower() != "csv" or not url.lower().endswith(".csv"):
            continue
        if "p113" in url.rsplit("/", 1)[-1].lower():
            # exports du programme 113 (fournisseur, sans SIRET ni SIREN) : autre format, non joignable à Sirene
            run.warn(f"fonds_vert : ressource P113 ignorée (pas d'identifiant de bénéficiaire) : {url}")
            continue
        m = re.search(r"(20\d\d)", url.rsplit("/", 1)[-1]) or re.search(r"(20\d\d)", res.get("title") or "")
        if not m:
            run.warn(f"fonds_vert : ressource ignorée, année introuvable : {url}")
            continue
        annee = int(m.group(1))
        f = c.download(run, f"{NAME}_{annee}", url, raw_dir, f"fondsvert_{annee}.csv")
        frames.append(parse(f.content, url, f.sha256, annee=annee))
    if not frames:
        raise RuntimeError("fonds_vert : aucune ressource CSV trouvée dans le jeu data.gouv.")
    df = pd.concat(frames, ignore_index=True)
    df.attrs["dropped"] = sum(x.attrs.get("dropped", 0) for x in frames)
    c.report_dropped(run, NAME, df)
    return df
