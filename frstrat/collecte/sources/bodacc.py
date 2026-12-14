"""BODACC : ouvertures de procédures collectives par année de parution, agrégat national (table `contexte`).

Accès : API explore v2.1 du portail Opendatasoft de la DILA (`bodacc-datadila.opendatasoft.com`, jeu
`annonces-commerciales`, 51,8 M d'annonces). Son `robots.txt` déclare `Disallow: /api/` pour les agents génériques :
c'est un téléchargement ciblé de l'accès officiel du jeu, admis par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`,
« Décision robots.txt »). Conditions tenues ici : une exécution par semaine, UNE seule requête d'agrégation (pas
d'export des annonces, pas de pagination : `total_count` doit tenir dans la réponse), 1 requête/s/hôte, User-Agent
fr-strat. Aucune annonce individuelle, aucun nom ni identifiant de commerçant n'est lu ni stocké : seuls les
comptes par année arrivent dans le brut.

La requête (`records`) :
    select  = year(dateparution) as annee, count(*) as n, max(dateparution) as derniere
    group_by = year(dateparution) as annee
    where   = familleavis="collective" and typeavis="annonce" and dateparution>=date'2018-01-01'
              and jugement like '%"famille": "Jugement d\\'ouverture"%'
Pourquoi cette sélection : la famille « collective » ne contient pas que des ouvertures (dépôts d'états de
créances, plans, clôtures : environ 175 000 annonces en 2024 pour environ 73 000 procédures ouvertes) ; compter toutes
les annonces compterait plusieurs fois la même procédure. Le champ `jugement` est un texte JSON dont la clé `famille`
vaut « Jugement d'ouverture » à l'ouverture d'une procédure (redressement, liquidation, sauvegarde) ; `typeavis` =
`annonce` écarte les annulations et rectificatifs.
Règles de correspondance (table `contexte`, annuel) :
- `indicateur_id` = `bodacc.procedures_collectives`, `valeur` = nombre d'annonces d'ouverture parues dans l'année
  civile (date de PARUTION au BODACC, pas date du jugement : décalage de quelques jours à semaines) ;
- 2018 à l'année en cours. L'année en cours est incomplète : `unite` le dit (« année en cours, incomplète au
  JJ/MM/AAAA », date de la dernière parution lue) ; les années passées ont l'unité sans réserve ;
- `date_publication` = date de la dernière parution lue.
Non retenus : les sous-types (redressement, liquidation, sauvegarde) et les séries par région ou département. Le
sous-type n'existe que dans le texte JSON de `jugement` (pas de champ regroupable) : l'obtenir exigerait une requête
de plus par sous-type ; les régions encombreraient la table de dix-huit séries. National seulement.
Licence : Licence Ouverte (`fr-lo` sur data.gouv.fr, jeu « BODACC » de la DILA, id 559395f1c751df0f51a453b9) ; le champ
`license` des métadonnées du portail Opendatasoft est vide.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError, validate

NAME = "bodacc"
SINCE = 2018
INDICATEUR = "bodacc.procedures_collectives"
UNITE = "ouvertures de procédures collectives (annonces au BODACC)"
WHERE = ('familleavis="collective" and typeavis="annonce" and dateparution>=date\'' + f"{SINCE}-01-01'"
         ' and jugement like \'%"famille": "Jugement d\\\'ouverture"%\'')
PARAMS = {"select": "count(*) as n, max(dateparution) as derniere", "group_by": "year(dateparution) as annee",
          "order_by": "annee", "where": WHERE, "limit": 100}


def parse(raw: bytes, source_url: str, today: date) -> pd.DataFrame:
    try:
        js = json.loads(raw)
        rows = js["results"]
        total = int(js["total_count"])
    except (ValueError, KeyError, TypeError) as e:
        raise SchemaError(f"BODACC : réponse d'agrégation illisible ({type(e).__name__}).") from e
    if total > len(rows):
        raise SchemaError(f"BODACC : {total} groupes annoncés pour {len(rows)} reçus (pas de pagination).")
    d = pd.DataFrame(rows)
    if d.empty or not {"annee", "n", "derniere"} <= set(d.columns):
        raise SchemaError(f"BODACC : champs annee, n, derniere attendus (reçus : {list(d.columns)}).")
    d["annee"] = pd.to_numeric(d["annee"], errors="coerce")
    d["n"] = pd.to_numeric(d["n"], errors="coerce")
    d["derniere"] = pd.to_datetime(d["derniere"], errors="coerce", utc=True).dt.tz_localize(None)
    d = d.dropna(subset=["annee", "n", "derniere"])
    d = d[d["annee"] >= SINCE].drop_duplicates(subset=["annee"]).sort_values("annee")
    if d.empty:
        raise SchemaError(f"BODACC : aucune année depuis {SINCE}.")
    d["annee"] = d["annee"].astype(int)
    derniere = d["derniere"].max()

    def unite(a: int) -> str:
        if a == today.year:
            return f"{UNITE} ; année en cours, incomplète au {derniere:%d/%m/%Y}"
        return UNITE

    df = pd.DataFrame({"indicateur_id": INDICATEUR, "annee": d["annee"].values, "valeur": d["n"].astype(float).values,
                       "unite": [unite(a) for a in d["annee"]], "date_publication": derniere.normalize(),
                       "source_url": source_url})
    return validate(df, CONTEXTE_COLUMNS, "contexte").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = fetch(cfg["url"], params=PARAMS, save_to=Path(raw_dir) / "bodacc_procedures_collectives.json")
    df = parse(f.content, cfg["url"], date.fromisoformat(f.fetched_at[:10]))
    run.input(NAME, url=cfg["url"], sha256=f.sha256, fetched_at=f.fetched_at, colonnes=["annee", "n", "derniere"])
    run.count(f"{NAME}.lignes", len(df))
    return df
