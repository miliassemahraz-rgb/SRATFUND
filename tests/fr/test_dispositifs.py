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


# --- Horizon 2020 : dispositifs distincts, correspondance proposée jamais appliquée sans approbation (HF-91) -----
def _h2020(formes):
    return _aides({"source": ["cordis_h2020"] * len(formes), "dispositif_source": formes,
                   "dispositif_libelle": [pd.NA] * len(formes)})


def test_h2020_dispositif_distinct_par_forme_de_financement():
    out = dispositifs.assign(_h2020(["RIA", "SME-2", "MSCA-ITN-ETN"]), REFS, correspondance_h2020=[])
    assert out["dispositif_id"].tolist() == ["h2020:ria", "h2020:sme-2", "h2020:msca-itn-etn"]
    refs = dispositifs.etendre(REFS, out, correspondance_h2020=[])
    h = {r["id"]: r for r in refs if r["id"].startswith("h2020:")}
    assert set(h) == {"h2020:ria", "h2020:sme-2", "h2020:msca-itn-etn"}
    assert h["h2020:sme-2"]["nom"].startswith("Horizon 2020") and h["h2020:ria"]["operateur"].startswith("Commission")


def test_h2020_correspondance_proposee_ne_fusionne_pas():
    corr = [{"h2020": "RIA", "cible": "horizon_ria", "statut": "proposee", "justification": "x", "famille": "recherche"}]
    out = dispositifs.assign(_h2020(["RIA"]), REFS, correspondance_h2020=corr)
    assert out["dispositif_id"].tolist() == ["h2020:ria"]


def test_h2020_correspondance_approuvee_rattache():
    corr = [{"h2020": "RIA", "cible": "horizon_ria", "statut": "approuvee", "justification": "x", "famille": "recherche"}]
    out = dispositifs.assign(_h2020(["RIA", "IA"]), REFS, correspondance_h2020=corr)
    assert out["dispositif_id"].tolist() == ["horizon_ria", "h2020:ia"]


APPROUVEES_H2020 = {"RIA", "IA", "IA-LS", "CSA", "CSA-LSP", "SME-2", "SME-2b", "SME-1", "MSCA-ITN", "MSCA-ITN-ETN",
                    "MSCA-ITN-EID", "MSCA-IF", "MSCA-IF-EF-SE", "MSCA-RISE", "ERC-ADG", "ERC-SyG", "ERC-POC", "ERC-POC-LS", "PCP"}


def test_table_correspondance_h2020_valide_et_statuts_approuves():
    tab = dispositifs.charger_correspondance_h2020()
    assert tab, "table vide"
    ids = {r["id"] for r in dispositifs.load()}
    for e in tab:
        assert str(e["justification"]).strip() and e["correspondance"] in ("claire", "partielle", "aucune")
        assert e["famille"] in dispositifs.FAMILLES
        if e["cible"]:
            assert e["cible"] in ids, e                      # la cible existe dans le référentiel
        else:
            assert e["correspondance"] == "aucune"
    # décision du 28/12/2026 : les « claires » et SME-1 approuvées, les « partielle » proposées
    approuvees = {e["h2020"] for e in tab if e["statut"] == "approuvee"}
    proposees = {e["h2020"] for e in tab if e["statut"] == "proposee"}
    assert approuvees == {e["h2020"] for e in tab if e["correspondance"] == "claire"} | {"SME-1"}
    assert len(approuvees) == 19 and len(proposees) == 19 and len(tab) == 38
    assert all(e["correspondance"] == "partielle" for e in tab if e["h2020"] in proposees)
    sme1 = next(e for e in tab if e["h2020"] == "SME-1")
    assert sme1["correspondance"] == "aucune" and sme1["cible"] is None
    assert any(e["h2020"] == "SME-2" and e["cible"] == "horizon_eic_accelerator" for e in tab)


def test_h2020_table_reelle_rattache_les_seules_lignes_approuvees():
    out = dispositifs.assign(_h2020(["RIA", "SESAR-RIA", "SME-1"]), REFS)     # table de config/fr, données simulées
    assert out["dispositif_id"].tolist() == ["horizon_ria", "h2020:sesar-ria", "h2020:sme-1"]


# --- Annexe jaune : un dispositif par programme budgétaire (LOLF), HF-96 ----------------------------------------
def _annexe(progs):
    return _aides({"source": ["annexe_jaune"] * len(progs), "dispositif_source": ["Annexe jaune associations"] * len(progs),
                   "dispositif_libelle": progs})


def test_annexe_jaune_decoupee_par_programme_a_partir_du_minimum(monkeypatch):
    monkeypatch.setattr(dispositifs, "_min_annexe", lambda: 2)
    out = dispositifs.assign(_annexe(["Programme 163", "Programme 163", "Programme 177", "Programme 163", "Programme inconnu",
                                      "Programme 177", "Programme inconnu"]), REFS)
    assert out["dispositif_id"].tolist() == ["annexe:programme-163", "annexe:programme-163", "annexe:programme-177",
                                             "annexe:programme-163", "annexe:programme-inconnu", "annexe:programme-177",
                                             "annexe:programme-inconnu"]


def test_annexe_jaune_programme_rare_reste_dans_le_reste(monkeypatch):
    monkeypatch.setattr(dispositifs, "_min_annexe", lambda: 3)
    out = dispositifs.assign(_annexe(["Programme 163"] * 3 + ["Programme 110"]), REFS)
    assert out["dispositif_id"].tolist() == ["annexe:programme-163"] * 3 + ["autre:annexe_jaune"]


def test_annexe_jaune_entree_du_referentiel(monkeypatch):
    monkeypatch.setattr(dispositifs, "_min_annexe", lambda: 1)
    out = dispositifs.assign(_annexe(["Programme 163"]), REFS)
    r = {x["id"]: x for x in dispositifs.etendre(REFS, out)}["annexe:programme-163"]
    assert r["nom"].startswith("Annexe jaune") and "163" in r["nom"] and r["famille"] == "autre" and r["operateur"].startswith("État")
