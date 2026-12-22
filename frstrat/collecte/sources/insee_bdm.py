"""INSEE BDM : séries économiques longues (SDMX XML, sans jeton), table `contexte_long` (HF-97, statut : expérience).

Une requête par série (`/data/SERIES_BDM/<idbank>`, 1 requête/s/hôte). Une ligne par série × période (mensuelle, trimestrielle ou
annuelle), depuis `depuis` (1990 par défaut) :
- `valeur` = `OBS_VALUE` × 10^`UNIT_MULT` quand l'unité de la série est monétaire (« EUROS », « EUROS_COURANTS ») : la valeur est alors
  exprimée en euros, jamais en « millions » ou « milliards » selon la série ; sinon `UNIT_MULT` est appliqué tel quel (indice, solde,
  pourcentage, nombre). `unite` dit l'unité obtenue, `unite_source` et `multiplicateur_source` gardent celles de l'INSEE ;
- `base` et `rupture_base` : base de comptabilité ou d'indice de la série (CNA-2020, base 100 en 2021…) et note de rupture déclarée dans
  `config/fr/settings.yaml` (les séries de bases différentes ne sont jamais concaténées) ;
- `delai_publication_jours` : délai prudent entre la fin de la période et sa disponibilité, lu par `forecast.contexte_long` pour qu'une
  prévision à une date d'origine n'utilise que des valeurs publiées avant elle (aucune fuite d'information) ;
- `serie_arretee` : l'INSEE a arrêté la série (titre « Série arrêtée ») ; elle est collectée mais n'entre pas dans les modèles.
Licence : Licence Ouverte 2.0 / données publiques de l'INSEE.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_LONG_COLUMNS, SchemaError, validate

NAME = "insee_bdm"
MONETAIRES = {"EUROS": "euros courants", "EUROS_COURANTS": "euros courants"}
UNITES = {"SO": "sans unité (indice ou solde d'opinion)", "POURCENT": "pourcentage", "UNITE": "nombre"}
_TRIM = re.compile(r"^(\d{4})-Q([1-4])$")
_MOIS = re.compile(r"^(\d{4})-(\d{2})$")
_AN = re.compile(r"^\d{4}$")


def fin_periode(periode: str) -> tuple[pd.Timestamp, int, str]:
    """(dernier jour de la période, année, fréquence A/T/M) d'un `TIME_PERIOD` SDMX."""
    if _AN.match(periode):
        return pd.Timestamp(int(periode), 12, 31), int(periode), "A"
    m = _TRIM.match(periode)
    if m:
        a, q = int(m.group(1)), int(m.group(2))
        return pd.Timestamp(a, 3 * q, 1) + pd.offsets.MonthEnd(0), a, "T"
    m = _MOIS.match(periode)
    if m:
        a, mo = int(m.group(1)), int(m.group(2))
        return pd.Timestamp(a, mo, 1) + pd.offsets.MonthEnd(0), a, "M"
    raise SchemaError(f"INSEE BDM : période illisible « {periode} ».")


def parse(raw: bytes, cfg: dict, source_url: str, depuis: int = 1990) -> pd.DataFrame:
    """Table `contexte_long` d'une série ; `cfg` : entrée de `collecte.sources.insee_bdm.series` (id, libelle, base, rupture_base, ...)."""
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise SchemaError(f"INSEE BDM {cfg['id']} : XML illisible ({e}).") from e
    series = [e for e in root.iter() if e.tag.rsplit("}", 1)[-1] == "Series"]
    if len(series) != 1:
        raise SchemaError(f"INSEE BDM {cfg['id']} : une série attendue, {len(series)} trouvée(s).")
    s = series[0]
    if s.get("IDBANK") not in (None, str(cfg["id"])):
        raise SchemaError(f"INSEE BDM : identifiant reçu {s.get('IDBANK')} différent de celui demandé {cfg['id']}.")
    mult = int(s.get("UNIT_MULT") or 0)
    u_src = s.get("UNIT_MEASURE") or ""
    monetaire = u_src in MONETAIRES
    facteur = 10.0 ** mult          # monétaire : la valeur devient des euros ; sinon la valeur de la série, multiplicateur appliqué
    unite = MONETAIRES.get(u_src) or UNITES.get(u_src) or u_src.lower()
    titre = s.get("TITLE_FR") or ""
    pub = pd.to_datetime(s.get("LAST_UPDATE"), errors="coerce")
    lignes = []
    for o in s:
        if o.tag.rsplit("}", 1)[-1] != "Obs" or o.get("OBS_VALUE") in (None, ""):
            continue
        fin, an, fr = fin_periode(o.get("TIME_PERIOD"))
        if an < depuis:
            continue
        lignes.append({"periode": o.get("TIME_PERIOD"), "annee": an, "frequence": fr, "fin_periode": fin,
                       "valeur": float(o.get("OBS_VALUE")) * facteur, "statut_observation": o.get("OBS_STATUS")})
    if not lignes:
        raise SchemaError(f"INSEE BDM {cfg['id']} : aucune observation depuis {depuis}.")
    d = pd.DataFrame(lignes)
    d.insert(0, "serie_id", f"insee.bdm.{cfg['id']}")
    d["source"], d["jeu"], d["libelle"] = NAME, "SERIES_BDM", cfg.get("libelle") or titre
    d["unite"], d["unite_source"], d["multiplicateur_source"] = unite, u_src, mult
    d["base"], d["rupture_base"] = cfg.get("base"), cfg.get("rupture_base")
    d["serie_arretee"] = bool("arrêtée" in titre.lower() or cfg.get("serie_arretee"))
    d["usage_modele"] = bool(cfg.get("usage_modele", False)) and not d["serie_arretee"].iloc[0]
    d["delai_publication_jours"] = int(cfg["delai_publication_jours"])
    d["date_publication"], d["source_url"] = pub, source_url
    return validate(d, CONTEXTE_LONG_COLUMNS, "contexte_long").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    frames = []
    for sc in cfg["series"]:
        url = f"{cfg['url'].rstrip('/')}/{sc['id']}"
        f = fetch(url, save_to=Path(raw_dir) / f"insee_bdm_{sc['id']}.xml")
        df = parse(f.content, sc, url, int(cfg.get("depuis", 1990)))
        run.input(f"{NAME}.{sc['id']}", url=url, sha256=f.sha256, fetched_at=f.fetched_at, colonnes=["TIME_PERIOD", "OBS_VALUE"])
        run.count(f"{NAME}.{sc['id']}.lignes", len(df))
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
