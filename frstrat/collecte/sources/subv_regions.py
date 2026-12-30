"""Subventions attribuées par sept Régions (schéma SCDL « conventions de subvention », jeux data.gouv.fr).

Aucune région autre qu'Île-de-France et Occitanie ne publie de catalogue d'appels daté (inventaire du 15/12/2026,
`docs/superpowers/plans/2026-12-15-aap-regions-inventaire.md`). Sept Régions publient en revanche leurs subventions
attribuées : Bourgogne-Franche-Comté (27), Bretagne (53), Centre-Val de Loire (24, un jeu par année), Grand Est (44),
Hauts-de-France (32, aides MOBI et REHA), Normandie (28), Pays de la Loire (52). Ces jeux ne déclarent pas le
schéma `scdl/subventions` sur data.gouv : `scdl_subventions` ne les voit pas, d'où cette source. Elle sert de signal
(quel dispositif, quel montant, quand) et nourrit les éditions déduites (`aap_deduites`), jamais un catalogue d'appels.
Les listes de jeux et de ressources sont dans `config/fr/settings.yaml` (`collecte.sources.subv_regions.jeux`).
Accès :
- ressource hébergée sur `static.data.gouv.fr` (Bourgogne-Franche-Comté) : téléchargement direct du CSV, non conservé
  sur disque (il contient les noms de bénéficiaires) ;
- classeur Excel hébergé sur `sig.hautsdefrance.fr` (REHA, ressource listée sur data.gouv.fr ; `robots.txt` absent, HTTP 404) :
  une requête par semaine, lecture en flux et copie des seules colonnes utiles (`lire_xlsx`) ; le classeur n'est pas
  conservé, le brut gardé est le CSV des colonnes utiles. ACB (conversion au bioéthanol de véhicules : commune de domicile,
  âge du véhicule, aucun SIRET) comme PERM et AREL visent des particuliers : non collectés (HF-70) ;
- sinon API `tabular-api.data.gouv.fr` (`/api/resources/<rid>/data/`) : un appel `profile/` lit l'en-tête, puis les
  pages (200 lignes au plus, maximum vérifié) ne demandent QUE les colonnes utiles (`columns=`), avec un filtre serveur
  sur l'année ou la date de convention quand le jeu est volumineux. Aucun hôte régional n'est contacté.
Débit : 1 requête par seconde et par hôte (`eustrat.http`), reprises exponentielles puis trois reprises de page à
15, 45 et 90 s (data.gouv coupe souvent les connexions). Une ressource illisible ou incomplète (nombre de lignes reçu
différent du total annoncé, plafond de pages dépassé) est sautée et comptée, jamais une erreur globale ; si aucune
ressource n'est lisible, la source échoue et `run.hebdo` reprend la dernière version valide.
Règles de correspondance (colonnes insensibles à la casse, aux espaces et aux accents) :
- `date_octroi` = `dateConvention`, à défaut `Date Validation Decision` (MOBI), `datedecisiontri` (Normandie, forme
  `2016/03/07 00:00:00+00`), puis la première date de `datesPeriodeVersement` ; `annee` = année de cette date, à défaut
  la colonne `annee` (Grand Est, Normandie : alors sans `date_octroi` si aucune date) ; ligne sans année lisible, hors
  2021-2030 : écartée et comptée (`hors_fenetre` pour les années antérieures à `annee_min`, `ecartees` sinon) ;
- `montant_eur` = `montant` (Pays de la Loire : `MANDAT_VALEUR` ; MOBI : `Montant Total Accorde`) ; absent ou négatif :
  écarté ; `montant_type` selon `nature` (« aide en numéraire », « numéraire » -> subvention, « aide en nature » ->
  autre, comme ADEME) ; pas de `nature` (MOBI) : subvention ;
- `siren` = 9 chiffres de `idBeneficiaire` (Pays de la Loire : `TGEN_Siret (Numéro)` ; MOBI : `SIRET`) ; numéro RNA
  d'association (W...) ou vide : NA, la ligne est gardée (SIREN masqué en aval) ; un identifiant numérique qui a perdu son
  zéro de tête (8 ou 13 chiffres) est complété ;
- `dispositif_source` = nom de la Région (`Région Normandie`) ; `dispositif_libelle` = libellé de dispositif propre à
  la Région : `dispositifaide` (Normandie, Bourgogne-Franche-Comté), `LIBELLE_AIDE` (Pays de la Loire), `programme_libl`
  (Bretagne), constantes « Aide MOBI » et « Aide REHA » (Hauts-de-France ; REHA : `Montant Accorde (en €)`, `Date Validation Decision`, `SIRET`, `ID`, fichier « montants » seul) ; NA pour Centre-Val de Loire et Grand Est, qui n'en portent pas ;
  `instrument` = `nature` ; `objectif` = `objet` (`LIBELLE_OPERATION` n'est pas lu) ; `region_code` : NA (colonne réservée
  à la Région du bénéficiaire, issue de Sirene) ;
- `aide_id` = `subv_regions:<empreinte>` calculée APRÈS concaténation des ressources, sur le jeu, la référence de décision,
  l'identifiant de bénéficiaire, la date, l'année, le montant et l'objet ; une ligne identique présente dans deux
  ressources d'un même jeu n'est comptée qu'une fois (`doublons_entre_ressources`).
Rattachement aux dispositifs : `frstrat.dispositifs.assign` crée `reg<code>:<slug du libellé>` pour les libellés qui
portent au moins `min_aides_dispositif` aides ; les autres lignes vont dans `autre:subv_regions` (non modélisé).
Jamais lus : `nomBeneficiaire` et ses variantes (`nombeneficiaire`, `TIERS ATTRIBUTAIRE - Nom`, `Ent Enseigne`), les coordonnées
(`dossier_latitude`, `dossier_longitude`, `point_geo`, communes de bénéficiaires). Les colonnes sont choisies dans une
liste blanche (`CANDIDATS`) et la liste noire `INTERDITES` fait échouer toute sélection qui en contiendrait une.
Limites : les dates de Grand Est sont souvent un 1er janvier (exercice) ; MOBI s'arrête en septembre 2025 ; un jeu qui
échoue une semaine disparaît de cette version (alerte de perte de lignes si la baisse dépasse 20 %).
"""
from __future__ import annotations

