"""Test sur le passé (J6, refonte) : croissance des aides à un an, plis glissants, références naïves.

Pour chaque année d'origine o, l'information est arrêtée au 31/12/o et la cible est la croissance des aides
déclinées de o à o+1, mesurée sur les priorités financées en o. Choix du modèle par validation à origine glissante
sur o = 2021 à 2024 (cibles 2022 à 2025) : le pli o est prédit avec les seuls plis antérieurs (A évalué sur
2022-2024, B et A+B sur 2023-2024) ; puis réajustement sur les quatre plis et mesure finale sur o = 2025 (cible 2026). La règle d'affichage est écrite sur disque avant
toute lecture de 2026, et les métriques 2026 sont rapportées telles quelles, même mauvaises.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import RESULTS
from . import models as M
from .models import FEATURES, FEATURES_B_GROWTH, fit_b_growth, growth_metrics, growth_ref, score_a, tune_a_growth
from .signals import normalise, signals

TUNE_ORIGINS = (2021, 2022, 2023, 2024)
FINAL_ORIGIN = 2025
MEASURES = ("spearman_croissance", "precision_top20_hausse", "tendance_exacte")
REFERENCES = {"stabilite": "croissance nulle (revient au hasard pour un classement)",
              "prolongement": "la croissance de o−1 à o continue",
              "retour_moyenne": "l'opposé de la croissance de o−1 à o"}
SEUIL_TENDANCE = 0.25
OUT = RESULTS / "forecast" / "backtest.json"
ARCHIVE = RESULTS / "forecast" / "backtest_2023.json"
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


def display_rule() -> dict:
    return {"texte": ("Les étiquettes de tendance et les montants prévus (court et moyen terme) ne s'affichent que si "
                      "le modèle retenu bat, sur 2026, chacune des trois références naïves sur chacune des trois "
                      "mesures (strictement), et si sa part de tendances exactes dépasse 25 %."),
            "mesures": list(MEASURES), "references": list(REFERENCES), "comparaison": "strictement supérieur",
            "seuil_tendance_exacte": SEUIL_TENDANCE}


def display_flag(rule: dict, model: dict, refs: dict) -> tuple[bool, dict]:
    """Applique la règle : une référence absente fait échouer la règle (elle ne peut pas être battue)."""
    detail = {r: {k: (bool(model[k] > refs[r][k]) if r in refs else False) for k in rule["mesures"]}
              for r in rule["references"]}
    detail["tendance_exacte_au_dessus_du_seuil"] = bool(model["tendance_exacte"] > rule["seuil_tendance_exacte"])
    ok = detail["tendance_exacte_au_dessus_du_seuil"] and all(all(detail[r].values()) for r in rule["references"])
    return ok, detail


def _origin(o: int, dom: pd.Series) -> dict:
    """Ce qui est connu au 31/12/o : signaux, aides de o, croissance passée (o−1 → o, None si o−1 sans données)."""
    sig = _sig(f"{o}-12-31")
    base = M.target(o)
    pg = M.past_growth(o)
    prev = M.target(o - 1)
    ref = growth_ref(prev, base) if not prev.empty else pd.Series(dtype=float)
    return {"o": o, "sig": sig, "base": base, "pg": pg, "ref": ref, "dom": dom}


def _with_outcome(org: dict) -> dict:
    """Ajoute la cible (lit les aides de o+1)."""
    g = M.growth(org["o"])
    g = g[g.index.isin(org["sig"].index)]
    return {**org, "g": g, "y": M.target(org["o"] + 1)}


def _xb(f: dict) -> pd.DataFrame:
    return f["sig"].loc[f["g"].index].assign(croissance_passee=f["pg"].reindex(f["g"].index).fillna(0.0))


def _preds(f: dict, w: dict, model) -> dict[str, pd.Series]:
    """Prévisions du pli f : A avec les poids w ; B et A+B si le pli a une croissance passée et qu'un modèle B a
    pu être ajusté (model None sinon)."""
    idx = f["g"].index
    out = {"A": score_a(f["sig"].loc[idx], w)}
    if f["pg"] is not None and model is not None:
        out["B"] = pd.Series(model.predict(_xb(f)[FEATURES_B_GROWTH].to_numpy(float)), index=idx)
        out["A+B"] = (out["A"].rank(pct=True) + out["B"].rank(pct=True)) / 2
    return out


def _mean(ms: list[dict]) -> dict:
    return {k: (float(np.mean([m[k] for m in ms])) if ms else None) for k in (*MEASURES, "n_base")}


def _fit(folds: list[dict], dom: pd.Series):
    """A réglé sur `folds`, B ajusté sur ceux qui ont une croissance passée (None s'il n'y en a aucun)."""
    w = tune_a_growth([(f["sig"], f["g"]) for f in folds])
    fb = [f for f in folds if f["pg"] is not None]
    if not fb:
        return w, None, None
    pan = pd.concat([_xb(f).assign(y=f["g"], origine=f["o"], domain_fr=f["g"].index.map(dom)) for f in fb])
    model, alpha = fit_b_growth(pan)
    return w, model, alpha


def run_backtest(run) -> dict:
    inputs = check_inputs()
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
        if old.get("asof") == "2023-12-31" and not ARCHIVE.exists():
            ARCHIVE.write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
    dom = _priorities().set_index("priority_id").domain_fr
    # --- validation à origine glissante : plis o = 2021 à 2024 (cibles 2022 à 2025) ---
    # Chaque pli o est prédit avec A réglé et B ajusté sur les seuls plis d'origine < o : aucune ligne de o (ni
    # de plus tard) n'entre dans l'apprentissage. o = 2021 n'a aucun pli antérieur (non évalué) ; B, qui a besoin
    # de la croissance passée (absente en 2021), n'est évaluable qu'à partir de o = 2023.
    folds = [_with_outcome(_origin(o, dom)) for o in TUNE_ORIGINS]
    names = ["A", "B", "A+B"]
    plis, preds = {}, {}
    for f in folds:
        prior = [g for g in folds if g["o"] < f["o"]]
        entry = {"cible": f["o"] + 1, "n_base": int(len(f["g"])),
                 "croissance_passee_disponible": f["pg"] is not None, "modeles": {}, "appris_sur": {},
                 "references": {k: growth_metrics(p, f["g"])
                                for k, p in M.baselines(f["o"], f["g"].index).items()}}
        if prior:
            wo, mo, _ = _fit(prior, dom)
            preds[f["o"]] = _preds(f, wo, mo)
            entry["modeles"] = {k: growth_metrics(p, f["g"]) for k, p in preds[f["o"]].items()}
            for k in preds[f["o"]]:
                entry["appris_sur"][k] = [g["o"] for g in prior if k == "A" or g["pg"] is not None]
        plis[str(f["o"])] = entry
    evaluated = {k: [o for o in TUNE_ORIGINS if k in preds.get(o, {})] for k in names}
    common = [o for o in TUNE_ORIGINS if all(o in evaluated[k] for k in names)]
    means = {k: _mean([plis[str(o)]["modeles"][k] for o in common]) for k in names}
    ref_common = {r: _mean([plis[str(o)]["references"][r] for o in common if r in plis[str(o)]["references"]])
                  for r in REFERENCES}
    if not common:
        raise RuntimeError("aucun pli évalué hors échantillon par les trois modèles")
    retained = max(names, key=lambda k: (means[k]["spearman_croissance"], means[k]["precision_top20_hausse"]))
    moyennes = {"modeles": {k: _mean([p["modeles"][k] for p in plis.values() if k in p["modeles"]]) for k in names},
                "references": {r: _mean([p["references"][r] for p in plis.values() if r in p["references"]])
                               for r in REFERENCES}}
    shrink = {k: max(0.0, means[k]["spearman_croissance"]) for k in names}
    band = {}
    by_o = {f["o"]: f for f in folds}
    for k in names:
        e = pd.concat([M.relative_errors(preds[o][k], by_o[o]["y"],
                                         by_o[o]["base"].reindex(by_o[o]["g"].index).fillna(0.0), by_o[o]["ref"],
                                         shrink[k])
                       for o in evaluated[k] if len(by_o[o]["ref"])] or [pd.Series(dtype=float)])
        band[k] = tuple(float(x) for x in np.quantile(e, [0.1, 0.9])) if len(e) else (0.0, 0.0)
    # --- réajustement sur tous les plis de réglage, pour la mesure 2026 et la production ---
    w, model, alpha = _fit(folds, dom)
    final = _origin(FINAL_ORIGIN, dom)                    # signaux et aides au 31/12/2025 : pas de 2026
    rule = display_rule()
    res = {"horizon": "un an", "plis_reglage": list(TUNE_ORIGINS), "origine_mesure": FINAL_ORIGIN, "mesure": 2026,
           "cible": "log1p(aides[o+1]/1e6) − log1p(aides[o]/1e6), priorités financées en o",
           "references_definition": REFERENCES, "plis": plis, "moyennes_plis": moyennes,
           "validation": "origine glissante : chaque pli évalué est prédit par A réglé et B ajusté sur les seuls "
                         "plis d'origine antérieure ; choix, retrait et fourchettes viennent de ces prévisions hors "
                         "pli ; A et B sont ensuite réajustés sur tous les plis de réglage pour 2026 et la production",
           "plis_evalues": evaluated,
           "choix_du_modele": {"critere": "moyenne, sur les plis évalués hors échantillon par A, B et A+B, de la "
                                          "corrélation de rang de la croissance, puis de la précision du top 20 des "
                                          "hausses",
                               "plis": common, "moyennes": means, "references": ref_common},
           "modele_retenu": retained, "poids_A": w, "alpha_B": alpha,
           "coefficients_B": dict(zip(FEATURES_B_GROWTH, map(float, model.coef_))),
           "intercept_B": float(model.intercept_), "fourchettes_relatives": band, "retrait_vers_mediane": shrink,
           "entrees": inputs, "regle_affichage": {**rule, "ecrite_le": datetime.now(timezone.utc).isoformat(
               timespec="seconds")}, "run_id": run.id}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")   # règle écrite AVANT 2026
    # --- mesure : o = 2025, cible 2026 (lue maintenant seulement) ---
    f = _with_outcome(final)
    p26 = _preds(f, w, model)
    base = f["base"].reindex(f["g"].index).fillna(0.0)
    m26 = {}
    for k, p in p26.items():
        m26[k] = growth_metrics(p, f["g"])
        if len(f["ref"]):
            m26[k]["sous_haut_fourchette"] = M.metrics(p, f["y"], base, band[k], f["ref"], shrink[k]).get(
                "sous_haut_fourchette", 0.0)
    r26 = {k: growth_metrics(p, f["g"]) for k, p in M.baselines(FINAL_ORIGIN, f["g"].index).items()}
    ok, detail = display_flag(rule, m26[retained], r26)
    res.update({"mesure_2026": {"modeles": m26, "references": r26}, "regle_verdict": detail,
                "tendances_affichees": ok, "n_priorites": int(len(final["sig"])),
                "priorites_financees_2025": int(len(f["g"])),
                "date": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
