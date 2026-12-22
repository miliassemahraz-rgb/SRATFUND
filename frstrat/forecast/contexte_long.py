"""Variante « contexte long » (HF-97, statut EXPÉRIENCE) : le ridge à signes cohérents relatif au niveau propre lit en plus des séries
économiques longues (INSEE BDM, Eurostat ; table `contexte_long` de la collecte).

Aucune fuite d'information. À une date d'origine `as_of` (1er janvier de l'année cible), `disponible_a` ne garde que les périodes dont
`fin_periode + delai_publication_jours <= as_of` : un an au moins pour une série annuelle, un à quatre mois pour une série mensuelle ou
trimestrielle. Une variable est calculée sur la dernière fenêtre de 12 mois (4 trimestres, 1 an) connue :
- `variation_log` : log(|moyenne de la fenêtre| / |moyenne de la fenêtre précédente|) (valeur absolue : les subventions des comptes
  nationaux sont négatives dans la présentation du compte) ;
- `niveau_centre` : (moyenne de la fenêtre − moyenne de l'historique connu) / écart-type de l'historique connu (indicateur d'opinion).
Pour la paire d'apprentissage (t, t+1), l'origine est le 1er janvier de t+1 ; pour la prévision de l'année suivant `base_year`, le 1er
janvier de base_year + 1. Une série arrêtée ou hors modèle (`usage_modele` faux) donne NA.

Une variable commune à tous les dispositifs d'une année est annulée par le recentrage du modèle relatif (HF-60). Chaque variable entre
donc aussi croisée avec les variables propres du dispositif (`croisements` : pente, écart au niveau propre) : le modèle mesure si le
contexte change l'effet de la dynamique propre, jamais le niveau commun. Ce candidat est une expérience nommée : il ne remplace aucun
candidat existant, et la règle D3 décide seule s'il est publié.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

VARIANTE = "ridge_contraint_relatif_contexte"
BASE = "ridge_contraint_relatif"
PAR_AN = {"A": 1, "T": 4, "M": 12}


def disponible_a(table: pd.DataFrame, as_of) -> pd.DataFrame:
    """Observations publiées au plus tard à `as_of` (fin de période + délai de publication prudent)."""
    if table is None or not len(table):
        return table
    dispo = pd.to_datetime(table["fin_periode"]) + pd.to_timedelta(table["delai_publication_jours"].astype(float), unit="D")
    return table[dispo <= pd.Timestamp(as_of)]


def _variable(obs: pd.DataFrame, transformation: str) -> float:
    if obs is None or not len(obs):
        return float("nan")
    obs = obs.sort_values("fin_periode")
    n = PAR_AN.get(str(obs["frequence"].iloc[0]), 1)
    v = obs["valeur"].to_numpy(float)
    if len(v) < 2 * n:
        return float("nan")
    fen, prec = v[-n:], v[-2 * n:-n]
    if transformation == "variation_log":
        a, b = abs(fen.mean()), abs(prec.mean())
        return float(np.log(a / b)) if a > 0 and b > 0 else float("nan")
    if transformation == "niveau_centre":
        sd = v.std()
        return float((fen.mean() - v.mean()) / sd) if sd > 0 else float("nan")
    raise ValueError(f"transformation inconnue : {transformation}")


def variables_a_origine(table: pd.DataFrame, as_of, variables: dict) -> dict[str, float]:
    """{nom de variable: valeur} à la date d'origine ; NA quand la série manque, est arrêtée ou trop courte."""
    out = {nom: float("nan") for nom in variables}
    if table is None or not len(table):
        return out
    d = disponible_a(table[table["usage_modele"].astype(bool)], as_of)
    for nom, spec in variables.items():
        obs = d[d["serie_id"] == spec["serie"]]
        out[nom] = _variable(obs, spec["transformation"])
    return out


def colonnes(par: dict) -> list[str]:
    """Colonnes ajoutées à `COLONNES_PROPRE` : chaque variable et ses croisements."""
    cfg = par["contexte_long"]
    cols = []
    for nom in cfg["variables"]:
        cols.append(nom)
        cols += [f"{nom}_x_{c}" for c in cfg.get("croisements") or []]
    return cols


def ajouter(X: pd.DataFrame, annees_origine, table: pd.DataFrame, par: dict) -> pd.DataFrame:
    """`X` (lignes de `features`) + variables de contexte de l'origine `annees_origine` (une année par ligne : 1er janvier de cette année)."""
    cfg = par["contexte_long"]
    cache: dict[int, dict] = {}
    X = X.copy()
    ann = [int(a) for a in annees_origine]
    for a in set(ann):
        cache[a] = variables_a_origine(table, pd.Timestamp(a, 1, 1), cfg["variables"])
    for nom in cfg["variables"]:
        base = np.array([cache[a][nom] for a in ann], float)
        X[nom] = base
        for c in cfg.get("croisements") or []:
            X[f"{nom}_x_{c}"] = base * X[c].to_numpy(float)
    return X


def ajuster(panel: pd.DataFrame, base_year: int, table: pd.DataFrame, par: dict):
    """Ajuste le ridge avec les variables de contexte ; renvoie (modèle ou None s'il y a moins de `min_paires` paires, X de prévision
    indexé par dispositif, nombre de paires)."""
    from frstrat.forecast import features, models
    md = par["modeles_dispositifs"]
    X, y = features.paires(panel, base_year, md["borne_croissance_log"], "propre")
    modele = None
    if len(X) >= md["min_paires"]:
        Xc = ajouter(X, X["annee"] + 1, table, par)
        modele = models.RidgeContraint(par, (*features.COLONNES_PROPRE, *colonnes(par))).fit(Xc.reset_index(drop=True),
                                                                                              y.reset_index(drop=True))
    xp = features.a_predire(panel, base_year).copy()
    xp = ajouter(xp, [base_year + 1] * len(xp), table, par)
    return modele, xp, int(len(X))
