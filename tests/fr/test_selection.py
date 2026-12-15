import math

import pytest

from frstrat.forecast import selection


def _c(famille, **m):
    return {"famille": famille, "metriques": m}


def test_selection_requires_beating_baseline():
    c = {"persistance": _c("reference", mase=1.03), "grille_A": _c("modele", mase=1.04), "gbm": _c("modele", mase=1.2)}
    r = selection.choisir(c, "mase")
    assert r["retenu"] == "persistance" and not r["bat_reference"]
    assert "règle D3" in r["raison"]


def test_selection_retient_meilleur_modele():
    c = {"persistance": _c("reference", mase=1.0), "ridge": _c("modele", mase=0.9), "gbm": _c("modele", mase=0.8)}
    r = selection.choisir(c, "mase")
    assert r["retenu"] == "gbm" and r["bat_reference"]


def test_stacking_only_if_better():
    c = {"persistance": _c("reference", mase=1.0), "gbm": _c("modele", mase=0.8),
         "empilement": _c("empilement", mase=0.85)}
    assert selection.choisir(c, "mase")["retenu"] == "gbm"
    c["empilement"] = _c("empilement", mase=0.7)
    assert selection.choisir(c, "mase")["retenu"] == "empilement"


def test_auc_plus_grand_meilleur_et_nan_exclu():
    c = {"frequence": _c("reference", auc=0.5), "logit": _c("modele", auc=0.7), "gbm": _c("modele", auc=math.nan)}
    r = selection.choisir(c, "auc")
    assert r["retenu"] == "logit"
    assert [n for n, _ in r["classement"]] == ["logit", "frequence"]


def test_egalite_va_au_plus_simple():
    c = {"persistance": _c("reference", mase=1.0), "gbm": _c("modele", mase=0.8), "ridge": _c("modele", mase=0.8)}
    assert selection.choisir(c, "mase", simplicite=["persistance", "ridge", "gbm"])["retenu"] == "ridge"


def test_sans_reference_refuse():
    with pytest.raises(ValueError):
        selection.choisir({"gbm": _c("modele", mase=0.8)}, "mase")


def test_prefere_modele_coherent_si_proche():
    c = {"persistance": _c("reference", mase=1.0), "ridge": _c("modele", mase=0.880),
         "ridge_contraint": _c("modele", mase=0.895)}
    r = selection.choisir(c, "mase", coherents={"ridge_contraint"})
    assert r["retenu"] == "ridge_contraint" and "cohérent" in r["raison"]
    c["ridge_contraint"] = _c("modele", mase=0.95)
    assert selection.choisir(c, "mase", coherents={"ridge_contraint"})["retenu"] == "ridge"
