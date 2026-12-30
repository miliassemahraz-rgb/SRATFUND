"""Chaînage de la stratégie : `python -m frstrat strategie` (D2, Task 13).

Enchaîne panel -> dispositifs -> cellules -> aap -> scénarios -> mcda (classement, feuille de route, justifications).
Chaque étape s'exécute dans `eustrat.runlog.run` (journal d'exécution). Les résultats sont écrits dans un dossier
provisoire puis publiés sous `results/fr/<AAAA-Sss>/` (version = semaine de la collecte lue) ; `results/fr/CURRENT` n'est
mis à jour qu'après la réussite de TOUTES les étapes demandées. En cas d'échec : `CURRENT` et la version précédente sont
intacts, le code de sortie est non nul et un message explique quelle étape a échoué.

Les étapes d'entraînement écrivent dans `data/fr/processed/` (cache de travail, ignoré par git) ; `--etapes mcda`
réutilise ce cache sans réentraîner (refusé si le cache vient d'une autre version de collecte).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import traceback
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from eustrat import runlog
from frstrat import ciblage_profil, historique, mcda, pertinence, strategie, targeting
from frstrat.collecte import lecture
from frstrat.config import PROCESSED, RESULTS
from frstrat.justification import compacter, fiabilite_dispositifs

ETAPES = ("panel", "dispositifs", "cellules", "aap", "scenarios", "mcda")
TABLES_COPIEES = ("forecast_dispositifs", "forecast_cellules", "activites", "correlations", "scenarios")


class EtapeEchouee(RuntimeError):
    """Une étape de la chaîne a échoué : la version précédente reste la version courante."""


@dataclass
class Contexte:
    version: str                                  # version de collecte lue, AAAA-Sss
    processed: Path = PROCESSED
    resultats: Path = RESULTS
    collecte_base: Path | None = None
    catalogue: Path | None = None
    sans_deduites: bool = False
    profil: dict = field(default_factory=lambda: {"section_naf": "*", "categorie": "*", "region_code": "*"})
    provisoire: Path | None = None
    notes: dict = field(default_factory=dict)     # informations recueillies par les étapes (statut AAP, etc.)


# ---------------------------------------------------------------------------------------------------------------
# Étapes d'entraînement (appellent les commandes des modules, sans argument de ligne de commande héritée)
def _etape_panel(ctx: Contexte) -> None:
    from frstrat import panel
    panel.main(["--out", str(ctx.processed / "panel.parquet")])


def _etape_dispositifs(ctx: Contexte) -> None:
    from frstrat.forecast import dispositifs
    dispositifs.main(["--out", str(ctx.processed)])


def _etape_cellules(ctx: Contexte) -> None:
    from frstrat.forecast import cells
    cells.main(["--out", str(ctx.processed)])


def editions_aap(ctx: Contexte) -> pd.DataFrame | None:
    """Table des éditions d'appels : catalogue publié (ou `--catalogue`) + éditions déduites des aides.

    Renvoie None si la table `aap` n'est pas encore publiée par la collecte : la section AAP reste « en attente de
    collecte » et la chaîne continue."""
    from frstrat import aap_deduites, dispositifs
    from frstrat.forecast import aap
    try:
        cat = pd.read_parquet(ctx.catalogue) if ctx.catalogue else lecture.load("aap", ctx.version, ctx.collecte_base)
    except FileNotFoundError:
        return None
    parts = [cat]
    if not ctx.sans_deduites:
        refs = dispositifs.load()
        aides = dispositifs.assign(lecture.load_aides_series(ctx.version, ctx.collecte_base), refs)
        refs = dispositifs.etendre(refs, aides)
        ded = aap_deduites.vagues(aides, refs, ecart_jours=aap.charger_reglages()["ecart_vague_jours"])
        deja = set(cat["dispositif_id"].dropna()) if "dispositif_id" in cat.columns else set()
        parts.append(ded[~ded["dispositif_id"].isin(deja)])        # le catalogue officiel prime sur la déduction
    return pd.concat([p for p in parts if len(p)], ignore_index=True)


def _etape_aap(ctx: Contexte) -> None:
    from frstrat.forecast import aap, backtest
    ed = editions_aap(ctx)
    sortie_pq, sortie_js = ctx.processed / "forecast_aap.parquet", ctx.processed / "modeles_aap.json"
    if ed is None:
        for p in (sortie_pq, sortie_js):              # pas de prévision d'une collecte antérieure : elle serait périmée
            p.unlink(missing_ok=True)
        ctx.notes["aap"] = "en attente de collecte"
        print("Table « aap » non publiée par la collecte : section AAP en attente de collecte.")
        return
    fd = pd.read_parquet(ctx.processed / "forecast_dispositifs.parquet")
    res = aap.prevoir_aap(ed, forecast_dispositifs=fd, version_collecte=ctx.version)
    res["previsions"].to_parquet(sortie_pq, index=False)
    backtest.ecrire(res["modeles"], sortie_js)
    ed.to_parquet(ctx.processed / "editions_aap.parquet", index=False)   # pour les profils éligibles de la feuille de route
    ctx.notes["aap"] = f"{len(ed)} éditions, {res['previsions']['serie'].nunique()} séries"


def _etape_scenarios(ctx: Contexte) -> None:
    from frstrat.forecast import scenarios
    scenarios.main(["--out", str(ctx.processed)])


# ---------------------------------------------------------------------------------------------------------------
# Accessibilité (aides) : seule étape qui lit les lignes d'aides, pour des indicateurs agrégés
def accessibilite_dispositifs(aides: pd.DataFrame, profil: dict, annees) -> pd.DataFrame:
    """Index `dispositif_id` : `indice`, `concentration_top10`, `part_primo`, `n_beneficiaires`, `ticket` (montant moyen
    par aide sur les années données)."""
    acc = targeting.accessibilite(aides, profil, annees=annees).set_index("dispositif_id")
    a = aides[aides["annee"].isin(list(annees)) & aides["dispositif_id"].notna()]
    acc["ticket"] = pd.to_numeric(a["montant_eur"], errors="coerce").groupby(a["dispositif_id"]).mean()
    return acc


def accessibilite_profils(aides: pd.DataFrame, profils: list[tuple[str, str]], annees) -> pd.DataFrame:
    """Index (section_naf, categorie) : `indice` et `part_primo` moyens des dispositifs, pondérés par le montant du profil."""
    lignes = {}
    for s, k in profils:
        acc = targeting.accessibilite(aides, {"section_naf": s, "categorie": k, "region_code": "*"}, annees=annees)
        w = acc["montant_profil"].where(acc["montant_profil"] > 0, 0.0)

        def moy(col):
            ok = acc[col].notna() & (w > 0)
            return float(np.average(acc.loc[ok, col], weights=w[ok])) if ok.any() else float("nan")
        lignes[(s, k)] = {"indice": moy("indice"), "part_primo": moy("part_primo")}
    out = pd.DataFrame.from_dict(lignes, orient="index") if lignes else pd.DataFrame(columns=["indice", "part_primo"])
    out.index = pd.MultiIndex.from_tuples(list(lignes), names=["section_naf", "categorie"]) if lignes else out.index
    return out


# ---------------------------------------------------------------------------------------------------------------
def _json(chemin: Path):
    return json.loads(chemin.read_text(encoding="utf-8")) if chemin.is_file() else None


def _sha(chemin: Path) -> str | None:
    return hashlib.sha256(chemin.read_bytes()).hexdigest() if chemin.is_file() else None


def _verifier_version(ctx: Contexte, md: dict, mc: dict, fd: pd.DataFrame) -> None:
    for nom, v in (("modeles_dispositifs.json", md.get("version_collecte")), ("modeles_cellules.json", mc.get("version_collecte")),
                   ("forecast_dispositifs.parquet", fd["version_collecte"].dropna().iloc[0] if "version_collecte" in fd.columns
                    and fd["version_collecte"].notna().any() else None)):
        if v != ctx.version:
            raise EtapeEchouee(f"{nom} date de la collecte « {v} », la collecte lue est « {ctx.version} » : relancer la "
                               f"chaîne sans `--etapes` (ou avec les étapes d'entraînement) avant l'étape mcda.")


def _nettoyer(x):
    """Rend un dictionnaire sérialisable en JSON strict (NaN -> null, numpy -> Python)."""
    if isinstance(x, dict):
        return {str(k): _nettoyer(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nettoyer(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, np.ndarray):
        return _nettoyer(x.tolist())
    if isinstance(x, (np.bool_,)):
        return bool(x)
    if x is pd.NA:
        return None
    return x


def _arrondir(x, n: int = 6):
    if isinstance(x, dict):
        return {k: _arrondir(v, n) for k, v in x.items()}
    if isinstance(x, list):
        return [_arrondir(v, n) for v in x]
    return round(x, n) if isinstance(x, float) else x


def _ecrire_json(chemin: Path, obj, compact: bool = False) -> None:
    obj = _nettoyer(obj)
    if compact:
        chemin.write_text(json.dumps(_arrondir(obj), ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                          encoding="utf-8")
    else:
        chemin.write_text(json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False), encoding="utf-8")


def _sans_residus(md: dict) -> dict:
    """Copie du modèle sans les listes de résidus conformes (volumineuses, sans intérêt pour la lecture)."""
    out = json.loads(json.dumps(md))
    ch = out.get("choix") or {}
    if isinstance(ch, dict):
        ch.pop("residus", None)
        ch.pop("residus_dernier", None)
    return out


def _separer_modeles(md: dict | None, mc: dict | None, ma: dict | None) -> tuple[dict, dict]:
    """(backtest, modeles) : mesures des candidats d'un côté, modèles retenus, raisons et explications de l'autre."""
    bt, mod = {}, {}
    if md:
        md = _sans_residus(md)
        bt["dispositifs"] = {k: md[k] for k in ("cibles", "ignorees", "effectifs", "candidats", "historique") if k in md}
        mod["dispositifs"] = {k: v for k, v in md.items() if k not in bt["dispositifs"]}
    if mc:
        bt["cellules"] = {c: {"candidats": v.get("candidats"), "par_periode": v.get("par_periode"),
                              "periodes_test": v.get("periodes_test")} for c, v in (mc.get("cibles") or {}).items()}
        mod["cellules"] = {**{k: v for k, v in mc.items() if k != "cibles"},
                           "cibles": {c: {k: v for k, v in t.items() if k not in ("candidats", "par_periode")}
                                      for c, t in (mc.get("cibles") or {}).items()}}
    if ma:
        bt["aap"] = {k: ma[k] for k in ("candidats", "par_origine", "plis", "effectifs") if k in ma}
        mod["aap"] = {k: v for k, v in ma.items() if k not in bt["aap"]}
    return bt, mod


def _budget_etat(ctx: Contexte, sortie: Path) -> dict | None:
    """Crédits de l'État par dispositif rattaché (PLF 2027 contre LFI 2026) et par programme : écrit `budget_etat.json`
    (indicateur approché, voir `frstrat/budget_etat.py`). None si la table `budget_etat` n'est pas publiée par la collecte."""
    from frstrat import budget_etat
    try:
        b = lecture.load("budget_etat", ctx.version, ctx.collecte_base)
    except FileNotFoundError:
        _ecrire_json(sortie / "budget_etat.json", {"present": False})
        return None
    corr = budget_etat.charger_correspondances()
    v = budget_etat.variations_programmes(b)
    t = budget_etat.variations_dispositifs(v, corr)
    annee = int(pd.to_numeric(b.loc[b["etape"] == "plf", "annee"]).max())
    etapes_lfi = b[(b["etape"] == "lfi") & (pd.to_numeric(b["annee"]) >= annee)]
    etape = "lfi" if len(etapes_lfi) else "plf"
    prog = v[v["annee"] == annee]
    libelles = b.dropna(subset=["programme_libelle"]).drop_duplicates("programme_code").set_index("programme_code")["programme_libelle"]
    jeux = (b.sort_values("publie_le").groupby("jeu").agg(source_url=("source_url", "first"), licence=("licence", "first"),
                                                          publie_le=("publie_le", "max"), annee_min=("annee", "min"),
                                                          annee_max=("annee", "max")).reset_index())
    nan = lambda x: None if x is None or (isinstance(x, float) and np.isnan(x)) else x     # noqa: E731
    res = {"present": True, "annee": annee, "etape": etape,
           "etape_libelle": f"PLF {annee} déposé (LFI {annee} non publiée dans les jeux ouverts)" if etape == "plf" else f"LFI {annee} promulguée",
           "indicateur": "approché : variation des subventions de l'État aux opérateurs (PAP Opérateurs), non des crédits du programme entier",
           "dispositifs": budget_etat.resume(t, corr, annee),
           "programmes": [{"code": str(r["programme_code"]), "libelle": str(libelles.get(r["programme_code"], "")),
                           "perimetre": r["perimetre"], "cp_base": nan(r["cp_base"]), "cp_cible": nan(r["cp_cible"]),
                           "var_cp": nan(r["var_cp"]), "ae_base": nan(r["ae_base"]), "ae_cible": nan(r["ae_cible"]),
                           "var_ae": nan(r["var_ae"]), "remarque": r["remarque"]} for _, r in prog.iterrows()],
           "jeux": [{"jeu": r["jeu"], "source_url": r["source_url"], "licence": r["licence"],
                     "publie_le": None if pd.isna(r["publie_le"]) else str(r["publie_le"])[:10],
                     "annees": f"{int(r['annee_min'])}-{int(r['annee_max'])}"} for _, r in jeux.iterrows()]}
    _ecrire_json(sortie / "budget_etat.json", res)
    return res


