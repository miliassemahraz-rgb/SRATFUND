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
    X = pd.DataFrame({c: rng.uniform(0, 1, n) for c in dict.fromkeys([*features.COLONNES, *features.COLONNES_PROPRE])})
    X["log_montant"] = rng.uniform(10, 18, n)
    X["log_montant_prec"] = X["log_montant"] + rng.normal(0, 0.2, n)
    X["ecart_dernier"] = rng.normal(0, 0.5, n)
    X["log_moy"] = rng.uniform(10, 18, n)
    X["s_reglementation"] = np.nan
    X["s_programmation"] = np.nan
    return X, rng


def test_ridge_recovers_linear_signal():
    X, rng = _jeu()
    y = 0.8 * (X["s_budget"] - 0.5) - 0.3 * (X["s_contexte"] - 0.5) + rng.normal(0, 0.01, len(X))
    m = models.creer("ridge").fit(X, y)     # ridge libre, formulation poolée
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
    y3 = -0.5 * (X["log_moy"] - X["log_moy"].mean()) / X["log_moy"].std() + rng.normal(0, 0.05, len(X))
    assert models.creer("ridge_contraint").fit(X, y3).coefficients_standardises["log_moy"] < -0.2
    # sans colonne d'année : repli sur RidgeCV pour alpha
    assert np.isfinite(models.creer("ridge_contraint").fit(X.drop(columns="annee"), y2).predict(X)).all()


def test_coherence_et_choix_coherent():
    # signal budget négatif dans les données : les ridge contraints restent cohérents (coefficient borné à 0)
    res = dispositifs.evaluer(_builder(pente=-1.5), [2024, 2025], REF)
    for n in ("ridge_contraint", "ridge_contraint_pool"):
        coh = res["candidats"][n]["coherence"]
        assert coh["coherent"] is True and min(coh["coefficients_signaux"].values()) >= -1e-9
    assert res["candidats"]["gbm"]["coherence"]["coherent"] is True
    assert res["choix"]["retenu"] in dispositifs.CANDIDATS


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
    assert a["effectifs"][2024]["paires_pool"] > 0 and a["effectifs"][2024]["paires_apprentissage"] == 0


def test_ml_learns_signal_and_is_selected():
    res = dispositifs.evaluer(_builder(pente=1.5), [2024, 2025], REF)
    m = {n: res["candidats"][n]["moyenne"]["mase"] for n in dispositifs.CANDIDATS}
    assert min(m["ridge_contraint_pool"], m["gbm_pool"]) < m["persistance"]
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
    _coherent(prev)                                            # HF-71 : libellé et croissance_reference, à chaque horizon
    assert list(prev.columns) == ["dispositif_id", "horizon", "modele", "montant_central", "montant_bas", "montant_haut",
                                  "fourchette_classe", "fourchette_repli", "croissance", "croissance_reference", "tendance", "teste", "top_variables",
                                  "version_collecte", "moyenne_propre", "montant_partiel_annee_en_cours",
                                  "alerte_annee_en_cours", "confiance", "base_niveau", "base_inclut_partiel_2026",
                                  "horizon_valide", "montant_central_annee_en_cours", "ratio_annee_en_cours",
                                  "ratio_prevision_suivante", "depassement_annee_en_cours", "niveau_depassement",
                                  "couverture_annee_en_cours", "date_derniere_donnee"]   # HF-85 : signal de l'année en cours


def test_amortissement():
    # fonction pure : 50 %/an au-delà de la première année
    assert models.facteur_amortissement(1, 0.5) == 1.0
    assert models.facteur_amortissement(3, 0.5) == pytest.approx(1.75)
    assert float(models.montant_prevu(1000.0, 0.2, 3, 0.5)) == pytest.approx(1001 * np.exp(0.2 * 1.75) - 1)
    # dans la prévision : la croissance de l'horizon suivant vaut la moitié de la précédente
    res = dispositifs.evaluer(_builder(pente=1.5), [2024, 2025], REF)
    res["choix"]["retenu"] = "ridge_contraint_pool"
    prev = dispositifs.prevoir(_panel(REF), res["choix"])
    w = prev.pivot(index="dispositif_id", columns="horizon", values="montant_central")
    l = np.log1p(w)
    d1, d2 = l[2028] - l[2027], l[2029] - l[2028]
    ok = d1.abs() > 1e-6
    assert ok.any()
    np.testing.assert_allclose((d2 / d1)[ok], 0.5, rtol=1e-6)


