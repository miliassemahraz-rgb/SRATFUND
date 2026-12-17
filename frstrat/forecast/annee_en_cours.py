"""Signal « année en cours déjà au-dessus de la prévision » (HF-85, statut proposé).

Le montant réalisé PARTIEL de l'année en cours (la dernière année du panel, incomplète) est comparé à la prévision publiée de
la même année (horizon 1 : l'année qui suit la dernière année complète) et à celle de l'année suivante. Le signal vaut
« simple » si le partiel atteint la prévision de l'année en cours, « fort » s'il atteint aussi celle de l'année suivante.
Il n'est émis que si la source principale du dispositif couvre une part suffisante de l'année : la date de la donnée la plus
récente de chaque source (`couverture_sources`) est publiée avec le signal. Le signal ne modifie ni les prévisions ni le
classement multicritère : c'est un avertissement de lecture, qui dit que la prévision est probablement sous-estimée.
"""
from __future__ import annotations

import calendar
import math
from datetime import date

import pandas as pd


def _fini(x) -> bool:
    return x is not None and not (isinstance(x, float) and math.isnan(x))


def couverture_sources(aides: pd.DataFrame, annee: int, as_of: date) -> dict[str, dict]:
    """Par source : date de la donnée la plus récente de `annee` (jamais postérieure à `as_of`) et part de l'année couverte
    (rang du jour dans l'année / nombre de jours). Source sans date d'attribution : les deux valent None."""
    a = aides[pd.to_numeric(aides["annee"], errors="coerce") == annee]
    jours = 366 if calendar.isleap(annee) else 365
    out = {}
    for src, g in a.groupby(a["source"].astype(str)):
        d = pd.to_datetime(g["date_octroi"], errors="coerce").dropna()
        d = d[(d.dt.year == annee) & (d <= pd.Timestamp(as_of))]
        if d.empty:
            out[src] = {"derniere_date": None, "couverture": None}
            continue
        dmax = d.max().date()
        out[src] = {"derniere_date": dmax, "couverture": dmax.timetuple().tm_yday / jours}
    for src in aides["source"].astype(str).unique():          # source sans aucune ligne de l'année : rien d'observé
        out.setdefault(src, {"derniere_date": None, "couverture": None})
    return dict(sorted(out.items()))


def signal(partiel, prev_courante, prev_suivante, couverture, par: dict) -> dict:
    """Drapeau de dépassement pour un dispositif. `par` : seuils (`seuil_depassement`, `seuil_depassement_fort`,
    `couverture_min`). Aucun signal sans couverture connue, sous la couverture minimale, sans partiel positif ou sans
    prévision de l'année en cours."""
    r1 = float(partiel) / prev_courante if _fini(partiel) and _fini(prev_courante) and prev_courante > 0 else float("nan")
    r2 = float(partiel) / prev_suivante if _fini(partiel) and _fini(prev_suivante) and prev_suivante > 0 else float("nan")
    ok = (_fini(couverture) and couverture >= par["couverture_min"] and _fini(partiel) and partiel > 0
          and _fini(r1) and r1 >= par["seuil_depassement"])
    niveau = None
    if ok:
        niveau = "fort" if _fini(r2) and r2 >= par["seuil_depassement_fort"] else "simple"
    return {"ratio_annee_en_cours": r1, "ratio_prevision_suivante": r2, "depassement": bool(ok), "niveau": niveau}


def synthese(prev: pd.DataFrame, couverture: dict, annee: int, par: dict) -> dict:
    """Résumé publié dans meta.json : sources (date la plus récente, couverture), nombre et liste des dispositifs signalés."""
    d = prev.drop_duplicates("dispositif_id")
    ids = sorted(d.loc[d["depassement_annee_en_cours"].astype(bool), "dispositif_id"].astype(str))
    forts = d.loc[d["niveau_depassement"] == "fort", "dispositif_id"]
    return {"statut": par.get("statut", "proposé"), "annee": annee, "n": len(ids), "n_forts": int(len(forts)), "ids": ids,
            "seuils": {k: par[k] for k in ("seuil_depassement", "seuil_depassement_fort", "couverture_min") if k in par},
            "sources": [{"source": s, "derniere_date": v["derniere_date"].isoformat() if v.get("derniere_date") else None,
                         "couverture": None if not _fini(v.get("couverture")) else round(float(v["couverture"]), 4)}
                        for s, v in couverture.items()]}
