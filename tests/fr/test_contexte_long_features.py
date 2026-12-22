"""Variables de contexte long : aucune fuite d'information (HF-97)."""
import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import contexte_long as cl


def _serie(sid, freq, debut, valeurs, delai=None, **kw):
    """Série fictive : `valeurs` aux périodes consécutives depuis `debut` (année pour A ; (année, mois) pour M)."""
    delai = delai if delai is not None else {"A": 366, "T": 120, "M": 30}[freq]
    lignes = []
    for i, v in enumerate(valeurs):
        if freq == "A":
            fin = pd.Timestamp(debut + i, 12, 31)
            per = str(debut + i)
        elif freq == "T":
            a, q = debut + i // 4, i % 4 + 1
            fin, per = pd.Timestamp(a, 3 * q, 1) + pd.offsets.MonthEnd(0), f"{a}-Q{q}"
        else:
            a, m = debut + i // 12, i % 12 + 1
            fin, per = pd.Timestamp(a, m, 1) + pd.offsets.MonthEnd(0), f"{a}-{m:02d}"
        lignes.append({"serie_id": sid, "periode": per, "annee": fin.year, "frequence": freq, "fin_periode": fin, "valeur": float(v),
                       "delai_publication_jours": delai, "usage_modele": kw.get("usage", True), "serie_arretee": False})
    return pd.DataFrame(lignes)


VARS = {"ctx_a": {"serie": "A1", "transformation": "variation_log"}, "ctx_k": {"serie": "K1", "transformation": "niveau_centre"}}


def test_serie_annuelle_decalee_d_au_moins_un_an():
    t = _serie("A1", "A", 2010, [100, 110, 121, 133.1, 146.41, 161.05, 177.16, 194.87, 214.36, 235.8, 259.4, 285.3, 313.8, 345.2, 379.7, 417.7])
    # au 01/01/2025 : l'année 2024 (publiée fin 2025 au plus tôt) n'est pas connue ; la dernière connue est 2023 (publiée au 31/12/2024)
    d = cl.disponible_a(t, pd.Timestamp(2025, 1, 1))
    assert d["annee"].max() == 2023
    assert cl.disponible_a(t, pd.Timestamp(2024, 12, 30))["annee"].max() == 2022


def test_variation_log_des_fenetres_connues():
    t = _serie("A1", "A", 2010, [100.0 * 1.1 ** i for i in range(16)])
    v = cl.variables_a_origine(t, pd.Timestamp(2025, 1, 1), {"ctx_a": VARS["ctx_a"]})
    assert v["ctx_a"] == pytest.approx(np.log(1.1))


def test_une_valeur_future_ne_change_rien():
    base = _serie("A1", "A", 2010, [100.0 * 1.1 ** i for i in range(14)])      # 2010-2023
    futur = pd.concat([base, _serie("A1", "A", 2024, [1e9, 1e12])], ignore_index=True)
    o = pd.Timestamp(2025, 1, 1)
    assert cl.variables_a_origine(base, o, {"ctx_a": VARS["ctx_a"]}) == cl.variables_a_origine(futur, o, {"ctx_a": VARS["ctx_a"]})


def test_mensuel_fenetre_de_douze_mois_connus():
    vals = [100.0] * 24 + [110.0] * 12                                           # 2020-01 a 2022-12
    t = _serie("M1", "M", 2020, vals, 30)
    # au 01/01/2023 : décembre 2022 (+30 j) pas encore publié ; fenêtre = 2021-12 a 2022-11, précédente = 2020-12 a 2021-11
    v = cl.variables_a_origine(t, pd.Timestamp(2023, 1, 1), {"ctx_m": {"serie": "M1", "transformation": "variation_log"}})
    ref = np.log(np.mean([100.0] + [110.0] * 11) / 100.0)
    assert v["ctx_m"] == pytest.approx(ref)


def test_niveau_centre_utilise_seulement_l_historique_connu():
    t = _serie("K1", "M", 2000, list(range(100)) + [1000] * 20)
    v1 = cl.variables_a_origine(t, pd.Timestamp(2008, 6, 1), {"ctx_k": VARS["ctx_k"]})
    v2 = cl.variables_a_origine(t[t["fin_periode"] < pd.Timestamp(2008, 6, 1)], pd.Timestamp(2008, 6, 1), {"ctx_k": VARS["ctx_k"]})
    assert v1["ctx_k"] == pytest.approx(v2["ctx_k"])


def test_serie_absente_ou_hors_modele_donne_nan():
    t = _serie("A1", "A", 2010, [1.0, 2.0, 3.0], 366, usage=False)
    assert np.isnan(cl.variables_a_origine(t, pd.Timestamp(2025, 1, 1), {"ctx_a": VARS["ctx_a"]})["ctx_a"])
    assert np.isnan(cl.variables_a_origine(t[:0], pd.Timestamp(2025, 1, 1), {"ctx_a": VARS["ctx_a"]})["ctx_a"])


def test_valeur_nulle_ou_negative_traitee_en_valeur_absolue():
    t = _serie("A1", "A", 2010, [-100.0 * 1.1 ** i for i in range(16)])        # subventions négatives dans la présentation du compte
    v = cl.variables_a_origine(t, pd.Timestamp(2025, 1, 1), {"ctx_a": VARS["ctx_a"]})
    assert v["ctx_a"] == pytest.approx(np.log(1.1))
