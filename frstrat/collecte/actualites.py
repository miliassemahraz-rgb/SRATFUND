"""Moteur d'actualités de la collecte : des faits OBSERVÉS dans les données publiées, rien d'autre.

Aucune prévision, aucun lien de cause à effet : chaque actualité décrit ce que les tables contiennent (un
dispositif apparaît, un volume change, une source est reprise...). Le calcul est pur, déterministe et sans
réseau : mêmes entrées, mêmes actualités, mêmes identifiants.

Chaque actualité est un dictionnaire :
`{id, version, date, rubrique, titre, resume, chiffres:[{libelle,valeur}],
  detail:{serie:[{annee,nombre,montant_eur}], secteurs:[{section,nombre}], regions:[{region_code,nombre}],
          source_url}, importance}`.
Dans `serie`, `annee` est un entier (ou « AAAA-MM » pour les mois) ; selon la rubrique, `nombre` ou `montant_eur`
peut valoir `None`, et une série de contexte porte en plus `valeur` (avec `detail.unite`).

Hypothèses (constantes ci-dessous)
----------------------------------
* Année en cours = année de la date du manifeste. Dernière année complète = année en cours - 1 (hypothèse :
  les sources publient l'année écoulée en totalité ; ADEME 2025 est probablement presque complète en 2026).
* Les lignes masquées (SIREN non vérifié, personnes physiques) ont `dispositif_source` vidé : les agrégats par
  dispositif ne portent donc que sur les lignes où il est renseigné. Quand cette part est inférieure à 50 % des
  aides de la source, le résumé le dit.

Rubriques et règles
-------------------
* Dispositifs (par couple source + dispositif_source, nombre d'aides) :
  - nouveau : première année d'aides = année en cours ou dernière année complète, au moins 20 aides au total,
    et la source a des aides d'une année antérieure (sinon la source elle-même commence là : rien à comparer) ;
  - forte hausse / forte baisse : dernière année complète comparée à la précédente, au moins 50 aides sur l'une
    des deux années, variation >= +50 % ou <= -50 % (en nombre ; le montant est donné en chiffre) ;
  - arrêté : au moins 50 aides l'avant-dernière année complète, aucune depuis.
* Secteurs : sections NAF des aides à SIREN vérifié seulement. Part de la section dans les aides vérifiées de
  l'année en cours (section connue, sources présentes les trois années) comparée à la moyenne des deux années précédentes ; écart >= 3 points ;
  cinq sections au plus, regroupées en une actualité.
* Sources : première collecte (nombre d'aides, montant) ou nouvelles aides par source depuis la semaine
  précédente ; source reprise ou en échec ; changement de colonnes et perte de lignes ; autres alertes.
* Appels à projets (table `aap`, voir `_appels`) : un état (nombre d'appels ouverts et à venir, par financeur) et un
  événement par financeur à la première semaine où un `aap_id` apparaît (comparaison avec la table `aap` de la version
  précédente, limitée aux sources déjà présentes la semaine précédente ; aucun événement à la première collecte de la
  table). Le statut « ouvert » exige une date de clôture connue : les appels UE, ANR et Occitanie, sans clôture dans
  leur source, n'y figurent que s'ils sont « à venir », et le résumé le dit.
* Contexte : dernière valeur de chaque indicateur et variation par rapport à l'année précédente.
* Budget : crédits de paiement par année d'exercice (LFI si présente, sinon PLF), variation dernière année
  contre précédente.
* De minimis : dernier mois complet (mois précédant celui de la date du manifeste) contre le mois d'avant,
  nombre et montant des aides à la date d'octroi.

Faits « événement » et faits « état » : les dispositifs (nouveau, hausse, baisse, arrêté), les secteurs et les
nouveaux appels sont des événements : leur identifiant ne paraît qu'une fois (`connues` dans `actualites`, et première semaine conservée par le
tableau de bord). Contexte, budget, de minimis et sources sont des états : la version la plus récente est affichée.
Aucune actualité ne contient de message d'erreur brut ni d'adresse : les échecs sont classés (`classer_erreur`) en
erreur réseau, accès refusé, format changé ou autre erreur. Les réserves sur un dispositif (libellé changeant, part
renseignée inférieure à 50 %) sont dans `detail.a_savoir`, affichées sous « À savoir » dans le panneau de détail.

Confidentialité : ni aide individuelle, ni SIREN, ni nom. Dans `secteurs` et `regions`, les effectifs
inférieurs à 3 sont supprimés.

Importance : `POIDS[rubrique] * log10(1 + base)` où `base` est le montant concerné en euros (montant de la
dispositif, de la source, de la période) ou, quand il n'y en a pas (contexte, alertes), une valeur
conventionnelle (`BASE_*`). Tri par importance décroissante, puis par identifiant.
"""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from datetime import date

import pandas as pd

from frstrat.collecte import controles
from frstrat.collecte.journal import section_naf

SEUIL_NOUVEAU_AIDES = 20          # dispositif nouveau : au moins 20 aides
SEUIL_VARIATION_AIDES = 50        # forte hausse / baisse : au moins 50 aides sur l'une des deux années
SEUIL_VARIATION = 0.5             # +/- 50 %
SEUIL_ARRET_AIDES = 50            # dispositif arrêté : au moins 50 aides l'avant-dernière année complète
SEUIL_SECTEUR_POINTS = 0.03       # secteur : +3 points de part
SECTEURS_MAX = 5
DISPOSITIFS_MAX_PAR_TYPE = 6      # au plus 6 actualités par type de dispositif (les plus gros montants)
EFFECTIF_MIN = 3                  # effectifs inférieurs supprimés dans secteurs et régions
PART_RENSEIGNEE_MIN = 0.5         # sous ce seuil, le résumé signale que le dispositif est peu renseigné
HISTORIQUE_ANNEES = 5
TITRE_MAX = 90
POIDS = {"Appels à projets": 1.0, "Dispositifs": 1.0, "Secteurs": 0.9, "Sources": 1.1, "Budget": 0.8, "De minimis": 0.7, "Contexte": 0.6}
BASE_ALERTE = 1e9                 # base conventionnelle (euros) des alertes et sources reprises
BASE_CONTEXTE = 1e8               # base conventionnelle (euros) des indicateurs de contexte

