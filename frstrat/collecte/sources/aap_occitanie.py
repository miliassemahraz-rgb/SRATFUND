"""Appels à projets et à manifestation d'intérêt de la Région Occitanie (catalogue du site laregion.fr, data.gouv, Licence Ouverte 2.0).

Accès : export CSV officiel du jeu `aides-et-appels-a-projets-de-la-region-occitanie` du portail data.laregion.fr
(ressource listée sur data.gouv.fr, jeu 5bd89d5906e3e738ef8c0eba). `robots.txt` du portail déclare `Disallow: /api/` :
téléchargement ciblé admis par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`, « Décision robots.txt ») ; UNE
requête par semaine. Environ 230 fiches : 153 « Aides » (dispositifs permanents), 41 « Appels à projets », 6 « Appel
à manifestation d'intérêt ».
Règles de correspondance (table `aap`) :
- périmètre : `Type` commençant par « Appel » (appels à projets et à manifestation d'intérêt) ; les « Aides » sont
  des dispositifs permanents, écartées et comptées ;
- LIMITE : le jeu ne donne NI date d'ouverture, NI date de clôture, NI budget (seulement la date de publication et
  de modification de la page). `date_ouverture`, `date_cloture`, `annee`, `statut`, `budget_eur` : NA. La date de
  publication n'est pas une date d'ouverture, elle n'est pas utilisée. Ces appels servent à repérer un nouvel appel
  (première semaine où l'`aap_id` paraît), pas à dater une édition ;
- `aap_id` = `aap_occitanie:<dernier segment de l'adresse de la page>` ; `titre` = `titre` (entités HTML décodées) ;
  `financeur` = `Région Occitanie` ; `programme` = `Type` ; `secteurs` = `thematiques` ; `url` = `url` ;
  `region_code` = `76` ; `beneficiaires_cibles` : NA ; `famille` : mots-clés sur titre et thématiques ;
  `dispositif_id` : NA ; `origine` = `catalogue`.
Jamais lus : `Chapeau` et `Extrait du contenu` (textes libres) et `logo` : aucun nom de personne n'est conservé.
"""
from __future__ import annotations

import io
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _aap as a
from . import _common as c

NAME = "aap_occitanie"
FINANCEUR = "Région Occitanie"
REQUIS = ("titre", "Type", "url")
UTILES = REQUIS + ("thematiques",)


def parse(raw: bytes, source_url: str, sha256: str, today: date | None = None) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), sep=";", dtype=str, encoding="utf-8-sig", usecols=lambda x: x in UTILES)
    manque = [x for x in REQUIS if x not in d.columns]
    if manque:
        raise SchemaError(f"aap_occitanie : colonnes absentes {manque}.")
    if "thematiques" not in d.columns:
        d["thematiques"] = pd.NA
    est_appel = d["Type"].map(a.sans_accents).str.startswith("appel", na=False) & d["titre"].notna() & d["url"].notna()
    ecartees = int((~est_appel).sum())
    d = d[est_appel]
    titre = d["titre"].map(a.texte)
    them = d["thematiques"].map(a.texte)
    out = pd.DataFrame({
        "aap_id": [a.aap_id(NAME, urlparse(u).path.rstrip("/").rsplit("/", 1)[-1] or u) for u in d["url"]],
        "titre": titre, "financeur": FINANCEUR, "programme": d["Type"].map(a.texte),
        "famille": [a.famille(t, th) for t, th in zip(titre, them)], "dispositif_id": a.vide(d.index),
        "annee": pd.array([pd.NA] * len(d), dtype="Int64"),
        "date_ouverture": pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]"),
        "date_cloture": pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]"),
        "budget_eur": float("nan"), "beneficiaires_cibles": a.vide(d.index), "secteurs": them, "region_code": "76",
        "url": d["url"], "statut": a.vide(d.index), "origine": "catalogue", "source": NAME,
        "source_url": source_url, "source_sha256": sha256})
    out = out.drop_duplicates("aap_id", keep="first")
    return a.finish(out, ecartees)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = c.download(run, NAME, cfg["url"], raw_dir, "aap_occitanie.csv", params={"use_labels": "true"})
    df = parse(f.content, cfg["url"], f.sha256)
    a.report_dropped(run, NAME, df)
    return df
