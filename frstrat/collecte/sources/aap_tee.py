"""Dispositifs d'aides à la transition écologique des entreprises avec fenêtre de dépôt (ADEME, Bpifrance, régions...).

Accès : jeu data.gouv `Catalogue des dispositifs d'aides à la transition écologique pour les entreprises` (start-up
d'État Transition écologique des entreprises, id 6859c780b3bad4fe6445a50e, Licence Ouverte 2.0, mise à jour
irrégulière). L'adresse de la ressource CSV change à chaque mise à jour (horodatage dans le chemin) : une requête
de métadonnées sur l'API data.gouv la résout (identifiant de ressource stable), puis UN téléchargement (0,7 Mo) sur
static.data.gouv.fr (`robots.txt` restrictif : téléchargement ciblé d'une ressource listée sur data.gouv.fr, admis par
la décision du 14/12/2026, `frstrat/docs/SOURCES.md`, « Décision robots.txt »). Une exécution par semaine,
1 requête/s/hôte. C'est le seul jeu officiel ouvert, avec dates, qui couvre ADEME et
Bpifrance (leurs propres catalogues d'appels n'ont pas de jeu ouvert daté : voir `SOURCES.md`).
Règles de correspondance (table `aap`) :
- périmètre : les fiches qui portent une `date_cloture` (fenêtre de dépôt connue) ; les autres sont des dispositifs
  permanents, écartées et comptées (la `date_ouverture` d'un dispositif permanent est sa date de lancement, pas celle
  d'un appel) ;
- `aap_id` = `aap_tee:<id de la fiche>:<année de la clôture>` ; `titre` = `titre` ; `financeur` = premier porteur
  (`porteurs`, JSON de personnes morales : nom, SIREN, rôles) en forme courte (ADEME, Bpifrance, Région X...), à
  défaut « Mission transition écologique » ; `programme` = NA ; `beneficiaires_cibles` = `cibles` ;
  `secteurs` : NA ; `url` = `url_source` sans paramètres de suivi ; `budget_eur` : NA ;
- `date_ouverture` / `date_cloture` converties en date Europe/Paris ; `annee` = année de l'ouverture, à défaut de la
  clôture ; `statut` : voir `_aap.statut` ;
- `region_code` = code région de `eligibilite_geographique` quand une seule région (« REG-76 ») est listée, sinon NA ;
- `famille` : mots-clés sur titre et promesse ; `dispositif_id` : NA ; `origine` = `catalogue`.
Jamais lus : `description` et `eligibilite` (textes libres).
"""
from __future__ import annotations

import io
import json
import re
from datetime import date
from pathlib import Path

import pandas as pd

from eustrat.http import SourceError, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _aap as a
from . import _common as c

NAME = "aap_tee"
DEFAUT = "Mission transition écologique"
ACRONYMES = {"CCI", "CMA", "APCM", "ADEME"}
PETITS_MOTS = {"de", "des", "du", "et", "la", "le", "en"}
REQUIS = ("id", "titre", "porteurs", "date_ouverture", "date_cloture", "url_source")
UTILES = REQUIS + ("promesse", "cibles", "eligibilite_geographique")


def financeur(porteurs) -> str:
    """Premier porteur en forme courte ; JSON illisible ou vide : « Mission transition écologique »."""
    try:
        liste = json.loads(porteurs) if isinstance(porteurs, str) else []
    except ValueError:
        liste = []
    noms = [str(p.get("nom") or "").strip() for p in liste if isinstance(p, dict)]
    nom = next((n for n in noms if n), "")
    if not nom:
        return DEFAUT
    up = nom.upper()
    if "ADEME" in up:
        return "ADEME"
    if "BPIFRANCE" in up:
        return "Bpifrance"
    if up.startswith("MINISTERE ") and "TRANSITION ECOLOGIQUE" in up:
        return "Ministère de la Transition écologique"
    if up.startswith("REGION "):
        return "Région " + nom[7:].title()
    nom = re.sub(r"\s*\([^)]*\)", "", nom).strip()                  # « CMA FRANCE (APCM) » -> « CMA FRANCE »
    mots = [m if m in ACRONYMES else m.lower() if m.lower() in PETITS_MOTS else m.capitalize()
            for m in nom.upper().replace(",", "").split()]
    return " ".join(mots)


def _region(v) -> object:
    m = re.findall(r"REG-(\d{2})", str(v)) if isinstance(v, str) else []
    return m[0] if len(set(m)) == 1 else pd.NA


def parse(raw: bytes, source_url: str, sha256: str, today: date) -> pd.DataFrame:
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8-sig", usecols=lambda x: x in UTILES)
    manque = [x for x in REQUIS if x not in d.columns]
    if manque:
        raise SchemaError(f"aap_tee : colonnes absentes {manque}.")
    for x in UTILES:
        if x not in d.columns:
            d[x] = pd.NA
    ouv = a.dates_paris(d["date_ouverture"])
    clo = a.dates_paris(d["date_cloture"])
    garde = clo.notna() & d["id"].notna() & d["titre"].notna()
    ecartees = int((~garde).sum())
    d, ouv, clo = d[garde], ouv[garde], clo[garde]
    titre = d["titre"].map(a.texte)
    out = pd.DataFrame({
        "aap_id": [a.aap_id(NAME, i, y) for i, y in zip(d["id"], clo.dt.year)],
        "titre": titre, "financeur": d["porteurs"].map(financeur), "programme": a.vide(d.index),
        "famille": [a.famille(t, p) for t, p in zip(titre, d["promesse"])], "dispositif_id": a.vide(d.index),
        "annee": ouv.dt.year.fillna(clo.dt.year).astype("Int64"), "date_ouverture": ouv, "date_cloture": clo,
        "budget_eur": float("nan"), "beneficiaires_cibles": d["cibles"].map(a.texte), "secteurs": a.vide(d.index),
        "region_code": d["eligibilite_geographique"].map(_region),
        "url": d["url_source"].astype("string").str.split("?").str[0],
        "statut": [a.statut(x, y, today) for x, y in zip(ouv, clo)],
        "origine": "catalogue", "source": NAME, "source_url": source_url, "source_sha256": sha256})
    out["statut"] = out["statut"].astype("string")
    out = out.drop_duplicates("aap_id", keep="first")
    return a.finish(out, ecartees)


def ressource(meta: dict, resource_id: str) -> dict:
    res = meta.get("resources") or []
    for r in res:
        if r.get("id") == resource_id:
            return r
    for r in res:
        if str(r.get("format")).lower() == "csv" and r.get("type", "main") == "main":
            return r
    raise SourceError("aap_tee : ressource CSV introuvable dans le jeu.")


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    meta = fetch_json(cfg["url"].format(id=cfg["dataset_id"]))
    r = ressource(meta, cfg["resource_id"])
    f = c.download(run, NAME, r["url"], raw_dir, "aap_tee.csv")
    df = parse(f.content, r["url"], f.sha256, date.fromisoformat(f.fetched_at[:10]))
    a.report_dropped(run, NAME, df)
    return df
