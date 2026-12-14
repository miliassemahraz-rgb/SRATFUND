"""Aides et appels à projets de la Région Île-de-France (catalogue du site iledefrance.fr, data.gouv, Licence Ouverte 2.0).

Accès : export CSV officiel du jeu `aides-appels-a-projets` du portail data.iledefrance.fr (ressource listée sur
data.gouv.fr, jeu 5ee1acbe92bb5d9e13179ef2). `robots.txt` du portail déclare `Disallow: /api/` : téléchargement
ciblé admis par la décision du 14/12/2026 (`frstrat/docs/SOURCES.md`, « Décision robots.txt ») ; UNE requête par
semaine. Environ 360 fiches, dont 267 avec une date d'ouverture ou de clôture.
Règles de correspondance (table `aap`) :
- périmètre : une fiche est un appel (une édition) quand elle porte une `Date ouverture` ou une `Date clôture` ;
  les aides permanentes, sans aucune de ces dates, sont écartées et comptées. Dates converties en date locale
  Europe/Paris (le portail les exporte en UTC : `2021-02-03T23:00Z` = 4 février) ;
- `aap_id` = `aap_idf:<Réf administrative>:<AAAA-MM de l'ouverture>` (`sans-date` si seule la clôture existe) : une
  réouverture à une autre date crée une nouvelle édition ; une correction de jour dans le même mois n'en crée pas ;
- `titre` = `Nom de l'aide / de la démarche` ; `financeur` = `Région Île-de-France` ; `programme` : NA ;
  `beneficiaires_cibles` = `Qui peut en bénéficier / publics` ; `secteurs` = `Thèmes` (et `Mots clés`) ;
  `url` = `Lien vers le portail iledefrance.fr` ; `region_code` = `11` ; `budget_eur` : NA (aucune enveloppe dans
  le jeu) ; `annee` = année de l'ouverture (à défaut de la clôture) ;
- `date_ouverture` / `date_cloture` = `Date ouverture` / `Date clôture` ; `statut` : voir `_aap.statut` ; une fiche
  ouverte sans date de clôture est tenue pour `ouvert` (le catalogue est le flux du site : une fiche publiée est
  active) ; hypothèse documentée ;
- `Date début future campagne` : quand elle est postérieure à aujourd'hui et à l'ouverture, une seconde ligne
  `a_venir` (édition annoncée, sans clôture) est créée ;
- `famille` : mots-clés sur titre, thèmes et mots clés (`_aap.famille`) ; `dispositif_id` : NA (aucune règle évidente) ;
- `origine` = `catalogue`.
Jamais lues : les colonnes de contact (`Infos pratiques - Contact`) et les textes libres : aucun nom ni courriel de
personne n'est conservé.
"""
from __future__ import annotations

import io
from datetime import date
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _aap as a
from . import _common as c

NAME = "aap_idf"
FINANCEUR = "Région Île-de-France"
REQUIS = ("Réf administrative (ID)", "Nom de l'aide / de la démarche", "Date ouverture", "Date clôture",
          "Date début future campagne", "Thèmes", "Lien vers le portail iledefrance.fr")
UTILES = REQUIS + ("Mots clés", "Qui peut en bénéficier / publics")


def parse(raw: bytes, source_url: str, sha256: str, today: date) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), sep=";", dtype=str, encoding="utf-8-sig", usecols=lambda x: x in UTILES)
    manque = [x for x in REQUIS if x not in d.columns]
    if manque:
        raise SchemaError(f"aap_idf : colonnes absentes {manque}.")
    for x in UTILES:
        if x not in d.columns:
            d[x] = pd.NA
    ouv = a.dates_paris(d["Date ouverture"])
    clo = a.dates_paris(d["Date clôture"])
    futur = a.dates_paris(d["Date début future campagne"])
    ecartees = int((ouv.isna() & clo.isna() & ~(futur > pd.Timestamp(today))).sum())
    garde = ouv.notna() | clo.notna() | (futur > pd.Timestamp(today))
    d, ouv, clo, futur = d[garde], ouv[garde], clo[garde], futur[garde]
    titre = d["Nom de l'aide / de la démarche"].map(a.texte)
    themes = d["Thèmes"].map(a.texte)
    cles = d["Mots clés"].map(a.texte)
    secteurs = themes.where(cles.isna(), themes.fillna("") + " ; " + cles.fillna(""))

    def lignes(o, c_, suffixe):
        mois = o.dt.strftime("%Y-%m").where(o.notna(), "sans-date")
        return pd.DataFrame({
            "aap_id": [a.aap_id(NAME, r, m) for r, m in zip(d["Réf administrative (ID)"].astype(str), mois)],
            "titre": titre, "financeur": FINANCEUR, "programme": a.vide(d.index),
            "famille": [a.famille(t, th, k) for t, th, k in zip(titre, themes, cles)],
            "dispositif_id": a.vide(d.index), "annee": o.dt.year.fillna(c_.dt.year).astype("Int64"),
            "date_ouverture": o, "date_cloture": c_, "budget_eur": float("nan"),
            "beneficiaires_cibles": d["Qui peut en bénéficier / publics"].map(a.texte),
            "secteurs": secteurs, "region_code": "11",
            "url": d["Lien vers le portail iledefrance.fr"],
            "statut": [a.statut(x, y, today, sans_cloture="ouvert") for x, y in zip(o, c_)],
            "origine": "catalogue", "source": NAME, "source_url": source_url, "source_sha256": sha256})

    principales = lignes(ouv, clo, "")
    principales = principales[ouv.notna() | clo.notna()]
    # édition annoncée : début de la future campagne postérieur à aujourd'hui et au mois de l'ouverture connue
    nouvelle = futur.notna() & (futur > pd.Timestamp(today)) & (ouv.isna() | (futur.dt.to_period("M") > ouv.dt.to_period("M")))
    avenir = lignes(futur, pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns]"), "")[nouvelle]
    out = pd.concat([principales, avenir], ignore_index=True)
    out["statut"] = out["statut"].astype("string")
    out = out.drop_duplicates("aap_id", keep="first")
    return a.finish(out, ecartees)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    f = c.download(run, NAME, cfg["url"], raw_dir, "aap_idf.csv", params={"use_labels": "true"})
    df = parse(f.content, cfg["url"], f.sha256, date.fromisoformat(f.fetched_at[:10]))
    a.report_dropped(run, NAME, df)
    return df
