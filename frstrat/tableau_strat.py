"""Tableau de bord HTML de la stratégie Strat-Fr (Task 11, D1) : résultats de `results/fr/<version>/` → JSON embarqué.

Même chaîne que le tableau de collecte (`frstrat/collecte/tableau.py`) : un gabarit HTML autonome, un marqueur
remplacé par les données. Entrées : `results/fr/CURRENT` (nom du dossier de la version) et ses tables ; l'état de la
collecte est lu dans le manifeste de collecte par `frstrat.collecte.lecture` (seule porte d'entrée vers la collecte).

Règles tenues ici :
- aucune valeur codée en dur : tout chiffre affiché vient d'une table ; une colonne absente est omise (jamais inventée) ;
- aucune donnée individuelle : ni SIREN, ni nom de personne ; les montants sont transmis en k€ (jamais de suite de
  neuf chiffres) ;
- sans résultats, la page se rend avec des messages d'attente qui disent quelle commande produit les résultats.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from frstrat import assistant, ciblage_profil, config, historique, mcda, pertinence, strategie
from frstrat.collecte import lecture
from frstrat.collecte.tableau import LICENCES
from frstrat.justification import AVERTISSEMENT

GABARIT = Path(__file__).with_name("tableau_strat_gabarit.html")
MARQUEUR = "/*DONNEES*/null"
MARQUEUR_LIEN = "{{LIEN_COLLECTE}}"
HYPOTHESES_MD = Path(__file__).with_name("docs") / "HYPOTHESES.md"
HORIZONS = (2027, 2028, 2029)
TAILLE_MAX = 3_000_000                       # octets de JSON embarqué
COMMANDE = "python -m frstrat strategie"
SECTIONS = ("vue-ensemble", "opportunites", "feuille-de-route", "appels-a-projets", "activites-clients", "profil", "previsions",
            "multicritere", "scenarios", "synthese", "methode", "dispositif", "france-2030", "causalite", "stabilite")
ATTENTE = {
    "vue-ensemble": "Stratégie 2027-2029 en attente de résultats : lancer `{c}` pour produire les prévisions.",
    "opportunites": "Opportunités ouvertes en attente : elles se lisent dans la table « aap » publiée par la collecte, "
                    "puis dans les résultats de `{c}`.",
    "feuille-de-route": "Feuille de route en attente de résultats : lancer `{c}`.",
    "appels-a-projets": "Appels à projets en attente de collecte : la stratégie les prévoit à partir de la table « aap » "
                        "publiée par la collecte, puis de `{c}`.",
    "activites-clients": "Activités et clients en attente de résultats : lancer `{c}`.",
    "profil": "Ciblage par profil de client en attente de résultats : lancer `{c}`.",
    "synthese": "Note de synthèse en attente de résultats : lancer `{c}`.",
    "previsions": "Prévisions par dispositif en attente de résultats : lancer `{c}`.",
    "multicritere": "Classement multicritère en attente de résultats : lancer `{c}`.",
    "scenarios": "Scénarios en attente de résultats : lancer `{c}`.",
    "methode": "Tableau des modèles candidats en attente de résultats : lancer `{c}`.",
    "causalite": "Étude de causalité en attente de résultats : lancer `{c}` (étape finale de la chaîne).",
    "stabilite": "Stabilité du classement en attente de résultats : lancer `{c}` (étape finale de la chaîne) ou "
                 "`python -m frstrat.stabilite`.",
    "dispositif": "Fiche d'un dispositif en attente de résultats : lancer `{c}`.",
    "france-2030": "France 2030 en attente de résultats : lancer `{c}` après une collecte qui contient le jeu ADEME « Programmes d'État ».",
}


# ---------------------------------------------------------------------------------------------------------------
# Lecture défensive
def _nan(x) -> bool:
    if x is None:
        return True
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def _f(x, nd: int | None = 4):
    """Nombre JSON-sûr (None si absent ou non fini), arrondi à `nd` décimales."""
    if _nan(x):
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    if math.isinf(v):
        return None
    return round(v, nd) if nd is not None else v


def _fourchette_env(x) -> dict:
    c, b, h = _f(x.get("enveloppe_prevue")), _f(x.get("enveloppe_bas")), _f(x.get("enveloppe_haut"))
    if c is None or b is None or h is None or c <= 0 or h > 20 * c:
        return {"eb": None, "eh": None}
    return {"eb": _k(b), "eh": _k(h)}


def _k(x):
    """Euros → k€ (une décimale) : aucune suite de neuf chiffres dans la page."""
    v = _f(x, None)
    return None if v is None else round(v / 1000.0, 1)


def _s(x):
    return None if _nan(x) or str(x) == "" else str(x)


def _b(x):
    return None if _nan(x) else bool(x)


def _c(d: dict) -> dict:
    """Retire les valeurs absentes."""
    return {k: v for k, v in d.items() if v is not None}


def _lire_json(dossier: Path, nom: str):
    try:
        return json.loads((dossier / nom).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lire_table(dossier: Path, nom: str) -> pd.DataFrame | None:
    try:
        t = pd.read_parquet(dossier / f"{nom}.parquet")
    except (OSError, ValueError, ImportError):
        return None
    return t if len(t) else None


def _val(ligne: pd.Series, col: str):
    return ligne[col] if col in ligne.index else None


def dossier_courant(base: Path | None = None, version: str | None = None) -> Path | None:
    """Dossier des résultats : `version` donnée, sinon celle de `CURRENT` ; None s'il n'existe pas."""
    base = Path(base) if base is not None else config.RESULTS
    if version is None:
        try:
            version = (base / "CURRENT").read_text(encoding="utf-8").strip()
        except OSError:
            return None
    d = base / version
    return d if version and d.is_dir() else None


# ---------------------------------------------------------------------------------------------------------------
# Collecte (via frstrat.collecte.lecture)
def _collecte(meta: dict | None, collecte_base: Path | None) -> dict | None:
    """État de la collecte lue par la stratégie : version, date, complet/partiel, alertes, sources, version plus récente."""
    version = (meta or {}).get("version_collecte")
    man = None
    try:
        man = lecture.manifest(version, collecte_base)            # version None : dernière collecte publiée
    except (OSError, ValueError, KeyError):
        man = None
    try:
        recentes = lecture.versions(collecte_base)
    except OSError:
        recentes = []
    if man is None and not meta:
        return None
    from frstrat.collecte import actualites as moteur
    out = {"version": (man or {}).get("version") or version,
           "date": (man or {}).get("date") or (meta or {}).get("date_collecte"),
           "statut": (man or {}).get("statut") or (meta or {}).get("statut_collecte"),
           "origine": "manifeste" if man else "meta"}
    if man:
        out["alertes"] = [moteur.alerte_lisible(a) for a in man.get("alertes", [])]
        out["sources"] = [_c({"nom": k, "statut": s.get("statut"), "lignes": int(s.get("lignes") or 0),
                              "licence": LICENCES.get(k), "sante": (s.get("qualite") or {}).get("sante"),
                              "motifs": (s.get("qualite") or {}).get("motifs")})
                          for k, s in (man.get("sources") or {}).items()]
        out["qualite"] = man.get("qualite")
        nt = {k: s["nettoyage"] for k, s in (man.get("sources") or {}).items() if s.get("nettoyage")}
        if nt:      # bilan de nettoyage avant insertion (HF-94) : agrégats par source, jamais de ligne ni d'identifiant
            tot = dict((man.get("nettoyage") or {}).get("total") or {})
            for k in ("montant_avant_eur", "montant_apres_eur"):    # millions d'euros affichés, pas de grand entier brut
                if k in tot:
                    tot[k.replace("_eur", "_meur")] = round(float(tot.pop(k)) / 1e6, 1)
            out["nettoyage"] = {"total": tot,
                                "natures_exclues_series": (man.get("nettoyage") or {}).get("natures_exclues_series"),
                                "sources": [{"nom": k, "lues": int(b["lignes_lues"]), "corrigees": int(b["corrigees"]), "nettees": int(b["nettees"]),
                                             "quarantaine": int(b["quarantaine"]), "doublons_retires": int(b["doublons_retires"]),
                                             "doublons_probables": int(b["doublons_probables"]),
                                             "avant_meur": round(float(b["montant_avant_eur"]) / 1e6, 1),
                                             "apres_meur": round(float(b["montant_apres_eur"]) / 1e6, 1),
                                             "hors_series_meur": round(float((b.get("hors_series") or {}).get("montant_eur", 0)) / 1e6, 1)}
                                            for k, b in sorted(nt.items())]}
    if recentes and out["version"] and recentes[-1] > out["version"]:
        out["plus_recente"] = recentes[-1]
    return _c(out)


# ---------------------------------------------------------------------------------------------------------------
# Hypothèses HF (registre markdown)
def hypotheses(chemin: Path = HYPOTHESES_MD) -> list[dict]:
    try:
        lignes = chemin.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for ln in lignes:
        m = re.match(r"^\|\s*(HF-\d+)\s*\|(.*)\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*$", ln)
        if m:
            out.append(_c({"id": m.group(1), "texte": m.group(2).strip(), "statut": m.group(3) or None}))
    return out


# ---------------------------------------------------------------------------------------------------------------
# Fiches de justification, mutualisées (blocs communs une seule fois, contributions en k, pas de doublon avec les lignes)
def _empreinte(sha) -> str | None:
    """Début de l'empreinte du fichier brut, par groupes de quatre (jamais une longue suite de chiffres)."""
    e = (sha or "")[:12]
    return " ".join(e[i:i + 4] for i in range(0, len(e), 4)) or None


