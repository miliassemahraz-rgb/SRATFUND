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
