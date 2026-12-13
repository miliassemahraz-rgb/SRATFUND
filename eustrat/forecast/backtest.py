"""Test sur le passé (J6, refonte) : croissance des aides à un an, plis glissants, références naïves.

Pour chaque année d'origine o, l'information est arrêtée au 31/12/o et la cible est la croissance des aides
déclinées de o à o+1, mesurée sur les priorités financées en o. Choix du modèle par validation à origine glissante
sur o = 2021 à 2024 (cibles 2022 à 2025) : le pli o est prédit avec les seuls plis antérieurs (A évalué sur
2022-2024, B, A+B et B+ sur 2023-2024 ; C, sans aucun réglage, sur 2021-2024) ; puis réajustement sur les quatre plis et mesure finale sur o = 2025 (cible 2026). La règle d'affichage est écrite sur disque avant
toute lecture de 2026, et les métriques 2026 sont rapportées telles quelles, même mauvaises.

H-33 : deux candidats s'ajoutent, B+ (B avec prog_suivante) et C (prog_suivante seule). Test exploratoire : 2026
était déjà connu quand la variable a été proposée. La règle de H-32 est inchangée ; une condition hors pli s'y
ajoute (ET) : le modèle retenu doit aussi battre strictement chaque référence sur chaque mesure en moyenne des plis
communs.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from ..config import RESULTS
from . import models as M
from .models import (FEATURES, FEATURES_B_GROWTH, FEATURES_BPLUS, fit_b_growth, fit_bplus_growth, growth_metrics,
                     growth_ref, score_a, score_c, score_r, tune_a_growth)
from .signals import normalise, r_inputs, signals

TUNE_ORIGINS = (2021, 2022, 2023, 2024)
FINAL_ORIGIN = 2025
MEASURES = ("spearman_croissance", "precision_top20_hausse", "tendance_exacte")
REFERENCES = {"stabilite": "croissance nulle (revient au hasard pour un classement)",
              "prolongement": "la croissance de o−1 à o continue",
              "retour_moyenne": "l'opposé de la croissance de o−1 à o"}
SEUIL_TENDANCE = 0.25
OUT = RESULTS / "forecast" / "backtest.json"
ARCHIVE = RESULTS / "forecast" / "backtest_2023.json"
ARCHIVE_H32 = RESULTS / "forecast" / "backtest_h32.json"
ARCHIVE_H33 = RESULTS / "forecast" / "backtest_h33.json"
CANDIDATES = ["A", "B", "A+B", "B+", "C"]
NEW_CANDIDATES = ("B+", "C")
J7_CANDIDATES = ("R", "R-stab")
MENTION_J7 = "test exploratoire : le pli 2025 était connu quand R a été conçu"
SEUIL_NON_REGRESSION = 0.02
PLIS_ADOPTION = TUNE_ORIGINS
_TOL = 1e-9
MENTION = "test exploratoire : 2026 était déjà connu quand la variable a été proposée"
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
    return normalise(signals(asof)).set_index("priority_id")[FEATURES + ["prog_suivante"]]


def display_rule() -> dict:
    return {"texte": ("Les étiquettes de tendance et les montants prévus (court et moyen terme) ne s'affichent que si "
                      "le modèle retenu bat, sur 2026, chacune des trois références naïves sur chacune des trois "
                      "mesures (strictement), et si sa part de tendances exactes dépasse 25 %."),
            "mesures": list(MEASURES), "references": list(REFERENCES), "comparaison": "strictement supérieur",
            "seuil_tendance_exacte": SEUIL_TENDANCE,
            "condition_hors_pli": {
                "texte": ("Condition ajoutée par H-33 (ET logique, la règle ci-dessus est inchangée) : le modèle retenu "
                          "doit aussi battre strictement chacune des trois références sur chacune des trois mesures, en "
                          "moyenne de ses prévisions hors pli sur les plis communs (cibles 2024 et 2025)."),
                "comparaison": "strictement supérieur", "plis": "choix_du_modele.plis"},
            "mention_exploratoire": {"texte": MENTION, "si_modele_retenu": list(NEW_CANDIDATES)}}


def exploratory_mention(retained: str) -> str | None:
    return MENTION if retained in (*NEW_CANDIDATES, *J7_CANDIDATES) else None


def oof_flag(rule: dict, model: dict, refs: dict) -> tuple[bool, dict]:
    """Condition hors pli : battre strictement chaque référence sur chaque mesure (moyennes des plis communs)."""
    detail = {r: {k: (bool(model[k] > refs[r][k]) if r in refs and refs[r].get(k) is not None else False)
                  for k in rule["mesures"]} for r in rule["references"]}
    ok = all(all(detail[r].values()) for r in rule["references"])
    return ok, {**detail, "ok": ok}


def final_flag(rule: dict, m26: dict, r26: dict, oof_model: dict, oof_refs: dict) -> tuple[bool, dict]:
    """Règle de H-32 sur 2026 ET condition hors pli (H-33)."""
    ok26, detail = display_flag(rule, m26, r26)
    ok_oof, d_oof = oof_flag(rule, oof_model, oof_refs)
    return bool(ok26 and ok_oof), {**detail, "ok_2026": bool(ok26), "hors_pli": d_oof}


def display_flag(rule: dict, model: dict, refs: dict) -> tuple[bool, dict]:
    """Applique la règle : une référence absente fait échouer la règle (elle ne peut pas être battue)."""
    detail = {r: {k: (bool(model[k] > refs[r][k]) if r in refs else False) for k in rule["mesures"]}
              for r in rule["references"]}
    detail["tendance_exacte_au_dessus_du_seuil"] = bool(model["tendance_exacte"] > rule["seuil_tendance_exacte"])
    ok = detail["tendance_exacte_au_dessus_du_seuil"] and all(all(detail[r].values()) for r in rule["references"])
    return ok, detail


def _coverage(asof: str) -> dict:
    from .signals import next_year_coverage
    return next_year_coverage(asof)


def _r_inputs(asof: str) -> dict:
    return r_inputs(asof)


def _fold_coverage(f: dict) -> dict:
    """Part de l'année suivante couverte par des appels connus à l'origine (même calcul qu'en production : aides des
    12 derniers mois au dénominateur), plus la même part rapportée aux aides réalisées de o+1 (définition de H-33).
    Lit la cible : à n'appeler qu'après _with_outcome."""
    c = _coverage(f"{f['o']}-12-31")
    y = float(f["y"].sum())
    return {**c, "aides_cible_eur": y, "part_sur_aides_cible": c["appels_connus_eur"] / y if y > 0 else None}


def _origin(o: int, dom: pd.Series) -> dict:
    """Ce qui est connu au 31/12/o : signaux, aides de o, croissance passée (o−1 → o, None si o−1 sans données)."""
    sig = _sig(f"{o}-12-31")
    base = M.target(o)
    pg = M.past_growth(o)
    prev = M.target(o - 1)
    ref = growth_ref(prev, base) if not prev.empty else pd.Series(dtype=float)
    return {"o": o, "sig": sig, "base": base, "pg": pg, "ref": ref, "dom": dom, "r_in": _r_inputs(f"{o}-12-31")}


def _with_outcome(org: dict) -> dict:
    """Ajoute la cible (lit les aides de o+1)."""
    g = M.growth(org["o"])
    g = g[g.index.isin(org["sig"].index)]
    return {**org, "g": g, "y": M.target(org["o"] + 1)}


def _xb(f: dict) -> pd.DataFrame:
    return f["sig"].loc[f["g"].index].assign(croissance_passee=f["pg"].reindex(f["g"].index).fillna(0.0))


def _preds(f: dict, fit: dict | None) -> dict[str, pd.Series]:
    """Prévisions du pli f : C toujours (aucun réglage) ; A avec les poids appris (fit None : aucun pli antérieur) ;
    B, A+B et B+ si le pli a une croissance passée et qu'un modèle B a pu être ajusté."""
    idx = f["g"].index
    out = {}
    if fit is not None:
        out["A"] = score_a(f["sig"].loc[idx], fit["w"])
        if f["pg"] is not None and fit["B"] is not None:
            xb = _xb(f)
            out["B"] = pd.Series(fit["B"].predict(xb[FEATURES_B_GROWTH].to_numpy(float)), index=idx)
            out["A+B"] = (out["A"].rank(pct=True) + out["B"].rank(pct=True)) / 2
            out["B+"] = pd.Series(fit["B+"].predict(xb[FEATURES_BPLUS].to_numpy(float)), index=idx)
    out["C"] = score_c(f["sig"].loc[idx])
    r_in, pg = f["r_in"], f["pg"]
    rm = -pg if pg is not None else None                       # pas de retour vers la moyenne sans année o−1
    for name, stab in (("R", False), ("R-stab", True)):
        out[name] = score_r(r_in["connus"], r_in["aides_ip"], r_in["kappa_p"], rm, stab=stab)["score"].reindex(idx)
    return out