class _Fiches:
    def __init__(self, doc: dict | None):
        self.doc = doc or {}
        self.communs: list[dict] = []
        self._cid: dict[str, int] = {}
        self.liste: list[dict] = []
        self._idx: dict[str, int] = {}

    def _commun(self, cid: str) -> int | None:
        if cid not in self.doc.get("communs", {}):
            return None
        if cid not in self._cid:
            c = dict(self.doc["communs"][cid])
            c["sources"] = [_c({"source": s.get("source"), "statut": s.get("statut"), "licence": s.get("licence"),
                                "empreinte": _empreinte(s.get("sha256_brut"))})
                            for s in c.get("sources", [])]
            self._cid[cid] = len(self.communs)
            self.communs.append(c)
        return self._cid[cid]

    def idx(self, cle) -> int | None:
        """Indice de la fiche `cle` ("<type>|<id>|<horizon>") dans la liste embarquée, None si elle n'existe pas."""
        if not cle or cle not in self.doc.get("fiches", {}):
            return None
        if cle in self._idx:
            return self._idx[cle]
        f = self.doc["fiches"][cle]
        c = self._commun(f.get("commun"))
        if c is None:
            return None
        ct = f.get("contributions") or {}
        e = _c({"c": c, "v": f.get("variables_principales") or None,
                "k": {x["critere"]: _f(x.get("contribution"), 4) for x in ct.get("criteres", [])} or None,
                "phi": _f(ct.get("phi"), 4)})
        self._idx[cle] = len(self.liste)
        self.liste.append(e)
        return self._idx[cle]


# ---------------------------------------------------------------------------------------------------------------
# Opportunités ouvertes (HF-76 à HF-78)
REGIONS = {"11": "Île-de-France", "24": "Centre-Val de Loire", "27": "Bourgogne-Franche-Comté", "28": "Normandie",
           "32": "Hauts-de-France", "44": "Grand Est", "52": "Pays de la Loire", "53": "Bretagne", "75": "Nouvelle-Aquitaine",
           "76": "Occitanie", "84": "Auvergne-Rhône-Alpes", "93": "Provence-Alpes-Côte d'Azur", "94": "Corse",
           "01": "Guadeloupe", "02": "Martinique", "03": "Guyane", "04": "La Réunion", "06": "Mayotte"}
REGION_NATIONALE = "National ou non précisée"
SEUIL_CLOTURE_JOURS = 30
NOUVEAUTES_MAX = 60                          # opportunités nouvelles ou fermées transmises à la page


def _date(x):
    t = pd.to_datetime(x, errors="coerce")
    return None if pd.isna(t) else t.date()


def opportunites(aap: pd.DataFrame | None, jour: date, familles_prio: set, dispositifs_prio: set) -> dict:
    """Appels du catalogue ouverts ou à venir à la date `jour`, pertinents pour des entreprises.

    Retenus (HF-76) : `origine` « catalogue » (une édition déduite n'a pas de vraies dates), statut « ouvert » ou « a_venir »
    ou date de clôture ≥ `jour`, hors appel dont la clôture est passée (un « ouvert » périmé n'est pas une opportunité) et
    hors appel « hors cible » (bénéficiaires visés sans entreprise, `pertinence.statut_beneficiaires_cibles`). Un appel
    « inconnue » est gardé avec ce statut. Tri : clôture croissante, sans clôture à la fin, puis titre. `lp` : la famille
    (hors « autre ») ou le dispositif de l'appel figure dans les priorités de l'année la plus proche. Lien : https seulement."""
    if aap is None:
        return {"publie": False, "liste": []}
    d = aap
    if "origine" in d.columns:
        d = d[d["origine"].astype("string").fillna("catalogue") == "catalogue"]
    col = lambda c: d[c] if c in d.columns else pd.Series(pd.NA, index=d.index)
    cloture = pd.to_datetime(col("date_cloture"), errors="coerce")
    statut = col("statut").astype("string")
    ouvert = statut.isin(["ouvert", "a_venir"]).fillna(False).astype(bool)
    futur = (cloture.dt.date >= jour).fillna(False).astype(bool)
    passe = (cloture.dt.date < jour).fillna(False).astype(bool)
    d = d[(ouvert | futur) & ~passe]
    liste, hors = [], 0
    for _, x in d.iterrows():
        pe, _motif = pertinence.statut_beneficiaires_cibles(x.get("beneficiaires_cibles"))
        if pe == "hors cible":
            hors += 1
            continue
        c, o = _date(x.get("date_cloture")), _date(x.get("date_ouverture"))
        url = _s(x.get("url"))
        fam, did = _s(x.get("famille")), _s(x.get("dispositif_id"))
        reg = _s(x.get("region_code"))
        liste.append(_c({"t": _s(x.get("titre")) or "Appel sans titre", "f": _s(x.get("financeur")),
                         "r": REGIONS.get(reg, REGION_NATIONALE) if reg else REGION_NATIONALE,
                         "fa": fam, "o": o.isoformat() if o else None, "c": c.isoformat() if c else None,
                         "j": (c - jour).days if c else None, "s": _s(x.get("statut")), "pe": pe,
                         "u": url if url and url.startswith("https://") else None,
                         "di": did, "bt": ciblage_profil.tailles_visees(x.get("beneficiaires_cibles")) or None,
                         "lp": True if (fam and fam != "autre" and fam in familles_prio) or (did and did in dispositifs_prio) else None}))
    liste.sort(key=lambda z: (z.get("c") is None, z.get("c") or "", z["t"]))
    return {"publie": True, "jour": jour.isoformat(), "liste": liste, "n_hors_cible": hors,
            "seuil_jours": SEUIL_CLOTURE_JOURS, "national": REGION_NATIONALE}


# ---------------------------------------------------------------------------------------------------------------
def _criteres(poids: dict | None, type_: str | None = None) -> dict:
    return (poids or {}).get("criteres", {})


