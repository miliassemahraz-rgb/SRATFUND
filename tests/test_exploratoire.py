"""Tests H-37 (lissage et groupes, exploratoire) : aucun appel réseau ni modèle."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def test_ses_valeurs_a_la_main():
    from eustrat.forecast.lissage import ses
    lvl, err = ses(np.array([[1.0, 2, 3, 4]]), 0.5)
    assert lvl[0] == pytest.approx(3.125)
    assert (err ** 2).sum() == pytest.approx(6.3125)


def test_holt_valeurs_a_la_main():
    from eustrat.forecast.lissage import holt, holt_forecast
    l, b, err = holt(np.array([[1.0, 2, 3, 4]]), 0.5, 0.5, 0.9)
    assert l[0] == pytest.approx(3.84471875) and b[0] == pytest.approx(0.875828125)
    assert err.shape == (1, 2) and (err ** 2).sum() == pytest.approx(0.14375531640625)
    assert holt_forecast(l, b, 0.9, 1)[0] == pytest.approx(4.6329640625)
    assert holt_forecast(l, b, 0.9, 2)[0] == pytest.approx(5.34238484375)


def test_tune_grille():
    from eustrat.forecast.lissage import tune
    Y = np.array([[0, 1, 2, 3, 4, 5.0], [1, 1.5, 2, 2.5, 3, 3.5]])
    p = tune(Y)
    assert p["holt"] == {"alpha": 0.9, "beta": 0.9, "phi": 0.98} and p["ses"] == {"alpha": 0.9}


def test_tune_egalite_premier_de_la_grille():
    from eustrat.forecast.lissage import tune
    p = tune(np.full((3, 6), 2.0))                     # série constante : toutes les erreurs nulles
    assert p["holt"] == {"alpha": 0.1, "beta": 0.1, "phi": 0.8} and p["ses"] == {"alpha": 0.1}


def test_tune_ignore_les_series_courtes():
    from eustrat.forecast.lissage import eligible, panel_from
    P = panel_from({2021: pd.Series({"A": 1e6, "B": 0.0}), 2022: pd.Series({"A": 2e6}),
                    2023: pd.Series({"A": 3e6, "B": 5e6})}, years=(2021, 2022, 2023))
    assert list(eligible(P, 2023)) == ["A"]            # B : une seule année financée


def _fake_target(monkeypatch, data):
    from eustrat.forecast import models as M
    monkeypatch.setattr(M, "target", lambda y: pd.Series(data.get(y, {}), dtype=float))


def _data(n=12, seed=0):
    rng = np.random.default_rng(seed)
    return {y: {f"P{i:02d}": float(rng.uniform(1, 50)) * 1e6 for i in range(n)} for y in range(2021, 2027)}


def test_fiabilite_plis(monkeypatch):
    from eustrat.forecast import lissage as L
    _fake_target(monkeypatch, _data())
    tab, info = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    assert set(tab.cible) == {2024, 2025, 2026, "moyenne"}
    assert info["plis_omis"] == {2023: "historique de moins de 3 points"}
    assert {"SES", "Holt", "C", "stabilite", "prolongement", "retour_moyenne"} <= set(tab.methode)
    assert set(tab.mesure) == {"Corrélation de rang (croissance)", "Top 20 des hausses", "Tendance exacte"}


def test_fiabilite_sans_fuite(monkeypatch):
    from eustrat.forecast import lissage as L
    d = _data()
    _fake_target(monkeypatch, d)
    a, ia = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    d[2026] = {k: v * 7 for k, v in d[2026].items()}
    _fake_target(monkeypatch, d)
    b, ib = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    for c in (2024, 2025):
        assert ia["plis"][c]["parametres"] == ib["plis"][c]["parametres"]
        pd.testing.assert_frame_equal(a[a.cible == c].reset_index(drop=True), b[b.cible == c].reset_index(drop=True))


def _P(rows):  # rows: {pid: [y2021..y2026] en M€}
    from eustrat.forecast.lissage import panel_from
    return panel_from({2021 + t: pd.Series({k: v[t] * 1e6 for k, v in rows.items()}) for t in range(6)})


def _fc(pids):
    return pd.DataFrame({"priority_id": pids, "tendance": "stable", "appels_annee_suivante_publies": True})


def test_lissage_annees_a_zero():
    from eustrat.forecast.lissage import lissage_table, tune, eligible
    P = _P({"A": [9, 6, 3, 1, 0, 0], "B": [1, 2, 3, 4, 5, 6], "C": [2, 2, 2, 2, 2, 2], "D": [5, 0, 5, 0, 5, 0]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(list("ABCD")), {}).set_index("priority_id")
    assert (t.statut == "prévue").all() and t.annees_financees["A"] == 4
    assert (t[["ses_2027_meur", "holt_2027_meur", "holt_2028_meur"]] >= 0).all().all()
    assert np.isfinite(t.score_holt).all()


def test_lissage_historique_court():
    from eustrat.forecast.lissage import lissage_table, tune, eligible, HISTORIQUE_COURT
    P = _P({"A": [1, 2, 3, 4, 5, 6], "B": [0, 0, 0, 0, 1, 2], "Z": [0] * 6, "C": [3, 3, 3, 3, 3, 3],
            "D": [1, 1, 1, 1, 1, 1]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(["A"]), {}).set_index("priority_id")
    assert t.loc[["B", "Z"], "statut"].eq(HISTORIQUE_COURT).all()
    assert t.loc[["B", "Z"], ["holt_2027_meur", "score_holt"]].isna().all().all()
    assert t.loc[["B", "Z"], "position"].fillna("").eq("").all()
    assert t.position_C["B"] == "non classée par C"


def test_positions_egalites():
    from eustrat.forecast.coverage import POSITION_LABELS
    from eustrat.forecast.lissage import lissage_table
    P = _P({f"P{i}": [2, 2, 2, 2, 2, 2] for i in (7, 3, 5, 1, 8, 2, 6, 4)})   # 8 scores égaux
    params = {"ses": {"alpha": 0.5}, "holt": {"alpha": 0.5, "beta": 0.5, "phi": 0.9}}
    t = lissage_table(P, params, _fc([]), {})
    assert t.priority_id.tolist() == [f"P{i}" for i in range(1, 9)]
    assert t.position.tolist() == [POSITION_LABELS[k] for k in ("baisse", "baisse", "stable", "stable",
                                                                "hausse", "hausse", "forte hausse", "forte hausse")]
    assert t.equals(lissage_table(P, params, _fc([]), {}))


def _cp_co():
    cp = pd.DataFrame({"pic": ["1", "1", "2", "3", "4", "5"], "priority_id": ["P1", "P2", "P1", "P2", "P1", "P1"],
                       "signal": ["activité", "activité", "activité", "activité", "appel", "activité"],
                       "eur": [6.0, 4.0, 0.0, 5.0, 9.0, 1.0], "n_projects": [1, 1, 1, 2, 1, 1]})
    co = pd.DataFrame({"pic": ["1", "2", "3", "4", "5"], "country": ["FR", "PL", "DE", "FR", "FR"],
                       "sme": pd.array([True, None, False, True, True], dtype="boolean"),
                       "natural_person": [False, False, False, False, True], "n_projects": [1, 1, 2, 1, 1],
                       "eu_contribution_eur": [12.0, 3.0, 5.0, 9.0, 1.0]})
    return cp, co


def test_features_univers():
    from eustrat.forecast.groupes import company_features
    cp, co = _cp_co()
    F = company_features(cp, co, old={"3"}, bien_placees={"P1"})
    assert sorted(F.index) == ["1", "2", "3"]          # 4 : appel seulement ; 5 : personne physique
    assert F.part_bien_placees.to_dict() == {"1": 0.6, "2": 0.0, "3": 0.0}   # 2 : montant aligné nul → 0
    assert F.pme.to_dict() == {"1": 1, "2": 0, "3": 0} and F.ue13["2"] == 1
    assert F.nouveau.to_dict() == {"1": 1, "2": 1, "3": 0} and F.n_projets["3"] == 2 and F.n_priorites["1"] == 2


def test_kmeans_blocs_et_graine():
    from eustrat.forecast.groupes import kmeans
    rng = np.random.default_rng(1)
    X = np.vstack([rng.normal(c, 0.1, (30, 2)) for c in (0, 5, 10)])
    lab, _ = kmeans(X, 3)
    assert len(set(lab[:30])) == len(set(lab[30:60])) == len(set(lab[60:])) == 1 and len(set(lab)) == 3
    assert (kmeans(X, 3)[0] == lab).all()


def test_silhouette_a_la_main():
    from eustrat.forecast.groupes import silhouette
    assert silhouette(np.array([[0.0], [1], [10], [11]]), np.array([0, 0, 1, 1])) == pytest.approx(0.899749373433584)


def test_choose_k_egalite(monkeypatch):
    from eustrat.forecast import groupes as G
    monkeypatch.setattr(G, "silhouette", lambda X, lab, **k: 0.5)
    k, _, sil = G.choose_k(np.random.default_rng(0).normal(size=(40, 3)))
    assert k == 3 and set(sil) == {3, 4, 5, 6}


def test_silhouette_sans_tenseur_3d(monkeypatch):
    from eustrat.forecast import groupes as G
    orig = G._d2

    def garde(A, B):
        assert not (len(A) > 1000 and len(B) > 1000), "tenseur n x n x d interdit"
        return orig(A, B)
    monkeypatch.setattr(G, "_d2", garde)
    rng = np.random.default_rng(3)
    X = rng.normal(size=(1500, 7))
    lab = rng.integers(0, 3, 1500)
    s = G.silhouette(X, lab, sample=1500)
    # référence naïve sur les 1500 points
    D = np.sqrt(((X[:, None, :] - X[None, :, :]) ** 2).sum(axis=2))
    tot = 0.0
    for i in range(1500):
        own = lab == lab[i]
        a = D[i, own].sum() / (own.sum() - 1)
        b = min(D[i, lab == g].mean() for g in range(3) if g != lab[i])
        tot += (b - a) / max(a, b)
    assert s == pytest.approx(tot / 1500)


def test_lloyd_centres_vides_distincts():
    from eustrat.forecast.groupes import _lloyd
    X = np.repeat(np.array([[0.0], [1], [2], [3]]), 5, axis=0)
    C = np.array([[0.0], [0.0], [0.0], [1.0]])   # deux groupes vides à la première itération
    lab, _ = _lloyd(X, C.copy(), max_iter=1)
    assert len(set(lab)) == 4
