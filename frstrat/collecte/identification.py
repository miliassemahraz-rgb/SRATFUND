"""Identification des bénéficiaires d'une liste sans SIREN, par son nom (HF-107, approuvée le 30/12/2026 ; règle fixée avant toute mesure).

Une requête `recherche-entreprises.api.gouv.fr` par nom (1 requête/s/hôte, User-Agent du projet), seulement pour les bénéficiaires dont
le type déclaré n'est PAS une personne physique et dont le nom ne commence pas par une civilité. Un SIREN n'est retenu que si :
- un résultat UNIQUE (parmi les 25 premiers) porte un nom identique après normalisation (casse, accents, ponctuation, forme juridique
  en tête ou en fin) ;
- sa catégorie juridique est connue et n'est pas 1xxx (personne physique) ;
- quand la liste donne une commune (code INSEE) ou un département, le siège est dans ce département.
Sinon le bénéficiaire reste non identifié (montant compté, aucun SIREN). Le SIREN retenu passe ensuite par la vérification commune
(stock Sirene et API, `masque.py`) : non vérifié, il est masqué.

Cache : `data/fr/cache/noms_ue/<empreinte>.json`, UNIQUEMENT pour les personnes morales identifiées (nom normalisé, SIREN, département du
siège, catégorie juridique). Les échecs (aucun résultat, ambigu, personne physique présumée) sont gardés sans aucun nom, en
empreintes à clé valables 90 jours (HF-111, `echecs_noms`), pour ne pas être redemandés : la sortie est la même, seul le temps change.
Ce dossier est local : il n'est jamais publié sur `donnees-fr` (`garde_publication` bloque toute présence).
Aucun nom n'est journalisé ni repris dans un message d'erreur.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from eustrat.http import SourceError, fetch_json
from eustrat.runlog import Run
from frstrat.collecte import echecs_noms
from frstrat.collecte.sources import sirene
from frstrat.config import settings

DOSSIER = "noms_ue"
PAR_PAGE = 25
FORMES = ("societe par actions simplifiee unipersonnelle", "societe par actions simplifiee", "societe a responsabilite limitee",
          "societe anonyme", "societe", "ste", "sasu", "sas", "sarl", "eurl", "sa", "snc", "sci", "sca", "scop", "scic", "seml", "sem",
          "spla", "spl", "epic", "gip", "gie", "association", "assoc")
_CIVILITE = re.compile(r"^\s*(m\.|mr\.?|mme\.?|mlle\.?|monsieur|madame|mademoiselle|m )\s*", re.I)
_INDIVIDUEL = re.compile(r"entrepreneur individuel|entreprise individuelle|\bEI$", re.I)


def normaliser(nom) -> str:
    """Forme de comparaison d'un nom : minuscules sans accents, sans ponctuation, sans forme juridique en tête ou en fin."""
    t = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b([a-z])\.", r"\1", t)                 # S.A.S. -> sas
    t = " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())
    change = True
    while change:
        change = False
        for f in FORMES:
            if t.startswith(f + " "):
                t, change = t[len(f) + 1:], True
            elif t.endswith(" " + f):
                t, change = t[:-len(f) - 1], True
    return t


def personne_probable(nom) -> bool:
    """Nom commençant par une civilité ou désignant une entreprise individuelle : jamais interrogé."""
    return bool(_CIVILITE.search(str(nom)) or _INDIVIDUEL.search(str(nom).strip()))


def _exacts(n: str, resultats: list[dict]) -> dict:
    """Résultats au nom identique (`n` déjà normalisé), un par SIREN."""
    exacts = {}
    for r in resultats:
        noms = (r.get("nom_raison_sociale"), re.sub(r"\s*\([^()]*\)\s*$", "", str(r.get("nom_complet") or "")))
        if any(x and normaliser(x) == n for x in noms):
            exacts[str(r.get("siren"))] = r
    return exacts


def apparier(n: str, resultats: list[dict]) -> dict | None:
    """L'unique résultat au nom identique (`n` déjà normalisé), personne morale ; None sinon."""
    exacts = _exacts(n, resultats)
    if len(exacts) != 1:
        return None
    r = next(iter(exacts.values()))
    nj = str(r.get("nature_juridique") or "")
    if not nj or nj.startswith("1") or not re.fullmatch(r"\d{9}", str(r.get("siren") or "")):
        return None
    return {"siren": str(r["siren"]), "departement": str((r.get("siege") or {}).get("departement") or ""), "nature_juridique": nj}