def _classements(res: dict, fiches: _Fiches, aap_idx: dict) -> tuple[dict, dict]:
    """Classements multicritères par `<type>|<année>` ; renvoie (classements, libellés de dispositifs)."""
    mcda, rob, poids = res.get("mcda"), res.get("mcda_robustesse"), res.get("poids") or {}
    libelles: dict = {}
    if mcda is None:
        return {}, libelles
    if rob is not None:
        r = rob.set_index(["type", "horizon", "option_id"])
    else:
        r = None
    par = poids.get("par_classement", {})
    out = {}
    crit = [c for c in ("C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8", "C9") if c in mcda.columns]
    argent = ("C3", "C7")
    for (t, h), g in mcda.groupby(["type", "horizon"], sort=True):
        cle = f"{t}|{int(h)}"
        p = par.get(cle, {})
        lignes = []
        for _, x in g.iterrows():
            oid = str(x["option_id"])
            c, cb, ch = {}, {}, {}
            for k in crit:
                v = _f(x[k], 4) if k not in argent else _k(x[k])
                if v is not None:
                    c[k] = v
                for suf, dst in (("_bas", cb), ("_haut", ch)):
                    if f"{k}{suf}" in mcda.columns:
                        w = _f(x[f"{k}{suf}"], 4) if k not in argent else _k(x[f"{k}{suf}"])
                        # montant : borne masquée si elle s'écarte de plus d'un facteur 20 du central (HF-64)
                        if w is not None and k in argent and v and (w > 20 * v or w < v / 20):
                            w = None
                        if w is not None:
                            dst[k] = w
            rr = r.loc[(t, h, oid)] if r is not None and (t, h, oid) in r.index else None
            ligne = {"i": oid if t != "aap" else None, "s": aap_idx.get(oid) if t == "aap" else None,
                     "l": _s(x.get("libelle")) if t != "aap" else None,
                     "fa": _s(_val(x, "famille")), "rg": int(x["rang"]) if not _nan(x.get("rang")) else None,
                     "phi": _f(x.get("phi")), "rt": int(x["rang_topsis"]) if not _nan(x.get("rang_topsis")) else None,
                     "tc": _f(x.get("topsis_c")), "c": c or None, "cb": cb or None, "ch": ch or None,
                     "q": _s(_val(x, "quadrant")), "a": _s(_val(x, "action")),
                     "ec": _f(_val(x, "ecart_rang_max"), 1), "sc": _s(_val(x, "scenario_ecart_max")),
                     "te": _b(_val(x, "teste")), "m": _s(_val(x, "modele")),
                     "mq": int(x["criteres_manquants"]) if not _nan(_val(x, "criteres_manquants")) else None,
                     "pe": _f(_val(x, "part_entreprises"), 3), "sp": _s(_val(x, "statut_pertinence"))}
            if rr is not None:
                ligne.update(_c({"p": _f(rr.get("p_top_k"), 4), "rm": _f(rr.get("rang_median"), 1),
                                 "r10": _f(rr.get("rang_p10"), 1), "r90": _f(rr.get("rang_p90"), 1),
                                 "lab": _s(rr.get("label")), "pl": _s(rr.get("palier")),
                                 "p2": _f(rr.get("p_top_20"), 3), "p4": _f(rr.get("p_top_40"), 3)}))
            ligne["fi"] = fiches.idx(f"{t}|{oid}|{int(h)}")
            if t == "profil":
                ligne.update(_c({"sn": _s(_val(x, "section_naf")), "ca": _s(_val(x, "categorie")),
                                 "nc": _f(_val(x, "n_cellules"), 0)}))
            if t == "aap":
                ligne.update(_c({"pe": _f(_val(x, "p_nouvelle_edition")), "ne": _f(_val(x, "n_editions"), 0)}))
            if t == "dispositif":
                libelles[oid] = _c({"l": ligne["l"], "fa": ligne["fa"]})
            lignes.append(_c(ligne))
        out[cle] = _c({"n": len(lignes), "ahp": p.get("ahp"), "entropie": p.get("entropie"),
                       "tau_pt": _f(p.get("tau_promethee_topsis")), "tau_ae": _f(p.get("tau_ahp_entropie")),
                       "criteres_utilises": p.get("criteres_utilises"),
                       "lignes": sorted(lignes, key=lambda z: (z.get("rg") is None, z.get("rg") or 0))})
    return out, libelles


def _historique(res: dict) -> dict:
    """Historique par dispositif pour la fiche : `{id: {année: [montant en k€, nombre d'aides]}}` (agrégats seulement)."""
    h = res.get("historique_dispositifs")
    out: dict = {}
    if h is None:
        return out
    for _, x in h.iterrows():
        out.setdefault(str(x["dispositif_id"]), {})[str(int(x["annee"]))] = [_k(x["montant_eur"]), int(x["n_aides"])]
    return out


def _dispositifs(res: dict, libelles: dict, fenetre_txt: str = "les cinq dernières années") -> list[dict]:
    fd = res.get("forecast_dispositifs")
    if fd is None:
        return []
    pt = res.get("pertinence")
    pt = pt.set_index("dispositif_id") if pt is not None else None
    hist = _historique(res)
    alerte_col = next((c for c in fd.columns if c.startswith("alerte")), None)
    out = []
    for did, g in fd.groupby("dispositif_id", sort=False):
        lib = libelles.get(str(did), {})
        h = {}
        for _, x in g.iterrows():
            tv = _val(x, "top_variables")
            tv = [str(v) for v in tv] if tv is not None and not isinstance(tv, float) and len(tv) else None
            e = _c({"c": _k(x.get("montant_central")), "b": _k(x.get("montant_bas")), "h": _k(x.get("montant_haut")),
                    "g": _f(x.get("croissance")), "gr": _f(x.get("croissance_reference")), "t": _s(x.get("tendance")), "te": _b(x.get("teste")),
                    "m": _s(x.get("modele")), "v": tv})
            if alerte_col is not None and not _nan(x.get(alerte_col)) and x.get(alerte_col) not in (False, 0, ""):
                e["al"] = True if isinstance(x[alerte_col], (bool,)) or str(x[alerte_col]) in ("True", "1") \
                    else str(x[alerte_col])
            h[str(int(x["horizon"]))] = e
        dc = _depassement(g)
        e = {"i": str(did), "l": lib.get("l") or str(did).replace("_", " ").replace("autre:", "Autres aides : "),
             "fa": lib.get("fa"), "y": h}
        if pt is not None and did in pt.index:
            r = pt.loc[did]
            e.update({"sp": _s(r["statut"]), "pe": _f(r["part_entreprises"], 3), "cv": _f(r["couverture_type"], 3),
                      "ph": strategie.phrase_pertinence(r, fenetre_txt), "mo": _s(r.get("motif")),
                      "nd": int(r["n_beneficiaires_distincts"]) if not _nan(r.get("n_beneficiaires_distincts")) else None})
        if str(did) in hist:
            e["hi"] = hist[str(did)]
        if dc:
            e["dc"] = dc
        out.append(_c(e))
    return out


def _depassement(g: pd.DataFrame) -> dict | None:
    """Signal « année en cours déjà au-dessus de la prévision » (HF-85) d'un dispositif : montant partiel, prévision de l'année
    en cours, ratios, niveau, couverture et date de la dernière donnée de la source ; None s'il n'y a pas de signal."""
    if "depassement_annee_en_cours" not in g.columns:
        return None
    x = g.iloc[0]
    if _nan(x.get("depassement_annee_en_cours")) or not bool(x["depassement_annee_en_cours"]):
        return None
    return _c({"pa": _k(x.get("montant_partiel_annee_en_cours")), "p0": _k(x.get("montant_central_annee_en_cours")),
               "r0": _f(x.get("ratio_annee_en_cours"), 3), "r1": _f(x.get("ratio_prevision_suivante"), 3),
               "n": _s(x.get("niveau_depassement")), "cv": _f(x.get("couverture_annee_en_cours"), 3),
               "dd": _s(x.get("date_derniere_donnee"))})


def _annee_en_cours(meta: dict | None) -> dict | None:
    """Résumé du signal pour la page : année, effectifs, liste des dispositifs, sources avec date de la donnée la plus récente."""
    a = (meta or {}).get("annee_en_cours")
    if not a:
        return None
    return _c({"statut": a.get("statut"), "annee": a.get("annee"), "n": a.get("n"), "n_forts": a.get("n_forts"),
               "ids": a.get("ids"), "seuils": a.get("seuils"),
               "sources": [_c({"s": x.get("source"), "d": x.get("derniere_date"), "c": _f(x.get("couverture"), 3)})
                           for x in a.get("sources") or []]})


