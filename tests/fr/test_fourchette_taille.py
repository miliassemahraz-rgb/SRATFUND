"""Fourchette conforme par classe de taille (HF-105, approuvée)."""
import copy

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import backtest, conformal, dispositifs, load_reglages

REGLAGE = {"seuils_eur": [1e6, 1e7], "min_erreurs_classe": 30}


def _tirage(rng, n):
    """Montants des trois classes ; les petits ont une dispersion 5 fois plus grande."""
    k = rng.integers(0, 3, n)
    dernier = np.array([1e5, 3e6, 5e7])[k]
    return dernier, rng.normal(0.0, np.where(k == 0, 1.0, 0.2))


def _couverture(residus, q_bas, q_haut, masque):
    return float(((residus >= q_bas) & (residus <= q_haut))[masque].mean())


def test_couverture_par_classe_avec_et_sans_la_regle():
    rng = np.random.default_rng(0)
    d_cal, r_cal = _tirage(rng, 3000)
    d, r = _tirage(rng, 30000)
    lo, hi, k, repli = conformal.bornes_par_taille(r_cal, d_cal, d, REGLAGE, 0.2, 1)
    assert not repli.any()
    for classe in (0, 1, 2):
        assert _couverture(r, lo, hi, k == classe) == pytest.approx(0.8, abs=0.03)
    u_lo, u_hi, _, _ = conformal.bornes_par_taille(r_cal, d_cal, d, None, 0.2, 1)
    assert _couverture(r, u_lo, u_hi, k == 0) < 0.65 and _couverture(r, u_lo, u_hi, k == 2) > 0.95


def test_repli_si_classe_trop_petite():
    res = np.concatenate([np.linspace(-1, 1, 100), np.linspace(-0.1, 0.1, 10)])
    dern = np.concatenate([np.full(100, 1e5), np.full(10, 5e7)])
    lo, hi, k, repli = conformal.bornes_par_taille(res, dern, [1e5, 5e7], REGLAGE, 0.2, 4)
    assert list(k) == [0, 2] and list(repli) == [False, True]
    assert (lo[1], hi[1]) == pytest.approx(conformal.intervalle(res, 0.2, 4))              # largeur globale, élargie √h
    assert (lo[0], hi[0]) == pytest.approx(conformal.intervalle(res[:100], 0.2, 4))


def test_classes_aux_seuils_et_libelles():
    assert list(conformal.classe_taille([999_999, 1e6, 9_999_999, 1e7, np.nan], REGLAGE["seuils_eur"])) == [0, 1, 1, 2, -1]
    assert conformal.libelles_classes(REGLAGE["seuils_eur"]) == ["< 1 M€", "1 à 10 M€", "≥ 10 M€"]


def _serie(montants: dict[str, list[float]]) -> pd.DataFrame:
    return pd.DataFrame([{"dispositif_id": i, "annee": 2021 + j, "montant": v} for i, m in montants.items()
                         for j, v in enumerate(m)])


def _persistance(panel, base_year):
    d = panel[panel["annee"] == base_year][["dispositif_id", "montant"]].rename(columns={"montant": "dernier"})
    return d.assign(central=d["dernier"], teste=True)


def test_classe_sans_fuite_du_reel():
    """La classe d'une erreur interne vient du dernier montant connu à l'origine, jamais du réel visé."""
    p = _serie({"petit": [5e5, 5e5, 5e5, 5e7], "gros": [5e7, 5e7, 5e7, 5e5]})
    e = dispositifs._erreurs_internes_log(p, _persistance)
    assert sorted(e["dernier"]) == [5e5, 5e5, 5e7, 5e7]
    saut = e[e["residu"] > 1]                                     # le petit qui passe à 50 M€ reste « petit »
    assert list(saut["dernier"]) == [5e5]


def test_central_inchange():
    from tests.fr.test_models import REF, _builder, _panel
    avec = copy.deepcopy(load_reglages())
    avec["modeles_dispositifs"]["fourchette_par_taille"] = {"seuils_eur": [1e3, 1e4], "min_erreurs_classe": 5}
    sans = copy.deepcopy(avec)
    del sans["modeles_dispositifs"]["fourchette_par_taille"]
    a = dispositifs.evaluer(_builder(), [2024, 2025], REF, reglages=avec)
    b = dispositifs.evaluer(_builder(), [2024, 2025], REF, reglages=sans)
    assert "fourchette_par_taille" in a and "fourchette_par_taille" not in b
    assert a["choix"]["retenu"] == b["choix"]["retenu"]
    for n, c in a["candidats"].items():
        for cible, m in c["par_origine"].items():
            for cle in ("mase", "mdape", "spearman", "n"):
                np.testing.assert_equal(m[cle], b["candidats"][n]["par_origine"][cible][cle])
    pa = dispositifs.prevoir(_panel(REF), a["choix"], reglages=avec)
    pb = dispositifs.prevoir(_panel(REF), b["choix"], reglages=sans)
    pd.testing.assert_series_equal(pa["montant_central"], pb["montant_central"])
    assert pa.loc[pa["teste"], "fourchette_classe"].notna().all() and pb["fourchette_classe"].isna().all()
    bloc = a["fourchette_par_taille"]
    assert sum(c["n_residus"] for c in bloc["classes"]) == len(a["choix"]["residus"]) == len(a["choix"]["residus_dernier"])
    assert bloc["couverture"] == a["candidats"][a["choix"]["retenu"]]["moyenne_communes"]["couverture"]
