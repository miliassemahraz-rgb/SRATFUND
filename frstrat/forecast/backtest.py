"""Banc de test temporel (test glissant, *rolling origin*) : origines, métriques, réglage du modèle A (Task 7).

Pour une année cible T : panel construit à `as_of = 01/01/T` (information connue à la fin de T-1), apprentissage
sur les lignes `complete` d'année <= T-1, mesure sur l'année T lue dans un panel de référence (information la plus
récente). Pourquoi pas le 31/12/(T-1) : la règle de publication du panel (HF-14 : une valeur annuelle de l'année y est
publiée si y <= année(as_of) - 1) y marquerait T-1 incomplète, et il ne resterait que T-2 comme dernière année
complète (origine 2024 : une seule année, aucun dispositif testable). Au 01/01/T, T-1 est complète et rien de T
n'est connu. Une année cible dont
moins de la moitié des dispositifs sont complets est écartée (2026 : incomplète).

Commande : `python -m frstrat.forecast.backtest` (lecture de la dernière collecte, tableau des métriques,
écrit data/fr/processed/backtest_A.json).
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr

from frstrat.forecast import baselines, grid, load_reglages
from frstrat.panel import SIGNAUX

MODELES_REFERENCE = ("persistance", "croissance_moyenne")


# ---------------------------------------------------------------------------------------------------------------
# Origines

@dataclass
class Origine:
    cible: int
    as_of: date
    apprentissage: pd.DataFrame   # lignes complètes d'année <= cible - 1
    panel: pd.DataFrame           # panel complet construit à as_of (signaux de la dernière année)
    reel: pd.Series               # montant réel de l'année cible, par dispositif complet en cible


def origins(panel_builder, annees_cible=None, as_of_reference: date | None = None, reglages: dict | None = None):
    """Origines du test glissant. `panel_builder(as_of: date) -> panel`. Renvoie (origines, ignorées)."""
    par = reglages or load_reglages()
    annees = list(annees_cible if annees_cible is not None else par["annees_cible"])
    if annees_cible is None and par.get("premiere_origine"):       # HF-91 : première origine configurable
        annees = [T for T in annees if T >= int(par["premiere_origine"])]
    ref = panel_builder(as_of_reference or date.today())
    out, ignorees = [], []
    for T in annees:
        r = ref[ref["annee"] == T]
        part = float(r["complete"].mean()) if len(r) else 0.0
        if part < par["part_min_complete_cible"]:
            ignorees.append({"cible": T, "raison": f"année {T} incomplète ({100 * part:.0f} % des dispositifs complets)"})
            continue
        as_of = date(T, 1, 1)
        p = panel_builder(as_of)
        if (p["complete"].astype(bool) & (p["annee"] > as_of.year - 1)).any():
            raise ValueError(f"Fuite d'information : le panel à {as_of} marque complète une année > {as_of.year - 1}.")
        appr = p[p["complete"].astype(bool) & (p["annee"] <= T - 1)].copy()
        reel = r[r["complete"].astype(bool)].set_index("dispositif_id")["montant"]
        out.append(Origine(T, as_of, appr, p, reel))
    return out, ignorees


# ---------------------------------------------------------------------------------------------------------------
# Métriques

def _ape(pred, reel):
    m = reel > 0
    return np.abs(pred[m] - reel[m]) / reel[m]


def mase(erreurs_abs, hist_mad) -> float:
    """MASE = erreur absolue moyenne / erreur absolue moyenne de la persistance sur l'historique d'apprentissage.

    Les deux moyennes portent sur les mêmes dispositifs ; le dénominateur est la moyenne des écarts absolus d'une
    année à la suivante dans l'historique d'apprentissage."""
    e = np.asarray(erreurs_abs, float)
    h = np.asarray(hist_mad, float)
    ok = ~(np.isnan(e) | np.isnan(h))
    if not ok.any() or h[ok].mean() == 0:
        return float("nan")
    return float(e[ok].mean() / h[ok].mean())


def _spearman(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3 or np.nanstd(a) == 0 or np.nanstd(b) == 0:
        return float("nan")
    return float(spearmanr(a, b).statistic)


def metriques(df: pd.DataFrame, top_n: int = 10, seuils: dict | None = None) -> dict:
    """Métriques d'une prévision à un an.

    `df` : une ligne par dispositif testé, colonnes `dernier`, `central`, `reel`, `hist_mad`, et facultativement
    `bas`, `haut`. Croissance = montant / dernier montant complet - 1 (même base pour tous les modèles).
    """
    seuils = seuils or load_reglages()["seuils_tendance"]
    d = df[(df["dernier"] > 0) & df["central"].notna() & df["reel"].notna()]
    n = len(d)
    if n == 0:
        return {"n": 0, "mdape": None, "mase": None, "spearman": None, "precision_top": None,
                "exactitude_tendance": None, "couverture": None}
    pred, reel, dern = d["central"].to_numpy(float), d["reel"].to_numpy(float), d["dernier"].to_numpy(float)
    g_pred, g_reel = pred / dern - 1.0, reel / dern - 1.0
    ape = _ape(pred, reel)
    out = {"n": n, "mdape": float(np.median(ape)) if len(ape) else float("nan"),
           "mase": mase(np.abs(pred - reel), d["hist_mad"]), "spearman": _spearman(g_pred, g_reel)}
    # précision du top n en hausse : part des n dispositifs prévus en plus forte hausse qui sont réellement dans le top n
    if n >= top_n and np.nanstd(g_pred) > 0:
        k = top_n
        vrai = set(np.argsort(-g_reel, kind="stable")[:k])
        prevu = set(np.argsort(-g_pred, kind="stable")[:k])
        out["precision_top"] = len(vrai & prevu) / k
    else:
        out["precision_top"] = float("nan")
    out["exactitude_tendance"] = float(np.mean([grid.tendance(a, seuils) == grid.tendance(b, seuils)
                                                 for a, b in zip(g_pred, g_reel)]))
    if "bas" in d and d["bas"].notna().any():
        ok = d["bas"].notna() & d["haut"].notna()
        out["couverture"] = float(((d["reel"] >= d["bas"]) & (d["reel"] <= d["haut"]))[ok].mean())
    else:
        out["couverture"] = float("nan")
    return out


def auc(y, p) -> float:
    """Aire sous la courbe ROC (statistique de Mann-Whitney) ; NaN si une seule classe."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    pos, neg = y == 1, y == 0
    if pos.sum() == 0 or neg.sum() == 0:
        return float("nan")
    r = rankdata(p)
    return float((r[pos].sum() - pos.sum() * (pos.sum() + 1) / 2) / (pos.sum() * neg.sum()))