import io
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from eustrat.http import SourceError, fetch, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import AIDES_COLUMNS, SchemaError

from . import _common as c
from .ademe import _montant_type

NAME = "subv_regions"
ANNEE_MAX = 2030
ATTENTES_PAGE = (15, 45, 90)                  # secondes avant chacune des trois reprises d'une page
HOTE_TABULAR = "tabular-api.data.gouv.fr"

# colonne logique -> noms possibles (forme normalisée : minuscules, sans accent ni ponctuation), par ordre de préférence
CANDIDATS: dict[str, tuple[str, ...]] = {
    "date": ("dateconvention", "datedeconvention", "datevalidationdecision"),
    "date_decision": ("datedecisiontri",),
    "versement": ("datesperiodeversement", "dateperiodedeversement"),
    "annee": ("annee",),
    "montant": ("montant", "mandatvaleur", "montanttotalaccorde", "montantaccordeen"),
    "siret": ("idbeneficiaire", "tgensiretnumero", "siret"),
    "nature": ("nature",),
    "objet": ("objet",),
    "ref": ("referencedecision", "dossiernumdossierdispositif", "id"),
}
# jamais lues : noms de bénéficiaires et coordonnées (garde-fou en plus de la liste blanche)
INTERDITES = ("nombeneficiaire", "tiersattributairenom", "nomattributaire", "dossierlatitude", "dossierlongitude",
              "pointgeo", "latitude", "longitude", "tierscommunelibl", "dossiercommunelibl")
REQUIS = ("montant", "siret")


def choisir_colonnes(en_tete: list[str], dispositif: str | None = None) -> dict[str, str]:
    """Colonne logique -> nom exact dans l'en-tête, pour les seules colonnes utiles ; `SchemaError` si une colonne
    obligatoire manque ou si une colonne interdite serait sélectionnée."""
    par_norm = {}
    for nom in en_tete:
        par_norm.setdefault(c.norm_col(nom), nom)
    choix: dict[str, str] = {}
    for logique, variantes in CANDIDATS.items():
        for v in variantes:
            if v in par_norm:
                choix[logique] = par_norm[v]
                break
    if dispositif and dispositif in par_norm:
        choix["dispositif"] = par_norm[dispositif]
    manque = [x for x in REQUIS if x not in choix]
    if manque or not any(x in choix for x in ("date", "annee", "date_decision", "versement")):
        raise SchemaError(f"subv_regions : colonnes absentes {manque or 'date ou annee'}.")
    if any(c.norm_col(v) in INTERDITES for v in choix.values()):
        raise SchemaError("subv_regions : colonne interdite sélectionnée.")
    return choix


