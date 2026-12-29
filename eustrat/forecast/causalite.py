"""Effet de l'entrée d'une priorité dans un document phare sur le budget de ses appels (H-38).

Spec : docs/superpowers/specs/2026-12-29-causalite-design.md. Méthode : estimation par vague d'entrée
(Callaway et Sant'Anna). Il s'agit d'une estimation causale sous hypothèses (tendances parallèles, pas
d'autre changement simultané propre aux priorités entrées). Fonctions pures numpy/pandas : ce module
contient les constantes, l'année d'entrée de chaque priorité, le panneau du résultat, les effets
par vague et par délai, leur inférence, le contrôle, le seuil « effet démontré » et la décision.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import RESULTS
from . import assign
from . import lissage
from . import models as M

# Valeurs fixées par la spec, sans réglage
SEED = 20261229
N_TIRAGES = 999          # rééchantillonnage et placebos
MIN_TEMOINS = 5
VAGUES = (2022, 2023, 2024, 2025)
ANNEES = tuple(range(2021, 2027))          # années du résultat (2027 exclu)
DELAIS = (-3, -2, -1, 0, 1, 2)
DELAIS_AVANT = (-3, -2)
DELAIS_APRES = (0, 1, 2)
PHARE = ("programme_de_travail", "orientations_politiques")

MENTION_CAUSALE = ("estimation causale sous hypothèses (tendances parallèles, pas d'autre changement simultané "
                   "propre aux priorités entrées) ; fiabilité non vérifiée par des humains")
MENTION_CONTROLE = "contrôle : peut être biaisé avec des entrées échelonnées"
MENTION_SCORE_VARIANTE = ("Le score de position n'établit pas de lien de cause à effet ; seul l'effet des annonces "
                          "phares (onglet Causalité) est estimé de façon causale, sous hypothèses.")
NON_ESTIMABLE = "non estimable"
DEMONTRE = "effet démontré"
NON_DEMONTRE = "effet non démontré"
INSUFFISANT = "effet non démontré (données insuffisantes)"

COMMITMENT_PATHS = (RESULTS / "taxonomy" / "v1" / "commitments_assigned.parquet",
                    assign.HIST_RESULTS / "commitments_assigned.parquet")
_COLS = ["commitment_id", "priority_id", "doc_id", "date", "doc_type", "url", "exclusion_reason"]


def load_commitments(paths=COMMITMENT_PATHS) -> pd.DataFrame:
    """Engagements rattachés et non exclus (v1 puis historique), un seul par `commitment_id`."""
    com = pd.concat([pd.read_parquet(p, columns=_COLS) for p in paths], ignore_index=True)
    com = com[com.priority_id.notna() & com.exclusion_reason.isna()]
    return com.drop_duplicates("commitment_id").reset_index(drop=True)


def entry_years(com: pd.DataFrame, priorities: list[str], asof: str | None = None) -> pd.DataFrame:
    """Premier document phare de chaque priorité : date la plus ancienne, puis `doc_id` le plus petit.

    `asof` : seuls les engagements datés au plus tard à cette date sont connus. `annee` vaut <NA> pour une
    priorité jamais entrée.
    """
    c = com[com.priority_id.notna() & com.exclusion_reason.isna() & com.doc_type.isin(PHARE) & com.date.notna()]
    if asof is not None:
        c = c[c.date.astype(str).str[:10] <= asof]
    first = (c.sort_values(["date", "doc_id", "commitment_id"]).drop_duplicates("priority_id")
             .set_index("priority_id"))
    out = first.reindex(pd.Index(sorted(priorities), name="priority_id"))[["doc_id", "date", "url", "doc_type"]]
    out.insert(0, "annee", pd.to_numeric(out.date.astype("string").str[:4]).astype("Int64"))
    return out


def outcome_panel(index, last: int = 2026) -> pd.DataFrame:
    """y_it = log1p(B_it / 1e6) de 2021 à `last` ; B_it = `models.target(t)`, 0 les années sans appel."""
    years = tuple(range(2021, last + 1))
    return lissage.panel_from({t: M.target(t) for t in years}, years=years, index=index)


def echantillon(E: pd.Series) -> pd.Index:
    """Priorités des vagues traitées, entrées après 2025 ou jamais entrées.

    Les entrées avant 2022 sont exclues : la série n'a pas d'année avant l'entrée.
    """
    keep = E.isna() | E.isin(VAGUES) | (E > max(VAGUES))
    return E.index[keep.fillna(False).to_numpy(dtype=bool)]


def att_cells(Y: pd.DataFrame, E: pd.Series, waves=VAGUES, min_controls: int = MIN_TEMOINS) -> pd.DataFrame:
    """ATT(g, t) par vague d'entrée g et année t, base g − 1.

    Témoins : entrées après max(t, g − 1) ou jamais entrées. Seules les priorités de l'index de `E` comptent :
    une ligne de `Y` absente de `E` n'est ni traitée ni témoin.
    """
    if not Y.index.equals(E.index):          # index identiques : alignement par position (tirages avec remise)
        E = E[E.index.isin(Y.index)]
        Y = Y.loc[E.index]
    y = Y.to_numpy(dtype=float)
    entry = E.astype("Float64").fillna(np.inf).to_numpy(dtype=float)
    col = {t: j for j, t in enumerate(Y.columns)}
    rows = []
    for g in waves:
        treated = entry == g
        if g - 1 not in col or not treated.any():
            continue
        for t, j in col.items():
            if t == g - 1:
                continue
            controls = entry > max(t, g - 1)
            n_treated, n_controls = int(treated.sum()), int(controls.sum())
            ok = n_controls >= min_controls
            diff = y[:, j] - y[:, col[g - 1]]
            att = diff[treated].mean() - diff[controls].mean() if ok else np.nan
            rows.append((g, t, t - g, att, n_treated, n_controls, ok))
    return pd.DataFrame(rows, columns=["g", "t", "e", "att", "n_traites", "n_temoins", "estimable"])


def _weighted(cells: pd.DataFrame) -> dict:
    """Moyenne des ATT pondérée par le nombre de traités ; `effet` vaut None sans case."""
    n = int(cells.n_traites.sum())
    effet = float((cells.att * cells.n_traites).sum() / n) if n else None
    return {"effet": effet, "n_traites": n, "cases": len(cells)}


def aggregate(cells: pd.DataFrame) -> dict:
    """Effets par délai e = t − g et effet moyen après (toutes les cases estimables de délai 0, 1, 2)."""
    ok = cells[cells.estimable.astype(bool)]
    delais = {}
    for e in DELAIS:
        d = _weighted(ok[ok.e == e])
        delais[e] = {**d, "estimable": d["effet"] is not None}
    delais[-1].update(effet=0.0, estimable=True)          # année de base : nul par construction
    return {"delais": delais, "apres": _weighted(ok[ok.e.isin(DELAIS_APRES)])}


def estimate(Y: pd.DataFrame, E: pd.Series) -> dict:
    cells = att_cells(Y, E)
    return {**aggregate(cells), "cases": cells}


def _percentiles(values: list[float]) -> dict:
    """Intervalle à 95 % par percentiles ; None sans aucune valeur."""
    if not values:
        return {"bas": None, "haut": None}
    low, high = np.percentile(values, [2.5, 97.5])
    return {"bas": float(low), "haut": float(high)}


def bootstrap(Y: pd.DataFrame, E: pd.Series, n: int = N_TIRAGES, seed: int = SEED) -> dict:
    """Intervalles par rééchantillonnage des priorités avec remise, par strate d'année d'entrée.

    Ordre des tirages fixé : strates par année croissante (jamais entrées en dernier), priorités de chaque
    strate triées par identifiant. Seules les priorités de `echantillon(E)` sont tirées.
    """
    sample = echantillon(E).sort_values()
    Y, E = Y.loc[sample], E.loc[sample]
    entry = E.astype("Float64").fillna(np.inf).to_numpy(dtype=float)
    strata = [np.flatnonzero(entry == g) for g in np.unique(entry)]
    rng = np.random.default_rng(seed)
    delais = {e: [] for e in DELAIS}
    apres = []
    for _ in range(n):
        pos = np.concatenate([s[rng.integers(0, len(s), size=len(s))] for s in strata])
        draw = aggregate(att_cells(Y.iloc[pos], E.iloc[pos]))
        for e in DELAIS:
            if draw["delais"][e]["effet"] is not None:
                delais[e].append(draw["delais"][e]["effet"])
        if draw["apres"]["effet"] is not None:
            apres.append(draw["apres"]["effet"])
    ci = {e: _percentiles(v) for e, v in delais.items()}
    ci[-1] = {"bas": 0.0, "haut": 0.0}                   # année de base : nul par construction
    return {"delais": ci, "apres": _percentiles(apres),
            "tirages_valides": {**{e: len(v) for e, v in delais.items()}, "apres": len(apres)}}


def twfe(Y: pd.DataFrame, E: pd.Series) -> dict:
    """Contrôle : moindres carrés à effets fixes priorité et année, indicatrices de délai e = t − E.

    Années : 2021 en référence ; délai −1 en référence. Un délai jamais observé vaut None.
    """
    sample = echantillon(E)
    Y, E = Y.loc[sample], E.loc[sample]
    years = np.array(Y.columns, dtype=int)
    entry = E.astype("Float64").fillna(np.inf).to_numpy(dtype=float)
    n, t = Y.shape
    rel = np.tile(years, n) - np.repeat(np.where(np.isin(entry, VAGUES), entry, np.inf), t)
    delays = [e for e in range(-4, 5) if e != -1]
    unit_dummies = np.repeat(np.eye(n), t, axis=0)
    year_dummies = np.tile(np.eye(t)[:, years != ANNEES[0]], (n, 1))
    delay_dummies = np.column_stack([rel == e for e in delays]).astype(float)
    X = np.hstack([unit_dummies, year_dummies, delay_dummies])
    beta = np.linalg.lstsq(X, Y.to_numpy(dtype=float).ravel(), rcond=None)[0][-len(delays):]
    coef = {e: float(b) if (rel == e).any() else None for e, b in zip(delays, beta)}
    return {"coefficients": {e: coef[e] for e in DELAIS if e != -1}, "mention": MENTION_CONTROLE}


def placebo(Y: pd.DataFrame, E: pd.Series, observed: float | None, n: int = N_TIRAGES, seed: int = SEED) -> dict:
    """Années d'entrée des vagues traitées permutées entre leurs priorités (témoins inchangés).

    `p` : part des tirages à effet calculable où |effet moyen après placebo| ≥ |effet observé|.
    """
    sample = echantillon(E).sort_values()
    Y, E = Y.loc[sample], E.loc[sample]
    treated = np.flatnonzero(E.isin(VAGUES).fillna(False).to_numpy(dtype=bool))
    years = E.iloc[treated].to_numpy(dtype=int)
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n):
        fake = E.copy()
        fake.iloc[treated] = rng.permutation(years)
        effet = aggregate(att_cells(Y, fake))["apres"]["effet"]
        if effet is not None:
            values.append(effet)
    keys = ("min", "q05", "mediane", "q95", "max")
    quantiles = np.percentile(values, [0, 5, 50, 95, 100]).tolist() if values else [None] * len(keys)
    p = None
    if observed is not None and values:
        p = float(np.mean(np.abs(values) >= abs(observed)))
    return {"p": p, "n": n, "resume": dict(zip(keys, quantiles))}


ECHECS = {"tendances_avant": "tendances avant l'entrée non parallèles",
          "effet_apres": "intervalle de l'effet après contenant 0",
          "placebos": "effet non distinguable des placebos (part de 5 % ou plus)"}


def decision_rule() -> dict:
    """Seuil « effet démontré » (spec § 6), fixé avant tout calcul ; `conditions` reprend ses points 1 à 3."""
    return {
        "texte": "L'effet est démontré si les trois conditions tiennent.",
        "conditions": [
            "Tendances avant : aucun intervalle à 95 % des délais e = −3, −2 n'exclut 0, et la moyenne des délais "
            "e ∈ {−3, −2} (le délai −1 vaut 0 par construction et n'entre pas dans cette moyenne ; choix de Claude) "
            "est inférieure en valeur absolue à la moitié de l'effet moyen après.",
            "Effet après : l'intervalle à 95 % de l'effet moyen après exclut 0.",
            f"Placebos : {N_TIRAGES} tirages où les années d'entrée des priorités traitées sont permutées au hasard entre "
            f"priorités (vagues conservées en effectif, graine {SEED}) ; part des tirages où |effet moyen après "
            "placebo| ≥ |effet observé| inférieure à 5 %.",
        ],
        "delais_avant": list(DELAIS_AVANT),
        "delais_apres": list(DELAIS_APRES),
        "rapport_avant_apres": 0.5,
        "seuil_placebo": 0.05,
        "n_tirages": N_TIRAGES,
        "graine": SEED,
        "min_temoins": MIN_TEMOINS,
        "comparaisons": "strictes",
        "si_echec": "Sinon : « effet non démontré », avec la condition qui échoue. Aucun réglage après coup ; "
                    "tout écart est une hypothèse nouvelle à faire valider.",
    }


def _excludes_zero(interval: dict) -> bool | None:
    """L'intervalle exclut-il 0 ? None sans intervalle : la condition qui en dépend échoue."""
    if interval["bas"] is None or interval["haut"] is None:
        return None
    return interval["bas"] > 0 or interval["haut"] < 0