def metriques_proba(y, p, bins: int = 10) -> dict:
    """AUC, Brier et calibration (erreur de calibration moyenne par classes de probabilité égales)."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    brier = float(np.mean((p - y) ** 2))
    idx = np.minimum((p * bins).astype(int), bins - 1)
    tab, ece = [], 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            tab.append({"classe": b, "n": int(m.sum()), "p_moyenne": float(p[m].mean()), "frequence": float(y[m].mean())})
            ece += m.mean() * abs(p[m].mean() - y[m].mean())
    return {"auc": auc(y, p), "brier": brier, "ece": float(ece), "calibration": tab}


# ---------------------------------------------------------------------------------------------------------------
# Prévisions de chaque modèle sur une origine

def _erreurs_internes(apprentissage: pd.DataFrame, prevoir) -> pd.Series:
    """Erreurs relatives (réel − prévu) / prévu des prévisions à un an faites à l'intérieur de l'apprentissage
    (pour chaque année y, à partir des seules années < y) : base de la fourchette, sans toucher à l'année cible."""
    annees = sorted(apprentissage["annee"].unique())
    errs = []
    for y in annees[2:]:
        sub = apprentissage[apprentissage["annee"] < y]
        d = prevoir(sub, y - 1)
        d = d[d["teste"] & (d["central"] > 0)]
        reel = apprentissage[apprentissage["annee"] == y].set_index("dispositif_id")["montant"]
        r = d.set_index("dispositif_id")["central"]
        j = r.index.intersection(reel.index)
        errs.append((reel[j] - r[j]) / r[j])
    return pd.concat(errs) if errs else pd.Series(dtype="float64")


