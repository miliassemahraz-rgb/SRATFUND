"""Activités (sections et divisions NAF) probablement financées (Task 8b ; HF-29).

Suggestions et classement sur la **hausse** (y_hausse), « inconnue » non recommandable (HF-29).
Section NAF : probabilité qu'**au moins une cellule** de la section soit financée = 1 − Π(1 − p_cellule) (cellules
supposées indépendantes : hypothèse, les probabilités agrégées sont donc plutôt hautes) ; l'intervalle vient des mêmes
tirages bootstrap que les cellules, agrégés tirage par tirage. Division NAF (>= 30 aides) : fréquence historique
des semestres financés (au moins `min_aides` aides), intervalle bêta : le modèle de cellules ne descend pas à la
division. Aucun SIREN ni nom : agrégats seulement.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import beta

from frstrat.forecast import cells as C
from frstrat.forecast import classif
from frstrat.forecast.classif import suggestion

NOMS_SECTIONS = {
    "A": "Agriculture, sylviculture et pêche", "B": "Industries extractives", "C": "Industrie manufacturière",
    "D": "Électricité, gaz, vapeur et air conditionné", "E": "Eau, assainissement, déchets et dépollution",
    "F": "Construction", "G": "Commerce ; réparation d'automobiles et de motocycles", "H": "Transports et entreposage",
    "I": "Hébergement et restauration", "J": "Information et communication",
    "K": "Activités financières et d'assurance", "L": "Activités immobilières",
    "M": "Activités spécialisées, scientifiques et techniques", "N": "Services administratifs et de soutien",
    "O": "Administration publique", "P": "Enseignement", "Q": "Santé humaine et action sociale",
    "R": "Arts, spectacles et activités récréatives", "S": "Autres activités de services",
    "T": "Activités des ménages", "U": "Activités extra-territoriales", "inconnue": "NAF non renseignée"}


def _hist(a: pd.DataFrame, cle: str, valeur: str, fin: int) -> dict:
    """Aides, montant et part de primo de la dernière année complète (deux derniers semestres) pour un code."""
    d = a[(a[cle] == valeur)]
    an = d[d["_idx"] >= fin - 1]
    ident = int(an["_ident"].sum())
    return {"n_aides_historique": int(len(d)), "n_aides_derniere_annee": int(len(an)),
            "montant_derniere_annee_eur": float(an["_montant"].sum()),
            "part_primo": float(an["_primo"].sum() / ident) if ident else np.nan}


def _agg(P, D, m, q, i):
    """Probabilité d'au moins une cellule de `m`, intervalle bootstrap, nombre attendu de cellules."""
    p = 1.0 - np.prod(1.0 - P[m][:, i])
    dr = 1.0 - np.prod(1.0 - D[:, m, i], axis=1)
    return p, min(np.nanpercentile(dr, 100 * q[0]), p), max(np.nanpercentile(dr, 100 * q[1]), p), float(P[m][:, i].sum())


def _freq_hausse(a: pd.DataFrame, pers: np.ndarray, facteur: float) -> tuple[int, int]:
    """Semestres suivants en hausse (montant > moyenne des 2 précédents × facteur) / semestres observables."""
    m = a.groupby("_idx")["_montant"].sum().reindex(pers).fillna(0.0).to_numpy()
    debut = int(np.argmax(m > 0)) if (m > 0).any() else len(m)
    js = range(max(debut + 2, 2), len(m))
    k = sum(m[j] > facteur * (m[j - 1] + m[j - 2]) / 2 for j in js)
    return int(k), len(js)


