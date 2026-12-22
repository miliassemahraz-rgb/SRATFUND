import pandas as pd
import pytest

from frstrat import etalement


def _df(rows):
    return pd.DataFrame(rows, columns=["source", "annee", "montant_eur", "date_octroi", "date_debut", "date_fin"]).assign(
        date_octroi=lambda d: pd.to_datetime(d["date_octroi"]), date_debut=lambda d: pd.to_datetime(d["date_debut"]),
        date_fin=lambda d: pd.to_datetime(d["date_fin"]))


def test_repartition_au_prorata_et_total_conserve():
    a = _df([("cordis_fr", 2022, 1000.0, "2022-01-01", "2022-01-01", "2023-12-31")])
    out = etalement.etaler(a, ["cordis_fr"])
    par_an = out.groupby("annee")["montant_eur"].sum()
    assert par_an[2022] == pytest.approx(1000 * 365 / 730)
    assert par_an[2023] == pytest.approx(1000 * 365 / 730)
    assert out["montant_eur"].sum() == pytest.approx(1000.0)
    assert out["etalee"].all()


def test_jamais_avant_la_signature():
    # début du projet antérieur à la signature : rien n'est placé avant 2023 (pas de fuite dans le backtest)
    a = _df([("cordis_fr", 2023, 900.0, "2023-01-01", "2021-01-01", "2025-12-31")])
    out = etalement.etaler(a, ["cordis_fr"])
    assert out["annee"].min() == 2023
    assert out["montant_eur"].sum() == pytest.approx(900.0)


def test_sans_periode_ou_autre_source_inchange():
    a = _df([("cordis_fr", 2022, 100.0, "2022-03-01", None, None),
             ("ademe", 2022, 50.0, "2022-03-01", "2022-01-01", "2024-12-31")])
    out = etalement.etaler(a, ["cordis_fr"])
    assert len(out) == 2
    assert not out["etalee"].any()
    assert out.groupby("source")["montant_eur"].sum().to_dict() == {"ademe": 50.0, "cordis_fr": 100.0}


def test_total_par_source_conserve_sur_plusieurs_lignes():
    a = _df([("cordis_fr", 2020, 300.0, "2020-06-01", "2020-07-01", "2023-06-30"),
             ("cordis_h2020", 2018, 120.0, "2018-01-15", "2018-02-01", "2019-01-31"),
             ("fts_fr", 2021, 10.0, None, None, None)])
    out = etalement.etaler(a, ["cordis_fr", "cordis_h2020"])
    assert out.groupby("source")["montant_eur"].sum().to_dict() == pytest.approx(
        {"cordis_fr": 300.0, "cordis_h2020": 120.0, "fts_fr": 10.0})


def test_bilan():
    a = _df([("cordis_fr", 2022, 100.0, "2022-01-01", "2022-01-01", "2023-01-01"),
             ("cordis_fr", 2022, 300.0, "2022-01-01", None, None)])
    b = etalement.bilan(a, ["cordis_fr"])
    assert b["cordis_fr"]["lignes_etalees"] == 1
    assert b["cordis_fr"]["part_montant_etale"] == pytest.approx(0.25)
