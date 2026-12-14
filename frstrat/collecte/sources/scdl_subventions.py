"""Subventions des collectivités et organismes publics au format national SCDL (data.gouv, schéma `scdl/subventions`).

Le catalogue data.gouv expose les jeux qui déclarent ce schéma (`/api/1/datasets/?schema=scdl/subventions`, 52 jeux
le 14/12/2026, licences variées : Licence Ouverte 2.0 pour la plupart, « non précisée » pour une vingtaine, ODbL,
licence ouverte antérieure). Pour chaque jeu on lit TOUTES les ressources principales (`type` = `main`) au format CSV
(les millésimes sont souvent des ressources distinctes). Une ressource illisible (hôte hors liste d'autorisation,
HTTP 4xx, fichier non tabulaire, colonnes SCDL absentes) est sautée et comptée, jamais une erreur globale.
Règles de correspondance (colonnes SCDL, insensibles à la casse) :
- `date_octroi` = `dateConvention` (ISO, jj/mm/aaaa ou horodatage Unix), à défaut la première date de
  `datesPeriodeVersement` ; `annee` = année de cette date, à défaut `exercice` (alors sans `date_octroi`) ; ligne sans
  année lisible ou hors 2015-2030 : écartée ;
- `montant_eur` = `montant` (virgule décimale et espaces acceptés) ; absent ou négatif : écarté ; `montant_type` selon
  `nature` (« aide en numéraire » -> subvention, « aide en nature » -> autre, comme ADEME) ;
- `siren` = 9 chiffres de `idBeneficiaire` (SIREN ou SIRET) ; numéro RNA d'association (W...) ou vide : NA (la ligne
  est gardée, son SIREN est alors masqué en aval) ;
- `dispositif_source` = `nomAttribuant` (la collectivité qui attribue) ; `instrument` = `nature` ; `objectif` = `objet` ;
- `aide_id` = `scdl_subventions:<empreinte>` calculée APRÈS concaténation des ressources, sur le jeu data.gouv,
  `referenceDecision`, `idBeneficiaire`, `dateConvention`, `montant` et `objet` ; une ligne identique présente dans
  deux ressources d'un même jeu (fichier annuel et cumul) n'est comptée qu'une fois.
Aucun nom de bénéficiaire (`nomBeneficiaire`) n'est conservé.
"""
from __future__ import annotations

import io
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from eustrat.http import SourceError, fetch, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c
from .ademe import _montant_type

NAME = "scdl_subventions"
ANNEE_MIN, ANNEE_MAX = 2015, 2030
OCTETS_MAX = 80_000_000
REQUIS = ("idbeneficiaire", "montant")
COLONNES_DATE = ("dateconvention", "exercice", "datesperiodeversement")
COLONNES_SCDL = ("nomAttribuant", "idAttribuant", "dateConvention", "referenceDecision", "nomBeneficiaire",
                 "idBeneficiaire", "objet", "montant", "nature", "conditionsVersement", "datesPeriodeVersement",
                 "idRAE", "notificationUE")


def _norm(nom) -> str:
    """Nom de colonne sans accents, majuscules, ponctuation ni astérisque : « Montant total de la subvention* »."""
    t = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t.lower())


# colonnes SCDL (forme normalisée) et variantes rencontrées dans les fichiers réels
ALIAS = {"idbeneficiaire": ("identificationdubeneficiaire", "numsiren", "siren"),
         "montant": ("montanttotaldelasubvention", "lasommeemtdel"),
         "dateconvention": ("datedeconvention", "ladateconv"),
         "referencedecision": ("referencedeladecision",),
         "nomattribuant": ("nomattributaire", "nomdelattribuant", "libelleautorite"),
         "objet": ("objetdelaconvention", "presentationdelademande")}


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):          # UTF-16 avec marque d'ordre des octets (export Excel)
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _montant(v) -> float:
    if pd.isna(v):
        return float("nan")
    s = re.sub(r"[\s €]", "", str(v)).replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def _dates(s: pd.Series) -> pd.Series:
    """Dates ISO, jj/mm/aaaa ou horodatage Unix en secondes (certains producteurs exportent ainsi `dateConvention`)."""
    s = s.astype("object")
    epoch = s.astype(str).str.fullmatch(r"\d{9,10}")
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    out[epoch] = _dt(pd.to_numeric(s[epoch]), unit="s")
    reste = ~epoch & s.notna()
    out[reste] = _dt(s[reste], format="ISO8601").fillna(_dt(s[reste], dayfirst=True, format="mixed"))
    return out


