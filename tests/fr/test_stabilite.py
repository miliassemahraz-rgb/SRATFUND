"""Stabilité du classement et variante stabilisée (HF-110)."""
import numpy as np
import pandas as pd
import pytest

from frstrat import stabilite as s
from frstrat.strategie import contributions
from frstrat.mcda import promethee


def _rangs(ids):
    return pd.Series(range(1, len(ids) + 1), index=list(ids))


IDS = [f"d{i:02d}" for i in range(1, 16)]


def test_classement_identique():
    r = _rangs(IDS)
    assert s.chevauchement(IDS[:10], IDS[:10]) == 1
    assert s.tau_communs(r, r) == (pytest.approx(1.0), 15)


def test_permutation_connue():
    # un échange de deux voisins parmi 5 options : 9 paires concordantes, 1 discordante, tau = 0,8
    tau, n = s.tau_communs(_rangs("abcde"), _rangs("abdce"))
    assert n == 5 and tau == pytest.approx(0.8)
    assert s.chevauchement(IDS[:10], IDS[1:11]) == pytest.approx(0.9)


def test_tau_sur_les_seuls_communs():
    assert s.tau_communs(_rangs("abcx"), _rangs("yabc")) == (pytest.approx(1.0), 3)


def _table(X):
    w, sens = np.array([0.5, 0.5]), np.array([1, 1])
    q, p = promethee.seuils_defaut(X)
    k = contributions(X, w, sens, q, p)
    return pd.DataFrame({"phi": promethee.classer(X, w, sens, q, p)["phi"], "k_C2": k[:, 0], "k_C3": k[:, 1]},
                        index=list("abcd"))


def test_decomposition_somme_egale_la_variation_de_score():
    X = np.array([[0.9, 1.0], [0.5, 3.0], [0.2, 2.0], [0.7, 5.0]])
    Y = X.copy()
    Y[:, 0] = [0.1, 0.8, 0.6, 0.3]
    d = s.decomposition(_table(X), _table(Y))
    somme = d[[f"delta_{c}" for c in s.CRITERES]].sum(axis=1)
    np.testing.assert_allclose(somme, d["delta_phi"], atol=1e-12)
    assert d["delta_phi"].abs().max() > 0
    assert s.parts_criteres([d])["C2"] + s.parts_criteres([d]).get("C3", 0) == pytest.approx(1.0)
    assert s.critere_principal(d.iloc[0]) == "C2"


@pytest.mark.parametrize("rang,reste", [(11, True), (12, True), (13, False)])
def test_hysteresis_sortant(rang, reste):
    precedent = IDS[:10]
    ordre = [i for i in IDS if i != "d01"]
    ordre.insert(rang - 1, "d01")
    top = s.hysteresis(_rangs(ordre), precedent)
    assert len(top) == 10 and ("d01" in top) is reste


def test_hysteresis_nouveau_au_rang_11_n_entre_pas_et_complement():
    precedent = IDS[:10]
    assert "d11" not in s.hysteresis(_rangs(IDS), precedent)
    # un dispositif précédent disparu : le complément se fait par rang stabilisé
    top = s.hysteresis(_rangs([i for i in IDS if i != "d05"]), precedent)
    assert len(top) == 10 and "d11" in top
    assert s.hysteresis(_rangs(IDS), None) == IDS[:10]


def test_lissage_version_absente_non_comptee():
    h = [pd.Series({"a": 0.2, "b": 0.4}), pd.Series({"a": 0.4}), pd.Series({"a": 0.9, "b": 0.8})]
    m, n = s.c2_lisse(h, 4)
    assert m["a"] == pytest.approx(0.5) and m["b"] == pytest.approx(0.6) and n["b"] == 2
    m2, n2 = s.c2_lisse(h, 2)
    assert m2["a"] == pytest.approx(0.65) and m2["b"] == pytest.approx(0.8) and n2["b"] == 1


def test_etude_en_echec_n_arrete_pas_la_strategie(tmp_path, capsys):
    from frstrat import run_strategie
    (tmp_path / "meta.json").write_text("{}", encoding="utf-8")
    run_strategie._stabilite(tmp_path)
    assert "ALERTE" in capsys.readouterr().err
