"""Subventions des collectivités et opérateurs publics HORS schéma SCDL (HF-98, statut : approuvée).

Le catalogue data.gouv expose des jeux de subventions qui ne déclarent pas le schéma `scdl/subventions` (source `scdl_subventions`).
Découverte (API documentée `/api/1/datasets/`, 1 requête/s/hôte, User-Agent du projet) :
- seuls les éditeurs d'une LISTE BLANCHE publique (`config/fr/settings.yaml`, `editeurs` : État et opérateurs, Régions, départements,
  métropoles, grandes communes) sont interrogés, un éditeur à la fois, pour chaque mot-clé (`mots_cles`) ;
- un jeu déjà collecté par `scdl_subventions` (même identifiant de jeu ou de ressource) est écarté ; le nombre de jeux lus est plafonné
  (`plafond_jeux`) ; une licence qui n'est pas dans `licences_acceptees` (Licence Ouverte, ODbL, CC BY) écarte le jeu ; la licence retenue
  est notée pour chaque jeu ;
- lecture des ressources CSV par `tabular-api.data.gouv.fr` (seul moyen d'atteindre les ressources hébergées hors de la liste d'hôtes
  autorisés) : profil, puis les seules colonnes utiles page par page ; un profil absent est un écart (motif noté), jamais un contournement.
  Une réponse 401, 403 ou 429 arrête la lecture de l'hôte pour cette collecte : aucun contournement (captcha, connexion, défi JS, API
  interne non documentée).
Heuristique de colonnes (`choisir_colonnes`) : montant, SIRET ou SIREN, date ou année, objet, attribuant ; JAMAIS un nom de bénéficiaire. Un jeu
dont le montant ou la date/l'année n'est pas reconnu est ÉCARTÉ, avec son motif (rapport de découverte). Les aides passent ensuite par
le nettoyage HF-94 (quarantaine, doublons, nature du montant, seuils de publication) et par le masquage des personnes physiques.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from eustrat.http import SourceError, fetch_json
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import AIDES_COLUMNS, SchemaError

from . import _common as c
from .subv_regions import _avec_reprises, _jour, _siren

NAME = "scdl_hors_schema"
ANNEE_MAX = 2030
HOTE_TABULAR = "tabular-api.data.gouv.fr"

# colonne logique -> noms normalisés (minuscules, sans accent ni ponctuation) par ordre de préférence ; puis préfixes
CANDIDATS: dict[str, tuple[str, ...]] = {
    "montant": ("montant", "montantsubvention", "montantdelasubvention", "montantvote", "montantattribue", "montantaccorde",
                "montanttotal", "montantverse", "montantpaye", "montanteuros", "montantdelaide", "sommeattribuee", "subvention", "mntsubvention"),
    "siret": ("siret", "siretbeneficiaire", "idbeneficiaire", "numerosiret", "numsiret", "siren", "sirenbeneficiaire",
              "identifiantbeneficiaire", "idbeneficiaire", "numerosirenbeneficiaire"),
    "date": ("dateconvention", "datedeconvention", "datedecision", "datededecision", "datedeladecision", "dateattribution", "datevote",
             "datedeliberation", "datecommission", "datedevote", "dateoctroi", "date"),
    "annee": ("annee", "exercice", "anneebudgetaire", "annedecision", "anneeattribution", "millesime", "anneedeversement"),
    "objet": ("objet", "objetdelasubvention", "objetdeladecision", "objetdelademande", "libelle", "descriptif", "nature"),
    "attribuant": ("nomattribuant", "attribuant", "collectiviteattributrice", "collectiviteattributaire", "collectivite", "financeur", "organisme", "service", "direction"),
}
# jamais lues : noms de bénéficiaires, adresses et coordonnées (garde-fou en plus du choix explicite des colonnes)
INTERDITES = re.compile(r"nom(beneficiaire|tiers|attributaire|association|organisme)|beneficiairenom|raisonsociale|denomination|prenom|"
                        r"^beneficiaire$|^tiers$|^association$|adresse|telephone|courriel|mail|latitude|longitude|geopoint|pointgeo|rna$")
REFUS = re.compile(r"HTTP (401|403|429)\b")


def est_refus(message: str) -> bool:
    """Réponse de refus ou de limitation (401, 403, 429) : la lecture de l'hôte s'arrête, sans contournement."""
    return bool(REFUS.search(str(message)))


# repli par expression régulière sur le nom normalisé quand aucun nom exact ne correspond (« Date de la convention de subvention »)
REPLI = {"montant": re.compile(r"^montant"), "siret": re.compile(r"siret|siren|^identification.*benefici|^idbenefici"),
         "date": re.compile(r"^date.*(convention|decision|attribut|vote|octroi|delib|commission)"),
         "annee": re.compile(r"^(exercice|annee|publication)"), "objet": re.compile(r"^objet"),
         "attribuant": re.compile(r"^nom.*attribuant")}
NOM_BENEFICIAIRE = re.compile(r"benefici|tiers|attributaire|association|organisme|raisonsociale|denomination")
ANNEE_TITRE = re.compile(r"(?<!\d)(20[0-3]\d)(?!\d)")


def annee_deduite(en_tete: list[str], titre: str | None, montant: str | None) -> int | None:
    """Année unique d'un jeu sans colonne de date : celle du nom de la colonne de montant (« Montant 2013 »), à défaut celle, seule, du titre."""
    if re.search(r"a partir de|depuis|jusqu|\bau\b|\bde 20\d\d a\b", c.norm_col_espaces(str(titre or ""))):
        titre = None                                  # titre couvrant plusieurs années : aucune année unique à en déduire
    for texte in (montant, titre):
        annees = set(ANNEE_TITRE.findall(str(texte or "")))
        if len(annees) == 1:
            return int(annees.pop())
    return None


