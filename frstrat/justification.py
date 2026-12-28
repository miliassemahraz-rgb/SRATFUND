"""Fiches de justification (D10) : pourquoi un élément figure dans la stratégie.

`fiche(element, contexte)` renvoie, pour un dispositif, un appel à projets, un profil de clients ou une activité :
les sources et leur version de collecte, le modèle publié et la raison de son choix, la fiabilité mesurée (métrique et
valeur), les variables qui pèsent, les contributions de chaque critère au flux net PROMETHEE (poids × préférence nette,
dont la somme est le φ net), les hypothèses HF concernées et le libellé obligatoire. Une fiche sans version de collecte
ou sans métrique de fiabilité est refusée (`FicheRefusee`) : aucun chiffre n'est publié sans les deux.

`contexte` : dictionnaire construit par `frstrat.strategie.contexte` (version, manifeste, modèles retenus, tables du
classement multicritère). Aucune donnée individuelle : ni SIREN, ni nom de personne.
"""
from __future__ import annotations

import math

import pandas as pd

try:                                   # licences déclarées par la collecte ; repli si le module de tableau change
    from frstrat.collecte.tableau import LICENCES
except Exception:                      # pragma: no cover
    LICENCES = {}

AVERTISSEMENT = ("Prévision indicative ; fiabilité mesurée : {fiabilite} ; un score n'établit pas de lien de cause à "
                 "effet ; non contrôlée par des experts humains.")

SOURCES_AIDES = ("ademe", "fonds_vert", "minimis", "cordis_fr", "cordis_h2020", "scdl_subventions", "subv_regions", "fts_fr",
                 "inov_laureats", "fonds_ue_regions")
SOURCES_CONTEXTE = ("eurostat", "insee_climat", "insee_creations", "insee_defaillances", "bodacc", "cdc_laureats",
                    "budget_plf")
SOURCES_AAP = ("aap_eu", "aap_idf", "aap_occitanie", "aap_anr_dgpie", "aap_tee")
SOURCES_PAR_TYPE = {"dispositif": SOURCES_AIDES + SOURCES_CONTEXTE, "profil": SOURCES_AIDES + ("sirene",),
                    "activite": SOURCES_AIDES + ("sirene",), "aap": SOURCES_AAP + SOURCES_AIDES}