def _dt(s: pd.Series, **kw) -> pd.Series:
    """`to_datetime` tolérant, en nanosecondes : une date aberrante (année 225 ou 5019) devient NaT."""
    try:
        r = pd.to_datetime(s, errors="coerce", **kw)
    except (OverflowError, ValueError):                    # hors bornes : élément par élément
        def un(v):
            try:
                return pd.to_datetime(v, errors="coerce", **kw)
            except (OverflowError, ValueError):
                return pd.NaT
        r = pd.to_datetime(s.map(un), errors="coerce")
    r = r.where(r.dt.year.between(1900, 2200))
    return r.astype("datetime64[ns]")


def parse(raw: bytes, source_url: str, sha256: str, dataset_id: str) -> pd.DataFrame:
    """Une ressource SCDL -> aides (sans `aide_id` définitif : voir `assemble`). `SchemaError` si illisible."""
    txt = _decode(raw)
    tete = txt.split("\n", 1)[0]
    sep = ";" if tete.count(";") > tete.count(",") else ("\t" if tete.count("\t") > tete.count(",") else ",")
    try:
        d = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        raise SchemaError(f"SCDL : CSV illisible ({e}).") from e
    d.columns = [_norm(x) for x in d.columns]
    for cible, variantes in ALIAS.items():
        if cible not in d.columns:
            for v in variantes:
                if v in d.columns:
                    d = d.rename(columns={v: cible})
                    break
    manque = [x for x in REQUIS if x not in d.columns]
    if manque or not any(x in d.columns for x in COLONNES_DATE):
        raise SchemaError(f"SCDL : colonnes absentes {manque or list(COLONNES_DATE)}.")

    def col(nom):
        return d[nom] if nom in d.columns else pd.Series(pd.NA, index=d.index, dtype="object")
    date = _dates(col("dateconvention"))
    # repli : première date de `datesPeriodeVersement` (« 10/09/2021 », éventuellement plusieurs), puis `exercice` (année)
    versement = col("datesperiodeversement").astype("string").str.extract(r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})")[0]
    date = date.fillna(_dates(versement))
    annee = date.dt.year.astype("Float64")
    annee = annee.fillna(pd.to_numeric(col("exercice"), errors="coerce").astype("Float64"))
    nature = col("nature")
    cle = (str(dataset_id) + "|" + col("referencedecision").fillna("").astype(str) + "|"
           + col("idbeneficiaire").fillna("").astype(str) + "|" + date.astype(str).fillna("") + "|" + col("exercice").fillna("").astype(str) + "|"
           + col("montant").fillna("").astype(str) + "|" + col("objet").fillna("").astype(str))
    out = pd.DataFrame({
        "_cle": cle,
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": col("nomattribuant"),
        "annee": annee,
        "date_octroi": date,
        "montant_eur": col("montant").map(_montant),
        "montant_type": nature.map(_montant_type),
        "siren": col("idbeneficiaire").map(c.siren_from),
        "instrument": nature,
        "objectif": col("objet"),
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out, dropped = c.keep_valid_amounts(out)
    mauvaise = out["annee"].isna() | ~out["annee"].between(ANNEE_MIN, ANNEE_MAX)
    dropped += int(mauvaise.sum())
    out = out[~mauvaise].copy()
    out["_rang"] = out.groupby("_cle").cumcount()
    out.attrs["dropped"] = dropped
    return out


def assemble(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatène les ressources, retire les lignes en double entre ressources, calcule les `aide_id`."""
    from frstrat.schema import AIDES_COLUMNS
    dropped = sum(f.attrs.get("dropped", 0) for f in frames)
    frames = [f for f in frames if len(f)]
    if not frames:
        out = pd.DataFrame({k: pd.Series(dtype="object") for k in AIDES_COLUMNS})
        return c.finish(out, dropped)
    d = pd.concat(frames, ignore_index=True)
    avant = len(d)
    d = d.drop_duplicates(subset=["_cle", "_rang"], keep="first").reset_index(drop=True)
    d["aide_id"] = c.stable_ids(NAME, d[["_cle"]])
    out = c.finish(d.drop(columns=["_cle", "_rang"]), dropped)
    out.attrs["doublons_entre_ressources"] = avant - len(d)
    return out


def ressources(datasets: list[dict]) -> list[tuple[str, dict]]:
    """Ressources CSV principales à lire, dans un ordre stable : (id du jeu, ressource)."""
    res = []
    for ds in sorted(datasets, key=lambda x: x["id"]):
        for r in sorted(ds.get("resources") or [], key=lambda x: str(x.get("id"))):
            url = str(r.get("url") or "")
            fmt = str(r.get("format") or "").lower()
            if (r.get("type") or "main") != "main" or not (fmt == "csv" or url.lower().split("?")[0].endswith(".csv")):
                continue
            if (r.get("filesize") or 0) > OCTETS_MAX:
                continue
            res.append((ds["id"], r))
    return res


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    datasets, page = [], 1
    while page <= 10:                         # plafond explicite : 100 jeux par page
        meta = fetch_json(cfg["url"], params={"schema": "scdl/subventions", "page_size": 100, "page": page})
        datasets += meta.get("data", [])
        if not meta.get("next_page"):
            break
        page += 1
    if not datasets:
        raise SourceError("scdl_subventions : aucun jeu déclarant le schéma scdl/subventions.")
    frames, sautees, hotes_ko = [], 0, set()
    liste = ressources(datasets)
    for ds_id, r in liste:
        url = r["url"]
        hote = urlparse(url).netloc
        if hote in hotes_ko:
            sautees += 1
            continue
        try:
            f = fetch(url, save_to=Path(raw_dir) / "scdl" / f"{ds_id}_{str(r['id'])[:8]}.csv")
            run.input(f"{NAME}_{str(r['id'])[:8]}", url=url, sha256=f.sha256, fetched_at=f.fetched_at,
                      bytes=len(f.content))
            frames.append(parse(f.content, url, f.sha256, ds_id))
        except SourceError as e:
            sautees += 1
            if "échec réseau" in str(e):          # hôte injoignable (hors liste d'autorisation ?) : pas de nouvelle tentative
                hotes_ko.add(hote)
            run.warn(f"{NAME} : ressource sautée ({'hôte injoignable' if 'échec réseau' in str(e) else 'refus ou erreur HTTP'}) : {hote}")
        except (SchemaError, ValueError, UnicodeError) as e:
            sautees += 1
            run.warn(f"{NAME} : ressource illisible sautée ({hote}) : {str(e)[:80]}")
    if not frames:
        raise SourceError("scdl_subventions : aucune ressource lisible.")
    df = assemble(frames)
    # colonnes de référence (et non celles de chaque ressource, qui varient d'un producteur à l'autre) : le contrôle
    # de changement de format ne doit pas se déclencher quand une ressource est ajoutée ou inaccessible
    run.input(f"{NAME}_schema", colonnes=sorted(COLONNES_SCDL))
    run.count(f"{NAME}.jeux", len(datasets))
    run.count(f"{NAME}.ressources_lues", len(frames))
    run.count(f"{NAME}.ressources_sautees", sautees)
    run.count(f"{NAME}.doublons_entre_ressources", df.attrs.get("doublons_entre_ressources", 0))
    c.report_dropped(run, NAME, df)
    return df