NOMS = {"ademe": "ADEME", "fonds_vert": "Fonds Vert", "minimis": "de minimis", "cordis_fr": "CORDIS FR", "cordis_h2020": "CORDIS Horizon 2020",
        "eurostat": "Eurostat", "insee_climat": "INSEE climat", "budget_plf": "Budget PLF", "budget_etat": "Budget de l'État (PLF 2027)", "sirene": "Sirene",
        "tam": "TAM", "insee_creations": "INSEE créations", "insee_bdm": "INSEE séries longues", "eurostat_long": "Eurostat séries longues", "insee_defaillances": "INSEE défaillances",
        "scdl_subventions": "Subventions des collectivités", "scdl_hors_schema": "Subventions hors schéma SCDL", "subv_regions": "Subventions des Régions", "inov_laureats": "Lauréats i-Nov", "fonds_ue_regions": "Fonds européens des Régions", "fts_fr": "Subventions UE (FTS)",
        "bodacc": "BODACC procédures collectives", "cdc_laureats": "Caisse des Dépôts relance",
        "aap_eu": "Appels UE (eu-strat)", "aap_idf": "Appels Île-de-France", "aap_occitanie": "Appels Occitanie",
        "aap_anr_dgpie": "Appels ANR (investissements)", "aap_tee": "Aides transition écologique (appels)"}
NAF = {"A": "A Agriculture, sylviculture et pêche", "B": "B Industries extractives",
       "C": "C Industrie manufacturière", "D": "D Énergie", "E": "E Eau, déchets et dépollution",
       "F": "F Construction", "G": "G Commerce et réparation automobile", "H": "H Transports et entreposage",
       "I": "I Hébergement et restauration", "J": "J Information et communication", "K": "K Finance et assurance",
       "L": "L Immobilier", "M": "M Activités scientifiques et techniques",
       "N": "N Services administratifs et de soutien", "O": "O Administration publique", "P": "P Enseignement",
       "Q": "Q Santé et action sociale", "R": "R Arts et loisirs", "S": "S Autres services",
       "T": "T Ménages employeurs", "U": "U Activités extraterritoriales"}
INDICATEURS = {
    "eurostat.nama_10_gdp": ("Produit intérieur brut (volume)", lambda v: _fr(v / 1e3, 0) + " Md€"),
    "eurostat.sts_inpr_a": ("Production industrielle (indice, 2021 = 100)", lambda v: _fr(v, 1)),
    "eurostat.irt_lt_mcby_a": ("Taux d'intérêt à long terme", lambda v: _fr(v, 2) + " %"),
    "eurostat.rd_e_gerdtot": ("Dépenses de recherche et développement", lambda v: _fr(v / 1e3, 1) + " Md€"),
    "insee.climat_affaires": ("Climat des affaires (INSEE, 100 = moyenne longue)", lambda v: _fr(v, 1)),
    "eurostat.nrg_pc_205": ("Prix de l'électricité pour les entreprises (20 à 499 MWh par an, hors TVA)",
                            lambda v: _fr(v, 3) + " €/kWh"),
    "insee.creations_entreprises": ("Créations d'entreprises (unités légales)", lambda v: _fr(v, 0)),
    "insee.creations_micro": ("Créations de micro-entreprises", lambda v: _fr(v, 0)),
    "insee.defaillances_entreprises": ("Défaillances d'entreprises (jugements)", lambda v: _fr(v, 0)),
    "bodacc.procedures_collectives": ("Ouvertures de procédures collectives (BODACC)", lambda v: _fr(v, 0)),
    "cdc.plan_relance_realise": ("Plan de relance : réalisé cumulé de la Banque des Territoires",
                                 lambda v: _fr(v / 1e3, 1) + " Md€"),
}
ACTIVITES_CREATIONS = {"BE": "industrie hors construction", "FZ": "construction",
                       "GI": "commerce, transports, hébergement et restauration", "JZ": "information et communication",
                       "KZ": "finance et assurance", "LZ": "immobilier", "MN": "services aux entreprises",
                       "OQ": "administration, enseignement, santé et action sociale", "RU": "autres services"}
for _a, _lib in ACTIVITES_CREATIONS.items():
    INDICATEURS[f"insee.creations_activite.{_a}"] = (f"Créations d'entreprises : {_lib}", lambda v: _fr(v, 0))
SANS_ACTUALITE = ("insee.creations_activite.",)      # indicateurs publiés et tracés, sans carte d'actualité
_COLONNES_UTILES = ("aide_id", "source", "dispositif_source", "annee", "date_octroi", "montant_eur", "naf",
                    "region_code", "siren_statut", "source_url")


# --- formats -------------------------------------------------------------------------------------------------
def _fr(v: float, d: int = 0) -> str:
    s = f"{v:,.{d}f}".replace(",", " ").replace(".", ",")
    return s.replace("-", "−")


