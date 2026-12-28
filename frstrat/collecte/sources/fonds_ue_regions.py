"""Listes des opérations cofinancées par les fonds européens, publiées par les Régions autorités de gestion (HF-107, statut proposé).

La publication de la liste des opérations est une obligation réglementaire (règlement (UE) n° 1303/2013, art. 115, et (UE) 2021/1060,
art. 49). Chaque liste est un « jeu » décrit colonne par colonne dans `config/fr/settings.yaml`
(`collecte.sources.fonds_ue_regions.jeux`) : Île-de-France 2014-2020 et 2021-2027 (export documenté data.iledefrance.fr), Bretagne et
Normandie et Pays de la Loire (API tabular-api.data.gouv.fr ; Pays de la Loire sous ODbL, acceptée le 28/12/2026 : attribution
« Région des Pays de la Loire, ODbL »). Un jeu `actif: false` n'est pas lu.

Règles de correspondance :
- `montant_eur` = part de l'Union : colonne explicite (`montant: explicite`) si la liste la donne, sinon coût total ou éligible ×
  taux de cofinancement UE (`montant: calcule`, unité du taux `fraction` ou `pourcent`) ; absent ou illisible : écarté et compté ;
- `date_debut`, `date_fin` = période de l'opération (étalement HF-99) ; `annee` = année de début (sans date de début : écarté) ;
  `date_octroi` : NA (les listes ne donnent pas de date de décision commune) ; une liste sans période d'opération (Pays de la Loire)
  donne seulement une colonne `annee`, sans `date_debut` ni `date_fin` ;
- état (`etat`) : les opérations refusées, rejetées, abandonnées, annulées ou déprogrammées sont écartées ; les autres sont gardées ;
- `dispositif_libelle` = fonds normalisé (FEDER, FSE pour FSE et FSE+, FTJ, IEJ, REACT-EU : quand le fonds ou l'objectif le nomme),
  `region_code` = code INSEE de la Région de la liste ; rattachement `ue:<fonds>:<code>` (`frstrat.dispositifs.assign`) ;
- `beneficiaire_type` : type déclaré par la liste (entreprise, association, public, personne_physique), à défaut « public » quand la
  nature déclarée est publique ; sinon NA (complété par Sirene) ;
- `siren` : SIRET de la liste quand elle le donne (Pays de la Loire), sinon identification par le nom (`frstrat.collecte.identification`), jamais pour une personne physique ; les noms de
  bénéficiaires ne sont ni écrits sur disque, ni journalisés, ni gardés dans la table ; `objectif` reste NA (les textes des listes
  peuvent citer le bénéficiaire) ;
- `aide_id` : empreinte du jeu, de la référence de dossier (à défaut du nom de l'opération), des dates et du montant.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from eustrat.http import SourceError, fetch, fetch_json
from eustrat.runlog import Run
from frstrat.collecte import identification
from frstrat.config import settings
from frstrat.schema import AIDES_COLUMNS, SchemaError

from . import _common as c

NAME = "fonds_ue_regions"
HOTE_TABULAR = "tabular-api.data.gouv.fr"
_EXCLUS = re.compile(r"refus|rejet|abandon|annul|deprogram|non retenu|irrecevable")
_DEPT = re.compile(r"(?<!\d)(?:(\d{5})|0(\d{2}))(?=[\s\xa0])")


def fonds_normalise(fonds, objectif="") -> str | None:
    """FEDER, FSE (FSE et FSE+), FTJ, IEJ ou REACT-EU ; None si le fonds n'est pas reconnu."""
    f = c.norm_col_espaces(str(fonds or "").replace("\u2019", "'"))
    if "react" in f or "react eu" in c.norm_col_espaces(objectif or "").replace("-", " "):
        return "REACT-EU"
    if "emploi des jeunes" in f or re.search(r"\biej\b", f):
        return "IEJ"
    if "feder" in f or "developpement regional" in f:
        return "FEDER"
    if "ftj" in f or "transition juste" in f:
        return "FTJ"
    if "fse" in f or "fonds social" in f:
        return "FSE"
    return None


def type_declare(type_, nature=None):
    """Type de bénéficiaire au schéma d'après le libellé de la liste, à défaut la nature publique ; NA si ambigu."""
    t = c.norm_col_espaces(type_ or "").strip() if isinstance(type_, str) else ""
    if "personne physique" in t or "particulier" in t or "individuel" in t:
        return "personne_physique"
    if "association" in t:
        return "association"
    if re.search(r"etablissement public|administration|syndicat|collectivite|commune|departement|region|universite|chambre", t):
        return "public"
    if re.search(r"entreprise|groupement d'interet economique|\bpme\b|societe privee", t):
        return "entreprise"
    if isinstance(nature, str) and c.norm_col_espaces(nature).strip() == "public":
        return "public"
    return pd.NA


