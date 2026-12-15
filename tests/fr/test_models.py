"""Tests des modèles de montants par dispositif : variables, ridge, gbm, conforme, empilement, prévision (Task 8a)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import conformal, dispositifs, explain_reg, features, models
from frstrat.panel import SIGNAUX

ANNEES = [2022, 2023, 2024, 2025, 2026]
REF = date(2026, 12, 14)


def _panel(as_of: date, n=80, seed=0, brouiller_incomplet=False, pente=0.5):
    """Croissance de y+1 = pente × (s_budget(y) − 0,5) + bruit ; s_budget et s_tendance informatifs, le reste du bruit."""
    rng = np.random.default_rng(seed)
    sig = {s: rng.uniform(0, 1, (n, len(ANNEES))) for s in SIGNAUX}
    sig["s_reglementation"][:] = np.nan
    sig["s_programmation"][:] = np.nan
    m = np.zeros((n, len(ANNEES)))
    m[:, 0] = rng.uniform(100, 1000, n)
    for k in range(1, len(ANNEES)):
        m[:, k] = m[:, k - 1] * np.exp(pente * (sig["s_budget"][:, k - 1] - 0.5) + rng.normal(0, 0.02, n))
    rows = []
    for i in range(n):
        for k, an in enumerate(ANNEES):
            complete = an <= as_of.year - 1
            mt = m[i, k]
            if brouiller_incomplet and not complete:
                mt = 123456.0 * (i + 1)
            rows.append({"dispositif_id": f"d{i:03d}", "annee": an, "famille": "f", "source_principale": "ademe",
                         "montant": mt, "n_aides": 1, "n_beneficiaires": 1, "complete": complete,
                         **{s: sig[s][i, k] for s in SIGNAUX}})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------------------------------------------
# Variables

def test_features_respect_as_of():
    p = _panel(date(2025, 1, 1))
    f = features.construire(p)
    # seules les années complètes (<= 2024) ; aucune variable d'année
    assert f["annee"].max() == 2024
    assert "annee" not in features.COLONNES and "montant" not in features.COLONNES
    # les variables de l'année t ne changent pas si l'on altère les années > t
    t = 2023
    p2 = p.copy()
    p2.loc[p2["annee"] > t, ["montant", *SIGNAUX]] = 999.0
    f2 = features.construire(p2, annee_max=t)
    a = f[f["annee"] <= t].reset_index(drop=True)
    b = f2.reset_index(drop=True)
    pd.testing.assert_frame_equal(a[list(features.COLONNES)], b[list(features.COLONNES)])
    # une année incomplète n'entre pas, même avec des valeurs aberrantes
    p3 = _panel(date(2025, 1, 1), brouiller_incomplet=True)
    pd.testing.assert_frame_equal(features.construire(p3), f)
    # paires : la cible de (t, t+1) n'utilise que des années <= base_year
    X, y = features.paires(p, 2024)
    assert X["annee"].max() == 2023 and len(X) == len(y)
    assert not X["annee"].isin([2024, 2025, 2026]).any()


def test_features_first_year_lag_is_missing():
    f = features.construire(_panel(date(2025, 1, 1)))
    prem = f[f["annee"] == 2022]
    assert prem["log_montant_prec"].isna().all() and prem["pente"].isna().all() and (prem["n_annees"] == 1).all()
    assert f[f["annee"] == 2024]["pente"].notna().all()


# ---------------------------------------------------------------------------------------------------------------
# Modèles

def _jeu(n=300, seed=1):
    rng = np.random.default_rng(seed)
    X = pd.DataFrame({c: rng.uniform(0, 1, n) for c in features.COLONNES})
    X["log_montant"] = rng.uniform(10, 18, n)
    X["log_montant_prec"] = X["log_montant"] + rng.normal(0, 0.2, n)
    X["s_reglementation"] = np.nan
    X["s_programmation"] = np.nan
    return X, rng


def test_ridge_recovers_linear_signal():
    X, rng = _jeu()
    y = 0.8 * (X["s_budget"] - 0.5) - 0.3 * (X["s_contexte"] - 0.5) + rng.normal(0, 0.01, len(X))
    m = models.creer("ridge").fit(X, y)
    pred = m.predict(X)
    assert np.corrcoef(pred, y)[0, 1] > 0.98
    c = m.coefficients_standardises
    assert c["s_budget"] > 0 > c["s_contexte"]
    assert abs(c["s_budget"]) > 5 * abs(c["s_europe"])
    assert abs(c["s_reglementation"]) < 1e-9           # colonne entièrement manquante : sans effet
    top = explain_reg.top_variables(m, X.iloc[:3].assign(s_budget=1.0))
    assert all(t[0].startswith("s_budget") for t in top)


def test_ridge_contraint_signe():
    X, rng = _jeu()
    X["annee"] = rng.choice([2022, 2023, 2024], len(X))
    # effet négatif de s_budget : coefficient borné à 0 ; le ridge libre le retrouve négatif
    y = -0.8 * (X["s_budget"] - 0.5) + 0.5 * (X["s_contexte"] - 0.5) + rng.normal(0, 0.05, len(X))
    m = models.creer("ridge_contraint").fit(X, y)
    c = m.coefficients_standardises
    assert c["s_budget"] == pytest.approx(0.0, abs=1e-9) and c["s_contexte"] > 0
    assert models.creer("ridge").fit(X, y).coefficients_standardises["s_budget"] < -0.1
    assert all(c[s] >= -1e-12 for s in SIGNAUX)
    # effet positif : retrouvé
    y2 = 0.8 * (X["s_budget"] - 0.5) + rng.normal(0, 0.05, len(X))
    m2 = models.creer("ridge_contraint").fit(X, y2)
    assert m2.coefficients_standardises["s_budget"] > 0.1 and np.corrcoef(m2.predict(X), y2)[0, 1] > 0.95
    # retards de montant libres : un effet négatif du niveau reste possible
    y3 = -0.5 * (X["log_montant"] - X["log_montant"].mean()) / X["log_montant"].std() + rng.normal(0, 0.05, len(X))
    assert models.creer("ridge_contraint").fit(X, y3).coefficients_standardises["log_montant"] < -0.2
    # sans colonne d'année : repli sur RidgeCV pour alpha
    assert np.isfinite(models.creer("ridge_contraint").fit(X.drop(columns="annee"), y2).predict(X)).all()


def test_coherence_et_choix_coherent():
    # signal budget négatif dans les données : ridge incohérent, ridge_contraint cohérent
    res = dispositifs.evaluer(_builder(pente=-1.5), [2024, 2025], REF)
    coh = res["candidats"]["ridge"]["coherence"]
    assert coh["coherent"] is False and coh["coefficients_signaux"]["s_budget"] < 0
    assert res["candidats"]["ridge_contraint"]["coherence"]["coherent"] is True
    assert res["candidats"]["gbm"]["coherence"]["coherent"] is True


def test_ridge_missing_values_imputed_with_indicator():
    X, rng = _jeu()
    y = 0.8 * (X["s_budget"] - 0.5) + rng.normal(0, 0.01, len(X))
    X.loc[X.index[:100], "s_budget"] = np.nan
    m = models.creer("ridge").fit(X, y)
    assert "s_budget_manquant" in m.pre.noms_
    assert np.isfinite(m.predict(X)).all()
    assert np.isfinite(m.predict(X.assign(s_budget=np.nan))).all()


def test_gbm_monotone_budget():
    X, rng = _jeu(400, seed=2)
    y = 1.5 * (X["s_budget"] - 0.5) + 1.0 * (X["s_tendance"] - 0.5) + rng.normal(0, 0.3, len(X))
    m = models.creer("gbm").fit(X, y)
    base = X.iloc[:60]
    for col in ("s_budget", "s_tendance"):
        prev = None
        for v in np.linspace(0, 1, 21):
            p = m.predict(base.assign(**{col: v}))
            if prev is not None:
                assert (p >= prev - 1e-9).all(), f"{col} : la prévision baisse quand le signal augmente"
            prev = p
    assert m.predict(base.assign(s_budget=1.0)).mean() > m.predict(base.assign(s_budget=0.0)).mean() + 0.3
    # bornes de profondeur de la consigne
    p = models.reglages_modeles()["gbm"]
    assert p["max_depth"] <= 3 and p["min_samples_leaf"] >= 5 and p["max_iter"] <= 200 and p["learning_rate"] == 0.05


def test_importance_permutation_finds_signal():
    X, rng = _jeu(300, seed=3)
    y = 1.0 * (X["s_budget"] - 0.5) + rng.normal(0, 0.05, len(X))
    m = models.creer("ridge").fit(X, y)
    imp = explain_reg.importance_permutation(m, X, y, n_repeats=5, random_state=0)
    assert imp.iloc[0]["variable"] == "s_budget" and imp.iloc[0]["importance"] > 0
    tg = models.creer("gbm").fit(X, y)
    assert explain_reg.top_variables(tg, X.iloc[:2])[0][0].startswith("s_budget")


# ---------------------------------------------------------------------------------------------------------------
# Intervalle conforme

def test_conformal_coverage_synthetic():
    rng = np.random.default_rng(0)
    for tirage in (lambda n: rng.normal(0, 0.5, n), lambda n: rng.normal(0.3, 0.4, n) * rng.choice([1, 2], n)):
        cal = tirage(200)
        bas, haut = conformal.intervalle(cal, alpha=0.2, h=1)
        test = tirage(20000)
        assert 0.75 <= np.mean((test >= bas) & (test <= haut)) <= 0.85
    # montants log-normaux : fourchette = central × exp(q), toujours > 0, couverture 75-85 %
    central = rng.uniform(100, 1000, 3000)
    reel = (central + 1) * np.exp(rng.normal(0, 0.6, 3000)) - 1
    q = conformal.intervalle(conformal.residu_log(reel[:200], central[:200]), 0.2, 1)
    lo, hi = central[200:] * np.exp(q[0]), central[200:] * np.exp(q[1])
    assert (lo > 0).all() and 0.75 <= np.mean((reel[200:] >= lo) & (reel[200:] <= hi)) <= 0.85
    # élargissement en racine de l'horizon
    b4, h4 = conformal.intervalle(cal, alpha=0.2, h=4)
    assert h4 == pytest.approx(2 * haut) and b4 == pytest.approx(2 * bas)


def test_biais_agrege():
    d = pd.DataFrame({"central": [90.0, 50.0], "reel": [100.0, 100.0]})
    assert dispositifs.biais_agrege(d) == pytest.approx(140 / 200 - 1)


def test_conformal_na_when_too_few_residuals():
    b, h = conformal.intervalle([0.1, -0.2, 0.05], alpha=0.2)
    assert np.isnan(b) and np.isnan(h)


# ---------------------------------------------------------------------------------------------------------------
# Évaluation causale, empilement, prévision

def _builder(**kw):
    return lambda as_of: _panel(as_of, **kw)


def test_stacking_mesure_causale():
    a = dispositifs.evaluer(_builder(), [2024, 2025], REF)
    b = dispositifs.evaluer(_builder(brouiller_incomplet=True), [2024, 2025], REF)
    # le futur de l'origine (années incomplètes, même absurdes) ne change aucune mesure
    for n in dispositifs.CANDIDATS:
        for c in (2024, 2025):
            assert a["candidats"][n]["par_origine"][c]["mase"] == pytest.approx(b["candidats"][n]["par_origine"][c]["mase"])
    # poids de la première origine égaux ; ceux de 2025 = inverse du MASE de 2024 seulement
    w24, w25 = a["poids_empilement_par_origine"][2024], a["poids_empilement_par_origine"][2025]
    assert all(v == pytest.approx(1 / len(dispositifs.BASES)) for v in w24.values())
    inv = {n: 1 / a["candidats"][n]["par_origine"][2024]["mase"] for n in dispositifs.BASES}
    for n in dispositifs.BASES:
        assert w25[n] == pytest.approx(inv[n] / sum(inv.values()))
    assert a["candidats"]["empilement"]["famille"] == "empilement"
    assert a["effectifs"][2024]["paires_apprentissage"] > 0


def test_ml_learns_signal_and_is_selected():
    res = dispositifs.evaluer(_builder(pente=1.5), [2024, 2025], REF)
    m = {n: res["candidats"][n]["moyenne"]["mase"] for n in dispositifs.CANDIDATS}
    assert m["ridge"] < m["persistance"]
    assert res["choix"]["retenu"] not in dispositifs.REFERENCES
    assert res["choix"]["bat_reference"]


def test_baseline_kept_when_no_signal():
    res = dispositifs.evaluer(_builder(pente=0.0), [2024, 2025], REF)
    assert res["choix"]["retenu"] in dispositifs.REFERENCES
    assert "référence" in res["choix"]["raison"]


def test_prevision_non_testee():
    p = _panel(REF)
    # un dispositif dont le premier montant positif est en 2025 : une seule année complète
    p.loc[(p["dispositif_id"] == "d000") & (p["annee"] < 2025), "montant"] = 0.0
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF)
    prev = dispositifs.prevoir(p, res["choix"], "2026-S50")
    u = prev[prev["dispositif_id"] == "d000"]
    assert len(u) == 3 and not u["teste"].any()
    assert u[["montant_bas", "montant_haut"]].isna().all().all()
    assert u["montant_central"].notna().all()
    t = prev[prev["dispositif_id"] == "d001"]
    assert t["teste"].all() and t[["montant_bas", "montant_haut"]].notna().all().all()
    assert (t["montant_bas"] > 0).all() and (t["montant_bas"] <= t["montant_central"]).all() and (t["montant_central"] <= t["montant_haut"]).all()
    assert list(prev["horizon"].unique()) == [2027, 2028, 2029] and set(prev["version_collecte"]) == {"2026-S50"}
    assert list(prev.columns) == ["dispositif_id", "horizon", "modele", "montant_central", "montant_bas", "montant_haut",
                                  "croissance", "tendance", "teste", "top_variables", "version_collecte"]


def test_amortissement():
    # fonction pure : 50 %/an au-delà de la première année
    assert models.facteur_amortissement(1, 0.5) == 1.0
    assert models.facteur_amortissement(3, 0.5) == pytest.approx(1.75)
    assert float(models.montant_prevu(1000.0, 0.2, 3, 0.5)) == pytest.approx(1001 * np.exp(0.2 * 1.75) - 1)
    # dans la prévision : la croissance de l'horizon suivant vaut la moitié de la précédente
    res = dispositifs.evaluer(_builder(pente=1.5), [2024, 2025], REF)
    assert res["choix"]["retenu"] == "ridge" or res["choix"]["retenu"] in dispositifs.CANDIDATS
    res["choix"]["retenu"] = "ridge"
    prev = dispositifs.prevoir(_panel(REF), res["choix"])
    w = prev.pivot(index="dispositif_id", columns="horizon", values="montant_central")
    l = np.log1p(w)
    d1, d2 = l[2028] - l[2027], l[2029] - l[2028]
    ok = d1.abs() > 1e-6
    assert ok.any()
    np.testing.assert_allclose((d2 / d1)[ok], 0.5, rtol=1e-6)