def _mean(ms: list[dict]) -> dict:
    return {k: (float(np.mean([m[k] for m in ms])) if ms else None) for k in (*MEASURES, "n_base")}


def _fit(folds: list[dict], dom: pd.Series) -> dict:
    """A réglé sur `folds` ; B et B+ ajustés sur ceux qui ont une croissance passée (None s'il n'y en a aucun)."""
    w = tune_a_growth([(f["sig"], f["g"]) for f in folds])
    fb = [f for f in folds if f["pg"] is not None]
    if not fb:
        return {"w": w, "B": None, "alpha_B": None, "B+": None, "alpha_B+": None}
    pan = pd.concat([_xb(f).assign(y=f["g"], origine=f["o"], domain_fr=f["g"].index.map(dom)) for f in fb])
    model, alpha = fit_b_growth(pan)
    plus, alpha_p = fit_bplus_growth(pan)
    return {"w": w, "B": model, "alpha_B": alpha, "B+": plus, "alpha_B+": alpha_p}


def adoption_rule() -> dict:
    """Règle d'adoption de R (spec J7 § 4), fixée ici et écrite sur disque avant tout calcul de R."""
    return {"texte": "R est adopté seulement si les quatre conditions sont réunies ; sinon C est gardé",
            "candidat": "R", "contre": "C", "mesures": list(MEASURES), "plis_moyenne": list(PLIS_ADOPTION),
            "seuil_non_regression": SEUIL_NON_REGRESSION,
            "conditions": [
                "moyenne des plis de réglage o = 2021 à 2024 (cibles 2022 à 2025) : R strictement supérieur à C en "
                "corrélation de rang, et au moins égal sur precision_top20_hausse et tendance_exacte",
                "non-régression par pli : aucune mesure de R inférieure de plus de 0,02 à celle de C, sur aucun pli",
                "mesure 2026 : la règle d'affichage H-32/H-33 (final_flag) est passée par R, et aucune mesure de R "
                "n'est inférieure de plus de 0,02 à celle de C",
                "couverture et performance de R par pli publiées à côté de celles de C"],
            "si_echec": "C est gardé ; une priorité financée dont la couverture κ_i est inférieure à 0,5 reçoit la "
                        "position « non classée : programme sans appels publiés pour l'an prochain » et sort des "
                        "classements affichés",
            "seuil_couverture_non_classee": 0.5, "mention": MENTION_J7}


