"""Tests du ciblage : accessibilité par dispositif et table de critères multicritère."""
import numpy as np
import pandas as pd
import pytest

from frstrat import targeting

TOUT = {"section_naf": "*", "categorie": "*", "region_code": "*"}


def _aides(rows):
    d = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant_eur", "siren", "categorie", "region_code",
                                    "naf"])
    d["aide_id"] = [f"a{i}" for i in range(len(d))]
    return d


def _sirens(k, debut=100000000):
    return [f"{debut + i}" for i in range(k)]


def test_accessibility_small_sample_na():
    # d_petit : 5 bénéficiaires < 10 → indice NA ; d_grand : 12 → calculé
    rows = [("d_petit", 2024, 100.0, s, "PME", "11", "62.01Z") for s in _sirens(5)]
    rows += [("d_grand", 2024, 100.0, s, "PME", "11", "62.01Z") for s in _sirens(12, 200000000)]
    acc = targeting.accessibilite(_aides(rows), TOUT, annees=range(2022, 2027)).set_index("dispositif_id")
    assert acc.loc["d_petit", "n_beneficiaires"] == 5 and pd.isna(acc.loc["d_petit", "indice"])
    assert acc.loc["d_grand", "n_beneficiaires"] == 12 and not pd.isna(acc.loc["d_grand", "indice"])
    # seuil lu dans mcda.yaml (ciblage.min_beneficiaires = 10) mais surchargeable
    acc2 = targeting.accessibilite(_aides(rows), TOUT, min_beneficiaires=3).set_index("dispositif_id")
    assert not pd.isna(acc2.loc["d_petit", "indice"])
    assert targeting.min_beneficiaires_defaut() == 10


def test_primo_definition():
    # SIREN aidé en 2022 puis en 2024 : primo en 2022 seulement (1 couple sur 2) ; un SIREN vu en 2024 seulement est primo
    rows = [("d", 2022, 10.0, "111111111", "PME", "11", "62.01Z"),
            ("d", 2024, 10.0, "111111111", "PME", "11", "62.01Z"),
            ("d", 2024, 10.0, "222222222", "PME", "11", "62.01Z")]
    acc = targeting.accessibilite(_aides(rows), TOUT, min_beneficiaires=1).iloc[0]
    assert acc["part_primo"] == pytest.approx(2 / 3)
    # la première année est cherchée sur toutes les aides, dispositif quelconque, y compris avant `annees`
    rows2 = [("d", 2022, 10.0, "111111111", "PME", "11", "62.01Z"),
             ("autre", 2023, 10.0, "333333333", "PME", "11", "62.01Z"),
             ("d", 2024, 10.0, "333333333", "PME", "11", "62.01Z")]
    acc2 = targeting.accessibilite(_aides(rows2), TOUT, annees=[2024], min_beneficiaires=1).set_index("dispositif_id")
    assert acc2.loc["d", "part_primo"] == 0.0           # 333333333 avait déjà une aide en 2023


def test_masked_siren_counted_not_listed():
    rows = [("d", 2024, 100.0, s, "PME", "11", "62.01Z") for s in _sirens(3)]
    rows += [("d", 2024, 700.0, "masque", "PME", "11", "62.01Z"), ("d", 2024, 200.0, "masque", "PME", "11", "62.01Z")]
    acc = targeting.accessibilite(_aides(rows), TOUT, min_beneficiaires=1).iloc[0]
    assert acc["n_beneficiaires"] == 3                      # le masqué n'est pas un bénéficiaire distinct
    assert acc["montant_profil"] == pytest.approx(1200.0)   # mais ses montants sont comptés
    assert acc["part_profil"] == pytest.approx(1.0)
    # la concentration compte le masqué au dénominateur (aucun bénéficiaire identifiable ne le détient) : 300 / 1200
    assert acc["concentration_top10"] == pytest.approx(300 / 1200)
    # primo : seulement les SIREN réels (3 sur 3)
    assert acc["part_primo"] == pytest.approx(1.0)
    acc_df = targeting.accessibilite(_aides(rows), TOUT, min_beneficiaires=1)
    assert "masque" not in acc_df.astype(str).to_numpy()
    assert not any("siren" in c for c in acc_df.columns)