# ---------------------------------------------------------------------------------------------------------------
# Formulation relative au niveau propre, moyenne propre, alerte de l'année en cours

def _panel_serie(montants: dict[int, float], partiel_2026: float | None = None, as_of=REF):
    """Un dispositif d'une série donnée (années complètes <= année(as_of)−1) ; 2026 partiel facultatif."""
    rows = []
    for an in ANNEES:
        m = montants.get(an, partiel_2026 if an == 2026 else 0.0)
        rows.append({"dispositif_id": "x", "annee": an, "famille": "f", "source_principale": "ademe", "montant": m,
                     "n_aides": 1, "n_beneficiaires": 1, "complete": an <= as_of.year - 1,
                     **{s: 0.5 for s in SIGNAUX}})
    return pd.DataFrame(rows)


def test_moyenne_propre_reference():
    p = _panel_serie({2022: 196.0, 2023: 225.0, 2024: 41.0, 2025: 398.0}, partiel_2026=845.0)
    d = dispositifs.prevoir_moyenne_propre(p, 2025)
    assert d["central"].iloc[0] == pytest.approx((225 + 41 + 398) / 3)     # 3 dernières années complètes
    assert bool(d["teste"].iloc[0])
    # moins de 2 années : NA, non testé, repli sur le dernier montant
    p1 = _panel_serie({2025: 50.0})
    d1 = dispositifs.prevoir_moyenne_propre(p1, 2025)
    assert not bool(d1["teste"].iloc[0]) and np.isnan(d1["moy_propre"].iloc[0]) and d1["central"].iloc[0] == 50.0
    assert "moyenne_propre" in dispositifs.REFERENCES and dispositifs.FAMILLE["moyenne_propre"] == "reference"


def test_features_propres_et_cible():
    p = _panel_serie({2022: 100.0, 2023: 200.0, 2024: 300.0, 2025: 400.0})
    f = features.construire(p)
    r = f[f["annee"] == 2024].iloc[0]
    assert r["moy_propre"] == pytest.approx(200.0)        # 100, 200, 300
    assert r["ecart_dernier"] == pytest.approx(np.log(301) - np.log(201))
    assert np.isnan(f[f["annee"] == 2022]["moy_propre"].iloc[0])      # une seule année : NA
    X, y = features.paires(p, 2025, None, "propre")
    assert sorted(X["annee"]) == [2023, 2024]              # la paire issue de la 1re année est écartée
    t = X["annee"].to_numpy() == 2024
    assert y[t].iloc[0] == pytest.approx(np.log(401) - np.log(201))
    assert "annee" not in features.COLONNES_PROPRE and "moy_propre" not in features.COLONNES_PROPRE


def test_tendance_relative_a_la_moyenne_propre():
    # 100, 100, 1000 : moyenne 400 ; la moyenne propre prévoit 400 → « stable » (croissance 0 par rapport à la moyenne), alors
    # que la croissance par rapport au dernier montant vaut −60 %
    p = _panel_serie({2022: 100.0, 2023: 100.0, 2024: 100.0, 2025: 1000.0}, as_of=REF)
    prev = dispositifs.prevoir(p, {"retenu": "moyenne_propre", "residus": []}, "v")
    r = prev[prev["horizon"] == 2027].iloc[0]
    assert r["tendance"] == "stable" and r["croissance"] == pytest.approx(400 / 1000 - 1, rel=1e-6)
    assert r["moyenne_propre"] == pytest.approx(400.0)


