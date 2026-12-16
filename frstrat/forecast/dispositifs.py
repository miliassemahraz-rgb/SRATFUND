"""Modèles de montants par dispositif : mesure causale, sélection, prévision 2027-2029 (Task 8a).

`evaluer(panel_builder)` : candidats persistance, croissance_moyenne, grille_A_causale, ridge, gbm, empilement,
mesurés sur le test glissant (backtest.origins) sans fuite : à l'origine T, panel à as_of = 01/01/T, apprentissage
poolé sur toutes les paires (t, t+1) complètes avec t+1 <= T-1 (origine 2024 : la seule paire 2022 -> 2023 ; c'est
très peu, la mesure de ridge/gbm y est fragile), grille réglée sur les seules origines précédentes, empilement pondéré
par l'inverse du MASE des seules origines précédentes (poids égaux à la première). Puis `selection.choisir` sur le MASE
moyen (règle D3 : un modèle n'est publié que s'il bat la meilleure référence naïve).

`prevoir(panel_as_of_today, choix)` : prévision 2027-2029 du modèle retenu, fourchette conforme.

Commande : `python -m frstrat.forecast.dispositifs` -> data/fr/processed/forecast_dispositifs.parquet et
modeles_dispositifs.json.
"""
from __future__ import annotations

import argparse
import math
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from frstrat.forecast import backtest, baselines, conformal, explain_reg, features, grid, load_reglages, models, selection
from frstrat.panel import SIGNAUX

REFERENCES = ("persistance", "croissance_moyenne", "moyenne_propre")
ML = ("ridge_contraint", "gbm", "ridge_contraint_pool", "gbm_pool", "ridge_contraint_relatif", "gbm_relatif")
BASES = ("persistance", "croissance_moyenne", "moyenne_propre", "grille_A_causale", *ML)
CANDIDATS = (*BASES, "empilement")
FAMILLE = {**{n: "reference" for n in REFERENCES}, "grille_A_causale": "modele", **{n: "modele" for n in ML},
           "empilement": "empilement"}


# ---------------------------------------------------------------------------------------------------------------
# Prévisions à un an de chaque modèle : f(panel, base_year) -> historique + central

def avec_moy(d: pd.DataFrame) -> pd.DataFrame:
    """Ajoute `moy_propre` (moyenne des 3 dernières années complètes, NA sous 2 ans) et `ancre` (niveau auquel se
    rapporte la croissance prévue : le dernier montant sauf pour les modèles relatifs au niveau propre)."""
    d = d.copy()
    d["moy_propre"] = [features.moyenne_propre(x) for x in d["serie"]]
    if "ancre" not in d.columns:
        d["ancre"] = d["dernier"]
    if "base_inclut_partiel" not in d.columns:
        d["base_inclut_partiel"] = False
    return d


def _enrichi(f):
    return lambda panel, by: avec_moy(f(panel, by))


def partiel_en_cours(panel: pd.DataFrame, base_year: int) -> pd.Series:
    """Montants PARTIELS observés de l'année en cours (base_year + 1, incomplète), par dispositif. Jamais une variable des
    modèles ; ne sert qu'à la base de niveau en production et au contrôle du plancher (HF-59, HF-60)."""
    p = panel[(panel["annee"] == base_year + 1) & ~panel["complete"].astype(bool)]
    return p.set_index("dispositif_id")["montant"]


def base_niveau(d: pd.DataFrame, partiel: pd.Series | None) -> pd.DataFrame:
    """Base de niveau : moyenne propre ; en production, si le partiel de l'année en cours la dépasse, moyenne(2 dernières
    années complètes, partiel) (le partiel est un plancher du réel : choix prudent). Colonnes `ancre` (base) et
    `base_inclut_partiel`. Absente du test glissant (pas d'équivalent historique du partiel)."""
    d = d.copy()
    moy = d["moy_propre"].to_numpy(float)
    base = np.where(np.isnan(moy), d["dernier"].to_numpy(float), moy)
    inclut = np.zeros(len(d), bool)
    if partiel is not None and len(partiel):
        part = d["dispositif_id"].map(partiel).to_numpy(float)
        for i, (s, q) in enumerate(zip(d["serie"], part)):
            if not np.isnan(q) and not np.isnan(moy[i]) and q > moy[i] and len(s) >= 2:
                base[i], inclut[i] = (s[-2] + s[-1] + q) / 3.0, True
    d["ancre"], d["base_inclut_partiel"] = base, inclut
    return d