def _eur(v: float) -> str:
    v = float(v)
    if abs(v) >= 1e9:
        return _fr(v / 1e9, 1) + " Md€"
    if abs(v) >= 1e6:
        return _fr(v / 1e6, 0) + " M€"
    if abs(v) >= 1e3:
        return _fr(v / 1e3, 0) + " k€"
    return _fr(v, 0) + " €"


def _pct(x: float, signe: bool = True) -> str:
    d = 1 if abs(x) * 100 < 10 else 0          # une décimale sous 10 %
    s = _fr(abs(x) * 100, d) + " %"
    if not signe:
        return s
    return s if round(abs(x) * 100, d) == 0 else ("+" if x > 0 else "−") + s


MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
        "novembre", "décembre")


def _mois(p: pd.Period) -> str:
    return f"{MOIS[p.month - 1]} {p.year}"


def _nom(src: str) -> str:
    return NOMS.get(src, src)


def _court(t: str) -> str:
    t = " ".join(str(t).split())
    return t if len(t) <= TITRE_MAX else t[:TITRE_MAX - 1].rstrip() + "…"


def classer_erreur(texte: str) -> str:
    """Catégorie simple d'une erreur de collecte : « erreur réseau », « accès refusé », « format changé » ou
    « autre erreur ». Le message brut (qui peut contenir une adresse) n'est jamais publié."""
    t = re.sub(r"https?://\S+", " ", str(texte or "")).lower()      # l'adresse (« format=JSON »...) ne classe pas
    if re.search(r"http (401|403|429)|\b(401|403|429)\b|captcha|anti-robot|just a moment", t):
        return "accès refusé"
    if any(k in t for k in ("schemaerror", "colonnes changées", "colonne", "non json", "format", "parsererror",
                            "keyerror", "badzipfile", "xml")):
        return "format changé"
    if any(k in t for k in ("réseau", "connection", "connexion", "timeout", "timed out", "http 5", "resolution",
                            "name or service", "ssl", "unreachable", "reset by peer", "oserror")):
        return "erreur réseau"
    return "autre erreur"


def alerte_lisible(alerte: str) -> str:
    """Alerte sans message d'erreur brut ni adresse : les alertes d'échec sont réduites à leur catégorie."""
    a = str(alerte)
    if controles.COLONNES in a or controles.PERTE in a:
        return re.sub(r"https?://\S+", "", a).strip()
    src = a.split(" : ")[0]
    return f"{_nom(src)} : la collecte a échoué cette semaine ({classer_erreur(a)})."


def est_evenement(id_: str) -> bool:
    """Un fait « événement » (dispositif nouveau / hausse / baisse / arrêté, secteurs) garde sa première semaine ;
    les faits « état » (contexte, budget, de minimis, sources) gardent la plus récente."""
    return str(id_).startswith(("dispositif-", "secteurs:", "aap-nouveau:"))


def _hash(*parts) -> str:
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:8]


def _importance(rubrique: str, base: float) -> float:
    return round(POIDS[rubrique] * math.log10(1 + max(float(base), 0.0)), 3)


def _item(man: dict, id_: str, rubrique: str, titre: str, resume: str, chiffres: list, base: float,
          serie=None, secteurs=None, regions=None, source_url: str = "", **detail_extra) -> dict:
    detail = {"serie": serie or [], "secteurs": secteurs or [], "regions": regions or [], "source_url": source_url or ""}
    detail.update(detail_extra)
    return {"id": id_, "version": man["version"], "date": man["date"], "rubrique": rubrique, "titre": titre,
            "resume": resume, "chiffres": [{"libelle": a, "valeur": b} for a, b in chiffres],
            "detail": detail, "importance": _importance(rubrique, base)}


def _effectifs(s: pd.Series, cle: str, nom_cle: str) -> list[dict]:
    c = s.dropna().astype(str).value_counts()
    return [{nom_cle: k, "nombre": int(n)} for k, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
            if n >= EFFECTIF_MIN and k != "inconnu"]