def test_alerte_annee_en_cours_sans_fuite():
    base = {2022: 196.0, 2023: 225.0, 2024: 41.0, 2025: 398.0}
    choix = {"retenu": "moyenne_propre", "residus": list(np.linspace(-0.3, 0.3, 20)), "alpha": 0.2}
    # partiel 2026 de 1000 : base = (41 + 398 + 1000) / 3 = 479,7 < 0,5 × 1000 → alerte
    a = dispositifs.prevoir(_panel_serie(base, partiel_2026=1000.0), choix, "v")
    r = a[a["horizon"] == 2027].iloc[0]
    assert r["montant_partiel_annee_en_cours"] == 1000.0 and bool(r["alerte_annee_en_cours"]) and r["confiance"] == "basse"
    assert "Alerte" in dispositifs.texte_alerte(2026, 2027, 221.0, 845.0)
    # un partiel inférieur à la moyenne propre ne change ni le montant central ni aucune variable (pas de fuite)
    b = dispositifs.prevoir(_panel_serie(base, partiel_2026=1.0), choix, "v")
    c = dispositifs.prevoir(_panel_serie(base, partiel_2026=0.0), choix, "v")
    rb, rc = b[b["horizon"] == 2027].iloc[0], c[c["horizon"] == 2027].iloc[0]
    assert rb["montant_central"] == rc["montant_central"] == pytest.approx((225 + 41 + 398) / 3)
    assert not bool(rb["alerte_annee_en_cours"]) and rb["confiance"] == "moyenne" and not c["alerte_annee_en_cours"].any()


def test_base_partiel_2026():
    base = {2022: 196.0, 2023: 225.0, 2024: 41.0, 2025: 398.0}
    choix = {"retenu": "moyenne_propre", "residus": [], "alpha": 0.2}
    # partiel > moyenne propre (221,3) : base = moyenne(2024, 2025, partiel)
    r = dispositifs.prevoir(_panel_serie(base, partiel_2026=845.0), choix, "v").query("horizon == 2027").iloc[0]
    assert r["base_niveau"] == pytest.approx((41 + 398 + 845) / 3) and bool(r["base_inclut_partiel_2026"])
    assert r["montant_central"] == pytest.approx((41 + 398 + 845) / 3)
    # partiel <= moyenne propre : base = moyenne propre
    r2 = dispositifs.prevoir(_panel_serie(base, partiel_2026=100.0), choix, "v").query("horizon == 2027").iloc[0]
    assert r2["base_niveau"] == pytest.approx((225 + 41 + 398) / 3) and not bool(r2["base_inclut_partiel_2026"])
    # jamais au test glissant : la prévision du backtest ignore le partiel
    d = dispositifs.prevoir_moyenne_propre(_panel_serie(base, partiel_2026=845.0), 2025)
    assert d["central"].iloc[0] == pytest.approx((225 + 41 + 398) / 3) and not bool(d["base_inclut_partiel"].iloc[0])


def test_relatif_mediane_nulle():
    rng = np.random.default_rng(0)
    n = 31
    d = pd.DataFrame({"dispositif_id": [f"d{i}" for i in range(n)], "dernier": rng.uniform(100, 1000, n)})
    d["serie"] = [[x * 0.9, x] for x in d["dernier"]]
    d["teste"] = True
    xp = pd.DataFrame(index=d["dispositif_id"])
    g = rng.normal(-0.5, 0.3, n)                     # forte dérive commune négative
    out = dispositifs.ancrer(d, xp, g, "gbm_relatif", 0.5)
    p = np.log1p(out["central"].to_numpy()) - np.log1p(out["ancre"].to_numpy())
    assert np.median(p) == pytest.approx(0.0, abs=1e-9)                       # composante commune nulle
    np.testing.assert_allclose(p - np.median(p), (g - np.median(g)), atol=1e-9)    # l'ordre relatif est conservé
    brut = dispositifs.ancrer(d, xp, g, "gbm", 0.5)
    assert np.median(np.log1p(brut["central"]) - np.log1p(brut["ancre"])) < -0.3     # le candidat non relatif garde la dérive


def test_horizon_valide():
    p = _panel(REF)
    prev = dispositifs.prevoir(p, {"retenu": "persistance", "residus": []}, "v", horizons=[2026, 2027, 2028, 2029])
    v = prev.groupby("horizon")["horizon_valide"].all()
    assert bool(v[2026]) and not v[2027] and not v[2028] and not v[2029]       # base 2025 : seul 2026 est à 1 an
    prev = dispositifs.prevoir(p, {"retenu": "persistance", "residus": []}, "v")
    assert not prev["horizon_valide"].any()                                    # 2027-2029 : aucun horizon testé
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF)
    assert res["horizon_teste"] == "1 an"