def choisir_colonnes(en_tete: list[str], titre: str | None = None, verifier_beneficiaire: bool = True) -> dict[str, str]:
    """Colonne logique -> nom exact de l'en-tête. `SchemaError` (avec le motif) si le montant, l'année ou la date, ou tout repère de
    bénéficiaire (identifiant, nom ou objet) manque. Sans colonne de date, l'année est déduite du nom de la colonne de montant ou du
    titre (`choix["annee_fixe"]`, valeur textuelle). Les en-têtes entourés de guillemets sont comparés sans guillemets."""
    par_norm: dict[str, str] = {}
    for nom in en_tete:
        par_norm.setdefault(c.norm_col(nom), nom)
    choix: dict[str, str] = {}
    for logique, variantes in CANDIDATS.items():
        for v in variantes:
            if v in par_norm and not INTERDITES.search(v):
                choix[logique] = par_norm[v]
                break
        else:
            for norm, brut in par_norm.items():
                if REPLI[logique].search(norm) and not INTERDITES.search(norm):
                    choix[logique] = brut
                    break
    manque = [] if "montant" in choix else ["montant"]
    if "annee" not in choix and "date" not in choix:
        an = annee_deduite(en_tete, titre, choix.get("montant"))
        if an is None:
            manque.append("année ou date")
        else:
            choix["annee_fixe"] = str(an)
    if verifier_beneficiaire and not manque and "siret" not in choix and "objet" not in choix and not any(NOM_BENEFICIAIRE.search(n) for n in par_norm):
        manque.append("bénéficiaire (identifiant, nom ou objet) : agrégat sans bénéficiaire, non rattachable")
    if manque:
        raise SchemaError("colonnes essentielles non reconnues : " + ", ".join(manque) + f" (en-tête : {', '.join(map(str, en_tete))[:140]})")
    if any(INTERDITES.search(c.norm_col(v)) for k, v in choix.items() if k != "annee_fixe"):
        raise SchemaError("colonne interdite sélectionnée.")
    return choix


def colonnes_lues(choix: dict[str, str]) -> list[str]:
    return sorted({v for k, v in choix.items() if k != "annee_fixe"})


# ---------------------------------------------------------------------------------------------------------------
# Découverte
def ressources_csv(ds: dict) -> list[dict]:
    res = []
    for r in sorted(ds.get("resources") or [], key=lambda x: str(x.get("id"))):
        fmt = str(r.get("format") or "").lower()
        url = str(r.get("url") or "")
        if (r.get("type") or "main") == "main" and (fmt == "csv" or url.lower().split("?")[0].endswith(".csv")):
            res.append(r)
    return res