# Hypothèses du registre (frstrat/docs/HYPOTHESES.md) qui conditionnent chaque type d'élément. Liste statique.
HYPOTHESES = {
    "dispositif": [
        ("HF-13", "année complète par source : 2026 n'est jamais lue comme une baisse"),
        ("HF-14", "datation des signaux : aucune information postérieure à la date de coupure"),
        ("HF-18", "test glissant (origines 2019 à 2025, historique allongé depuis 2016 (HF-91)) qui mesure la fiabilité"),
        ("HF-21", "règle D3 : un modèle n'est publié que s'il bat la référence naïve"),
        ("HF-22", "modèles de montants : cible en log, apprentissage poolé"),
        ("HF-23", "fourchette conforme à 80 % en échelle log"),
        ("HF-25", "choix du modèle publié et cohérence de signe des effets"),
        ("HF-30", "poids AHP proposés, à valider au jalon J3"),
        ("HF-31", "critères C1-C8, sens et transformation de la fiabilité (C6)"),
        ("HF-32", "PROMETHEE II : seuils q et p aux quantiles 10 % et 90 %"),
        ("HF-34", "robustesse : Monte Carlo, seuil de 0,7 sur la probabilité du top 10"),
        ("HF-35", "accessibilité d'un dispositif pour un profil"),
        ("HF-41", "scénarios : chocs sur les entrées du panel"),
        ("HF-45", "C2 d'un dispositif = probabilité de hausse moyenne de sa famille (cellules)"),
        ("HF-46", "C6 d'un dispositif = 1 − MdAPE du modèle publié, identique pour tous les dispositifs testés"),
        ("HF-48", "dispositifs non testés et « autre:… » exclus du classement"),
        ("HF-50", "quadrants croissance × accessibilité (médianes) et actions"),
        ("HF-51", "« à surveiller » : priorité non robuste, ou rang qui change de plus de 10 places dans un scénario"),
        ("HF-72", "entreprise = type « entreprise » ou entrepreneur individuel identifié par Sirene (personne physique avec NAF)"),
        ("HF-73", "pertinence entreprises : seuil de 20 % des montants, couverture minimale de 30 %, statuts cible, hors cible, inconnue"),
        ("HF-74", "exclusions et inclusions forcées : justification obligatoire"),
        ("HF-75", "les dispositifs hors cible sont retirés du classement et exportés dans « Hors cible entreprises »"),
    ],
    "aap": [
        ("HF-37", "éditions déduites des vagues de dates d'octroi"),
        ("HF-38", "séries d'appels récurrents"),
        ("HF-39", "probabilité d'une nouvelle édition (logit contre fréquence)"),
        ("HF-40", "fenêtre d'ouverture et enveloppe prévues"),
        ("HF-30", "poids AHP proposés, à valider au jalon J3"),
        ("HF-31", "critères C1-C8 et sens"),
        ("HF-32", "PROMETHEE II : seuils q et p aux quantiles 10 % et 90 %"),
        ("HF-34", "robustesse : Monte Carlo, seuil de 0,7 sur la probabilité du top 10"),
        ("HF-47", "C6 d'un appel = 1 − Brier / 0,25 du modèle publié pour son origine ; C8 = proximité de la fenêtre"),
        ("HF-49", "seuls les appels testés (au moins deux éditions) sont classés ; un appel jamais vu n'est pas prévisible"),
        ("HF-76", "pertinence d'un appel : héritée du dispositif (édition déduite) ou règle de mots-clés sur les bénéficiaires visés (catalogue)"),
        ("HF-75", "les appels hors cible sont retirés du classement et exportés dans « Hors cible entreprises »"),
    ],
    "profil": [
        ("HF-26", "cellules famille × section NAF × catégorie ; modalité « inconnue » conservée"),
        ("HF-27", "variables et cibles des cellules"),
        ("HF-28", "classification des cellules : test, horizons, calibration"),
        ("HF-29", "suggestions : seuils, statut « quasi certain », horizon non validé"),
        ("HF-30", "poids AHP proposés, à valider au jalon J3"),
        ("HF-32", "PROMETHEE II : seuils q et p aux quantiles 10 % et 90 %"),
        ("HF-34", "robustesse : Monte Carlo, seuil de 0,7 sur la probabilité du top 10"),
        ("HF-35", "accessibilité d'un dispositif pour un profil"),
        ("HF-52", "profils de clients : options (section × catégorie) recommandables, critères et poids"),
    ],
    "activite": [
        ("HF-26", "cellules famille × section NAF × catégorie ; modalité « inconnue » conservée"),
        ("HF-27", "variables et cibles des cellules"),
        ("HF-28", "classification des cellules : test, horizons, calibration"),
        ("HF-29", "suggestions et activités : agrégat des cellules, horizon non validé"),
    ],
}


class FicheRefusee(ValueError):
    """Une fiche ne peut pas être produite : version de collecte ou métrique de fiabilité manquante."""


def _nombre(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) or math.isinf(v) else v


def mention(fiabilite: dict) -> str:
    """Libellé obligatoire de toute prévision affichée ou écrite, avec la fiabilité mesurée."""
    v = _nombre(fiabilite.get("valeur"))
    if v is None or not fiabilite.get("metrique"):
        raise FicheRefusee("Libellé impossible : aucune métrique de fiabilité mesurée.")
    txt = f"{fiabilite['metrique']} = {v:.3f}"
    if fiabilite.get("reference") is not None and _nombre(fiabilite.get("valeur_reference")) is not None:
        txt += f" (référence {fiabilite['reference']} : {_nombre(fiabilite['valeur_reference']):.3f})"
    if fiabilite.get("detail"):
        txt += f" ; {fiabilite['detail']}"
    return AVERTISSEMENT.format(fiabilite=txt)


