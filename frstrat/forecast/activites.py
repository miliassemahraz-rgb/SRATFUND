"""Activités (sections et divisions NAF) probablement financées (Task 8b ; HF-29).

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


def agreger(aides: pd.DataFrame, cells: pd.DataFrame, res: dict, as_of, par: dict) -> pd.DataFrame:
    """Table des activités (voir l'en-tête). `res` : sortie de `classif.executer`."""
    fin = res["fin"]
    a = C._prepare(aides, C._en_date(as_of), par, None)
    a = a[(a["_idx"] >= C.idx_depuis_texte(par["periode_debut"])) & (a["_idx"] <= fin)].copy()
    a["division"] = a["naf"].map(C.division_naf) if "naf" in a.columns else C.INCONNUE
    prem = a[a["_ident"]].groupby("siren")["_idx"].min()
    a["_primo"] = a["_ident"] & (a["_idx"] == a["siren"].map(prem))
    horizons = res["horizons"]
    cles = res["cles"].reset_index(drop=True)
    P, D = res["point"]["y_finance"], res["draws"]["y_finance"]       # (cellules, H), (B, cellules, H)
    q = par["bootstrap"]["quantiles"]
    modele = res["meta"]["cibles"]["y_finance"]["final"]["modele"]
    auc = res["meta"]["cibles"]["y_finance"].get("choix")
    auc_test = res["meta"]["cibles"]["y_finance"]["candidats"][modele]["metriques"]["auc"] if auc else None
    lignes = []
    for s in C.SECTIONS:
        m = (cles["section_naf"] == s).to_numpy()
        if not m.any():
            continue
        p = 1.0 - np.prod(1.0 - P[m], axis=0)
        dr = 1.0 - np.prod(1.0 - D[:, m, :], axis=1)                  # (B, H)
        lo, hi = np.nanpercentile(dr, 100 * q[0], axis=0), np.nanpercentile(dr, 100 * q[1], axis=0)
        h = _hist(a, "section_naf", s, fin)
        for i, hz in enumerate(horizons):
            pb, ph = min(lo[i], p[i]), max(hi[i], p[i])
            lignes.append({"niveau": "section", "code": s, "libelle": NOMS_SECTIONS[s], "horizon": str(hz),
                           "p_finance": p[i], "p_bas": pb, "p_haut": ph, "suggestion": suggestion(p[i], pb, par),
                           "n_cellules": int(m.sum()), "n_cellules_attendues": float(P[m][:, i].sum()),
                           "methode": f"cellules ({modele}), indépendance supposée", "auc_test": auc_test, **h})
    # divisions : fréquence historique des semestres financés
    divs = a[a["division"] != C.INCONNUE].groupby("division").size()
    p0 = C.idx_depuis_texte(par["periode_debut"])
    pers = np.arange(p0, fin + 1)
    for dv in divs[divs >= par["activites"]["min_aides_division"]].index:
        n = a[a["division"] == dv].groupby("_idx").size().reindex(pers).fillna(0)
        debut = n[n > 0].index.min()
        n = n[n.index >= debut]
        k, tot = int((n >= par["min_aides"]).sum()), int(len(n))
        f = k / tot
        lo_s, hi_s = beta.ppf([q[0], q[1]], k + 1, tot - k + 1)
        lo_s, hi_s = min(lo_s, f), max(hi_s, f)       # l'intervalle contient toujours l'estimation
        h = _hist(a, "division", dv, fin)
        sec = C.section_naf(dv)
        for hz in horizons:
            ns = 1 if str(hz) == "prochains_6_mois" else 2
            conv = lambda x: 1.0 - (1.0 - x) ** ns
            lignes.append({"niveau": "division", "code": dv, "libelle": f"Division {dv} (section {sec})",
                           "horizon": str(hz), "p_finance": conv(f), "p_bas": conv(lo_s), "p_haut": conv(hi_s),
                           "suggestion": suggestion(conv(f), conv(lo_s), par), "n_cellules": np.nan,
                           "n_cellules_attendues": np.nan, "methode": "fréquence historique des semestres financés",
                           "auc_test": np.nan, **h})
    return pd.DataFrame(lignes)