def adoption_verdict(rule: dict, plis: dict, m26: dict, flag26: bool) -> tuple[bool, dict]:
    """Applique la règle à des mesures données (fonction pure). Tolérance 1e-9 ; mesure absente = condition ratée."""
    ms, seuil = list(rule["mesures"]), float(rule["seuil_non_regression"])

    def val(d, k):
        v = (d or {}).get(k)
        return float(v) if v is not None and np.isfinite(v) else None

    def no_regression(r, c):
        return {k: (val(r, k) is not None and val(c, k) is not None and val(r, k) >= val(c, k) - seuil - _TOL)
                for k in ms}

    mean = {"C": {}, "R": {}, "condition_1": {}}
    for name in ("C", "R"):
        for k in ms:
            vs = [val(((plis.get(str(o)) or {}).get("modeles") or {}).get(name), k) for o in rule["plis_moyenne"]]
            mean[name][k] = None if any(v is None for v in vs) else float(np.mean(vs))
    for k in ms:
        r, c = mean["R"][k], mean["C"][k]
        mean["condition_1"][k] = (r is not None and c is not None
                                  and (r > c + _TOL if k == "spearman_croissance" else r >= c - _TOL))
    par_pli = {str(o): no_regression(((plis.get(str(o)) or {}).get("modeles") or {}).get("R"),
                                     ((plis.get(str(o)) or {}).get("modeles") or {}).get("C"))
               for o in rule["plis_moyenne"]}
    mesure_2026 = no_regression((m26 or {}).get("R"), (m26 or {}).get("C"))
    ok = bool(all(mean["condition_1"].values()) and all(all(v.values()) for v in par_pli.values())
              and all(mesure_2026.values()) and bool(flag26))
    return ok, {"moyenne": mean, "par_pli": par_pli, "mesure_2026": mesure_2026,
                "regle_affichage_2026": bool(flag26), "ok": ok}


