"""Étalement des engagements pluriannuels sur leur période de financement (HF-99, statut « approuvée »).

Principe, fixé avant toute mesure : la série annuelle d'un dispositif doit représenter les montants qui portent sur
chaque année. Un projet européen de 4 ans compté en entier l'année de sa signature crée un pic artificiel l'année de
signature et un creux les années suivantes, alors que l'aide finance bien les 4 années.

Règle : pour les sources listées dans `config/fr/panel.yaml` (`etalement.sources`), une ligne qui porte `date_debut` et
`date_fin` (fin postérieure au début) est répartie entre les années civiles au prorata des jours couverts. La période
commence au plus tôt à la date de signature (`date_octroi`) : aucune part n'est placée avant l'année où l'aide était
connue, ce qui évite toute fuite d'information dans le test de fiabilité (un panel construit au 01/01/T ne voit, pour
les années <= T-1, que des aides signées au plus tard en T-1). Une ligne sans période exploitable garde son année.
Le montant total de chaque ligne est conservé exactement (test).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _periode(a: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series]:
    deb = pd.to_datetime(a["date_debut"], errors="coerce") if "date_debut" in a.columns else pd.Series(pd.NaT, index=a.index)
    fin = pd.to_datetime(a["date_fin"], errors="coerce") if "date_fin" in a.columns else pd.Series(pd.NaT, index=a.index)
    sig = pd.to_datetime(a["date_octroi"], errors="coerce") if "date_octroi" in a.columns else pd.Series(pd.NaT, index=a.index)
    deb = deb.where(sig.isna() | (deb >= sig), sig)          # jamais avant la signature
    ok = deb.notna() & fin.notna() & (fin > deb)
    return deb, fin, ok


def etaler(a: pd.DataFrame, sources) -> pd.DataFrame:
    """Renvoie une copie de `a` où les lignes étalables des `sources` sont remplacées par une ligne par année couverte,
    `montant_eur` réparti au prorata des jours. Colonne ajoutée `etalee` (booléen). Les autres colonnes sont recopiées."""
    a = a.copy()
    a["etalee"] = False
    sources = {str(s) for s in (sources or [])}
    if not sources or a.empty:
        return a
    cand = a["source"].astype("string").isin(sources).fillna(False)
    deb, fin, ok = _periode(a)
    sel = cand & ok
    if not sel.any():
        return a
    garde = a[~sel]
    e = a[sel].copy()
    d0, d1 = deb[sel], fin[sel]
    morceaux = []
    for an in range(int(d0.dt.year.min()), int(d1.dt.year.max()) + 1):
        lo = d0.clip(lower=pd.Timestamp(an, 1, 1))
        hi = d1.clip(upper=pd.Timestamp(an, 12, 31))
        jours = (hi - lo).dt.days + 1
        jours = jours.where(jours > 0, 0)
        if (jours > 0).any():
            m = e[jours > 0].copy()
            m["_jours"] = jours[jours > 0]
            m["annee"] = an
            morceaux.append(m)
    x = pd.concat(morceaux)
    tot = x.groupby(level=0)["_jours"].transform("sum")
    x["montant_eur"] = pd.to_numeric(x["montant_eur"], errors="coerce").astype(float) * x["_jours"] / tot
    x["etalee"] = True
    x = x.drop(columns="_jours")
    x["annee"] = x["annee"].astype(a["annee"].dtype) if str(a["annee"].dtype) != "object" else x["annee"]
    out = pd.concat([garde, x]).reset_index(drop=True)
    return out


def bilan(a: pd.DataFrame, sources) -> dict:
    """Part des lignes et des montants étalés par source (pour la Méthode et le rapport)."""
    sources = {str(s) for s in (sources or [])}
    _, _, ok = _periode(a)
    res = {}
    for s in sorted(sources):
        m = a["source"].astype("string") == s
        if not m.any():
            continue
        mt = pd.to_numeric(a.loc[m, "montant_eur"], errors="coerce").fillna(0.0)
        res[s] = {"lignes": int(m.sum()), "lignes_etalees": int((m & ok).sum()),
                  "part_montant_etale": float(mt[ok[m]].sum() / mt.sum()) if mt.sum() else float("nan")}
    return res
