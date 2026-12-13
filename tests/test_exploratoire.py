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