def _nowcast(res: dict) -> dict | None:
    """Expérience nowcast (HF-86) telle que consignée dans modeles.json : décision, MASE, origines, biais."""
    e = ((res.get("modeles") or {}).get("dispositifs") or {}).get("experience_nowcast")
    if not e:
        return None
    return _c({k: e.get(k) for k in ("statut", "variante", "publiee", "raison", "jour_coupe", "retard_publication_jours", "reference",
                                     "modele_publie_avant", "origines", "n_origines", "origines_testees", "n_evalues",
                                     "mase_variante", "mase_publie", "mase_reference", "couverture_variante", "couverture_publie",
                                     "mase_par_origine", "sensibilite_retard", "notes", "paires_nowcast")})


def _credits(res: dict) -> dict | None:
    """Expérience « crédits budgétaires » (HF-87) telle que consignée dans modeles.json."""
    e = ((res.get("modeles") or {}).get("dispositifs") or {}).get("experience_credits")
    if not e:
        return None
    return _c({k: e.get(k) for k in ("statut", "variante", "publiee", "raison", "reference", "modele_publie_avant", "origines",
                                     "n_origines", "origines_testees", "n_evalues", "mase_variante", "mase_publie", "mase_reference",
                                     "couverture_variante", "couverture_publie", "mase_par_origine", "notes", "paires_credits",
                                     "dispositifs_rattaches_par_origine")})


def _contexte(res: dict) -> dict | None:
    """Expérience « contexte long » (HF-97) telle que consignée dans modeles.json (aucun identifiant de série : libellés seulement)."""
    e = ((res.get("modeles") or {}).get("dispositifs") or {}).get("experience_contexte")
    if not e:
        return None
    return _c({k: e.get(k) for k in ("statut", "variante", "publiee", "raison", "reference", "modele_publie_avant", "origines",
                                     "n_origines", "origines_testees", "n_evalues", "mase_variante", "mase_publie", "mase_reference",
                                     "couverture_variante", "couverture_publie", "mase_par_origine", "notes", "paires_contexte")})


def _causalite(doc: dict | None) -> dict | None:
    """Étude de causalité (HF-109) réduite à ce que la page affiche : les séries de contexte sont désignées par leur
    libellé (jamais par leur identifiant) ; empreintes et détails de calcul ne sont pas exportés."""
    if not doc:
        return None
    ea, eb = doc.get("etude_a") or {}, doc.get("etude_b") or {}
    lib = {i["id"]: i["libelle"] for i in ea.get("indicateurs") or []}
    tests = [{"et": "A", "ci": t.get("cible"), "ind": lib.get(t.get("indicateur"), "indicateur de contexte"),
              "l": t.get("retard_mois"), "rr": _f(t.get("rapport_taux")), "eb": _f(t.get("ic_bas")),
              "eh": _f(t.get("ic_haut")), "q": _f(t.get("q_bh")), "pl": _f(t.get("placebo_p")),
              "g": _f(t.get("gain_hors_echantillon")), "dv": bool(t.get("hors_echantillon_divergent")),
              "v": t.get("verdict"), "mo": t.get("motif") or None} for t in ea.get("tests") or []]
    b = [{"ci": t.get("cible"), "v": t.get("verdict"), "coef": _f(t.get("coef")), "eb": _f(t.get("ic_bas")),
          "eh": _f(t.get("ic_haut")), "p": _f(t.get("p")), "q": _f(t.get("q_bh")), "pl": _f(t.get("placebo_p")),
          "rr": _f(t.get("rapport_taux")), "m1": _f(t.get("coef_premiere_moitie")),
          "m2": _f(t.get("coef_seconde_moitie")), "nf": t.get("n_familles"), "na": t.get("n_annees"),
          "an": t.get("annees"), "mo": t.get("motif") or None} for t in eb.get("tests") or []]
    ci = eb.get("causalite_inverse") or {}
    cn = doc.get("controle_negatif") or {}
    return _c({"resume": doc.get("resume"), "mention": doc.get("mention"), "statut": doc.get("statut"),
               "mois": doc.get("dernier_mois_complet"), "tests": tests, "b": b,
               "inverse": {"coef": _f(ci.get("coef")), "p": _f(ci.get("p")), "alerte": ci.get("alerte")},
               "negatif": {k: cn.get(k) for k in ("n_testables", "n_p_nominale_sous_0_05", "n_alertes_artefact")},
               "dates": [{"s": s, "n": v.get("n_dates"), "t": v.get("n_appels"), "j": v.get("n_1er_janvier"),
                          "r": v.get("n_retires_etude_a")} for s, v in (doc.get("dates_imputees") or {}).items()],
               "series": [{"ci": s.get("cible"), "debut": s.get("debut"), "n": s.get("n_appels"), "mois": s.get("n_mois")}
                          for s in ea.get("series") or [] if s.get("debut")]})


def _stabilite(doc: dict | None) -> dict | None:
    """Stabilité du classement (HF-110) réduite à ce que la page affiche : mesures par paire de versions, parts par critère
    et, pour la version courante, rangs publié et stabilisé, intervalle de rang et principal critère de la variation."""
    if not doc:
        return None

    def mesure(x: dict) -> dict:
        return {"ch": _f(x.get("chevauchement")), "tau": _f(x.get("tau")), "n": x.get("n_communs"),
                "e": [i["libelle"] for i in x.get("entrees") or []], "s": [i["libelle"] for i in x.get("sorties") or []],
                "parts": {c: _f(v) for c, v in (x.get("parts_criteres") or {}).items()}}
    syn = doc.get("synthese") or {}
    return _c({"phrase": doc.get("phrase"), "mention": doc.get("mention"), "mention_variante": doc.get("mention_variante"),
               "rappel": doc.get("rappel"), "note_intervalle": doc.get("note_intervalle"), "statut": doc.get("statut"),
               "versions": doc.get("versions"), "n_versions_c2": doc.get("n_versions_c2"), "reglages": doc.get("reglages"),
               "synthese": {n: {"ch": _f(syn[n].get("chevauchement_moyen")), "tau": _f(syn[n].get("tau_moyen")),
                                "parts": {c: _f(v) for c, v in (syn[n].get("parts_criteres") or {}).items()}}
                            for n in ("publie", "variante") if syn.get(n)},
               "paires": [{"de": p["de"], "a": p["a"], "publie": mesure(p["publie"]), "variante": mesure(p["variante"])}
                          for p in doc.get("paires") or []],
               "lignes": [{"id": x["id"], "l": x["libelle"], "rp": x.get("rang_publie"), "rs": x.get("rang_stabilise"),
                           "tp": bool(x.get("top_publie")), "tv": bool(x.get("top_variante")),
                           "p10": _f(x.get("rang_p10"), 0), "p90": _f(x.get("rang_p90"), 0),
                           "cp": x.get("critere_principal"), "ds": _f(x.get("delta_score"))}
                          for x in doc.get("courant") or []]})


def _m(v) -> float | None:
    """Euros -> millions d'euros (une décimale) : jamais d'entier brut de plus de huit chiffres dans la page."""
    return None if v is None or _nan(v) else round(float(v) / 1e6, 1)


def _budget(res: dict) -> dict | None:
    """Budget de l'État (budget_etat.json) : par dispositif rattaché (programme, crédits LFI -> PLF en M€, variation, historique),
    programmes, jeux sources. Indicateur approché : subventions aux opérateurs."""
    b = res.get("budget_etat")
    if not b or not b.get("present"):
        return None
    pd_ = {}
    for did, x in (b.get("dispositifs") or {}).items():
        pd_[did] = _c({"pg": x.get("programmes"), "st": x.get("statut"), "vc": _f(x.get("var_cp"), 4), "va": _f(x.get("var_ae"), 4),
                       "cb": _m(x.get("cp_base")), "cc": _m(x.get("cp_cible")), "ab": _m(x.get("ae_base")), "ac": _m(x.get("ae_cible")),
                       "pe": x.get("perimetre"), "j": x.get("justification"), "sv": x.get("sans_variation") or None,
                       "h": {str(k): _f(v, 4) for k, v in (x.get("historique") or {}).items()} or None})
    prog = [_c({"c": p["code"], "l": p.get("libelle"), "pe": p.get("perimetre"), "cb": _m(p.get("cp_base")), "cc": _m(p.get("cp_cible")),
                "vc": _f(p.get("var_cp"), 4), "va": _f(p.get("var_ae"), 4), "r": p.get("remarque") or None})
            for p in b.get("programmes") or []]
    return _c({"annee": b.get("annee"), "etape": b.get("etape"), "el": b.get("etape_libelle"), "ind": b.get("indicateur"),
               "d": pd_, "p": prog, "jeux": b.get("jeux")})


