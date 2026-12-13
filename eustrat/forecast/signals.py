"""Signaux par priorité à une date de coupure `asof` (J6, modèle A et B).

Toutes les sources passent par `_load(asof)`, qui retire ce qui n'était pas connu à `asof` avant tout calcul :
- engagements (v1, historiques 2021-2023, budget 2028-2034) : date du texte ≤ asof ;
- liens Q1 (version publiée, v1, historique, programmation) : appels ouverts ≤ asof, sauf les appels
  programmés, gardés s'ils étaient connus à asof (programme de travail adopté ≤ asof, ou topic déjà observé
  sur le portail à asof) ;
- contexte Eurostat : années ≤ année(asof) − 1, car la valeur annuelle d'une année est publiée l'année suivante.
"""
from __future__ import annotations

import json
from datetime import date

import numpy as np
import pandas as pd

from ..config import PROCESSED, RESULTS
from .programme import MFF_DIR, PROG_DIR

WEIGHTS = {"programme_de_travail": 3, "orientations_politiques": 3, "communication": 2, "discours": 1}
HORIZON_MONTHS = {"court": 24, "moyen": 24}
NUM = ["pol_n", "pol_docs", "pol_pente", "pol_poids", "aide_budget", "aide_croissance", "aide_ecart",
       "prog_budget", "mff_poids", "eco", "soc", "geo", "prog_suivante"]
FAMILIES = {"économique": "eco", "social": "soc", "géopolitique": "geo"}


def _shift(asof: str, months: int) -> str:
    d = date.fromisoformat(asof)
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, 28)).isoformat() if d.day > 28 else date(y, m, d.day).isoformat()


def _read(p, cols=None):
    return pd.read_parquet(p, columns=cols) if p.exists() else pd.DataFrame(columns=cols or [])


def raw_sources(version: str | None = None) -> dict:
    """Toutes les sources, sans filtre de date (le filtre est fait par `_load`). `version` : résultats Q1 à lire
    (par défaut la version publiée ; la mise à jour mensuelle passe la version en cours, pas encore publiée)."""
    from ..sources.eurostat import config
    from ..versions import results_version
    from .assign import HIST_RESULTS
    from .history import HIST
    ccols = ["priority_id", "doc_id", "date", "doc_type"]
    com = pd.concat([_read(RESULTS / "taxonomy" / "v1" / "commitments_assigned.parquet", ccols),
                     _read(HIST_RESULTS / "commitments_assigned.parquet", ccols)], ignore_index=True)
    lcols = ["topic_id", "priority_id", "score", "category", "opening_date", "budget_eur", "programme"]
    parts = []
    for src, p in (("publiée", RESULTS / "q1" / (version or results_version())), ("v1", RESULTS / "q1" / "v1"),
                   ("historique", HIST), ("programmation", PROG_DIR)):
        d = _read(p / "links.parquet", lcols)
        parts.append(d.assign(source=src))
    links = pd.concat(parts, ignore_index=True).drop_duplicates(["topic_id", "priority_id"])
    observed = None
    if (PROG_DIR / "meta.json").exists():
        rid = json.loads((PROG_DIR / "meta.json").read_text()).get("run_id", "")   # AAAAMMJJT… : date d'observation
        observed = f"{rid[:4]}-{rid[4:6]}-{rid[6:8]}" if len(rid) >= 8 else None
    ctx_p = PROCESSED / "context.parquet"
    ctx = _read(ctx_p if ctx_p.exists() else RESULTS / "forecast" / "context.parquet")
    tax = json.loads((RESULTS / "taxonomy" / "v1" / "taxonomy.json").read_text(encoding="utf-8"))
    pri = pd.DataFrame([{"priority_id": p["priority_id"], "domain_fr": p["domain_fr"]} for p in tax["priorities"]])
    return {"commitments": com, "links": links, "context": ctx, "priorities": pri, "config": config(),
            "mff": _read(MFF_DIR / "commitments_assigned.parquet", ["priority_id", "date"]),
            "programmation_observed": observed}


def _known_programmed(links: pd.DataFrame, cfg: dict, asof: str, observed: str | None) -> tuple[pd.DataFrame, str | None]:
    """Appels ouverts après asof mais connus à asof : programme de travail adopté ≤ asof couvrant l'année
    d'ouverture, ou topic déjà publié sur le portail (programmation observée ≤ asof)."""
    fut = links[links.opening_date.astype(str).str[:10] > asof]
    keep, dates = [], []
    for r in fut.itertuples():
        y = int(str(r.opening_date)[:4])
        wps = [w["adopte"] for w in (cfg.get("programmes_de_travail") or {}).get(r.programme, [])
               if y in w["annees"] and w["adopte"] <= asof]
        if wps:
            keep.append(True)
            dates.append(max(wps))
        elif getattr(r, "source", None) == "programmation" and observed and observed <= asof:
            keep.append(True)
            dates.append(observed)
        else:
            keep.append(False)
    return fut[pd.Series(keep, index=fut.index, dtype=bool)], (max(dates) if dates else None)


