"""Sirene incrémental et masquage des personnes physiques (sans réseau ; fetch simulé)."""
import json
from datetime import date, timedelta

import pandas as pd

from eustrat.runlog import Run
from frstrat.collecte import masque
from frstrat.collecte.sources import sirene
from frstrat.schema import AIDES_COLUMNS, ENTREPRISES_COLUMNS, validate

AIRBUS = {"siren": "383474814", "nom_complet": "AIRBUS", "nature_juridique": "5710",
          "activite_principale": "70.10Z", "section_activite_principale": "M",
          "tranche_effectif_salarie": "53", "categorie_entreprise": "GE", "date_creation": "1970-12-17",
          "siege": {"region": "76", "code_postal": "31700"}}
TODAY = date(2026, 12, 14)


def fake_fetch(responses, calls):
    def f(siren):
        calls.append(siren)
        return {"results": responses.get(siren, [])}
    return f


def test_parse_result_fields():
    r = sirene.parse_result(AIRBUS)
    assert r["siren"] == "383474814" and r["naf"] == "70.10Z" and r["section_naf"] == "M"
    assert r["categorie"] == "GE" and r["region_code"] == "76" and r["personne_physique"] is False
    assert r["nature_juridique"] == "5710" and r["tranche_effectif"] == "53"
    assert r["date_creation"] == "1970-12-17"
    pp = sirene.parse_result({**AIRBUS, "nature_juridique": "1000"})
    assert pp["personne_physique"] is True


def write_cache(d, siren, days_old, **extra):
    row = sirene.parse_result({**AIRBUS, "siren": siren})
    (d / f"{siren}.json").write_text(json.dumps({"fetched": (TODAY - timedelta(days=days_old)).isoformat(),
                                                 "row": row}), encoding="utf-8")


def test_update_respects_cache_and_cap(tmp_path):
    write_cache(tmp_path, "111111111", 10)
    write_cache(tmp_path, "222222222", 100)     # périmé : redemandé
    calls = []
    resp = {s: [{**AIRBUS, "siren": s}] for s in ("222222222", "333333333", "444444444", "555555555")}
    run = Run("t")
    df = sirene.update(run, {"111111111", "222222222", "333333333", "444444444", "555555555"}, tmp_path,
                       max_new=2, today=TODAY, fetch=fake_fetch(resp, calls))
    assert len(calls) == 2 and "111111111" not in calls
    assert run.record["counts"]["sirene_restants"] == 2
    assert list(df.columns) == list(ENTREPRISES_COLUMNS) and "111111111" in set(df["siren"])
    validate(df, ENTREPRISES_COLUMNS, "entreprises")
    # relance : les 2 déjà demandés ne le sont plus
    calls2 = []
    sirene.update(Run("t"), {"111111111", "333333333", "444444444"}, tmp_path, max_new=5, today=TODAY,
                  fetch=fake_fetch(resp, calls2))
    assert calls2 == []


def test_unknown_siren_cached_as_na(tmp_path):
    calls = []
    df = sirene.update(Run("t"), {"999999999"}, tmp_path, 5, TODAY,
                       fetch=fake_fetch({"999999999": [{**AIRBUS, "siren": "000000001"}]}, calls))
    assert df["siren"].tolist() == ["999999999"] and df["naf"].isna().all()
    sirene.update(Run("t"), {"999999999"}, tmp_path, 5, TODAY, fetch=fake_fetch({}, calls))
    assert calls == ["999999999"]       # pas redemandé


def test_published_tables_masked():
    ent = pd.DataFrame([
        sirene.parse_result(AIRBUS),
        sirene.parse_result({**AIRBUS, "siren": "123456789", "nature_juridique": "1000", "nom_complet": "X"}),
        sirene.parse_result({**AIRBUS, "siren": "200000000", "nature_juridique": "7210",
                             "categorie_entreprise": None, "activite_principale": None}),
    ])
    ent["date_creation"] = pd.to_datetime(ent["date_creation"])
    aides = pd.DataFrame({
        "aide_id": ["a:1", "a:2", "a:3", "a:4"], "source": "a", "annee": 2024, "montant_eur": 1.0,
        "source_url": "u", "source_sha256": "s",
        "siren": ["383474814", "123456789", "999999999", "200000000"],
        "beneficiaire_type": [pd.NA, pd.NA, "personne_physique", pd.NA],
        "objectif": ["projet", "M. Dupont Jean", "Mme Martin", "x"],
        "dispositif_source": ["d", "Aide à Jean Dupont", "d3", "d4"],
        "nom_beneficiaire": ["AIRBUS", "Jean Dupont", "Martin", "Commune"],
    })
    aides = validate(aides, AIDES_COLUMNS, "aides").assign(
        nom_beneficiaire=aides["nom_beneficiaire"].astype("string"))
    out, ent_pub = masque.apply(aides, ent)
    assert out["siren"].tolist() == ["383474814", "masque", "masque", "200000000"]
    assert out["beneficiaire_type"].tolist() == ["entreprise", "personne_physique", "personne_physique",
                                                 "collectivite"]
    m = out["siren"] == "masque"
    assert out.loc[m, ["objectif", "nom_beneficiaire"]].isna().all().all()
    assert out["dispositif_source"].tolist() == ["d", "Aide à Jean Dupont", "d3", "d4"]   # conservé
    assert out.loc[~m, "objectif"].notna().all()
    assert out.loc[0, ["naf", "categorie", "region_code"]].tolist() == ["70.10Z", "GE", "76"]
    assert "123456789" not in set(ent_pub["siren"]) and len(ent_pub) == 2
    assert not ent_pub["personne_physique"].any()
    validate(out[list(AIDES_COLUMNS)], AIDES_COLUMNS, "aides")


