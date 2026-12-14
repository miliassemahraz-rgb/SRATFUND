"""Appels de l'Union européenne (Horizon Europe, Europe numérique, LIFE, Fonds pour l'innovation...) lus dans eu-strat.

Aucune requête réseau : lecture locale de `results/q1/<version>/links.parquet`, la table des appels analysés par
eu-strat (`results/CURRENT` désigne la version ; à défaut, la plus récente), dédoublonnée par `topic_id`
(`calls_summary.parquet` porte les mêmes appels mais sans titre ni adresse). Les appels viennent du portail officiel
Funding & Tenders de la Commission ; réutilisation autorisée par la Commission européenne.
Règles de correspondance (table `aap`) :
- une ligne par `topic_id` (un sujet d'appel = une édition) : `aap_id` = `aap_eu:<topic_id>` ; `titre` = `title` ;
  `financeur` = `Commission européenne` ; `programme` = `programme` (HORIZON, DIGITAL, LIFE, INNOVFUND, EDF...) ;
  `url` = `url` du portail ; `region_code` : NA ; `beneficiaires_cibles` et `secteurs` : NA ;
- `date_ouverture` = `opening_date` ; `annee` = `opening_year` ; `budget_eur` = `budget_eur` (enveloppe du sujet ;
  quand `budget_shared` est vrai, c'est une part de l'enveloppe d'un appel commun) ;
- LIMITE : l'extraction eu-strat ne contient PAS la date de clôture : `date_cloture` NA. `statut` = `a_venir` si
  l'ouverture est postérieure à aujourd'hui, sinon NA (ouvert ou clos, indéterminable sans clôture) ;
- `famille` : préfixe du `topic_id` quand il est net (MSCA, ERC, INFRA, WIDERA, EURATOM : recherche ; EIC : innovation ;
  CL5 : énergie ; DIGITAL : numérique ; LIFE : énergie ; INNOVFUND : industrie_decarbonation), sinon mots-clés sur le
  titre (`autre` si non net) ; `dispositif_id` seulement quand une règle est évidente (MSCA, ERC, EURATOM, EIC
  Accelerator, EIC Pathfinder et Transition, DIGITAL, LIFE, INNOVFUND), sinon NA ;
- `origine` = `catalogue`.
"""
from __future__ import annotations

import hashlib
import io
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from eustrat.http import SourceError
from eustrat.runlog import Run
from frstrat.config import ROOT, settings
from frstrat.schema import SchemaError

from . import _aap as a

NAME = "aap_eu"
FINANCEUR = "Commission européenne"
COLONNES = ["topic_id", "programme", "title", "opening_date", "opening_year", "budget_eur", "url"]
# (motif sur topic_id, famille, dispositif_id) ; première règle qui correspond
REGLES = (
    (r"^HORIZON-MSCA-", "recherche", "horizon_msca"),
    (r"^HORIZON-ERC-", "recherche", "horizon_erc"),
    (r"^HORIZON-EURATOM-|^EURATOM-", "recherche", "euratom"),
    (r"^HORIZON-EIC-\d{4}-ACCELERATOR", "innovation", "horizon_eic_accelerator"),
    (r"^HORIZON-EIC-\d{4}-(PATHFINDER|TRANSITION)", "innovation", "horizon_eic_pathfinder_transition"),
    (r"^HORIZON-EIC-", "innovation", None),
    (r"^HORIZON-(INFRA|WIDERA)-", "recherche", None),
    (r"^HORIZON-CL5-", "energie", None),
    (r"^DIGITAL-", "numerique", "fts_digital_europe"),
    (r"^LIFE-", "energie", "fts_life"),
    (r"^INNOVFUND-", "industrie_decarbonation", "fts_innovation_fund"),
)


def classer(topic_id: str, titre) -> tuple[str, object]:
    for motif, fam, disp in REGLES:
        if re.search(motif, topic_id):
            return fam, (disp if disp else pd.NA)
    return a.famille(titre), pd.NA


def parse(raw: bytes, source_url: str, sha256: str, today: date) -> pd.DataFrame:
    try:
        d = pd.read_parquet(io.BytesIO(raw), columns=COLONNES)     # lecture réduite : titres, dates, enveloppes
    except Exception as e:                                   # Parquet illisible ou colonne absente
        raise SchemaError(f"aap_eu : Parquet illisible ou colonnes absentes ({type(e).__name__}).") from e
    d = d.drop_duplicates("topic_id").copy()
    ouv = pd.to_datetime(d["opening_date"], errors="coerce").astype("datetime64[ns]")
    cl = [classer(str(t), ti) for t, ti in zip(d["topic_id"], d["title"])]
    out = pd.DataFrame({
        "aap_id": [a.aap_id(NAME, t) for t in d["topic_id"]],
        "titre": d["title"].map(a.texte).fillna(d["topic_id"]), "financeur": FINANCEUR, "programme": d["programme"],
        "famille": [x[0] for x in cl], "dispositif_id": pd.Series([x[1] for x in cl], index=d.index, dtype="object"),
        "annee": pd.to_numeric(d["opening_year"], errors="coerce").astype("Int64"),
        "date_ouverture": ouv, "date_cloture": pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]"),
        "budget_eur": pd.to_numeric(d["budget_eur"], errors="coerce").astype("float64"),
        "beneficiaires_cibles": a.vide(d.index), "secteurs": a.vide(d.index), "region_code": a.vide(d.index),
        "url": d["url"], "statut": ["a_venir" if (pd.notna(o) and o.date() > today) else pd.NA for o in ouv],
        "origine": "catalogue", "source": NAME, "source_url": source_url, "source_sha256": sha256})
    out["statut"] = out["statut"].astype("string")
    out["dispositif_id"] = out["dispositif_id"].astype("string")
    return a.finish(out)


def fichier_links(racine: Path | None = None) -> Path:
    """`links.parquet` de la version désignée par `results/CURRENT`, à défaut de la plus récente."""
    r = Path(racine) if racine is not None else ROOT / "results"
    courant = r / "CURRENT"
    if courant.is_file() and courant.read_text(encoding="utf-8").strip():
        p = r / "q1" / courant.read_text(encoding="utf-8").strip() / "links.parquet"
        if p.is_file():
            return p
    cands = sorted(p for p in (r / "q1").glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]/links.parquet"))
    if not cands:
        raise SourceError(f"aap_eu : aucun links.parquet d'eu-strat dans {r / 'q1'}.")
    return cands[-1]


def collect(run: Run, raw_dir: Path, today: date | None = None, racine: Path | None = None) -> pd.DataFrame:
    p = fichier_links(racine)
    raw = p.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    chemin = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)
    run.input(NAME, url=chemin, sha256=sha, bytes=len(raw), colonnes=COLONNES)
    df = parse(raw, chemin, sha, today or datetime.now(timezone.utc).date())
    a.report_dropped(run, NAME, df)
    return df
