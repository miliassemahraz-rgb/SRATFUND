"""Variante « modèle retenu + Δθ » (H-38, spec § 7) : incrément Δθ et réestimation de θ par pli, sans fuite.

Spec : docs/superpowers/specs/2026-12-29-causalite-design.md. Estimation causale sous hypothèses
(tendances parallèles, pas d'autre changement simultané propre aux priorités entrées).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest as B
from . import causalite as C
from . import models as M

SUFFIXE = "+causal"
HORIZON_VARIANTE = "2027-2028"
SEUIL_RECUL_2026 = 0.02
_TOL = 1e-9


def delta_theta(theta: dict[int, float | None], e: int) -> float:
    """θ_e − θ_{e−1} (θ_{−1} = 0) pour e ∈ {0, 1, 2} ; 0 hors de ces délais ou si l'un des deux effets manque.

    Choix de Claude (spec § 7) : seul l'incrément de l'année est ajouté, pas l'effet cumulé.
    """
    if e not in C.DELAIS_APRES:
        return 0.0
    current, previous = theta[e], theta[e - 1] if e > 0 else 0.0
    if current is None or previous is None:
        return 0.0
    return float(current - previous)


def delta_for(E: pd.Series, target_year: int, theta: dict) -> pd.Series:
    """Δθ par priorité au délai e = `target_year` − E_i ; 0 pour les jamais entrées et les entrées avant 2022.

    Choix de Claude (spec § 7) : incrément de l'année seulement.
    """
    values = [0.0 if pd.isna(g) or g < min(C.VAGUES) else delta_theta(theta, target_year - int(g)) for g in E]
    return pd.Series(values, index=E.index, dtype=float)


def fold_theta(com: pd.DataFrame, o: int, index) -> dict:
    """θ réestimé avec les seules données connues fin `o` (cible Y = o + 1), sans fuite.

    Engagements datés au plus tard au 31/12/`o`, budgets des années ≤ `o`. Seules les priorités de `index`
    comptent, comme traitées ou témoins. Estimation ponctuelle (ni rééchantillonnage ni placebos par pli) ;
    le minimum de témoins s'applique. Choix de Claude (spec § 7) : incrément de l'année seulement.
    """
    E = C.entry_years(com, index, asof=f"{o}-12-31").annee
    Y = C.outcome_panel(index, last=o).loc[E.index]          # le panneau peut dépasser `index`
    est = C.estimate(Y, E)
    cells = est["cases"]
    return {"theta": {e: est["delais"][e]["effet"] for e in C.DELAIS_APRES},
            "estimable": bool((cells.estimable.astype(bool) & (cells.e >= 0)).any()),
            "annees_entree": E}


def modele_applique(bt: dict) -> str:
    """Modèle de base : « R » si `adoption_R.applique`, sinon `modele_retenu`."""
    return "R" if (bt.get("adoption_R") or {}).get("applique") else bt["modele_retenu"]


def base_model(m: str) -> str:
    return m.removesuffix(SUFFIXE)


def variant_rule() -> dict:
    """Règle d'adoption de la variante (spec § 7), à écrire sur disque avant tout calcul."""
    return {"texte": "La variante « modèle retenu + Δθ » est adoptée seulement si les trois conditions sont réunies ; "
                     "sinon le modèle retenu est gardé",
            "candidat": "modèle retenu" + SUFFIXE, "contre": "modèle retenu (modele_applique)",
            "plis_moyenne": list(B.TUNE_ORIGINS), "mesures": list(B.MEASURES),
            "seuil_recul_2026": SEUIL_RECUL_2026, "horizon": HORIZON_VARIANTE,
            "conditions": [
                "effet démontré selon le seuil § 6",
                "en moyenne des plis estimables, corrélation de rang de la variante strictement supérieure à celle du "
                "modèle retenu, et au moins égale sur precision_top20_hausse et tendance_exacte",
                "corrélation de rang 2026 de la variante inférieure de 0,02 au plus à celle du modèle retenu"],
            "si_adoption": "la variante devient modele_retenu ; VALIDATED n'est plus valide : rien n'est publié comme "
                           "validé avant la revalidation du commanditaire",
            "si_echec": "le modèle retenu ne change pas ; l'effet (démontré ou non) est publié comme résultat d'étude"}


