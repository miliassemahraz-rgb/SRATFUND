"""Caisse des Dépôts (Banque des Territoires) : plan de relance, réalisé financier cumulé (table `contexte`).

Nom hérité du plan C6 (« lauréats ») : la sonde du catalogue `opendata.caissedesdepots.fr` (14/12/2026, une requête,
six jeux trouvés par `laureat`, `France 2030`, `relance`) n'a trouvé AUCUN jeu de lauréats avec montant ET identifiant
(SIREN/SIRET) ; rien n'est donc ajouté à `aides` (voir `frstrat/docs/SOURCES.md` § 8.10). Reste un jeu agrégé sans
bénéficiaire, retenu comme contexte : `plan-de-relance-volets-geres-par-la-bdt` (90 lignes, Licence Ouverte 2.0,
mis à jour le 04/02/2025) = montant réalisé CUMULÉ de chaque volet du plan de relance géré par la Banque des Territoires,
relevé à chaque fin de trimestre, du T4 2020 au T4 2023 (plan terminé : série figée).

Accès : export CSV du jeu sur le portail Opendatasoft, API officielle documentée du portail. Son `robots.txt` déclare
`Disallow: /api/` : téléchargement ciblé admis par la décision du 14/12/2026 (`SOURCES.md`, « Décision robots.txt ») :
une exécution par semaine, UNE requête (export du jeu entier, aucune pagination ni énumération), 1 requête/s/hôte,
User-Agent fr-strat.
Colonnes lues : `annee_1` (année), `trimestre` (1 à 4), `volets`, `montant_meur` (M€ cumulés). Séparateur « ; », BOM.
Règles de correspondance (table `contexte`, annuel) :
- `indicateur_id` = `cdc.plan_relance_realise`, `valeur` = somme sur les volets du montant cumulé au 4e trimestre de
  l'année (état au 31 décembre, en M€) ; un cumul s'additionne entre volets, pas entre années ;
- une année est retenue seulement si son 4e trimestre existe et couvre les mêmes volets que l'année la plus complète
  (sinon la somme passerait pour une baisse) ;
- `unite` = « M€ cumulés au 31 décembre (réalisé du plan de relance, Banque des Territoires, tous volets) » ;
  `date_publication` vide (le CSV n'en porte pas).
Non retenus : les jeux « Démonstrateurs ville durable » (`liste-des-laureats`, `dvd_filtres`, 39 lauréats avec montants
engagés mais bénéficiaires nommés sans identifiant), l'AMI « transitions agricoles et alimentaires »
(`v0_ami-france-2030-dtaa-copie`, 155 projets sans montant ni identifiant), `mesuresphares_ind_extrafi` (indicateurs
hétérogènes, libellés variables) et `pdr_mesures_phares_regions` (sous-ensemble régional de quatre mesures, 6 Mo avec
géométries : même réalisé, périmètre plus étroit).
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError, validate

NAME = "cdc_laureats"
INDICATEUR = "cdc.plan_relance_realise"
UNITE = "M€ cumulés au 31 décembre (réalisé du plan de relance, Banque des Territoires, tous volets)"
COLONNES = ("annee_1", "trimestre", "volets", "montant_meur")


def parse(raw: bytes, source_url: str) -> pd.DataFrame:
    try:
        d = pd.read_csv(io.BytesIO(raw), sep=";", dtype=str, encoding="utf-8-sig")
    except (ValueError, pd.errors.ParserError) as e:
        raise SchemaError(f"CDC : CSV illisible ({e}).") from e
    d.columns = [str(c).lstrip("﻿").strip() for c in d.columns]
    manque = [c for c in COLONNES if c not in d.columns]
    if manque:
        raise SchemaError(f"CDC : colonnes attendues absentes : {manque} (reçues : {list(d.columns)}).")
    d = d.assign(annee=pd.to_numeric(d["annee_1"], errors="coerce"), t=pd.to_numeric(d["trimestre"], errors="coerce"),
                 m=pd.to_numeric(d["montant_meur"], errors="coerce")).dropna(subset=["annee", "t", "m", "volets"])
    t4 = d[d["t"] == 4].drop_duplicates(subset=["annee", "volets"])
    if t4.empty:
        raise SchemaError("CDC : aucun 4e trimestre dans le jeu.")
    nb = t4.groupby("annee")["volets"].nunique()
    ref = set(t4[t4["annee"] == nb.idxmax()]["volets"]) if nb.max() else set()
    ok = [a for a in nb.index if set(t4[t4["annee"] == a]["volets"]) == ref]
    g = t4[t4["annee"].isin(ok)].groupby("annee")["m"].sum()
    if g.empty:
        raise SchemaError("CDC : aucune année complète (mêmes volets au 4e trimestre).")
    df = pd.DataFrame({"indicateur_id": INDICATEUR, "annee": g.index.astype(int), "valeur": g.astype(float).values,
                       "unite": UNITE, "date_publication": pd.NaT, "source_url": source_url})
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = fetch(cfg["url"], save_to=Path(raw_dir) / "cdc_plan_relance_volets.csv")
    df = parse(f.content, cfg["url"])
    run.input(NAME, url=cfg["url"], sha256=f.sha256, fetched_at=f.fetched_at, colonnes=list(COLONNES))
    run.count(f"{NAME}.lignes", len(df))
    return df
