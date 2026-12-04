"""Test sur le passé (J6) : information arrêtée au 31/12/2023, réglage sur 2025, mesure sur 2026.

La cible 2026 n'est lue qu'une fois les poids de A, l'alpha de B, le choix des fourchettes figés.
Les métriques 2026 sont rapportées telles quelles, même mauvaises.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import RESULTS
from .models import FEATURES, fit_b, growth_ref, metrics, relative_errors, score_a, target, tune_a
from .signals import normalise, signals

ASOF = "2023-12-31"
OUT = RESULTS / "forecast" / "backtest.json"
# Entrées sans lesquelles le test sur le passé n'a pas de sens (signaux 2021-2023 vides sinon).
INPUTS = {"liens_historiques": RESULTS / "q1" / "historique" / "links.parquet",
          "engagements_historiques": RESULTS / "taxonomy" / "v1" / "historique" / "commitments_assigned.parquet",
          "contexte": RESULTS / "forecast" / "context.parquet"}


def check_inputs() -> dict:
    """Refuse de tourner si une entrée manque ou est vide ; renvoie, pour chacune, lignes et empreinte."""
    out = {}
    for name, p in INPUTS.items():
        n = len(pd.read_parquet(p)) if p.exists() else 0
        if n == 0:
            raise RuntimeError(f"test sur le passé impossible : {name} absent ou vide ({p})")
        out[name] = {"chemin": str(p.relative_to(RESULTS.parent)) if p.is_relative_to(RESULTS.parent) else str(p),
                     "lignes": n, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()[:16]}
    return out


def _priorities() -> pd.DataFrame:
    tax = json.loads((RESULTS / "taxonomy" / "v1" / "taxonomy.json").read_text(encoding="utf-8"))
    return pd.DataFrame([{"priority_id": p["priority_id"], "domain_fr": p["domain_fr"]} for p in tax["priorities"]])


def _sig(asof: str) -> pd.DataFrame:
    return normalise(signals(asof)).set_index("priority_id")[FEATURES]


def keep_combination(comb: dict, a: dict) -> bool:
    """A+B n'est retenue que si elle bat A sur les deux métriques (appliqué aux métriques de réglage 2025)."""
    return bool(comb["spearman"] > a["spearman"] and comb["precision_top20"] > a["precision_top20"])


def panel(years=(2022, 2023)) -> pd.DataFrame:
    dom = _priorities().set_index("priority_id").domain_fr
    rows = []
    for n in years:
        s = _sig(f"{n - 1}-12-31")
        y = target(n).reindex(s.index).fillna(0.0)
        rows.append(s.assign(y=np.log1p(y / 1e6), year=n, domain_fr=s.index.map(dom)))
    return pd.concat(rows)


def run_backtest(run) -> dict:
    inputs = check_inputs()
    sig = _sig(ASOF)
    base = target(2023).reindex(sig.index).fillna(0.0)
    y25 = target(2025).reindex(sig.index).fillna(0.0)
    # --- réglage (2025 et années antérieures seulement) ---
    w = tune_a(sig, y25)
    model, alpha = fit_b(panel())
    a25 = score_a(sig, w)
    b25 = pd.Series(model.predict(sig[FEATURES].to_numpy(float)), index=sig.index)
    comb = lambda a, b: (a.rank(pct=True) + b.rank(pct=True)) / 2
    preds = {"A": a25, "B": b25, "A+B": comb(a25, b25)}
    ref = growth_ref(base, y25)          # croissances observées 2023 → 2025 (année de réglage)
    shrink = {k: max(0.0, metrics(p, y25)["spearman"]) for k, p in preds.items()}
    band = {}
    for k, p in preds.items():
        e = relative_errors(p, y25, base, ref, shrink[k])
        band[k] = tuple(float(x) for x in np.quantile(e, [0.1, 0.9])) if len(e) else (0.0, 0.0)
    m25 = {k: metrics(p, y25, base, band[k], ref, shrink[k]) for k, p in preds.items()}
    retained = keep_combination(m25["A+B"], m25["A"])     # choix figé sur 2025, avant de lire 2026
    frozen = {"poids_A": w, "alpha_B": alpha, "fourchettes_relatives": band, "retrait_vers_mediane": shrink}
    # --- mesure (2026, lue après le réglage) ---
    y26 = target(2026).reindex(sig.index).fillna(0.0)
    m26 = {k: metrics(p, y26, base, band[k], ref, shrink[k]) for k, p in preds.items()}
    res = {"asof": ASOF, "reglage": 2025, "mesure": 2026, **frozen,
           "coefficients_B": dict(zip(FEATURES, map(float, model.coef_))),
           "reglage_2025": m25, "mesure_2026": m26, "combinaison_retenue": retained,
           "choix_du_modele": "réglage 2025", "entrees": inputs,
           "modele_retenu": "A+B" if retained else "A",
           "n_priorites": int(len(sig)), "priorites_avec_budget_2026": int((y26 > 0).sum()),
           "run_id": run.id, "date": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
