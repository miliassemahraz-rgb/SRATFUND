"""Tests des corrélations, de la régression logistique, de la calibration et des probabilités annuelles (Task 8b)."""
import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import calibration, classif, correlations
from frstrat.forecast.backtest import metriques_proba
from frstrat.forecast.cells import VARIABLES_CONTINUES
from frstrat.forecast.classif import ajuster, proba_annuelle, rapports_de_cotes
from frstrat.forecast import load_reglages

PAR = load_reglages()["cellules"]


def _synth(n=1500, bruit=0.10, seed=0, periodes=10):
    rng = np.random.default_rng(seed)
    x = rng.uniform(0, 1, n)
    y = (x > 0.5).astype(int)
    flip = rng.uniform(size=n) < bruit
    y = np.where(flip, 1 - y, y)
    return pd.DataFrame({"famille": "f", "section_naf": "J", "categorie": "PME", "actif": True, "s_budget": x,
                         "bruit": rng.normal(size=n), "y_finance": y.astype(float),
                         "cible_idx": np.repeat(np.arange(periodes), n // periodes + 1)[:n]})


def test_point_biserial_matches_pearson():
    rng = np.random.default_rng(1)
    x = rng.normal(size=200)
    y = (x + rng.normal(size=200) > 0).astype(float)
    assert correlations.point_biserial(x, y) == pytest.approx(np.corrcoef(x, y)[0, 1])
    x2 = x.copy()
    x2[:5] = np.nan                                   # les paires incomplètes sont ignorées
    assert np.isfinite(correlations.point_biserial(x2, y))
    assert correlations.point_biserial(np.ones(20), np.arange(20) % 2) != correlations.point_biserial(np.ones(20), np.arange(20) % 2)  # NaN
    assert correlations.univariate_auc(x, y) > 0.7


def test_select_drops_redundant():
    rng = np.random.default_rng(2)
    n = 600
    a = rng.normal(size=n)
    y = (a + rng.normal(size=n) > 0).astype(float)
    d = pd.DataFrame({"n_l0": a, "n_l1": a + rng.normal(scale=0.2, size=n),      # rho ~ 0,95
                      "m_l0": rng.normal(size=n), "y_finance": y})
    retenues, tab = correlations.select(d, "y_finance")
    deux = {"n_l0", "n_l1"} & set(retenues)
    assert len(deux) == 1                              # une seule des deux variables redondantes
    ligne = tab.set_index("variable").loc[["n_l0", "n_l1"]]
    assert (ligne["statut"] == "retirée").sum() == 1 and "redondante" in ligne[ligne["statut"] == "retirée"]["raison"].iloc[0]
    assert "m_l0" not in retenues                      # bruit pur : sans lien avec la cible


def test_logit_recovers_signal():
    d = _synth()
    train, test = d[d["cible_idx"] < 7], d[d["cible_idx"] >= 7]
    m = ajuster("logit", train, "y_finance", ["s_budget"], PAR)
    p = m.predire(test)
    assert metriques_proba(test["y_finance"], p)["auc"] > 0.8
    ro = rapports_de_cotes(train, "y_finance", ["s_budget"], m.C, {**PAR, "bootstrap": {**PAR["bootstrap"], "n": 30}})
    r = ro.set_index("variable").loc["s_budget"]
    assert r["rapport_cotes"] > 1 and r["ic_bas"] > 1          # intervalle bootstrap au-dessus de 1


def test_annual_probability_from_semesters():
    assert proba_annuelle([0.5, 0.5]) == pytest.approx(0.75)
    assert proba_annuelle([0.0, 0.0]) == 0.0 and proba_annuelle([1.0, 0.3]) == 1.0
    pas = np.array([[0.5, 0.2], [0.5, 0.2]])
    h = classif.par_horizon(pas, 10, {"2027": [11, 12]})
    assert h[:, 0] == pytest.approx([0.75, 0.36])


def test_suggestion_labels():
    # les suggestions se fondent sur y_hausse ; y_finance ne donne qu'un statut « quasi certain »
    assert classif.suggestion(0.9, 0.75, PAR) == "Forte probabilité"
    assert classif.suggestion(0.6, 0.4, PAR) == "Probable"
    assert classif.suggestion(0.4, 0.2, PAR) == ""
    assert classif.statut_financement(0.96, PAR) == "Financement récurrent quasi certain"
    assert classif.statut_financement(0.90, PAR) == ""
    assert classif.raison_non_recommandable("J", "PME") == ""
    assert "section NAF inconnue" in classif.raison_non_recommandable("inconnue", "PME")
    assert "catégorie inconnue" in classif.raison_non_recommandable("J", "inconnue")


def test_calibration_choice_by_internal_validation():
    d = _synth(n=1500, periodes=10)
    X = d[["s_budget"]].astype(float)
    y = d["y_finance"].to_numpy(int)
    ch = classif.choisir_calibration(classif._logit(1.0, ["s_budget"]), X, y, d["cible_idx"].to_numpy(), PAR)
    assert ch["choix"] in ("brut", "calibre") and ch["brier_brut"] is not None and "Brier" in ch["raison"]
    m = ajuster("logit", d, "y_finance", ["s_budget"], PAR)          # calibrer = « auto » par défaut
    assert m.choix_calibration["choix"] in ("brut", "calibre")
    # une seule classe sur la dernière période : validation impossible, repli sur la version calibrée
    d2 = d.copy()
    d2.loc[d2["cible_idx"] == d2["cible_idx"].max(), "y_finance"] = 1.0
    ch2 = classif.choisir_calibration(classif._logit(1.0, ["s_budget"]), d2[["s_budget"]],
                                      d2["y_finance"].to_numpy(int), d2["cible_idx"].to_numpy(), PAR)
    assert ch2["choix"] == "calibre"


def test_calibration_improves_brier_synthetic():
    # `class_weight="balanced"` sur une cible rare fausse les probabilités ; le calibrage temporel les ramène.
    rng = np.random.default_rng(3)
    n = 3000
    x = rng.normal(size=n)
    y = (rng.uniform(size=n) < 1 / (1 + np.exp(-(1.5 * x - 3)))).astype(int)      # ~ 10 % de positifs
    d = pd.DataFrame({"x": x, "y": y, "per": np.repeat(np.arange(10), n // 10)})
    tr, te = d[d["per"] < 7], d[d["per"] >= 7]
    brut = classif._logit(1.0, ["x"]).fit(tr[["x"]], tr["y"])
    cal, methode = calibration.calibrer(classif._logit(1.0, ["x"]), tr[["x"]], tr["y"], tr["per"].to_numpy())
    b_brut = metriques_proba(te["y"], brut.predict_proba(te[["x"]])[:, 1])["brier"]
    b_cal = metriques_proba(te["y"], cal.predict_proba(te[["x"]])[:, 1])["brier"]
    assert methode == "isotonic"                        # 2100 exemples >= 1000
    assert b_cal < b_brut - 0.02
    # sous 1000 exemples : Platt
    assert calibration.methode(999) == "sigmoid"
    # les périodes de calibrage suivent celles d'apprentissage
    for a, b in calibration.splits_par_periode(d["per"].to_numpy(), 3):
        assert d["per"].to_numpy()[a].max() < d["per"].to_numpy()[b].min()