def decouvrir(cfg: dict, get, exclus: set[str], ressources_exclues: set[str] | None = None) -> tuple[list[dict], list[dict]]:
    """(jeux retenus, jeux écartés avec motif). `get(url, params)` renvoie la page JSON de l'API data.gouv. Un jeu d'un éditeur hors
    liste blanche n'est jamais retenu ; un jeu est compté une seule fois ; l'ordre suit celui de la liste blanche puis l'identifiant."""
    ressources_exclues = ressources_exclues or set()
    blancs = {e["id"]: e for e in cfg["editeurs"]}
    vus: dict[str, dict] = {}
    for e in cfg["editeurs"]:
        for mot in cfg["mots_cles"]:
            page = 1
            while page <= 3:
                j = get(cfg["url"], {"organization": e["id"], "q": mot, "page_size": 50, "page": page})
                for d in j.get("data") or []:
                    org = (d.get("organization") or {}).get("id")
                    if org in blancs and d["id"] not in vus:
                        vus[d["id"]] = {**d, "_editeur": e}
                if not j.get("next_page"):
                    break
                page += 1
    ordre = {e["id"]: i for i, e in enumerate(cfg["editeurs"])}
    retenus, ecartes = [], []
    acceptees = cfg.get("licences_acceptees") or {}
    for d in sorted(vus.values(), key=lambda x: (ordre[x["_editeur"]["id"]], x["id"])):
        base = {"jeu": d["id"], "titre": str(d.get("title") or "")[:90], "editeur": d["_editeur"]["nom"], "licence": d.get("license")}
        rids = {str(r.get("id")) for r in d.get("resources") or []}
        if d["id"] in exclus or (rids & ressources_exclues and rids <= ressources_exclues | {x for x in rids if x in ressources_exclues}):
            ecartes.append({**base, "motif": "déjà collecté par scdl_subventions (même jeu ou même ressource)"})
        elif d.get("license") not in acceptees:
            ecartes.append({**base, "motif": f"licence non retenue ({d.get('license') or 'non précisée'}) : Licence Ouverte, ODbL ou CC BY attendues"})
        elif not ressources_csv(d):
            ecartes.append({**base, "motif": "aucune ressource CSV principale"})
        elif len(retenus) >= int(cfg["plafond_jeux"]):
            ecartes.append({**base, "motif": f"plafond de {cfg['plafond_jeux']} jeux par collecte atteint"})
        else:
            retenus.append(d)
    return retenus, ecartes


# ---------------------------------------------------------------------------------------------------------------
# Lecture et normalisation
def parse(raw: bytes, source_url: str, sha256: str, jeu: dict, annee_min: int = 2016) -> pd.DataFrame:
    """CSV des colonnes utiles -> aides (sans `aide_id` définitif : voir `assemble`). `SchemaError` si les colonnes essentielles manquent."""
    premiere = raw[:65536].split(b"\n", 1)[0]
    sep = ";" if premiere.count(b";") > premiere.count(b",") else ","
    try:
        tete = pd.read_csv(io.BytesIO(raw), sep=sep, nrows=0, encoding="utf-8-sig")
        choix = choisir_colonnes(list(tete.columns), jeu.get("titre"), verifier_beneficiaire=False)   # déjà vérifié sur l'en-tête complet
        d = pd.read_csv(io.BytesIO(raw), sep=sep, dtype=str, encoding="utf-8-sig", usecols=colonnes_lues(choix))
    except UnicodeDecodeError as e:
        raise SchemaError(f"CSV illisible ({e})") from e
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as e:
        raise SchemaError(f"CSV illisible ({e})") from e
    d = d.rename(columns={v: k for k, v in choix.items() if k != "annee_fixe"})
    if "annee_fixe" in choix:
        d["annee"] = choix["annee_fixe"]

    def col(nom):
        return d[nom] if nom in d.columns else pd.Series(pd.NA, index=d.index, dtype="object")
    date = c.parse_dates(_jour(col("date")))
    texte_annee = col("annee").astype("string")
    an_col = pd.to_numeric(texte_annee, errors="coerce").astype("Float64")
    an_col = an_col.fillna(pd.to_numeric(texte_annee.str.extract(r"(?<!\d)(20[0-3]\d)(?!\d)")[0], errors="coerce").astype("Float64"))   # « CA 2018 »
    annee = date.dt.year.astype("Float64").fillna(an_col)
    cle = (str(jeu["id"]) + "|" + col("siret").fillna("").astype(str) + "|" + date.astype(str).fillna("") + "|" + col("annee").fillna("").astype(str)
           + "|" + col("montant").fillna("").astype(str) + "|" + col("objet").fillna("").astype(str))
    out = pd.DataFrame({
        "_cle": cle, "aide_id": pd.NA, "source": NAME, "dispositif_source": jeu["nom"], "annee": annee, "date_octroi": date,
        "montant_eur": col("montant").map(c.parse_montant), "montant_type": "subvention", "siren": col("siret").map(_siren),
        "instrument": pd.Series("subvention", index=d.index, dtype="string"),
        "objectif": col("objet"), "source_url": source_url, "source_sha256": sha256})
    out, dropped = c.keep_valid_amounts(out)
    avant_fenetre = out["annee"].notna() & (out["annee"] < annee_min)
    invalide = out["annee"].isna() | (out["annee"] > ANNEE_MAX) | (out["annee"] < 1900)
    out = out[~avant_fenetre & ~invalide].copy()
    out["_rang"] = c.rang_par_contenu(out["_cle"], c.contenu(out))      # HF-112 : jamais l'ordre du fichier
    out.attrs["dropped"] = dropped + int(invalide.sum())
    out.attrs["hors_fenetre"] = int(avant_fenetre.sum())
    return out


