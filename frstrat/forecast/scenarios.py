"""Scénarios 2027-2029 (Task 9, avenant D8, HF-41 à HF-43).

Un scénario choque les ENTRÉES du panel : indicateurs de contexte, crédits de paiement (CP) des PLF, événements
réglementaires fictifs (étiquetés « Hypothèse de scénario », jamais écrits dans config/fr/reglementation.yaml). Le panel
est recalculé par `frstrat.panel.build`, puis le modèle retenu (clé « choix » de modeles_dispositifs.json), entraîné
UNE SEULE FOIS sur le panel central avec ses réglages, est appliqué aux lignes de la dernière année complète de chaque
panel choqué. Les scénarios ne règlent rien. Les années antérieures du panel sont celles du central.

Signaux en rang centile (HF-41) : un choc uniforme ne change pas les rangs d'une année. Pour `s_budget` et `s_contexte`,
le rang du scénario = rang central + (position de la valeur brute choquée - position de la valeur brute centrale)
dans la distribution brute des années PRÉCÉDENTES du panel. Le central est inchangé.

Commande : `python -m frstrat.forecast.scenarios` -> data/fr/processed/scenarios.parquet et scenarios.json.
"""
from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from frstrat import panel as panel_mod
from frstrat.config import CONFIG, PROCESSED
from frstrat.forecast import baselines, conformal, explain_reg, features, grid, load_reglages, models

COLONNES_PREVISION = ["dispositif_id", "horizon", "modele", "montant_central", "montant_bas", "montant_haut",
                      "croissance", "croissance_reference", "tendance", "teste", "top_variables", "version_collecte",
                      "fourchette_classe", "fourchette_repli"]
CLES_SCENARIO = {"id", "nom", "description", "chocs_indicateurs", "chocs_budget", "evenements", "variation_credits"}
CLES_EVENEMENT = {"dispositifs", "familles", "type", "effet", "date"}
CLES_CHOC_IND = {"variation_pct", "points_croissance", "repli"}


# ---------------------------------------------------------------------------------------------------------------
# Configuration

def charger(chemin: Path | None = None) -> dict:
    """Lit et valide config/fr/scenarios.yaml. Renvoie le dictionnaire complet (clé `scenarios` : liste validée)."""
    with open(chemin or CONFIG / "scenarios.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    vus = set()
    for s in cfg["scenarios"]:
        inconnues = set(s) - CLES_SCENARIO
        if inconnues:
            raise ValueError(f"Scénario « {s.get('id', '?')} » : clé(s) inconnue(s) {sorted(inconnues)}.")
        for k in ("id", "nom", "description"):
            if not str(s.get(k, "")).strip():
                raise ValueError(f"Scénario « {s.get('id', '?')} » : champ « {k} » absent.")
        if s["id"] in vus:
            raise ValueError(f"Scénario « {s['id']} » en double.")
        vus.add(s["id"])
        s.setdefault("chocs_indicateurs", {})
        s.setdefault("chocs_budget", {})
        s.setdefault("evenements", [])
        for iid, c in (s["chocs_indicateurs"] or {}).items():
            if isinstance(c, dict):
                if set(c) - CLES_CHOC_IND or not ({"variation_pct", "points_croissance"} & set(c)):
                    raise ValueError(f"Scénario « {s['id']} », choc « {iid} » : clés admises {sorted(CLES_CHOC_IND)}, "
                                     "dont variation_pct ou points_croissance.")
        for e in s["evenements"]:
            valider_evenement(e, s["id"])
    el = cfg.get("elasticites") or {}
    for s_ in cfg["scenarios"]:
        vc = s_.get("variation_credits")
        if vc is not None:
            if not isinstance(vc, dict) or not isinstance(vc.get("annee"), int):
                raise ValueError(f"Scénario « {s_['id']} » : `variation_credits` attend un dictionnaire avec `annee` (entier).")
            pl = el.get("plf_2027") or {}
            if not (isinstance(pl.get("elasticite"), (int, float)) and isinstance(pl.get("plafond"), (int, float)) and pl["plafond"] > 0
                    and str(pl.get("justification", "")).strip() and pl.get("statut")):
                raise ValueError("Bloc `elasticites.plf_2027` : elasticite, plafond (> 0), statut et justification obligatoires.")
    for k in ("budget", "evenement", "conjoncture"):
        if k not in el:
            raise ValueError(f"Bloc `elasticites.{k}` absent de scenarios.yaml.")
    for iid, c in el["conjoncture"].items():
        if not str(c.get("justification", "")).strip() or c.get("statut") is None or c.get("unite") not in CLES_CHOC_IND:
            raise ValueError(f"Élasticité « {iid} » : justification, statut et unite (variation_pct|points_croissance) obligatoires.")
    if "central" not in vus:
        raise ValueError("Le scénario « central » est obligatoire.")
    central = next(s for s in cfg["scenarios"] if s["id"] == "central")
    if central["chocs_indicateurs"] or central["chocs_budget"] or central["evenements"]:
        raise ValueError("Le scénario « central » ne porte aucun choc.")
    return cfg


def valider_evenement(e: dict, scenario_id: str = "?") -> None:
    inconnues = set(e) - CLES_EVENEMENT
    if inconnues:
        raise ValueError(f"Scénario « {scenario_id} », événement : clé(s) inconnue(s) {sorted(inconnues)}.")
    if not (e.get("dispositifs") or e.get("familles")):
        raise ValueError(f"Scénario « {scenario_id} », événement : `dispositifs` ou `familles` obligatoire.")
    if e.get("type") not in panel_mod.TYPES_REGL:
        raise ValueError(f"Scénario « {scenario_id} », événement : type « {e.get('type')} » inconnu.")
    if e.get("effet") not in (-2, -1, 0, 1, 2):
        raise ValueError(f"Scénario « {scenario_id} », événement : effet hors de -2..2.")


# ---------------------------------------------------------------------------------------------------------------
# Entrées

def charger_entrees(as_of: date | None = None) -> dict:
    """Entrées réelles du panel : tables de la collecte, référentiel, réglementation validée."""
    from frstrat import dispositifs
    from frstrat.collecte import lecture
    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load_aides_series(), refs)
    refs = dispositifs.etendre(refs, aides)
    return {"aides": aides, "contexte": lecture.load("contexte"), "budget": lecture.load("budget"),
            "regl": panel_mod.load_reglementation(), "refs": refs, "as_of": as_of or date.today(),
            "version_collecte": lecture.manifest().get("version"), "variations_plf": variations_plf()}