def motif_echec(n: str, resultats: list[dict]) -> str:
    """Motif gardé au cache quand `apparier` rend None."""
    exacts = _exacts(n, resultats)
    if len(exacts) > 1:
        return echecs_noms.AMBIGU
    if exacts and str(next(iter(exacts.values())).get("nature_juridique") or "").startswith("1"):
        return echecs_noms.PHYSIQUE
    return echecs_noms.AUCUN


def _default_fetch(nom: str) -> dict:
    url = settings()["collecte"]["sources"]["sirene"]["url"]
    return fetch_json(url, params={"q": nom, "per_page": PAR_PAGE})


def _chemin(cache_dir: Path, n: str) -> Path:
    return Path(cache_dir) / (hashlib.sha256(n.encode("utf-8")).hexdigest()[:24] + ".json")


def _lire(p: Path, limite: date) -> dict | None:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if date.fromisoformat(d["fetched"]) >= limite else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


class _Arret(Exception):
    pass


def _demander(fetch, nom: str, sleep) -> dict | None:
    """Réponse de l'API ; None pour une requête refusée par l'API (4xx sur ce nom) ; `_Arret(cause)` pour 401/403/429 ou réseau.
    Aucun message d'erreur d'origine n'est propagé : il peut contenir le nom (adresse de la requête)."""
    attente = sirene.ATTENTE_S
    for essai in range(sirene.REPRISES + 1):
        try:
            return fetch(nom)
        except Exception as e:
            cause = sirene._nature_erreur(e)
            if cause is None:
                if isinstance(e, SourceError):
                    return None
                raise _Arret(f"erreur inattendue {type(e).__name__}") from None
            if cause != "reseau" or essai == sirene.REPRISES:
                raise _Arret(cause) from None
            sleep(attente)
            attente *= 2
    return None


def identifier(run: Run, demandes: list[tuple[str, frozenset]], cache_dir: Path, today: date, max_requetes: int = 5000,
               fetch: Callable[[str], dict] | None = None, sleep: Callable[[float], None] = time.sleep) -> list[str | None]:
    """SIREN (ou None) pour chaque couple (nom, départements attendus ; ensemble vide = pas de contrainte), dans l'ordre reçu."""
    fetch = fetch or _default_fetch
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    limite = today - timedelta(days=sirene.CACHE_DAYS)
    reglage = settings()["collecte"]["sources"]["fonds_ue_regions"]["cache_echecs_noms"]
    echecs = echecs_noms.CacheEchecs(cache_dir, today, int(reglage["jours"])) if reglage["actif"] else None
    memo: dict[str, dict | None] = {}
    motifs: dict[str, str | None] = {}          # noms auxquels l'API a répondu pendant cet appel (None : apparié)
    requetes, evites, arret, out = 0, 0, None, []
    for nom, depts in demandes:
        n = normaliser(nom)
        if len(n) < 3 or personne_probable(nom):
            out.append(None)
            continue
        if n not in memo:
            r = _lire(_chemin(cache_dir, n), limite)
            if r is None and echecs and echecs.connu(n, depts):      # échec récent : ni requête ni mémo (autres départements)
                evites += 1
                out.append(None)
                continue
            if r is None and arret is None and requetes < max_requetes:
                try:
                    requetes += 1
                    rep = _demander(fetch, str(nom).strip()[:200], sleep)
                    r = apparier(n, rep.get("results", [])) if rep else None
                    if rep:                                          # requête refusée : rien à retenir
                        motifs[n] = None if r else motif_echec(n, rep.get("results", []))
                except _Arret as e:
                    arret = str(e)
                    run.warn(f"Identification par le nom : arrêt après {requetes - 1} requête(s) ({arret}) ; cache conservé.")
            memo[n] = r
        r = memo[n]
        if r and depts and r["departement"] not in depts:
            r = None
            motif = echecs_noms.AUCUN if n in motifs else None       # aucun résultat dans les départements attendus
        else:
            motif = motifs.get(n)
        if echecs and r is None and motif:
            echecs.noter(n, depts, motif)
        if r:
            p = _chemin(cache_dir, n)
            if _lire(p, limite) is None:
                p.write_text(json.dumps({"nom": n, "fetched": today.isoformat(), **r}, ensure_ascii=False), encoding="utf-8")
        out.append(r["siren"] if r else None)
    if echecs:
        echecs.ecrire()
    run.count("identification_requetes", requetes)
    run.count("identification_echecs_evites", evites)
    if arret:
        run.count("identification_arret", arret)
    return out