def _write_rule_first(run) -> dict:
    """Archive l'ancien résultat H-33 (une fois), puis écrit la règle d'adoption : première écriture de run_backtest."""
    old = {}
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
        if ("C" in ((old.get("choix_du_modele") or {}).get("moyennes") or {}) and "regle_adoption_R" not in old
                and not ARCHIVE_H33.exists()):
            ARCHIVE_H33.write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
    new = adoption_rule()
    prev = old.get("regle_adoption_R") if isinstance(old, dict) else None
    if isinstance(prev, dict) and prev.get("ecrite_le"):
        core = {k: v for k, v in prev.items() if k not in ("ecrite_le", "regles_precedentes")}
        if core == json.loads(json.dumps(new)):
            rule = prev                    # règle identique : l'horodatage d'origine est conservé (preuve d'antériorité)
        else:
            rule = {**new, "ecrite_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "regles_precedentes": [*prev.get("regles_precedentes", []),
                                           {k: v for k, v in prev.items() if k != "regles_precedentes"}]}
    else:
        rule = {**new, "ecrite_le": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"regle_adoption_R": rule, "run_id": run.id,
                               "etat": "règle d'adoption écrite ; R non calculé"}, indent=1, ensure_ascii=False),
                   encoding="utf-8")
    return rule