def departements(valeur, mode: str) -> frozenset:
    """Départements d'une opération : `insee` (code commune), `liste` (codes de département), `texte` (codes dans un texte libre)."""
    if valeur is None or (not isinstance(valeur, list) and pd.isna(valeur)):
        return frozenset()
    if mode == "liste":
        vals = valeur if isinstance(valeur, list) else re.findall(r"\b(?:\d{2,3}|2[AB])\b", str(valeur))
        return frozenset(str(v).strip() for v in vals if str(v).strip())
    if mode == "insee":
        s = str(valeur).strip()
        s = s[:-2] if s.endswith(".0") else s
        if not re.fullmatch(r"\d{4,5}|2[AB]\d{3}", s):
            return frozenset()
        s = s.zfill(5)
        return frozenset([s[:3] if s.startswith("97") else s[:2]])
    codes = [a or ("0" + b) for a, b in _DEPT.findall(str(valeur) + " ")]
    return frozenset(x[1:] if len(x) == 3 else (x[:3] if x.startswith("97") else x[:2]) for x in codes)


def parse(raw: bytes, jeu: dict, source_url: str, sha256: str) -> pd.DataFrame:
    """Lignes d'une liste (JSON : tableau d'objets) -> aides, avec les colonnes internes `_nom` et `_depts` (retirées par
    `assemble`), qui ne sont jamais écrites."""
    d = pd.DataFrame(json.loads(raw))
    col = jeu["colonnes"]
    requis = [v for k, v in col.items() if k in ("beneficiaire", "annee", "debut", "fin", "fonds", "montant_ue", "cout", "taux", "etat")]
    manque = [v for v in requis if v not in d.columns]
    if d.empty or manque:
        raise SchemaError(f"fonds_ue_regions {jeu['id']} : colonnes attendues introuvables ({manque or 'jeu vide'}).")

    def serie(k):
        return d[col[k]] if col.get(k) in d.columns else pd.Series(None, index=d.index, dtype="object")

    def nombre(k):
        return serie(k).map(lambda v: c.parse_montant(str(v).replace("%", "")) if pd.notna(v) else float("nan"))

    if jeu["montant"] == "explicite":
        montant = nombre("montant_ue")
    else:
        taux = nombre("taux") / (100.0 if jeu["taux_unite"] == "pourcent" else 1.0)
        montant = nombre("cout") * taux.where(taux.between(0, 1))
    debut = c.parse_dates(serie("debut").astype("string"))
    fin = c.parse_dates(serie("fin").astype("string"))
    fonds = pd.Series([fonds_normalise(f, o) for f, o in zip(serie("fonds"), serie("objectif_specifique"))], index=d.index,
                      dtype="object")
    ref = serie("reference").fillna(serie("operation")).astype(str)
    out = pd.DataFrame({
        "aide_id": pd.NA, "source": NAME,
        "dispositif_source": [f"Fonds européens {f or 'non précisé'} ({jeu['nom']})" for f in fonds],
        "dispositif_libelle": fonds,
        "annee": debut.dt.year.astype("Float64").fillna(pd.to_numeric(serie("annee"), errors="coerce").astype("Float64")), "date_debut": debut, "date_fin": fin,
        "montant_eur": montant, "montant_type": "subvention", "instrument": "subvention", "region_code": str(jeu["code"]),
        "beneficiaire_type": [type_declare(t, n) for t, n in zip(serie("type_beneficiaire"), serie("nature"))],
        "siren": serie("siret").map(c.siren_from), "source_url": source_url, "source_sha256": sha256,
        "_cle": str(jeu["id"]) + "|" + ref + "|" + debut.astype(str) + "|" + fin.astype(str) + "|" + serie("annee").astype(str) + "|" + montant.round(2).astype(str),
        "_nom": serie("beneficiaire"), "_depts": [departements(v, jeu.get("geo_mode", "insee")) for v in serie("geo")],
    })
    if col.get("etat"):
        out = out[~serie("etat").fillna("").map(lambda v: bool(_EXCLUS.search(c.norm_col_espaces(v))))]
    ecartes_etat = len(d) - len(out)
    out, sans_montant = c.keep_valid_amounts(out)
    sans_date = out["annee"].isna()
    out = out[~sans_date].reset_index(drop=True)
    out.attrs.update(dropped=sans_montant + int(sans_date.sum()), ecartes_etat=ecartes_etat)
    return out


