"""Éditions des actions d'investissement de l'ANR (DGPIE : Investissements d'avenir et France 2030), projets financés depuis 2006.

Accès : jeu data.gouv `ANR_02 Projets ANR DGPIE : détail des projets et des partenaires` (Agence nationale de la
recherche, id 60ca244980d5c4f0aecd07d1, licence ODbL, mise à jour mensuelle). L'adresse de la ressource CSV « projets »
change à chaque mise à jour (horodatage dans le chemin) : une requête de métadonnées sur l'API data.gouv la résout
(par l'identifiant de ressource, stable), puis UN téléchargement (5,5 Mo) sur static.data.gouv.fr. Le `robots.txt` de
cet hôte est restrictif pour les agents génériques : c'est un téléchargement ciblé d'une ressource listée par le
producteur sur data.gouv.fr, admis par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`, « Décision robots.txt »).
Une exécution par semaine, 1 requête/s/hôte. On ne télécharge JAMAIS le
fichier « partenaires » : il contient les responsables scientifiques (personnes).
Ce jeu liste des PROJETS RETENUS, pas des appels ouverts : une édition est connue par ses lauréats.
Règles de correspondance (table `aap`) :
- une ligne par couple (`Action.Titre.Francais`, `Action.Edition`) : code d'action à 4 lettres (LABX, EQPX, IDEX,
  PESA...) et année d'édition ; les projets sont agrégés : `budget_eur` = somme de `Projet.Aide_allouee` des projets
  retenus (aide allouée, PAS l'enveloppe annoncée de l'appel ; NA quand la somme est nulle, édition en cours
  d'allocation) ;
- `aap_id` = `aap_anr_dgpie:<action>:<édition>` ; `titre` = « ANR, action <code> (investissements d'avenir et
  France 2030), édition <année> » : le jeu ne donne que le code, aucun libellé n'est inventé ;
- `financeur` = `ANR` ; `programme` = « Investissements d'avenir et France 2030 (ANR, DGPIE) » ;
- LIMITE : ni date d'ouverture ni date de clôture : `date_ouverture` et `date_cloture` NA ; `annee` = année
  d'édition ; `statut` = `clos` (des projets sont retenus, la sélection est faite) ; `url` = page du jeu ;
- `famille` = `recherche` ; `dispositif_id` : NA ; `beneficiaires_cibles`, `secteurs`, `region_code` : NA ;
  `origine` = `catalogue`.
Jamais lus : résumés, titres et acronymes de projets, DOI : aucun nom de personne n'est conservé.
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from eustrat.http import SourceError, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _aap as a
from . import _common as c

NAME = "aap_anr_dgpie"
FINANCEUR = "ANR"
PROGRAMME = "Investissements d'avenir et France 2030 (ANR, DGPIE)"
REQUIS = ("Action.Edition", "Action.Titre.Francais", "Projet.Aide_allouee")
PAGE = "https://www.data.gouv.fr/datasets/{id}/"


def parse(raw: bytes, source_url: str, sha256: str, dataset_id: str) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), sep=";", dtype=str, encoding="utf-8-sig", usecols=lambda x: x in REQUIS)
    manque = [x for x in REQUIS if x not in d.columns]
    if manque:
        raise SchemaError(f"aap_anr_dgpie : colonnes absentes {manque}.")
    d["annee"] = pd.to_numeric(d["Action.Edition"], errors="coerce")
    d["aide"] = pd.to_numeric(d["Projet.Aide_allouee"], errors="coerce").fillna(0.0)
    d["action"] = d["Action.Titre.Francais"].astype("string").str.strip()
    mauvaise = d["annee"].isna() | d["action"].isna() | (d["action"] == "") | ~d["annee"].between(1990, 2100)
    ecartees = int(mauvaise.sum())
    d = d[~mauvaise]
    g = d.groupby(["action", "annee"], as_index=False).agg(budget=("aide", "sum")).sort_values(["annee", "action"])
    g["annee"] = g["annee"].astype(int)
    out = pd.DataFrame({
        "aap_id": [a.aap_id(NAME, x, y) for x, y in zip(g["action"], g["annee"])],
        "titre": [f"ANR, action {x} (investissements d'avenir et France 2030), édition {y}"
                  for x, y in zip(g["action"], g["annee"])],
        "financeur": FINANCEUR, "programme": PROGRAMME, "famille": "recherche", "dispositif_id": pd.NA,
        "annee": g["annee"].astype("Int64"), "date_ouverture": pd.NaT, "date_cloture": pd.NaT,
        "budget_eur": g["budget"].where(g["budget"] > 0).astype("float64"),
        "beneficiaires_cibles": pd.NA, "secteurs": pd.NA, "region_code": pd.NA,
        "url": PAGE.format(id=dataset_id), "statut": "clos", "origine": "catalogue", "source": NAME,
        "source_url": source_url, "source_sha256": sha256})
    return a.finish(out, ecartees)


def ressource(meta: dict, resource_id: str) -> dict:
    """Ressource CSV « projets » du jeu : par identifiant stable, à défaut par format et titre."""
    res = meta.get("resources") or []
    for r in res:
        if r.get("id") == resource_id:
            return r
    for r in res:
        if str(r.get("format")).lower() == "csv" and "projets" in str(r.get("url", "")).lower() \
                and "partenaires" not in str(r.get("url", "")).lower():
            return r
    raise SourceError("aap_anr_dgpie : ressource CSV « projets » introuvable dans le jeu.")


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    meta = fetch_json(cfg["url"].format(id=cfg["dataset_id"]))
    r = ressource(meta, cfg["resource_id"])
    f = c.download(run, NAME, r["url"], raw_dir, "aap_anr_dgpie_projets.csv")
    df = parse(f.content, r["url"], f.sha256, cfg["dataset_id"])
    a.report_dropped(run, NAME, df)
    return df
