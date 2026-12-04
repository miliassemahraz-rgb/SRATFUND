"""Segments d'entreprises par priorité (J6) : qui obtient aujourd'hui les aides alignées sur chaque priorité.

Base : liens entreprise × priorité de Q2 (signal « activité »), version publiée. Les personnes physiques
sont exclues et aucune sortie ne porte de nom ni de PIC : seulement des parts et des comptes agrégés.
"""
from __future__ import annotations

import pandas as pd

from ..config import PROCESSED, RESULTS

UE15 = {"AT", "BE", "DE", "DK", "ES", "FI", "FR", "IE", "IT", "LU", "NL", "PT", "SE", "EL", "GR"}
UE13 = {"BG", "CY", "CZ", "EE", "HR", "HU", "LT", "LV", "MT", "PL", "RO", "SI", "SK"}
COLS = ["priority_id", "segment", "part_contribution", "part_projets", "n_entreprises", "concentration_top10",
        "part_nouveaux", "part_concordant"]


def habitues(before: str = "2024-01-01") -> set[str]:
    """PIC présents dans un projet signé avant 2024 (participants et projets du stage CORDIS et F&T)."""
    st = PROCESSED / "stage"
    out = set()
    for s in ("cordis", "ft"):
        pp, pr = st / f"{s}_participants.parquet", st / f"{s}_projects.parquet"
        if not (pp.exists() and pr.exists()):
            continue
        p = pd.read_parquet(pp, columns=["project_id", "pic"])
        j = pd.read_parquet(pr, columns=["project_id", "signature_date"])
        old = set(j[j.signature_date.astype(str).str[:10] < before].project_id)
        out |= set(p[p.project_id.isin(old)].pic.dropna().astype(str))
    return out


def build_segments(cp: pd.DataFrame, companies: pd.DataFrame, old: set[str]) -> pd.DataFrame:
    co = companies[~companies.natural_person.fillna(False).astype(bool)][["pic", "country", "sme"]].copy()
    co["pic"] = co.pic.astype(str)
    cp = cp.assign(pic=cp.pic.astype(str))
    concord = set(map(tuple, cp[cp.signal == "appel"][["pic", "priority_id"]].to_numpy()))
    a = cp[cp.signal == "activité"].merge(co, on="pic", how="inner")
    a["concordant"] = [(p, q) in concord for p, q in zip(a.pic, a.priority_id)]
    a["nouveau"] = ~a.pic.isin(old)
    seg_of = {"pme": a.sme.fillna(False).astype(bool), "non_pme": ~a.sme.fillna(True).astype(bool),
              "ue15": a.country.isin(UE15), "ue13": a.country.isin(UE13),
              "nouvel_entrant": a.nouveau, "habitue": ~a.nouveau}
    for c in sorted(a.country.dropna().unique()):
        seg_of[c] = a.country == c
    tot = a.groupby("priority_id").agg(eur=("eur", "sum"), n=("n_projects", "sum"))
    rows = []
    for name, mask in seg_of.items():
        s = a[mask]
        for pid, g in s.groupby("priority_id"):
            if g.pic.nunique() == 0:
                continue
            eur = g.eur.sum()
            top = g.groupby("pic").eur.sum().nlargest(10).sum()
            rows.append({"priority_id": pid, "segment": name,
                         "part_contribution": eur / tot.eur[pid] if tot.eur[pid] > 0 else 0.0,
                         "part_projets": g.n_projects.sum() / tot.n[pid] if tot.n[pid] > 0 else 0.0,
                         "n_entreprises": int(g.pic.nunique()),
                         "concentration_top10": top / eur if eur > 0 else 1.0,
                         "part_nouveaux": float(g.drop_duplicates("pic").nouveau.mean()),
                         "part_concordant": float(g.concordant.mean())})
    return pd.DataFrame(rows, columns=COLS)


def segments(version: str) -> pd.DataFrame:
    q2 = RESULTS / "q2" / version
    cp = pd.read_parquet(q2 / "company_priorities.parquet")
    co = pd.read_parquet(q2 / "companies_summary.parquet", columns=["pic", "country", "sme", "natural_person"])
    return build_segments(cp, co, habitues())