def identifier_beneficiaires(run: Run, d: pd.DataFrame, cache_dir: Path, today: date, max_requetes: int, fetch_fn=None) -> pd.DataFrame:
    """Ajoute le SIREN identifié par le nom (seulement sans SIRET dans la liste, jamais pour une personne physique déclarée) puis
    retire les colonnes internes."""
    d = d.copy()
    demandable = d["_nom"].notna() & d["siren"].isna() & (d["beneficiaire_type"].astype("string").fillna("") != "personne_physique")
    demandes = [(str(n), dep) for n, dep in zip(d.loc[demandable, "_nom"], d.loc[demandable, "_depts"])]
    sirens = identification.identifier(run, demandes, cache_dir, today, max_requetes, fetch=fetch_fn)
    d.loc[demandable, "siren"] = pd.Series(sirens, index=d.index[demandable], dtype="object")
    d.loc[d["_nom"].map(lambda n: identification.personne_probable(n) if pd.notna(n) else False), "beneficiaire_type"] = "personne_physique"
    return d.drop(columns=["_nom", "_depts"])


def assemble(frames: list[pd.DataFrame]) -> pd.DataFrame:
    dropped = sum(f.attrs.get("dropped", 0) for f in frames)
    frames = [f for f in frames if len(f)]
    if not frames:
        return c.finish(pd.DataFrame({k: pd.Series(dtype="object") for k in AIDES_COLUMNS}), dropped)
    d = pd.concat(frames, ignore_index=True)
    d["aide_id"] = c.stable_ids(NAME, d[["_cle"]])
    return c.finish(d.drop(columns="_cle"), dropped)


def _lire_tabular(rid: str, cfg: dict) -> bytes:
    url, rows, total, pages = cfg["tabular"].format(rid=rid) + "data/", [], None, 0
    params = {"page_size": int(cfg["page_size"])}
    while url:
        if urlparse(url).netloc != HOTE_TABULAR:
            raise SourceError(f"{NAME} : lien de page hors {HOTE_TABULAR}.")
        pages += 1
        if pages > int(cfg["pages_max"]):
            raise SourceError(f"{NAME} : plafond de pages dépassé ({rid}).")
        page = fetch_json(url, params=params if pages == 1 else None)
        rows += page.get("data") or []
        total = (page.get("meta") or {}).get("total", total)
        url = (page.get("links") or {}).get("next")
    if total is not None and len(rows) != total:
        raise SourceError(f"{NAME} : {len(rows)} lignes reçues sur {total} annoncées ({rid}).")
    return json.dumps(rows, ensure_ascii=False).encode("utf-8")


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    """Aucun brut n'est conservé sur disque : les listes contiennent les noms des bénéficiaires."""
    cfg = settings()["collecte"]["sources"][NAME]
    cache_dir = Path(raw_dir).parent / "cache" / identification.DOSSIER
    frames, echecs = [], 0
    for jeu in cfg["jeux"]:
        if not jeu.get("actif", True):
            continue
        try:
            if jeu["acces"] == "tabular":
                raw = _lire_tabular(jeu["resource_id"], cfg)
                sha, url = hashlib.sha256(raw).hexdigest(), cfg["tabular"].format(rid=jeu["resource_id"]) + "data/"
            else:
                f = fetch(jeu["url"])
                raw, sha, url = f.content, f.sha256, jeu["url"]
            run.input(f"{NAME}:{jeu['id']}", url=url, sha256=sha, bytes=len(raw))
            d = parse(raw, jeu, url, sha)
            ecartes = d.attrs.get("ecartes_etat", 0)
            attrs = dict(d.attrs)
            d = identifier_beneficiaires(run, d, cache_dir, date.today(), int(cfg["max_requetes_noms"]))
            d.attrs.update(attrs)
            run.count(f"{NAME}.{jeu['id']}.lignes", len(d))
            run.count(f"{NAME}.{jeu['id']}.identifiees", int(d["siren"].notna().sum()))
            run.count(f"{NAME}.{jeu['id']}.ecartees_etat", ecartes)
            frames.append(d)
        except (SourceError, SchemaError, ValueError) as e:
            echecs += 1
            run.warn(f"{NAME} : jeu sauté ({jeu['id']}) : {type(e).__name__}.")
    if not frames or echecs:
        raise SourceError(f"{NAME} : {echecs} jeu(x) illisible(s) sur {len(frames) + echecs} : version précédente reprise.")
    df = assemble(frames)
    run.input(f"{NAME}_schema", colonnes=["beneficiaire", "cout", "debut", "fin", "fonds", "montant_ue", "taux"])
    c.report_dropped(run, NAME, df)
    return df
