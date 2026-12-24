"""Expérience « nowcast » (HF-86, statut proposé) : prise en compte du montant partiel de l'année en cours.

Variante `ridge_contraint_relatif_nowcast` du ridge à signes cohérents relatif au niveau propre : une variable de plus,
`ecart_nowcast` = log1p(partiel / part attendue) − log1p(moyenne propre), où
- `partiel` = montants attribués dans l'année jusqu'à une DATE DE COUPE (mois, jour) identique pour chaque année ;
- `part attendue` = part habituelle du montant annuel déjà attribuée à cette date, estimée pour la source principale du
  dispositif sur les années COMPLÈTES antérieures seulement (saisonnalité intra-annuelle des dates d'attribution).
Sans dates d'attribution pour la source (ou saisonnalité non estimable, ou part attendue trop faible), la variable est
manquante et la variante se replie sur le modèle de base, dispositif par dispositif.

Biais à connaître : la date d'attribution n'est pas la date de publication. Les montants attribués avant la coupe ne sont
connus qu'avec retard ; le test glissant retient donc comme coupe la date de la collecte MOINS un retard prudent
(`retard_publication_jours`) : c'est un réglage, non une mesure (une seule collecte datée, le retard réel de publication
n'est pas estimable), et le test reste optimiste pour une source qui publie plus tard encore.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

import numpy as np
import pandas as pd

VARIANTE = "ridge_contraint_relatif_nowcast"
BASE = "ridge_contraint_relatif"
COLONNE = "ecart_nowcast"


def preparer(aides: pd.DataFrame, exclure) -> pd.DataFrame:
    """Aides utiles à la saisonnalité : colonnes `source`, `dispositif_id`, `annee`, `date` (NaT si absente), `montant`."""
    a = aides[~aides["source"].astype("string").isin(list(exclure))]
    return pd.DataFrame({"source": a["source"].astype(str).to_numpy(), "dispositif_id": a["dispositif_id"].astype(str).to_numpy(),
                         "annee": pd.to_numeric(a["annee"], errors="coerce").to_numpy(),
                         "date": pd.to_datetime(a["date_octroi"], errors="coerce").to_numpy(),
                         "montant": pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0).to_numpy()})


def coupe(date_reference: date, retard_jours: int) -> tuple[int, int]:
    """(mois, jour) de la date de coupe : date de référence moins le retard de publication prudent."""
    d = date_reference - timedelta(days=int(retard_jours))
    return d.month, d.day


def date_coupe(annee: int, mj: tuple[int, int]) -> date:
    m, j = mj
    return date(annee, m, min(j, calendar.monthrange(annee, m)[1]))


def parts_saison(a: pd.DataFrame, annee_max: int, mj, annee_min: int, min_annees: int,
                 derniere_complete: dict | None = None) -> dict[str, float]:
    """Part du montant annuel déjà attribuée à la coupe, par source : somme sur les années complètes d'`annee_min` à
    `annee_max` (bornées par `derniere_complete[source]`) du montant daté <= coupe, rapportée au montant annuel total
    (lignes sans date comprises). `mj` : (mois, jour) ou dict source -> (mois, jour). Une source est absente si elle a
    moins de `min_annees` années datées ou un total nul : la variable est alors manquante (repli sur le modèle de base)."""
    derniere_complete = derniere_complete or {}
    out = {}
    for src, g in a.groupby("source"):
        borne = min(annee_max, int(derniere_complete.get(src, annee_max)))
        mj_s = mj.get(src) if isinstance(mj, dict) else mj
        if mj_s is None:
            continue
        num = den = 0.0
        n = 0
        for an, h in g[(g["annee"] >= annee_min) & (g["annee"] <= borne)].groupby("annee"):
            if h["date"].isna().all():
                continue
            tot = float(h["montant"].sum())
            if tot <= 0:
                continue
            c = pd.Timestamp(date_coupe(int(an), mj_s))
            num += float(h.loc[h["date"] <= c, "montant"].sum())
            den += tot
            n += 1
        if n >= min_annees and den > 0:
            out[src] = num / den
    return out


def partiels(a: pd.DataFrame, annee: int, mj, coupes: dict | None = None) -> pd.Series:
    """Montant attribué par dispositif dans `annee` jusqu'à la coupe (date de coupe de l'année ; `coupes` : date limite
    propre à une source, jamais dépassée : en production, la date de la donnée la plus récente de la source)."""
    g = a[(a["annee"] == annee) & a["date"].notna()]
    lim = pd.Timestamp(date_coupe(annee, mj))
    seuil = pd.Series(lim, index=g.index)
    for src, d in (coupes or {}).items():
        if d is not None:
            m = g["source"] == src
            seuil = seuil.where(~m, min(lim, pd.Timestamp(d)))
    return g[g["date"] <= seuil].groupby("dispositif_id")["montant"].sum()


def ecart(partiel, part, moy, part_min: float) -> float:
    """log1p(partiel / part attendue) − log1p(moyenne propre) ; NaN sans partiel, saisonnalité exploitable ou moyenne."""
    if part is None or not np.isfinite(part) or part < part_min or moy is None or not np.isfinite(moy) \
            or partiel is None or not np.isfinite(partiel):
        return float("nan")
    if partiel / part < -1 or moy < -1:     # partiel net négatif (annulations) : logarithme non défini
        return float("nan")
    return float(np.log1p(partiel / part) - np.log1p(moy))


# ---------------------------------------------------------------------------------------------------------------
# Ajustement de la variante

def _contexte(panel: pd.DataFrame, par: dict):
    from frstrat import panel as pn
    return int(panel["annee"].min()), (pn.load_reglages().get("complete") or {})


def ajuster(panel: pd.DataFrame, base_year: int, a: pd.DataFrame, mj, par: dict, coupes: dict | None = None):
    """Ajuste le ridge à signes cohérents avec la variable `ecart_nowcast` sur les paires (t, t+1) complètes avec t+1 <=
    `base_year` dont l'écart est calculable (partiel de t+1 simulé à la même coupe), puis calcule l'écart des dispositifs à
    prévoir (partiel de `base_year + 1`). `coupes` : en production, date de la dernière donnée de chaque source (la coupe de
    la source ne la dépasse jamais ; la part attendue est alors celle de cette date).

    Renvoie (modèle ou None s'il y a moins de `min_paires` paires, X de prévision indexé par dispositif avec la colonne
    `ecart_nowcast`, nombre de paires d'apprentissage)."""
    from frstrat.forecast import features, models
    nw, md = par["nowcast"], par["modeles_dispositifs"]
    annee_min, complete = _contexte(panel, par)
    src = panel.drop_duplicates("dispositif_id").set_index("dispositif_id")["source_principale"].astype(str).to_dict()
    part = parts_saison(a, base_year, mj, annee_min, nw["min_annees_saison"], complete)
    X, y = features.paires(panel, base_year, md["borne_croissance_log"], "propre")
    cache: dict[int, pd.Series] = {}

    def pt(an):
        if an not in cache:
            cache[an] = partiels(a, an, mj)
        return cache[an]
    X = X.copy()
    X[COLONNE] = [ecart(pt(int(t) + 1).get(d, 0.0), part.get(src.get(d)), m, nw["part_saison_min"])
                  for d, t, m in zip(X["dispositif_id"], X["annee"], X["moy_propre"])]
    ok = X[COLONNE].notna().to_numpy()
    modele = None
    if ok.sum() >= md["min_paires"]:
        modele = models.RidgeContraint(par, (*features.COLONNES_PROPRE, COLONNE)).fit(X[ok].reset_index(drop=True),
                                                                                       y[ok].reset_index(drop=True))
    xp = features.a_predire(panel, base_year).copy()
    mj_pred = mj
    if coupes:
        mj_pred = {s: ((min(date_coupe(base_year + 1, mj), d)).month, (min(date_coupe(base_year + 1, mj), d)).day)
                   for s, d in coupes.items() if d is not None}
        part_p = parts_saison(a, base_year, mj_pred, annee_min, nw["min_annees_saison"], complete)
    else:
        part_p = part
    ptp = partiels(a, base_year + 1, mj, coupes)
    xp[COLONNE] = [ecart(ptp.get(d, 0.0), part_p.get(src.get(d)), m, nw["part_saison_min"])
                   for d, m in zip(xp.index, xp["moy_propre"])]
    return modele, xp, int(ok.sum())