def _load(asof: str, raw: dict) -> dict:
    com = raw["commitments"]
    com = com[com.priority_id.notna() & (com.date.astype(str).str[:10] <= asof)]
    links = raw["links"]
    past = links[links.opening_date.astype(str).str[:10] <= asof]
    prog, prog_date = _known_programmed(links, raw["config"], asof, raw.get("programmation_observed"))
    ctx = raw["context"]
    ctx = ctx[ctx.year.astype(int) <= int(asof[:4]) - 1]
    mff = raw["mff"]
    mff = mff[mff.priority_id.notna() & (mff.date.astype(str).str[:10] <= asof)]
    return {"commitments": com, "links": past, "programmed": prog, "prog_date": prog_date, "context": ctx,
            "mff": mff, "priorities": raw["priorities"], "config": raw["config"]}


def next_window(w: pd.DataFrame, asof: str) -> pd.DataFrame:
    """Lignes dont l'appel ouvre dans la fenêtre glissante (asof, asof + 12 mois] ; au 31/12/o, l'année o+1."""
    od = w.opening_date.astype(str).str[:10]
    return w[(od > asof) & (od <= plus_one_year(asof))]


def plus_one_year(asof: str) -> str:
    """asof + 12 mois, jour conservé (31/12/o → 31/12/o+1 ; 29/02 → 28/02). `_shift` ramène les jours > 28 au 28 :
    il n'est pas employé ici, la fenêtre doit couvrir toute l'année o+1 au 31/12/o."""
    d = date.fromisoformat(asof)
    try:
        return d.replace(year=d.year + 1).isoformat()
    except ValueError:
        return d.replace(year=d.year + 1, day=28).isoformat()


def _weighted(links: pd.DataFrame) -> pd.DataFrame:
    """Budget d'un appel réparti entre ses priorités liées au prorata des scores (comme Q1), liens déclinés."""
    l = links[links.category != "non décliné"].copy()
    l["w"] = (l.budget_eur.astype(float).fillna(0) * l.score.astype(float)
              / l.groupby("topic_id").score.transform("sum").astype(float))
    return l[l.category == "décliné"]


def context_signal(ctx: pd.DataFrame, cfg: dict, asof: str) -> tuple[dict, dict]:
    """z par indicateur : sens × (dernière valeur connue − moyenne des 3 années précédentes) / écart-type."""
    ctx = ctx[ctx.year.astype(int) <= int(asof[:4]) - 1]
    out, used = {}, {}
    for ind in cfg["indicateurs"]:
        s = ctx[ctx.indicator == ind["id"]].sort_values("year")
        if len(s) < 4:
            continue
        last, prev = s.iloc[-1], s.iloc[-4:-1]
        sd = s.value.std()
        out[ind["id"]] = float(ind["sens"] * (last.value - prev.value.mean()) / sd) if sd and sd > 0 else 0.0
        used[ind["id"]] = f"{int(last.year)}-12-31"
    return out, used


def signals(asof: str, horizon: str = "court", raw: dict | None = None) -> pd.DataFrame:
    d = _load(asof, raw if raw is not None else raw_sources())
    pri = d["priorities"]
    res = pri[["priority_id"]].copy().set_index("priority_id")
    start = _shift(asof, -24)
    com = d["commitments"]
    c24 = com[com.date.astype(str).str[:10] > start]
    res["pol_n"] = c24.groupby("priority_id").size()
    res["pol_docs"] = c24.groupby("priority_id").doc_id.nunique()
    res["pol_poids"] = c24.assign(w=c24.doc_type.map(WEIGHTS).fillna(1)).groupby("priority_id").w.sum()
    edges = [_shift(asof, -6 * k) for k in (4, 3, 2, 1, 0)]
    sem = pd.DataFrame({f"s{i}": c24[(c24.date.astype(str).str[:10] > edges[i]) &
                                     (c24.date.astype(str).str[:10] <= edges[i + 1])].groupby("priority_id").size()
                        for i in range(4)}).reindex(res.index).fillna(0)
    res["pol_pente"] = np.polyfit(np.arange(4), sem.to_numpy().T, 1)[0] if len(sem) else 0.0
    w = _weighted(d["links"])
    od = w.opening_date.astype(str).str[:10]
    b1 = w[od > _shift(asof, -12)].groupby("priority_id").w.sum()
    b0 = w[(od > _shift(asof, -24)) & (od <= _shift(asof, -12))].groupby("priority_id").w.sum()
    res["aide_budget"] = b1
    res = res.astype(float).fillna(0.0)
    b0 = b0.reindex(res.index).astype(float).fillna(0.0)
    res["aide_croissance"] = np.log1p(res.aide_budget / 1e6) - np.log1p(b0 / 1e6)
    pct = lambda s: s.rank(pct=True).where(s > 0, 0.0)          # 0 pour une priorité sans donnée
    res["aide_ecart"] = pct(res.pol_n) - pct(res.aide_budget)
    prog = _weighted(d["programmed"])
    prog = prog[prog.opening_date.astype(str).str[:10] <= _shift(asof, HORIZON_MONTHS[horizon])]
    res["prog_budget"] = prog.groupby("priority_id").w.sum().reindex(res.index).fillna(0)
    # H-33 : appels programmés connus à asof qui ouvrent dans les 12 mois suivants (asof, asof + 12 mois] (au 31/12/o :
    # l'année o+1 seule), rapportés aux aides des 12 derniers mois
    nxt = next_window(_weighted(d["programmed"]), asof)
    prog_next = nxt.groupby("priority_id").w.sum().reindex(res.index).astype(float).fillna(0.0)
    res["prog_suivante"] = np.log1p(prog_next / 1e6) - np.log1p(res.aide_budget.astype(float) / 1e6)
    res["mff_poids"] = (d["mff"].groupby("priority_id").size().reindex(res.index).fillna(0)
                        if horizon == "moyen" else 0.0)
    z, used = context_signal(d["context"], d["config"], asof)
    dom = pri.set_index("priority_id").domain_fr
    for fam, col in FAMILIES.items():
        inds = [i for i in d["config"]["indicateurs"] if i["famille"] == fam and i["id"] in z]
        res[col] = [float(np.mean([z[i["id"]] for i in inds if dom[p] in i["domaines"]] or [0.0]))
                    for p in res.index]
    res = res[NUM].astype(float).fillna(0.0)
    res["prog_suivante_eur"] = prog_next          # brut (hors NUM, non normalisé) : appels connus de la fenêtre
    mx = lambda s: str(s.astype(str).str[:10].max()) if len(s) else None
    sources = {"politique": mx(c24.date), "aides": mx(w.opening_date), "programmation": d["prog_date"],
               "contexte": max(used.values()) if used else None,
               "mff": mx(d["mff"].date) if horizon == "moyen" else None}
    res["sources"] = [dict(sources) for _ in range(len(res))]
    return res.reset_index()


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Rangs centiles sur l'ensemble des priorités ; 0 pour une colonne constante."""
    out = df.copy()
    for c in NUM:
        if c in out:
            s = out[c].astype(float)
            out[c] = s.rank(pct=True) if s.nunique() > 1 else 0.0
    return out


