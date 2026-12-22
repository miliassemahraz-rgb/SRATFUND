"""Séries économiques longues (HF-97) : INSEE BDM et Eurostat, sans réseau."""
import json

import pandas as pd
import pytest

from frstrat.collecte import lecture
from frstrat.collecte import run as crun
from frstrat.collecte.sources import eurostat_long, insee_bdm
from frstrat.schema import CONTEXTE_LONG_COLUMNS, SchemaError

URL = "https://exemple.test/x"
CFG = {"id": "011794570", "libelle": "Subventions", "delai_publication_jours": 120, "usage_modele": True, "base": "CNT-2020",
       "rupture_base": "base 2020"}


def _xml(idbank="011794570", mult="6", unite="EUROS", titre="Subventions - Série CVS", obs=None):
    obs = obs or [("2026-Q3", "-10609"), ("2025-Q4", "-10983"), ("1989-Q4", "-1"), ("2025-Q3", "-11034")]
    o = "".join(f'<Obs TIME_PERIOD="{t}" OBS_VALUE="{v}" OBS_STATUS="A"/>' for t, v in obs)
    return (f'<?xml version="1.0"?><m:Msg xmlns:m="urn:x"><m:DataSet><Series IDBANK="{idbank}" FREQ="T" TITLE_FR="{titre}" '
            f'LAST_UPDATE="2026-11-27" UNIT_MEASURE="{unite}" UNIT_MULT="{mult}">{o}</Series></m:DataSet></m:Msg>').encode()


def test_insee_bdm_unites_normalisees_en_euros():
    df = insee_bdm.parse(_xml(), CFG, URL)
    assert list(df.columns) == list(CONTEXTE_LONG_COLUMNS)
    assert len(df) == 3 and df["periode"].min() == "2025-Q3"            # 1989 avant `depuis` (1990)
    v = df.set_index("periode")["valeur"]
    assert v["2026-Q3"] == -10609 * 1e6                                  # UNIT_MULT = 6 appliqué : euros
    assert df["unite"].eq("euros courants").all() and df["unite_source"].eq("EUROS").all()
    assert df["multiplicateur_source"].eq(6).all() and df["base"].eq("CNT-2020").all() and df["rupture_base"].notna().all()
    assert df.set_index("periode").loc["2025-Q4", "fin_periode"] == pd.Timestamp("2025-12-31")
    assert df["frequence"].eq("T").all() and df["delai_publication_jours"].eq(120).all() and df["usage_modele"].all()


def test_insee_bdm_serie_arretee_exclue_des_modeles():
    df = insee_bdm.parse(_xml(titre="Enquête - Série arrêtée"), CFG, URL)
    assert df["serie_arretee"].all() and not df["usage_modele"].any()


def test_insee_bdm_mensuel_annuel_et_indice():
    m = insee_bdm.parse(_xml(unite="SO", mult="0", obs=[("2026-12", "95.1"), ("1990-01", "100.2")]), CFG, URL)
    assert m["unite"].iloc[0].startswith("sans unité") and m["valeur"].tolist() == [95.1, 100.2]
    assert m.set_index("periode").loc["1990-01", "fin_periode"] == pd.Timestamp("1990-01-31") and m["frequence"].eq("M").all()
    a = insee_bdm.parse(_xml(obs=[("2024", "5")]), CFG, URL)
    assert a["frequence"].iloc[0] == "A" and a["fin_periode"].iloc[0] == pd.Timestamp("2024-12-31")


def test_insee_bdm_refus():
    with pytest.raises(SchemaError):
        insee_bdm.parse(b"pas du xml", CFG, URL)
    with pytest.raises(SchemaError, match="identifiant"):
        insee_bdm.parse(_xml(idbank="999"), CFG, URL)
    with pytest.raises(SchemaError, match="aucune observation"):
        insee_bdm.parse(_xml(obs=[("1980-Q1", "1")]), CFG, URL)


def _js(unite="MIO_EUR", valeurs=None):
    valeurs = valeurs or {"1989": 1.0, "2023": 69952.0, "2024": 57670.0, "2025": None}
    ts = list(valeurs)
    return {"id": ["freq", "unit", "geo", "time"], "size": [1, 1, 1, len(ts)], "updated": "2026-10-21T23:00:00+0200",
            "dimension": {"unit": {"category": {"index": {unite: 0}, "label": {unite: "Million euro"}}},
                          "time": {"category": {"index": {t: i for i, t in enumerate(ts)}}}},
            "value": {str(i): v for i, v in enumerate(valeurs.values()) if v is not None}}


def test_eurostat_long_euros_et_depuis():
    cfg = {"jeu": "gov_10a_exp", "id": "D3_TOTAL", "libelle": "Subventions", "delai_publication_jours": 366, "usage_modele": True}
    df = eurostat_long.parse(_js(), cfg, URL)
    assert df["periode"].tolist() == ["2023", "2024"]                    # 1989 antérieure à `depuis`, 2025 sans valeur
    assert df["valeur"].tolist() == [69952.0e6, 57670.0e6] and df["unite"].eq("euros courants").all()
    assert df["unite_source"].eq("MIO_EUR").all() and df["serie_id"].iloc[0] == "eurostat.gov_10a_exp.D3_TOTAL"
    with pytest.raises(SchemaError):
        eurostat_long.parse({**_js(), "size": [1, 2, 1, 4]}, cfg, URL)


def test_table_branchee_a_la_collecte():
    for n in ("insee_bdm", "eurostat_long"):
        assert crun.TABLE_OF[n] == "contexte_long" and n in crun.ORDRE and n in crun.default_collectors()
    assert "contexte_long" in lecture.TABLES and crun.COLUMNS["contexte_long"] is CONTEXTE_LONG_COLUMNS