def test_formulation_propre_origine_sans_paire():
    # origine 2024 : aucune paire exploitable pour la formulation propre → ces modèles valent la moyenne propre
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF)
    assert "experience_nowcast" not in res and "ridge_contraint_relatif_nowcast" not in res["candidats"]   # sans aides : pas d'expérience
    assert res["candidats"]["ridge_contraint"]["par_origine"][2024]["mase"] == pytest.approx(
        res["candidats"]["moyenne_propre"]["par_origine"][2024]["mase"])


# ---------------------------------------------------------------------------------------------------------------
# Comparaison sur origines communes et contrôle du plancher 2026

def test_comparaison_origines_communes():
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF)
    # la formulation « propre » n'a aucune paire à l'origine 2024 : seule 2025 est commune
    assert res["origines_communes"] == [2025] and res["choix"]["origines_communes"] == [2025]
    assert res["candidats"]["gbm"]["entraine_par_origine"] == {2024: False, 2025: True}
    assert res["candidats"]["ridge_contraint_pool"]["entraine_par_origine"][2024] is True
    for n in dispositifs.CANDIDATS:
        c = res["candidats"][n]
        assert c["moyenne_communes"]["mase"] == pytest.approx(c["par_origine"][2025]["mase"])    # colonne de décision
        assert set(c["par_origine"]) == {2024, 2025}                                                # tout reste affiché
    # la valeur du modèle retenu est son MASE sur les origines communes
    n = res["choix"]["retenu"]
    assert res["choix"]["valeur"] == pytest.approx(res["candidats"][n]["moyenne_communes"]["mase"])
    assert "origines communes" in res["metrique_decision"].lower()


def test_origine_exclue_du_choix_reste_calculee_mais_hors_moyenne_d3():
    """HF-93 (approuvée) : une origine listée dans `origines_exclues_choix` reste calculée et affichée, mais n'entre pas dans
    la moyenne qui sert à la règle D3."""
    import copy

    from frstrat.forecast import load_reglages
    base = load_reglages()
    base["modeles_dispositifs"]["min_paires"] = 0          # toutes les origines sont communes
    base["modeles_dispositifs"]["origines_exclues_choix"] = []
    sans = dispositifs.evaluer(_builder(), [2024, 2025], REF, reglages=base)
    assert sans["origines_communes"] == [2024, 2025] and sans["choix"]["origines_exclues_choix"] == []
    par = copy.deepcopy(base)
    par["modeles_dispositifs"]["origines_exclues_choix"] = [2024]
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF, reglages=par)
    assert res["origines_communes"] == [2025] and res["choix"]["origines_communes"] == [2025]
    assert res["choix"]["origines_exclues_choix"] == [2024] and res["origines_exclues_choix"] == [2024]
    for n in dispositifs.CANDIDATS:
        c = res["candidats"][n]
        assert set(c["par_origine"]) == {2024, 2025}                       # l'origine exclue reste calculée et affichée
        assert c["moyenne_communes"]["mase"] == pytest.approx(c["par_origine"][2025]["mase"])   # hors de la moyenne D3
        assert c["par_origine"][2024]["mase"] == pytest.approx(sans["candidats"][n]["par_origine"][2024]["mase"])
        assert c["moyenne"]["mase"] == pytest.approx(sans["candidats"][n]["moyenne"]["mase"])      # moyenne brute inchangée
    assert res["choix"]["valeur"] == pytest.approx(res["candidats"][res["choix"]["retenu"]]["moyenne_communes"]["mase"])
    assert "2024" in res["metrique_decision"] and "exclue" in res["metrique_decision"].lower()


def test_origine_exclue_ignoree_si_elle_viderait_la_moyenne():
    from frstrat.forecast import load_reglages
    par = load_reglages()
    par["modeles_dispositifs"]["min_paires"] = 0
    par["modeles_dispositifs"]["origines_exclues_choix"] = [2024, 2025, 2031]
    res = dispositifs.evaluer(_builder(), [2024, 2025], REF, reglages=par)
    assert res["origines_communes"] == [2024, 2025] and res["choix"]["origines_exclues_choix"] == []


