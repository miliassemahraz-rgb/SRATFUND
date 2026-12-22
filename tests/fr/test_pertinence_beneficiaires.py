"""Chantier HF-96 : la part d'entreprises tient compte du nombre de bénéficiaires, la catégorie juridique Sirene fait foi."""
import pandas as pd
import pytest

from frstrat import pertinence
from frstrat.collecte import masque

REG = {"seuil_part_entreprises": 0.2, "couverture_min": 0.3, "min_beneficiaires": 3, "exclusions": [], "inclusions_forcees": [],
       "controle_part_beneficiaires": True}


def _aides(rows):
    """(dispositif_id, montant, type, siren) ; siren « masque » pour une ligne masquée."""
    d = pd.DataFrame(rows, columns=["dispositif_id", "montant_eur", "beneficiaire_type", "siren"])
    d["annee"] = 2024
    d["siren_statut"] = ["masque_non_verifie" if s == "masque" else "verifie" for s in d["siren"]]
    d["naf"] = None
    return d


def test_une_seule_entreprise_parmi_beaucoup_de_collectivites_n_est_pas_une_cible():
    # une SAS reçoit 40 % des montants, mais elle est 1 bénéficiaire sur 11 : guichet de collectivités
    rows = [("d", 400.0, "entreprise", "100000001")] + [("d", 60.0, "collectivite", f"20000000{i}") for i in range(10)]
    m = pertinence.mesurer(_aides(rows), [2024]).iloc[0]
    assert m["part_entreprises"] == pytest.approx(0.4)
    assert m["part_beneficiaires_entreprises"] == pytest.approx(1 / 11)
    s = pertinence.statuts(pertinence.mesurer(_aides(rows), [2024]), REG).iloc[0]
    assert s["statut"] == "hors cible" and "bénéficiaires" in s["motif"]


def test_une_ligne_masquee_de_type_inconnu_n_est_pas_comptee_entreprise():
    rows = [("d", 100.0, "entreprise", "100000001"), ("d", 100.0, "entreprise", "100000002"), ("d", 100.0, "entreprise", "100000003"),
            ("d", 900.0, None, "masque")]
    m = pertinence.mesurer(_aides(rows), [2024]).iloc[0]
    assert m["part_beneficiaires_entreprises"] == pytest.approx(1.0)       # le type inconnu sort du calcul, il n'est ni entreprise ni autre
    assert m["couverture_type"] == pytest.approx(0.25)
    assert pertinence.statuts(pd.DataFrame([m]), REG).iloc[0]["statut"] == "inconnue"


def test_guichet_d_entreprises_reste_cible():
    rows = [("d", 100.0, "entreprise", f"10000000{i}") for i in range(5)] + [("d", 20.0, "collectivite", "200000001")]
    s = pertinence.statuts(pertinence.mesurer(_aides(rows), [2024]), REG).iloc[0]
    assert s["statut"] == "cible"


def test_controle_inactif_sans_reglage():
    rows = [("d", 400.0, "entreprise", "100000001")] + [("d", 60.0, "collectivite", f"20000000{i}") for i in range(10)]
    reg = {k: v for k, v in REG.items() if k != "controle_part_beneficiaires"}
    assert pertinence.statuts(pertinence.mesurer(_aides(rows), [2024]), reg).iloc[0]["statut"] == "cible"


def test_type_pour_categories_juridiques():
    assert masque.type_from_nature("7210") == "collectivite"
    assert masque.type_from_nature("4140") == "public"        # droit public soumis au droit commercial (office public de l'habitat)
    assert masque.type_from_nature("9220") == "association"
    assert masque.type_from_nature("5710") == "entreprise"
    assert masque.type_from_nature("1000") == "personne_physique"


def test_categorie_juridique_publique_ou_associative_l_emporte_sur_le_type_declare():
    ent = pd.DataFrame({"siren": ["111111111", "222222222", "333333333"], "nature_juridique": ["7210", "9220", "5710"],
                        "naf": ["84.11Z", "94.99Z", "62.01Z"], "section_naf": ["O", "S", "J"], "tranche_effectif": [None] * 3,
                        "categorie": ["PME"] * 3, "region_code": ["52"] * 3, "date_creation": pd.NaT, "personne_physique": [False] * 3})
    aides = pd.DataFrame({"aide_id": ["a", "b", "c"], "source": "s", "annee": 2024, "montant_eur": 1.0, "source_url": "u",
                          "source_sha256": "x", "siren": ["111111111", "222222222", "333333333"],
                          "beneficiaire_type": ["entreprise", "entreprise", "association"]})
    out, _ = masque.apply(aides, ent)
    # commune et association : la catégorie juridique corrige le type déclaré ; société commerciale : le type déclaré est conservé
    assert out["beneficiaire_type"].tolist() == ["collectivite", "association", "association"]
