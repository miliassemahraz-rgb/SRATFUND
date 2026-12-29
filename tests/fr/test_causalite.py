"""Étude de causalité (HF-109) sur données simulées."""
import numpy as np
import pandas as pd
import pytest

from frstrat import causalite as c

CFG = c.charger_reglages()
PA, PB = CFG["etude_a"], CFG["etude_b"]


def _indicateur(rng, n=180, debut="2010-01"):
    """Niveau positif dont la variation log sur 12 mois est un bruit blanc."""
    e = rng.normal(0, 0.1, n)
    log_x = e.copy()
    for t in range(12, n):
        log_x[t] = log_x[t - 12] + e[t]
    niveau = pd.Series(100 * np.exp(log_x), index=pd.period_range(debut, periods=n, freq="M"))
    return {"id": "simule", "libelle": "simulé", "x": c.transformer(niveau), "decalage_publication": 1}


def _serie(y):
    return {"cible": "nationale", "origine": "nationale", "famille": None, "y": y}


def _causee(seed=1):
    rng = np.random.default_rng(seed)
    ind = _indicateur(rng)
    idx = ind["x"].index[24:]
    z = np.nan_to_num(c.aligner(ind["x"], idx, 3 + 1))
    y = pd.Series(rng.poisson(np.exp(1.8 + 4.0 * z)).astype(float), index=idx)
    return y, ind


def test_cause_a_trois_mois_detectee():
    y, ind = _causee()
    r = {t["retard_mois"]: t for t in c.etude_a([_serie(y)], [ind], PA)}
    t = r[3]
    assert t["q_bh"] < 0.001 and t["placebo_p"] >= 0.05 and t["gain_hors_echantillon"] > 0
    assert t["verdict"] == c.DETECTE and t["rapport_taux"] > 1
    assert all(r[L]["verdict"] != c.DETECTE for L in (1, 6, 12))


def test_bruit_pur_sans_anteriorite():
    rng = np.random.default_rng(7)
    ind = _indicateur(rng)
    y = pd.Series(rng.poisson(5.0, 150).astype(float), index=ind["x"].index[24:174])
    tests = c.etude_a([_serie(y)], [ind], PA)
    assert [t["verdict"] for t in tests] == [c.AUCUN] * 4


def test_serie_trop_courte_non_testable():
    rng = np.random.default_rng(3)
    ind = _indicateur(rng)
    y = pd.Series(rng.poisson(5.0, 30).astype(float), index=ind["x"].index[100:130])
    tests = c.etude_a([_serie(y)], [ind], PA)
    assert all(t["verdict"] == c.NON_TESTABLE and np.isnan(t["q_bh"]) for t in tests)


def test_aucune_information_future():
    y, ind = _causee()
    coupure = pd.Period("2019-06", freq="M")
    autre = ind["x"].copy()
    autre[autre.index > coupure] += 5.0
    for L in (1, 6):
        z0, z1 = (c.aligner(x, y.index, L + 1) for x in (ind["x"], autre))
        avant = y.index <= coupure + L + 1
        np.testing.assert_array_equal(z0[avant], z1[avant])
        # hors échantillon : les prévisions d'une origine ne changent ni avec les comptes ni avec l'indicateur futurs
        h0 = c.hors_echantillon(y, ind["x"], L, 1, PA)["previsions"]
        y2 = y.copy()
        y2[y2.index >= pd.Period("2020-01", freq="M")] += 50
        x2 = ind["x"].copy()
        x2[x2.index >= pd.Period("2019-12", freq="M")] += 5.0      # connus après fin décembre 2019
        h1 = c.hors_echantillon(y2, x2, L, 1, PA)["previsions"]
        p0, p1 = (next(p for p in h if p["origine"] == 2020) for h in (h0, h1))
        np.testing.assert_allclose(p0["avec"], p1["avec"])
        np.testing.assert_allclose(p0["sans"], p1["sans"])


def test_prevision_directe_indicateur_neutre_au_dela_du_retard():
    y, ind = _causee()
    for p in c.hors_echantillon(y, ind["x"], 3, 1, PA)["previsions"]:
        assert p["avec"][3:] == p["sans"][3:] and p["avec"][:3] != p["sans"][:3]
    X = c.matrice_horizon(y, 4, PA)
    assert [n for n in X.columns if n.startswith("lag_")] == ["lag_4", "lag_12"]
    assert [n for n in c.matrice_horizon(y, 12, PA).columns if n.startswith("lag_")] == ["lag_12"]


def test_divergence_gain_non_exploitable(monkeypatch):
    y, ind = _causee()
    monkeypatch.setattr(c, "_predire", lambda r, X: 1e9)
    h = c.hors_echantillon(y, ind["x"], 3, 1, PA)
    assert h["divergent"] and h["gain"] is None
    t = next(t for t in c.etude_a([_serie(y)], [ind], PA) if t["retard_mois"] == 3)
    assert t["verdict"] == c.FRAGILE