def _evaluer(o: Origine, prevoir, avec_fourchette: bool = True) -> tuple[dict, pd.DataFrame]:
    d = prevoir(o.apprentissage, o.cible - 1)
    d = d[d["teste"]].copy()
    d["reel"] = d["dispositif_id"].map(o.reel)
    d = d[d["reel"].notna() & (d["dernier"] > 0)]
    d["bas"] = d["haut"] = np.nan
    if avec_fourchette:
        par = load_reglages()
        e = _erreurs_internes(o.apprentissage, prevoir).dropna()
        if len(e) >= par["min_erreurs_fourchette"]:
            q = par["quantiles_fourchette"]
            d["bas"] = np.maximum(0.0, d["central"] * (1 + e.quantile(q[0])))
            d["haut"] = d["central"] * (1 + e.quantile(q[1]))
    return metriques(d, par_top(), None), d


def par_top() -> int:
    return load_reglages()["top_n"]


# ---------------------------------------------------------------------------------------------------------------
# Réglage des poids et de `a`

def _compositions(total: int, n: int, minimum: int):
    """Compositions entières de `total` en `n` parts >= `minimum`."""
    reste = total - n * minimum
    if reste < 0:
        return
    for c in itertools.combinations(range(reste + n - 1), n - 1):
        bornes = (-1, *c, reste + n - 1)
        yield [bornes[i + 1] - bornes[i] - 1 + minimum for i in range(n)]


def _paires(origines: list[Origine]) -> list[pd.DataFrame]:
    """Une table par origine : historique, signaux et montant réel des dispositifs testés."""
    out = []
    for o in origines:
        d = baselines.historique(o.apprentissage, o.cible - 1)
        d = d[d["teste"]].copy()
        d["reel"] = d["dispositif_id"].map(o.reel)
        out.append(d[d["reel"].notna() & (d["dernier"] > 0)].reset_index(drop=True))
    return out


def _critere(paires: list[pd.DataFrame], poids: dict, a: float) -> tuple[float, float]:
    """(Spearman moyen, MdAPE moyen) sur les origines."""
    sp, md = [], []
    for d in paires:
        s = grid.score(d, poids)
        central = d["base"] * (1.0 + a * (s.fillna(0.5) - 0.5))
        sp.append(_spearman((central / d["dernier"] - 1).to_numpy(), (d["reel"] / d["dernier"] - 1).to_numpy()))
        ape = _ape(central.to_numpy(float), d["reel"].to_numpy(float))
        md.append(float(np.median(ape)) if len(ape) else float("nan"))
    f = lambda v: float(np.nanmean(v)) if np.any(~np.isnan(v)) else float("nan")
    return f(sp), f(md)


def regler_grille(origines: list[Origine], reglages: dict | None = None) -> dict:
    """Règle poids et `a` du modèle A sur les origines.

    Poids : grille de pas 0,05, somme 1, chaque poids >= 0,05 sur les seuls signaux non entièrement manquants (un
    signal 100 % manquant a un poids de 0) ; critère = Spearman moyen sur les origines, départage MdAPE moyen.
    `a` : parmi `a_grille`, MdAPE moyen minimal avec les poids retenus. Sans origine : poids de départ."""
    par = reglages or load_reglages()
    paires = _paires(origines)
    actifs = [s for s in SIGNAUX if any(d[s].notna().any() for d in paires)] if paires else []
    inactifs = [s for s in SIGNAUX if s not in actifs]
    if not paires or not actifs:
        poids = {s: par["poids_depart"][s] for s in SIGNAUX}
        return {"poids": poids, "a": par["a_depart"], "signaux_inactifs": inactifs, "spearman_moyen": None,
                "mdape_moyen": None, "n_candidats": 0, "origine": "poids de départ (aucune origine)"}
    pas = par["pas_poids"]
    total, mini = round(1 / pas), round(par["poids_min"] / pas)
    meilleur = None
    n = 0
    for comp in _compositions(total, len(actifs), mini):
        poids = {s: 0.0 for s in SIGNAUX}
        poids.update({s: c * pas for s, c in zip(actifs, comp)})
        sp, md = _critere(paires, poids, par["a_depart"])
        n += 1
        cle = (round(-(sp if not math.isnan(sp) else -9), 9), md if not math.isnan(md) else 9)
        if meilleur is None or cle < meilleur[0]:
            meilleur = (cle, poids, sp)
    poids = meilleur[1]
    a_opt = min(par["a_grille"], key=lambda a: (_critere(paires, poids, a)[1], a))
    sp, md = _critere(paires, poids, a_opt)
    return {"poids": {s: round(w, 10) for s, w in poids.items()}, "a": a_opt, "signaux_inactifs": inactifs,
            "spearman_moyen": sp, "mdape_moyen": md, "n_candidats": n, "origine": "réglé sur les origines"}