def _ciblage(res: dict, meta: dict | None) -> dict | None:
    """Agrégats de « Trouver mes clients cibles » (HF-89) : par dispositif cible, montant (k€) et bénéficiaires distincts par
    catégorie `c`, section `s`, région `r` et case section × catégorie `k` (clé `*` : total de la dimension) ; entreprises
    distinctes par profil `o` ; règles d'accessibilité. Agrégats seulement : aucune ligne individuelle."""
    agr, obs, mc = res.get("ciblage_profils"), res.get("ciblage_observations"), (meta or {}).get("ciblage_profil")
    if agr is None or obs is None or not mc:
        return None
    d: dict = {}
    for did, dim, cle, m, n in zip(agr["dispositif_id"], agr["dim"], agr["cle"], agr["montant_eur"], agr["n_beneficiaires"]):
        d.setdefault(str(did), {}).setdefault(str(dim), {})[str(cle)] = [_k(m), int(n)]
    regions = sorted({str(c) for dim, c in zip(agr["dim"], agr["cle"]) if dim == "r" and c != "*"})
    return {"statut": mc.get("statut"), "fenetre": mc.get("fenetre"), "part_min": mc.get("part_min"),
            "min_obs": mc.get("min_observations"), "min_profil": mc.get("min_observations_profil"),
            "ex": mc.get("sections_exclues") or {},
            "courte": mc.get("liste_courte"), "annee_base": (meta or {}).get("annee_base"),
            "regions": {c: REGIONS.get(c, c) for c in regions}, "categories": list(ciblage_profil.CATEGORIES),
            "o": {f"{dim}:{cle}": int(n) for dim, cle, n in zip(obs["dim"], obs["cle"], obs["n_entreprises"])}, "d": d}


def _profils_ecartes(res: dict) -> list[dict]:
    """Liste « Profils écartés » (HF-90) : profils retirés du classement avant le calcul, avec leur motif."""
    p = res.get("profils_ecartes")
    if p is None:
        return []
    out = [_c({"i": _s(x["option_id"]), "sn": _s(x["section_naf"]), "ca": _s(x["categorie"]), "mc": _s(x["motif_code"]),
               "m": _s(x["motif"]), "n": int(x["n_entreprises"]), "nd": int(x["n_dispositifs"])}) for _, x in p.iterrows()]
    ordre = {"section_exclue": 0, "aucun_dispositif": 1, "observations_insuffisantes": 2}
    return sorted(out, key=lambda z: (ordre.get(z["mc"], 9), z["i"]))


def _hors_cible(res: dict) -> list[dict]:
    """Liste « Hors cible entreprises » : dispositifs et appels retirés du classement, avec part d'entreprises et types."""
    h = res.get("hors_cible")
    if h is None:
        return []
    out = []
    for _, x in h.iterrows():
        out.append(_c({"t": _s(x["type"]), "i": _s(x["option_id"]), "l": _s(x["libelle"]), "fa": _s(x.get("famille")),
                       "pe": _f(x.get("part_entreprises"), 3), "cv": _f(x.get("couverture_type"), 3),
                       "n": int(x["n_beneficiaires_connus"]) if not _nan(x.get("n_beneficiaires_connus")) else None,
                       "ty": _s(x.get("types_dominants")), "m": _s(x.get("motif"))}))
    return sorted(out, key=lambda z: (z["t"] != "dispositif", z.get("pe") if z.get("pe") is not None else 2, z["l"] or ""))


def _paliers(p: dict | None) -> dict | None:
    """Paliers de priorité (HF-82) : noyau stable (palier A) par année avec noms, effectifs des paliers B et C."""
    if not p:
        return None
    par = {}
    for an, e in (p.get("par_horizon") or {}).items():
        par[an] = _c({"n": e.get("n_options"), "nb": len(e.get("B") or []), "nc": e.get("C"),
                      "a": [_c({"i": x["id"], "l": x.get("libelle"), "rg": x.get("rang"), "p": _f(x.get("p_top_k"), 3),
                                "p2": _f(x.get("p_top_20"), 3)}) for x in e.get("A") or []]})
    return _c({"statut": p.get("statut"), "seuil": p.get("seuil"), "niveaux": p.get("niveaux"), "top_k": p.get("top_k"),
               "rappel": p.get("rappel"), "par_horizon": par})


def _nouveautes(dossier: Path | None, meta: dict | None) -> dict | None:
    """« Quoi de neuf cette semaine » : changements entre l'instantané de la version affichée et le précédent (HF-84)."""
    version = (meta or {}).get("version")
    if not version or dossier is None:
        return None
    base = dossier.parent / "historique"
    cu = historique.lire(base, version)
    if cu is None:
        return None
    av = historique.precedent(base, version)
    if av is None:
        return {"premiere": True, "version": version}
    cfg = mcda.charger_config()
    c = historique.comparer(cu, av, historique.regles(cfg))
    o = c["opportunites"]
    o.update({f"n_{k}": len(o[k]) for k in ("nouvelles", "fermees", "clotures_proches")})
    for k in ("nouvelles", "fermees"):
        o[k] = o[k][:NOUVEAUTES_MAX]                    # la page affiche les premières ; le total reste connu (`n_<liste>`)
    c.update({"premiere": False, "n": historique.nombre_changements(c), "jour": cu.get("jour"),
              "seuil_mouvement_rang": historique.regles(cfg).get("seuil_mouvement_rang"),
              "jours_cloture": historique.regles(cfg).get("jours_cloture")})
    return c


def _aap(res: dict, meta: dict | None) -> tuple[dict, dict]:
    fa = res.get("forecast_aap")
    publie = bool((meta or {}).get("aap_publiee_par_la_collecte", fa is not None))
    if fa is None:
        return {"publie": False, "series": []}, {}
    cols = fa.columns
    pa = res.get("pertinence_aap")
    pa = pa.set_index("serie")["statut"].to_dict() if pa is not None else {}
    paires = (("p_bas", "p_haut"), ("p_nouvelle_edition_bas", "p_nouvelle_edition_haut"), ("p_ic_bas", "p_ic_haut"))
    ic = next((p for p in paires if p[0] in cols and p[1] in cols), None)
    series, idx = [], {}
    for sid, g in fa.groupby("serie", sort=False):
        a = g.iloc[0]
        s = _c({"k": str(sid), "t": _s(a.get("titre")), "fi": _s(a.get("financeur")), "fa": _s(a.get("famille")),
                "o": _s(a.get("origine")), "n": int(a["n_editions"]) if not _nan(a.get("n_editions")) else None,
                "d": int(a["annee_derniere_edition"]) if not _nan(a.get("annee_derniere_edition")) else None,
                "di": _s(a.get("dispositif_id")), "sp": pa.get(str(sid))})
        y = {}
        for _, x in g.iterrows():
            if not bool(x.get("teste")):
                s["j"] = _s(x.get("justification"))
                continue
            e = _c({"p": _f(x.get("p_nouvelle_edition")),
                    "pb": _f(x.get(ic[0])) if ic else None, "ph": _f(x.get(ic[1])) if ic else None,
                    "w": _s(x.get("fenetre_ouverture")), "mo": _f(x.get("ouverture_mois_median"), 1),
                    "q1": _f(x.get("ouverture_mois_q1"), 1), "q3": _f(x.get("ouverture_mois_q3"), 1),
                    "e": _k(x.get("enveloppe_prevue")),
                    # fourchette publiée seulement si sa borne haute reste < 20 × la prévision centrale : au-delà,
                    # elle n'informe plus (enveloppes d'appels très irrégulières) et la page dit « sans fourchette »
                    **(_fourchette_env(x)), "g": _f(x.get("croissance_dispositif")),
                    "m": _s(x.get("modele"))})
            y[str(int(x["annee"]))] = e
        if y:
            s["y"] = y
        idx[str(sid)] = len(series)
        series.append(s)
    return {"publie": publie, "series": series, "ic": bool(ic)}, idx