def prevoir_moyenne_propre(panel: pd.DataFrame, base_year: int, production: bool = False) -> pd.DataFrame:
    """Référence naïve : montant = moyenne des 3 dernières années complètes du dispositif (au moins 2, sinon le
    dernier montant sert de repli, non testé). En production, base de niveau avec le partiel de l'année en cours."""
    d = avec_moy(baselines.historique(panel, base_year))
    d = base_niveau(d, partiel_en_cours(panel, base_year) if production else None)
    d["central"] = d["ancre"]
    return d


def ancrer(d: pd.DataFrame, xp: pd.DataFrame, g, nom: str, amortissement: float,
           partiel: pd.Series | None = None) -> pd.DataFrame:
    """Applique la croissance prévue `g` de la 1re année : relative au niveau propre (formulations « propre ») ou
    au dernier montant (« pool »). Sans moyenne propre (< 2 ans), repli sur le dernier montant, croissance nulle.
    Candidats `*_relatif` : g est recentrée sur sa médiane parmi les dispositifs de l'origine (la composante commune
    n'est pas estimée par le ML : elle vaut 0 au central, HF-60)."""
    d = avec_moy(d)
    g = np.asarray(g, float)
    if models.formulation(nom) == "propre":
        d = base_niveau(d, partiel)
        moy = d["moy_propre"].to_numpy(float)
        g = np.where(np.isnan(moy), 0.0, g)
        if models.est_relatif(nom) and (~np.isnan(moy)).any():
            g = np.where(np.isnan(moy), 0.0, g - np.median(g[~np.isnan(moy)]))
    d["central"] = models.montant_prevu(d["ancre"].to_numpy(), g, 1, amortissement)
    return d


