"""Corrélations pour choisir et lire les variables d'une cible binaire (Task 8b ; HF-27).

- `point_biserial(x, y)` : corrélation de Pearson entre une variable continue et une cible 0/1 ;
- `univariate_auc(x, y)` : AUC de la variable prise seule comme score (équivalent par rangs) ;
- redondance entre variables : Spearman, |ρ| > 0,8 → on garde la variable de plus forte AUC ; contrôle par VIF < 5.

`select(cells, cible)` renvoie (variables retenues, tableau des corrélations). Les indicatrices (famille, section,
catégorie, semestre cible) sont structurelles : gardées, mais leurs r_pb et AUC sont publiés pour information.
Calculé sur les lignes d'apprentissage uniquement (la cible est connue) : l'appelant filtre `cells`.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from frstrat.forecast import load_reglages
from frstrat.forecast.backtest import auc
from frstrat.forecast.cells import VARIABLES_CONTINUES, colonnes_structurelles


def point_biserial(x, y) -> float:
    """Pearson entre `x` et la cible 0/1 `y` (paires sans NaN) ; NaN si une des deux est constante."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y = x[ok], y[ok]
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def univariate_auc(x, y) -> float:
    """AUC de `x` comme score de `y` (paires sans NaN) ; 0,5 = aucune information ; NaN si une seule classe."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = ~(np.isnan(x) | np.isnan(y))
    if ok.sum() < 3 or np.std(x[ok]) == 0:
        return float("nan")
    return auc(y[ok], x[ok])


def _rho(a, b) -> float:
    ok = ~(np.isnan(a) | np.isnan(b))
    if ok.sum() < 3 or np.std(a[ok]) == 0 or np.std(b[ok]) == 0:
        return float("nan")
    return float(spearmanr(a[ok], b[ok]).statistic)


def vif(X: pd.DataFrame) -> pd.Series:
    """Facteur d'inflation de la variance de chaque colonne (régression sur les autres, médiane pour les NaN)."""
    Z = X.apply(lambda c: c.fillna(c.median())).to_numpy(float)
    out = {}
    for k, nom in enumerate(X.columns):
        if Z.shape[1] == 1:
            out[nom] = 1.0
            continue
        y = Z[:, k]
        A = np.column_stack([np.ones(len(Z)), np.delete(Z, k, axis=1)])
        coef, *_ = np.linalg.lstsq(A, y, rcond=None)
        ss_tot = ((y - y.mean()) ** 2).sum()
        r2 = 1 - ((y - A @ coef) ** 2).sum() / ss_tot if ss_tot > 0 else 0.0
        out[nom] = float(1 / max(1 - r2, 1e-6))
    return pd.Series(out)


def select(cells: pd.DataFrame, cible: str, seuils: dict | None = None) -> tuple[list[str], pd.DataFrame]:
    """Variables retenues pour `cible` et tableau (variable, type, n, part_manquante, r_pb, auc, rho_max, rho_avec,
    vif, statut, raison). Étapes : (1) variable absente/constante ou trop manquante ; (2) |r_pb| < r_pb_min et AUC
    dans `auc_inutile` ; (3) |ρ| > rho_max : garde la plus forte |AUC − 0,5| ; (4) VIF > vif_max : retire le plus fort."""
    s = seuils or load_reglages()["cellules"]["selection"]
    d = cells[cells[cible].notna()]
    y = d[cible].to_numpy(float)
    cont = [c for c in VARIABLES_CONTINUES if c in d.columns]
    struct = [c for c in colonnes_structurelles() if c in d.columns]
    lignes, statut, raison = {}, {}, {}
    for v in cont + struct:
        x = d[v].to_numpy(float)
        lignes[v] = {"variable": v, "type": "continue" if v in cont else "structurelle", "n": int((~np.isnan(x)).sum()),
                     "part_manquante": float(np.isnan(x).mean()) if len(x) else float("nan"),
                     "r_pb": point_biserial(x, y), "auc": univariate_auc(x, y), "rho_max": np.nan, "rho_avec": "",
                     "vif": np.nan}
    for v in cont:
        l = lignes[v]
        if l["part_manquante"] > s.get("nan_max", 0.5) or np.isnan(l["r_pb"]):
            statut[v], raison[v] = "retirée", ("constante" if l["part_manquante"] <= s.get("nan_max", 0.5)
                                              else f"manquante à {100 * l['part_manquante']:.0f} %")
        elif abs(l["r_pb"]) < s["r_pb_min"] and s["auc_inutile"][0] <= l["auc"] <= s["auc_inutile"][1]:
            statut[v], raison[v] = "retirée", "sans lien avec la cible (|r_pb| et AUC proches de 0 et 0,5)"
        else:
            statut[v], raison[v] = "retenue", ""
    force = {v: abs(lignes[v]["auc"] - 0.5) if not np.isnan(lignes[v]["auc"]) else 0.0 for v in cont}

    # redondance : Spearman entre variables retenues
    vivantes = [v for v in cont if statut[v] == "retenue"]
    paires = []
    for i, a in enumerate(vivantes):
        for b in vivantes[i + 1:]:
            r = _rho(d[a].to_numpy(float), d[b].to_numpy(float))
            paires.append((abs(r) if not np.isnan(r) else 0.0, a, b, r))
            for u, w in ((a, b), (b, a)):
                if np.isnan(lignes[u]["rho_max"]) or abs(r) > lignes[u]["rho_max"]:
                    lignes[u]["rho_max"], lignes[u]["rho_avec"] = abs(r), w
    for ar, a, b, r in sorted(paires, reverse=True):
        if ar <= s["rho_max"] or statut[a] != "retenue" or statut[b] != "retenue":
            continue
        perd = a if (force[a], abs(lignes[a]["r_pb"])) < (force[b], abs(lignes[b]["r_pb"])) else b
        gagne = b if perd == a else a
        statut[perd], raison[perd] = "retirée", f"redondante avec {gagne} (|ρ| = {ar:.2f} > {s['rho_max']})"

    # VIF
    vivantes = [v for v in cont if statut[v] == "retenue"]
    while len(vivantes) > 1:
        f = vif(d[vivantes])
        if f.max() <= s["vif_max"]:
            break
        perd = f.idxmax()
        statut[perd], raison[perd] = "retirée", f"VIF {f.max():.1f} > {s['vif_max']}"
        vivantes.remove(perd)
    if vivantes:
        for v, val in vif(d[vivantes]).items():
            lignes[v]["vif"] = float(val)
    for v in struct:
        statut[v], raison[v] = "retenue", "structurelle (gardée ; régularisée par le modèle)"
    tab = pd.DataFrame([{**lignes[v], "statut": statut[v], "raison": raison[v]} for v in cont + struct])
    tab["cible"] = cible
    retenues = [v for v in cont + struct if statut[v] == "retenue" and
                (v in cont or d[v].nunique(dropna=True) > 1)]
    return retenues, tab