# --- Dispositifs ---------------------------------------------------------------------------------------------
def _dispositifs(a: pd.DataFrame, man: dict, Y: int) -> list[dict]:
    out: list[dict] = []
    cand: list[tuple] = []
    d = a[a["dispositif_source"].notna() & a["annee"].notna()]
    if d.empty:
        return out
    annees_source = {s: set(g["annee"]) for s, g in a[a["annee"].notna()].groupby("source")}
    renseigne = {s: float(g["dispositif_source"].notna().mean()) for s, g in a.groupby("source")}
    for (src, disp), g in d.groupby(["source", "dispositif_source"], sort=True):
        par_an = g.groupby("annee")["montant_eur"].agg(["size", "sum"])
        n = {int(y): int(r["size"]) for y, r in par_an.iterrows()}
        m = {int(y): float(r["sum"]) for y, r in par_an.iterrows()}
        premiere = min(n)
        n1, n0, nY = n.get(Y - 1, 0), n.get(Y - 2, 0), n.get(Y, 0)
        total = sum(n.values())
        annees = range(Y - HISTORIQUE_ANNEES + 1, Y + 1)
        serie = [{"annee": y, "nombre": n.get(y, 0), "montant_eur": round(m.get(y, 0.0), 2)} for y in annees]
        urls = g["source_url"].dropna()
        url = str(urls.mode().iloc[0]) if len(urls) else ""
        sect = _effectifs(g.loc[g["siren_statut"] == "verifie", "naf"].map(section_naf), "section", "section")
        reg = _effectifs(g["region_code"], "region_code", "region_code")
        nom = _nom(str(src))
        lib = _court(disp)
        cle = _hash(src, disp)
        part = renseigne.get(str(src), 1.0)
        savoir = []                  # réserves : dans le panneau de détail (« À savoir »), pas dans la carte
        if premiere in (Y, Y - 1) or n0 >= SEUIL_ARRET_AIDES:
            savoir.append("Le libellé du dispositif a pu changer d'une année à l'autre dans la source.")
        if part < PART_RENSEIGNEE_MIN:
            savoir.append(f"Le dispositif n'est renseigné que pour {_pct(part, False)} des aides de cette source "
                          f"(les lignes masquées n'en portent pas) : ce décompte est partiel.")
        base_c = [("Source", nom)]

        def fait(kind, titre, resume, chiffres, base):
            cand.append((kind, base, _item(man, f"dispositif-{kind}:{src}:{cle}" + (f":{Y}" if kind in ("hausse", "baisse", "arrete") else ""),
                             "Dispositifs", titre, resume, base_c + chiffres, base, serie=serie,
                             secteurs=sect, regions=reg, source_url=url, a_savoir=savoir)))

        arrete = n0 >= SEUIL_ARRET_AIDES and n1 == 0 and nY == 0
        if premiere in (Y, Y - 1) and total >= SEUIL_NOUVEAU_AIDES and any(y < premiere for y in annees_source.get(src, ())):
            fait("nouveau", f"{nom} : « {lib} », un dispositif apparu en {premiere}",
                 f"{_fr(total)} aides pour {_eur(sum(m.values()))} depuis {premiere}.",
                 [("Première année", str(premiere)), ("Aides", _fr(total)), ("Montant", _eur(sum(m.values())))],
                 sum(m.values()))
        if arrete:
            fait("arrete", f"{nom} : « {lib} », aucune aide en {Y - 1} ni en {Y}",
                 f"{_fr(n0)} aides en {Y - 2}, aucune depuis.",
                 [(f"Aides {Y - 2}", _fr(n0)), (f"Aides {Y - 1}", "0"), ("Montant " + str(Y - 2), _eur(m.get(Y - 2, 0)))],
                 m.get(Y - 2, 0))
        elif n0 > 0 and max(n1, n0) >= SEUIL_VARIATION_AIDES:
            var = (n1 - n0) / n0
            if abs(var) >= SEUIL_VARIATION:
                hausse = var > 0
                fait("hausse" if hausse else "baisse",
                     f"{nom} : « {lib} », {'hausse' if hausse else 'baisse'} de {_pct(abs(var), False)} du nombre d'aides en {Y - 1}",
                     f"{_fr(n1)} aides en {Y - 1} contre {_fr(n0)} en {Y - 2} ({_pct(var)}), "
                     f"pour {_eur(m.get(Y - 1, 0))} contre {_eur(m.get(Y - 2, 0))}.",
                     [(f"Aides {Y - 1}", _fr(n1)), (f"Aides {Y - 2}", _fr(n0)), ("Variation", _pct(var)),
                      (f"Montant {Y - 1}", _eur(m.get(Y - 1, 0))), (f"Montant {Y - 2}", _eur(m.get(Y - 2, 0)))],
                     m.get(Y - 1, 0))
    for kind in ("nouveau", "hausse", "baisse", "arrete"):
        gardes = sorted((c for c in cand if c[0] == kind), key=lambda c: (-c[1], c[2]["id"]))
        out += [c[2] for c in gardes[:DISPOSITIFS_MAX_PAR_TYPE]]
    return out


# --- Secteurs ------------------------------------------------------------------------------------------------
def _secteurs(a: pd.DataFrame, man: dict, Y: int) -> list[dict]:
    tout = a[a["annee"].notna()].copy()
    # sources comparables : présentes les trois années (sinon l'écart de part reflète la composition des sources)
    ok = [s for s, g in tout.groupby("source") if {Y, Y - 1, Y - 2} <= set(g["annee"].astype(int))]
    tout = tout[tout["source"].isin(ok)]
    ver = tout[tout["siren_statut"] == "verifie"].copy()
    ver["section"] = ver["naf"].map(section_naf)
    ver = ver[ver["section"] != "inconnu"]
    if ver.empty:
        return []
    cnt = ver.groupby(["annee", "section"]).size()
    tot = ver.groupby("annee").size()
    if tot.get(Y, 0) == 0 or tot.get(Y - 1, 0) == 0 or tot.get(Y - 2, 0) == 0:
        return []
    cand = []
    for sec in sorted(set(ver["section"])):
        part = lambda y: cnt.get((y, sec), 0) / tot[y]
        ecart = part(Y) - (part(Y - 1) + part(Y - 2)) / 2
        if ecart >= SEUIL_SECTEUR_POINTS and cnt.get((Y, sec), 0) >= EFFECTIF_MIN:
            cand.append((ecart, sec, part(Y), (part(Y - 1) + part(Y - 2)) / 2))
    if not cand:
        return []
    cand = sorted(cand, key=lambda x: (-x[0], x[1]))[:SECTEURS_MAX]
    n_tout_Y = int((tout["annee"] == Y).sum())
    tous_ver_Y = int((tout[(tout["annee"] == Y)]["siren_statut"] == "verifie").sum())
    part_ver = tous_ver_Y / n_tout_Y if n_tout_Y else 0.0
    montant = float(ver[ver["annee"] == Y]["montant_eur"].sum())
    serie = [{"annee": int(y), "nombre": int(n), "montant_eur": round(float(ver[ver["annee"] == y]["montant_eur"].sum()), 2)}
             for y, n in sorted(tot.items()) if y >= Y - HISTORIQUE_ANNEES + 1]
    chiffres = [(NAF.get(sec, sec), f"{_pct(p, False)} contre {_pct(moy, False)} en moyenne en {Y - 2} et {Y - 1}")
                for _, sec, p, moy in cand]
    noms = ", ".join(NAF.get(sec, sec) for _, sec, _, _ in cand[:3])
    sect = [{"section": sec, "nombre": int(cnt.get((Y, sec), 0))} for _, sec, _, _ in cand]
    sect = [x for x in sect if x["nombre"] >= EFFECTIF_MIN]
    urls = tout["source_url"].dropna()
    return [_item(man, f"secteurs:{Y}", "Secteurs",
                  f"{len(cand)} secteur{'s' if len(cand) > 1 else ''} en hausse de part dans les aides {Y}",
                  f"Sur les aides à SIREN vérifié ({_pct(part_ver, False)} du total des aides de {Y} des sources suivies "
                  f"depuis {Y - 2}), la part de "
                  f"{noms}{' et les suivants' if len(cand) > 3 else ''} dépasse d'au moins 3 points la moyenne de "
                  f"{Y - 2} et {Y - 1}. L'année {Y} est en cours, donc incomplète. Les aides sans SIREN vérifié ne sont pas classées par secteur.",
                  chiffres, montant, serie=serie, secteurs=sect,
                  source_url=str(urls.mode().iloc[0]) if len(urls) else "")]