def test_masque_garde_dispositif_source():
    """Le dispositif (nom de programme) survit au masquage ; l'objectif (texte libre) est vidé."""
    aides = _aides({"siren": ["555555555"], "objectif": ["projet de M. X"],
                    "dispositif_source": ["Fonds Chaleur"], "nom_attribuant": ["Région Y"]})
    out, _ = masque.apply(aides, _ent(AIRBUS))
    assert out.loc[0, "siren"] == "masque"
    assert out.loc[0, "dispositif_source"] == "Fonds Chaleur"
    assert pd.isna(out.loc[0, "objectif"]) and pd.isna(out.loc[0, "nom_attribuant"])


def test_existing_values_not_overwritten():
    ent = pd.DataFrame([sirene.parse_result(AIRBUS)])
    aides = validate(pd.DataFrame({"aide_id": ["a:1"], "source": "a", "annee": 2024, "montant_eur": 1.0,
                                   "source_url": "u", "source_sha256": "s", "siren": ["383474814"],
                                   "naf": ["01.11Z"], "beneficiaire_type": ["association"]}),
                     AIDES_COLUMNS, "aides")
    out, _ = masque.apply(aides, ent)
    assert out.loc[0, "naf"] == "01.11Z" and out.loc[0, "beneficiaire_type"] == "association"
    assert out.loc[0, "categorie"] == "GE"


def _aides(rows):
    d = pd.DataFrame(rows)
    base = {"source": "a", "annee": 2024, "montant_eur": 1.0, "source_url": "u", "source_sha256": "s"}
    for k, v in base.items():
        d[k] = v
    d["aide_id"] = [f"a:{i}" for i in range(len(d))]
    return d


def _ent(*items):
    e = pd.DataFrame([sirene.parse_result(x) for x in items])
    e["date_creation"] = pd.to_datetime(e["date_creation"])
    return e


def test_failsafe_masking_statuses():
    ent = _ent(AIRBUS,
               {**AIRBUS, "siren": "100000001", "nature_juridique": None},       # nature inconnue
               {**AIRBUS, "siren": "100000002", "nature_juridique": "5499"},     # Sirene : société...
               {**AIRBUS, "siren": "100000003", "nature_juridique": "1000"})     # Sirene : personne physique
    ent.loc[ent["siren"] == "100000001", "personne_physique"] = pd.NA
    aides = _aides({
        "siren": ["383474814", "555555555", "100000001", "100000002", "100000003", "100000009"],
        "beneficiaire_type": [pd.NA, pd.NA, pd.NA, "personne_physique", pd.NA, pd.NA],
        "objectif": ["o"] * 6, "dispositif_source": ["d"] * 6})
    out, pub = masque.apply(aides, ent)
    assert out["siren_statut"].tolist() == ["verifie", "masque_non_verifie", "masque_non_verifie",
                                            "masque_personne_physique", "masque_personne_physique",
                                            "masque_non_verifie"]
    assert out["siren"].tolist() == ["383474814"] + ["masque"] * 5
    assert out.loc[1:, "objectif"].isna().all()
    assert (out["dispositif_source"] == "d").all()
    assert out.loc[0, "objectif"] == "o" and out.loc[0, "beneficiaire_type"] == "entreprise"
    assert pd.isna(out.loc[2, "beneficiaire_type"])            # nature inconnue : type reste NA
    # publiées : seulement les entités vérifiées non masquées (100000002 est marquée pp par la source)
    assert set(pub["siren"]) == {"383474814"}
    validate(out, AIDES_COLUMNS, "aides")


def test_fill_robust_to_dtypes():
    ent = _ent(AIRBUS)
    aides = _aides({"siren": ["383474814"], "naf": [1.0], "region_code": [pd.NA]})
    aides["siren"] = aides["siren"].astype(object)
    aides["region_code"] = aides["region_code"].astype(object)
    out, _ = masque.apply(aides, ent)
    assert out.loc[0, "region_code"] == "76" and out["region_code"].dtype == "string"


def test_update_prefers_never_seen_over_stale(tmp_path):
    write_cache(tmp_path, "111111111", 200)
    calls = []
    sirene.update(Run("t"), {"111111111", "222222222"}, tmp_path, max_new=1, today=TODAY,
                  fetch=fake_fetch({}, calls))
    assert calls == ["222222222"]