def assemble(frames: list[pd.DataFrame]) -> pd.DataFrame:
    dropped = sum(f.attrs.get("dropped", 0) for f in frames)
    hors = sum(f.attrs.get("hors_fenetre", 0) for f in frames)
    frames = [f for f in frames if len(f)]
    if not frames:
        out = c.finish(pd.DataFrame({k: pd.Series(dtype="object") for k in AIDES_COLUMNS}), dropped)
        out.attrs["hors_fenetre"], out.attrs["doublons_entre_ressources"] = hors, 0
        return out
    d = pd.concat(frames, ignore_index=True)
    avant = len(d)
    d = d.drop_duplicates(subset=["_cle", "_rang"], keep="first").reset_index(drop=True)
    d = c.identifier_lignes(d, NAME, d[["_cle"]])
    out = c.finish(d.drop(columns=["_cle", "_rang"]), dropped)
    out.attrs["hors_fenetre"], out.attrs["doublons_entre_ressources"] = hors, avant - len(d)
    return out


def lire_tabular(rid: str, cfg: dict, titre: str | None = None) -> tuple[bytes, dict]:
    """Toutes les lignes utiles d'une ressource par tabular-api -> (CSV des colonnes utiles, choix). `SourceError` si le profil est absent,
    `SchemaError` si les colonnes essentielles ne sont pas reconnues."""
    base = cfg["tabular"].format(rid=rid)
    prof = _avec_reprises(lambda: fetch_json(base + "profile/"))
    brut = list((prof.get("profile") or {}).get("header") or [])
    en_tete = [h.strip('"') for h in brut]                        # certains jeux publient des en-têtes entourés de guillemets
    if not en_tete:
        raise SourceError(f"profil vide ({rid})")
    choix = choisir_colonnes(en_tete, titre)
    cols = colonnes_lues(choix)
    guillemets = brut != en_tete
    params = {"page_size": int(cfg["page_size"])}
    if not guillemets:                                            # demande des seules colonnes utiles (jamais le nom du bénéficiaire)
        params["columns"] = ",".join(cols)
    url, rows, total, pages = base + "data/", [], None, 0
    while url:
        if urlparse(url).netloc != HOTE_TABULAR:
            raise SourceError(f"lien de page hors {HOTE_TABULAR}")
        pages += 1
        if pages > int(cfg["pages_max"]):
            raise SourceError(f"plafond de {cfg['pages_max']} pages dépassé ({rid})")
        page = _avec_reprises(lambda: fetch_json(url, params=params if pages == 1 else None))
        rows += page.get("data") or []
        total = (page.get("meta") or {}).get("total", total)
        url = (page.get("links") or {}).get("next")
    if total is not None and len(rows) != total:
        raise SourceError(f"{len(rows)} lignes reçues sur {total} annoncées ({rid})")
    if guillemets:                                                # colonnes demandées impossibles : on ne garde que les colonnes utiles
        rows = [{k.strip('"'): v for k, v in r.items()} for r in rows]
    d = pd.DataFrame(rows, dtype=object)
    d = d[[x for x in cols if x in d.columns]]
    if "annee_fixe" in choix:
        d["annee_deduite"] = choix["annee_fixe"]
    return d.to_csv(index=False).encode("utf-8"), choix


def _get_api(url: str, params: dict | None = None) -> dict:
    return _avec_reprises(lambda: fetch_json(url, params=params))