# --- Sources -------------------------------------------------------------------------------------------------
def _sources(man: dict, jr: dict, precedent: dict | None) -> list[dict]:
    out = []
    v = man["version"]
    if jr.get("premiere_collecte"):
        n, mt = int(jr.get("nouvelles", 0)), float(jr.get("montant_eur", 0.0))
        nsrc = sum(1 for s in man.get("sources", {}).values() if s.get("statut") in ("ok", "reprise"))
        out.append(_item(man, f"sources:premiere-collecte:{v}", "Sources",
                         f"Première collecte : {_fr(n)} aides, {_eur(mt)}",
                         f"Aucune semaine précédente : toutes les aides publiées sont comptées comme nouvelles "
                         f"({nsrc} sources collectées).",
                         [("Aides", _fr(n)), ("Montant", _eur(mt)), ("Sources", str(nsrc))], mt))
    else:
        par = jr.get("par_source") or {}
        for src in sorted(par):
            n, mt = int(par[src].get("n", 0)), float(par[src].get("montant_eur", 0.0))
            if n > 0:
                out.append(_item(man, f"sources:nouvelles:{src}:{v}", "Sources",
                                 f"{_nom(src)} : {_fr(n)} nouvelle{'s' if n > 1 else ''} aide{'s' if n > 1 else ''} depuis la semaine précédente",
                                 f"{_fr(n)} aides absentes de la version précédente, pour {_eur(mt)}.",
                                 [("Nouvelles aides", _fr(n)), ("Montant", _eur(mt))], mt))
    couvertes = set()
    for src, s in sorted(man.get("sources", {}).items()):
        st = s.get("statut")
        if st not in ("reprise", "echec"):
            continue
        couvertes.add(src)
        prec = ((precedent or {}).get("sources") or {}).get(src, {}).get("statut")
        cat = classer_erreur(s.get("erreur"))
        if st == "reprise":
            titre = f"{_nom(src)} : reprise de la version {s.get('reprise_de') or 'précédente'}"
            res = f"{_nom(src)} : la collecte a échoué cette semaine ({cat}) ; dernière version valide reprise."
        else:
            titre = f"{_nom(src)} : source en échec, aucune version à reprendre"
            res = f"{_nom(src)} : la collecte a échoué cette semaine ({cat}) ; aucune version antérieure disponible."
        if prec == "ok":
            res += " La semaine précédente, la source était à jour."
        out.append(_item(man, f"sources:{st}:{src}:{v}", "Sources", titre, res,
                         [("Statut", "reprise" if st == "reprise" else "en échec"), ("Lignes", _fr(int(s.get("lignes") or 0)))], BASE_ALERTE))
    for t in man.get("transitions_qualite") or []:      # qualité des données (HF-92) : source passée à orange ou rouge
        src, niveau = t["source"], t["apres"]
        motifs = "; ".join(t.get("motifs") or [])[:240]
        titre = f"Qualité des données : {_nom(src)} passe à {niveau}"
        res = f"{_nom(src)} : indicateur de santé {niveau}" + (f" ({motifs})." if motifs else ".")
        if t.get("premier_releve"):
            res += " Premier relevé de qualité : l'état précédent n'est pas connu."
        out.append(_item(man, f"sources:qualite:{src}:{v}", "Sources", titre, res,
                         [("Source", _nom(src)), ("Santé", niveau)], BASE_ALERTE))
    for al in man.get("alertes", []):
        al = str(al)
        src = al.split(" : ")[0]
        col, perte = controles.COLONNES in al, controles.PERTE in al
        if not (col or perte) and src in couvertes:
            continue
        if col:
            titre = f"Changement de colonnes : {_nom(src)}"
        elif perte:
            titre = f"Perte de lignes : {_nom(src)}"
        else:
            titre = f"Alerte de collecte : {_nom(src)}"
        out.append(_item(man, f"sources:alerte:{_hash(al)}:{v}", "Sources", titre, alerte_lisible(al)[:300],
                         [("Source", _nom(src))], BASE_ALERTE))
    return out