# ---------------------------------------------------------------------------------------------------------------
# Fiabilité mesurée des modèles publiés (sert aussi au critère C6)
def fiabilite_dispositifs(modeles: dict | None) -> dict:
    """Modèle publié des montants par dispositif : MASE (métrique du choix), MdAPE ; indice C6 = 1 − MdAPE borné."""
    if not modeles or "choix" not in modeles:
        return {}
    ch = modeles["choix"]
    m = (modeles.get("candidats", {}).get(ch["retenu"], {}) or {}).get("moyenne", {}) or {}
    mdape = _nombre(m.get("mdape"))
    return {"modele": ch["retenu"], "metrique": ch["metrique"].upper() if ch.get("metrique") else None,
            "valeur": _nombre(ch.get("valeur")), "reference": ch.get("reference"),
            "valeur_reference": _nombre(ch.get("valeur_reference")), "bat_reference": ch.get("bat_reference"),
            "raison": ch.get("raison"), "mdape": mdape, "couverture": _nombre(m.get("couverture")),
            "detail": (f"MdAPE {mdape:.2f}" if mdape is not None else None),
            "indice_c6": None if mdape is None else float(min(1.0, max(0.0, 1.0 - mdape)))}


def fiabilite_aap(modeles: dict | None, origine: str | None) -> dict:
    """Modèle publié pour l'origine de l'appel (catalogue ou déduite) : Brier ; indice C6 = 1 − Brier / 0,25 borné."""
    if not modeles:
        return {}
    ch = (modeles.get("choix_par_origine") or {}).get(origine) or modeles.get("choix")
    if not ch:
        return {}
    brier = _nombre(ch.get("valeur"))
    return {"modele": ch.get("retenu"), "metrique": "Brier", "valeur": brier, "reference": ch.get("reference"),
            "valeur_reference": _nombre(ch.get("valeur_reference")), "bat_reference": ch.get("bat_reference"),
            "raison": ch.get("raison"), "origine": origine,
            "detail": f"origine {origine}" if origine else None,
            "indice_c6": None if brier is None else float(min(1.0, max(0.0, 1.0 - brier / 0.25)))}


def fiabilite_cellules(modeles: dict | None, cible: str = "y_hausse") -> dict:
    """Modèle publié pour la cible des cellules (par défaut la hausse) : Brier et AUC du test, horizon non validé."""
    if not modeles or cible not in (modeles.get("cibles") or {}):
        return {}
    c = modeles["cibles"][cible]
    ch = c.get("choix") or {}
    met = ((c.get("candidats") or {}).get(ch.get("retenu"), {}) or {}).get("metriques", {}) or {}
    auc = _nombre(met.get("auc"))
    return {"modele": ch.get("retenu"), "metrique": "Brier", "valeur": _nombre(ch.get("valeur")),
            "reference": ch.get("reference"), "valeur_reference": _nombre(ch.get("valeur_reference")),
            "bat_reference": ch.get("bat_reference"), "raison": ch.get("raison"), "auc": auc, "cible": cible,
            "detail": ("AUC " + f"{auc:.2f}" if auc is not None else "AUC non mesurée")
                      + " ; propagation 2027-2029 non testée (horizon_valide = False)"}


# ---------------------------------------------------------------------------------------------------------------
def sources(contexte: dict, type_: str) -> list[dict]:
    """Sources de la collecte qui alimentent ce type d'élément : statut, licence, empreinte du fichier brut."""
    man = contexte.get("manifest") or {}
    out = []
    for nom in SOURCES_PAR_TYPE[type_]:
        s = (man.get("sources") or {}).get(nom)
        if not s:
            continue
        out.append({"source": nom, "licence": LICENCES.get(nom, "non renseignée"), "statut": s.get("statut"),
                    "sha256_brut": s.get("sha256_brut"), "version_collecte": contexte["version_collecte"]})
    return out


