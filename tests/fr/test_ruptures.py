"""Contrôle des ruptures de série (changement de périmètre entre années) par source et par dispositif (HF-91)."""
import pandas as pd

from frstrat import ruptures


def _a(rows):
    return pd.DataFrame(rows, columns=["source", "dispositif_id", "annee", "montant_eur"])


def test_saut_de_volume_detecte_par_source_et_dispositif():
    rows = []
    for an, m in [(2018, 100e6), (2019, 110e6), (2020, 120e6), (2021, 900e6), (2022, 950e6)]:
        rows.append(("scdl", "d1", an, m))
        rows.append(("scdl", "d2", an, 50e6))
    r = ruptures.detecter(_a(rows), seuil_ratio=3.0, montant_min=1e6, derniere_annee=2022)
    assert [(x["cle"], x["annee"]) for x in r["sources"]] == [("scdl", 2021)]
    assert [(x["cle"], x["annee"]) for x in r["dispositifs"]] == [("d1", 2021)]
    assert r["sources"][0]["ratio"] > 3 and r["sources"][0]["sens"] == "hausse"


def test_baisse_brutale_et_petits_montants_ignores():
    rows = [("s", "d", 2019, 500e6), ("s", "d", 2020, 40e6), ("p", "q", 2019, 10.0), ("p", "q", 2020, 5000.0)]
    r = ruptures.detecter(_a(rows), seuil_ratio=3.0, montant_min=1e6, derniere_annee=2020)
    assert [(x["cle"], x["sens"]) for x in r["sources"]] == [("s", "baisse")]


def test_annee_apres_la_derniere_complete_non_jugee():
    rows = [("s", "d", 2024, 100e6), ("s", "d", 2025, 100e6), ("s", "d", 2026, 5e6)]
    assert ruptures.detecter(_a(rows), 3.0, 1e6, derniere_annee=2025)["sources"] == []


def test_bilan_historique_origines_et_exclusions():
    import numpy as np
    from frstrat import ruptures
    annees = list(range(2018, 2027))
    rows = [{"dispositif_id": f"d{i}", "annee": a, "source_principale": "s", "montant": 100.0 + a - 2018,
             "complete": a <= 2025} for i in range(3) for a in annees]
    p = pd.DataFrame(rows)
    b = ruptures.bilan_origines(lambda as_of: p.assign(complete=p["annee"] <= as_of.year - 1), [2021, 2022])
    assert b == {2021: {"dispositifs_apprentissage": 3, "testes": 3}, 2022: {"dispositifs_apprentissage": 3, "testes": 3}}