def decide(rule: dict, est: dict, ci: dict, plac: dict) -> dict:
    """Applique le seuil de `rule` aux sorties de `estimate`, `bootstrap` et `placebo`.

    Comparaisons strictes. Une condition non testable (effet, intervalle ou part absents) est fausse.
    """
    after = est["apres"]["effet"]
    before = [e for e in rule["delais_avant"] if est["delais"][e]["estimable"]]
    parallel = False
    if before and after is not None:
        mean = sum(est["delais"][e]["effet"] for e in before) / len(before)
        parallel = (all(_excludes_zero(ci["delais"][e]) is False for e in before)
                    and abs(mean) < rule["rapport_avant_apres"] * abs(after))
    conditions = {
        "tendances_avant": parallel,
        "effet_apres": after is not None and _excludes_zero(ci["apres"]) is True,
        "placebos": after is not None and plac["p"] is not None and plac["p"] < rule["seuil_placebo"],
    }
    failed = [name for name, ok in conditions.items() if not ok]
    if after is None:            # rien à tester : aucun libellé d'échec ne s'applique
        decision = texte = INSUFFISANT
    elif failed:
        decision = NON_DEMONTRE
        texte = f"{decision} : " + " ; ".join(ECHECS[name] for name in failed)
    else:
        decision = texte = DEMONTRE
    return {"decision": decision, "conditions": conditions, "condition_echouee": failed, "texte": texte}