def _contributions(ligne: pd.Series | None, contexte: dict) -> dict | None:
    """Décomposition du φ net : pour chaque critère utilisé, poids, valeur, contribution (poids × préférence nette)."""
    if ligne is None:
        return None
    poids = (contexte.get("poids") or {}).get(f"{ligne['type']}|{int(ligne['horizon'])}", {}).get("ahp", {})
    libelles = {c["id"]: c["libelle"] for c in contexte.get("criteres", [])}
    lignes, total = [], 0.0
    for cle in [c for c in ligne.index if str(c).startswith("k_")]:
        k = _nombre(ligne[cle])
        if k is None:
            continue
        cid = cle[2:]
        total += k
        lignes.append({"critere": cid, "libelle": libelles.get(cid, cid), "poids": poids.get(cid),
                       "valeur": _nombre(ligne.get(cid)), "contribution": k})
    return {"phi": _nombre(ligne["phi"]), "somme_contributions": total, "criteres": lignes,
            "methode": "φ net PROMETHEE II = Σ critères (poids × préférence nette moyenne sur les autres options)"}


def _ligne_mcda(contexte: dict, type_: str, option_id: str, horizon: int) -> pd.Series | None:
    t = contexte.get("mcda")
    if t is None or not len(t):
        return None
    m = t[(t["type"] == type_) & (t["option_id"] == option_id) & (t["horizon"] == horizon)]
    return m.iloc[0] if len(m) else None


def _robustesse(contexte: dict, type_: str, option_id: str, horizon: int) -> dict | None:
    r = contexte.get("robustesse")
    if r is None or not len(r):
        return None
    m = r[(r["type"] == type_) & (r["option_id"] == option_id) & (r["horizon"] == horizon)]
    if not len(m):
        return None
    x = m.iloc[0]
    return {"p_top_k": _nombre(x["p_top_k"]), "rang_median": _nombre(x["rang_median"]), "label": x["label"]}


def _variables_dispositif(contexte: dict, option_id: str, horizon: int) -> list[str]:
    fd = contexte.get("fd")
    if fd is None:
        return []
    m = fd[(fd["dispositif_id"] == option_id) & (fd["horizon"] == horizon)]
    if not len(m) or "top_variables" not in m.columns:
        return []
    v = m.iloc[0]["top_variables"]
    return [str(x) for x in (list(v) if v is not None and not isinstance(v, float) else [])]


def _variables_cellules(modeles: dict | None, cible: str = "y_hausse", n: int = 3) -> list[str]:
    c = ((modeles or {}).get("cibles") or {}).get(cible) or {}
    perm = c.get("importance_permutation_gbm") or []
    if perm:
        return [f"{p['variable']} (baisse d'AUC {p['baisse_auc']:.3f})" for p in perm[:n]]
    rc = sorted(c.get("rapports_de_cotes") or [], key=lambda r: -abs(math.log(max(r["rapport_cotes"], 1e-9))))
    return [f"{r['variable']} (rapport de cotes {r['rapport_cotes']:.2f})" for r in rc[:n]]


def pertinence_dispositif(contexte: dict, dispositif_id: str) -> dict | None:
    """Pertinence pour les entreprises du dispositif (table `pertinence` du contexte) : statut, part, couverture, phrase."""
    t = contexte.get("pertinence")
    if t is None or not len(t):
        return None
    m = t[t["dispositif_id"] == dispositif_id]
    if not len(m):
        return None
    from frstrat.strategie import phrase_pertinence
    x = m.iloc[0]
    return {"statut": x["statut"], "part_entreprises": _nombre(x["part_entreprises"]),
            "couverture_type": _nombre(x["couverture_type"]), "phrase": phrase_pertinence(x)}


