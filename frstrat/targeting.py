"""Ciblage : accessibilité des dispositifs pour un profil de client, et table de critères du multicritère.

Profil = (`section_naf`, `categorie`, `region_code`), chaque dimension pouvant valoir `*` (toutes) ou être absente.
Les aides au SIREN `masque` (personnes physiques) sont comptées dans les montants mais ne sont jamais listées ni
comptées comme bénéficiaires distincts (HF-05).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from frstrat import mcda

DIMENSIONS = ("section_naf", "categorie", "region_code")
_SECTIONS = ([(1, 3, "A"), (5, 9, "B"), (10, 33, "C"), (35, 35, "D"), (36, 39, "E"), (41, 43, "F"), (45, 47, "G"),
              (49, 53, "H"), (55, 56, "I"), (58, 63, "J"), (64, 66, "K"), (68, 68, "L"), (69, 75, "M"),
              (77, 82, "N"), (84, 84, "O"), (85, 85, "P"), (86, 88, "Q"), (90, 93, "R"), (94, 96, "S"),
              (97, 98, "T"), (99, 99, "U")])


def section_naf(naf) -> str | None:
    """Lettre de section de la NAF rév. 2 à partir du code (« 62.01Z » → « J »)."""
    if naf is None or (not isinstance(naf, str) and pd.isna(naf)):
        return None
    t = str(naf).strip()[:2]
    if not t.isdigit():
        return None
    d = int(t)
    for lo, hi, s in _SECTIONS:
        if lo <= d <= hi:
            return s
    return None


def min_beneficiaires_defaut() -> int:
    return int(mcda.charger_config().get("ciblage", {}).get("min_beneficiaires", 10))


def _rang(s: pd.Series) -> pd.Series:
    """Rang centile (0-1) parmi les valeurs présentes ; 0,5 si une seule valeur."""
    n = s.notna().sum()
    if n <= 1:
        return s.where(s.isna(), 0.5)
    return (s.rank(method="average") - 1) / (n - 1)


def accessibilite(aides: pd.DataFrame, profil: dict, annees=range(2022, 2027),
                  min_beneficiaires: int | None = None) -> pd.DataFrame:
    """Accessibilité par `dispositif_id` pour un profil : `part_profil`, `concentration_top10`, `part_primo`,
    `indice`, `n_beneficiaires`, `montant_total`, `montant_profil`.

    `indice` = moyenne(rang(part_profil), 1 − rang(concentration_top10), rang(part_primo)), NA si
    `n_beneficiaires < min_beneficiaires` (défaut : `ciblage.min_beneficiaires` de mcda.yaml, soit 10).
    """
    seuil = min_beneficiaires if min_beneficiaires is not None else min_beneficiaires_defaut()
    a = aides.copy()
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    reel = a["siren"].notna() & (a["siren"].astype("string") != "masque")
    # première année d'aide de chaque SIREN réel, sur toutes les aides fournies (tout dispositif, toute année)
    premiere = a[reel].groupby("siren")["annee"].min()
    a = a[a["annee"].isin(list(annees)) & a["dispositif_id"].notna()]
    if "section_naf" not in a.columns:
        a = a.assign(section_naf=a["naf"].map(section_naf) if "naf" in a.columns else None)
    ok = pd.Series(True, index=a.index)
    for dim in DIMENSIONS:
        v = (profil or {}).get(dim, "*")
        if v != "*":
            ok &= a[dim].astype("string").eq(v).fillna(False) if dim in a.columns else False
    lignes = []
    for did, g in a.groupby("dispositif_id", sort=True):
        gp = g[ok.loc[g.index]]
        tot, mp = g["montant_eur"].sum(), gp["montant_eur"].sum()
        gr = gp[gp["siren"].notna() & (gp["siren"].astype("string") != "masque")]
        par_siren = gr.groupby("siren")["montant_eur"].sum().sort_values(ascending=False)
        paires = gr[["siren", "annee"]].drop_duplicates()
        primo = (paires["annee"].to_numpy() == premiere.reindex(paires["siren"]).to_numpy()).mean() \
            if len(paires) else np.nan
        lignes.append({"dispositif_id": did,
                       "part_profil": mp / tot if tot > 0 else np.nan,
                       "concentration_top10": par_siren.head(10).sum() / mp if mp > 0 else np.nan,
                       "part_primo": primo, "n_beneficiaires": int(len(par_siren)),
                       "montant_total": tot, "montant_profil": mp})
    out = pd.DataFrame(lignes, columns=["dispositif_id", "part_profil", "concentration_top10", "part_primo",
                                        "n_beneficiaires", "montant_total", "montant_profil"])
    eligible = out["n_beneficiaires"] >= seuil
    e = out[eligible]
    idx = pd.concat([_rang(e["part_profil"]), 1 - _rang(e["concentration_top10"]), _rang(e["part_primo"])],
                    axis=1).mean(axis=1, skipna=True)
    out["indice"] = idx.reindex(out.index)
    return out


def table_criteres(options: pd.DataFrame, criteres) -> tuple[pd.DataFrame, np.ndarray, pd.DataFrame, pd.DataFrame]:
    """Table de décision `(X, sens, X_bas, X_haut)` à partir d'un tableau d'options.

    `options` : une colonne par critère (identifiant du critère), éventuellement `<id>_bas` et `<id>_haut` pour un
    intervalle ; `criteres` : `{id: {"sens": +1|-1|"+"|"-"}}` ou liste de dictionnaires `{id, sens, ...}` (mcda.yaml).
    Sans intervalle, les bornes valent la valeur. Une valeur manquante reste NA (critère neutralisé).
    """
    if not isinstance(criteres, dict):
        criteres = {c["id"]: c for c in criteres}
    ids = list(criteres)
    manque = [c for c in ids if c not in options.columns]
    if manque:
        raise ValueError(f"Critère(s) absent(s) de la table des options : {', '.join(manque)}.")
    sens = []
    for c in ids:
        s = criteres[c]["sens"]
        s = {"+": 1, "-": -1, "−": -1}.get(s, s)
        if s not in (1, -1):
            raise ValueError(f"Critère {c} : sens {criteres[c]['sens']!r} invalide (attendu +1 ou -1).")
        sens.append(int(s))
    X = options[ids].astype(float)
    bas, haut = X.copy(), X.copy()
    for c in ids:
        if f"{c}_bas" in options.columns:
            bas[c] = options[f"{c}_bas"].astype(float).where(options[f"{c}_bas"].notna(), X[c])
        if f"{c}_haut" in options.columns:
            haut[c] = options[f"{c}_haut"].astype(float).where(options[f"{c}_haut"].notna(), X[c])
        if (bas[c] > haut[c]).any():
            raise ValueError(f"Critère {c} : borne basse supérieure à la borne haute.")
    return X, np.array(sens), bas, haut
