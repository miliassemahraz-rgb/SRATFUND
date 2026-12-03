"""Assemblage des tables analytiques et rapport de couverture (part analysée, part exclue et raisons)."""
from __future__ import annotations

import pandas as pd

from .config import PROCESSED, settings

EU27 = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "EL", "GR", "HU", "IE", "IT", "LV", "LT",
        "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}


def build(calls: pd.DataFrame, projects: pd.DataFrame, parts: pd.DataFrame, fts: pd.DataFrame, run) -> dict:
    p = settings()["period"]
    start, end = p["start"], p["end"]
    cov = []

    def step(stage, total, kept, reason):
        cov.append({"étape": stage, "total": int(total), "retenus": int(kept), "exclus": int(total - kept),
                    "raison de l'exclusion": reason})

    # Appels : fenêtre 2024-2026, plus groupe témoin 2023 (H-06)
    calls = calls.copy()
    calls["window"] = calls.opening_date.map(lambda d: "témoin 2023" if d < start else
                                             ("2024-2026" if d <= end else "après 2026"))
    step("appels (topics) des 5 programmes ouverts depuis 2023", len(calls), (calls.window != "après 2026").sum(),
         "ouverture prévue après 2026")
    calls = calls[calls.window != "après 2026"]
    step("appels avec texte de description", len(calls), (calls.description.str.len() > 200).sum(),
         "description absente ou trop courte (< 200 caractères) : non classables")
    calls["has_text"] = calls.description.str.len() > 200

    # Projets signés dans la période ; programmes sans aucun projet collecté signalés explicitement
    for prog in ["HORIZON", "DIGITAL", "LIFE", "INNOVFUND", "EDF"]:
        if projects.empty or not (projects.programme == prog).any():
            cov.append({"étape": f"projets {prog}", "total": 0, "retenus": 0, "exclus": 0,
                        "raison de l'exclusion": "aucun projet collecté : source indisponible lors de la collecte "
                                                 "(voir le journal d'exécution) ; Q2 incomplet pour ce programme"})
    projects = projects.copy()
    projects["signature_date"] = projects.signature_date.fillna("").str[:10]
    in_p = projects.signature_date.between(start, end)
    step("projets des 5 programmes (CORDIS + F&T)", len(projects), in_p.sum(), "signés hors 2024-2026 ou sans date")
    projects = projects[in_p].copy()
    projects["topic_in_calls"] = projects.topic_id.isin(set(calls.topic_id))
    step("projets 2024-2026 rattachés à un appel collecté", len(projects), projects.topic_in_calls.sum(),
         "appel d'origine ouvert avant 2023 ou absent du portail (signal « appel d'origine » indisponible)")

    # Participants → entreprises (H-03, H-04, H-05)
    parts = parts[parts.project_id.isin(set(projects.project_id))].copy()
    step("participations aux projets 2024-2026", len(parts), (parts.activity_type == "PRC").sum(),
         "pas une entreprise (type d'activité différent de PRC)")
    comp = parts[parts.activity_type == "PRC"].copy()
    eu = comp.country.isin(EU27)
    step("participations d'entreprises", len(comp), eu.sum(), "entreprise établie hors UE-27")
    comp = comp[eu]
    step("participations d'entreprises UE-27 avec montant", len(comp), comp.eu_contribution_eur.notna().sum(),
         "contribution UE non renseignée : comptée en nombre de projets, pas en montant")

    companies = (comp.groupby("pic").agg(name=("name", "first"), country=("country", "first"),
                                         sme=("sme", "max"), n_projects=("project_id", "nunique"),
                                         eu_contribution_eur=("eu_contribution_eur", "sum"))
                 .reset_index())

    # Contrôle FTS (2024-2025) : montants FTS des entreprises vs CORDIS/F&T, par projet
    fts_check = {}
    if not fts.empty:
        g = fts[fts.contract_type == "Action Grant"]
        fts_check = {"lignes_subventions": int(len(g)), "avec_numero_projet": int(g.project_id.notna().sum()),
                     "projets_retrouves": int(g.project_id.isin(set(projects.project_id)).sum())}
        run.count("fts_check", fts_check)

    tables = {"calls": calls, "projects": projects, "participants": parts, "company_participations": comp,
              "companies": companies, "coverage": pd.DataFrame(cov), "fts": fts}
    for name, df in tables.items():
        if df is not None and not df.empty:
            df.to_parquet(PROCESSED / f"{name}.parquet", index=False)
            run.output(name, rows=len(df))
    return tables