def poids_depart_actifs(actifs: list[str], par: dict) -> dict:
    """Poids de départ restreints aux signaux actifs et renormalisés (utilisés quand aucun réglage n'est possible)."""
    w = {s: (par["poids_depart"][s] if s in actifs else 0.0) for s in SIGNAUX}
    t = sum(w.values())
    return {s: v / t for s, v in w.items()} if t > 0 else w


# ---------------------------------------------------------------------------------------------------------------
# Exécution

def _moyennes(par_origine: dict) -> dict:
    cles = ["mdape", "mase", "spearman", "precision_top", "exactitude_tendance", "couverture"]
    out = {}
    for c in cles:
        v = [m[c] for m in par_origine.values() if m.get(c) is not None and not (isinstance(m[c], float) and math.isnan(m[c]))]
        out[c] = float(np.mean(v)) if v else None
    out["n"] = int(sum(m["n"] for m in par_origine.values()))
    return out


def _bat(moy: dict, refs: dict) -> tuple[bool, dict]:
    """D3 : le modèle bat la meilleure référence naïve (MASE moyen, et MdAPE moyen en détail)."""
    det = {}
    for c in ("mase", "mdape"):
        r = [m[c] for m in refs.values() if m[c] is not None]
        det[c] = bool(moy[c] is not None and r and moy[c] < min(r))
    return det["mase"], det


def run(panel_builder, annees_cible=None, as_of_reference: date | None = None, reglages: dict | None = None) -> dict:
    """Exécute le test glissant et renvoie un dict sérialisable (voir `ecrire`)."""
    par = reglages or load_reglages()
    origs, ignorees = origins(panel_builder, annees_cible, as_of_reference, par)
    reglage = regler_grille(origs, par)
    poids, a = reglage["poids"], reglage["a"]

    # réglage causal : l'origine k n'est réglée que sur les origines qui la précèdent (aucun futur ne fuit)
    actifs = [s for s in SIGNAUX if s not in reglage["signaux_inactifs"]]
    reglages_causaux = {}
    for i, o in enumerate(origs):
        reglages_causaux[o.cible] = (regler_grille(origs[:i], par) if i else
                                     {"poids": poids_depart_actifs(actifs, par), "a": par["a_depart"],
                                      "origine": "poids de départ (première origine)"})

    modeles: dict[str, dict] = {}
    effectifs = {}

    def _mod(nom, prevoir_par_origine, fourchette=True):
        po = {}
        for o in origs:
            m, d = _evaluer(o, prevoir_par_origine(o), fourchette)
            po[o.cible] = m
        modeles[nom] = {"par_origine": po}
        return po

    _mod("persistance", lambda o: baselines.persistance)
    _mod("croissance_moyenne", lambda o: baselines.croissance_moyenne)
    _mod("grille_A", lambda o: (lambda p, by: grid.prevoir_h1(p, by, poids, a)))
    _mod("grille_A_causale", lambda o: (lambda p, by, r=reglages_causaux[o.cible]: grid.prevoir_h1(p, by, r["poids"], r["a"])))

    for nom, mod in modeles.items():
        mod["moyenne"] = _moyennes(mod["par_origine"])
    refs = {k: modeles[k]["moyenne"] for k in MODELES_REFERENCE}
    for nom in ("grille_A", "grille_A_causale"):
        modeles[nom]["bat_reference"], modeles[nom]["bat_reference_detail"] = _bat(modeles[nom]["moyenne"], refs)
    modeles["grille_A_causale"]["reglage_par_origine"] = {str(k): {"poids": v["poids"], "a": v["a"], "origine": v["origine"]}
                                                          for k, v in reglages_causaux.items()}
    for o in origs:
        pr = baselines.historique(o.apprentissage, o.cible - 1)
        effectifs[o.cible] = {"as_of": o.as_of.isoformat(), "dispositifs_apprentissage": int(len(pr)),
                              "testes": int(pr["teste"].sum()),
                              "non_testes": int((~pr["teste"]).sum()),
                              "evalues": modeles["persistance"]["par_origine"][o.cible]["n"]}
    return {"schema": 1, "cibles": [o.cible for o in origs], "ignorees": ignorees, "effectifs": effectifs,
            "reglage": reglage, "modeles": modeles,
            "notes": ["Les poids de grille_A sont réglés sur les origines elles-mêmes (critère demandé) : leurs "
                      "métriques sont optimistes ; grille_A_causale ne règle chaque origine que sur les origines "
                      "antérieures (la première utilise les poids de départ).",
                      "Un signal entièrement manquant (poids 0) : " + (", ".join(reglage["signaux_inactifs"]) or "aucun") + ".",
                      "Croissance = montant / dernier montant complet - 1, même base pour tous les modèles."]}