# --- Contexte, budget, de minimis ----------------------------------------------------------------------------
def _contexte(ctx: pd.DataFrame, man: dict) -> list[dict]:
    out = []
    if ctx is None or ctx.empty:
        return out
    for ind, g in sorted(ctx.groupby("indicateur_id"), key=lambda kv: str(kv[0])):
        if str(ind).startswith(SANS_ACTUALITE):
            continue
        g = g.dropna(subset=["annee", "valeur"]).sort_values("annee")
        if g.empty:
            continue
        lib, fmt = INDICATEURS.get(str(ind), (str(ind), lambda v: _fr(v, 2)))
        an, val = int(g["annee"].iloc[-1]), float(g["valeur"].iloc[-1])
        chiffres = [(f"Valeur {an}", fmt(val))]
        resume = f"Dernière valeur disponible : {fmt(val)} en {an}."
        incomplete = "incomplète" in str(g["unite"].iloc[-1])      # année en cours : pas de variation contre une année pleine
        if incomplete:
            resume = f"Valeur de l'année en cours, incomplète : {fmt(val)} en {an}."
        elif len(g) > 1:
            pa, pv = int(g["annee"].iloc[-2]), float(g["valeur"].iloc[-2])
            chiffres.append((f"Valeur {pa}", fmt(pv)))
            if pv != 0:
                var = (val - pv) / abs(pv)
                chiffres.append(("Variation", _pct(var)))
                resume += f" Variation de {_pct(var)} par rapport à {pa} ({fmt(pv)})."
        unite = g["unite"].dropna()
        urls = g["source_url"].dropna()
        serie = [{"annee": int(r.annee), "nombre": None, "montant_eur": None, "valeur": float(r.valeur)}
                 for r in g.itertuples()]
        out.append(_item(man, f"contexte:{ind}:{an}", "Contexte", f"{lib} : {fmt(val)} en {an}", resume, chiffres,
                         BASE_CONTEXTE, serie=serie, source_url=str(urls.iloc[-1]) if len(urls) else "",
                         unite=str(unite.iloc[-1 if incomplete else 0]) if len(unite) else ""))
    return out


def _budget(bud: pd.DataFrame, man: dict) -> list[dict]:
    if bud is None or bud.empty:
        return []
    b = bud.dropna(subset=["annee"]).copy()
    b["annee"] = b["annee"].astype(int)
    b["cp_eur"] = b["cp_eur"].astype(float).fillna(0.0)
    par, etape = {}, {}
    for y, g in b.groupby("annee"):
        e = "LFI" if (g["etape"] == "LFI").any() else "PLF"
        par[int(y)], etape[int(y)] = float(g.loc[g["etape"] == e, "cp_eur"].sum()), e
    ys = sorted(par)
    y = ys[-1]
    chiffres = [(f"Crédits de paiement {y} ({etape[y]})", _eur(par[y]))]
    resume = f"Crédits de paiement de {_eur(par[y])} pour l'exercice {y} ({etape[y]})."
    if len(ys) > 1:
        p = ys[-2]
        chiffres.append((f"Crédits de paiement {p} ({etape[p]})", _eur(par[p])))
        if par[p]:
            var = (par[y] - par[p]) / par[p]
            chiffres.append(("Variation", _pct(var)))
            resume += f" Variation de {_pct(var)} par rapport à l'exercice {p} ({_eur(par[p])})."
    urls = b["source_url"].dropna()
    serie = [{"annee": a, "nombre": None, "montant_eur": round(par[a], 2)} for a in ys]
    return [_item(man, f"budget:{y}", "Budget", f"Budget : {_eur(par[y])} de crédits de paiement pour {y}",
                  resume, chiffres, par[y], serie=serie, source_url=str(urls.iloc[-1]) if len(urls) else "")]


def _page_jeu(url: str) -> str:
    """Page du jeu de données sur data.economie.gouv.fr (et non l'adresse du téléchargement), à partir de l'adresse collectée."""
    m = re.search(r"/datasets/([^/]+)", str(url or ""))
    return f"https://data.economie.gouv.fr/explore/dataset/{m.group(1)}/" if m else str(url or "")


def _plf_operateurs(be: pd.DataFrame) -> tuple[int, pd.DataFrame] | None:
    """(année du dernier PLF, tableau programme -> CP de la LFI précédente et du PLF) pour les subventions aux opérateurs."""
    o = be[be["perimetre"].astype(str) == "subventions_operateurs"].copy()
    if o.empty:
        return None
    o["annee"] = pd.to_numeric(o["annee"], errors="coerce")
    o["cp"] = pd.to_numeric(o["cp"], errors="coerce").fillna(0.0)
    y = int(o.loc[o["etape"] == "plf", "annee"].max())
    base = o[(o["etape"] == "lfi") & (o["annee"] == y - 1)].groupby("programme_code")["cp"].sum()
    cible = o[(o["etape"] == "plf") & (o["annee"] == y)].groupby("programme_code")["cp"].sum()
    return y, pd.DataFrame({"base": base, "cible": cible}).fillna(0.0)