def test_profile_filters_and_part_profil():
    rows = [("d", 2024, 300.0, "111111111", "PME", "11", "62.01Z"),     # section J
            ("d", 2024, 100.0, "222222222", "GE", "11", "62.01Z"),
            ("d", 2024, 600.0, "333333333", "PME", "75", "10.11Z")]     # section C
    a = _aides(rows)
    acc = targeting.accessibilite(a, {"section_naf": "*", "categorie": "PME", "region_code": "*"},
                                  min_beneficiaires=1).iloc[0]
    assert acc["part_profil"] == pytest.approx(0.9) and acc["n_beneficiaires"] == 2
    acc = targeting.accessibilite(a, {"section_naf": "J", "categorie": "*", "region_code": "11"},
                                  min_beneficiaires=1).iloc[0]
    assert acc["part_profil"] == pytest.approx(0.4) and acc["n_beneficiaires"] == 2
    acc = targeting.accessibilite(a, {"section_naf": "C"}, min_beneficiaires=1).iloc[0]    # dimensions absentes = *
    assert acc["part_profil"] == pytest.approx(0.6) and acc["n_beneficiaires"] == 1
    acc = targeting.accessibilite(a, {"categorie": "ETI"}, min_beneficiaires=1).iloc[0]
    assert acc["part_profil"] == 0.0 and acc["n_beneficiaires"] == 0 and pd.isna(acc["indice"])


def test_concentration_top10_and_index_ranks():
    # d_conc : 12 bénéficiaires, un seul détient presque tout ; d_equi : 12 bénéficiaires à parts égales
    rows = [("d_conc", 2024, 10000.0 if i == 0 else 10.0, s, "PME", "11", "62.01Z")
            for i, s in enumerate(_sirens(12))]
    rows += [("d_equi", 2024, 100.0, s, "PME", "11", "62.01Z") for s in _sirens(12, 200000000)]
    acc = targeting.accessibilite(_aides(rows), TOUT).set_index("dispositif_id")
    assert acc.loc["d_equi", "concentration_top10"] == pytest.approx(10 / 12)
    assert acc.loc["d_conc", "concentration_top10"] == pytest.approx((10000 + 9 * 10) / 10110)
    assert acc.loc["d_equi", "indice"] > acc.loc["d_conc", "indice"]
    assert acc["indice"].between(0, 1).all()


def test_section_derived_from_naf_when_absent():
    assert targeting.section_naf("62.01Z") == "J" and targeting.section_naf("10.11Z") == "C"
    assert targeting.section_naf("01.11Z") == "A" and targeting.section_naf("47.11F") == "G"
    assert targeting.section_naf("35.11Z") == "D" and targeting.section_naf("99.00Z") == "U"
    assert targeting.section_naf(None) is None and targeting.section_naf("zz") is None


# ----------------------------------------------------------------------------- table_criteres
CRITERES = {"C1": {"sens": 1}, "C5": {"sens": -1}, "C3": {"sens": "+"}}


def test_table_criteres_basic_and_intervals():
    opt = pd.DataFrame({"C1": [0.1, 0.2], "C5": [0.5, np.nan], "C3": [10.0, 20.0],
                        "C1_bas": [0.0, 0.1], "C1_haut": [0.2, 0.3]}, index=["a", "b"])
    X, sens, bas, haut = targeting.table_criteres(opt, CRITERES)
    assert list(X.columns) == ["C1", "C5", "C3"] and list(X.index) == ["a", "b"]
    assert sens.tolist() == [1, -1, 1]
    assert bas["C1"].tolist() == [0.0, 0.1] and haut["C1"].tolist() == [0.2, 0.3]
    # sans intervalle : bornes égales à la valeur (NA conservé)
    assert bas["C3"].tolist() == [10.0, 20.0] and haut["C3"].tolist() == [10.0, 20.0]
    assert np.isnan(bas.loc["b", "C5"]) and np.isnan(haut.loc["b", "C5"])


def test_table_criteres_errors():
    opt = pd.DataFrame({"C1": [1.0]})
    with pytest.raises(ValueError, match="C5"):
        targeting.table_criteres(opt, {"C1": {"sens": 1}, "C5": {"sens": -1}})
    with pytest.raises(ValueError, match="sens"):
        targeting.table_criteres(opt, {"C1": {"sens": 2}})
    opt2 = pd.DataFrame({"C1": [1.0], "C1_bas": [3.0], "C1_haut": [2.0]})
    with pytest.raises(ValueError, match="borne"):
        targeting.table_criteres(opt2, {"C1": {"sens": 1}})


def test_table_criteres_accepts_yaml_list():
    from frstrat import mcda
    cfg = mcda.charger_config()
    opt = pd.DataFrame({c["id"]: [1.0, 2.0] for c in cfg["criteres"]})
    X, sens, _, _ = targeting.table_criteres(opt, cfg["criteres"])
    assert list(X.columns) == [f"C{i}" for i in range(1, 9)] and sens.tolist() == [1, 1, 1, 1, -1, 1, 1, 1]