def _exclusions_scdl(cfg: dict) -> tuple[set[str], set[str]]:
    """Identifiants de jeu et de ressource déjà collectés par `scdl_subventions` (catalogue du schéma `scdl/subventions`)."""
    jeux, res, page = set(), set(), 1
    while page <= 10:
        j = _get_api(cfg["url"], {"schema": "scdl/subventions", "page_size": 100, "page": page})
        for d in j.get("data") or []:
            jeux.add(d["id"])
            res |= {str(r.get("id")) for r in d.get("resources") or []}
        if not j.get("next_page"):
            break
        page += 1
    for jeu in settings()["collecte"]["sources"]["subv_regions"]["jeux"]:       # jeux déjà lus par `subv_regions`
        if jeu.get("dataset_id"):
            jeux.add(str(jeu["dataset_id"]))
        res |= {str(r["id"]) for r in jeu.get("ressources") or []}
    return jeux, res


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    exclus, res_exclues = _exclusions_scdl(cfg)
    retenus, ecartes = decouvrir(cfg, _get_api, exclus, res_exclues)
    trouves = len(retenus) + len(ecartes)
    frames, lus, arret = [], [], False
    for d in retenus:
        ed = d["_editeur"]
        lic = cfg["licences_acceptees"][d["license"]]
        jeu = {"id": d["id"], "nom": ed["nom"], "licence": lic, "titre": d.get("title")}
        lignes_jeu, motifs, n_res = 0, [], 0
        for r in ressources_csv(d):
            if arret:
                motifs.append("lecture arrêtée pour cette collecte (refus ou limitation de l'hôte)")
                break
            rid = str(r["id"])
            if rid in res_exclues:
                motifs.append(f"ressource {rid[:8]} : déjà collectée par scdl_subventions")
                continue
            try:
                raw, _ = lire_tabular(rid, cfg, d.get("title"))
                url = cfg["tabular"].format(rid=rid) + "data/"
                sha = hashlib.sha256(raw).hexdigest()
                dest = Path(raw_dir) / NAME / f"{d['id'][:12]}_{rid[:8]}.csv"
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(raw)                     # colonnes utiles seulement : aucun nom de bénéficiaire
                run.input(f"{NAME}_{rid[:8]}", url=url, sha256=sha, bytes=len(raw))
                df = parse(raw, url, sha, jeu, int(cfg["annee_min"]))
                frames.append(df)
                lignes_jeu += len(df)
                n_res += 1
            except SchemaError as e:
                motifs.append(f"ressource {rid[:8]} : {str(e)[:160]}")
            except SourceError as e:
                if est_refus(e):
                    arret = True
                    motifs.append(f"ressource {rid[:8]} : refus ou limitation de l'hôte ({str(e)[-40:]}), lecture arrêtée sans contournement")
                else:
                    motifs.append(f"ressource {rid[:8]} : non lisible par tabular-api ({str(e)[-80:]})")
        if lignes_jeu:
            lus.append({"jeu": d["id"], "titre": str(d.get("title") or "")[:90], "editeur": ed["nom"], "type": ed.get("type"),
                        "licence": lic, "ressources_lues": n_res, "lignes": lignes_jeu})
        else:
            ecartes.append({"jeu": d["id"], "titre": str(d.get("title") or "")[:90], "editeur": ed["nom"], "licence": d.get("license"),
                            "motif": "; ".join(motifs) or "aucune ligne exploitable (années hors fenêtre ou montants absents)"})
    df = assemble(frames)
    rapport = {"jeux_trouves": trouves, "jeux_retenus": len(lus), "jeux_ecartes": len(ecartes), "lus": lus,
               "ecartes": ecartes, "lignes": int(len(df)),
               "montant_total_eur": float(df["montant_eur"].sum()) if len(df) else 0.0,
               "annees": sorted(int(a) for a in df["annee"].dropna().unique()) if len(df) else [],
               "editeurs": sorted({x["editeur"] for x in lus})}
    Path(raw_dir).mkdir(parents=True, exist_ok=True)
    (Path(raw_dir) / f"{NAME}_decouverte.json").write_text(json.dumps(rapport, ensure_ascii=False, indent=1), encoding="utf-8")
    run.input(f"{NAME}_schema", colonnes=sorted(CANDIDATS))
    run.count(f"{NAME}.jeux_trouves", rapport["jeux_trouves"])
    run.count(f"{NAME}.jeux_retenus", len(lus))
    run.count(f"{NAME}.jeux_ecartes", len(ecartes))
    c.report_dropped(run, NAME, df)
    if not frames:
        raise SourceError(f"{NAME} : aucun jeu lisible ({len(ecartes)} écarté(s)).")
    return df
