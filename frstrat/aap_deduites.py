"""Éditions déduites d'appels à projets, côté stratégie (avenant v2, D7 et Task C7).

Quand aucune source officielle ne liste les éditions d'un dispositif, on les déduit des dates d'octroi de ses aides :
pour chaque dispositif, les dates d'octroi triées forment une nouvelle « vague » dès que l'écart avec l'aide
précédente dépasse `ecart_jours` (60 par défaut). Une vague = une édition déduite (`origine = deduite`), aux dates
approximatives : `date_ouverture` = première date d'octroi de la vague, `date_cloture` = dernière ; `budget_eur` =
somme des montants octroyés ; `annee` = année de la première date.

Règles :
- sources écartées : `minimis` (une seule année de couverture, décision J0) ; dispositifs catch-all `autre:<source>`
  (non comparables : un regroupement de programmes sans rapport) ;
- une vague de plus de 366 jours (aides octroyées sans interruption, programme « au fil de l'eau ») est découpée par
  année civile : une édition par année (HF-37) ;
- source sans date d'octroi (`fonds_vert`, `fts_fr`) : une édition par (dispositif, année), dates NA ; les aides sans
  date d'un dispositif daté ne créent une édition que pour une année qu'aucune vague datée ne couvre ;
- `aap_id` = `deduite:<dispositif>:<année>:<rang de la vague dans l'année>` (rang chronologique, 1, 2...) : stable
  tant que les dates d'octroi passées ne changent pas ;
- `financeur` = opérateur du référentiel (`config/fr/dispositifs.yaml`), `famille` = celle du dispositif ; pour un
  dispositif régional (`reg<code>:<slug>`, ajouté au référentiel par `dispositifs.etendre`) : `financeur` = « Région
  <nom> » et `region_code` = code de la Région qui attribue (HF-65).
Fonction pure : aucune lecture de fichier hors paramètres, aucun nom ni SIREN conservé (les colonnes de bénéficiaires
ne sont pas lues).
"""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from frstrat import dispositifs as _disp
from frstrat.schema import AAP_COLUMNS, validate

ECART_JOURS = 60
EXCLURE_SOURCES = ("minimis",)


def _numerotation_vagues(dates: pd.Series, ecart_jours: int) -> pd.Series:
    """Numéro de vague (0, 1, ...) de chaque date triée ; coupe par année civile une vague de plus d'un an."""
    d = dates.sort_values()
    vague = (d.diff().dt.days > ecart_jours).cumsum()
    debut, fin = d.groupby(vague).transform("min"), d.groupby(vague).transform("max")
    longue = (fin - debut).dt.days > 366
    cle = vague * 10_000 + np.where(longue, d.dt.year, 0)
    return pd.Series(pd.factorize(cle)[0], index=d.index)


def vagues(aides: pd.DataFrame, refs: list[dict] | None = None, ecart_jours: int = ECART_JOURS,
           exclure_sources=EXCLURE_SOURCES) -> pd.DataFrame:
    """Éditions déduites (table `aap`) à partir de la table `aides` (avec `dispositif_id` ; sinon rattachée aux `refs`)."""
    refs = refs if refs is not None else _disp.load()
    a = aides if "dispositif_id" in aides.columns else _disp.assign(aides, refs)
    refs = _disp.etendre(refs, a)
    a = a[~a["source"].isin(list(exclure_sources))]
    a = a[~a["dispositif_id"].astype("string").str.startswith("autre:", na=True)].copy()
    meta = {r["id"]: r for r in refs}
    a = a[a["dispositif_id"].isin(meta)]
    a["date_octroi"] = pd.to_datetime(a["date_octroi"], errors="coerce")
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce")
    lignes = []
    for disp, g in a.groupby("dispositif_id", sort=True):
        datees = g[g["date_octroi"].notna()]
        annees_couvertes: set[int] = set()
        if len(datees):
            num = _numerotation_vagues(datees["date_octroi"], ecart_jours)
            for _, v in datees.groupby(num.reindex(datees.index)):
                debut, fin = v["date_octroi"].min(), v["date_octroi"].max()
                annees_couvertes.update(range(debut.year, fin.year + 1))
                lignes.append((disp, g, v, debut, fin, int(debut.year)))
        sans = g[g["date_octroi"].isna() & g["annee"].notna()]
        for an, v in sans.groupby("annee"):
            if int(an) not in annees_couvertes:
                lignes.append((disp, g, v, pd.NaT, pd.NaT, int(an)))
    # numérotation des vagues dans l'année (chronologique)
    rows = []
    vus: dict[tuple[str, int], int] = {}
    for disp, g, v, debut, fin, an in sorted(lignes, key=lambda x: (x[0], x[5], x[3] if pd.notna(x[3]) else pd.Timestamp.max)):
        vus[(disp, an)] = vus.get((disp, an), 0) + 1
        rang = vus[(disp, an)]
        r = meta[disp]
        montants = v["montant_eur"]
        budget = max(float(montants.sum()), 0.0) if montants.notna().any() else float("nan")  # net négatif (HF-94) : 0
        sources = sorted(set(g["source"].astype(str)))
        shas = sorted(set(g["source_sha256"].dropna().astype(str))) if "source_sha256" in g.columns else []
        rows.append({
            "aap_id": f"deduite:{disp}:{an}:{rang}",
            "titre": f"{r['nom']} (édition déduite {an}" + (f", vague {rang})" if rang > 1 else ")"),
            "financeur": r.get("operateur") or sources[0], "programme": r["nom"], "famille": r["famille"],
            "dispositif_id": disp, "region_code": r.get("region_code"), "annee": an, "date_ouverture": debut, "date_cloture": fin, "budget_eur": budget,
            "statut": "clos", "origine": "deduite", "source": "deduite_" + sources[0],
            "source_url": "frstrat:aides:" + ",".join(sources),
            "source_sha256": hashlib.sha256("|".join(shas).encode()).hexdigest()})
    if not rows:
        return validate(pd.DataFrame({c: [] for c in ("aap_id", "titre", "financeur", "famille", "origine", "source",
                                                       "source_url", "source_sha256")}), AAP_COLUMNS, "aap")
    out = pd.DataFrame(rows)
    out["date_ouverture"] = out["date_ouverture"].astype("datetime64[ns]")
    out["date_cloture"] = out["date_cloture"].astype("datetime64[ns]")
    return validate(out, AAP_COLUMNS, "aap").reset_index(drop=True)
