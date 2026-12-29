"""Effet de l'entrée d'une priorité dans un document phare sur le budget de ses appels (H-38).

Spec : docs/superpowers/specs/2026-12-29-causalite-design.md. Méthode : estimation par vague d'entrée
(Callaway et Sant'Anna). Il s'agit d'une estimation causale sous hypothèses (tendances parallèles, pas
d'autre changement simultané propre aux priorités entrées). Fonctions pures numpy/pandas : ce module
contient les constantes, l'année d'entrée de chaque priorité, le panneau du résultat et les effets
par vague et par délai.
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