def _etape_mcda(ctx: Contexte) -> None:
    from frstrat import dispositifs
    P = ctx.processed
    fd, fc = pd.read_parquet(P / "forecast_dispositifs.parquet"), pd.read_parquet(P / "forecast_cellules.parquet")
    act = pd.read_parquet(P / "activites.parquet")
    sc = pd.read_parquet(P / "scenarios.parquet")
    md, mc, ma = _json(P / "modeles_dispositifs.json"), _json(P / "modeles_cellules.json"), _json(P / "modeles_aap.json")
    scmeta = _json(P / "scenarios.json") or {}
    if md is None or mc is None:
        raise EtapeEchouee("modeles_dispositifs.json ou modeles_cellules.json absent de data/fr/processed : lancer "
                           "d'abord les étapes dispositifs et cellules.")
    _verifier_version(ctx, md, mc, fd)
    faap = pd.read_parquet(P / "forecast_aap.parquet") if (P / "forecast_aap.parquet").is_file() and ma else None
    if faap is not None and "version_collecte" in faap.columns and faap["version_collecte"].dropna().iloc[:1].tolist() not in ([], [ctx.version]):
        raise EtapeEchouee("forecast_aap.parquet date d'une autre collecte que celle lue : relancer l'étape aap.")
    manifest = lecture.manifest(ctx.version, ctx.collecte_base)
    ref = date.fromisoformat(manifest["date"]) if manifest.get("date") else date.today()
    base_annee = int(scmeta.get("annee_base") or (min(strategie.HORIZONS) - 2))
    annees = range(2022, base_annee + 1)
    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load_aides_series(ctx.version, ctx.collecte_base), refs)
    refs = dispositifs.etendre(refs, aides)
    cfg = mcda.charger_config()
    criteres = cfg["criteres"]
    w, r_ahp = strategie.poids_ahp(cfg)
    crit_p, w_p = strategie.criteres_profil(cfg)

    acc = accessibilite_dispositifs(aides, ctx.profil, annees)
    reg_p = pertinence.charger_reglages()
    fenetre_p = range(base_annee - int(reg_p.get("fenetre_annees", 5)) + 1, base_annee + 1)
    pert = pertinence.statuts(pertinence.mesurer(aides, fenetre_p), reg_p)
    fiab_d = fiabilite_dispositifs(md)
    options = {"dispositif": strategie.options_dispositifs(fd, fc, acc, refs, fiab_d)}
    if faap is not None:
        options["aap"] = strategie.options_aap(faap, acc, ma, ref)
    rec = fc[fc["recommandable"].astype(bool) & (fc["section_naf"] != "inconnue") & (fc["categorie"] != "inconnue")]
    profils = sorted(set(zip(rec["section_naf"], rec["categorie"])))
    options["profil"] = strategie.options_profils(fc, accessibilite_profils(aides, profils, annees))
    pert_aap = None
    if faap is not None:
        ed_pq0 = P / "editions_aap.parquet"
        benef = beneficiaires_par_serie(pd.read_parquet(ed_pq0)) if ed_pq0.is_file() else {}
        series = faap.drop_duplicates("serie")[["serie", "origine", "dispositif_id"]]
        pert_aap = pertinence.statuts_series(series, benef, pert.set_index("dispositif_id"))
    options, hors_cible = strategie.appliquer_pertinence(options, pert, pert_aap)
    # HF-90 : profils écartés (section NAF exclue, profil sans dispositif accessible) AVANT classement et robustesse
    regles_cp = ciblage_profil.charger_reglages()
    ids_cibles = sorted(options["dispositif"]["option_id"].astype(str).unique())
    tables_cp = ciblage_profil.calculer(aides, ids_cibles, fenetre_p, regles_cp)
    ecartes = ciblage_profil.profils_ecartes(profils, *tables_cp, regles_cp)
    act = ciblage_profil.retirer_activites(act, regles_cp)     # « Activités à prospecter » : même liste d'exclusion (21/12/2026)
    options, profils_ecartes = strategie.ecarter_profils(options, ecartes)
    res = strategie.mcda_complet(options, criteres, w, crit_p, w_p, cfg, sc)
    m = res["mcda"]
    if not len(m):
        raise EtapeEchouee("Aucune option classable : le classement multicritère est vide.")
    mentions = strategie.mentions(md, mc, ma)
    m["mention"] = m["type"].map(mentions)
    ctx_j = strategie.contexte(ctx.version, manifest, {"dispositifs": md, "cellules": mc, "aap": ma}, res, fd,
                               criteres + [strategie.CRITERE_PRIMO], base_annee, pert)
    eligibles = {}
    ed_pq = P / "editions_aap.parquet"
    if faap is not None and ed_pq.is_file():
        eligibles = _profils_eligibles(pd.read_parquet(ed_pq))
    feuille = strategie.feuille_de_route(m, res["robustesse"], act, faap is not None, mentions, base_annee, eligibles)
    just = strategie.justifier(ctx_j, act)
    manques = [f for f in feuille["fiche_id"].dropna().unique() if f not in just]
    if manques:
        raise EtapeEchouee(f"Éléments de la feuille de route sans fiche de justification : {manques[:5]}.")

    sortie = ctx.provisoire
    sortie.mkdir(parents=True, exist_ok=True)
    mention_par_table = {"forecast_dispositifs": mentions["dispositif"], "scenarios": mentions["dispositif"],
                         "forecast_cellules": mentions["profil"], "activites": mentions["profil"], "correlations": mentions["profil"],
                         "forecast_aap": mentions.get("aap")}
    for t in TABLES_COPIEES + ("forecast_aap",):
        src = P / f"{t}.parquet"
        if src.is_file() and (t != "forecast_aap" or faap is not None):
            d = act.copy() if t == "activites" else pd.read_parquet(src)
            d["mention"] = mention_par_table[t]
            d.to_parquet(sortie / f"{t}.parquet", index=False)
    acc.reset_index().to_parquet(sortie / "accessibilite.parquet", index=False)
    m.to_parquet(sortie / "mcda.parquet", index=False)
    pert.to_parquet(sortie / "pertinence.parquet", index=False)
    if pert_aap is not None:
        pert_aap.to_parquet(sortie / "pertinence_aap.parquet", index=False)
    hors_cible.to_parquet(sortie / "hors_cible.parquet", index=False)
    meta_ciblage = ciblage_profil.ecrire(aides, ids_cibles, fenetre_p, sortie, regles_cp, tables=tables_cp)   # HF-89
    profils_ecartes.to_parquet(sortie / "profils_ecartes.parquet", index=False)
    meta_ciblage["activites_retirees"] = ciblage_profil.sections_retirees_activites(regles_cp)
    meta_ciblage["profils_ecartes"] = {k: int((profils_ecartes["motif_code"] == k).sum()) for k in ciblage_profil.MOTIFS}
    res["robustesse"].to_parquet(sortie / "mcda_robustesse.parquet", index=False)
    feuille.to_parquet(sortie / "feuille_de_route.parquet", index=False)
    strategie.historique_dispositifs(aides, range(base_annee - 4, base_annee + 2)).to_parquet(
        sortie / "historique_dispositifs.parquet", index=False)      # 5 années complètes + année en cours (partielle)
    depasses = (sorted(fd.loc[fd["depassement_annee_en_cours"].astype(bool), "dispositif_id"].astype(str).unique())
                if "depassement_annee_en_cours" in fd.columns else None)
    budget = _budget_etat(ctx, sortie)
    credits_snap = None
    if budget:
        credits_snap = {"etape": budget["etape"], "annee": budget["annee"],
                        "dispositifs": {k: [None if v["var_cp"] is None else round(v["var_cp"], 4), v["cp_cible"]]
                                        for k, v in budget["dispositifs"].items() if v["cp_cible"] is not None}}
    try:
        from frstrat.collecte import lecture as _lec
        _q = {k: (v.get("qualite") or {}).get("sante") for k, v in (_lec.manifest(ctx.version).get("sources") or {}).items()}
        _q = {k: v for k, v in _q.items() if v} or None
    except (OSError, ValueError, KeyError):
        _q = None
    ctx.notes["instantane"] = historique.instantane(
        ctx.version, m, res["robustesse"], pert, _opportunites_ouvertes(ctx), jour=date.today(), collecte=ctx.version,
        depassements=depasses, credits=credits_snap, qualite=_q)
    effet_plf = strategie.effet_scenario_plf(res["details"], sc, m, res["robustesse"], cfg)
    if effet_plf is not None:
        scmeta["classement_plf_2027"] = effet_plf
    paliers = strategie.synthese_paliers(res["robustesse"], m, cfg)
    if paliers is not None:
        _ecrire_json(sortie / "paliers.json", paliers)
    _ecrire_json(sortie / "justifications.json", compacter(just), compact=True)
    bt, mod = _separer_modeles(md, mc, ma)
    _ecrire_json(sortie / "backtest.json", bt)
    _ecrire_json(sortie / "modeles.json", mod)
    if (P / "scenarios.json").is_file():
        _ecrire_json(sortie / "scenarios.json", scmeta)
    poids = {"statut": cfg.get("statut"), "criteres": {c["id"]: c["libelle"] for c in criteres + [strategie.CRITERE_PRIMO]},
             "ahp_defaut": {"poids": w, "lambda_max": r_ahp.lambda_max, "ic": r_ahp.ic, "rc": r_ahp.rc},
             "poids_profils": w_p, "par_classement": res["poids"],
             "robustesse": cfg["robustesse"], "seuils_promethee": {"quantile_indifference": cfg["promethee"]["quantile_indifference"],
                                                                    "quantile_preference": cfg["promethee"]["quantile_preference"]}}
    _ecrire_json(sortie / "poids.json", poids)
    entrees = {n: _sha(P / n) for n in ("forecast_dispositifs.parquet", "forecast_cellules.parquet", "activites.parquet",
                                       "scenarios.parquet", "forecast_aap.parquet", "modeles_dispositifs.json",
                                       "modeles_cellules.json", "modeles_aap.json", "scenarios.json")}
    meta = {"version": ctx.version, "version_collecte": ctx.version, "date_collecte": manifest.get("date"),
            "statut_collecte": manifest.get("statut"), "genere_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "annee_base": base_annee, "horizons": list(strategie.HORIZONS), "profil_accessibilite": ctx.profil,
            "sha256_entrees": {k: v for k, v in entrees.items() if v}, "sha256_manifeste": hashlib.sha256(
                json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest(),
            "modeles_retenus": {"dispositifs": {"modele": fiab_d.get("modele"), "metrique": fiab_d.get("metrique"),
                                                "valeur": fiab_d.get("valeur"), "bat_reference": fiab_d.get("bat_reference")},
                                "cellules": {c: {"modele": (t.get("choix") or {}).get("retenu"),
                                                 "brier": (t.get("choix") or {}).get("valeur")}
                                             for c, t in (mc.get("cibles") or {}).items()},
                                "aap": (ma or {}).get("modele_publie_par_origine")},
            "aap": ctx.notes.get("aap") or (f"{faap['serie'].nunique()} séries prévues" if faap is not None
                                            else "en attente de collecte"),
            "aap_publiee_par_la_collecte": faap is not None and ctx.catalogue is None,
            "classements": {k: {"n_options": v["n_options"], "tau_promethee_topsis": v["tau_promethee_topsis"],
                                "tau_ahp_entropie": v["tau_ahp_entropie"]} for k, v in res["poids"].items()},
            "mentions": mentions,
            "annee_en_cours": md.get("annee_en_cours"),
            "credits": ({k: md["experience_credits"].get(k) for k in ("statut", "variante", "publiee", "mase_variante", "mase_publie",
                                                                      "mase_reference", "reference", "origines", "raison")}
                        if md.get("experience_credits") else None),
            "contexte": ({k: md["experience_contexte"].get(k) for k in ("statut", "variante", "publiee", "mase_variante", "mase_publie",
                                                                        "mase_reference", "reference", "origines", "raison")}
                         if md.get("experience_contexte") else None),
            "nowcast": ({k: md["experience_nowcast"].get(k) for k in ("statut", "variante", "publiee", "mase_variante", "mase_publie",
                                                                       "mase_reference", "reference", "origines", "jour_coupe",
                                                                       "retard_publication_jours", "raison")}
                        if md.get("experience_nowcast") else None),
            "ciblage_profil": meta_ciblage,
            "pertinence": {"statut": reg_p.get("statut"), "fenetre": [fenetre_p[0], fenetre_p[-1]],
                           "seuil_part_entreprises": reg_p["seuil_part_entreprises"], "couverture_min": reg_p["couverture_min"],
                           "dispositifs": {k: int((pert["statut"] == k).sum()) for k in pertinence.STATUTS},
                           "aap": {k: int((pert_aap["statut"] == k).sum()) for k in pertinence.STATUTS} if pert_aap is not None else None,
                           "exclusions": [e["dispositif_id"] for e in reg_p.get("exclusions") or []],
                           "inclusions_forcees": [e["dispositif_id"] for e in reg_p.get("inclusions_forcees") or []]},
            "tables": sorted(p.name for p in sortie.iterdir()) + ["meta.json"]}
    _ecrire_json(sortie / "meta.json", meta)


def _opportunites_ouvertes(ctx: Contexte) -> dict | None:
    """Opportunités ouvertes du catalogue (mêmes règles que le tableau, HF-76/77) pour l'instantané hebdomadaire."""
    from frstrat import tableau_strat
    try:
        t_aap = lecture.load("aap", ctx.version, ctx.collecte_base)
    except (OSError, ValueError, KeyError):
        return None
    return tableau_strat.opportunites(t_aap, date.today(), set(), set())


def _archiver_instantane(ctx: Contexte) -> None:
    """Écrit l'instantané de la semaine (`results/fr/historique/<version>.json`) ; appelé après la publication seulement."""
    snap = ctx.notes.get("instantane")
    if snap:
        historique.ecrire(ctx.resultats / "historique", snap)


def beneficiaires_par_serie(editions: pd.DataFrame) -> dict[str, str]:
    """Série d'appels -> texte brut des bénéficiaires visés (`beneficiaires_cibles`) de la dernière édition qui le renseigne."""
    from frstrat.forecast import aap
    d = aap.preparer(editions)
    if "beneficiaires_cibles" not in d.columns:
        return {}
    out = {}
    for s, g in d.sort_values("annee").groupby("serie"):
        v = g["beneficiaires_cibles"].dropna().astype(str)
        v = v[v.str.strip() != ""]
        if len(v):
            out[s] = v.iloc[-1]
    return out


def _profils_eligibles(editions: pd.DataFrame) -> dict[str, str]:
    """Série d'appels -> « bénéficiaires visés ; secteurs » de la dernière édition qui les renseigne (texte de la source)."""
    from frstrat.forecast import aap
    d = aap.preparer(editions)
    out = {}
    for s, g in d.sort_values("annee").groupby("serie"):
        morceaux = []
        for col, nom in (("beneficiaires_cibles", "bénéficiaires"), ("secteurs", "secteurs")):
            if col in g.columns:
                v = g[col].dropna().astype(str)
                v = v[v.str.strip() != ""]
                if len(v):
                    morceaux.append(f"{nom} : {v.iloc[-1][:120]}")
        if morceaux:
            out[s] = " ; ".join(morceaux)
    return out


ETAPES_FONCTIONS = {"panel": _etape_panel, "dispositifs": _etape_dispositifs, "cellules": _etape_cellules,
                    "aap": _etape_aap, "scenarios": _etape_scenarios, "mcda": _etape_mcda}


# ---------------------------------------------------------------------------------------------------------------
def _publier(ctx: Contexte) -> Path:
    """Remplace `results/fr/<version>/` par le dossier provisoire puis met à jour CURRENT (dernière opération)."""
    final = ctx.resultats / ctx.version
    ancien = ctx.resultats / f".{ctx.version}.ancien"
    if ancien.exists():
        shutil.rmtree(ancien)
    if final.exists():
        final.rename(ancien)
    try:
        ctx.provisoire.rename(final)
    except Exception:
        if ancien.exists():
            ancien.rename(final)
        raise
    shutil.rmtree(ancien, ignore_errors=True)
    tmp = ctx.resultats / ".CURRENT.tmp"
    tmp.write_text(ctx.version + "\n", encoding="utf-8")
    tmp.replace(ctx.resultats / "CURRENT")
    return final


def _causalite(ctx: Contexte, final: Path) -> None:
    """Étude de causalité (HF-109, approuvée le 30/12/2026) sur la version publiée : affichage seulement. Un échec n'empêche rien."""
    if not (final / "meta.json").is_file():
        return
    try:
        from frstrat import causalite
        causalite.executer(final, panel=ctx.processed / "panel.parquet", collecte_base=ctx.collecte_base,
                           version_collecte=ctx.version)
    except Exception as e:                                    # noqa: BLE001 : étude facultative
        print(f"ALERTE : étude de causalité non calculée ({type(e).__name__} : {e}). La stratégie reste publiée.",
              file=sys.stderr)


def _stabilite(final: Path) -> None:
    """Stabilité du classement et variante stabilisée (HF-110, approuvée le 30/12/2026) : affichage seulement. Un échec n'empêche rien."""
    if not (final / "meta.json").is_file():
        return
    try:
        from frstrat import stabilite
        stabilite.executer(final)
    except Exception as e:                                    # noqa: BLE001 : étude facultative
        print(f"ALERTE : stabilité du classement non calculée ({type(e).__name__} : {e}). La stratégie reste publiée.",
              file=sys.stderr)


def strategie_complete(etapes=ETAPES, *, version: str | None = None, processed: Path = PROCESSED,
                       resultats: Path = RESULTS, collecte_base: Path | None = None, catalogue: Path | None = None,
                       sans_deduites: bool = False, profil: dict | None = None) -> int:
    """Exécute les étapes demandées ; renvoie 0 si tout a réussi, 1 sinon (CURRENT inchangé)."""
    inconnues = [e for e in etapes if e not in ETAPES]
    if inconnues:
        print(f"Étape(s) inconnue(s) : {', '.join(inconnues)} (attendu : {', '.join(ETAPES)}).", file=sys.stderr)
        return 2
    try:
        man = lecture.manifest(version, collecte_base)
        version_c = man["version"]
    except (FileNotFoundError, KeyError) as e:
        print(f"Stratégie impossible : aucune collecte lisible ({e}). `results/fr/CURRENT` est inchangé.", file=sys.stderr)
        return 1
    ctx = Contexte(version=version_c, processed=Path(processed), resultats=Path(resultats), collecte_base=collecte_base,
                   catalogue=Path(catalogue) if catalogue else None, sans_deduites=sans_deduites)
    if profil:
        ctx.profil = {**ctx.profil, **profil}
    ctx.resultats.mkdir(parents=True, exist_ok=True)
    ctx.provisoire = ctx.resultats / f".{version_c}.en_cours"
    if ctx.provisoire.exists():
        shutil.rmtree(ctx.provisoire)
    ordre = [e for e in ETAPES if e in etapes]
    courante = None
    try:
        for e in ordre:
            courante = e
            with runlog.run(f"frstrat.strategie.{e}") as r:
                r.input("collecte", version=version_c, statut=man.get("statut"))
                ETAPES_FONCTIONS[e](ctx)
                r.output("etape", nom=e)
        courante = "publication"
        if "mcda" in ordre:
            final = _publier(ctx)
            _archiver_instantane(ctx)
            _causalite(ctx, final)
            _stabilite(final)
            print(f"\nStratégie publiée : {final} (version de collecte {version_c}) ; CURRENT = {version_c}.")
        else:
            print("\nÉtape mcda non demandée : aucun résultat publié, `results/fr/CURRENT` inchangé.")
    except BaseException as e:                                # noqa: BLE001 : toute interruption laisse CURRENT intact
        shutil.rmtree(ctx.provisoire, ignore_errors=True)
        if not isinstance(e, Exception):
            raise
        print(f"\nÉchec de la stratégie à l'étape « {courante} » : {type(e).__name__} : {e}\n"
              f"`results/fr/CURRENT` est inchangé ({_courant(ctx.resultats)}).", file=sys.stderr)
        if not isinstance(e, EtapeEchouee):
            traceback.print_exc(file=sys.stderr)
        return 1
    return 0


def _courant(resultats: Path) -> str:
    p = Path(resultats) / "CURRENT"
    return p.read_text(encoding="utf-8").strip() if p.is_file() else "aucune version publiée"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat strategie", description=__doc__.split("\n\n")[0])
    ap.add_argument("--etapes", nargs="+", default=list(ETAPES), metavar="ETAPE",
                    help=f"étapes à exécuter parmi {', '.join(ETAPES)} (toutes par défaut ; `--etapes mcda` réutilise "
                         "data/fr/processed sans réentraîner)")
    ap.add_argument("--version", default=None, help="version de collecte AAAA-Sss (dernière par défaut)")
    ap.add_argument("--catalogue", default=None, help="fichier Parquet au schéma `aap` à la place de la table publiée")
    ap.add_argument("--sans-deduites", action="store_true", help="n'ajoute pas les éditions déduites des aides")
    ap.add_argument("--profil", nargs="*", default=None, metavar="DIM=VAL",
                    help="profil d'accessibilité : section_naf=C categorie=PME region_code=11 (tout par défaut)")
    ap.add_argument("--sortie", default=None, help="dossier des résultats (results/fr par défaut)")
    args = ap.parse_args(argv)
    etapes = [e for x in args.etapes for e in x.split(",") if e]
    profil = {}
    for kv in args.profil or []:
        k, _, v = kv.partition("=")
        if k not in targeting.DIMENSIONS:
            ap.error(f"dimension inconnue « {k} » (attendu : {', '.join(targeting.DIMENSIONS)})")
        profil[k] = v
    return strategie_complete(etapes, version=args.version, resultats=Path(args.sortie) if args.sortie else RESULTS,
                              catalogue=Path(args.catalogue) if args.catalogue else None,
                              sans_deduites=args.sans_deduites, profil=profil or None)


if __name__ == "__main__":
    raise SystemExit(main())