def _siren(v) -> object:
    """SIREN depuis un SIREN/SIRET texte ou numérique (zéro de tête perdu : 8 ou 13 chiffres) ; sinon NA."""
    if v is None or pd.isna(v):
        return pd.NA
    s = re.sub(r"\s", "", str(v))
    if s.endswith(".0"):
        s = s[:-2]
    if re.fullmatch(r"\d{8}|\d{13}", s):
        s = s.zfill(9 if len(s) == 8 else 14)
    r = c.siren_from(s)
    return pd.NA if r is None else r


def _lire_csv(raw: bytes, dispositif: str | None = None):
    """CSV -> (DataFrame des seules colonnes utiles, choix). Les autres colonnes ne sont jamais chargées (`usecols`)."""
    premiere = raw[:65536].split(b"\n", 1)[0]
    sep = ";" if premiere.count(b";") > premiere.count(b",") else ","
    for enc in ("utf-8-sig", "cp1252"):
        try:
            tete = pd.read_csv(io.BytesIO(raw), sep=sep, nrows=0, encoding=enc)
            choix = choisir_colonnes(list(tete.columns), dispositif)
            d = pd.read_csv(io.BytesIO(raw), sep=sep, dtype=str, encoding=enc, usecols=sorted(set(choix.values())))
            return d.rename(columns={v: k for k, v in choix.items()}), choix
        except UnicodeDecodeError:
            continue
        except (pd.errors.ParserError, pd.errors.EmptyDataError) as e:
            raise SchemaError(f"subv_regions : CSV illisible ({e}).") from e
    raise SchemaError("subv_regions : encodage illisible.")


def _jour(s: pd.Series) -> pd.Series:
    """Date calendaire d'une chaîne : `2021/02/04 00:00:00+00`, `2021-02-04T23:00:00Z` -> `2021-02-04` ; horodatage Unix inchangé.
    Le fuseau est ignoré (jour de la convention tel que publié) : une date avec décalage ferait échouer la conversion."""
    s = s.astype("string")
    jour = s.str.extract(r"^\s*(\d{4})[-/](\d{2})[-/](\d{2})")
    iso = jour[0] + "-" + jour[1] + "-" + jour[2]
    return s.where(iso.isna(), iso)


