"""Registre de minimis (export CSV data.economie.gouv.fr `aides_minimis`, séparateur « ; », BOM UTF-8).

Accès : export officiel du jeu (une requête). `robots.txt` du portail déclare `Disallow: /api/` ; téléchargement ciblé admis
par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`, « Décision robots.txt »).
Sert au contexte et au ciblage seulement (décision J0) ; une seule année (2026) pour l'instant.
Règles de correspondance (décisions C2) :
- `aide_id` = `minimis:<index>` (colonne `index` du registre, unique).
- `annee` = année de `date_octroi` ; `date_octroi` = cette date.
- `montant_eur` = `montant_esb` (équivalent-subvention brut) et `montant_type` = `esb` toujours, quel que soit
  l'instrument (un prêt est exprimé en équivalent-subvention).
- `siren` = `identifiant_beneficiaire` s'il a exactement 9 chiffres (28 210 sur 28 259) ; sinon NA.
  Les entrepreneurs individuels sont masqués plus tard (C4) ; aucun nom n'est conservé ici.
- `dispositif_source` = `regime` (Minimis, Minimis_SIEG, Minimis_Peche) ; `instrument` = `instrument_aide` ;
  `naf` = `secteur_aide` sans la lettre de section (« F.43.12 » -> « 43.12 » ; une lettre seule « K » est
  conservée telle quelle, c'est une section NACE) ; `beneficiaire_type` : NA (pas de forme juridique ;
  Sirene en C3) ; `objectif` : NA ; `region_code` : NA (seule la commune est donnée).
- Lignes sans montant ou à montant négatif : écartées (comptées dans `attrs['dropped']`).
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c

NAME = "minimis"


def _naf(v):
    if pd.isna(v):
        return pd.NA
    s = str(v).strip()
    return s[2:] if len(s) > 2 and s[1] == "." and s[0].isalpha() else s


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), sep=";", dtype=str, encoding="utf-8-sig")
    date = pd.to_datetime(d["date_octroi"], errors="coerce")
    out = pd.DataFrame({
        "aide_id": NAME + ":" + d["index"].astype(str),
        "source": NAME,
        "dispositif_source": d["regime"],
        "annee": date.dt.year,
        "date_octroi": date,
        "montant_eur": pd.to_numeric(d["montant_esb"], errors="coerce"),
        "montant_type": "esb",
        "siren": d["identifiant_beneficiaire"].map(c.siren_from),
        "naf": d["secteur_aide"].map(_naf),
        "instrument": d["instrument_aide"],
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out, dropped = c.keep_valid_amounts(out)
    bad_date = out["annee"].isna()
    dropped += int(bad_date.sum())
    return c.finish(out[~bad_date], dropped)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    url = settings()["collecte"]["sources"][NAME]["url"]
    f = c.download(run, NAME, url, raw_dir, "minimis_aides.csv")
    df = parse(f.content, url, f.sha256)
    c.report_dropped(run, NAME, df)
    return df
