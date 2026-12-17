"""Variante « crédits budgétaires » (HF-87, statut proposé) : le ridge à signes cohérents relatif au niveau propre lit en plus la
variation des crédits de paiement du programme budgétaire rattaché au dispositif (`config/fr/budget_programmes.yaml`).

Variable `var_credits` d'une paire (t, t+1) = variation des CP du programme rattaché entre la LFI de t et le PLF de t+1 : le
PLF de t+1 est déposé en octobre t (HF-14), donc connu à la date où l'on prévoit t+1. La variation est bornée à
`[borne_basse, borne_haute]` (programmes nouveaux ou fortement amendés). La variante ne s'applique qu'aux dispositifs rattachés
dont la variation est connue ; ailleurs elle se replie sur le ridge relatif de base. Entraînement sur les seules paires dont la
variable est connue (au moins `min_paires` ; sinon la variante vaut le modèle de base).

Limite : l'historique des variations mêle trois périmètres (crédits par programme, budget vert, subventions aux opérateurs) :
voir `frstrat/budget_etat.py`. Le PLF 2027 (cible 2027) n'est pas dans cette variante : l'horizon 1 est l'année 2026 ; le PLF 2027
agit par le scénario « PLF 2027 » (HF-88).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

VARIANTE = "ridge_contraint_relatif_credits"
BASE = "ridge_contraint_relatif"
COLONNE = "var_credits"


def _valeur(var: pd.Series, did: str, annee: int, borne: tuple[float, float]) -> float:
    try:
        v = float(var.get((did, int(annee)), np.nan))
    except (TypeError, ValueError):
        return float("nan")
    return float(np.clip(v, borne[0], borne[1])) if np.isfinite(v) else float("nan")


def ajuster(panel: pd.DataFrame, base_year: int, var: pd.Series, par: dict):
    """Ajuste le ridge avec la variable `var_credits` ; renvoie (modèle ou None s'il y a moins de `min_paires` paires,
    X de prévision indexé par dispositif avec la colonne `var_credits`, nombre de paires d'apprentissage)."""
    from frstrat.forecast import features, models
    cr, md = par["credits"], par["modeles_dispositifs"]
    borne = (float(cr["borne_basse"]), float(cr["borne_haute"]))
    X, y = features.paires(panel, base_year, md["borne_croissance_log"], "propre")
    X = X.copy()
    X[COLONNE] = [_valeur(var, d, t + 1, borne) for d, t in zip(X["dispositif_id"], X["annee"])]
    ok = X[COLONNE].notna().to_numpy()
    modele = None
    if ok.sum() >= md["min_paires"]:
        modele = models.RidgeContraint(par, (*features.COLONNES_PROPRE, COLONNE)).fit(X[ok].reset_index(drop=True),
                                                                                       y[ok].reset_index(drop=True))
    xp = features.a_predire(panel, base_year).copy()
    xp[COLONNE] = [_valeur(var, d, base_year + 1, borne) for d in xp.index]
    return modele, xp, int(ok.sum())