def parse(raw: bytes, source_url: str, sha256: str, jeu: dict, annee_min: int = 2021) -> pd.DataFrame:
    """Une ressource CSV -> aides (sans `aide_id` définitif : voir `assemble`). `SchemaError` si illisible."""
    d, choix = _lire_csv(raw, jeu.get("dispositif"))

    def col(nom):
        return d[nom] if nom in d.columns else pd.Series(pd.NA, index=d.index, dtype="object")
    date = c.parse_dates(_jour(col("date")))
    date = date.fillna(c.parse_dates(_jour(col("date_decision"))))
    versement = col("versement").astype("string").str.extract(r"(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})")[0]
    date = date.fillna(c.parse_dates(versement))
    annee = date.dt.year.astype("Float64").fillna(pd.to_numeric(col("annee"), errors="coerce").astype("Float64"))
    nature = col("nature")
    if "dispositif" in d.columns:
        lib = d["dispositif"].astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
        lib = lib.where(lib.notna() & (lib != ""), pd.NA)
    elif jeu.get("dispositif_fixe"):
        lib = pd.Series(jeu["dispositif_fixe"], index=d.index, dtype="string")
    else:
        lib = pd.Series(pd.NA, index=d.index, dtype="string")
    cle = (str(jeu["id"]) + "|" + col("ref").fillna("").astype(str) + "|" + col("siret").fillna("").astype(str) + "|"
           + date.astype(str).fillna("") + "|" + col("annee").fillna("").astype(str) + "|" + col("montant").fillna("").astype(str)
           + "|" + col("objet").fillna("").astype(str))
    out = pd.DataFrame({
        "_cle": cle,
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": jeu["nom"],
        "dispositif_libelle": lib,
        "annee": annee,
        "date_octroi": date,
        "montant_eur": col("montant").map(c.parse_montant),
        "montant_type": nature.map(_montant_type) if "nature" in d.columns else "subvention",
        "siren": col("siret").map(_siren),
        "instrument": nature,
        "objectif": col("objet"),
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out, dropped = c.keep_valid_amounts(out)
    avant_fenetre = out["annee"].notna() & (out["annee"] < annee_min)
    invalide = out["annee"].isna() | (out["annee"] > ANNEE_MAX) | (out["annee"] < 1900)
    out = out[~avant_fenetre & ~invalide].copy()
    out["_rang"] = c.rang_par_contenu(out["_cle"], c.contenu(out))      # HF-112 : jamais l'ordre du fichier
    out.attrs["dropped"] = dropped + int(invalide.sum())
    out.attrs["hors_fenetre"] = int(avant_fenetre.sum())
    return out


def assemble(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Concatène les ressources, retire les doublons entre ressources, calcule les `aide_id`."""
    dropped = sum(f.attrs.get("dropped", 0) for f in frames)
    hors = sum(f.attrs.get("hors_fenetre", 0) for f in frames)
    frames = [f for f in frames if len(f)]
    if not frames:
        out = pd.DataFrame({k: pd.Series(dtype="object") for k in AIDES_COLUMNS})
        out = c.finish(out, dropped)
        out.attrs["hors_fenetre"], out.attrs["doublons_entre_ressources"] = hors, 0
        return out
    d = pd.concat(frames, ignore_index=True)
    avant = len(d)
    d = d.drop_duplicates(subset=["_cle", "_rang"], keep="first").reset_index(drop=True)
    d = c.identifier_lignes(d, NAME, d[["_cle"]])
    out = c.finish(d.drop(columns=["_cle", "_rang"]), dropped)
    out.attrs["hors_fenetre"], out.attrs["doublons_entre_ressources"] = hors, avant - len(d)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Acquisition

def _avec_reprises(f):
    """Appelle `f()` ; trois reprises (15, 45, 90 s) sur échec réseau ou HTTP 5xx (en plus des reprises d'`eustrat.http`)."""
    for attente in (*ATTENTES_PAGE, None):
        try:
            return f()
        except SourceError as e:
            erreur_serveur = "échec réseau" in str(e) or re.search(r"HTTP 5\d\d", str(e))
            if attente is None or not erreur_serveur:
                raise
            time.sleep(attente)


def lire_xlsx(raw: bytes, jeu: dict) -> bytes:
    """Classeur Excel (Hauts-de-France, REHA) -> CSV des seules colonnes utiles (UTF-8). La feuille est lue en flux
    (`read_only`) et seules les cellules des colonnes retenues sont gardées : le nom du tiers attributaire et l'enseigne
    ne sont jamais copiés. `SchemaError` si une colonne obligatoire manque."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as e:                       # classeur corrompu : zip, XML...
        raise SchemaError(f"subv_regions : classeur illisible ({type(e).__name__}).") from e
    try:
        lignes = wb.worksheets[0].iter_rows(values_only=True)
        en_tete = next(lignes, None)
        if not en_tete:
            raise SchemaError("subv_regions : classeur vide.")
        noms = [str(x) if x is not None else "" for x in en_tete]
        choix = choisir_colonnes(noms, jeu.get("dispositif"))
        idx = {nom: i for i, nom in enumerate(noms)}
        pos = sorted({idx[v] for v in choix.values()})
        cols = [noms[i] for i in pos]
        out = []
        for lg in lignes:
            ligne = []
            for i in pos:
                v = lg[i] if i < len(lg) else None
                if isinstance(v, float) and v == int(v) and abs(v) >= 1e6:      # SIRET lu en nombre flottant
                    v = int(v)
                ligne.append(v.date().isoformat() if hasattr(v, "date") else v)
            out.append(ligne)
    finally:
        wb.close()
    return pd.DataFrame(out, columns=cols, dtype=object).to_csv(index=False).encode("utf-8")


def parametres_page(choix: dict[str, str], cfg: dict, jeu: dict, annee_min: int) -> dict:
    """Paramètres de la première page : colonnes utiles seulement, filtre serveur sur l'année (ou la date)."""
    p = {"page_size": int(cfg["page_size"]), "columns": ",".join(sorted(set(choix.values())))}
    if jeu.get("filtre_serveur", True):
        if "annee" in choix:
            p[f"{choix['annee']}__greater"] = annee_min
        elif "date" in choix:
            p[f"{choix['date']}__greater"] = f"{annee_min}-01-01"
    return p


def lire_tabular(rid: str, jeu: dict, cfg: dict) -> tuple[bytes, dict]:
    """Toutes les lignes utiles d'une ressource via tabular-api -> (CSV des colonnes utiles, choix de colonnes)."""
    base = cfg["url"].format(rid=rid)
    prof = _avec_reprises(lambda: fetch_json(base + "profile/"))
    en_tete = list((prof.get("profile") or {}).get("header") or [])
    if not en_tete:
        raise SourceError(f"subv_regions : profil vide ({rid}).")
    choix = choisir_colonnes(en_tete, jeu.get("dispositif"))
    params = parametres_page(choix, cfg, jeu, int(cfg["annee_min"]))
    url, rows, total, pages = base + "data/", [], None, 0
    while url:
        if urlparse(url).netloc != HOTE_TABULAR:
            raise SourceError(f"subv_regions : lien de page hors {HOTE_TABULAR}.")
        pages += 1
        if pages > int(cfg["pages_max"]):
            raise SourceError(f"subv_regions : plafond de {cfg['pages_max']} pages dépassé ({rid}).")
        page = _avec_reprises(lambda: fetch_json(url, params=params if pages == 1 else None))
        rows += page.get("data") or []
        total = (page.get("meta") or {}).get("total", total)
        url = (page.get("links") or {}).get("next")
    if total is not None and len(rows) != total:
        raise SourceError(f"subv_regions : {len(rows)} lignes reçues sur {total} annoncées ({rid}).")
    cols = sorted(set(choix.values()))
    d = pd.DataFrame(rows, columns=cols, dtype=object)
    return d.to_csv(index=False).encode("utf-8"), choix


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    import hashlib
    cfg = settings()["collecte"]["sources"][NAME]
    annee_min = int(cfg["annee_min"])
    frames, sautees, lues = [], 0, 0
    for jeu in cfg["jeux"]:
        n_jeu = 0
        for r in jeu["ressources"]:
            rid = str(r["id"])
            if r.get("annee") and int(r["annee"]) < annee_min:
                continue
            try:
                raw = None
                if r.get("acces") == "direct":
                    try:
                        f = fetch(r["url"])                  # jamais enregistré : il contient les noms de bénéficiaires
                        raw, sha, url = f.content, f.sha256, r["url"]
                    except SourceError as e:                 # connexion coupée : repli sur l'API tabulaire (colonnes utiles)
                        run.warn(f"{NAME} : téléchargement direct impossible ({jeu['id']}), repli tabular-api : {str(e)[-60:]}")
                if r.get("acces") == "xlsx":
                    f = _avec_reprises(lambda: fetch(r["url"]))      # une requête par ressource et par semaine
                    sha, url = f.sha256, r["url"]
                    raw = lire_xlsx(f.content, jeu)                  # le classeur n'est pas conservé (noms de tiers)
                ecrire = raw is not None and r.get("acces") == "xlsx"
                if raw is None:
                    raw, _ = lire_tabular(rid, jeu, cfg)
                    sha, url = hashlib.sha256(raw).hexdigest(), cfg["url"].format(rid=rid) + "data/"
                    ecrire = True
                if ecrire:
                    dest = Path(raw_dir) / "subv_regions" / f"{jeu['id']}_{rid[:8]}.csv"
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(raw)                    # colonnes utiles seulement : rejouable sans nom
                run.input(f"{NAME}_{jeu['id']}_{rid[:8]}", url=url, sha256=sha, bytes=len(raw))
                df = parse(raw, url, sha, jeu, annee_min)
                frames.append(df)
                n_jeu += len(df)
                lues += 1
            except SourceError as e:
                sautees += 1
                run.warn(f"{NAME} : ressource sautée ({jeu['id']}, {rid[:8]}) : {str(e)[:120]}")
            except (SchemaError, ValueError, UnicodeError) as e:
                sautees += 1
                run.warn(f"{NAME} : ressource illisible sautée ({jeu['id']}, {rid[:8]}) : {str(e)[:80]}")
        run.count(f"{NAME}.{jeu['id']}.lignes", n_jeu)
    if not frames:
        raise SourceError("subv_regions : aucune ressource lisible.")
    df = assemble(frames)
    run.input(f"{NAME}_schema", colonnes=sorted(CANDIDATS))     # colonnes de référence : un jeu absent ne déclenche pas d'alerte
    run.count(f"{NAME}.ressources_lues", lues)
    run.count(f"{NAME}.ressources_sautees", sautees)
    run.count(f"{NAME}.hors_fenetre", df.attrs.get("hors_fenetre", 0))
    run.count(f"{NAME}.doublons_entre_ressources", df.attrs.get("doublons_entre_ressources", 0))
    c.report_dropped(run, NAME, df)
    return df