def next_year_coverage(asof: str, raw: dict | None = None) -> dict:
    """Part de l'année suivante déjà couverte par des appels connus à asof : budget pondéré (liens déclinés) des
    appels connus qui ouvrent dans (asof, asof + 12 mois], rapporté aux aides des 12 derniers mois (aide_budget),
    au total et par programme. Un programme financé sur les 12 derniers mois sans aucun appel connu dans la fenêtre
    est listé (son programme de travail couvrant l'année suivante est-il adopté à asof ?)."""
    d = _load(asof, raw if raw is not None else raw_sources())
    nxt = next_window(_weighted(d["programmed"]), asof)
    w = _weighted(d["links"])
    cur = w[w.opening_date.astype(str).str[:10] > _shift(asof, -12)]
    a, b = nxt.groupby("programme").w.sum(), cur.groupby("programme").w.sum()
    year = int(asof[:4]) + 1                     # année suivante (celle des programmes de travail)
    wps = d["config"].get("programmes_de_travail") or {}
    part = lambda x, y: float(x / y) if y > 0 else None
    progs = {}
    for p in sorted(set(a.index) | set(b.index)):
        x, y = float(a.get(p, 0.0)), float(b.get(p, 0.0))
        progs[p] = {"appels_connus_eur": x, "aides_12_mois_eur": y, "part": part(x, y),
                    "programme_de_travail_adopte": any(year in wp["annees"] and wp["adopte"] <= asof
                                                       for wp in wps.get(p, []))}
    tot_a, tot_b = float(nxt.w.sum()), float(cur.w.sum())
    return {"asof": asof, "fenetre": {"apres": asof, "jusqu_au": plus_one_year(asof)}, "annee_suivante": year,
            "appels_connus_eur": tot_a, "aides_12_mois_eur": tot_b, "part": part(tot_a, tot_b),
            "par_programme": progs,
            "programmes_sans_appels_publies": [p for p, v in progs.items()
                                               if v["aides_12_mois_eur"] > 0 and v["appels_connus_eur"] == 0]}


def r_inputs(asof: str, raw: dict | None = None) -> dict:
    """Entrées de R à asof, toutes connues à asof : appels connus de la fenêtre par priorité, aides des 12 derniers
    mois par priorité et par programme (liens déclinés), κ_p lu dans `next_year_coverage` (None : programme sans
    aide sur douze mois)."""
    raw = raw if raw is not None else raw_sources()
    d = _load(asof, raw)
    connus = next_window(_weighted(d["programmed"]), asof).groupby("priority_id").w.sum().astype(float)
    w = _weighted(d["links"])
    od = w.opening_date.astype(str).str[:10]
    w = w[(od > _shift(asof, -12)) & (od <= asof)]
    aides_ip = w.pivot_table(index="priority_id", columns="programme", values="w", aggfunc="sum",
                             fill_value=0.0).astype(float)
    cov = next_year_coverage(asof, raw)["par_programme"]
    return {"connus": connus, "aides_ip": aides_ip, "kappa_p": {p: v["part"] for p, v in cov.items()}}