def test_dates_imputees_retirees_de_l_etude_mensuelle():
    aap = pd.DataFrame({"source": ["a"] * 3 + ["b"] * 4,
                        "date_ouverture": pd.to_datetime(["2024-01-01", "2025-01-01", "2025-03-05", "2024-01-01",
                                                          "2024-02-01", "2024-03-01", None])})
    filtre, bilan = c.dates_imputees(aap, PA)
    assert bilan["a"]["n_retires_etude_a"] == 2 and bilan["b"]["n_retires_etude_a"] == 0 and len(filtre) == 5


def test_etude_en_echec_n_arrete_pas_la_strategie(tmp_path, capsys):
    from frstrat import run_strategie
    (tmp_path / "meta.json").write_text("{}", encoding="utf-8")
    ctx = run_strategie.Contexte(version="2000-S01", processed=tmp_path, resultats=tmp_path, collecte_base=tmp_path)
    run_strategie._causalite(ctx, tmp_path)
    assert "ALERTE" in capsys.readouterr().err


def test_appels_futurs_et_mois_en_cours_ignores():
    aap = pd.DataFrame({"source": "aap_tee", "famille": "energie",
                        "date_ouverture": pd.to_datetime(["2025-01-10", "2026-11-30", "2026-12-01", "2027-03-01"])})
    fin = c.dernier_mois_complet("2026-12-28")
    assert str(fin) == "2026-11"
    s = next(s for s in c.series_aap(aap, fin, PA) if s["cible"] == "nationale")
    assert s["y"].sum() == 2 and str(s["y"].index[-1]) == "2026-11"


def test_publication_et_transformation():
    assert c.decalage_publication(30, PA) == 1 and c.decalage_publication(60, PA) == 2
    assert c.decalage_publication(None, PA) == 1
    idx = pd.period_range("2020-01", periods=13, freq="M")
    assert c.transformer(pd.Series(np.arange(-6, 7), index=idx)).iloc[-1] == 12
    assert c.transformer(pd.Series(np.arange(1, 14), index=idx)).iloc[-1] == pytest.approx(np.log(13))


def test_grille_de_verdict():
    assert c.verdict(False, np.nan, 0.1, None, 0.05, None) == c.NON_TESTABLE
    assert c.verdict(True, 0.5, 0.1, 0.9, 0.05, True) == c.AUCUN
    assert c.verdict(True, 0.01, 0.1, 0.01, 0.05, True) == c.FRAGILE
    assert c.verdict(True, 0.01, 0.1, 0.9, 0.05, False) == c.FRAGILE
    assert c.verdict(True, 0.01, 0.1, 0.9, 0.05, True) == c.DETECTE


def _panneau(effet, seed=11):
    rng = np.random.default_rng(seed)
    lignes = [(f, a, rng.normal(0, 0.2)) for f in "abcde" for a in range(2017, 2027)]
    signal = pd.DataFrame(lignes, columns=["famille", "annee", "signal"])
    cible = signal[signal["annee"] <= 2025].assign(cible=lambda d: effet * d["signal"] + rng.normal(0, 0.05, len(d)))
    return signal, cible[["famille", "annee", "cible"]]


def test_etude_b_effet_detecte_et_permutation_reproductible():
    par = {**PB, "permutations": 200, "bootstrap": 100}
    signal, cible = _panneau(1.5)
    t1 = c.test_b("x", cible, signal, "ols", par, 1)
    t2 = c.test_b("x", cible, signal, "ols", par, 1)
    assert t1 == t2
    assert t1["p"] < 0.05 and t1["placebo_p"] >= 0.05 and t1["signe_stable"]
    assert t1["coef"] == pytest.approx(1.5, abs=0.2) and t1["ic_bas"] < t1["coef"] < t1["ic_haut"]


def test_etude_b_non_testable():
    signal, cible = _panneau(1.0)
    t = c.test_b("x", cible[cible["famille"].isin(list("abc"))], signal, "ols", PB, 1)
    assert not t["testable"]


def test_signal_pondere_programme_compte_une_fois():
    v = pd.DataFrame({"programme_code": ["1", "2"], "annee": [2024, 2024], "var_cp": [1.0, 0.0],
                      "cp_base": [10.0, 30.0], "cp_cible": [20.0, 30.0]})
    corr = {"d1": {"programmes": ["1", "2"]}, "d2": {"programmes": ["1"]}}
    s = c.signal_familles(v, corr, {"d1": "energie", "d2": "energie"})
    assert s["signal"].iloc[0] == pytest.approx(0.25)


def test_mention_et_json():
    assert c.mention(CFG["mention"]).startswith("Prévision indicative ; fiabilité mesurée : non applicable")
    assert c._propre({"a": float("nan"), "b": np.int64(2)}) == {"a": None, "b": 2}