def _budget_etat(be: pd.DataFrame | None, be_prec: pd.DataFrame | None, man: dict) -> list[dict]:
    """Budget de l'État (source `budget_etat`) : publication du jeu PLF de l'année et, d'une semaine à l'autre, changements
    de crédits ou d'étape. Faits tirés des jeux ouverts seulement (aucun site officiel consultable sans contournement)."""
    if be is None or be.empty:
        return []
    r = _plf_operateurs(be)
    if r is None:
        return []
    y, t = r
    res = []
    op = be[(be["perimetre"].astype(str) == "subventions_operateurs") & (be["etape"] == "plf")]
    pub = pd.to_datetime(op["publie_le"], errors="coerce").dropna()
    url = _page_jeu(op["source_url"].dropna().iloc[0]) if op["source_url"].notna().any() else ""
    tb, tc = float(t["base"].sum()), float(t["cible"].sum())
    hausse, baisse = int(((t["cible"] > t["base"]) & (t["base"] > 0)).sum()), int(((t["cible"] < t["base"]) & (t["cible"] > 0)).sum())
    quand = f" publié le {pub.max():%d/%m/%Y}" if len(pub) else ""
    ch = [(f"Subventions aux opérateurs, LFI {y - 1}", _eur(tb)), (f"Subventions aux opérateurs, PLF {y}", _eur(tc))]
    resume = (f"Le jeu « PAP Opérateurs » du PLF {y}{quand} donne {_eur(tc)} de subventions de l'État aux opérateurs, contre "
              f"{_eur(tb)} en LFI {y - 1}")
    if tb > 0:
        ch.append(("Variation", _pct((tc - tb) / tb)))
        resume += f" ({_pct((tc - tb) / tb)})"
    resume += (f" : {hausse} programme(s) en hausse, {baisse} en baisse. Étape : PLF {y} déposé ; aucun jeu LFI {y} publié. "
               "Indicateur approché : subventions aux opérateurs, non crédits des programmes entiers.")
    res.append(_item(man, f"budget-etat:plf{y}", "Budget", f"Budget de l'État : PLF {y}, subventions aux opérateurs{quand}",
                     resume, ch, tc, source_url=url))
    if be_prec is not None and not be_prec.empty:
        rp = _plf_operateurs(be_prec)
        if rp is not None:
            yp, tp = rp
            diff = (t["cible"].reindex(tp.index.union(t.index)).fillna(0.0) - tp["cible"].reindex(tp.index.union(t.index)).fillna(0.0))
            n = int((diff.abs() > 1.0).sum())
            if yp != y or n:
                txt = (f"L'exercice du PLF passe de {yp} à {y}." if yp != y else f"{n} programme(s) voient leurs crédits PLF {y} modifiés "
                       "par rapport à la collecte précédente.")
                res.append(_item(man, f"budget-etat:changements:{y}", "Budget", f"Budget de l'État : crédits {y} modifiés depuis la semaine précédente",
                                 txt, [("Programmes modifiés", str(n))], float(diff.abs().sum()), source_url=url))
    return res


def _de_minimis(a: pd.DataFrame, man: dict, d: date) -> list[dict]:
    m = a[(a["source"] == "minimis") & a["date_octroi"].notna()].copy()
    if m.empty:
        return []
    m["date_octroi"] = pd.to_datetime(m["date_octroi"])
    per = m["date_octroi"].dt.to_period("M")
    cur = pd.Period(year=d.year, month=d.month, freq="M")
    dernier, avant = cur - 1, cur - 2
    n1, n0 = int((per == dernier).sum()), int((per == avant).sum())
    if n1 == 0 and n0 == 0:
        return []
    mt1 = float(m.loc[per == dernier, "montant_eur"].sum())
    mt0 = float(m.loc[per == avant, "montant_eur"].sum())
    chiffres = [(f"Aides en {_mois(dernier)}", _fr(n1)), (f"Aides en {_mois(avant)}", _fr(n0)),
                (f"Montant en {_mois(dernier)}", _eur(mt1)), (f"Montant en {_mois(avant)}", _eur(mt0))]
    resume = (f"{_fr(n1)} aides de minimis ({_eur(mt1)}) à la date d'octroi en {_mois(dernier)}, "
              f"contre {_fr(n0)} ({_eur(mt0)}) en {_mois(avant)}.")
    if n0:
        var = (n1 - n0) / n0
        chiffres.append(("Variation du nombre", _pct(var)))
        resume += f" Variation du nombre : {_pct(var)}."
    serie = [{"annee": str(p), "nombre": int((per == p).sum()), "montant_eur": round(float(m.loc[per == p, "montant_eur"].sum()), 2)}
             for p in [dernier - k for k in range(11, -1, -1)]]
    urls = m["source_url"].dropna()
    return [_item(man, f"minimis:{dernier}", "De minimis", f"De minimis : {_fr(n1)} aides en {_mois(dernier)}", resume,
                  chiffres, mt1, serie=serie, source_url=str(urls.mode().iloc[0]) if len(urls) else "")]


# --- appels à projets ----------------------------------------------------------------------------------------
def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()).strip("-")


