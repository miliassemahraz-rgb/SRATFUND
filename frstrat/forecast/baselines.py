"""Références naïves (Task 7) : persistance, croissance moyenne, fréquence historique.

Toutes lisent un panel (frstrat.panel.build) et n'utilisent que les lignes `complete` d'année <= `base_year` :
une année incomplète n'est jamais lue comme une baisse (HF-06).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from frstrat.forecast import load_reglages
from frstrat.panel import SIGNAUX


def historique(panel: pd.DataFrame, base_year: int, min_annees: int | None = None) -> pd.DataFrame:
    """Historique complet par dispositif à la date de base.

    Une ligne par dispositif dont la dernière année complète est `base_year` (un dispositif dont la source est
    arrêtée plus tôt n'est pas prévisible depuis `base_year`). Colonnes : `n_hist` (années complètes depuis le
    premier montant positif), `dernier` (montant de base_year), `base` (moyenne des 2 dernières années),
    `hist_mad` (écart absolu moyen d'une année à la suivante : échelle de la MASE), `teste`, les signaux de la ligne
    `base_year`, `serie` (montants de l'historique, liste).
    """
    if min_annees is None:
        min_annees = load_reglages()["min_annees_completes"]
    p = panel[panel["complete"].astype(bool) & (panel["annee"] <= base_year)]
    lignes = []
    for did, g in p.groupby("dispositif_id"):
        g = g.sort_values("annee")
        if int(g["annee"].iloc[-1]) != base_year:
            continue
        m = g["montant"].to_numpy(float)
        pos = np.flatnonzero(m > 0)
        if pos.size == 0:
            continue
        serie = m[pos[0]:]
        d = {"dispositif_id": did, "n_hist": len(serie), "dernier": float(serie[-1]),
             "base": float(serie[-2:].mean()),
             "hist_mad": float(np.abs(np.diff(serie)).mean()) if len(serie) >= 2 else float("nan"),
             "teste": len(serie) >= min_annees, "serie": list(serie)}
        for s in SIGNAUX:
            d[s] = float(g[s].iloc[-1]) if s in g.columns else float("nan")
        lignes.append(d)
    cols = ["dispositif_id", "n_hist", "dernier", "base", "hist_mad", "teste", "serie", *SIGNAUX]
    return pd.DataFrame(lignes, columns=cols)


def persistance(panel: pd.DataFrame, base_year: int, h: int = 1) -> pd.DataFrame:
    """Montant de l'année prévue = montant de la dernière année complète."""
    d = historique(panel, base_year)
    d["central"] = d["dernier"]
    return d


def croissance_moyenne(panel: pd.DataFrame, base_year: int, h: int = 1) -> pd.DataFrame:
    """Dernier montant × (moyenne géométrique des taux annuels des années complètes)^h.

    Les taux ne sont calculés qu'entre deux années à montant positif ; sans taux, la prévision est manquante."""
    d = historique(panel, base_year)
    gm = []
    for s in d["serie"]:
        s = np.asarray(s, float)
        r = [b / a for a, b in zip(s[:-1], s[1:]) if a > 0 and b > 0]
        gm.append(float(np.exp(np.mean(np.log(r)))) if r else float("nan"))
    d["taux_moyen"] = gm
    d["central"] = d["dernier"] * np.power(d["taux_moyen"], h)
    return d


def frequence_historique(y) -> float:
    """Référence « zéro » pour une probabilité : fréquence observée de l'événement dans l'apprentissage."""
    y = np.asarray(y, float)
    y = y[~np.isnan(y)]
    return float(y.mean()) if y.size else float("nan")
