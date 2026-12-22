"""Eurostat (API de diffusion, JSON-stat 2.0) : séries annuelles longues, table `contexte_long` (HF-97, statut : expérience).

Jeux (filtres qui ne laissent QU'UNE série annuelle, sinon `SchemaError`) : `gov_10a_exp` (subventions D3 des administrations
publiques, toutes fonctions), `gov_10a_main` (subventions D3PAY des administrations publiques), `gba_nabsfin07` (crédits budgétaires
publics de R&D, total), `prc_hicp_aind` (indice des prix à la consommation harmonisé, moyenne annuelle, base 2015 = 100). Depuis 1990
quand le jeu le permet. `MIO_EUR` est converti en euros ; l'unité d'origine est gardée dans `unite_source`. Délai de publication
prudent : un an après la fin de l'année (les jeux de comptes publics paraissent en octobre de l'année suivante).
Licence : réutilisation autorisée par la Commission européenne (CC BY 4.0).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import CONTEXTE_LONG_COLUMNS, SchemaError, validate

NAME = "eurostat_long"
MULTIPLICATEURS = {"MIO_EUR": (1e6, "euros courants", 6)}


def parse(js: dict, cfg: dict, source_url: str, depuis: int = 1990) -> pd.DataFrame:
    dims, sizes = js.get("id") or [], js.get("size") or []
    if not dims or dims[-1] != "time" or any(n != 1 for n in sizes[:-1]):
        raise SchemaError(f"Eurostat {cfg['jeu']} : le jeu ne renvoie pas une série annuelle unique (dimensions {dict(zip(dims, sizes))}).")
    unit_dim = js["dimension"].get("unit", {}).get("category", {}).get("label", {})
    u_src = next(iter(js["dimension"].get("unit", {}).get("category", {}).get("index", {}) or {}), None) or cfg.get("unite_source") or ""
    facteur, unite, mult = MULTIPLICATEURS.get(u_src, (1.0, cfg.get("unite") or next(iter(unit_dim.values()), ""), 0))
    pub = pd.to_datetime(js.get("updated"), utc=True, errors="coerce")
    pub = pub.tz_convert(None) if pd.notna(pub) else pd.NaT
    rows = []
    for t, pos in js["dimension"]["time"]["category"]["index"].items():
        v = js.get("value", {}).get(str(pos))
        if v is None or not str(t).isdigit() or int(t) < depuis:
            continue
        rows.append({"periode": str(t), "annee": int(t), "frequence": "A", "fin_periode": pd.Timestamp(int(t), 12, 31),
                     "valeur": float(v) * facteur, "statut_observation": (js.get("status") or {}).get(str(pos), "A")})
    if not rows:
        raise SchemaError(f"Eurostat {cfg['jeu']} : aucune valeur annuelle depuis {depuis}.")
    d = pd.DataFrame(rows)
    d.insert(0, "serie_id", f"eurostat.{cfg['jeu']}.{cfg['id']}")
    d["source"], d["jeu"], d["libelle"] = NAME, cfg["jeu"], cfg["libelle"]
    d["unite"], d["unite_source"], d["multiplicateur_source"] = unite, u_src, mult
    d["base"], d["rupture_base"] = cfg.get("base"), cfg.get("rupture_base")
    d["serie_arretee"], d["usage_modele"] = False, bool(cfg.get("usage_modele", False))
    d["delai_publication_jours"] = int(cfg["delai_publication_jours"])
    d["date_publication"], d["source_url"] = pub, source_url
    return validate(d, CONTEXTE_LONG_COLUMNS, "contexte_long").reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    import json
    cfg = settings()["collecte"]["sources"][NAME]
    frames = []
    for sc in cfg["series"]:
        params = {"geo": cfg.get("geo", "FR"), "sinceTimePeriod": str(cfg.get("depuis", 1990)), "format": "JSON", "lang": "EN", **sc["filtres"]}
        f = fetch(f"{cfg['url']}/{sc['jeu']}", params=params, save_to=Path(raw_dir) / f"eurostat_long_{sc['jeu']}.json")
        url = f"{cfg['url']}/{sc['jeu']}"
        df = parse(json.loads(f.content), sc, url, int(cfg.get("depuis", 1990)))
        run.input(f"{NAME}.{sc['jeu']}", url=url, sha256=f.sha256, fetched_at=f.fetched_at, colonnes=["time", "value"])
        run.count(f"{NAME}.{sc['jeu']}.lignes", len(df))
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