def _appels(aap: pd.DataFrame | None, aap_prec: pd.DataFrame | None, man: dict) -> list[dict]:
    """Actualités « appels à projets » : état par financeur + nouveaux `aap_id` depuis la version précédente."""
    if aap is None or aap.empty:
        return []
    t = aap.copy()
    for c in ("aap_id", "titre", "financeur", "statut", "source", "url", "source_url"):
        t[c] = t[c].astype("object").where(t[c].notna(), None) if c in t.columns else None
    t["budget_eur"] = pd.to_numeric(t.get("budget_eur"), errors="coerce")
    t["annee"] = pd.to_numeric(t.get("annee"), errors="coerce")
    Y = date.fromisoformat(man["date"]).year
    res: list[dict] = []
    # état : ouverts / à venir par financeur
    ouv = t[t["statut"].isin(["ouvert", "a_venir"])]
    par = t.groupby("financeur").agg(total=("aap_id", "size"))
    par["ouverts"] = ouv[ouv["statut"] == "ouvert"].groupby("financeur").size()
    par["a_venir"] = ouv[ouv["statut"] == "a_venir"].groupby("financeur").size()
    par = par.fillna(0).astype(int).sort_values(["ouverts", "a_venir", "total"], ascending=False)
    n_o, n_a = int(par["ouverts"].sum()), int(par["a_venir"].sum())
    chiffres = [("Appels ouverts", _fr(n_o)), ("Appels à venir", _fr(n_a)), ("Appels catalogués", _fr(len(t)))]
    chiffres += [(f"{f}", f"{_fr(r.ouverts)} ouverts, {_fr(r.a_venir)} à venir") for f, r in par.head(8).iterrows()]
    sans_cloture = sorted(t.loc[t["date_cloture"].isna(), "financeur"].dropna().unique()) if "date_cloture" in t else []
    savoir = ["Le statut « ouvert » suppose une date de clôture connue. Financeurs dont certains appels n'en ont pas "
              "dans leur source : " + ", ".join(sans_cloture[:8]) + "."] if sans_cloture else []
    ya = t[t["annee"].between(Y - 5, Y + 1)]
    serie = [{"annee": int(a), "nombre": int(len(g)),
              "montant_eur": round(float(g["budget_eur"].sum()), 2) if g["budget_eur"].notna().any() else None}
             for a, g in sorted(ya.groupby("annee"))]
    base = float(ouv["budget_eur"].sum()) if len(ouv) else 0.0
    urls = t["source_url"].dropna()
    res.append(_item(man, "aap:etat", "Appels à projets",
                     f"Appels à projets : {_fr(n_o)} ouverts, {_fr(n_a)} à venir",
                     f"{_fr(n_o)} appels ouverts et {_fr(n_a)} à venir sur {_fr(len(t))} appels catalogués "
                     f"({_fr(par.shape[0])} financeurs).", chiffres, max(base, 1e7), serie=serie,
                     source_url=str(urls.mode().iloc[0]) if len(urls) else "", a_savoir=savoir))
    # événements : appels apparus depuis la version précédente
    if aap_prec is not None and "aap_id" in aap_prec.columns and "source" in aap_prec.columns:
        connus = set(aap_prec["aap_id"].dropna().astype(str))
        sources_prec = set(aap_prec["source"].dropna().astype(str))
        nouveaux = t[~t["aap_id"].astype(str).isin(connus) & t["source"].astype(str).isin(sources_prec)]
        for f, g in sorted(nouveaux.groupby("financeur"), key=lambda kv: str(kv[0])):
            g = g.sort_values("aap_id")
            n_ov, n_av = int((g["statut"] == "ouvert").sum()), int((g["statut"] == "a_venir").sum())
            budget = float(g["budget_eur"].sum())
            titres = [_court(x) for x in g["titre"].dropna().head(3)]
            ch = [("Nouveaux appels", _fr(len(g))), ("dont ouverts", _fr(n_ov)), ("dont à venir", _fr(n_av))]
            if g["budget_eur"].notna().any():
                ch.append(("Budget annoncé", _eur(budget)))
            resume = (f"{_fr(len(g))} " + ("nouveaux appels" if len(g) > 1 else "nouvel appel") + f" au catalogue de {f} "
                      f"({_fr(n_ov)} ouvert(s), {_fr(n_av)} à venir) : " + " ; ".join(titres)
                      + (" ; ..." if len(g) > len(titres) else "") + ".")
            res.append(_item(man, f"aap-nouveau:{_slug(f)}:{_hash(*g['aap_id'])}", "Appels à projets",
                             _court(f"Nouveaux appels : {f}, {_fr(len(g))} édition" + ("s" if len(g) > 1 else "")),
                             resume, ch, max(budget, 1e6), source_url=str(g["source_url"].dropna().iloc[0])
                             if g["source_url"].notna().any() else ""))
    return res


# --- point d'entrée ------------------------------------------------------------------------------------------
def actualites(aides: pd.DataFrame, contexte: pd.DataFrame, budget: pd.DataFrame, manifeste: dict,
               journal: dict, precedent: dict | None = None, connues=None, aap: pd.DataFrame | None = None,
               aap_precedent: pd.DataFrame | None = None, budget_etat: pd.DataFrame | None = None,
               budget_etat_precedent: pd.DataFrame | None = None) -> list[dict]:
    """Actualités de la version décrite par `manifeste` (voir la docstring du module).

    `aides` : table publiée (masquée) ; `precedent` : manifeste de la version précédente, ou None ;
    `connues` : identifiants déjà parus dans une semaine précédente : les faits « événement » (voir
    `est_evenement`) qui y figurent ne sont pas répétés ; `aap` / `aap_precedent` : table des appels à projets de
    la version et de la version précédente (None : pas d'actualité d'appels, respectivement pas de nouveaux appels).
    """
    a = aides.copy()
    for c in _COLONNES_UTILES:
        if c not in a.columns:
            a[c] = None
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    a["annee"] = pd.to_numeric(a["annee"], errors="coerce")
    a["source"] = a["source"].astype("object")
    for c in ("dispositif_source", "siren_statut", "naf", "region_code", "source_url"):
        a[c] = a[c].astype("object").where(a[c].notna(), None)
    d = date.fromisoformat(manifeste["date"])
    Y = d.year
    res: list[dict] = []
    res += _dispositifs(a, manifeste, Y)
    res += _secteurs(a, manifeste, Y)
    res += _sources(manifeste, journal or {}, precedent)
    res += _contexte(contexte, manifeste)
    res += _budget(budget, manifeste)
    res += _budget_etat(budget_etat, budget_etat_precedent, manifeste)
    res += _de_minimis(a, manifeste, d)
    res += _appels(aap, aap_precedent, manifeste)
    if connues:
        res = [x for x in res if not (est_evenement(x["id"]) and x["id"] in connues)]
    res.sort(key=lambda x: (-x["importance"], x["id"]))
    return res
