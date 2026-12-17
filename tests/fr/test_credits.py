"""Variante « crédits budgétaires » (HF-87) : variable connue à l'origine, repli, décision D3, publication."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import credits, dispositifs
from frstrat.panel import SIGNAUX

ANNEES = [2022, 2023, 2024, 2025, 2026]
REF = date(2026, 12, 14)


def _monde(n=60, seed=0, informatif=True):
    """Croissance de t à t+1 = pente × variation des crédits de l'année t+1 (+ bruit) : la variable renseigne sur la cible."""
    rng = np.random.default_rng(seed)
    var = rng.uniform(-0.3, 0.6, (n, len(ANNEES)))
    m = np.zeros((n, len(ANNEES)))
    m[:, 0] = rng.uniform(100, 1000, n)
    for k in range(1, len(ANNEES)):
        if informatif:      # niveau propre stable, écart à ce niveau = effet de la variation des crédits de l'année
            m[:, k] = m[:, 0] * np.exp(1.5 * var[:, k] + rng.normal(0, 0.05, n))
        else:
            m[:, k] = m[:, k - 1] * np.exp(rng.normal(0, 0.4, n))
    s = pd.Series({(f"d{i:03d}", an): var[i, k] for i in range(n) for k, an in enumerate(ANNEES)}, dtype=float)
    s.index.names = ["dispositif_id", "annee"]
    return m, s


def _panel(m, as_of):
    rng = np.random.default_rng(1)
    rows = []
    for i in range(len(m)):
        for k, an in enumerate(ANNEES):
            rows.append({"dispositif_id": f"d{i:03d}", "annee": an, "famille": "f", "source_principale": "ademe",
                         "montant": m[i, k], "n_aides": 2, "n_beneficiaires": 1, "complete": an <= as_of.year - 1,
                         **{s: rng.uniform(0, 1) for s in SIGNAUX}})
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def monde():
    m, var = _monde()
    res = dispositifs.evaluer(lambda as_of: _panel(m, as_of), [2024, 2025], REF, credits_var=var)
    return m, var, res


def test_variable_connue_a_l_origine_et_bornee():
    par = dispositifs.load_reglages()
    m, var = _monde(n=30)
    var[("d000", 2026)] = 5.0                        # valeur extrême : bornée
    modele, xp, n = credits.ajuster(_panel(m, REF), 2025, var, par)
    assert xp.loc["d000", credits.COLONNE] == par["credits"]["borne_haute"]
    assert xp.loc["d001", credits.COLONNE] == pytest.approx(var[("d001", 2026)])   # année cible = base + 1
    assert n >= par["modeles_dispositifs"]["min_paires"] and modele is not None


def test_repli_exact_sans_variation_connue():
    par = dispositifs.load_reglages()
    m, _ = _monde(n=40)
    p = _panel(m, REF)
    vide = pd.Series(dtype=float, index=pd.MultiIndex.from_arrays([[], []], names=["dispositif_id", "annee"]))
    base = dispositifs._prevoir_ml(credits.BASE, par)(p, 2025).set_index("dispositif_id")["central"]
    v = dispositifs._prevoir_credits(par, vide)(p, 2025).set_index("dispositif_id")
    assert not v["credits"].any() and (v["central"] - base).abs().max() < 1e-9


def test_variante_informative_publiee_si_elle_bat_publie_et_references(monde):
    _, _, res = monde
    ex = res["experience_credits"]
    v = res["candidats"][credits.VARIANTE]["moyenne_communes"]["mase"]
    pub = res["candidats"]["ridge_contraint_relatif"]["moyenne_communes"]["mase"]
    assert v < pub and ex["variante"] == credits.VARIANTE and ex["statut"] == "propose"
    assert ex["publiee"] and res["choix"]["retenu"] == credits.VARIANTE and res["choix"]["modele_remplace"]
    assert "Peu de paires" in " ".join(ex["notes"]) and "PLF 2027" in " ".join(ex["notes"])


def test_decision_conserve_le_modele_publie_si_la_variante_ne_gagne_pas(monde):
    _, _, res = monde
    cands = {n: {"moyenne_communes": dict(c["moyenne_communes"])} for n, c in res["candidats"].items()}
    publie = res["choix"]["modele_remplace"]
    base = {"retenu": publie, "reference": res["choix"]["reference"], "valeur_reference": res["choix"]["valeur_reference"],
            "origines_communes": res["origines_communes"], "raison": "base"}
    cands[credits.VARIANTE]["moyenne_communes"]["mase"] = cands[publie]["moyenne_communes"]["mase"] * 1.1
    exp = {"n_origines": 1}
    ch = dispositifs._decider_variante(dict(base), exp, cands, "mase", False, credits.VARIANTE, 0.05, "x")
    assert ch["retenu"] == publie and not exp["publiee"] and "non inférieur" in exp["raison"]


def test_variante_non_informative_non_publiee():
    m, var = _monde(informatif=False, seed=3)
    res = dispositifs.evaluer(lambda as_of: _panel(m, as_of), [2024, 2025], REF, credits_var=var)
    ex = res["experience_credits"]
    assert res["choix"]["retenu"] != credits.VARIANTE or ex["mase_variante"] < ex["mase_publie"]
    assert ex["raison"] and "mase_variante" in ex


def test_sans_table_budget_etat_l_experience_est_sautee():
    m, _ = _monde(n=40)
    res = dispositifs.evaluer(lambda as_of: _panel(m, as_of), [2024, 2025], REF)
    assert "experience_credits" not in res and credits.VARIANTE not in res["candidats"]


def test_prevoir_publie_avec_la_variante(monde):
    m, var, res = monde
    prev = dispositifs.prevoir(_panel(m, REF), res["choix"], "v", credits_var=var)
    assert (prev["modele"] == credits.VARIANTE).all() and prev["montant_central"].notna().all()
    with pytest.raises(ValueError):
        dispositifs.prevoir(_panel(m, REF), res["choix"], "v")
