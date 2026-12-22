"""Variante « contexte long » (HF-97) : repli, absence de fuite, décision D3 inchangée."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import contexte_long, dispositifs
from frstrat.panel import SIGNAUX

ANNEES = list(range(2019, 2027))
REF = date(2026, 12, 14)


def _table(valeurs_par_an: dict, delai=366):
    """Série annuelle fictive `serie_x` (valeurs par année) et série mensuelle d'opinion `serie_k` constante."""
    lignes = [{"serie_id": "serie_x", "periode": str(a), "annee": a, "frequence": "A", "fin_periode": pd.Timestamp(a, 12, 31),
               "valeur": v, "delai_publication_jours": delai, "usage_modele": True, "serie_arretee": False} for a, v in valeurs_par_an.items()]
    return pd.DataFrame(lignes)


def _cfg():
    par = dispositifs.load_reglages()
    par = {**par, "contexte_long": {**par["contexte_long"], "variables": {"ctx_x": {"serie": "serie_x", "transformation": "variation_log"}}}}
    return par


def _monde(n=30, seed=0):
    rng = np.random.default_rng(seed)
    m = np.zeros((n, len(ANNEES)))
    m[:, 0] = rng.uniform(100, 1000, n)
    for k in range(1, len(ANNEES)):
        m[:, k] = m[:, k - 1] * np.exp(rng.normal(0, 0.3, n))
    return m


def _panel(m, as_of):
    rng = np.random.default_rng(1)
    rows = []
    for i in range(len(m)):
        for k, an in enumerate(ANNEES):
            rows.append({"dispositif_id": f"d{i:03d}", "annee": an, "famille": "f", "source_principale": "ademe", "montant": m[i, k],
                         "n_aides": 2, "n_beneficiaires": 1, "complete": an <= as_of.year - 1,
                         **{s: rng.uniform(0, 1) for s in SIGNAUX}})
    return pd.DataFrame(rows)


def test_nom_et_formulation_propre():
    from frstrat.forecast import models
    assert contexte_long.VARIANTE == "ridge_contraint_relatif_contexte" and models.formulation(contexte_long.VARIANTE) == "propre"


def test_repli_exact_sans_table():
    par = _cfg()
    m = _monde()
    p = _panel(m, REF)
    base = dispositifs._prevoir_ml(contexte_long.BASE, par)(p, 2025).set_index("dispositif_id")["central"]
    v = dispositifs._prevoir_contexte(par, _table({}).iloc[0:0])(p, 2025).set_index("dispositif_id")["central"]
    assert (v - base).abs().max() < 1e-6


def test_aucune_fuite_dans_la_prevision_ni_dans_les_paires():
    """Modifier les valeurs publiées APRÈS l'origine ne change ni les variables ni la prévision de l'origine."""
    par = _cfg()
    m = _monde()
    p = _panel(m, date(2025, 1, 1))
    a = _table({an: 100.0 * 1.05 ** (an - 2000) for an in range(2000, 2025)})
    b = a.copy()
    b.loc[b["annee"] >= 2024, "valeur"] = 1e12            # valeurs de 2024 : publiées fin 2025 au plus tôt, inconnues au 01/01/2025
    xa = contexte_long.ajuster(p, 2024, a, par)[1]
    xb = contexte_long.ajuster(p, 2024, b, par)[1]
    pd.testing.assert_frame_equal(xa, xb)
    fa = dispositifs._prevoir_contexte(par, a)(p, 2024)["central"].to_numpy()
    fb = dispositifs._prevoir_contexte(par, b)(p, 2024)["central"].to_numpy()
    assert np.allclose(fa, fb)


def test_evaluer_decrit_l_experience_et_applique_d3(monkeypatch):
    par = _cfg()
    m = _monde()
    table = _table({an: 100.0 * 1.05 ** (an - 2000) for an in range(2000, 2027)})
    res = dispositifs.evaluer(lambda as_of: _panel(m, as_of), [2024, 2025], REF, reglages=par, contexte_table=table)
    ex = res["experience_contexte"]
    assert ex["variante"] == contexte_long.VARIANTE and ex["statut"] == "experience" and ex["n_origines"] >= 1
    assert contexte_long.VARIANTE in res["candidats"] and ex["mase_variante"] is not None
    # D3 : le bilan consigne la raison dans tous les cas ; si la variante n'est pas publiée, le modèle publié est conservé
    assert ex["raison"]
    if not ex["publiee"]:
        assert res["choix"]["retenu"] == ex["modele_publie_avant"]
    assert "Peu d'années distinctes" in " ".join(ex["notes"])


def test_prevoir_exige_la_table_quand_la_variante_est_retenue():
    par = _cfg()
    m = _monde(n=20)
    p = _panel(m, REF)
    with pytest.raises(ValueError, match="contexte long"):
        dispositifs._prevoir_choisi(contexte_long.VARIANTE, p, 2025, {}, par)
    d = dispositifs._prevoir_choisi(contexte_long.VARIANTE, p, 2025, {}, par, cx=_table({an: 100.0 + an for an in range(2000, 2027)}))
    assert d["central"].notna().all()