def variations_plf(annee: int = 2027, version: str | None = None, base: Path | None = None) -> dict:
    """Variation des crédits de l'État de l'année `annee` (PLF contre LFI précédente) par dispositif rattaché
    (`frstrat.budget_etat.resume`), {} si la table `budget_etat` n'est pas publiée. Indicateur approché : à ce jour, subventions de
    l'État aux opérateurs (PAP Opérateurs), non crédits du programme entier."""
    from frstrat import budget_etat
    from frstrat.collecte import lecture
    try:
        b = lecture.load("budget_etat", version, base)
    except FileNotFoundError:
        return {}
    corr = budget_etat.charger_correspondances()
    t = budget_etat.variations_dispositifs(budget_etat.variations_programmes(b), corr)
    return {"annee": annee, "dispositifs": budget_etat.resume(t, corr, annee)}


def _construire(e: dict, contexte: pd.DataFrame, budget: pd.DataFrame, regl: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame]:
    brut: dict = {}
    p = panel_mod.build(e["aides"], contexte, budget, regl, e["refs"], e["as_of"], indicateurs=e.get("indicateurs"),
                        europe=e.get("europe"), reglages=e.get("reglages"), brut_out=brut)
    return p, brut["brut"]


def panel_central(entrees: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Panel central et signaux bruts (avant rang centile)."""
    return _construire(entrees, entrees["contexte"], entrees["budget"], entrees["regl"])


def annee_base(p: pd.DataFrame) -> int:
    """Dernière année complète du panel : année à laquelle le modèle lit ses variables."""
    return int(p.loc[p["complete"].astype(bool), "annee"].max())


# ---------------------------------------------------------------------------------------------------------------
# Chocs sur les entrées

def _choquer_contexte(contexte: pd.DataFrame, chocs: dict, base: int, notes: list[str]) -> pd.DataFrame:
    """Applique chaque choc à la dernière valeur connue (année <= base) de la série."""
    c = contexte.copy()
    c["annee"] = pd.to_numeric(c["annee"], errors="coerce")
    c["valeur"] = pd.to_numeric(c["valeur"], errors="coerce").astype("float64")
    for iid, choc in (chocs or {}).items():
        spec = choc if isinstance(choc, dict) else {"variation_pct": choc}
        cible = iid
        if not (c["indicateur_id"] == cible).any() and spec.get("repli"):
            notes.append(f"Indicateur « {iid} » absent du contexte collecté : repli sur « {spec['repli']} ».")
            cible = spec["repli"]
        masque = (c["indicateur_id"] == cible) & c["valeur"].notna() & (c["annee"] <= base)
        if not masque.any():
            notes.append(f"Indicateur « {cible} » absent du contexte collecté : choc sans entrée à modifier.")
            continue
        an = int(c.loc[masque, "annee"].max())
        i = c.index[masque & (c["annee"] == an)][0]
        v = float(c.loc[i, "valeur"])
        if "points_croissance" in spec:
            prec = c[(c["indicateur_id"] == cible) & (c["annee"] == an - 1)]["valeur"].dropna()
            if prec.empty or float(prec.iloc[0]) <= 0:
                notes.append(f"Indicateur « {cible} » : pas de valeur de l'année précédente, choc en points non appliqué.")
                continue
            p0 = float(prec.iloc[0])
            c.loc[i, "valeur"] = p0 * (1.0 + (v / p0 - 1.0) + float(spec["points_croissance"]) / 100.0)
        else:
            c.loc[i, "valeur"] = v * (1.0 + float(spec["variation_pct"]) / 100.0)
    return c


def _choquer_budget(budget: pd.DataFrame, chocs: dict, refs: list[dict], base: int, as_of: date, par: dict,
                    notes: list[str]) -> pd.DataFrame:
    """Multiplie les CP du dernier PLF publié à la date de coupure de l'année de base."""
    b = budget.copy()
    if not chocs or not len(b):
        return b
    b["cp_eur"] = pd.to_numeric(b["cp_eur"], errors="coerce").astype("float64")
    cut = min(as_of, date(base, 12, 31))
    plf = b[b["etape"].astype("string") == "PLF"]
    pub = sorted(n for n in pd.to_numeric(plf["annee"]).astype(int).unique()
                 if panel_mod.date_publication_plf(int(n), par["plf_publication"]) <= cut)
    if not pub:
        notes.append("Aucun PLF publié à la date de coupure : choc budgétaire sans entrée à modifier.")
        return b
    n1 = int(pub[-1])
    suivis = sorted({str(x) for r in refs for x in (r.get("programmes_lfi") or [])})
    for prog, pct in chocs.items():
        cibles = suivis if str(prog) == "suivis" else [str(prog)]
        m = (b["etape"].astype("string") == "PLF") & (pd.to_numeric(b["annee"]).astype(int) == n1) \
            & b["programme"].astype(str).isin(cibles)
        b.loc[m, "cp_eur"] = b.loc[m, "cp_eur"] * (1.0 + float(pct) / 100.0)
    return b


def evenements_scenario(scenario: dict, refs: list[dict], base: int, libelle: str) -> list[dict]:
    """Événements fictifs du scénario, au format de reglementation.yaml, étiquetés et non écrits sur disque."""
    out = []
    for e in scenario.get("evenements") or []:
        ids = list(e.get("dispositifs") or [])
        ids += [r["id"] for r in refs if r["famille"] in (e.get("familles") or [])]
        mm, jj = (e.get("date") or "07-01").split("-")
        d = date(base, int(mm), int(jj))
        for did in sorted(dict.fromkeys(ids)):
            out.append({"date": d, "dispositif_id": did, "type": e["type"], "effet": e["effet"],
                        "source_url": f"hypothèse de scénario : {scenario['id']}",
                        "citation": f"{libelle} « {scenario['id']} » : événement fictif, ne repose sur aucun texte officiel.",
                        "scenario": scenario["id"]})
    return out


# ---------------------------------------------------------------------------------------------------------------
# Panel choqué

def _position(x: float, pool: np.ndarray) -> float:
    """Rang centile (ex æquo au milieu) de x dans `pool`."""
    return float((np.sum(pool < x) + 0.5 * np.sum(pool == x)) / len(pool))


def _appliquer_rang_historique(p_c: pd.DataFrame, brut_c: pd.DataFrame, p_s: pd.DataFrame, brut_s: pd.DataFrame,
                               base: int, signaux: list[str]) -> pd.DataFrame:
    """Remplace, pour les lignes d'année >= base, les rangs de `signaux` par rang central + écart de position historique."""
    out = p_s.copy()
    cle = ["dispositif_id", "annee"]
    c = p_c.set_index(cle)
    bc = brut_c.set_index(cle)
    bs = brut_s.set_index(cle)
    for s in signaux:
        hist = bc.loc[bc.index.get_level_values("annee") < base, s].dropna().to_numpy(float)
        for idx in out.index[out["annee"] >= base]:
            k = (out.at[idx, "dispositif_id"], out.at[idx, "annee"])
            vc, vs, rc = bc.at[k, s], bs.at[k, s], c.at[k, s]
            if np.isnan(vc) or np.isnan(vs) or np.isnan(rc):
                out.at[idx, s] = rc
                continue
            if vs == vc:
                out.at[idx, s] = rc
                continue
            pool = hist
            if pool.size == 0:      # pas d'années antérieures : repli sur la distribution centrale de la même année
                pool = bc.xs(k[1], level="annee")[s].dropna().to_numpy(float)
            out.at[idx, s] = float(np.clip(rc + _position(vs, pool) - _position(vc, pool), 0.0, 1.0))
    return out


def apply(entrees: dict, scenario: dict, central: tuple[pd.DataFrame, pd.DataFrame] | None = None,
          cfg: dict | None = None, notes: list[str] | None = None) -> pd.DataFrame:
    """Panel du scénario : lignes d'année < année de base identiques au central, lignes suivantes recalculées avec les
    entrées choquées (rang historique pour les signaux de `signaux_rang_historique`)."""
    cfg = cfg or charger()
    notes = notes if notes is not None else []
    p_c, brut_c = central if central is not None else panel_central(entrees)
    base = annee_base(p_c)
    par = entrees.get("reglages") or panel_mod.load_reglages()
    ctx = _choquer_contexte(entrees["contexte"], scenario.get("chocs_indicateurs") or {}, base, notes)
    bud = _choquer_budget(entrees["budget"], scenario.get("chocs_budget") or {}, entrees["refs"], base,
                          entrees["as_of"], par, notes)
    evs = evenements_scenario(scenario, entrees["refs"], base, cfg["evenement_libelle"])
    regl = list(entrees["regl"]) + evs
    p_s, brut_s = _construire(entrees, ctx, bud, regl)
    if evs:     # un événement fictif n'allume pas le signal pour les dispositifs qu'il ne vise pas (neutre 0,5 du panel)
        vises = {e["dispositif_id"] for e in evs}
        ref = p_c.set_index(["dispositif_id", "annee"])["s_reglementation"]
        idx = pd.MultiIndex.from_frame(p_s[["dispositif_id", "annee"]])
        hors = ~p_s["dispositif_id"].isin(vises).to_numpy()
        p_s.loc[hors, "s_reglementation"] = ref.reindex(idx).to_numpy()[hors]
    p_s = _appliquer_rang_historique(p_c, brut_c, p_s, brut_s, base, list(cfg["signaux_rang_historique"]))
    # les lignes antérieures à l'année de base sont celles du central (le scénario ne réécrit pas le passé)
    cle = ["dispositif_id", "annee"]
    ancien = p_c[p_c["annee"] < base]
    nouveau = p_s[p_s["annee"] >= base]
    res = pd.concat([ancien, nouveau[ancien.columns]], ignore_index=True)
    return res.sort_values(cle).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------------------
# Prévision avec le modèle retenu

def _modele_ml(nom: str, p_c: pd.DataFrame, base: int, par: dict):
    X, y = features.paires(p_c, base, par["modeles_dispositifs"]["borne_croissance_log"], models.formulation(nom))
    return models.creer(nom, par).fit(X, y), X


def _prevoir(m, d: pd.DataFrame, panel_s: pd.DataFrame, base: int, choix: dict, par: dict, version) -> pd.DataFrame:
    """Reprend `dispositifs.prevoir` en utilisant le modèle déjà ajusté `m` sur les variables du panel `panel_s`."""
    xp = features.a_predire(panel_s, base).reindex(d["dispositif_id"])
    g_pred = m.predict(xp)
    from frstrat.forecast import dispositifs
    d = dispositifs.ancrer(d, xp, g_pred, choix["retenu"], par["amortissement"],
                           dispositifs.partiel_en_cours(panel_s, base))   # niveau propre ou dernier montant
    central1 = d["central"].to_numpy()
    top = dict(zip(d["dispositif_id"], explain_reg.top_variables(m, xp)))
    res = np.asarray(choix.get("residus", []), float)
    md = par["modeles_dispositifs"]
    libelles = conformal.libelles_classes(md["fourchette_par_taille"]["seuils_eur"]) if md.get("fourchette_par_taille") else []
    lignes = []
    for (_, r), c1 in zip(d.iterrows(), central1):
        moy = r["ancre"] if models.formulation(choix["retenu"]) == "propre" else (
            r["moy_propre"] if pd.notna(r["moy_propre"]) else r["dernier"])
        g = (math.log1p(c1) - math.log1p(r["ancre"])) if pd.notna(c1) else float("nan")
        for an in par["horizons"]:
            h = an - base
            c = float(models.montant_prevu(r["ancre"], g, h, par["amortissement"])) if pd.notna(g) else float("nan")
            gr = c / moy - 1 if pd.notna(c) and moy > 0 else float("nan")       # HF-71 : par rapport au niveau de référence
            bas = haut = float("nan")
            classe, repli = None, False
            if r["teste"] and pd.notna(c):
                lo, hi, k, rp = conformal.bornes_par_taille(res, choix.get("residus_dernier"), r["dernier"],
                                                            md.get("fourchette_par_taille"),
                                                            choix.get("alpha", md["alpha_conforme"]), h)
                if not math.isnan(lo[0]):
                    bas, haut = c * math.exp(lo[0]), c * math.exp(hi[0])
                    classe, repli = (libelles[k[0]] if k[0] >= 0 else None), bool(rp[0])
            lignes.append({"dispositif_id": r["dispositif_id"], "horizon": an, "modele": choix["retenu"],
                           "montant_central": c, "montant_bas": bas, "montant_haut": haut,
                           "fourchette_classe": classe, "fourchette_repli": repli,
                           "croissance": c / r["dernier"] - 1 if pd.notna(c) and r["dernier"] > 0 else float("nan"),
                           "croissance_reference": gr,
                           "tendance": grid.tendance(gr, par["seuils_tendance"]), "teste": bool(r["teste"]),
                           "top_variables": top.get(r["dispositif_id"], []), "version_collecte": version})
    return pd.DataFrame(lignes, columns=COLONNES_PREVISION), g_pred


def _ecart_relatif(scen: pd.Series, central: pd.Series) -> pd.Series:
    c = central.to_numpy(float)
    s = scen.to_numpy(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        e = np.where(c > 0, s / c - 1.0, np.where((c == 0) & (s == 0), 0.0, np.nan))
    return pd.Series(e, index=scen.index)


# ---------------------------------------------------------------------------------------------------------------
# Couche structurelle : élasticités DÉCLARÉES (non estimées), séparées de la prévision ML (HF-44)

def _dernier_plf(budget: pd.DataFrame, base: int, as_of: date, par: dict) -> tuple[int | None, pd.DataFrame]:
    cut = min(as_of, date(base, 12, 31))
    plf = budget[budget["etape"].astype("string") == "PLF"].copy()
    plf["annee"] = pd.to_numeric(plf["annee"]).astype(int)
    pub = sorted(n for n in plf["annee"].unique() if panel_mod.date_publication_plf(int(n), par["plf_publication"]) <= cut)
    if not pub:
        return None, plf.iloc[0:0]
    return int(pub[-1]), plf[plf["annee"] == pub[-1]]


def detail_plf(entrees: dict, scenario: dict, cfg: dict) -> dict[str, dict]:
    """Par dispositif rattaché : variation brute des CP (PAP Opérateurs), variation plafonnée à ±`plafond`, élasticité et effet
    (= élasticité × variation plafonnée). Variation indisponible (programme sans opérateur subventionné) ou non définie
    (programme nouveau) : aucun effet (`effet` None)."""
    pl = cfg["elasticites"]["plf_2027"]
    vp = (entrees.get("variations_plf") or {}).get("dispositifs") or {}
    out = {}
    for did, x in vp.items():
        brute = x.get("var_cp")
        plaf = None if brute is None else float(np.clip(brute, -pl["plafond"], pl["plafond"]))
        out[did] = {"programmes": x["programmes"], "perimetre": x.get("perimetre"), "var_brute": brute, "var_plafonnee": plaf,
                    "plafonnee": brute is not None and abs(brute) > pl["plafond"], "cp_base": x.get("cp_base"),
                    "cp_cible": x.get("cp_cible"), "elasticite": float(pl["elasticite"]),
                    "effet": None if plaf is None else float(pl["elasticite"]) * plaf,
                    "raison": ("" if brute is not None else "variation PLF 2027 indisponible ou non définie : aucun effet")}
    return out


def effets_structurels(entrees: dict, scenario: dict, ids: list[str], base: int, cfg: dict,
                       notes: list[str] | None = None) -> pd.Series:
    """Effet relatif sur le montant de chaque dispositif (somme budget + événements + conjoncture), élasticités de
    `scenarios.yaml`. Hypothèse de scénario : non estimée, jamais lue dans les données."""
    notes = notes if notes is not None else []
    el = cfg["elasticites"]
    refs = {r["id"]: r for r in entrees["refs"]}
    eff = pd.Series(0.0, index=pd.Index(ids, name="dispositif_id"))
    # budget : variation des CP des programmes du dispositif (moyenne pondérée par les CP du dernier PLF) × élasticité
    chocs_b = scenario.get("chocs_budget") or {}
    if chocs_b:
        par = entrees.get("reglages") or panel_mod.load_reglages()
        _, plf = _dernier_plf(entrees["budget"], base, entrees["as_of"], par)
        cp = pd.to_numeric(plf["cp_eur"], errors="coerce").groupby(plf["programme"].astype(str)).sum()
        suivis = {str(x) for r in entrees["refs"] for x in (r.get("programmes_lfi") or [])}
        pct = {}
        for prog, v in chocs_b.items():
            for q in (suivis if str(prog) == "suivis" else {str(prog)}):
                pct[q] = float(v) / 100.0
        directs = {str(x) for x in el["budget"]["programmes_directs"]}
        for did in ids:
            progs = [str(x) for x in (refs.get(did, {}).get("programmes_lfi") or [])]
            if not progs:
                continue
            w = np.array([cp.get(q, 0.0) for q in progs], float)
            v = np.array([pct.get(q, 0.0) for q in progs], float)
            var = float((w * v).sum() / w.sum()) if w.sum() > 0 else float(v.mean())
            k = el["budget"]["directe"] if directs & set(progs) else el["budget"]["defaut"]
            eff[did] += k * var
    # scénario « PLF 2027 » (HF-88) : variation plafonnée des crédits du programme rattaché × élasticité déclarée
    if scenario.get("variation_credits"):
        for did, x in detail_plf(entrees, scenario, cfg).items():
            if did in eff.index and x["effet"] is not None:
                eff[did] += x["effet"]
        if not (entrees.get("variations_plf") or {}).get("dispositifs"):
            notes.append("Table budget_etat absente de la collecte : le scénario « PLF 2027 » n'a aucun effet.")
    # événements fictifs : effet ±1 -> ± effet_pct_par_point
    for e in scenario.get("evenements") or []:
        vises = list(e.get("dispositifs") or []) + [r["id"] for r in entrees["refs"] if r["famille"] in (e.get("familles") or [])]
        for did in set(vises) & set(ids):
            eff[did] += e["effet"] * el["evenement"]["effet_pct_par_point"] / 100.0
    # conjoncture : effet proportionnel à l'ampleur du choc par rapport au choc de référence
    for iid, choc in (scenario.get("chocs_indicateurs") or {}).items():
        conf = el["conjoncture"].get(iid)
        if conf is None:
            notes.append(f"Aucune élasticité déclarée pour « {iid} » : pas d'effet structurel.")
            continue
        spec = choc if isinstance(choc, dict) else {"variation_pct": choc}
        x = float(spec.get(conf["unite"], 0.0))
        k = conf["effet_pct"] / 100.0 * x / float(conf["choc_reference"])
        for did in ids:
            fam = refs.get(did, {}).get("famille", "autre")
            if conf.get("familles") is not None and fam not in conf["familles"]:
                continue
            if fam in (conf.get("familles_hors") or []):
                continue
            eff[did] += k
    return eff.clip(lower=-1.0)


# ---------------------------------------------------------------------------------------------------------------
# Exécution de tous les scénarios

def _signaux_modifies(p_c: pd.DataFrame, p_s: pd.DataFrame, base: int) -> dict:
    a = p_c[p_c["annee"] == base].set_index("dispositif_id")
    b = p_s[p_s["annee"] == base].set_index("dispositif_id")
    out = {}
    for s in panel_mod.SIGNAUX:
        x, y = a[s].astype(float), b[s].reindex(a.index).astype(float)
        d = (y - x)
        changed = ~((x == y) | (x.isna() & y.isna()))
        if changed.any():
            ecart = d[changed].dropna()
            out[s] = {"n_dispositifs": int(changed.sum()), "valeur_moyenne_scenario": float(y[changed].mean()),
                      "ecart_moyen": float(ecart.mean()) if len(ecart) else None}
    return out


def _notes_modele(m, X_train: pd.DataFrame, X_c: pd.DataFrame, panel_s: pd.DataFrame, base: int, signaux: dict,
                  g_c: np.ndarray, g_s: np.ndarray, d: pd.DataFrame, nom: str) -> list[str]:
    """Pour chaque signal modifié, mesure si le modèle réagit ; explique l'absence de réaction."""
    notes = []
    xs = features.a_predire(panel_s, base).reindex(d["dispositif_id"])
    for s in signaux:
        x = X_c.copy()
        x[s] = xs[s].to_numpy()
        eff = float(np.nanmax(np.abs(m.predict(x) - g_c))) if len(x) else 0.0
        if eff > 1e-12:
            continue
        if s in X_train and X_train[s].notna().sum() == 0:
            raison = (f"{s} est entièrement manquant à l'apprentissage (aucune valeur dans les paires d'entraînement), "
                      "la variable est donc constante et reçoit un coefficient nul")
        elif s in X_train and X_train[s].nunique(dropna=True) <= 1:
            raison = f"{s} est constant à l'apprentissage"
        else:
            raison = f"le modèle « {nom} » n'utilise pas {s} (effet nul sur la croissance prévue)"
        notes.append(f"Le modèle retenu ne réagit pas à la modification de {s} car {raison}.")
    return notes


def _notes_entrees(scenario: dict, entrees: dict, p_c: pd.DataFrame) -> list[str]:
    """Chocs qui ne touchent aucune entrée utilisée par le panel."""
    notes = []
    ind = entrees.get("indicateurs")
    if ind is None:
        ind, _ = panel_mod.load_indicateurs()
    utilises = {i["id"] for i in ind}
    for iid, choc in (scenario.get("chocs_indicateurs") or {}).items():
        spec = choc if isinstance(choc, dict) else {}
        cible = iid
        if not (entrees["contexte"]["indicateur_id"] == iid).any() and spec.get("repli"):
            cible = spec["repli"]
        if cible not in utilises:
            notes.append(f"Le choc sur « {cible} » ne change aucun signal : cet indicateur n'est relié à aucune famille de "
                         "dispositifs dans config/fr/indicateurs.yaml (il n'entre pas dans s_contexte).")
    ids = set(p_c["dispositif_id"])
    for e in scenario.get("evenements") or []:
        cibles = list(e.get("dispositifs") or []) + [r["id"] for r in entrees["refs"] if r["famille"] in (e.get("familles") or [])]
        absents = [c for c in dict.fromkeys(cibles) if c not in ids]
        if cibles and len(absents) == len(set(cibles)):
            notes.append(f"L'événement de scénario ne touche aucune ligne du panel : {', '.join(absents)} "
                         "n'a pas de montants dans les données ouvertes collectées.")
        elif absents:
            notes.append(f"Dispositifs ciblés absents du panel (aucun montant collecté) : {', '.join(absents)}.")
    return notes


def executer(entrees: dict, choix: dict, cfg: dict | None = None, ids: list[str] | None = None) -> tuple[pd.DataFrame, dict]:
    """Prévision de tous les scénarios. Renvoie (tableau, méta) ; le modèle n'est ajusté qu'une fois."""
    cfg = cfg or charger()
    par = entrees.get("reglages_forecast") or load_reglages()
    version = entrees.get("version_collecte")
    central = panel_central(entrees)
    p_c = central[0]
    base = annee_base(p_c)
    nom = choix["retenu"]
    d = baselines.historique(p_c, base)
    fit = None
    if nom in models.NOMS:
        fit = _modele_ml(nom, p_c, base, par)
    scenarios = [s for s in cfg["scenarios"] if ids is None or s["id"] in ids]
    morceaux, meta_s = [], {}
    prev_c = None
    g_c = X_c = None
    for sc in scenarios:
        notes: list[str] = []
        p_s = apply(entrees, sc, central, cfg, notes)
        if fit is not None:
            m, X_train = fit
            prev, g = _prevoir(m, d, p_s, base, choix, par, version)
            if X_c is None:
                X_c = features.a_predire(p_c, base).reindex(d["dispositif_id"])
                g_c = m.predict(X_c)
        else:       # modèle sans variables d'apprentissage ré-ajustables ici : appliqué tel quel au panel choqué
            from frstrat.forecast import dispositifs
            prev = dispositifs.prevoir(p_s, choix, version, reglages=par)[COLONNES_PREVISION]   # mêmes colonnes que le chemin ML
            g = None
            notes.append(f"Le modèle retenu « {nom} » est recalculé sur le panel du scénario (pas d'ajustement unique).")
        signaux = _signaux_modifies(p_c, p_s, base)
        notes += _notes_entrees(sc, entrees, p_c)
        if prev_c is None:
            prev_c = prev          # le central est le premier scénario traité (effet structurel nul)
        prev = prev.copy()
        prev["effet_ml"] = _ecart_relatif(prev["montant_central"], prev_c["montant_central"])
        struct = effets_structurels(entrees, sc, list(d["dispositif_id"]), base, cfg, notes)
        prev["effet_structurel"] = prev["dispositif_id"].map(struct).fillna(0.0).to_numpy()
        for col in ("montant_central", "montant_bas", "montant_haut"):
            prev[col] = prev[col] * (1.0 + prev["effet_structurel"])
        prev["ecart_vs_central"] = _ecart_relatif(prev["montant_central"], prev_c["montant_central"])
        prev.insert(0, "scenario_id", sc["id"])
        morceaux.append(prev)
        if sc["id"] != "central" and fit is not None:
            notes += _notes_modele(fit[0], fit[1], X_c, p_s, base, signaux, g_c, g, d, nom)
        if sc["id"] != "central" and not signaux and not any("ne change aucun signal" in n or "ne touche aucune" in n
                                                              for n in notes):
            notes.append("Aucun signal du panel n'est modifié par ce scénario.")
        if sc["id"] != "central":
            ml0 = prev["effet_ml"].abs().max() < 1e-12
            st0 = prev["effet_structurel"].abs().max() < 1e-12
            ABS = " ; ".join(f"{c} n'est pas dans les données ouvertes par bénéficiaire" for c in
                             [x for e in sc["evenements"] for x in (e.get("dispositifs") or []) if x not in set(d["dispositif_id"])])
            origines = ["Deux origines distinguées : `effet_ml` = écart dû au modèle retenu appliqué aux signaux choqués ; "
                        "`effet_structurel` = élasticités déclarées de scenarios.yaml (hypothèse de scénario, élasticité "
                        "déclarée, non estimée) ; `ecart_vs_central` = effet total (1 + ml) × (1 + structurel) − 1."]
            if ml0:
                origines.append("effet_ml nul : le modèle retenu ne réagit pas à ce choc (voir les raisons ci-dessous).")
            if st0:
                origines.append("effet_structurel nul : aucun dispositif du panel n'est visé par une élasticité déclarée"
                                + (f" ({ABS})." if ABS else "."))
                if ABS:
                    origines.append("CIR/CII absents des données ouvertes par bénéficiaire : le scénario ne peut pas les chiffrer.")
            notes[0:0] = origines
        meta_s[sc["id"]] = {"nom": sc["nom"], "description": sc["description"], "notes": notes,
                            "signaux_modifies": signaux}
        if sc.get("variation_credits"):
            meta_s[sc["id"]]["plf_2027"] = {"annee": sc["variation_credits"]["annee"], "plafond": cfg["elasticites"]["plf_2027"]["plafond"],
                                            "elasticite": cfg["elasticites"]["plf_2027"]["elasticite"],
                                            "statut": cfg["elasticites"]["plf_2027"]["statut"],
                                            "indicateur": "approché : variation des subventions de l'État aux opérateurs (PAP Opérateurs), "
                                                          "non des crédits du programme entier",
                                            "dispositifs": detail_plf(entrees, sc, cfg)}
    if scenarios and scenarios[0]["id"] != "central":
        raise ValueError("Le scénario « central » doit venir en premier.")
    res = pd.concat(morceaux, ignore_index=True)
    return res, {"modele": nom, "annee_base": base, "scenarios": meta_s, "version_collecte": version,
                 "as_of": entrees["as_of"].isoformat()}


def run_all(entrees: dict | None = None, choix: dict | None = None, cfg: dict | None = None) -> pd.DataFrame:
    """Tous les scénarios : `scenario_id` + colonnes de forecast_dispositifs + `ecart_vs_central` (relatif au central).

    Les notes et la sensibilité sont dans `resultat.attrs["meta"]`. Sans argument : données réelles de la collecte et
    modèle retenu de data/fr/processed/modeles_dispositifs.json."""
    if entrees is None:
        entrees = charger_entrees()
    if choix is None:
        with open(PROCESSED / "modeles_dispositifs.json", encoding="utf-8") as f:
            choix = json.load(f)["choix"]
    res, meta = executer(entrees, choix, cfg)
    meta["sensibilite"] = sensibilite(res, entrees["refs"])
    res.attrs["meta"] = meta
    return res


def sensibilite(res: pd.DataFrame, refs: list[dict]) -> dict:
    """Écart relatif moyen au central 2027-2029 : par scénario (moyenne simple et pondérée par le central) et par famille."""
    fam = {r["id"]: r["famille"] for r in refs}
    d = res.copy()
    d["famille"] = d["dispositif_id"].map(fam).fillna("autre")
    cen = d[d["scenario_id"] == "central"].set_index(["dispositif_id", "horizon"])["montant_central"]
    d["central"] = [cen.get((a, b), np.nan) for a, b in zip(d["dispositif_id"], d["horizon"])]
    out = {}
    for sid, g in d.groupby("scenario_id", sort=False):
        ok = g["ecart_vs_central"].notna()
        pond = g[g["central"] > 0]
        out[sid] = {
            "ecart_moyen": _m(g.loc[ok, "ecart_vs_central"]),
            "ecart_pondere": float(pond["montant_central"].sum() / pond["central"].sum() - 1.0) if len(pond) else None,
            "par_horizon": {int(h): _m(x["ecart_vs_central"]) for h, x in g.groupby("horizon")},
            "par_famille": {f: _m(x["ecart_vs_central"]) for f, x in g.groupby("famille")},
            "par_famille_ml": {f: _m(x["effet_ml"]) for f, x in g.groupby("famille")},
            "par_famille_structurel": {f: _m(x["effet_structurel"]) for f, x in g.groupby("famille")},
            "ecart_moyen_ml": _m(g["effet_ml"]), "ecart_moyen_structurel": _m(g["effet_structurel"]),
        }
    return out


def _m(s: pd.Series) -> float | None:
    s = s.dropna()
    return float(s.mean()) if len(s) else None


# ---------------------------------------------------------------------------------------------------------------
# Commande

def resume(res: pd.DataFrame) -> str:
    meta = res.attrs["meta"]
    L = [f"Modèle retenu : {meta['modele']} ; année de base {meta['annee_base']} ; collecte {meta['version_collecte']}.", "",
         "Écart relatif moyen au central, 2027-2029 (moyenne simple / pondérée par le montant central) :"]
    for sid, s in meta["sensibilite"].items():
        f = lambda v: "n/d" if v is None else f"{100 * v:+.2f} %"
        L.append(f"  {sid:26}{f(s['ecart_moyen']):>10}{f(s['ecart_pondere']):>10}")
        for n in meta["scenarios"][sid]["notes"]:
            L.append(f"      - {n}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> Path:
    ap = argparse.ArgumentParser(prog="python -m frstrat.forecast.scenarios",
                                 description="Scénarios 2027-2029 appliqués au modèle retenu.")
    ap.add_argument("--out", default=None, help="dossier de sortie (data/fr/processed par défaut)")
    args = ap.parse_args(argv)
    sortie = Path(args.out) if args.out else PROCESSED
    res = run_all()
    sortie.mkdir(parents=True, exist_ok=True)
    out = sortie / "scenarios.parquet"
    res.to_parquet(out, index=False)
    meta = deepcopy(res.attrs["meta"])
    meta["schema"] = 1
    with open(sortie / "scenarios.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2, default=str)
    print(resume(res))
    print(f"\nÉcrit : {out} et {sortie / 'scenarios.json'}")
    return out


if __name__ == "__main__":
    main()
