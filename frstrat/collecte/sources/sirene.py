"""Sirene via l'API ouverte recherche-entreprises : incrémental, cache JSON par SIREN.

Chaque SIREN a un fichier `<cache_dir>/<siren>.json` = {"fetched": date, "row": ligne ENTREPRISES_COLUMNS}.
Un SIREN absent du cache ou plus vieux que `cache_jours` (90) est redemandé, au plus `max_new` par exécution
(jamais vus d'abord, puis les plus anciens). Un SIREN que l'API ne renvoie pas est enregistré avec des champs NA
pour ne pas être redemandé avant l'échéance.

Robustesse et politesse (HF-81) :
- chaque SIREN est écrit sur disque dès sa réponse (fichier temporaire puis remplacement) : une coupure ne perd jamais les
  SIREN déjà obtenus, et la semaine suivante reprend où celle-ci s'est arrêtée ;
- une erreur réseau (connexion coupée, 5xx) est reprise par requête, au plus `REPRISES` fois, avec une attente croissante
  (`ATTENTE_S` puis doublée) ; si elle persiste, la collecte s'arrête proprement (`sirene_arret` = « reseau ») ;
- 429, 403 ou 401 : arrêt immédiat et propre (`sirene_arret` = le code), jamais de contournement ; reprise la semaine suivante ;
- 1 requête par seconde et par hôte et User-Agent du projet : assurés par `eustrat.http` ;
- ordre de résolution : jamais vus avant périmés ; dans chaque groupe, par priorité décroissante (`scores_priorite`) ;
- plafond hebdomadaire `max_new` (option `--sirene-max`, réglage `max_par_semaine`) : inchangé.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Mapping

import pandas as pd
import requests

from eustrat.http import SourceError, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import ENTREPRISES_COLUMNS, validate

NAME = "sirene"
CACHE_DAYS = 90
REPRISES = 3         # reprises d'une requête après une erreur réseau (en plus de celles de eustrat.http)
ATTENTE_S = 30.0     # attente avant la première reprise ; doublée à chaque reprise
FENETRE_ANNEES = 5   # années complètes prises en compte pour le score de priorité (comme la pertinence)


def _s(v):
    return None if v is None or v == "" else str(v)


def parse_result(js: dict) -> dict:
    nj = _s(js.get("nature_juridique"))
    return {
        "siren": _s(js.get("siren")),
        "naf": _s(js.get("activite_principale")),
        "section_naf": _s(js.get("section_activite_principale")),
        "tranche_effectif": _s(js.get("tranche_effectif_salarie")),
        "categorie": _s(js.get("categorie_entreprise")),
        "region_code": _s((js.get("siege") or {}).get("region")),
        "date_creation": _s(js.get("date_creation")),
        "nature_juridique": nj,
        "personne_physique": None if nj is None else nj.startswith("1"),   # None = inconnu (masqué en aval)
    }


def _empty_row(siren: str) -> dict:
    return {**{k: None for k in ENTREPRISES_COLUMNS}, "siren": siren}


def _default_fetch(siren: str) -> dict:
    return fetch_json(settings()["collecte"]["sources"][NAME]["url"], params={"q": siren})


def _read(p: Path) -> dict | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        date.fromisoformat(d["fetched"])
        return d
    except (OSError, ValueError, KeyError, TypeError):
        return None   # cache illisible : redemandé


def _ecrire(p: Path, contenu: dict) -> None:
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(contenu, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _nature_erreur(e: Exception) -> str | None:
    """« reseau » (à reprendre), le code HTTP 429/403/401 (arrêt sans contournement), None (erreur inattendue : remontée)."""
    if isinstance(e, requests.RequestException):
        return "reseau"
    if isinstance(e, SourceError):
        m = re.search(r"HTTP (\d{3})", str(e))
        if m is None:
            return "reseau" if "réseau" in str(e) else None
        code = int(m.group(1))
        if code in (429, 403, 401):
            return str(code)
        return "reseau" if code >= 500 else None
    return None


def _demander(fetch: Callable[[str], dict], siren: str, sleep: Callable[[float], None]) -> dict | str:
    """Réponse de l'API, ou la cause d'arrêt (« reseau », « 429 », « 403 », « 401 ») après les reprises permises."""
    attente = ATTENTE_S
    for essai in range(REPRISES + 1):
        try:
            return fetch(siren)
        except Exception as e:
            cause = _nature_erreur(e)
            if cause is None:
                raise
            if cause != "reseau" or essai == REPRISES:
                return cause
            sleep(attente)
            attente *= 2
    return "reseau"   # inatteignable


def update(run: Run, sirens: set[str], cache_dir: Path, max_new: int, today: date,
           fetch: Callable[[str], dict] | None = None, priorite: Mapping[str, tuple] | None = None,
           sleep: Callable[[float], None] = time.sleep) -> pd.DataFrame:
    """Interroge au plus `max_new` SIREN absents ou périmés du cache, dans l'ordre : jamais vus avant périmés, puis
    `priorite[siren]` croissant (voir `scores_priorite`), puis ancienneté, puis SIREN. S'arrête proprement sur une coupure
    prolongée ou un refus (`sirene_arret`) ; le cache déjà écrit est toujours renvoyé."""
    fetch = fetch or _default_fetch
    priorite = priorite or {}
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    limit = today - timedelta(days=CACHE_DAYS)
    todo = []   # (jamais vu ? 0 : 1, priorité, date de collecte, siren)
    for s in sorted(sirens):
        d = _read(cache_dir / f"{s}.json")
        if d is None:
            todo.append((0, priorite.get(s, (3, 0.0)), "", s))
        elif date.fromisoformat(d["fetched"]) < limit:
            todo.append((1, priorite.get(s, (3, 0.0)), d["fetched"], s))
    todo.sort()
    faits, arret = 0, None
    for _, _, _, s in todo[:max(max_new, 0)]:
        rep = _demander(fetch, s, sleep)
        if isinstance(rep, str):
            arret = rep
            run.warn(f"Sirene : arrêt après {faits} SIREN résolus cette semaine ({'coupure réseau persistante' if rep == 'reseau' else 'HTTP ' + rep}) ; "
                     "le cache obtenu est conservé, reprise à la prochaine exécution.")
            break
        res = [r for r in rep.get("results", []) if str(r.get("siren")) == s]
        row = parse_result(res[0]) if res else _empty_row(s)
        _ecrire(cache_dir / f"{s}.json", {"fetched": today.isoformat(), "row": row})
        faits += 1
    run.count("sirene_resolus", faits)
    run.count("sirene_restants", max(len(todo) - faits, 0) if arret else max(len(todo) - max(max_new, 0), 0))
    if arret:
        run.count("sirene_arret", arret)
    rows = []
    for p in sorted(cache_dir.glob("*.json")):
        d = _read(p)
        if d:
            rows.append(d["row"])
    df = pd.DataFrame(rows, columns=list(ENTREPRISES_COLUMNS))
    df["date_creation"] = pd.to_datetime(df["date_creation"], errors="coerce")
    df["personne_physique"] = df["personne_physique"].astype("boolean")
    return validate(df, ENTREPRISES_COLUMNS, "entreprises").reset_index(drop=True)


def statuts_courants(results_dir: Path | None = None) -> dict[str, str] | None:
    """`dispositif_id` -> statut de pertinence de la stratégie publiée (`results/fr/CURRENT`), None si indisponible."""
    from frstrat.config import RESULTS
    d = Path(results_dir) if results_dir is not None else RESULTS
    try:
        v = (d / "CURRENT").read_text(encoding="utf-8").strip()
        pe = pd.read_parquet(d / v / "pertinence.parquet", columns=["dispositif_id", "statut"])
    except (OSError, ValueError, KeyError):
        return None
    return dict(zip(pe["dispositif_id"], pe["statut"]))


def scores_priorite(aides: pd.DataFrame, statuts: Mapping[str, str] | None, annees=None) -> dict[str, tuple]:
    """Clé de tri (croissante) de chaque SIREN réel des aides non masquées, sur les années données (5 dernières complètes) :
    (0, -montant dans les dispositifs « inconnue») d'abord, puis (1, -montant dans les dispositifs classés « cible »), puis
    (2, -montant total) pour le reste. Sans `statuts` (pas de stratégie publiée) : (0, -montant total) pour tous.
    Le plus gros montant d'aide à type de bénéficiaire encore inconnu est donc résolu en premier. Aucun SIREN n'est publié."""
    a = aides[aides["siren"].notna() & (aides["siren"].astype(str) != "masque")].copy()
    if annees is not None:
        a = a[a["annee"].isin(list(annees))]
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0).clip(lower=0.0)
    a["siren"] = a["siren"].astype(str)
    total = a.groupby("siren")["montant_eur"].sum()
    if statuts is None:
        return {s: (0, -float(m)) for s, m in total.items()}
    st = a["dispositif_id"].map(statuts) if "dispositif_id" in a.columns else pd.Series(None, index=a.index)
    inc = a[st == "inconnue"].groupby("siren")["montant_eur"].sum()
    cla = a[st == "cible"].groupby("siren")["montant_eur"].sum()
    out = {}
    for s, m in total.items():
        if s in inc.index:
            out[s] = (0, -float(inc[s]))
        elif s in cla.index:
            out[s] = (1, -float(cla[s]))
        else:
            out[s] = (2, -float(m))
    return out


def cache_to_parquet(cache_dir: Path, path: Path, publiable: bool = False) -> int:
    """Sérialise le cache JSON (un fichier par SIREN) en un Parquet (siren, fetched, row JSON). Retourne le nombre.

    `publiable=True` (publication sur la branche de données, dépôt public) : seuls les SIREN dont Sirene dit explicitement
    qu'ils ne sont PAS des personnes physiques sont écrits ; personnes physiques et statut inconnu restent dans le cache
    local uniquement (aucune donnée sur une personne physique n'est publiée)."""
    recs = []
    for p in sorted(Path(cache_dir).glob("*.json")):
        d = _read(p)
        if d and publiable and (d.get("row") or {}).get("personne_physique") is not False:
            continue
        if d:
            recs.append({"siren": p.stem, "fetched": d["fetched"], "row": json.dumps(d["row"], ensure_ascii=False)})
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(recs, columns=["siren", "fetched", "row"]).to_parquet(path, index=False)
    return len(recs)


def parquet_to_cache(path: Path, cache_dir: Path) -> int:
    """Restaure le cache JSON depuis le Parquet (sans écraser les fichiers déjà présents). Retourne le nombre écrit."""
    path = Path(path)
    if not path.is_file():
        return 0
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    n = 0
    for r in pd.read_parquet(path).itertuples(index=False):
        p = cache_dir / f"{r.siren}.json"
        if not p.exists():
            p.write_text(json.dumps({"fetched": r.fetched, "row": json.loads(r.row)}, ensure_ascii=False),
                         encoding="utf-8")
            n += 1
    return n
