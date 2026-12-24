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

from frstrat.forecast import annee_en_cours, backtest, contexte_long, credits, nowcast, baselines, conformal, explain_reg, features, grid, load_reglages, models, selection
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


def _prevoir_nowcast(par: dict, a: pd.DataFrame, mj, production: bool = False, coupes: dict | None = None):
    """Variante nowcast (HF-86) : là où l'écart `ecart_nowcast` est calculable, prévision du ridge à signes cohérents qui lit
    le montant partiel de l'année en cours, relative à la moyenne propre (sans la règle « partiel plancher » de la base de
    niveau : le partiel est ici une variable) ; ailleurs, repli sur le ridge relatif de base. Colonne `nowcast` : lignes
    prévues par la variante."""
    base = _prevoir_ml(nowcast.BASE, par, production)
    borne = par["modeles_dispositifs"]["borne_croissance_log"]

    def prevoir(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
        d = base(panel, base_year)
        d["nowcast"] = False
        modele, xp, _ = nowcast.ajuster(panel, base_year, a, mj, par, coupes)
        if modele is None:
            return d
        xpi = xp.reindex(d["dispositif_id"])
        ok = (xpi[nowcast.COLONNE].notna() & xpi["moy_propre"].notna()).to_numpy()
        if ok.any():
            g = np.clip(modele.predict(xpi[ok]), -borne, borne)
            moy = xpi.loc[ok, "moy_propre"].to_numpy(float)
            d.loc[ok, "central"] = models.montant_prevu(moy, g, 1, par["amortissement"])
            d.loc[ok, "ancre"] = moy
            d.loc[ok, "base_inclut_partiel"] = False
            d.loc[ok, "nowcast"] = True
        return d
    return prevoir


def _prevoir_credits(par: dict, var: pd.Series, production: bool = False):
    """Variante crédits (HF-87) : là où la variation des CP du programme rattaché est connue, croissance prévue par le ridge à
    signes cohérents qui lit `var_credits` ; ailleurs, celle du ridge relatif de base. La croissance de tous les dispositifs est
    ensuite recentrée sur sa médiane (modèle relatif, HF-60) puis ancrée sur le niveau propre comme le modèle de base. Colonne
    `credits` : lignes prévues par la variante."""
    borne = par["modeles_dispositifs"]["borne_croissance_log"]

    def prevoir(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
        d = baselines.historique(panel, base_year)
        X, y = features.paires(panel, base_year, borne, "propre")
        base = models.creer(credits.BASE, par).fit(X, y)
        modele, xp, _ = credits.ajuster(panel, base_year, var, par)
        xpi = xp.reindex(d["dispositif_id"])
        g = np.asarray(base.predict(xpi), float)
        ok = np.zeros(len(g), bool)
        if modele is not None:
            ok = (xpi[credits.COLONNE].notna() & xpi["moy_propre"].notna()).to_numpy()
            if ok.any():
                g[ok] = np.clip(modele.predict(xpi[ok]), -borne, borne)
        d = ancrer(d, xpi, g, credits.BASE, par["amortissement"], partiel_en_cours(panel, base_year) if production else None)
        d["credits"] = ok
        return d
    return prevoir


def _prevoir_contexte(par: dict, table: pd.DataFrame, production: bool = False):
    """Variante contexte long (HF-97, expérience) : croissance prévue par le ridge à signes cohérents qui lit les séries économiques
    longues connues à l'origine (et leurs croisements avec la pente et l'écart au niveau propre) ; recentrée ensuite sur sa médiane
    (modèle relatif, HF-60) et ancrée sur le niveau propre comme le modèle de base. Sans séries (table absente) ou sans paires
    d'apprentissage, elle vaut le ridge relatif de base."""
    borne = par["modeles_dispositifs"]["borne_croissance_log"]

    def prevoir(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
        d = baselines.historique(panel, base_year)
        X, y = features.paires(panel, base_year, borne, "propre")
        base = models.creer(contexte_long.BASE, par).fit(X, y)
        modele, xp, _ = contexte_long.ajuster(panel, base_year, table, par)
        xpi = xp.reindex(d["dispositif_id"])
        g = np.asarray(base.predict(xpi), float)
        if modele is not None:
            ok = xpi["moy_propre"].notna().to_numpy()
            if ok.any():
                g[ok] = np.clip(modele.predict(xpi[ok]), -borne, borne)
        return ancrer(d, xpi, g, contexte_long.BASE, par["amortissement"], partiel_en_cours(panel, base_year) if production else None)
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
    md = reglages["modeles_dispositifs"]
    fpt, alpha = md.get("fourchette_par_taille"), md["alpha_conforme"]
    lo, hi, classes, repli = conformal.bornes_par_taille(e["residu"], e["dernier"], d["dernier"], fpt, alpha, 1)
    d["bas"] = d["central"] * np.exp(lo)
    d["haut"] = d["central"] * np.exp(hi)
    d["fourchette_classe"], d["fourchette_repli"] = classes, repli
    m = backtest.metriques(d, reglages["top_n"], None)
    m["biais"] = biais_agrege(d)
    if fpt and len(d):
        lo_u, hi_u = conformal.intervalle(e["residu"], alpha, 1)       # largeur unique : point de comparaison (HF-105)
        ok = d["bas"].notna() & d["haut"].notna()
        dans = (d["reel"] >= d["bas"]) & (d["reel"] <= d["haut"])
        dans_u = (d["reel"] >= d["central"] * np.exp(lo_u)) & (d["reel"] <= d["central"] * np.exp(hi_u))
        ok_u = d["central"].notna() & (not math.isnan(lo_u))
        m["couverture_largeur_unique"] = float(dans_u[ok_u].mean()) if ok_u.any() else float("nan")
        m["fourchette_classes"] = {str(k): {"n": int((ok & (d["fourchette_classe"] == k)).sum()),
                                            "couverts": int((dans & ok & (d["fourchette_classe"] == k)).sum()),
                                            "n_unique": int((ok_u & (d["fourchette_classe"] == k)).sum()),
                                            "couverts_unique": int((dans_u & ok_u & (d["fourchette_classe"] == k)).sum())}
                                   for k in range(len(fpt["seuils_eur"]) + 1)}
    return m, d


def biais_agrege(d: pd.DataFrame) -> float:
    """Σ prévu / Σ réel − 1 sur les dispositifs évalués (négatif : le modèle sous-estime le total)."""
    d = d[d["central"].notna() & d["reel"].notna()]
    return float(d["central"].sum() / d["reel"].sum() - 1.0) if len(d) and d["reel"].sum() > 0 else float("nan")


def _erreurs_internes_log(apprentissage: pd.DataFrame, prevoir) -> pd.DataFrame:
    """Résidus log des prévisions à un an faites à l'intérieur de l'apprentissage (années de base antérieures) :
    colonnes `residu` et `dernier` (montant de l'année de base de la prévision interne, pour la classe de taille HF-105 ;
    jamais le réel visé)."""
    annees = sorted(apprentissage["annee"].unique())
    out = [pd.DataFrame({"residu": pd.Series(dtype=float), "dernier": pd.Series(dtype=float)})]
    for y in annees[2:]:
        d = prevoir(apprentissage[apprentissage["annee"] < y], y - 1)
        d = d[d["teste"] & d["central"].notna()].set_index("dispositif_id")
        reel = apprentissage[apprentissage["annee"] == y].set_index("dispositif_id")["montant"]
        j = d.index.intersection(reel.index)
        out.append(pd.DataFrame({"residu": conformal.residu_log(reel[j], d["central"][j]),
                                 "dernier": d["dernier"][j].to_numpy(float)}))
    return pd.concat(out, ignore_index=True)


def _residus(d: pd.DataFrame) -> pd.DataFrame:
    """Résidus du test glissant et montant `dernier` connu à l'origine de chacun."""
    d = d[d["central"].notna()]
    return pd.DataFrame({"residu": conformal.residu_log(d["reel"], d["central"]), "dernier": d["dernier"].to_numpy(float)})


def _bloc_fourchette(fpt: dict, alpha: float, publie: str, candidat: dict, choix: dict, communes: list) -> dict:
    """Bilan de la fourchette par taille (HF-105) pour le modèle publié : quantiles de production à un an et couverture
    mesurée au test glissant, avec la largeur unique d'avant comme point de comparaison."""
    seuils = fpt["seuils_eur"]
    res, dern = np.asarray(choix["residus"], float), np.asarray(choix["residus_dernier"], float)
    cr = conformal.classe_taille(dern, seuils) if len(res) else np.zeros(0, int)
    par_o = candidat["par_origine"]

    def moyenne(cle):
        v = [par_o[c][cle] for c in communes if par_o[c].get(cle) is not None and not math.isnan(par_o[c][cle])]
        return float(np.mean(v)) if v else None

    def part(k, num, den, origines):
        t = [par_o[c]["fourchette_classes"][str(k)] for c in origines if "fourchette_classes" in par_o[c]]
        n = sum(x[den] for x in t)
        return (sum(x[num] for x in t) / n if n else None), n

    classes = []
    for k, lib in enumerate(conformal.libelles_classes(seuils)):
        borne = (list(seuils) + [None])[k]
        lo, hi, _, repli = conformal.bornes_par_taille(res, dern, [(borne - 1) if borne else seuils[-1]], fpt, alpha, 1)
        couv, n = part(k, "couverts", "n", communes)
        couv_u, n_u = part(k, "couverts_unique", "n_unique", communes)
        classes.append({"classe": lib, "n_residus": int((cr == k).sum()), "q_bas": float(lo[0]), "q_haut": float(hi[0]),
                        "repli": bool(repli[0]), "n_testes": n, "couverture": couv, "couverture_largeur_unique": couv_u,
                        "par_origine": {str(c): {"n": part(k, "couverts", "n", [c])[1], "couverture": part(k, "couverts", "n", [c])[0],
                                                 "couverture_largeur_unique": part(k, "couverts_unique", "n_unique", [c])[0]}
                                        for c in par_o}})
    lo_u, hi_u = conformal.intervalle(res, alpha, 1)
    return {"statut": "approuvé (HF-105)", "modele": publie, "seuils_eur": list(seuils),
            "min_erreurs_classe": int(fpt["min_erreurs_classe"]), "origines": list(communes), "classes": classes,
            "classes_en_repli": [c["classe"] for c in classes if c["repli"]],
            "largeur_unique": {"n_residus": int(len(res)), "q_bas": lo_u, "q_haut": hi_u},
            "couverture": moyenne("couverture"), "couverture_largeur_unique": moyenne("couverture_largeur_unique"),
            "par_origine": {str(c): {"couverture": par_o[c].get("couverture"),
                                     "couverture_largeur_unique": par_o[c].get("couverture_largeur_unique")} for c in par_o}}


def evaluer(panel_builder, annees_cible=None, as_of_reference: date | None = None, reglages: dict | None = None,
            aides: pd.DataFrame | None = None, nowcast_coupe: tuple[int, int] | None = None,
            credits_var: pd.Series | None = None, contexte_table: pd.DataFrame | None = None) -> dict:
    """Tableau causal des candidats par origine et en moyenne, choix du modèle publié, paramètres pour `prevoir`.

    `aides` (table des aides avec `dispositif_id`, `date_octroi`, `annee`, `source`, `montant_eur`) active l'expérience
    nowcast (HF-86) : la variante est mesurée au test glissant en SIMULANT l'année partielle (montants attribués jusqu'à la
    date de coupe, `nowcast_coupe` = (mois, jour), à défaut date de référence − retard de publication prudent) ; elle
    ne remplace le modèle publié que si elle le bat, bat les références naïves sur le MASE et ne dégrade pas nettement la
    couverture (`experience_nowcast` consigne le résultat dans tous les cas)."""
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
            residus[n].append(_residus(d))
            dernier_d[n] = d
    # A. comparaison équitable : un candidat n'est classé que sur les origines où il a été réellement entraîné
    cibles = [o.cible for o in origs]
    entraine = {n: {c: (n_paires[c][models.formulation(n)] >= md["min_paires"]) if n in ML else True for c in cibles}
                for n in CANDIDATS}
    entraine["empilement"] = {c: all(entraine[n][c] for n in ML) for c in cibles}
    communes = [c for c in cibles if all(entraine[n][c] for n in CANDIDATS)] or cibles
    # HF-93 (approuvée) : origines calculées et affichées mais retirées de la moyenne de la règle D3 (réglage de configuration)
    demandees = {int(c) for c in md.get("origines_exclues_choix") or []}
    exclues_choix = [c for c in communes if c in demandees]
    if exclues_choix and len(exclues_choix) < len(communes):
        communes = [c for c in communes if c not in demandees]
    else:
        exclues_choix = []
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
    experience = None
    if aides is not None and par.get("nowcast") and origs:
        experience, candidats[nowcast.VARIANTE], residus[nowcast.VARIANTE] = _experience_nowcast(
            origs, par, aides, as_of_reference, nowcast_coupe, communes, p_today, candidats, metrique)
        if candidats[nowcast.VARIANTE].get("exclu"):
            exclus[nowcast.VARIANTE] = candidats[nowcast.VARIANTE]["exclu"]
    experience_cr = None
    if credits_var is not None and par.get("credits") and origs:
        experience_cr, candidats[credits.VARIANTE], residus[credits.VARIANTE] = _experience_credits(
            origs, par, credits_var, communes, p_today, candidats, metrique)
        if candidats[credits.VARIANTE].get("exclu"):
            exclus[credits.VARIANTE] = candidats[credits.VARIANTE]["exclu"]
    experience_cx = None
    if contexte_table is not None and len(contexte_table) and par.get("contexte_long") and origs:
        experience_cx, candidats[contexte_long.VARIANTE], residus[contexte_long.VARIANTE] = _experience_contexte(
            origs, par, contexte_table, communes, p_today, candidats, metrique)
        if candidats[contexte_long.VARIANTE].get("exclu"):
            exclus[contexte_long.VARIANTE] = candidats[contexte_long.VARIANTE]["exclu"]
    # C. choix parmi les candidats restants
    if origs:
        restants = {n: {"famille": c["famille"], "metriques": {metrique: c["moyenne_communes"][metrique]}}
                    for n, c in candidats.items() if n not in exclus and n not in (nowcast.VARIANTE, credits.VARIANTE, contexte_long.VARIANTE)}
        choix = selection.choisir(restants, metrique, list(md["simplicite"]), coherents=coherents)
        if exclus:
            choix["raison"] += " ; exclus au contrôle du plancher 2026 : " + " ; ".join(f"{n} ({r})" for n, r in exclus.items())
    else:
        choix = {"retenu": "persistance", "metrique": metrique, "valeur": None, "reference": "persistance",
                 "valeur_reference": None, "bat_reference": False, "classement": [],
                 "raison": "aucune origine de test exploitable : la référence naïve (persistance) est publiée"}
    choix["origines_communes"] = communes
    choix["origines_exclues_choix"] = exclues_choix
    if exclues_choix:
        choix["raison"] += (" ; origine(s) " + ", ".join(str(c) for c in exclues_choix) +
                            " exclue(s) du choix du modèle (rupture de série, HF-93), calculée(s) et affichée(s) par ailleurs")
    choix["exclus"] = exclus
    if experience is not None:
        choix = _decider_nowcast(choix, experience, candidats, metrique, nowcast.VARIANTE in exclus)
    if experience_cr is not None:
        choix = _decider_variante(choix, experience_cr, candidats, metrique, credits.VARIANTE in exclus, credits.VARIANTE,
                                  par["credits"]["tolerance_couverture"],
                                  "Modèle à crédits : il lit la variation des crédits du programme budgétaire rattaché.")
    if experience_cx is not None:
        choix = _decider_variante(choix, experience_cx, candidats, metrique, contexte_long.VARIANTE in exclus, contexte_long.VARIANTE,
                                  par["contexte_long"]["tolerance_couverture"],
                                  "Modèle à contexte long : il lit des séries économiques longues connues à l'origine (expérience).")
    retenu = choix["retenu"]
    r = pd.concat(residus[retenu], ignore_index=True) if residus[retenu] else pd.DataFrame({"residu": [], "dernier": []})
    r = r[np.isfinite(r["residu"].astype(float))]
    choix["residus"] = [float(x) for x in r["residu"]]
    choix["residus_dernier"] = [float(x) for x in r["dernier"]]       # classe de taille de chaque résidu (HF-105)
    choix["reglage_grille"] = reglage_final
    choix["poids_empilement"] = poids_emp
    choix["alpha"] = md["alpha_conforme"]
    sortie_nowcast = {"experience_nowcast": experience} if experience is not None else {}
    if md.get("fourchette_par_taille") and origs:
        sortie_nowcast["fourchette_par_taille"] = _bloc_fourchette(md["fourchette_par_taille"], md["alpha_conforme"], retenu,
                                                                   candidats[retenu], choix, communes)
    if experience_cr is not None:
        sortie_nowcast["experience_credits"] = experience_cr
    if experience_cx is not None:
        sortie_nowcast["experience_contexte"] = experience_cx
    txt_exclues = (f" ; origine(s) {', '.join(str(c) for c in exclues_choix)} exclue(s) du choix (HF-93)" if exclues_choix else "")
    return {**sortie_nowcast, "schema": 1, "cibles": [o.cible for o in origs], "ignorees": ignorees, "candidats": candidats,
            "choix": choix, "origines_communes": communes, "origines_exclues_choix": exclues_choix,
            "motif_origines_exclues_choix": str(md.get("motif_origines_exclues_choix") or "") if exclues_choix else "",
            "horizon_teste": f"{HORIZON_TESTE} an",
            "metrique_decision": f"{metrique.upper()} sur les origines communes (candidats entraînés sur >= "
                                 f"{md['min_paires']} paires){txt_exclues}", "poids_empilement_par_origine": poids_par_origine,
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
                      "l'apprentissage (aucune à l'origine 2024 : pas assez d'erreurs)"
                      + (", calculé par classe de taille du dernier montant connu (HF-105, approuvée)."
                         if md.get("fourchette_par_taille") else "."),
                      "Empilement : moyenne des huit autres candidats, poids = inverse du MASE moyen des origines "
                      "précédentes (poids égaux à la première origine)."]}


def _entree_plancher(d: pd.DataFrame, partiel: pd.Series) -> dict:
    d = d[d["teste"] & d["central"].notna()]
    part = d["dispositif_id"].map(partiel)
    m = (part > 0).to_numpy()
    if not m.any():
        return {"violation": None, "ecart_median": None, "n": 0}
    c, q = d["central"].to_numpy(float)[m], part.to_numpy(float)[m]
    return {"violation": float(np.mean(c < q)), "ecart_median": float(np.median(c / q - 1.0)), "n": int(m.sum())}


def _mesure_variante(origs, par: dict, a: pd.DataFrame, mj) -> tuple[dict, list, dict]:
    """Mesure de la variante sur chaque origine (partiel simulé à la coupe `mj`) : métriques, résidus, paires d'apprentissage."""
    prevoir_v = _prevoir_nowcast(par, a, mj)
    par_origine, res, n_paires = {}, [], {}
    for o in origs:
        m, d = _mesurer(o, prevoir_v, par)
        par_origine[o.cible] = m
        res.append(_residus(d))
        n_paires[o.cible] = nowcast.ajuster(o.apprentissage, o.cible - 1, a, mj, par)[2]
    return par_origine, res, n_paires


def _experience_nowcast(origs, par: dict, aides: pd.DataFrame, as_of_reference, nowcast_coupe, communes: list,
                        p_today: pd.DataFrame, candidats: dict, metrique: str):
    """Mesure de la variante nowcast : (bilan de l'expérience, entrée de candidat, résidus). La décision est prise après le
    choix du modèle publié (`_decider_nowcast`)."""
    from frstrat import panel as pn
    nw, md = par["nowcast"], par["modeles_dispositifs"]
    ref = as_of_reference or date.today()
    a = nowcast.preparer(aides, pn.load_reglages()["exclure_sources"])
    mj = nowcast_coupe or nowcast.coupe(ref, nw["retard_publication_jours"])
    par_origine, res, n_paires = _mesure_variante(origs, par, a, mj)
    bs = [m["biais"] for m in par_origine.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy = backtest._moyennes(par_origine)
    moy["biais"] = float(np.mean(bs)) if bs else None
    sous = {c: par_origine[c] for c in communes}
    moy_c = backtest._moyennes(sous)
    bc = [m["biais"] for m in sous.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy_c["biais"] = float(np.mean(bc)) if bc else None
    entree = {"famille": "modele", "par_origine": par_origine, "moyenne": moy, "moyenne_communes": moy_c,
              "entraine_par_origine": {c: n_paires[c] >= md["min_paires"] for c in par_origine},
              "paires_nowcast_par_origine": n_paires,
              "coherence": {"coherent": True, "raison": "signaux bornés >= 0 (ridge contraint) ; la variable `ecart_nowcast` est libre"}}
    entree["bat_reference"], entree["bat_reference_detail"] = backtest._bat(
        moy_c, {k: candidats[k]["moyenne_communes"] for k in REFERENCES})
    # contrôle du plancher de l'année en cours (le partiel est ici une variable : le contrôle vérifie sa bonne prise en compte)
    by = int(p_today.loc[p_today["complete"].astype(bool), "annee"].max())
    couv = annee_en_cours.couverture_sources(aides, by + 1, ref)
    coupes = {s: v["derniere_date"] for s, v in couv.items()}
    partiel = partiel_en_cours(p_today, by)
    entree["plancher_2026"] = _entree_plancher(_prevoir_nowcast(par, a, mj, coupes=coupes)(p_today, by), partiel)
    exclus = exclusions_plancher({**{n: candidats[n].get("plancher_2026") or {} for n in REFERENCES},
                                  nowcast.VARIANTE: entree["plancher_2026"]},
                                 {**FAMILLE, nowcast.VARIANTE: "modele"}, md["plancher"]["marge_violation"])
    entree["exclu"] = exclus.get(nowcast.VARIANTE)
    sens = []
    for r in nw.get("sensibilite_retards") or []:
        mjr = nowcast.coupe(ref, r)
        po_r, _, _ = _mesure_variante(origs, par, a, mjr)
        mr = backtest._moyennes({c: po_r[c] for c in communes})
        sens.append({"retard_jours": int(r), "jour_coupe": f"{mjr[0]:02d}-{mjr[1]:02d}", "mase": mr["mase"], "couverture": mr["couverture"]})
    retard = (ref - nowcast.date_coupe(ref.year, mj)).days if nowcast_coupe else nw["retard_publication_jours"]
    exp = {"statut": nw.get("statut", "proposé"), "variante": nowcast.VARIANTE, "base": nowcast.BASE,
           "retard_publication_jours": int(retard), "jour_coupe": f"{mj[0]:02d}-{mj[1]:02d}", "origines": list(communes),
           "n_origines": len(communes), "origines_testees": [o.cible for o in origs],
           "n_evalues": {str(c): par_origine[c]["n"] for c in communes},
           "paires_nowcast": {str(c): n for c, n in n_paires.items()},
           "mase_par_origine": {str(c): par_origine[c]["mase"] for c in par_origine},
           "mase_variante": moy_c["mase"], "couverture_variante": moy_c["couverture"],
           "mase_publie": None, "mase_reference": None, "reference": None, "couverture_publie": None,
           "plancher_2026": entree["plancher_2026"], "sensibilite_retard": sens, "publiee": False, "raison": "",
           "notes": [
               "Le test SIMULE l'année partielle : pour chaque origine T, montants de l'année T attribués jusqu'à la date de coupe "
               f"({mj[0]:02d}-{mj[1]:02d}) ; la saisonnalité de chaque source n'utilise que les années complètes antérieures à T.",
               "BIAIS : la date d'attribution n'est pas la date de publication. Les données réelles arrivent avec retard : le "
               f"test est optimiste. Retard de publication prudent retenu : {int(retard)} jours (réglage, non mesuré : une seule "
               "collecte datée, le retard réel de chaque source n'est pas estimable) ; sensibilité aux autres retards donnée.",
               "Ce que la mesure valide : l'estimation de l'année EN COURS à partir de son montant partiel (horizon 1). Les années "
               "suivantes (2027-2029) reprennent ce niveau sans croissance additionnelle : non mesurées.",
               "Une seule origine entraînée (2025) sert à la décision : l'origine 2024 n'a aucune paire d'apprentissage (la variante y "
               "vaut le modèle de base). Peu de recul : conclusion fragile."]}
    return exp, entree, res


def _decider_nowcast(choix: dict, exp: dict, candidats: dict, metrique: str, exclu: bool) -> dict:
    """Règle D3 appliquée à la variante nowcast (voir `_decider_variante`)."""
    return _decider_variante(choix, exp, candidats, metrique, exclu, nowcast.VARIANTE, load_reglages()["nowcast"]["tolerance_couverture"],
                             "Modèle de nowcast : il lit le montant partiel de l'année en cours.",
                             contexte_publiee=lambda e: f"année partielle simulée à la coupe {e['jour_coupe']} (retard de publication "
                                                        f"prudent de {e['retard_publication_jours']} jours)",
                             motif_exclu="exclue au contrôle du plancher de l'année en cours")


def _decider_variante(choix: dict, exp: dict, candidats: dict, metrique: str, exclu: bool, variante: str, tol: float,
                      phrase: str, contexte_publiee=None, motif_exclu: str = "exclue au contrôle du plancher") -> dict:
    """Règle D3 appliquée à une variante : elle remplace le modèle publié seulement si son MASE (origines communes) bat celui du
    modèle publié ET la meilleure référence naïve, et si la couverture de la fourchette ne baisse pas de plus de
    `tolerance_couverture` ; sinon le modèle publié est conservé. Le bilan est consigné dans `exp` dans tous les cas."""
    v = candidats[variante]["moyenne_communes"]
    pub = choix["retenu"]
    m_pub = (candidats[pub]["moyenne_communes"] or {}).get(metrique)
    cov_pub = (candidats[pub]["moyenne_communes"] or {}).get("couverture")
    m_ref, cov_v, m_v = choix.get("valeur_reference"), v.get("couverture"), v.get(metrique)
    exp.update({"modele_publie_avant": pub, "mase_publie": m_pub, "mase_reference": m_ref, "reference": choix.get("reference"),
                "couverture_publie": cov_pub})
    pas = []
    if exclu:
        pas.append(motif_exclu)
    if m_v is None or m_pub is None or not m_v < m_pub:
        pas.append(f"MASE {_f3(m_v)} non inférieur à celui du modèle publié {pub} ({_f3(m_pub)})")
    if m_v is None or m_ref is None or not m_v < m_ref:
        pas.append(f"MASE {_f3(m_v)} non inférieur à celui de la référence naïve {choix.get('reference')} ({_f3(m_ref)})")
    if cov_v is not None and cov_pub is not None and cov_v < cov_pub - tol:
        pas.append(f"couverture de la fourchette à 80 % dégradée ({100 * cov_v:.0f} % contre {100 * cov_pub:.0f} %)")
    if pas:
        exp["publiee"] = False
        exp["raison"] = (f"{variante} n'est pas publiée : " + " ; ".join(pas) + f". Le modèle publié ({pub}) est conservé "
                         f"(MASE {_f3(m_v)} pour la variante contre {_f3(m_pub)}, sur {exp['n_origines']} origine(s) comparable(s)).")
        return choix
    exp["publiee"] = True
    ctx = f" ; {contexte_publiee(exp)}" if contexte_publiee else ""
    exp["raison"] = (f"{variante} bat le modèle publié {pub} ({_f3(m_v)} contre {_f3(m_pub)}) et la référence "
                     f"{choix.get('reference')} ({_f3(m_ref)}) sur le MASE, sans dégrader la couverture ({cov_v if cov_v is None else round(100 * cov_v)} % "
                     f"contre {cov_pub if cov_pub is None else round(100 * cov_pub)} %) ; mesuré sur {exp['n_origines']} origine(s){ctx}.")
    nouveau = {**choix, "retenu": variante, "valeur": m_v, "bat_reference": True,
               "raison": exp["raison"] + " " + phrase, "modele_remplace": pub}
    petit = sorted(((n, (c["moyenne_communes"] or {}).get(metrique)) for n, c in candidats.items()
                    if (c["moyenne_communes"] or {}).get(metrique) is not None), key=lambda nv: nv[1])
    nouveau["classement"] = petit
    nouveau["residus"] = []
    return nouveau


def _experience_credits(origs, par: dict, var: pd.Series, communes: list, p_today: pd.DataFrame, candidats: dict, metrique: str):
    """Mesure de la variante crédits au test glissant : (bilan de l'expérience, entrée de candidat, résidus). La variable est
    celle du PLF de l'année cible, publié en octobre de l'année précédente : connue à l'origine."""
    cr, md = par["credits"], par["modeles_dispositifs"]
    prevoir_v = _prevoir_credits(par, var)
    par_origine, res, n_paires, n_lies = {}, [], {}, {}
    for o in origs:
        m, d = _mesurer(o, prevoir_v, par)
        par_origine[o.cible] = m
        res.append(_residus(d))
        n_paires[o.cible] = credits.ajuster(o.apprentissage, o.cible - 1, var, par)[2]
        xp = credits.ajuster(o.apprentissage, o.cible - 1, var, par)[1]
        n_lies[o.cible] = int(xp[credits.COLONNE].notna().sum())
    bs = [m["biais"] for m in par_origine.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy = backtest._moyennes(par_origine)
    moy["biais"] = float(np.mean(bs)) if bs else None
    sous = {c: par_origine[c] for c in communes}
    moy_c = backtest._moyennes(sous)
    bc = [m["biais"] for m in sous.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy_c["biais"] = float(np.mean(bc)) if bc else None
    entree = {"famille": "modele", "par_origine": par_origine, "moyenne": moy, "moyenne_communes": moy_c,
              "entraine_par_origine": {c: n_paires[c] >= md["min_paires"] for c in par_origine},
              "paires_credits_par_origine": n_paires,
              "coherence": {"coherent": True, "raison": "signaux bornés >= 0 (ridge contraint) ; la variable `var_credits` est libre"}}
    entree["bat_reference"], entree["bat_reference_detail"] = backtest._bat(
        moy_c, {k: candidats[k]["moyenne_communes"] for k in REFERENCES})
    by = int(p_today.loc[p_today["complete"].astype(bool), "annee"].max())
    d_now = _prevoir_credits(par, var, production=True)(p_today, by)
    partiel = partiel_en_cours(p_today, by)
    entree["plancher_2026"] = _entree_plancher(d_now, partiel)
    exclus = exclusions_plancher({**{n: candidats[n].get("plancher_2026") or {} for n in REFERENCES},
                                  credits.VARIANTE: entree["plancher_2026"]},
                                 {**FAMILLE, credits.VARIANTE: "modele"}, md["plancher"]["marge_violation"])
    entree["exclu"] = exclus.get(credits.VARIANTE)
    exp = {"statut": cr.get("statut", "proposé"), "variante": credits.VARIANTE, "base": credits.BASE,
           "origines": list(communes), "n_origines": len(communes), "origines_testees": [o.cible for o in origs],
           "n_evalues": {str(c): par_origine[c]["n"] for c in communes},
           "paires_credits": {str(c): n for c, n in n_paires.items()},
           "dispositifs_rattaches_par_origine": {str(c): n for c, n in n_lies.items()},
           "mase_par_origine": {str(c): par_origine[c]["mase"] for c in par_origine},
           "mase_variante": moy_c["mase"], "couverture_variante": moy_c["couverture"],
           "mase_publie": None, "mase_reference": None, "reference": None, "couverture_publie": None,
           "plancher_2026": entree["plancher_2026"], "publiee": False, "raison": "",
           "notes": [
               "Variable : variation des crédits de paiement du programme rattaché (LFI de l'année précédente -> PLF de l'année cible), "
               "connue à l'origine (PLF déposé en octobre de l'année précédente, HF-14), bornée à "
               f"[{cr['borne_basse']}, {cr['borne_haute']}]. Seuls les dispositifs rattachés dans config/fr/budget_programmes.yaml (rattachements HF-104 approuvés, HF-87 et HF-88 proposés) "
               "en bénéficient ; les autres gardent le ridge relatif de base.",
               "L'historique des variations mêle trois périmètres (crédits par programme, budget vert, subventions aux opérateurs) : "
               "on ne compare jamais deux périmètres dans une même variation, mais le coefficient appris les mélange.",
               "Le PLF 2027 n'entre pas dans cette variante (l'horizon 1 est l'année 2026) : il agit par le scénario « PLF 2027 » (HF-88).",
               "Peu de paires rattachées et peu d'origines entraînées : conclusion fragile."]}
    return exp, entree, res


def _libelle_serie(series: pd.DataFrame, serie_id: str) -> str:
    if "libelle" in series.columns and (series["serie_id"] == serie_id).any():
        return str(series.loc[series["serie_id"] == serie_id, "libelle"].iloc[0])
    return serie_id


def _experience_contexte(origs, par: dict, table: pd.DataFrame, communes: list, p_today: pd.DataFrame, candidats: dict, metrique: str):
    """Mesure de la variante contexte long au test glissant : (bilan de l'expérience, entrée de candidat, résidus). À l'origine T,
    seules les périodes publiées avant le 01/01/T sont lues (`contexte_long.disponible_a`)."""
    cx, md = par["contexte_long"], par["modeles_dispositifs"]
    prevoir_v = _prevoir_contexte(par, table)
    par_origine, res, n_paires, n_vars = {}, [], {}, {}
    for o in origs:
        m, d = _mesurer(o, prevoir_v, par)
        par_origine[o.cible] = m
        res.append(_residus(d))
        _, xp, n = contexte_long.ajuster(o.apprentissage, o.cible - 1, table, par)
        n_paires[o.cible] = n
        n_vars[o.cible] = {k: (None if pd.isna(xp[k].iloc[0]) else round(float(xp[k].iloc[0]), 4)) for k in cx["variables"]} if len(xp) else {}
    bs = [m["biais"] for m in par_origine.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy = backtest._moyennes(par_origine)
    moy["biais"] = float(np.mean(bs)) if bs else None
    sous = {c: par_origine[c] for c in communes}
    moy_c = backtest._moyennes(sous)
    bc = [m["biais"] for m in sous.values() if m.get("biais") is not None and not math.isnan(m["biais"])]
    moy_c["biais"] = float(np.mean(bc)) if bc else None
    entree = {"famille": "modele", "par_origine": par_origine, "moyenne": moy, "moyenne_communes": moy_c,
              "entraine_par_origine": {c: n_paires[c] >= md["min_paires"] for c in par_origine},
              "paires_contexte_par_origine": n_paires,
              "coherence": {"coherent": True, "raison": "signaux bornés >= 0 (ridge contraint) ; les variables de contexte sont libres"}}
    entree["bat_reference"], entree["bat_reference_detail"] = backtest._bat(
        moy_c, {k: candidats[k]["moyenne_communes"] for k in REFERENCES})
    by = int(p_today.loc[p_today["complete"].astype(bool), "annee"].max())
    d_now = _prevoir_contexte(par, table, production=True)(p_today, by)
    partiel = partiel_en_cours(p_today, by)
    entree["plancher_2026"] = _entree_plancher(d_now, partiel)
    exclus = exclusions_plancher({**{n: candidats[n].get("plancher_2026") or {} for n in REFERENCES},
                                  contexte_long.VARIANTE: entree["plancher_2026"]},
                                 {**FAMILLE, contexte_long.VARIANTE: "modele"}, md["plancher"]["marge_violation"])
    entree["exclu"] = exclus.get(contexte_long.VARIANTE)
    series = table[table["usage_modele"].astype(bool)].drop_duplicates("serie_id")
    exp = {"statut": cx.get("statut", "experience"), "variante": contexte_long.VARIANTE, "base": contexte_long.BASE,
           "origines": list(communes), "n_origines": len(communes), "origines_testees": [o.cible for o in origs],
           "n_evalues": {str(c): par_origine[c]["n"] for c in communes},
           "paires_contexte": {str(c): n for c, n in n_paires.items()},
           "variables": {k: _libelle_serie(series, v["serie"]) for k, v in cx["variables"].items()},
           "valeurs_par_origine": {str(c): v for c, v in n_vars.items()},
           "mase_par_origine": {str(c): par_origine[c]["mase"] for c in par_origine},
           "mase_variante": moy_c["mase"], "couverture_variante": moy_c["couverture"],
           "mase_publie": None, "mase_reference": None, "reference": None, "couverture_publie": None,
           "plancher_2026": entree["plancher_2026"], "publiee": False, "raison": "",
           "notes": [
               "Variables : séries économiques longues (subventions sur la production reçues par les sociétés non financières, subventions "
               "des administrations publiques, formation brute de capital fixe, production industrielle, climat des affaires, défaillances, "
               "subventions et crédits de R&D publics d'Eurostat), calculées à l'origine sur les seules périodes déjà publiées (délai prudent "
               "par série, un an au moins pour les séries annuelles).",
               "Une variable commune à tous les dispositifs est annulée par le recentrage du modèle relatif : elles entrent croisées avec la "
               "pente et l'écart au niveau propre du dispositif.",
               "Peu d'années distinctes de contexte (une valeur par origine d'apprentissage) pour un grand nombre de variables : conclusion fragile, "
               "expérience seulement."]}
    return exp, entree, res


def _f3(v) -> str:
    return "n/d" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.3f}"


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

def _prevoir_choisi(nom: str, panel: pd.DataFrame, base_year: int, choix: dict, par: dict, nw=None, cr=None, cx=None) -> pd.DataFrame:
    pv = prevoirs_base(par, choix.get("reglage_grille") or {"poids": par["poids_depart"], "a": par["a_depart"]},
                       production=True)
    if nom == nowcast.VARIANTE:
        if nw is None:
            raise ValueError("la variante nowcast exige les aides datées (paramètre `aides` de `prevoir`)")
        a, mj, coupes = nw
        return _prevoir_nowcast(par, a, mj, production=True, coupes=coupes)(panel, base_year)
    if nom == credits.VARIANTE:
        if cr is None:
            raise ValueError("la variante crédits exige les variations de crédits (paramètre `credits_var` de `prevoir`)")
        return _prevoir_credits(par, cr, production=True)(panel, base_year)
    if nom == contexte_long.VARIANTE:
        if cx is None:
            raise ValueError("la variante contexte long exige la table des séries longues (paramètre `contexte_table` de `prevoir`)")
        return _prevoir_contexte(par, cx, production=True)(panel, base_year)
    if nom == "empilement":
        return _prevoir_empilement(pv, choix["poids_empilement"], None)(panel, base_year)
    if nom in pv:
        return pv[nom](panel, base_year)
    raise ValueError(f"modèle inconnu : {nom}")


def _variables_principales(nom: str, panel: pd.DataFrame, base_year: int, choix: dict, par: dict, ids, nw=None, cr=None, cx=None) -> dict:
    """Trois variables principales par dispositif (modèles à variables ; dans l'empilement, le modèle à variables de
    plus fort poids ; variante nowcast : ses propres variables, `ecart_nowcast` comprise, là où elle prévoit, le ridge
    relatif de base ailleurs)."""
    if nom == nowcast.VARIANTE:
        out = _variables_principales(nowcast.BASE, panel, base_year, choix, par, ids)
        a, mj, coupes = nw
        modele, xp, _ = nowcast.ajuster(panel, base_year, a, mj, par, coupes)
        if modele is not None:
            xpi = xp.reindex(ids)
            ok = (xpi[nowcast.COLONNE].notna() & xpi["moy_propre"].notna()).to_numpy()
            if ok.any():
                out.update(dict(zip(np.asarray(ids)[ok], explain_reg.top_variables(modele, xpi[ok]))))
        return out
    if nom == credits.VARIANTE:
        out = _variables_principales(credits.BASE, panel, base_year, choix, par, ids)
        modele, xp, _ = credits.ajuster(panel, base_year, cr, par)
        if modele is not None:
            xpi = xp.reindex(ids)
            ok = xpi[credits.COLONNE].notna().to_numpy() & xpi["moy_propre"].notna().to_numpy()
            if ok.any():
                out.update(dict(zip(np.asarray(ids)[ok], explain_reg.top_variables(modele, xpi[ok]))))
        return out
    if nom == contexte_long.VARIANTE:
        out = _variables_principales(contexte_long.BASE, panel, base_year, choix, par, ids)
        modele, xp, _ = contexte_long.ajuster(panel, base_year, cx, par)
        if modele is not None:
            xpi = xp.reindex(ids)
            ok = xpi["moy_propre"].notna().to_numpy()
            if ok.any():
                out.update(dict(zip(np.asarray(ids)[ok], explain_reg.top_variables(modele, xpi[ok]))))
        return out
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


COLONNES_PREVISION = ["dispositif_id", "horizon", "modele", "montant_central", "montant_bas", "montant_haut", "fourchette_classe",
                      "fourchette_repli", "croissance",
                      "croissance_reference", "tendance", "teste", "top_variables", "version_collecte", "moyenne_propre",
                      "montant_partiel_annee_en_cours", "alerte_annee_en_cours", "confiance", "base_niveau",
                      "base_inclut_partiel_2026", "horizon_valide", "montant_central_annee_en_cours", "ratio_annee_en_cours",
                      "ratio_prevision_suivante", "depassement_annee_en_cours", "niveau_depassement",
                      "couverture_annee_en_cours", "date_derniere_donnee"]
HORIZON_TESTE = 1      # années : seules les prévisions à 1 an sont mesurées par le test glissant (HF-60)


def texte_alerte(annee_en_cours: int, horizon: int, central: float, partiel: float) -> str:
    """Mention ajoutée à une prévision en alerte (HF-27)."""
    return (f"Alerte : le montant prévu pour {horizon} ({central / 1e6:,.1f} M€) est inférieur à la moitié du montant déjà "
            f"observé en {annee_en_cours}, année en cours et incomplète ({partiel / 1e6:,.1f} M€) : confiance basse."
            ).replace(",", " ")


def prevoir(panel: pd.DataFrame, choix: dict, version_collecte: str | None = None, horizons=None,
            reglages: dict | None = None, couverture: dict | None = None, aides: pd.DataFrame | None = None,
            nowcast_coupe: tuple[int, int] | None = None, credits_var: pd.Series | None = None,
            contexte_table: pd.DataFrame | None = None) -> pd.DataFrame:
    """Prévision par dispositif × horizon du modèle retenu (`choix` : clé « choix » du résultat d'`evaluer`).

    Colonnes : dispositif_id, horizon, modele, montant_central, montant_bas, montant_haut, croissance (montant central /
    dernier montant complet − 1), croissance_reference (montant central / `base_niveau` − 1, de CHAQUE horizon),
    tendance (libellé de `croissance_reference` selon `seuils_tendance`, donc cohérent avec elle à tout horizon ;
    HF-71), `base_niveau` = niveau de référence du dispositif : le niveau propre `ancre` en formulation « propre »
    (moyenne propre, éventuellement avec le partiel de l'année en cours, HF-60), sinon la moyenne propre, à défaut le
    dernier montant. Puis : teste, top_variables, version_collecte, moyenne_propre, montant_partiel_annee_en_cours (information
    d'affichage : jamais une variable du modèle), alerte_annee_en_cours, confiance (« basse » si alerte ou non testé,
    sinon « moyenne »). Moins de 2 années complètes : teste=False, fourchette manquante.

    Signal de l'année en cours (HF-85) : `montant_central_annee_en_cours` (prévision publiée de l'année en cours, horizon 1),
    `ratio_annee_en_cours` (partiel / cette prévision), `ratio_prevision_suivante` (partiel / prévision de l'année suivante),
    `depassement_annee_en_cours` et `niveau_depassement` (« simple » ou « fort »), `couverture_annee_en_cours` et
    `date_derniere_donnee` de la source principale (`couverture` : sortie d'`annee_en_cours.couverture_sources` ;
    sans elle, aucun signal)."""
    par = reglages or load_reglages()
    horizons = list(horizons if horizons is not None else par["horizons"])
    by = int(panel.loc[panel["complete"].astype(bool), "annee"].max())
    nom = choix["retenu"]
    nw = None
    if nom == nowcast.VARIANTE and aides is not None:
        from frstrat import panel as pn
        nwp = par["nowcast"]
        mj = nowcast_coupe or nowcast.coupe(date.today(), nwp["retard_publication_jours"])
        coupes = {s: v.get("derniere_date") for s, v in (couverture or {}).items()}
        nw = (nowcast.preparer(aides, pn.load_reglages()["exclure_sources"]), mj, coupes)
    d = _prevoir_choisi(nom, panel, by, choix, par, nw, credits_var, contexte_table)
    top = _variables_principales(nom, panel, by, choix, par, list(d["dispositif_id"]), nw, credits_var, contexte_table)
    res = np.asarray(choix.get("residus", []), float)
    md = par["modeles_dispositifs"]
    libelles = conformal.libelles_classes(md["fourchette_par_taille"]["seuils_eur"]) if md.get("fourchette_par_taille") else []
    partiel = partiel_en_cours(panel, by)
    seuil = par["modeles_dispositifs"]["seuil_alerte_annee_en_cours"]
    sources = panel.drop_duplicates("dispositif_id").set_index("dispositif_id")["source_principale"].to_dict()
    lignes = []
    for _, r in d.iterrows():
        c1, ancre = r["central"], r["ancre"]
        propre = models.formulation(nom) == "propre" or nom == "moyenne_propre"
        moy = ancre if propre else (r["moy_propre"] if pd.notna(r["moy_propre"]) else r["dernier"])
        g = (math.log1p(c1) - math.log1p(ancre)) if pd.notna(c1) else float("nan")
        part = float(partiel.get(r["dispositif_id"], float("nan")))
        cov = (couverture or {}).get(sources.get(r["dispositif_id"])) or {}
        plat = bool(r["nowcast"]) if "nowcast" in r.index else False      # variante : niveau de l'année en cours maintenu
        c_cur, c_suiv = (float(c1 if plat else models.montant_prevu(ancre, g, k, par["amortissement"]))
                         if pd.notna(g) else float("nan") for k in (1, 2))
        sg = annee_en_cours.signal(part, c_cur, c_suiv, cov.get("couverture"), par["annee_en_cours"])
        dd = cov.get("derniere_date")
        for an in horizons:
            h = an - by
            c = float(c1 if plat else models.montant_prevu(ancre, g, h, par["amortissement"])) if pd.notna(g) else float("nan")
            bas = haut = float("nan")
            classe, repli = None, False
            if r["teste"] and pd.notna(c):
                lo, hi, k, rp = conformal.bornes_par_taille(res, choix.get("residus_dernier"), r["dernier"],
                                                            md.get("fourchette_par_taille"),
                                                            choix.get("alpha", md["alpha_conforme"]), h)
                if not math.isnan(lo[0]):
                    bas, haut = c * math.exp(lo[0]), c * math.exp(hi[0])
                    classe, repli = (libelles[k[0]] if k[0] >= 0 else None), bool(rp[0])
            gr = c / moy - 1 if pd.notna(c) and moy > 0 else float("nan")
            alerte = bool(pd.notna(c) and pd.notna(part) and part > 0 and c < seuil * part)
            lignes.append({"dispositif_id": r["dispositif_id"], "horizon": an, "modele": nom, "montant_central": c,
                           "montant_bas": bas, "montant_haut": haut,
                           "fourchette_classe": classe, "fourchette_repli": repli,
                           "croissance": c / r["dernier"] - 1 if pd.notna(c) and r["dernier"] > 0 else float("nan"),
                           "croissance_reference": gr,
                           "tendance": grid.tendance(gr, par["seuils_tendance"]), "teste": bool(r["teste"]),
                           "top_variables": top.get(r["dispositif_id"], []), "version_collecte": version_collecte,
                           "moyenne_propre": r["moy_propre"], "montant_partiel_annee_en_cours": part,
                           "alerte_annee_en_cours": alerte,
                           "confiance": "basse" if (alerte or not r["teste"]) else "moyenne",
                           "base_niveau": float(moy), "base_inclut_partiel_2026": bool(r["base_inclut_partiel"]),
                           "horizon_valide": bool(h <= HORIZON_TESTE), "montant_central_annee_en_cours": c_cur,
                           "ratio_annee_en_cours": sg["ratio_annee_en_cours"],
                           "ratio_prevision_suivante": sg["ratio_prevision_suivante"],
                           "depassement_annee_en_cours": sg["depassement"], "niveau_depassement": sg["niveau"],
                           "couverture_annee_en_cours": cov.get("couverture") if cov.get("couverture") is not None else float("nan"),
                           "date_derniere_donnee": dd.isoformat() if dd else None})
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


def variations_credits(version: str | None = None, base: Path | None = None) -> pd.Series | None:
    """Variation annuelle des CP du programme rattaché, par (dispositif, année) ; None si la table `budget_etat` n'est pas
    publiée par la collecte (l'expérience crédits est alors sautée)."""
    from frstrat import budget_etat
    from frstrat.collecte import lecture
    try:
        b = lecture.load("budget_etat", version, base)
    except FileNotFoundError:
        return None
    corr = budget_etat.charger_correspondances()
    return budget_etat.variation_par_annee(budget_etat.variations_dispositifs(budget_etat.variations_programmes(b), corr))


def table_contexte_long(version: str | None = None, base: Path | None = None) -> pd.DataFrame | None:
    """Table `contexte_long` de la collecte ; None si la version publiée n'en a pas (l'expérience contexte long est alors sautée)."""
    from frstrat.collecte import lecture
    try:
        return lecture.load("contexte_long", version, base)
    except FileNotFoundError:
        return None


def _historique(aides, builder, res: dict) -> dict:
    """HF-91 (approuvée) : début du panel, années exclues, ruptures détectées et effectifs par origine (lisibles dans la Méthode)."""
    from frstrat import panel, ruptures
    par = panel.load_reglages()
    seuils = par.get("ruptures") or {}
    exclues = par.get("exclure_sources") or []
    a = aides[~aides["source"].astype("string").isin(exclues)]
    derniere = max((int(c) for c in res.get("cibles") or [2025]), default=2025)
    rup = ruptures.detecter(a, float(seuils.get("seuil_ratio", 3.0)), float(seuils.get("montant_min_eur", 5e6)), derniere)
    par_origine = ruptures.bilan_origines(builder, [int(c) for c in res.get("cibles") or []])
    def meur(rs):
        return [{"cle": r["cle"], "annee": r["annee"], "avant_meur": round(float(r["avant_eur"]) / 1e6, 1),
                 "apres_meur": round(float(r["apres_eur"]) / 1e6, 1), "sens": r["sens"]} for r in rs]
    return {"statut": "approuvee", "annee_debut": par.get("annee_debut"), "annee_fin": par.get("annee_fin"),
            "premiere_origine": load_reglages().get("premiere_origine"),
            "annees_exclues": par.get("annees_exclues") or {},
            "seuils_ruptures": {"seuil_ratio": seuils.get("seuil_ratio"), "montant_min_meur": float(seuils.get("montant_min_eur", 0)) / 1e6},
            "ruptures_sources": meur(rup["sources"]), "n_ruptures_dispositifs": len(rup["dispositifs"]),
            "ruptures_dispositifs": meur(sorted(rup["dispositifs"], key=lambda r: -abs(float(r["apres_eur"]) - float(r["avant_eur"])))[:15]),
            "origines": {str(T): v for T, v in par_origine.items()}}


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
    aides = dispositifs.assign(lecture.load_aides_series(), refs)
    refs = dispositifs.etendre(refs, aides)
    ctx, bud, regl = lecture.load("contexte"), lecture.load("budget"), panel.load_reglementation()
    cache = {}

    def builder(as_of):
        if as_of not in cache:
            cache[as_of] = panel.build(aides, ctx, bud, regl, refs, as_of)
        return cache[as_of]

    cvar = variations_credits()
    ctable = table_contexte_long()
    res = evaluer(builder, aides=aides, credits_var=cvar, contexte_table=ctable)
    version = lecture.manifest().get("version") if hasattr(lecture, "manifest") else None
    res["version_collecte"] = version
    res["historique"] = _historique(aides, builder, res)
    p_today = builder(date.today())
    par = load_reglages()
    by = int(p_today.loc[p_today["complete"].astype(bool), "annee"].max())
    exclues = panel.load_reglages()["exclure_sources"]
    couv = annee_en_cours.couverture_sources(aides[~aides["source"].astype("string").isin(exclues)], by + 1, date.today())
    prev = prevoir(p_today, res["choix"], version, couverture=couv, aides=aides, credits_var=cvar, contexte_table=ctable)
    res["annee_en_cours"] = annee_en_cours.synthese(prev, couv, by + 1, par["annee_en_cours"])
    sortie.mkdir(parents=True, exist_ok=True)
    out_pq = sortie / "forecast_dispositifs.parquet"
    prev.to_parquet(out_pq, index=False)
    backtest.ecrire(res, sortie / "modeles_dispositifs.json")
    print(tableau(res))
    print(f"\nÉcrit : {out_pq} et {sortie / 'modeles_dispositifs.json'}")
    return out_pq


if __name__ == "__main__":
    main()