def _check_base(metrics: dict | None, published: dict | None, where: str) -> None:
    """Refuse de comparer à un backtest.json périmé : mêmes métriques de base, à 1e-9 près."""
    same = (metrics is None and published is None) or (
        metrics is not None and published is not None
        and all(published.get(k) is not None and abs(published[k] - v) <= _TOL for k, v in metrics.items()))
    if not same:
        raise RuntimeError(f"backtest.json ne correspond plus aux entrées actuelles : métriques de base différentes "
                           f"({where}) ; relancer le test sur le passé")


def variant_backtest(base: str, com: pd.DataFrame, bt: dict) -> dict:
    """Variante « `base` + Δθ » sur les plis de `backtest.run_backtest`, puis sur 2026. N'écrit rien.

    θ est réestimé à chaque origine sur toutes les priorités de la taxonomie (`fold_theta`), puis Δθ est ramené
    sur les priorités du pli. Pli non estimable : la variante vaut le modèle de base. Un pli où le modèle de base
    n'existe pas (aucun pli antérieur) reste sans métriques et ne compte pas.
    """
    base = base_model(base)
    name = base + SUFFIXE
    dom = B._priorities().set_index("priority_id").domain_fr
    folds = [B._with_outcome(B._origin(o, dom)) for o in B.TUNE_ORIGINS]

    def evaluate(f: dict, fit: dict | None, published: dict, where: str) -> tuple[dict, pd.Series | None]:
        pred = B._preds(f, fit).get(base)
        ft = fold_theta(com, f["o"], list(dom.index))
        entry = {"estimable": bool(ft["estimable"] and pred is not None), "theta": ft["theta"], "modeles": {}}
        m = None if pred is None else M.growth_metrics(pred, f["g"])
        _check_base(m, (published.get("modeles") or {}).get(base), where)
        if pred is None:
            return entry, None
        variant = pred
        if ft["estimable"]:
            variant = pred + delta_for(ft["annees_entree"], f["o"] + 1, ft["theta"]).reindex(pred.index).fillna(0.0)
        entry["modeles"] = {base: m, name: M.growth_metrics(variant, f["g"])}
        return entry, variant

    plis, preds = {}, {}
    for f in folds:
        prior = [g for g in folds if g["o"] < f["o"]]
        o = str(f["o"])
        plis[o], pred = evaluate(f, B._fit(prior, dom) if prior else None,
                                 (bt.get("plis") or {}).get(o) or {}, f"pli {o}")
        if pred is not None:
            preds[f["o"]] = pred
    final = B._with_outcome(B._origin(B.FINAL_ORIGIN, dom))
    m26, pred26 = evaluate(final, B._fit(folds, dom), bt.get("mesure_2026") or {}, "mesure 2026")
    if pred26 is None:
        raise RuntimeError(f"backtest.json ne correspond plus aux entrées actuelles : modèle {base} sans prévision 2026")
    # --- retrait, fourchette et règle d'affichage : mêmes calculs que run_backtest ---
    choice = bt["choix_du_modele"]
    mean_oof = B._mean([plis[str(o)]["modeles"][name] for o in choice["plis"]])
    shrink = max(0.0, mean_oof["spearman_croissance"])
    errors = pd.concat([M.relative_errors(preds[f["o"]], f["y"], f["base"].reindex(f["g"].index).fillna(0.0),
                                          f["ref"], shrink)
                        for f in folds if f["o"] in preds and len(f["ref"])] or [pd.Series(dtype=float)])
    band = [float(x) for x in np.quantile(errors, [0.1, 0.9])] if len(errors) else [0.0, 0.0]
    ok, detail = B.final_flag(B.display_rule(), m26["modeles"][name], bt["mesure_2026"]["references"], mean_oof,
                              choice["references"])
    estimable = [p["modeles"] for p in plis.values() if p["estimable"]]
    means = {k: B._mean([p[k] for p in estimable]) for k in (base, name)} if estimable else None
    return {"base": base, "variante": name, "plis": plis, "mesure_2026": m26, "moyennes_plis_estimables": means,
            "fourchettes_relatives": {name: band}, "retrait_vers_mediane": {name: shrink},
            "regle_affichage": {"ok": ok, "detail": detail}}