def agreger(aides: pd.DataFrame, cells: pd.DataFrame, res: dict, as_of, par: dict) -> pd.DataFrame:
    """Table des activités (voir l'en-tête). `res` : sortie de `classif.executer`.

    Suggestions et classement fondés sur la probabilité de **hausse** (au moins une cellule de la section en hausse,
    nombre attendu de cellules en hausse), puis montant de la dernière année complète ; « inconnue » reste dans les
    chiffres mais n'est pas recommandable. `p_finance` est conservée avec son libellé « quasi certain »."""
    fin = res["fin"]
    a = C._prepare(aides, C._en_date(as_of), par, None)
    a = a[(a["_idx"] >= C.idx_depuis_texte(par["periode_debut"])) & (a["_idx"] <= fin)].copy()
    a["division"] = a["naf"].map(C.division_naf) if "naf" in a.columns else C.INCONNUE
    prem = a[a["_ident"]].groupby("siren")["_idx"].min()
    a["_primo"] = a["_ident"] & (a["_idx"] == a["siren"].map(prem))
    horizons = res["horizons"]
    valide = {str(h): v["horizon_valide"] for h, v in res["meta"]["horizons"].items()}
    npas = {str(h): v["n_pas_propagation"] for h, v in res["meta"]["horizons"].items()}
    cles = res["cles"].reset_index(drop=True)
    q = par["bootstrap"]["quantiles"]
    cf = res["meta"]["cibles"]["y_finance"]
    modele = cf["final"]["modele"]
    auc_test = cf["candidats"][modele]["metriques"]["auc"] if "candidats" in cf else None
    lignes = []
    for s in C.SECTIONS:
        m = (cles["section_naf"] == s).to_numpy()
        if not m.any():
            continue
        h = _hist(a, "section_naf", s, fin)
        for i, hz in enumerate(horizons):
            pf, pfb, pfh, nf = _agg(res["point"]["y_finance"], res["draws"]["y_finance"], m, q, i)
            ph, phb, phh, nh = _agg(res["point"]["y_hausse"], res["draws"]["y_hausse"], m, q, i)
            lignes.append({"niveau": "section", "code": s, "libelle": NOMS_SECTIONS[s], "horizon": str(hz),
                           "p_finance": pf, "p_bas": pfb, "p_haut": pfh,
                           "statut_financement": classif.statut_financement(pfb, par),
                           "p_hausse": ph, "p_hausse_bas": phb, "p_hausse_haut": phh,
                           "suggestion": suggestion(ph, phb, par),
                           "n_cellules": int(m.sum()), "n_cellules_attendues": nf, "n_cellules_hausse_attendues": nh,
                           "recommandable": s != C.INCONNUE,
                           "raison_non_recommandable": "section NAF inconnue" if s == C.INCONNUE else "",
                           "horizon_valide": valide[str(hz)], "n_pas_propagation": npas[str(hz)],
                           "methode": f"cellules ({modele}), indépendance supposée", "auc_test": auc_test, **h})
    # divisions : fréquences historiques (semestres financés ; semestres en hausse)
    divs = a[a["division"] != C.INCONNUE].groupby("division").size()
    p0 = C.idx_depuis_texte(par["periode_debut"])
    pers = np.arange(p0, fin + 1)
    for dv in divs[divs >= par["activites"]["min_aides_division"]].index:
        d = a[a["division"] == dv]
        n = d.groupby("_idx").size().reindex(pers).fillna(0)
        n = n[n.index >= n[n > 0].index.min()]
        k, tot = int((n >= par["min_aides"]).sum()), int(len(n))
        kh, th = _freq_hausse(d, pers, par["facteur_hausse"])
        h = _hist(a, "division", dv, fin)
        sec = C.section_naf(dv)
        for hz in horizons:
            ns = 1 if str(hz) == "prochains_6_mois" else 2
            conv = lambda x: 1.0 - (1.0 - x) ** ns

            def borne(kk, tt):
                f = kk / tt if tt else np.nan
                lo, hi = beta.ppf([q[0], q[1]], kk + 1, tt - kk + 1)
                return conv(f), conv(min(lo, f)), conv(max(hi, f))
            pf, pfb, pfh = borne(k, tot)
            ph, phb, phh = borne(kh, th) if th else (np.nan,) * 3
            lignes.append({"niveau": "division", "code": dv, "libelle": f"Division {dv} (section {sec})",
                           "horizon": str(hz), "p_finance": pf, "p_bas": pfb, "p_haut": pfh,
                           "statut_financement": classif.statut_financement(pfb, par),
                           "p_hausse": ph, "p_hausse_bas": phb, "p_hausse_haut": phh,
                           "suggestion": suggestion(ph, phb, par) if th else "", "n_cellules": np.nan,
                           "n_cellules_attendues": np.nan, "n_cellules_hausse_attendues": np.nan,
                           "recommandable": True, "raison_non_recommandable": "",
                           "horizon_valide": valide[str(hz)], "n_pas_propagation": npas[str(hz)],
                           "methode": "fréquence historique (semestres financés / en hausse)", "auc_test": np.nan, **h})
    t = pd.DataFrame(lignes)
    # rang des activités recommandables, par niveau et horizon : p_hausse, hausses attendues, puis montant
    t["rang_recommande"] = np.nan
    for (_, _), g in t[t["recommandable"]].groupby(["niveau", "horizon"]):
        ordre = g.sort_values(["p_hausse", "n_cellules_hausse_attendues", "montant_derniere_annee_eur"],
                              ascending=False, na_position="last", kind="stable")
        t.loc[ordre.index, "rang_recommande"] = np.arange(1, len(ordre) + 1)
    return t
