"""Assemblage du module exploratoire « lissage et groupes » (H-37).

Lit les entrées de C en lecture seule, calcule le lissage (SES, Holt amorti) et les groupes d'entreprises, écrit
parquet, CSV et meta dans `results/forecast/<version>/`, et vérifie que les fichiers de C n'ont pas bougé.
Ne modifie ni `backtest.json`, ni `VALIDATED`, ni `forecast.parquet`, ni `meta.json`.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

import pandas as pd

from ..config import RESULTS
from . import groupes as G
from . import lissage as L
from .lissage import HISTORIQUE_COURT, MENTION_COMPARAISON, MENTION_HORIZON2, NON_FINANCEE_2026  # noqa: F401  (réexportés)
from .segments import habitues

MENTION_EXPLORATOIRE = "exploratoire : non retenu par le test d'adoption"
MENTION_CAUSALITE = "un score n'établit pas de lien de cause à effet ; fiabilité non vérifiée par des humains"

HEADERS_LISSAGE = {
    "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité", "annees_financees": "Années financées",
    "statut": "Statut", "niveau_lisse_meur": "Niveau lissé (M€)", "ses_2027_meur": "SES 2027 (M€)",
    "holt_2027_meur": "Holt 2027 (M€)", "holt_2028_meur": "Holt 2028 (M€)", "mention_2028": "Mention 2028",
    "score_ses": "Score (SES 2027 moins 2026, échelle log)", "position": "Position (lissage simple SES)",
    "position_C": "Position selon C", "mention_comparaison": "Mention de comparaison", "mention_exploratoire": "Mention", "mention_causalite": "Avertissement"}
HEADERS_GROUPES = {
    "groupe": "Groupe", "effectif": "Entreprises", "mediane_n_projets": "Projets (médiane)",
    "mediane_montant_eur": "Contribution UE (médiane, €)", "mediane_n_priorites": "Priorités (médiane)",
    "mediane_part_bien_placees": "Part du montant sur priorités bien placées (médiane)", "part_pme": "Part de PME",
    "part_ue13": "Part UE-13", "part_nouveaux": "Part de nouveaux entrants",
    "priorites_principales": "Priorités principales",
    "part_montant_bien_placees": "Part du montant sur priorités bien placées (groupe)",
    "mention_exploratoire": "Mention", "mention_causalite": "Avertissement"}
HEADERS_FIABILITE = {"cible": "Année cible", "methode": "Méthode", "type": "Type", "mesure": "Mesure",
                     "valeur": "Valeur", "n_base": "Priorités évaluées"}


def protected(version: str) -> list[Path]:
    f = RESULTS / "forecast"
    return [f / "backtest.json", f / "VALIDATED", f / version / "forecast.parquet", f / version / "meta.json"]


def fingerprints(paths) -> dict[str, str]:
    out = {}
    for p in paths:
        p = Path(p)
        out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else "absent"
    return out


def _read_inputs(version: str) -> dict:
    tax = json.loads((RESULTS / "taxonomy" / "v1" / "taxonomy.json").read_text(encoding="utf-8"))
    names = {p["priority_id"]: p["name_fr"] for p in tax["priorities"]}
    q2 = RESULTS / "q2" / "v1"
    return {"P": L.panel(index=list(names)),
            "fc": pd.read_parquet(RESULTS / "forecast" / version / "forecast.parquet"),
            "cp": pd.read_parquet(q2 / "company_priorities.parquet"),
            "co": pd.read_parquet(q2 / "companies_summary.parquet",
                                  columns=["pic", "country", "sme", "natural_person", "n_projects",
                                           "eu_contribution_eur"]),
            "old": habitues(), "names": names}


def _mentions(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["mention_exploratoire"] = MENTION_EXPLORATOIRE
    df["mention_causalite"] = MENTION_CAUSALITE
    return df


def _csv(df: pd.DataFrame, headers: dict, path: Path) -> None:
    df[list(headers)].rename(columns=headers).to_csv(path, index=False, encoding="utf-8-sig")


def build(run, version: str, c_scores=None, inputs=None) -> dict:
    before = fingerprints(protected(version))
    if not (RESULTS / "forecast" / version / "forecast.parquet").exists():
        raise RuntimeError(f"forecast.parquet absent pour la version {version} : lancer d'abord `forecast`")
    inp = inputs if inputs is not None else _read_inputs(version)
    P, fc, names = inp["P"], inp["fc"], inp["names"]

    params = L.tune(P.loc[L.eligible(P, 2026)].to_numpy())
    lissage = _mentions(L.lissage_table(P, params, fc[fc.horizon == "2027-2028"], names))
    fiab, info = L.fiabilite(P, c_scores or L.c_scores_backtest)

    bien = set(fc[(fc.horizon == "2027-2028") & fc.tendance.isin(["forte hausse", "hausse"])].priority_id)
    F = G.company_features(inp["cp"], inp["co"], inp["old"], bien)
    k, labels, sil = G.choose_k(G.standardize(F))
    cp_act = inp["cp"][inp["cp"]["signal"] == "activité"]
    groupes, ginfo = G.group_table(F, labels, cp_act, bien, names)
    groupes = _mentions(groupes)

    out = RESULTS / "forecast" / version
    lissage.to_parquet(out / "lissage.parquet", index=False)
    groupes.to_parquet(out / "groupes_entreprises.parquet", index=False)
    _csv(lissage, HEADERS_LISSAGE, out / "lissage.csv")
    _csv(groupes, HEADERS_GROUPES, out / "groupes_entreprises.csv")
    _csv(fiab, HEADERS_FIABILITE, out / "lissage_fiabilite.csv")

    meta = {
        "version": version, "run_id": getattr(run, "id", None), "date": date.today().isoformat(),
        "parametres": params, "plis": {str(c): v for c, v in info["plis"].items()},
        "plis_omis": {str(c): v for c, v in info["plis_omis"].items()},
        "k": int(k), "silhouettes": {str(c): float(v) for c, v in sil.items()},
        "effectif_entreprises": int(len(F)), "entreprises_non_publiees": ginfo["entreprises_non_publiees"],
        "groupes_fusionnes": ginfo["groupes_fusionnes"],
        "priorites_prevues": int((lissage.statut != HISTORIQUE_COURT).sum()),
        "priorites_classees": int((lissage.statut == "prévue").sum()),
        "priorites_non_financees_2026": int((lissage.statut == NON_FINANCEE_2026).sum()),
        "priorites_historique_court": int((lissage.statut == HISTORIQUE_COURT).sum()),
        "mentions": {"exploratoire": MENTION_EXPLORATOIRE, "causalite": MENTION_CAUSALITE,
                     "horizon2": MENTION_HORIZON2, "comparaison": MENTION_COMPARAISON, "historique_court": HISTORIQUE_COURT},
        "empreintes": before,
    }
    after = fingerprints(protected(version))
    if after != before:
        raise RuntimeError("empreintes des fichiers de C modifiées : " +
                           ", ".join(k_ for k_ in before if before[k_] != after.get(k_)))
    (out / "lissage_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str),
                                           encoding="utf-8")
    return {"lissage": lissage, "groupes": groupes, "fiabilite": fiab, "meta": meta}