def _prevoir_ml(nom: str, reglages: dict, production: bool = False):
    par = reglages["modeles_dispositifs"]
    form = models.formulation(nom)

    def prevoir(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
        d = baselines.historique(panel, base_year)
        X, y = features.paires(panel, base_year, par["borne_croissance_log"], form)
        m = models.creer(nom, reglages).fit(X, y)
        xp = features.a_predire(panel, base_year).reindex(d["dispositif_id"])
        return ancrer(d, xp, m.predict(xp), nom, reglages["amortissement"],
                      partiel_en_cours(panel, base_year) if production else None)
    return prevoir


def _prevoir_grille(poids: dict, a: float):
    return lambda panel, by: avec_moy(grid.prevoir_h1(panel, by, poids, a))


def _prevoir_empilement(prevoirs: dict, poids: dict, base_ref: int | None):
    """Moyenne pondérée des prévisions. Les poids ne valent qu'à l'année de base `base_ref` (celle de l'origine) ;
    les appels internes pour la fourchette (années de base antérieures) utilisent des poids égaux."""
    def prevoir(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
        w = poids if (base_ref is None or base_year == base_ref) else {n: 1.0 for n in prevoirs}
        sorties = {n: f(panel, base_year).set_index("dispositif_id")["central"] for n, f in prevoirs.items()}
        d = avec_moy(baselines.historique(panel, base_year))
        c = pd.DataFrame(sorties).reindex(d["dispositif_id"])
        ww = np.array([w[n] for n in c.columns], float)
        x = c.to_numpy(float)
        ok = ~np.isnan(x)
        den = ok @ ww
        with np.errstate(invalid="ignore", divide="ignore"):
            d["central"] = np.where(den > 0, np.where(ok, x, 0.0) @ ww / den, np.nan)
        return d
    return prevoir


def prevoirs_base(par: dict, grille: dict, production: bool = False) -> dict:
    """Les prévisions à un an de tous les candidats de base (hors empilement)."""
    return {"persistance": _enrichi(baselines.persistance), "croissance_moyenne": _enrichi(baselines.croissance_moyenne),
            "moyenne_propre": lambda panel, by: prevoir_moyenne_propre(panel, by, production),
            "grille_A_causale": _prevoir_grille(grille["poids"], grille["a"]),
            **{n: _prevoir_ml(n, par, production) for n in ML}}


def poids_inverse_mase(mases: dict[str, list[float]]) -> dict[str, float]:
    """Poids ∝ 1 / MASE moyen sur les origines données ; égaux s'il n'y a aucune mesure exploitable."""
    inv = {}
    for n, v in mases.items():
        v = [x for x in v if x is not None and not math.isnan(x) and x > 0]
        inv[n] = 1.0 / float(np.mean(v)) if v else float("nan")
    ok = {n: w for n, w in inv.items() if not math.isnan(w)}
    if not ok:
        return {n: 1.0 / len(mases) for n in mases}
    t = sum(ok.values())
    return {n: ok.get(n, 0.0) / t for n in mases}


# ---------------------------------------------------------------------------------------------------------------
# Mesure d'une origine (fourchette conforme à partir des erreurs internes à l'apprentissage)

def _mesurer(o: backtest.Origine, prevoir, reglages: dict) -> tuple[dict, pd.DataFrame]:
    d = prevoir(o.apprentissage, o.cible - 1)
    d = d[d["teste"]].copy()
    d["reel"] = d["dispositif_id"].map(o.reel)
    d = d[d["reel"].notna() & (d["dernier"] > 0)]
    d["bas"] = d["haut"] = np.nan
    e = _erreurs_internes_log(o.apprentissage, prevoir)
    bas, haut = conformal.intervalle(e, reglages["modeles_dispositifs"]["alpha_conforme"], 1)
    if not math.isnan(bas):
        d["bas"] = d["central"] * math.exp(bas)
        d["haut"] = d["central"] * math.exp(haut)
    m = backtest.metriques(d, reglages["top_n"], None)
    m["biais"] = biais_agrege(d)
    return m, d


def biais_agrege(d: pd.DataFrame) -> float:
    """Σ prévu / Σ réel − 1 sur les dispositifs évalués (négatif : le modèle sous-estime le total)."""
    d = d[d["central"].notna() & d["reel"].notna()]
    return float(d["central"].sum() / d["reel"].sum() - 1.0) if len(d) and d["reel"].sum() > 0 else float("nan")


def _erreurs_internes_log(apprentissage: pd.DataFrame, prevoir) -> np.ndarray:
    """Résidus log des prévisions à un an faites à l'intérieur de l'apprentissage (années de base antérieures)."""
    annees = sorted(apprentissage["annee"].unique())
    out = []
    for y in annees[2:]:
        d = prevoir(apprentissage[apprentissage["annee"] < y], y - 1)
        d = d[d["teste"] & d["central"].notna()]
        reel = apprentissage[apprentissage["annee"] == y].set_index("dispositif_id")["montant"]
        j = pd.Index(d["dispositif_id"]).intersection(reel.index)
        c = d.set_index("dispositif_id")["central"]
        out.append(conformal.residu_log(reel[j], c[j]))
    return np.concatenate(out) if out else np.array([])


def _residus(d: pd.DataFrame) -> np.ndarray:
    d = d[d["central"].notna()]
    return conformal.residu_log(d["reel"], d["central"])


def evaluer(panel_builder, annees_cible=None, as_of_reference: date | None = None, reglages: dict | None = None) -> dict:
    """Tableau causal des candidats par origine et en moyenne, choix du modèle publié, paramètres pour `prevoir`."""
    par = reglages or load_reglages()
    md = par["modeles_dispositifs"]
    origs, ignorees = backtest.origins(panel_builder, annees_cible, as_of_reference, par)
    reglage_global = backtest.regler_grille(origs, par)
    actifs = [s for s in SIGNAUX if s not in reglage_global["signaux_inactifs"]]
    par_origine: dict[str, dict] = {n: {} for n in CANDIDATS}
    poids_par_origine, reglage_par_origine, residus = {}, {}, {n: [] for n in CANDIDATS}
    dernier_d = {}
    n_paires: dict[int, dict[str, int]] = {}
    for i, o in enumerate(origs):
        n_paires[o.cible] = {f: int(len(features.paires(o.apprentissage, o.cible - 1, None, f)[0])) for f in ("pool", "propre")}
        r = backtest.regler_grille(origs[:i], par) if i else {"poids": backtest.poids_depart_actifs(actifs, par),
                                                              "a": par["a_depart"]}
        reglage_par_origine[o.cible] = {"poids": r["poids"], "a": r["a"]}
        prevoirs = prevoirs_base(par, r)
        # poids d'empilement : seulement les origines antérieures à celle-ci
        w = poids_inverse_mase({n: [par_origine[n][c]["mase"] for c in par_origine[n]] for n in BASES})
        poids_par_origine[o.cible] = w
        prevoirs["empilement"] = _prevoir_empilement({n: prevoirs[n] for n in BASES}, w, o.cible - 1)
        for n in CANDIDATS:
            m, d = _mesurer(o, prevoirs[n], par)
            par_origine[n][o.cible] = m
            residus[n].extend(_residus(d))
            dernier_d[n] = d
    # A. comparaison équitable : un candidat n'est classé que sur les origines où il a été réellement entraîné
    cibles = [o.cible for o in origs]
    entraine = {n: {c: (n_paires[c][models.formulation(n)] >= md["min_paires"]) if n in ML else True for c in cibles}
                for n in CANDIDATS}
    entraine["empilement"] = {c: all(entraine[n][c] for n in ML) for c in cibles}
    communes = [c for c in cibles if all(entraine[n][c] for n in CANDIDATS)] or cibles
    candidats = {}
    for n in CANDIDATS:
        moy = backtest._moyennes(par_origine[n])
        bs = [m["biais"] for m in par_origine[n].values() if m.get("biais") is not None and not math.isnan(m["biais"])]
        moy["biais"] = float(np.mean(bs)) if bs else None
        sous = {c: par_origine[n][c] for c in communes}
        moy_c = backtest._moyennes(sous)
        bc = [m["biais"] for m in sous.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
        moy_c["biais"] = float(np.mean(bc)) if bc else None
        candidats[n] = {"famille": FAMILLE[n], "par_origine": par_origine[n], "moyenne": moy,
                        "moyenne_communes": moy_c, "entraine_par_origine": entraine[n]}
    for n in CANDIDATS:
        if FAMILLE[n] != "reference":
            candidats[n]["bat_reference"], candidats[n]["bat_reference_detail"] = backtest._bat(
                candidats[n]["moyenne_communes"], {k: candidats[k]["moyenne_communes"] for k in REFERENCES})
    metrique = md["metrique_selection"]
    p_today = panel_builder(as_of_reference or date.today())
    coherence = _coherence(p_today, par) if origs else {}
    for n, c in candidats.items():
        candidats[n]["coherence"] = coherence.get(n)
    coherents = {n for n, c in coherence.items() if c["coherent"]}
    mases = {n: [par_origine[n][c]["mase"] for c in par_origine[n]] for n in BASES}
    poids_emp = poids_inverse_mase(mases)
    reglage_final = {"poids": reglage_global["poids"], "a": reglage_global["a"]}
    # B. contrôle hors échantillon : plancher certain de 2026 (montant partiel déjà observé)
    plancher = plancher_2026(p_today, par, reglage_final, poids_emp) if origs else {}
    exclus = exclusions_plancher(plancher, FAMILLE, md["plancher"]["marge_violation"]) if plancher else {}
    for n in md.get("non_publiables") or []:         # candidats écartés par décision de configuration (HF-60)
        exclus.setdefault(n, "non publiable (réglage `non_publiables` de forecast.yaml)")
    for n in CANDIDATS:
        candidats[n]["plancher_2026"] = plancher.get(n)
        candidats[n]["exclu"] = exclus.get(n)
    # C. choix parmi les candidats restants
    if origs:
        restants = {n: {"famille": c["famille"], "metriques": {metrique: c["moyenne_communes"][metrique]}}
                    for n, c in candidats.items() if n not in exclus}
        choix = selection.choisir(restants, metrique, list(md["simplicite"]), coherents=coherents)
        if exclus:
            choix["raison"] += " ; exclus au contrôle du plancher 2026 : " + " ; ".join(f"{n} ({r})" for n, r in exclus.items())
    else:
        choix = {"retenu": "persistance", "metrique": metrique, "valeur": None, "reference": "persistance",
                 "valeur_reference": None, "bat_reference": False, "classement": [],
                 "raison": "aucune origine de test exploitable : la référence naïve (persistance) est publiée"}
    choix["origines_communes"] = communes
    choix["exclus"] = exclus
    retenu = choix["retenu"]
    choix["residus"] = [float(x) for x in residus[retenu] if math.isfinite(x)]
    choix["reglage_grille"] = reglage_final
    choix["poids_empilement"] = poids_emp
    choix["alpha"] = md["alpha_conforme"]
    return {"schema": 1, "cibles": [o.cible for o in origs], "ignorees": ignorees, "candidats": candidats,
            "choix": choix, "origines_communes": communes, "horizon_teste": f"{HORIZON_TESTE} an",
            "metrique_decision": f"{metrique.upper()} sur les origines communes (candidats entraînés sur >= "
                                 f"{md['min_paires']} paires)", "poids_empilement_par_origine": poids_par_origine,
            "reglage_grille_par_origine": reglage_par_origine,
            "importances": _importances(origs, par) if origs else {},
            "effectifs": {o.cible: {"paires_apprentissage": int(len(features.paires(o.apprentissage, o.cible - 1, None, "propre")[0])),
                                    "paires_pool": int(len(features.paires(o.apprentissage, o.cible - 1)[0])),
                                    "evalues": candidats["persistance"]["par_origine"][o.cible]["n"]} for o in origs},
            "notes": ["Apprentissage poolé : à l'origine T, toutes les paires (t, t+1) complètes avec t+1 <= T-1. Formulation "
                      "relative au niveau propre (ridge_contraint, gbm) : une paire exige 2 années complètes au moment t "
                      "(moyenne propre) ; origine 2024 : aucune paire, ces modèles y valent la moyenne propre. "
                      "Variantes *_pool : ancienne formulation (niveau absolu du montant), une paire d'années à 2024.",
                      "Fourchette : quantile conforme des erreurs relatives des prévisions à un an faites dans "
                      "l'apprentissage (aucune à l'origine 2024 : pas assez d'erreurs).",
                      "Empilement : moyenne des huit autres candidats, poids = inverse du MASE moyen des origines "
                      "précédentes (poids égaux à la première origine)."]}


def plancher_2026(panel: pd.DataFrame, par: dict, reglage_grille: dict, poids_empilement: dict) -> dict:
    """Contrôle hors échantillon : chaque candidat, entraîné sur les années complètes (<= 2025), prévoit l'année en cours
    (2026) ; on le compare au montant PARTIEL déjà observé de cette année, qui est un plancher certain du réel (les octrois
    publiés ne disparaissent pas). Le partiel n'est jamais une variable : il ne sert qu'à évaluer.

    Renvoie par candidat `violation` (part des dispositifs testés à partiel > 0 dont le prévu est < partiel),
    `ecart_median` (médiane de prévu / partiel − 1) et `n`."""
    by = int(panel.loc[panel["complete"].astype(bool), "annee"].max())
    partiel = panel[(panel["annee"] == by + 1) & ~panel["complete"].astype(bool)].set_index("dispositif_id")["montant"]
    pv = prevoirs_base(par, reglage_grille)
    pv["empilement"] = _prevoir_empilement(dict(pv), poids_empilement, None)
    out = {}
    for n in CANDIDATS:
        d = pv[n](panel, by)
        d = d[d["teste"] & d["central"].notna()]
        part = d["dispositif_id"].map(partiel)
        m = (part > 0).to_numpy()
        if not m.any():
            out[n] = {"violation": None, "ecart_median": None, "n": 0}
            continue
        c, q = d["central"].to_numpy(float)[m], part.to_numpy(float)[m]
        out[n] = {"violation": float(np.mean(c < q)), "ecart_median": float(np.median(c / q - 1.0)), "n": int(m.sum())}
    return out


def exclusions_plancher(plancher: dict, familles: dict, marge: float) -> dict[str, str]:
    """Candidats (hors références) dont la part de violations du plancher dépasse celle de `moyenne_propre` de plus de
    `marge` : exclus de la publication, avec la raison écrite."""
    ref = (plancher.get("moyenne_propre") or {}).get("violation")
    if ref is None:
        return {}
    out = {}
    for n, v in plancher.items():
        if familles.get(n) == "reference" or v.get("violation") is None:
            continue
        if v["violation"] > ref + marge:
            out[n] = (f"violation du plancher 2026 {100 * v['violation']:.0f} % contre {100 * ref:.0f} % pour moyenne_propre "
                      f"(écart > {100 * marge:.0f} points)")
    return out


def _coherence(panel: pd.DataFrame, par: dict) -> dict:
    """Cohérence de signe des effets des signaux (« plus haut = plus favorable ») sur l'ajustement final.

    Références et grille (poids >= 0) : cohérentes par construction ; gbm : monotone croissant en s_budget et s_tendance,
    seuls signaux dont la monotonie est imposée (les autres sont libres) ; ridge contraint (deux formulations) : aucun
    coefficient standardisé de signal < 0 sur l'ajustement final (toutes les paires de la dernière année de base) ;
    empilement : cohérent si tous ses composants le sont."""
    by = int(panel.loc[panel["complete"].astype(bool), "annee"].max())
    borne = par["modeles_dispositifs"]["borne_croissance_log"]
    out = {n: {"coherent": True, "raison": "par construction (référence ou poids positifs)"} for n in
           ("persistance", "croissance_moyenne", "moyenne_propre", "grille_A_causale")}
    for n in ("gbm", "gbm_pool", "gbm_relatif"):
        out[n] = {"coherent": True, "raison": "contrainte monotone croissante imposée sur s_budget et s_tendance"}
    for n in ("ridge_contraint", "ridge_contraint_pool", "ridge_contraint_relatif"):
        X, y = features.paires(panel, by, borne, models.formulation(n))
        c = models.creer(n, par).fit(X, y).coefficients_standardises
        sig = {s: float(c[s]) for s in SIGNAUX if s in c.index}
        neg = {s: v for s, v in sig.items() if v < -1e-9}
        out[n] = {"coherent": not neg, "coefficients_signaux": sig,
                  "raison": "aucun coefficient de signal négatif" if not neg else
                  "coefficient(s) de signal négatif(s) : " + ", ".join(f"{s} {v:+.3f}" for s, v in neg.items())}
    ok = all(out[n]["coherent"] for n in BASES)
    out["empilement"] = {"coherent": ok, "raison": "tous les composants sont cohérents" if ok else
                         "un composant au moins est incohérent : " + ", ".join(n for n in BASES if not out[n]["coherent"])}
    return out


def _importances(origs: list[backtest.Origine], par: dict) -> dict:
    """Importance par permutation hors échantillon à la dernière origine, pour chaque modèle à variables."""
    o = origs[-1]
    by = o.cible - 1
    borne = par["modeles_dispositifs"]["borne_croissance_log"]
    xp = features.a_predire(o.apprentissage, by)
    d = avec_moy(baselines.historique(o.apprentissage, by))
    d = d[d["teste"]]
    d = d[d["dispositif_id"].map(o.reel).notna().to_numpy()]
    reel = d["dispositif_id"].map(o.reel)
    X = xp.reindex(d["dispositif_id"])
    out = {"origine": o.cible, "n": int(len(d)), "modeles": {}}
    for nom in ML:
        form = models.formulation(nom)
        Xa, ya = features.paires(o.apprentissage, by, borne, form)
        if not len(ya):
            out["modeles"][nom] = []
            continue
        ancre = d["moy_propre"] if form == "propre" else d["dernier"]
        y = features.cible(reel.to_numpy(), ancre.to_numpy(), borne)
        m = models.creer(nom, par).fit(Xa, ya)
        out["modeles"][nom] = explain_reg.importance_permutation(m, X, y).to_dict("records")
    return out


# ---------------------------------------------------------------------------------------------------------------
# Prévision 2027-2029

def _prevoir_choisi(nom: str, panel: pd.DataFrame, base_year: int, choix: dict, par: dict) -> pd.DataFrame:
    pv = prevoirs_base(par, choix.get("reglage_grille") or {"poids": par["poids_depart"], "a": par["a_depart"]},
                       production=True)
    if nom == "empilement":
        return _prevoir_empilement(pv, choix["poids_empilement"], None)(panel, base_year)
    if nom in pv:
        return pv[nom](panel, base_year)
    raise ValueError(f"modèle inconnu : {nom}")


def _variables_principales(nom: str, panel: pd.DataFrame, base_year: int, choix: dict, par: dict, ids) -> dict:
    """Trois variables principales par dispositif (modèles à variables ; dans l'empilement, le modèle à variables de
    plus fort poids)."""
    if nom == "empilement":
        w = choix["poids_empilement"]
        nom = max(ML, key=lambda n: w.get(n, 0.0))
    if nom not in ML:
        return {}
    X, y = features.paires(panel, base_year, par["modeles_dispositifs"]["borne_croissance_log"], models.formulation(nom))
    if not len(y):
        return {}
    m = models.creer(nom, par).fit(X, y)
    xp = features.a_predire(panel, base_year).reindex(ids)
    return dict(zip(ids, explain_reg.top_variables(m, xp)))


COLONNES_PREVISION = ["dispositif_id", "horizon", "modele", "montant_central", "montant_bas", "montant_haut", "croissance",
                      "croissance_reference", "tendance", "teste", "top_variables", "version_collecte", "moyenne_propre",
                      "montant_partiel_annee_en_cours", "alerte_annee_en_cours", "confiance", "base_niveau",
                      "base_inclut_partiel_2026", "horizon_valide"]
HORIZON_TESTE = 1      # années : seules les prévisions à 1 an sont mesurées par le test glissant (HF-60)


def texte_alerte(annee_en_cours: int, horizon: int, central: float, partiel: float) -> str:
    """Mention ajoutée à une prévision en alerte (HF-27)."""
    return (f"Alerte : le montant prévu pour {horizon} ({central / 1e6:,.1f} M€) est inférieur à la moitié du montant déjà "
            f"observé en {annee_en_cours}, année en cours et incomplète ({partiel / 1e6:,.1f} M€) : confiance basse."
            ).replace(",", " ")


def prevoir(panel: pd.DataFrame, choix: dict, version_collecte: str | None = None, horizons=None,
            reglages: dict | None = None) -> pd.DataFrame:
    """Prévision par dispositif × horizon du modèle retenu (`choix` : clé « choix » du résultat d'`evaluer`).

    Colonnes : dispositif_id, horizon, modele, montant_central, montant_bas, montant_haut, croissance (montant central /
    dernier montant complet − 1), croissance_reference (montant central / `base_niveau` − 1, de CHAQUE horizon),
    tendance (libellé de `croissance_reference` selon `seuils_tendance`, donc cohérent avec elle à tout horizon ;
    HF-71), `base_niveau` = niveau de référence du dispositif : le niveau propre `ancre` en formulation « propre »
    (moyenne propre, éventuellement avec le partiel de l'année en cours, HF-60), sinon la moyenne propre, à défaut le
    dernier montant. Puis : teste, top_variables, version_collecte, moyenne_propre, montant_partiel_annee_en_cours (information
    d'affichage : jamais une variable du modèle), alerte_annee_en_cours, confiance (« basse » si alerte ou non testé,
    sinon « moyenne »). Moins de 2 années complètes : teste=False, fourchette manquante."""
    par = reglages or load_reglages()
    horizons = list(horizons if horizons is not None else par["horizons"])
    by = int(panel.loc[panel["complete"].astype(bool), "annee"].max())
    nom = choix["retenu"]
    d = _prevoir_choisi(nom, panel, by, choix, par)
    top = _variables_principales(nom, panel, by, choix, par, list(d["dispositif_id"]))
    res = np.asarray(choix.get("residus", []), float)
    partiel = partiel_en_cours(panel, by)
    seuil = par["modeles_dispositifs"]["seuil_alerte_annee_en_cours"]
    lignes = []
    for _, r in d.iterrows():
        c1, ancre = r["central"], r["ancre"]
        propre = models.formulation(nom) == "propre" or nom == "moyenne_propre"
        moy = ancre if propre else (r["moy_propre"] if pd.notna(r["moy_propre"]) else r["dernier"])
        g = (math.log1p(c1) - math.log1p(ancre)) if pd.notna(c1) else float("nan")
        part = float(partiel.get(r["dispositif_id"], float("nan")))
        for an in horizons:
            h = an - by
            c = float(models.montant_prevu(ancre, g, h, par["amortissement"])) if pd.notna(g) else float("nan")
            bas = haut = float("nan")
            if r["teste"] and pd.notna(c):
                lo, hi = conformal.intervalle(res, choix.get("alpha", par["modeles_dispositifs"]["alpha_conforme"]), h)
                if not math.isnan(lo):
                    bas, haut = c * math.exp(lo), c * math.exp(hi)
            gr = c / moy - 1 if pd.notna(c) and moy > 0 else float("nan")
            alerte = bool(pd.notna(c) and pd.notna(part) and part > 0 and c < seuil * part)
            lignes.append({"dispositif_id": r["dispositif_id"], "horizon": an, "modele": nom, "montant_central": c,
                           "montant_bas": bas, "montant_haut": haut,
                           "croissance": c / r["dernier"] - 1 if pd.notna(c) and r["dernier"] > 0 else float("nan"),
                           "croissance_reference": gr,
                           "tendance": grid.tendance(gr, par["seuils_tendance"]), "teste": bool(r["teste"]),
                           "top_variables": top.get(r["dispositif_id"], []), "version_collecte": version_collecte,
                           "moyenne_propre": r["moy_propre"], "montant_partiel_annee_en_cours": part,
                           "alerte_annee_en_cours": alerte,
                           "confiance": "basse" if (alerte or not r["teste"]) else "moyenne",
                           "base_niveau": float(moy), "base_inclut_partiel_2026": bool(r["base_inclut_partiel"]),
                           "horizon_valide": bool(h <= HORIZON_TESTE)})
    return pd.DataFrame(lignes, columns=COLONNES_PREVISION)


# ---------------------------------------------------------------------------------------------------------------
# Commande

def tableau_decision(res: dict) -> str:
    f = lambda v, pct=False: "  n/d " if v is None or (isinstance(v, float) and math.isnan(v)) else (f"{100 * v:5.1f}%" if pct else f"{v:6.3f}")
    L = [f"Origines communes : {res['origines_communes']} ({res['metrique_decision']})", "",
         f"{'candidat':22}{'MASE comm.':>11}{'MdAPE':>8}{'biais':>8}{'viol. 2026':>11}{'écart méd.':>11}  exclu"]
    for n, c in res["candidats"].items():
        m, pl = c["moyenne_communes"], c.get("plancher_2026") or {}
        L.append(f"{n:22}{f(m['mase']):>11}{f(m['mdape'], True):>8}{f(m.get('biais'), True):>8}"
                 f"{f(pl.get('violation'), True):>11}{f(pl.get('ecart_median'), True):>11}  {c.get('exclu') or ''}")
    return "\n".join(L)


def tableau(res: dict) -> str:
    f = lambda v, pct=False: "  n/d " if v is None or (isinstance(v, float) and math.isnan(v)) else (f"{100 * v:5.1f}%" if pct else f"{v:6.3f}")
    L = [f"Cibles : {res['cibles']} ; paires d'apprentissage : "
         + "; ".join(f"{c} : {e['paires_apprentissage']} (propre), {e['paires_pool']} (pool)" for c, e in res["effectifs"].items()), "",
         f"{'candidat':22}{'origine':>8}{'n':>5}{'MdAPE':>8}{'MASE':>8}{'Spearman':>9}{'top10':>8}{'tendance':>9}{'couv.':>8}{'biais':>8}"]
    for nom, c in res["candidats"].items():
        for o, v in [*c["par_origine"].items(), ("moy.", c["moyenne"])]:
            L.append(f"{nom:22}{o:>8}{v['n']:>5}{f(v['mdape'], True):>8}{f(v['mase']):>8}{f(v['spearman']):>9}"
                     f"{f(v['precision_top'], True):>8}{f(v['exactitude_tendance'], True):>9}{f(v['couverture'], True):>8}"
                     f"{f(v.get('biais'), True):>8}")
    L += ["", tableau_decision(res)]
    ch = res["choix"]
    L += ["", f"Modèle retenu : {ch['retenu']} - {ch['raison']}"]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> Path:
    from frstrat import dispositifs, panel
    from frstrat.collecte import lecture
    from frstrat.config import PROCESSED
    ap = argparse.ArgumentParser(prog="python -m frstrat.forecast.dispositifs",
                                 description="Modèles de montants par dispositif : mesure, choix, prévision 2027-2029.")
    ap.add_argument("--out", default=None, help="dossier de sortie (data/fr/processed par défaut)")
    args = ap.parse_args(argv)
    sortie = Path(args.out) if args.out else PROCESSED
    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load("aides"), refs)
    refs = dispositifs.etendre(refs, aides)
    ctx, bud, regl = lecture.load("contexte"), lecture.load("budget"), panel.load_reglementation()
    cache = {}

    def builder(as_of):
        if as_of not in cache:
            cache[as_of] = panel.build(aides, ctx, bud, regl, refs, as_of)
        return cache[as_of]

    res = evaluer(builder)
    version = lecture.manifest().get("version") if hasattr(lecture, "manifest") else None
    res["version_collecte"] = version
    p_today = builder(date.today())
    prev = prevoir(p_today, res["choix"], version)
    sortie.mkdir(parents=True, exist_ok=True)
    out_pq = sortie / "forecast_dispositifs.parquet"
    prev.to_parquet(out_pq, index=False)
    backtest.ecrire(res, sortie / "modeles_dispositifs.json")
    print(tableau(res))
    print(f"\nÉcrit : {out_pq} et {sortie / 'modeles_dispositifs.json'}")
    return out_pq


if __name__ == "__main__":
    main()