def _activites(res: dict, fiches: _Fiches) -> list[dict]:
    a = res.get("activites")
    if a is None:
        return []
    out = []
    for _, x in a.iterrows():
        hz = str(x["horizon"])
        e = _c({"n": _s(x.get("niveau")), "c": _s(x.get("code")), "l": _s(x.get("libelle")), "h": hz,
                "pf": _f(x.get("p_finance")), "pfb": _f(x.get("p_bas")), "pfh": _f(x.get("p_haut")),
                "ph": _f(x.get("p_hausse")), "phb": _f(x.get("p_hausse_bas")), "phh": _f(x.get("p_hausse_haut")),
                "sg": _s(x.get("suggestion")), "sf": _s(x.get("statut_financement")), "rc": _b(x.get("recommandable")),
                "rr": _s(x.get("raison_non_recommandable")), "hv": _b(x.get("horizon_valide")),
                "auc": _f(x.get("auc_test"), 3), "na": int(x["n_aides_historique"]) if not _nan(x.get("n_aides_historique")) else None,
                "m": _k(x.get("montant_derniere_annee_eur")), "pp": _f(x.get("part_primo")),
                "rg": int(x["rang_recommande"]) if not _nan(x.get("rang_recommande")) else None,
                "fi": fiches.idx(f"activite|{x.get('code')}|{hz}") if hz.isdigit() else None})
        out.append(e)
    return out


def _feuille(res: dict, fiches: _Fiches, aap_idx: dict, cl: dict) -> list[dict]:
    f = res.get("feuille_de_route")
    if f is None:
        return []
    fam = {}
    for cle, g in cl.items():
        t, h = cle.split("|")
        for x in g["lignes"]:
            oid = x.get("i") if t != "aap" else None
            fam[(t, int(h), oid if oid is not None else x.get("s"))] = (x.get("fa"), x.get("q"))
    out = []
    for _, x in f.iterrows():
        t, eid, an = str(x["element_type"]), str(x["element_id"]), int(x["annee"])
        cle_f = fam.get((t, an, eid if t != "aap" else aap_idx.get(eid)), (None, None))
        out.append(_c({"a": an, "r": _s(x.get("rubrique")), "g": int(x["rang"]), "t": t, "e": eid if t != "aap" else None,
                       "s": aap_idx.get(eid) if t == "aap" else None, "l": _s(x.get("libelle")),
                       "ac": _s(x.get("action")), "d": _s(x.get("detail")), "rm": _f(x.get("rang_mcda"), 0),
                       "p": _f(x.get("p_top_k"), 4), "rb": _s(x.get("robustesse")),
                       "pe": _f(x.get("part_entreprises"), 3), "sp": _s(x.get("statut_pertinence")),
                       "fa": cle_f[0], "q": cle_f[1], "fi": fiches.idx(_s(x.get("fiche_id")))}))
    return out


def _scenarios(res: dict) -> dict:
    js, t = res.get("scenarios_json"), res.get("scenarios")
    if not js and t is None:
        return {}
    out = {"modele": (js or {}).get("modele"), "annee_base": (js or {}).get("annee_base"),
           "defs": {}, "lignes": {}}
    for sid, d in ((js or {}).get("scenarios") or {}).items():
        plf = d.get("plf_2027")
        if plf:
            plf = _c({"annee": plf.get("annee"), "plafond": plf.get("plafond"), "el": plf.get("elasticite"), "statut": plf.get("statut"),
                      "ind": plf.get("indicateur"),
                      "d": {k: _c({"b": _f(v.get("var_brute"), 4), "p": _f(v.get("var_plafonnee"), 4), "e": _f(v.get("effet"), 4),
                                   "pl": bool(v.get("plafonnee")), "pg": v.get("programmes"), "r": v.get("raison") or None})
                            for k, v in (plf.get("dispositifs") or {}).items()},
                      "cl": (js or {}).get("classement_plf_2027")})
        out["defs"][sid] = _c({"nom": d.get("nom"), "description": d.get("description"), "notes": d.get("notes") or None,
                               "signaux": d.get("signaux_modifies") or None,
                               "sens": ((js or {}).get("sensibilite") or {}).get(sid), "plf": plf})
    if t is not None:
        has = {c: c in t.columns for c in ("effet_ml", "effet_structurel", "ecart_vs_central")}
        centre = t[t["scenario_id"] == "central"].set_index(["dispositif_id", "horizon"])
        for sid, g in t.groupby("scenario_id", sort=False):
            if sid == "central":
                continue
            lignes, nul = [], 0
            for _, x in g.iterrows():
                e = _f(x.get("ecart_vs_central")) if has["ecart_vs_central"] else None
                if e is None and (x["dispositif_id"], x["horizon"]) in centre.index:
                    c0 = centre.loc[(x["dispositif_id"], x["horizon"]), "montant_central"]
                    e = None if _nan(c0) or not c0 else _f(x["montant_central"] / c0 - 1)
                if e is None or abs(e) < 1e-9:
                    nul += 1
                    continue
                lignes.append(_c({"i": str(x["dispositif_id"]), "h": int(x["horizon"]), "c": _k(x.get("montant_central")),
                                  "e": e, "ml": _f(x.get("effet_ml")) if has["effet_ml"] else None,
                                  "st": _f(x.get("effet_structurel")) if has["effet_structurel"] else None}))
            out["lignes"][sid] = {"n_inchanges": nul, "lignes": sorted(lignes, key=lambda z: -abs(z["e"]))}
        out["decomposition"] = has["effet_ml"] and has["effet_structurel"]
    return out


def _metriques(d: dict) -> dict:
    return {k: _f(v, 4) for k, v in (d or {}).items() if isinstance(v, (int, float)) or v is None}


def _fourchette(e: dict | None) -> dict | None:
    """Fourchette par taille de dispositif (HF-105) : une ligne par classe, largeur typique = bornes à un an relatives au central."""
    if not e or not e.get("classes"):
        return None

    def largeur(q):
        return None if q is None or math.isnan(q) else _f(math.expm1(q), 4)

    return _c({"statut": e.get("statut"), "origines": e.get("origines"), "min_erreurs": e.get("min_erreurs_classe"),
               "couverture": _f(e.get("couverture"), 4), "couverture_unique": _f(e.get("couverture_largeur_unique"), 4),
               "classes": [_c({"classe": c.get("classe"), "n": c.get("n_residus"), "n_testes": c.get("n_testes"),
                               "repli": bool(c.get("repli")), "couverture": _f(c.get("couverture"), 4),
                               "couverture_unique": _f(c.get("couverture_largeur_unique"), 4),
                               "bas": largeur(c.get("q_bas")), "haut": largeur(c.get("q_haut"))}) for c in e["classes"]]})