def adoption_verdict_causal(rule: dict, decision: str, vb: dict | None) -> tuple[bool, dict]:
    """Applique la règle à des mesures données (fonction pure). Tolérance 1e-9."""
    measures = list(rule["mesures"])
    demonstrated = decision == C.DEMONTRE
    detail = {"effet_demontre": demonstrated, "plis_estimables": [], "moyenne": dict.fromkeys(measures, False),
              "recul_2026": None, "recul_2026_ok": False, "raison": None, "ok": False}
    if vb is None:
        detail["raison"] = "effet non démontré : variante non calculée"
        return False, detail
    base, name = vb["base"], vb["variante"]
    folds = [o for o, p in vb["plis"].items() if p["estimable"]]
    detail["plis_estimables"] = folds
    if folds:
        for k in measures:
            v, c = (float(np.mean([vb["plis"][o]["modeles"][m][k] for o in folds])) for m in (name, base))
            detail["moyenne"][k] = bool(v > c + _TOL if k == "spearman_croissance" else v >= c - _TOL)
    m26 = vb["mesure_2026"]["modeles"]
    drop = float(m26[base]["spearman_croissance"] - m26[name]["spearman_croissance"])
    detail["recul_2026"] = drop
    detail["recul_2026_ok"] = drop <= float(rule["seuil_recul_2026"]) + _TOL
    if not folds:
        detail["raison"] = "aucun pli estimable"
    elif not demonstrated:
        detail["raison"] = "effet non démontré"
    elif not all(detail["moyenne"].values()):
        detail["raison"] = "la variante ne bat pas le modèle retenu en moyenne des plis estimables"
    elif not detail["recul_2026_ok"]:
        detail["raison"] = "recul de la corrélation de rang 2026 supérieur à 0,02"
    detail["ok"] = detail["raison"] is None
    return detail["ok"], detail


def apply_adoption(bt_path: Path, vb: dict, verdict: dict) -> bool:
    """Réécrit `backtest.json` avec la variante, seulement si le verdict est favorable. N'écrit jamais VALIDATED :
    il devient invalide par son empreinte."""
    if not verdict["ok"]:
        return False
    bt = json.loads(bt_path.read_text(encoding="utf-8"))
    base = base_model(vb["base"])
    name = base + SUFFIXE
    for o, fold in vb["plis"].items():
        if name in fold["modeles"]:
            bt["plis"][o]["modeles"][name] = fold["modeles"][name]
    bt["mesure_2026"]["modeles"][name] = vb["mesure_2026"]["modeles"][name]
    for key in ("fourchettes_relatives", "retrait_vers_mediane"):
        bt[key] = {**(bt.get(key) or {}), name: vb[key][name]}
    bt.update({"modele_retenu": name, "modele_retenu_avant_causal": base,
               "tendances_affichees": vb["regle_affichage"]["ok"], "regle_verdict": vb["regle_affichage"]["detail"],
               "adoption_causale": verdict, "mention_causale": C.MENTION_CAUSALE})
    bt_path.write_text(json.dumps(bt, indent=1, ensure_ascii=False), encoding="utf-8")
    return True
