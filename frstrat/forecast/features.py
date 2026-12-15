"""Variables d'apprentissage par dispositif × année (Task 8a).

À partir d'un panel construit à `as_of` (frstrat.panel.build), pour chaque dispositif et chaque année complète t
(depuis le premier montant positif) : log1p du montant de t et de t-1, pente du log1p sur les années complètes
jusqu'à t, nombre d'années complètes, et les six signaux de la ligne t. Aucune variable ne porte sur une année > t
et aucune « année » n'est une variable (test de fuite : `test_features_respect_as_of`). Seules les lignes
`complete` sont lues : une année incomplète n'est jamais lue comme une baisse (HF-06).

Cible d'une paire (t, t+1) : formulation « pool » : log((montant_{t+1} + 1) / (montant_t + 1)) ; formulation « propre » :
log((montant_{t+1} + 1) / (moyenne_propre_t + 1)), moyenne propre = moyenne des 3 dernières années complètes <= t (au moins 2) ;
écrêtée à ± `borne_croissance_log` (HF-22).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from frstrat.panel import SIGNAUX

COLONNES_BASE = ("log_montant", "log_montant_prec", "pente", "n_annees")
COLONNES = (*COLONNES_BASE, *SIGNAUX)                    # formulation « pool » (niveau absolu du montant)
COLONNES_PROPRE = ("ecart_dernier", "log_moy", "pente", *SIGNAUX)   # formulation relative au niveau propre
N_ANNEES_MOYENNE = 3        # la moyenne propre porte sur les 3 dernières années complètes (au moins 2)
MIN_ANNEES_MOYENNE = 2
FORMULATIONS = {"pool": COLONNES, "propre": COLONNES_PROPRE}


def moyenne_propre(serie) -> float:
    """Moyenne des 3 dernières années complètes (depuis le premier montant positif) ; NA s'il y en a moins de 2."""
    s = np.asarray(serie, float)
    return float(s[-N_ANNEES_MOYENNE:].mean()) if len(s) >= MIN_ANNEES_MOYENNE else float("nan")


def construire(panel: pd.DataFrame, annee_max: int | None = None) -> pd.DataFrame:
    """Une ligne par dispositif × année complète <= annee_max, depuis le premier montant positif.

    Colonnes : `dispositif_id`, `annee`, `montant` (non utilisé comme variable) puis `COLONNES`. La ligne de l'année t
    n'est calculée qu'avec les lignes d'année <= t."""
    p = panel[panel["complete"].astype(bool)]
    if annee_max is not None:
        p = p[p["annee"] <= annee_max]
    lignes = []
    for did, g in p.sort_values(["dispositif_id", "annee"]).groupby("dispositif_id", sort=True):
        an = g["annee"].to_numpy(int)
        m = g["montant"].to_numpy(float)
        pos = np.flatnonzero(m > 0)
        if pos.size == 0:
            continue
        i0 = int(pos[0])
        for i in range(i0, len(g)):
            ys = np.log1p(m[i0:i + 1])
            pente = float(np.polyfit(an[i0:i + 1].astype(float), ys, 1)[0]) if len(ys) >= 2 else float("nan")
            moy = moyenne_propre(m[i0:i + 1])
            r = {"dispositif_id": did, "annee": int(an[i]), "montant": float(m[i]), "moy_propre": moy,
                 "ecart_dernier": float(np.log1p(m[i]) - np.log1p(moy)) if not np.isnan(moy) else float("nan"),
                 "log_moy": float(np.log1p(moy)) if not np.isnan(moy) else float("nan"),
                 "log_montant": float(ys[-1]),
                 "log_montant_prec": float(ys[-2]) if len(ys) >= 2 else float("nan"),
                 "pente": pente, "n_annees": float(len(ys))}
            for s in SIGNAUX:
                r[s] = float(g[s].iloc[i]) if s in g.columns else float("nan")
            lignes.append(r)
    return pd.DataFrame(lignes, columns=["dispositif_id", "annee", "montant", "moy_propre", "ecart_dernier", "log_moy",
                                          *COLONNES])


def cible(m_suivant, m_courant, borne: float | None = None):
    """log((m_{t+1}+1)/(m_t+1)), écrêtée à ± borne."""
    y = np.log1p(np.asarray(m_suivant, float)) - np.log1p(np.asarray(m_courant, float))
    return np.clip(y, -borne, borne) if borne is not None else y


def paires(panel: pd.DataFrame, base_year: int, borne: float | None = None,
           formulation: str = "pool") -> tuple[pd.DataFrame, pd.Series]:
    """Paires d'apprentissage poolées : toutes les paires (t, t+1) complètes avec t+1 <= base_year et montant_t > 0.

    Renvoie (X, y) : X = lignes de `construire` à l'année t, y = cible de croissance."""
    f = construire(panel, base_year)
    if f.empty:
        return f, pd.Series(dtype="float64")
    suivant = f.set_index(["dispositif_id", "annee"])["montant"]
    cle = list(zip(f["dispositif_id"], f["annee"] + 1))
    ms = suivant.reindex(pd.MultiIndex.from_tuples(cle)).to_numpy(float)
    ok = ~np.isnan(ms) & (f["montant"].to_numpy(float) > 0) & (f["annee"].to_numpy() + 1 <= base_year)
    ancre = f["moy_propre"] if formulation == "propre" else f["montant"]
    ok &= ~np.isnan(ancre.to_numpy(float))
    X = f[ok].reset_index(drop=True)
    y = pd.Series(cible(ms[ok], ancre[ok], borne), index=X.index, name="croissance_log")
    return X, y


def a_predire(panel: pd.DataFrame, base_year: int) -> pd.DataFrame:
    """Lignes de l'année `base_year` (variables connues à la fin de base_year), indexées par dispositif."""
    f = construire(panel, base_year)
    return f[f["annee"] == base_year].set_index("dispositif_id")
