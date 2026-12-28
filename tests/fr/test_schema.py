"""Tests du schéma canonique frstrat (sans réseau, données factices)."""
import pandas as pd
import pytest
import yaml

from frstrat import config
from frstrat.schema import (AIDES_COLUMNS, BUDGET_COLUMNS, CONTEXTE_COLUMNS,
                            ENTREPRISES_COLUMNS, SchemaError, validate)


def aide(**kw):
    base = dict(aide_id="a1", source="ademe", annee=2024, montant_eur=1000.0,
                source_url="https://x", source_sha256="ab")
    base.update(kw)
    return base


def df(*rows):
    return pd.DataFrame(list(rows))


def test_validate_fills_optional():
    out = validate(df(aide()), AIDES_COLUMNS, "aides")
    assert list(out.columns) == list(AIDES_COLUMNS)
    assert out["siren"].isna().all() and out["beneficiaire_type"].isna().all()
    assert "dispositif_source" in out.columns


def test_validate_rejects_missing_required():
    d = df(aide()).drop(columns="montant_eur")
    with pytest.raises(SchemaError, match="montant_eur"):
        validate(d, AIDES_COLUMNS, "aides")


def test_validate_rejects_negative_amount():
    with pytest.raises(SchemaError, match="montant_eur"):
        validate(df(aide(montant_eur=-1.0)), AIDES_COLUMNS, "aides")


def test_validate_rejects_bad_siren():
    with pytest.raises(SchemaError, match="siren"):
        validate(df(aide(siren="12345")), AIDES_COLUMNS, "aides")
    validate(df(aide(siren="123456789"), aide(aide_id="a2", siren="masque")), AIDES_COLUMNS, "aides")


def test_validate_rejects_duplicate_aide_id():
    with pytest.raises(SchemaError, match="aide_id"):
        validate(df(aide(), aide()), AIDES_COLUMNS, "aides")


def test_validate_rejects_bad_type():
    with pytest.raises(SchemaError, match="annee"):
        validate(df(aide(annee="deux mille")), AIDES_COLUMNS, "aides")


def test_beneficiaire_type_values():
    validate(df(aide(beneficiaire_type="collectivite")), AIDES_COLUMNS, "aides")
    with pytest.raises(SchemaError, match="beneficiaire_type"):
        validate(df(aide(beneficiaire_type="martien")), AIDES_COLUMNS, "aides")


def test_montant_type_and_categorie_values():
    with pytest.raises(SchemaError, match="montant_type"):
        validate(df(aide(montant_type="cadeau")), AIDES_COLUMNS, "aides")
    with pytest.raises(SchemaError, match="categorie"):
        validate(df(aide(categorie="XL")), AIDES_COLUMNS, "aides")


def test_other_tables():
    e = pd.DataFrame([dict(siren="123456789", personne_physique=False)])
    assert list(validate(e, ENTREPRISES_COLUMNS, "entreprises").columns) == list(ENTREPRISES_COLUMNS)
    c = pd.DataFrame([dict(indicateur_id="pib", annee=2024, valeur=1.5)])
    assert list(validate(c, CONTEXTE_COLUMNS, "contexte").columns) == list(CONTEXTE_COLUMNS)
    b = pd.DataFrame([dict(programme="174", annee=2025, etape="PLF")])
    assert list(validate(b, BUDGET_COLUMNS, "budget").columns) == list(BUDGET_COLUMNS)
    with pytest.raises(SchemaError, match="etape"):
        validate(pd.DataFrame([dict(programme="174", annee=2025, etape="XX")]), BUDGET_COLUMNS, "budget")


def test_config_constants_and_settings():
    assert list(config.YEARS) == [2022, 2023, 2024, 2025, 2026]
    assert config.HORIZONS == (2027, 2028, 2029)
    assert str(config.AS_OF_BACKTEST) == "2024-12-31"
    assert config.CONFIG == config.ROOT / "config" / "fr"
    s = config.settings()
    assert s["http"]["user_agent"] == "fr-strat-collecte/0.1 (open data reuse)"
    assert {"sources", "http", "forecast", "targeting", "collecte"} <= set(s)


def test_collecte_section():
    c = config.settings()["collecte"]["sources"]
    assert set(c) == {"ademe", "fonds_vert", "minimis", "cordis_fr", "cordis_h2020", "tam", "eurostat",
                      "insee_climat", "insee_creations", "insee_defaillances", "bodacc", "cdc_laureats",
                      "scdl_subventions", "scdl_hors_schema", "subv_regions", "fts_fr", "aap_eu", "aap_idf", "aap_occitanie", "aap_anr_dgpie", "aap_tee",
                      "budget_plf", "budget_etat", "sirene", "sirene_stock", "annexe_jaune", "occitanie_subventions",
                      "idf_associations", "idf_entreprises", "cdc_subventions", "ademe_programmes_etat", "insee_bdm", "eurostat_long",
                      "inov_laureats", "fonds_ue_regions"}
    assert c["tam"]["enabled"] is False and c["tam"]["depot"] == "data/fr/depot/tam"
    assert all(c[k]["enabled"] for k in c if k != "tam")
    assert c["sirene"]["max_par_semaine"] == 3000
    for k, v in c.items():
        assert v.get("url") or v.get("urls") or v.get("jeux") or k in ("tam",), k


def test_validate_rejects_empty_required_string():
    for bad in ("", "   "):
        with pytest.raises(SchemaError, match="vide"):
            validate(df(aide(aide_id=bad)), AIDES_COLUMNS, "aides")


def test_validate_rejects_infinite_amount():
    for bad in (float("inf"), float("-inf")):
        with pytest.raises(SchemaError):
            validate(df(aide(montant_eur=bad)), AIDES_COLUMNS, "aides")
