"""Contrôle des ruptures de série dans l'historique (HF-91) : un changement de périmètre entre deux années d'une même source
(ou d'un même dispositif) se voit à un saut de volume. `detecter` signale, par source et par dispositif, les années où le
montant annuel est multiplié ou divisé par plus de `seuil_ratio` par rapport à l'année précédente (les deux montants étant
supérieurs à `montant_min`, ou l'un d'eux), jusqu'à la dernière année complète. Le contrôle ne retire rien : les années
retenues en rupture manifeste sont listées dans `config/fr/panel.yaml` (`annees_exclues`) avec leur justification.
Aucune donnée individuelle : des totaux par source et dispositif.
"""
from __future__ import annotations

import pandas as pd


def _sauts(g: pd.Series, seuil_ratio: float, montant_min: float, derniere_annee: int) -> list[dict]:
    out = []
    for cle, s in g.groupby(level=0):
        s = s.droplevel(0).sort_index()
        for an in s.index:
            if an > derniere_annee or (an - 1) not in s.index:
                continue
            a, b = float(s[an - 1]), float(s[an])
            if max(a, b) < montant_min:
                continue
            ratio = (b / a) if a > 0 else float("inf")
            if ratio > seuil_ratio:
                out.append({"cle": str(cle), "annee": int(an), "avant_eur": a, "apres_eur": b, "ratio": ratio, "sens": "hausse"})
            elif ratio < 1 / seuil_ratio:
                out.append({"cle": str(cle), "annee": int(an), "avant_eur": a, "apres_eur": b,
                            "ratio": ratio, "sens": "baisse"})
    return out


def detecter(aides: pd.DataFrame, seuil_ratio: float, montant_min: float, derniere_annee: int) -> dict:
    """{"sources": [...], "dispositifs": [...]} : sauts de montant annuel d'une année à la suivante."""
    a = aides[["source", "dispositif_id", "annee", "montant_eur"]].copy()
    a["annee"] = pd.to_numeric(a["annee"], errors="coerce")
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    a = a.dropna(subset=["annee"])
    a["annee"] = a["annee"].astype(int)
    src = a.groupby(["source", "annee"])["montant_eur"].sum()
    dis = a.groupby(["dispositif_id", "annee"])["montant_eur"].sum()
    return {"sources": _sauts(src, seuil_ratio, montant_min, derniere_annee),
            "dispositifs": _sauts(dis, seuil_ratio, montant_min, derniere_annee)}


def bilan_origines(panel_builder, cibles: list[int]) -> dict[int, dict]:
    """Par origine (année cible T, panel à `as_of` = 1er janvier T) : nombre de dispositifs à l'apprentissage (dernière année
    complète = T - 1) et nombre de dispositifs testés (au moins `min_annees_completes` années depuis le premier montant)."""
    from datetime import date

    from frstrat.forecast import baselines
    out = {}
    for T in cibles:
        p = panel_builder(date(T, 1, 1))
        h = baselines.historique(p[p["complete"].astype(bool) & (p["annee"] <= T - 1)], T - 1)
        out[int(T)] = {"dispositifs_apprentissage": int(len(h)), "testes": int(h["teste"].sum())}
    return out