def test_config_origines_exclues_choix_proposee():
    from frstrat.forecast import load_reglages
    md = load_reglages()["modeles_dispositifs"]
    assert md["origines_exclues_choix"] == [2021]


def test_plancher_2026_exclut():
    plancher = {"persistance": {"violation": 0.50}, "moyenne_propre": {"violation": 0.30},
                "ridge_contraint": {"violation": 0.38}, "gbm": {"violation": 0.45},
                "empilement": {"violation": 0.41}, "croissance_moyenne": {"violation": 0.9}}
    ex = dispositifs.exclusions_plancher(plancher, dispositifs.FAMILLE, 0.10)
    assert set(ex) == {"gbm", "empilement"}                  # > 0,30 + 0,10 ; une référence n'est jamais exclue
    assert "moyenne_propre" in ex["gbm"] and "45 %" in ex["gbm"]
    assert dispositifs.exclusions_plancher({"persistance": {"violation": 0.2}}, dispositifs.FAMILLE, 0.1) == {}
    # exclu → jamais publié, et la raison figure dans le choix
    res = dispositifs.evaluer(_builder(pente=1.5), [2024, 2025], REF)
    assert res["choix"]["retenu"] not in res["choix"]["exclus"]
    for n, c in res["candidats"].items():
        assert c["plancher_2026"] is not None and 0.0 <= c["plancher_2026"]["violation"] <= 1.0
        assert (c["exclu"] is not None) == (n in res["choix"]["exclus"])


def test_plancher_2026_mesure():
    # série stable à 100 ; partiel 2026 de 150 > 100 : la persistance viole le plancher, une moyenne aussi
    p = _panel_serie({2022: 100.0, 2023: 100.0, 2024: 100.0, 2025: 100.0}, partiel_2026=150.0)
    pl = dispositifs.plancher_2026(p, models.reglages_modeles.__globals__["load_reglages"](),
                                   {"poids": {s: 0.0 for s in SIGNAUX}, "a": 0.0}, {n: 1 / 6 for n in dispositifs.BASES})
    assert pl["persistance"]["violation"] == 1.0 and pl["persistance"]["ecart_median"] == pytest.approx(100 / 150 - 1)
    p2 = _panel_serie({2022: 100.0, 2023: 100.0, 2024: 100.0, 2025: 100.0}, partiel_2026=40.0)
    pl2 = dispositifs.plancher_2026(p2, models.reglages_modeles.__globals__["load_reglages"](),
                                    {"poids": {s: 0.0 for s in SIGNAUX}, "a": 0.0}, {n: 1 / 6 for n in dispositifs.BASES})
    assert pl2["persistance"]["violation"] == 0.0


# --- HF-71 : la tendance est le libellé de la croissance par rapport au niveau de référence, à chaque horizon ----------
# `prevoir` est appelé avec 2026 (h = 1, la 1re année prévue, non publiée) en plus de 2027-2029 (h = 2 à 4).

def _prevoir_fictif(monkeypatch, nom, lignes):
    """`prevoir` avec un modèle fictif : `lignes` = liste de (dernier, moy_propre, ancre, central de la 1re année)."""
    d = pd.DataFrame([{"dispositif_id": f"d{i}", "serie": [dernier / 2, dernier], "dernier": dernier, "moy_propre": moy,
                       "ancre": ancre, "central": central, "teste": True, "base_inclut_partiel": False}
                      for i, (dernier, moy, ancre, central) in enumerate(lignes)])
    monkeypatch.setattr(dispositifs, "_prevoir_choisi", lambda *a, **k: d)
    monkeypatch.setattr(dispositifs, "_variables_principales", lambda *a, **k: {})
    p = _panel_serie({2022: 1.0, 2023: 1.0, 2024: 1.0, 2025: 1.0})
    return dispositifs.prevoir(p, {"retenu": nom, "residus": []}, "v", horizons=[2026, 2027, 2028, 2029])