def _methode(res: dict) -> dict:
    mod, bt = res.get("modeles") or {}, res.get("backtest") or {}
    out = {}
    d, bd = mod.get("dispositifs"), bt.get("dispositifs")
    if d and d.get("choix"):
        ch = d["choix"]
        cands = []
        for nom, c in ((bd or {}).get("candidats") or {}).items():
            m = c.get("moyenne") or {}
            cands.append(_c({"nom": nom, "famille": c.get("famille"), "mase": _f(m.get("mase")), "mdape": _f(m.get("mdape")),
                             "spearman": _f(m.get("spearman")), "exactitude": _f(m.get("exactitude_tendance")),
                             "couverture": _f(m.get("couverture")), "biais": _f(m.get("biais")), "n": m.get("n"),
                             "mase_choix": _f((c.get("moyenne_communes") or {}).get("mase")), "bat": c.get("bat_reference"),
                             "coherent": (c.get("coherence") or {}).get("coherent")}))
        out["dispositifs"] = _c({"choix": {k: ch.get(k) for k in ("retenu", "metrique", "valeur", "reference",
                                                                 "valeur_reference", "bat_reference", "raison")},
                                 "candidats": cands, "cibles": (bd or {}).get("cibles"),
                                 "origines_choix": d.get("origines_communes"), "origines_exclues_choix": d.get("origines_exclues_choix") or [],
                                 "motif_origines_exclues": d.get("motif_origines_exclues_choix") or "",
                                 "ignorees": (bd or {}).get("ignorees"), "effectifs": (bd or {}).get("effectifs"),
                                 "historique": (bd or {}).get("historique"),
                                 "fourchette": _fourchette(d.get("fourchette_par_taille")),
                                 "notes": d.get("notes")})
    cel = mod.get("cellules")
    if cel and cel.get("cibles"):
        cibles = {}
        for cible, c in cel["cibles"].items():
            ch = c.get("choix") or {}
            bc = ((bt.get("cellules") or {}).get(cible) or {}).get("candidats") or {}
            cands = []
            for nom, x in bc.items():
                m = x.get("metriques") or {}
                cands.append(_c({"nom": nom, "famille": x.get("famille"), "brier": _f(m.get("brier")), "auc": _f(m.get("auc")),
                                 "ece": _f(m.get("ece")), "n": m.get("n"), "version": x.get("version"),
                                 "calibration": [_c({k: _f(v, 4) for k, v in p.items()}) for p in (m.get("calibration") or [])]
                                 if nom == ch.get("retenu") else None}))
            cibles[cible] = _c({"choix": {k: ch.get(k) for k in ("retenu", "metrique", "valeur", "reference",
                                                                 "valeur_reference", "bat_reference", "raison")},
                                "candidats": cands, "n_test": c.get("n_test"), "n_apprentissage": c.get("n_apprentissage"),
                                "periodes_test": c.get("periodes_test"), "taux_positifs": _f(c.get("taux_positifs_apprentissage"))})
        out["cellules"] = _c({"cibles": cibles, "note_horizon_valide": cel.get("note_horizon_valide"),
                              "non_modelisees": cel.get("non_modelisees"), "horizons": cel.get("horizons"),
                              "derniere_complete": (cel.get("periodes") or {}).get("derniere_complete")})
    aa, ba = mod.get("aap"), bt.get("aap")
    if aa and aa.get("choix_par_origine"):
        origines = {}
        for o, ch in aa["choix_par_origine"].items():
            bo = ((ba or {}).get("par_origine") or {}).get(o) or {}
            origines[o] = {"choix": {k: ch.get(k) for k in ("retenu", "metrique", "valeur", "reference",
                                                           "valeur_reference", "bat_reference", "raison")},
                           "candidats": [_c({"nom": n, "brier": _f(m.get("brier")), "auc": _f(m.get("auc")),
                                             "ece": _f(m.get("ece")), "n": m.get("n")}) for n, m in bo.items()]}
        out["aap"] = _c({"origines": origines, "annees_cible": (aa.get("reglages") or {}).get("annees_cible"),
                         "effectifs": (ba or {}).get("effectifs"), "notes": aa.get("notes")})
    return out


# ---------------------------------------------------------------------------------------------------------------
# France 2030 (route #france-2030) : agrégats seulement, aucun bénéficiaire nommé ni identifiant.
FRANCE_2030_DISPOSITIFS = ("france_2030_ademe", "france_2030_anr", "france_2030_bpifrance", "france_2030_cdc", "pia_ademe")


def _france2030(meta: dict | None, collecte_base: Path | None, disp: list[dict], cl: dict, feuille=None) -> dict | None:
    """Crédits du programme 424, aides France 2030 observées (ADEME « Programmes d'État »), prévisions et rang des dispositifs
    France 2030. Les avances remboursables sont comptées à part, jamais additionnées aux subventions (HF-94)."""
    vc = (meta or {}).get("version_collecte")
    out: dict = {}
    try:
        b = lecture.load("budget_etat", vc, collecte_base)
        b = b[b["programme_code"].astype("string") == "424"]
        cred = {}
        # périmètre préféré : crédits du programme ; à défaut le budget vert (même total observé en 2024-2025) ; à défaut les
        # seules subventions aux opérateurs (partiel, signalé « pe »)
        ordre = {"credits_programme": 0, "budget_vert": 1, "subventions_operateurs": 2}
        for (an, et), g in b.groupby([pd.to_numeric(b["annee"]).astype(int), b["etape"].astype(str)]):
            per = min(g["perimetre"].astype(str).unique(), key=lambda x: ordre.get(x, 9))
            gg = g[g["perimetre"].astype(str) == per]
            cred.setdefault(str(an), {})[et] = _c({"ae": _m(gg["ae"].sum(min_count=1)), "cp": _m(gg["cp"].sum(min_count=1)),
                                                   "pe": per if per != "credits_programme" else None})
        b = b[b["perimetre"].astype("string") == "credits_programme"]
        act = (b.dropna(subset=["action"]).groupby(["action", "action_libelle"]).size().reset_index())
        out["credits"] = cred
        out["actions"] = [{"c": str(r["action"]), "l": str(r["action_libelle"])} for _, r in act.iterrows()]
    except (OSError, ValueError, KeyError):
        pass
    try:
        a = lecture.load("aides", vc, collecte_base)
        a = a[(a["source"].astype("string") == "ademe_programmes_etat")
              & a["dispositif_source"].astype("string").str.contains("France ?2030", case=False, regex=True).fillna(False)]
        if len(a):
            a = a.assign(m=pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0),
                         av=a["nature_montant"].astype("string").eq("avance_remboursable").fillna(False))
            par_an = {}
            for (an, av), g in a.groupby([pd.to_numeric(a["annee"]).astype(int), "av"]):
                par_an.setdefault(str(an), {})["avance" if av else "subvention"] = _m(g["m"].sum())
                par_an[str(an)]["n" + ("a" if av else "s")] = int(len(g))
            sub = a[~a["av"]]
            themes = (sub.groupby(sub["dispositif_libelle"].astype("string").fillna("(non renseigné)"))["m"]
                      .agg(["sum", "size"]).sort_values("sum", ascending=False).head(12))
            cat = sub.groupby(sub["categorie"].astype("string").fillna("inconnue"))["m"].sum().sort_values(ascending=False)
            sec = sub["naf"].astype("string").str[:2] if "naf" in sub.columns else None
            out["aides"] = {"par_annee": par_an, "total_subventions": _m(sub["m"].sum()), "total_avances": _m(a.loc[a["av"], "m"].sum()),
                            "n": int(len(a)), "themes": [{"l": str(k), "m": _m(v["sum"]), "n": int(v["size"])} for k, v in themes.iterrows()],
                            "categories": [{"l": str(k), "m": _m(v)} for k, v in cat.items()],
                            "naf_renseigne": float(sec.notna().mean()) if sec is not None else None}
    except (OSError, ValueError, KeyError):
        pass
    ids = set(FRANCE_2030_DISPOSITIFS)
    out["dispositifs"] = [x["i"] for x in disp if x.get("i") in ids]
    rangs = {}
    for k, v in (cl or {}).items():
        if not k.startswith("dispositif|"):
            continue
        for x in (v.get("lignes") if isinstance(v, dict) else None) or []:
            if isinstance(x, dict) and x.get("i") in ids:
                rangs.setdefault(x["i"], {})[k.split("|", 1)[1]] = x.get("rg")
    out["rangs"] = rangs
    # Place dans la feuille de route (rubrique et action par année) : le rang multicritère et la rubrique peuvent diverger, par
    # exemple un dispositif en tête du classement mais « à éviter » pour une forte baisse prévue ; les deux sont affichés.
    roles: dict = {}
    if feuille is not None and len(feuille):
        for _, x in feuille.iterrows():
            eid = str(x["element_id"])
            cible = eid.split("|", 1)[1] if eid.startswith("deduite|") else eid
            if cible in ids:
                roles.setdefault(cible, {}).setdefault(str(int(x["annee"])), []).append(_c({
                    "t": str(x["element_type"]), "r": _s(x.get("rubrique")), "ac": _s(x.get("action")), "g": int(x["rang"]),
                    "d": _s(x.get("detail"))}))
    out["roles"] = roles
    return out if (out.get("credits") or out.get("aides") or out["dispositifs"]) else None