def fiche(element: dict, contexte: dict) -> dict:
    """Fiche D10 de `element` = {"type": dispositif|aap|profil|activite, "id": ..., "horizon": 2027|2028|2029}."""
    t = element.get("type")
    if t not in HYPOTHESES:
        raise FicheRefusee(f"Type d'élément inconnu : « {t} » (attendu : {', '.join(HYPOTHESES)}).")
    version = contexte.get("version_collecte")
    if not version:
        raise FicheRefusee(f"Fiche refusée pour {t} « {element.get('id')} » : version de collecte inconnue.")
    h, eid = int(element["horizon"]), element["id"]
    ligne = _ligne_mcda(contexte, t, eid, h) if t != "activite" else None
    if t == "dispositif":
        fiab = fiabilite_dispositifs(contexte.get("modeles_dispositifs"))
        variables = _variables_dispositif(contexte, eid, h)
    elif t == "aap":
        origine = None if ligne is None else ligne.get("origine")
        fiab = fiabilite_aap(contexte.get("modeles_aap"), origine if isinstance(origine, str) else None)
        variables = ["n_editions, régularité, ancienneté de la dernière édition, financeur (logit)"]
    else:
        fiab = fiabilite_cellules(contexte.get("modeles_cellules"))
        variables = _variables_cellules(contexte.get("modeles_cellules"))
    if not fiab or _nombre(fiab.get("valeur")) is None or not fiab.get("metrique"):
        raise FicheRefusee(f"Fiche refusée pour {t} « {eid} » : aucune métrique de fiabilité mesurée.")
    f = {"element": {"type": t, "id": eid, "horizon": h, "libelle": element.get("libelle")},
         "version_collecte": version, "sources": sources(contexte, t),
         "modele": {"nom": fiab.get("modele"), "raison_du_choix": fiab.get("raison"),
                    "bat_reference": fiab.get("bat_reference")},
         "fiabilite": {k: fiab.get(k) for k in ("metrique", "valeur", "reference", "valeur_reference", "mdape",
                                                "auc", "couverture", "indice_c6", "detail") if k in fiab},
         "variables_principales": variables,
         "contributions": _contributions(ligne, contexte) if t != "activite" else None,
         "robustesse": _robustesse(contexte, t, eid, h) if t != "activite" else None,
         "hypotheses": [{"id": i, "texte": x} for i, x in HYPOTHESES[t]],
         "limites": list(element.get("limites") or [])}
    if t in ("profil", "activite"):
        f["limites"].append("horizon non validé : la propagation 2027-2029 des cellules n'a pas été testée sur le passé.")
    f["mention"] = mention(fiab)
    if t == "dispositif":
        f["pertinence"] = pertinence_dispositif(contexte, eid)
    return f


# ---------------------------------------------------------------------------------------------------------------
# Publication compacte : les blocs identiques d'un type d'élément (sources, hypothèses, modèle, fiabilité, libellé) sont
# écrits une seule fois sous `communs`, chaque fiche n'en garde que l'identifiant (`commun`).
CHAMPS_COMMUNS = ("version_collecte", "sources", "modele", "fiabilite", "hypotheses", "mention", "limites")


def compacter(fiches: dict[str, dict]) -> dict:
    import hashlib
    import json
    communs, out = {}, {}
    for cle, f in fiches.items():
        c = {x: f[x] for x in CHAMPS_COMMUNS}
        cid = hashlib.sha1(json.dumps(c, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:10]
        communs.setdefault(cid, c)
        out[cle] = {**{x: v for x, v in f.items() if x not in CHAMPS_COMMUNS}, "commun": cid}
    return {"schema": 1, "communs": communs, "fiches": out}


def developper(doc: dict, cle: str) -> dict:
    """Fiche complète `cle` ("<type>|<identifiant>|<horizon>") d'un document produit par `compacter`."""
    f = dict(doc["fiches"][cle])
    return {**doc["communs"][f.pop("commun")], **f}
