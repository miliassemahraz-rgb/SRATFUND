"""Tests du référentiel des dispositifs (règles de rattachement, chargement, rapport de revue)."""
import re

import pandas as pd
import pytest
import yaml

from frstrat import dispositifs


def _aides(rows):
    d = pd.DataFrame(rows)
    d["aide_id"] = [f"x:{i}" for i in range(len(d))]
    return d


REFS = [
    {"id": "chaleur_reseaux", "nom": "Réseaux de chaleur", "famille": "energie", "operateur": "ADEME",
     "programmes_lfi": [], "debut": None, "fin": None,
     "regles": [{"source": "ademe", "champ": "dispositif_source", "motif": "r[ée]seaux? de chaleur"}]},
    {"id": "chaleur_general", "nom": "Chaleur", "famille": "energie", "operateur": "ADEME",
     "programmes_lfi": [], "debut": None, "fin": None,
     "regles": [{"source": "ademe", "champ": "dispositif_source", "motif": "chaleur"}]},
    {"id": "cir", "nom": "CIR", "famille": "recherche", "operateur": "DGFiP", "programmes_lfi": ["172"],
     "debut": None, "fin": None, "regles": []},
]


def test_assign_first_matching_rule():
    a = _aides({"source": ["ademe", "ademe", "ademe"],
                "dispositif_source": ["Réseaux de CHALEUR ou de froid", "Fonds Chaleur biomasse", pd.NA]})
    out = dispositifs.assign(a, REFS)
    # première règle qui correspond (insensible à la casse), pas la plus large
    assert out["dispositif_id"].tolist() == ["chaleur_reseaux", "chaleur_general", "autre:ademe"]
    assert "dispositif_id" not in a.columns or a["dispositif_id"].isna().all()   # entrée non modifiée


def test_assign_fallback_autre():
    a = _aides({"source": ["fonds_vert", "ademe"], "dispositif_source": ["Chaleur", "Chaleur"]})
    out = dispositifs.assign(a, REFS)     # la règle ne vise que la source ademe
    assert out["dispositif_id"].tolist() == ["autre:fonds_vert", "chaleur_general"]


def test_assign_champ_instrument():
    refs = [{"id": "p", "nom": "Prêts", "famille": "autre", "operateur": "x", "programmes_lfi": [],
             "debut": None, "fin": None, "regles": [{"source": "minimis", "champ": "instrument", "motif": "^pr[êe]t"}]}]
    a = _aides({"source": ["minimis", "minimis"], "instrument": ["Prêt à taux réduit", "Subvention"],
                "dispositif_source": ["Minimis", "Minimis"]})
    assert dispositifs.assign(a, refs)["dispositif_id"].tolist() == ["p", "autre:minimis"]


def test_load_rejects_unknown_famille(tmp_path):
    p = tmp_path / "d.yaml"
    p.write_text(yaml.safe_dump([{"id": "a", "nom": "A", "famille": "magie", "operateur": "x",
                                  "programmes_lfi": [], "regles": [], "debut": None, "fin": None}]),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="famille"):
        dispositifs.load(p)


def test_load_rejects_bad_regex_and_duplicate(tmp_path):
    base = {"nom": "A", "famille": "autre", "operateur": "x", "programmes_lfi": [], "debut": None, "fin": None}
    p = tmp_path / "d.yaml"
    p.write_text(yaml.safe_dump([{**base, "id": "a", "regles": [{"source": "s", "champ": "c", "motif": "("}]}]),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="expression"):
        dispositifs.load(p)
    p.write_text(yaml.safe_dump([{**base, "id": "a", "regles": []}, {**base, "id": "a", "regles": []}]),
                 encoding="utf-8")
    with pytest.raises(ValueError, match="doublon"):
        dispositifs.load(p)


def test_yaml_ids_unique_and_regex_valid():
    refs = dispositifs.load()
    ids = [r["id"] for r in refs]
    assert len(ids) == len(set(ids)) and len(ids) > 50
    for r in refs:
        assert r["famille"] in dispositifs.FAMILLES
        assert re.fullmatch(r"[a-z0-9_]+", r["id"]) and not r["id"].startswith("autre")
        for g in r["regles"]:
            re.compile(g["motif"], re.IGNORECASE)
    assert {"cir", "cii", "i_nov"} <= set(ids)


def test_yaml_rattache_les_libelles_connus():
    refs = dispositifs.load()
    a = _aides({"source": ["ademe", "fonds_vert", "minimis", "cordis_fr", "fts_fr", "scdl_subventions"],
                "dispositif_source": ["Contrat Chaleur Renouvelable", "Renaturation des villes et des villages",
                                      "Minimis_SIEG", "HORIZON-EIC-ACC-BF", "Erasmus+",
                                      "DEPARTEMENT DU MORBIHAN"]})
    out = dispositifs.assign(a, refs)
    assert not out["dispositif_id"].str.startswith("autre:").any()


def test_unassigned_report_top_par_montant():
    a = _aides({"source": ["ademe"] * 3 + ["fts_fr"], "dispositif_source": ["Z", "Z", "Y", pd.NA],
                "instrument": ["s", "s", "s", "Prêt"], "montant_eur": [1.0, 2.0, 10.0, 5.0],
                "dispositif_id": ["autre:ademe"] * 3 + ["autre:fts_fr"]})
    r = dispositifs.unassigned_report(a)
    assert r.iloc[0]["libelle"] == "Y" and r.iloc[0]["montant_eur"] == 10.0
    assert r.loc[r["libelle"] == "Z", "n_aides"].iloc[0] == 2
    assert len(r) == 3 and len(dispositifs.unassigned_report(a, top=2)) == 2


def test_revue_sans_siren():
    refs = dispositifs.load()
    a = _aides({"source": ["ademe", "ademe", "fts_fr"],
                "dispositif_source": ["Contrat Chaleur Renouvelable", "Projet 383474814 inconnu", "Erasmus+"],
                "instrument": ["s", "s", "s"], "annee": [2024, 2025, 2024], "montant_eur": [100.0, 50.0, 10.0],
                "siren": ["383474814", "552100554", "masque"], "nom_beneficiaire": ["AIRBUS", "Dupont", "X"],
                "objectif": ["secret", "secret", "secret"]})
    txt = dispositifs.rapport(a, refs, version="2026-S51")
    assert not re.search(r"\b\d{9}\b", txt)
    for interdit in ("AIRBUS", "Dupont", "secret", "552100554"):
        assert interdit not in txt
    assert "Taux de rattachement" in txt and "Limites" in txt