def _arrondir(o, nd: int = 5):
    """Arrondit tous les flottants (pas de longue suite de chiffres dans la page) et remplace les non finis par None."""
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else round(o, nd)
    if isinstance(o, dict):
        return {k: _arrondir(v, nd) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_arrondir(v, nd) for v in o]
    return o


# ---------------------------------------------------------------------------------------------------------------
def donnees(version: str | None = None, resultats: Path | None = None, collecte_base: Path | None = None) -> dict:
    """Données JSON-sérialisables du tableau. Sans résultats : `present = False` et messages d'attente."""
    dossier = dossier_courant(resultats, version)
    d: dict = {"genere": date.today().isoformat(), "liens": config.liens(), "sections": list(SECTIONS),
               "libelle": AVERTISSEMENT, "hypotheses": hypotheses(), "commande": COMMANDE}
    meta = _lire_json(dossier, "meta.json") if dossier else None
    d["present"] = bool(dossier and meta)
    d["collecte"] = _collecte(meta, collecte_base)
    if not d["present"]:
        d["attente"] = {s: ATTENTE[s].format(c=COMMANDE) for s in SECTIONS}
        d["version"] = None
        return d
    res = {n: _lire_table(dossier, n) for n in ("forecast_dispositifs", "forecast_cellules", "forecast_aap", "activites",
                                               "correlations", "scenarios", "accessibilite", "mcda", "mcda_robustesse",
                                               "feuille_de_route", "pertinence", "hors_cible", "pertinence_aap",
                                               "historique_dispositifs", "ciblage_profils", "ciblage_observations", "profils_ecartes")}
    res.update({"poids": _lire_json(dossier, "poids.json"), "modeles": _lire_json(dossier, "modeles.json"),
                "backtest": _lire_json(dossier, "backtest.json"), "scenarios_json": _lire_json(dossier, "scenarios.json"),
                "paliers": _lire_json(dossier, "paliers.json"),
                "budget_etat": _lire_json(dossier, "budget_etat.json")})
    fiches = _Fiches(_lire_json(dossier, "justifications.json"))
    aap, aap_idx = _aap(res, meta)
    cl, libelles = _classements(res, fiches, aap_idx)
    pm = (meta.get("pertinence") or {}) if meta else {}
    fen = pm.get("fenetre")
    fenetre_txt = f"les années {fen[0]}-{fen[1]}" if fen else "les cinq dernières années"
    feuille = _feuille(res, fiches, aap_idx, cl)
    an0 = (meta.get("horizons") or [HORIZONS[0]])[0]
    prio = [x for x in feuille if x["r"] == "priorite" and x["a"] == an0]
    prio_ids = {x["e"] for x in prio if x.get("e")}
    prio_fam = {x["fa"] for x in prio if x.get("fa")}
    try:
        t_aap = lecture.load("aap", meta.get("version_collecte"), collecte_base)
    except (OSError, ValueError, KeyError):
        t_aap = None
    d.update({
        "version": meta.get("version"),
        "meta": _c({k: meta.get(k) for k in ("version", "version_collecte", "date_collecte", "statut_collecte", "genere_le",
                                             "annee_base", "horizons", "modeles_retenus", "mentions", "aap",
                                             "aap_publiee_par_la_collecte")}),
        "poids": _c({"statut": (res["poids"] or {}).get("statut"), "criteres": (res["poids"] or {}).get("criteres"),
                     "ahp_defaut": (res["poids"] or {}).get("ahp_defaut")}),
        "dispositifs": _dispositifs(res, libelles, fenetre_txt),
        "annee_en_cours": _annee_en_cours(meta),
        "nowcast": _nowcast(res),
        "credits": _credits(res),
        "contexte": _contexte(res),
        "budget": _budget(res),
        "pertinence": _c({"statut": pm.get("statut"), "fenetre": fen, "seuil": pm.get("seuil_part_entreprises"),
                          "couverture_min": pm.get("couverture_min"), "dispositifs": pm.get("dispositifs"),
                          "aap": pm.get("aap")}),
        "hors_cible": _hors_cible(res),
        "ciblage": _ciblage(res, meta),
        "profils_ecartes": _profils_ecartes(res),
        "opportunites": {**opportunites(t_aap, date.today(), prio_fam, prio_ids), "annee_priorites": an0},
        "classements": cl,
        "paliers": _paliers(res.get("paliers")),
        "nouveautes": _nouveautes(dossier, meta),
        "aap": aap,
        "activites": _activites(res, fiches),
        "activites_retirees": [{"s": k, "n": v} for k, v in sorted(((meta.get("ciblage_profil") or {}).get("activites_retirees") or {}).items())],
        "feuille": feuille,
        "france2030": None,
        "scenarios": _scenarios(res),
        "methode": _methode(res),
        "causalite": _causalite(_lire_json(dossier, "causalite.json")),
        "stabilite": _stabilite(_lire_json(dossier, "stabilite.json")),
        "communs": fiches.communs, "fiches": fiches.liste})
    d["france2030"] = _france2030(meta, collecte_base, d["dispositifs"], cl, res.get("feuille_de_route"))
    d["attente"] = {}
    if not d["france2030"]:
        d["attente"]["france-2030"] = ATTENTE["france-2030"].format(c=COMMANDE)
    if not aap["series"]:
        d["attente"]["appels-a-projets"] = ATTENTE["appels-a-projets"].format(c=COMMANDE)
    if not d["opportunites"]["publie"]:
        d["attente"]["opportunites"] = ATTENTE["opportunites"].format(c=COMMANDE)
    if not d["scenarios"]:
        d["attente"]["scenarios"] = ATTENTE["scenarios"].format(c=COMMANDE)
    if not d["causalite"]:
        d["attente"]["causalite"] = ATTENTE["causalite"].format(c=COMMANDE)
    if not d["stabilite"]:
        d["attente"]["stabilite"] = ATTENTE["stabilite"].format(c=COMMANDE)
    if not d["dispositifs"]:
        d["attente"]["previsions"] = ATTENTE["previsions"].format(c=COMMANDE)
    if not cl:
        d["attente"]["multicritere"] = ATTENTE["multicritere"].format(c=COMMANDE)
    if not d["activites"]:
        d["attente"]["activites-clients"] = ATTENTE["activites-clients"].format(c=COMMANDE)
    if not d["ciblage"]:
        d["attente"]["profil"] = ATTENTE["profil"].format(c=COMMANDE)
    if not d["feuille"]:
        d["attente"]["feuille-de-route"] = ATTENTE["feuille-de-route"].format(c=COMMANDE)
    return _arrondir(d)


def ecrire(out: Path = Path("results/fr/strat/tableau.html"), version: str | None = None, resultats: Path | None = None,
           collecte_base: Path | None = None) -> Path:
    gab = GABARIT.read_text(encoding="utf-8")
    if gab.count(MARQUEUR) != 1:
        raise ValueError(f"Le gabarit doit contenir exactement un marqueur {MARQUEUR}.")
    gab = assistant.injecter(gab)                    # widget d'assistance (CSS, JS, base de connaissances), en ligne
    d = donnees(version, resultats, collecte_base)
    js = json.dumps(d, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")
    if len(js.encode("utf-8")) > TAILLE_MAX:
        raise ValueError(f"JSON embarqué trop volumineux : {len(js.encode('utf-8'))} octets (maximum {TAILLE_MAX}).")
    lien = (d.get("liens") or {}).get("collecte") or "../collecte/tableau.html"
    page = gab.replace(MARQUEUR, js).replace(MARQUEUR_LIEN, html.escape(lien, quote=True))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.tableau_strat", description="Tableau de bord Strat-Fr.")
    ap.add_argument("--out", default="results/fr/strat/tableau.html")
    ap.add_argument("--version", help="version des résultats (défaut : results/fr/CURRENT)")
    a = ap.parse_args(argv)
    print(ecrire(Path(a.out), a.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