def run_backtest(run) -> dict:
    """Test sur le passé. `adoption_R.adopte` : le verdict de la règle d'adoption ; `adoption_R.applique` : R a
    effectivement remplacé C (adopte ET modèle retenu par H-33 = C). `modele_retenu` fait foi."""
    inputs = check_inputs()
    if OUT.exists():
        try:
            old = json.loads(OUT.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
        if old.get("asof") == "2023-12-31" and not ARCHIVE.exists():
            ARCHIVE.write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
        h32 = "choix_du_modele" in old and "C" not in (old["choix_du_modele"].get("moyennes") or {})
        if h32 and not ARCHIVE_H32.exists():                 # test H-32 (A, B, A+B seulement) : archivé une fois
            ARCHIVE_H32.write_text(OUT.read_text(encoding="utf-8"), encoding="utf-8")
    rule_R = _write_rule_first(run)
    r_after = datetime.now(timezone.utc).isoformat(timespec="seconds")      # R n'est calculé qu'à partir d'ici
    dom = _priorities().set_index("priority_id").domain_fr
    # --- validation à origine glissante : plis o = 2021 à 2024 (cibles 2022 à 2025) ---
    # Chaque pli o est prédit avec A réglé et B ajusté sur les seuls plis d'origine < o : aucune ligne de o (ni
    # de plus tard) n'entre dans l'apprentissage. o = 2021 n'a aucun pli antérieur (non évalué) ; B, qui a besoin
    # de la croissance passée (absente en 2021), n'est évaluable qu'à partir de o = 2023.
    folds = [_with_outcome(_origin(o, dom)) for o in TUNE_ORIGINS]
    names = CANDIDATES
    plis, preds = {}, {}
    for f in folds:
        prior = [g for g in folds if g["o"] < f["o"]]
        entry = {"cible": f["o"] + 1, "n_base": int(len(f["g"])),
                 "croissance_passee_disponible": f["pg"] is not None, "modeles": {}, "appris_sur": {},
                 "references": {k: growth_metrics(p, f["g"])
                                for k, p in M.baselines(f["o"], f["g"].index).items()},
                 "couverture_annee_suivante": _fold_coverage(f)}
        preds[f["o"]] = _preds(f, _fit(prior, dom) if prior else None)
        entry["modeles"] = {k: growth_metrics(p, f["g"]) for k, p in preds[f["o"]].items()}
        for k in preds[f["o"]]:
            entry["appris_sur"][k] = ([] if k in ("C", *J7_CANDIDATES)
                                      else [g["o"] for g in prior if k == "A" or g["pg"] is not None])
        plis[str(f["o"])] = entry
    every = [*names, *J7_CANDIDATES]
    evaluated = {k: [o for o in TUNE_ORIGINS if k in preds.get(o, {})] for k in every}
    common = [o for o in TUNE_ORIGINS if all(o in evaluated[k] for k in names)]
    means_all = {k: _mean([plis[str(o)]["modeles"][k] for o in common]) for k in every}
    means = {k: means_all[k] for k in names}                  # le choix H-33 ne regarde pas R
    ref_common = {r: _mean([plis[str(o)]["references"][r] for o in common if r in plis[str(o)]["references"]])
                  for r in REFERENCES}
    if not common:
        raise RuntimeError("aucun pli évalué hors échantillon par tous les candidats")
    retained = max(names, key=lambda k: (means[k]["spearman_croissance"], means[k]["precision_top20_hausse"]))
    moyennes = {"modeles": {k: _mean([p["modeles"][k] for p in plis.values() if k in p["modeles"]]) for k in every},
                "references": {r: _mean([p["references"][r] for p in plis.values() if r in p["references"]])
                               for r in REFERENCES}}
    shrink = {k: max(0.0, means_all[k]["spearman_croissance"]) for k in every}
    band = {}
    by_o = {f["o"]: f for f in folds}
    for k in every:
        e = pd.concat([M.relative_errors(preds[o][k], by_o[o]["y"],
                                         by_o[o]["base"].reindex(by_o[o]["g"].index).fillna(0.0), by_o[o]["ref"],
                                         shrink[k])
                       for o in evaluated[k] if len(by_o[o]["ref"])] or [pd.Series(dtype=float)])
        band[k] = tuple(float(x) for x in np.quantile(e, [0.1, 0.9])) if len(e) else (0.0, 0.0)
    # --- réajustement sur tous les plis de réglage, pour la mesure 2026 et la production ---
    fit = _fit(folds, dom)
    w, model, alpha = fit["w"], fit["B"], fit["alpha_B"]
    final = _origin(FINAL_ORIGIN, dom)                    # signaux et aides au 31/12/2025 : pas de 2026
    rule = display_rule()
    res = {"regle_adoption_R": rule_R, "horizon": "un an", "plis_reglage": list(TUNE_ORIGINS), "origine_mesure": FINAL_ORIGIN, "mesure": 2026,
           "cible": "log1p(aides[o+1]/1e6) − log1p(aides[o]/1e6), priorités financées en o",
           "references_definition": REFERENCES, "plis": plis, "moyennes_plis": moyennes,
           "validation": "origine glissante : chaque pli évalué est prédit par A réglé et B ajusté sur les seuls "
                         "plis d'origine antérieure ; choix, retrait et fourchettes viennent de ces prévisions hors "
                         "pli ; A et B sont ensuite réajustés sur tous les plis de réglage pour 2026 et la production",
           "plis_evalues": {k: evaluated[k] for k in names},
           "choix_du_modele": {"critere": "moyenne, sur les plis évalués hors échantillon par tous les candidats "
                                          "(A, B, A+B, B+, C), de la corrélation de rang de la croissance, puis de la "
                                          "précision du top 20 des hausses",
                               "plis": common, "moyennes": means, "moyennes_J7": {k: means_all[k] for k in J7_CANDIDATES},
                               "references": ref_common},
           "modele_retenu": retained, "modele_retenu_H33": retained, "mention_J7": MENTION_J7,
           "R_calcule_apres": r_after, "poids_A": w, "alpha_B": alpha,
           "coefficients_B": dict(zip(FEATURES_B_GROWTH, map(float, model.coef_))),
           "intercept_B": float(model.intercept_), "alpha_B+": fit["alpha_B+"],
           "coefficients_B+": dict(zip(FEATURES_BPLUS, map(float, fit["B+"].coef_))),
           "intercept_B+": float(fit["B+"].intercept_),
           "variable_H33": "prog_suivante = log1p(appels programmés connus au 31/12/o ouvrant en o+1, M€) − "
                           "log1p(aides de o, M€) ; B+ = B avec cette variable ; C = cette variable seule, sans réglage",
           "mention_exploratoire": exploratory_mention(retained), "fourchettes_relatives": band, "retrait_vers_mediane": shrink,
           "entrees": inputs, "regle_affichage": {**rule, "ecrite_le": datetime.now(timezone.utc).isoformat(
               timespec="seconds")}, "run_id": run.id}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")   # règle écrite AVANT 2026
    # --- mesure : o = 2025, cible 2026 (lue maintenant seulement) ---
    f = _with_outcome(final)
    p26 = _preds(f, fit)
    base = f["base"].reindex(f["g"].index).fillna(0.0)
    m26 = {}
    for k, p in p26.items():
        m26[k] = growth_metrics(p, f["g"])
        if len(f["ref"]):
            m26[k]["sous_haut_fourchette"] = M.metrics(p, f["y"], base, band[k], f["ref"], shrink[k]).get(
                "sous_haut_fourchette", 0.0)
    r26 = {k: growth_metrics(p, f["g"]) for k, p in M.baselines(FINAL_ORIGIN, f["g"].index).items()}
    ok, detail = final_flag(rule, m26[retained], r26, means[retained], ref_common)
    flag_R, det_R = final_flag(rule, m26["R"], r26, means_all["R"], ref_common)
    adopted, verdict = adoption_verdict(res["regle_adoption_R"], plis, m26, flag_R)
    modele = retained
    applied = bool(adopted and retained == "C")            # R remplace C seulement s'il bat C ; sinon C et son verdict
    if applied:
        modele, detail, ok = "R", det_R, flag_R
    res.update({"modele_retenu": modele, "mention_exploratoire": exploratory_mention(modele),
                "adoption_R": {**verdict, "adopte": adopted, "applique": applied},
                "mesure_2026": {"modeles": m26, "references": r26, "couverture_annee_suivante": _fold_coverage(f)},
                "regle_verdict": detail,
                "tendances_affichees": ok, "n_priorites": int(len(final["sig"])),
                "priorites_financees_2025": int(len(f["g"])),
                "date": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    OUT.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res