def _nettoyer(x):
    if isinstance(x, dict):
        return {str(k): _nettoyer(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_nettoyer(v) for v in x]
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        return None if math.isnan(x) or math.isinf(x) else float(x)
    if isinstance(x, (np.bool_,)):
        return bool(x)
    return x


def ecrire(resultat: dict, chemin) -> Path:
    """Écrit le dict en JSON (NaN -> null)."""
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(json.dumps(_nettoyer(resultat), ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return chemin


def tableau(res: dict) -> str:
    f = lambda v, pct=False: "  n/d " if v is None or (isinstance(v, float) and math.isnan(v)) else (f"{100 * v:5.1f}%" if pct else f"{v:6.3f}")
    L = [f"Cibles : {res['cibles']} ; écartées : {[(i['cible'], i['raison']) for i in res['ignorees']] or 'aucune'}",
         "Effectifs : " + "; ".join(f"{c} : {e['testes']} testés / {e['dispositifs_apprentissage']} dispositifs "
                                    f"({e['non_testes']} teste=False), {e['evalues']} évalués" for c, e in res["effectifs"].items()),
         f"Réglage grille_A : poids {{{', '.join(f'{k}: {v:.2f}' for k, v in res['reglage']['poids'].items())}}}, a = {res['reglage']['a']}",
         "", f"{'modèle':20}{'origine':>8}{'n':>5}{'MdAPE':>8}{'MASE':>8}{'Spearman':>9}{'top10':>8}{'tendance':>9}{'couv.':>8}"]
    for nom, m in res["modeles"].items():
        for c, v in [*m["par_origine"].items(), ("moy.", m["moyenne"])]:
            L.append(f"{nom:20}{c:>8}{v['n']:>5}{f(v['mdape'], True):>8}{f(v['mase']):>8}{f(v['spearman']):>9}"
                     f"{f(v['precision_top'], True):>8}{f(v['exactitude_tendance'], True):>9}{f(v['couverture'], True):>8}")
        if "bat_reference" in m:
            L.append(f"{'':20}bat la référence naïve (MASE) : {'OUI' if m['bat_reference'] else 'NON'} ; détail {m['bat_reference_detail']}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> Path:
    from frstrat import dispositifs, panel
    from frstrat.collecte import lecture
    from frstrat.config import PROCESSED
    ap = argparse.ArgumentParser(prog="python -m frstrat.forecast.backtest", description="Test glissant du modèle A.")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    refs = dispositifs.load()
    aides = dispositifs.assign(lecture.load_aides_series(), refs)
    refs = dispositifs.etendre(refs, aides)
    ctx, bud, regl = lecture.load("contexte"), lecture.load("budget"), panel.load_reglementation()
    cache = {}

    def builder(as_of):
        if as_of not in cache:
            cache[as_of] = panel.build(aides, ctx, bud, regl, refs, as_of)
        return cache[as_of]

    res = run(builder)
    res["version_collecte"] = lecture.manifest().get("version") if hasattr(lecture, "manifest") else None
    out = ecrire(res, args.out or PROCESSED / "backtest_A.json")
    print(tableau(res))
    print(f"\nÉcrit : {out}")
    return out


if __name__ == "__main__":
    main()