def _coherent(prev):
    from frstrat.forecast import grid
    for _, r in prev.iterrows():
        gr = r["croissance_reference"]
        assert r["tendance"] == grid.tendance(gr, {"forte_hausse": 0.15, "hausse": 0.05, "baisse": -0.05,
                                                   "forte_baisse": -0.15})
        att = {"forte hausse": gr >= 0.15, "hausse": 0.05 <= gr < 0.15, "stable": -0.05 < gr < 0.05,
               "baisse": -0.15 < gr <= -0.05, "forte baisse": gr <= -0.15}      # seuils de config/fr/forecast.yaml
        assert att.get(r["tendance"], False), (r["tendance"], gr)


def test_tendance_coherente_avec_croissance_reference_formulation_propre(monkeypatch):
    # niveau de référence = ancre = 100 ; le central de la 1re année est 130 (+30 %), puis la croissance est amortie
    prev = _prevoir_fictif(monkeypatch, "ridge_contraint", [(400.0, 100.0, 100.0, 130.0), (400.0, 100.0, 100.0, 60.0)])
    _coherent(prev)
    a = prev[prev["dispositif_id"] == "d0"].set_index("horizon")
    assert a.loc[2026, "croissance_reference"] == pytest.approx(0.30) and a.loc[2026, "tendance"] == "forte hausse"
    for h in (2026, 2027, 2028, 2029):
        assert a.loc[h, "croissance_reference"] == pytest.approx(a.loc[h, "montant_central"] / 100.0 - 1)
        assert a.loc[h, "base_niveau"] == pytest.approx(100.0)
        assert a.loc[h, "croissance"] == pytest.approx(a.loc[h, "montant_central"] / 400.0 - 1)   # inchangée : vs dernier
    assert a.loc[2027, "croissance_reference"] != pytest.approx(a.loc[2026, "croissance_reference"])   # par horizon
    b = prev[prev["dispositif_id"] == "d1"].set_index("horizon")
    assert b.loc[2026, "tendance"] == "forte baisse" and b.loc[2026, "croissance_reference"] == pytest.approx(-0.4)
    assert (b["croissance_reference"] < 0).all()


def test_tendance_horizon_1_inchangee(monkeypatch):
    # ancien calcul : libellé de c1 / moy − 1 pour la 1re année (h = 1), recopié ensuite sur tous les horizons
    from frstrat.forecast import grid
    seuils = {"forte_hausse": 0.15, "hausse": 0.05, "baisse": -0.05, "forte_baisse": -0.15}
    cas = [(400.0, 100.0, 100.0, 130.0), (400.0, 100.0, 100.0, 60.0), (400.0, 100.0, 100.0, 103.0),
           (400.0, 100.0, 100.0, 92.0), (400.0, 100.0, 100.0, 108.0)]
    prev = _prevoir_fictif(monkeypatch, "ridge_contraint", cas)
    h1 = prev[prev["horizon"] == 2026].reset_index(drop=True)
    assert list(h1["tendance"]) == [grid.tendance(c / moy - 1, seuils) for _, moy, _, c in cas]
    assert list(h1["tendance"]) == ["forte hausse", "forte baisse", "stable", "baisse", "hausse"]


def test_croissance_reference_formulation_pool(monkeypatch):
    # formulation « pool » : ancre = dernier montant (400), mais le niveau de référence est la moyenne propre (200)
    prev = _prevoir_fictif(monkeypatch, "persistance", [(400.0, 200.0, 400.0, 300.0), (400.0, float("nan"), 400.0, 300.0)])
    _coherent(prev)
    a = prev[(prev["dispositif_id"] == "d0") & (prev["horizon"] == 2026)].iloc[0]
    assert a["base_niveau"] == pytest.approx(200.0) and a["croissance_reference"] == pytest.approx(0.5)
    assert a["tendance"] == "forte hausse" and a["croissance"] == pytest.approx(-0.25)       # signes opposés, assumés
    # sans moyenne propre : repli sur le dernier montant
    b = prev[(prev["dispositif_id"] == "d1") & (prev["horizon"] == 2026)].iloc[0]
    assert b["base_niveau"] == pytest.approx(400.0) and b["croissance_reference"] == pytest.approx(-0.25)
    assert b["tendance"] == "forte baisse"
