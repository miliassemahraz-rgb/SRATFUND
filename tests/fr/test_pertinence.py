"""Pertinence « entreprises » : part des montants versés à des entreprises, couverture du type, statut, AAP."""
import pandas as pd
import pytest

from frstrat import pertinence

REG = {"seuil_part_entreprises": 0.2, "couverture_min": 0.3, "exclusions": [], "inclusions_forcees": []}


def _aides(rows):
    """(dispositif_id, annee, montant, beneficiaire_type, siren_statut, naf)"""
    d = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant_eur", "beneficiaire_type", "siren_statut", "naf"])
    d["siren"] = [f"{100000000 + i}" if s == "verifie" else "masque" for i, s in enumerate(d["siren_statut"])]
    return d


def _mes(rows, annees=range(2021, 2026)):
    return pertinence.mesurer(_aides(rows), annees).set_index("dispositif_id")


def test_part_et_couverture():
    m = _mes([("d", 2024, 100.0, "entreprise", "verifie", "62.01Z"),
              ("d", 2024, 100.0, "collectivite", "verifie", "84.11Z"),
              ("d", 2024, 200.0, None, "masque_non_verifie", None)])
    assert m.loc["d", "part_entreprises"] == pytest.approx(0.5)
    assert m.loc["d", "couverture_type"] == pytest.approx(0.5)
    assert m.loc["d", "n_beneficiaires_connus"] == 2


def test_entrepreneur_individuel_compte_mais_pas_le_particulier():
    # personne physique masquée AVEC activité Sirene (NAF) = entrepreneur individuel ; sans NAF = particulier déclaré
    m = _mes([("d", 2024, 100.0, "personne_physique", "masque_personne_physique", "01.11Z"),
              ("d", 2024, 100.0, "personne_physique", "masque_personne_physique", None)])
    assert m.loc["d", "part_entreprises"] == pytest.approx(0.5)
    assert m.loc["d", "couverture_type"] == pytest.approx(1.0)


def test_fenetre_des_annees():
    m = _mes([("d", 2019, 1000.0, "collectivite", "verifie", None), ("d", 2024, 10.0, "entreprise", "verifie", "62.01Z")])
    assert m.loc["d", "part_entreprises"] == pytest.approx(1.0)


def test_montants_invalides_et_total_nul():
    m = _mes([("d", 2024, float("nan"), "entreprise", "verifie", "62"), ("e", 2024, -50.0, "entreprise", "verifie", "62")])
    assert pd.isna(m.loc["d", "couverture_type"]) and pd.isna(m.loc["e", "part_entreprises"])


def test_types_dominants_sans_donnee_individuelle():
    m = _mes([("d", 2024, 300.0, "collectivite", "verifie", None), ("d", 2024, 100.0, "association", "verifie", None)])
    t = m.loc["d", "types_dominants"]
    assert t.startswith("collectivité 75 %") and "association 25 %" in t


@pytest.mark.parametrize("part,couv,attendu", [(0.5, 0.9, "cible"), (0.1, 0.9, "hors cible"), (0.2, 0.3, "cible"),
                                               (0.0, 0.1, "inconnue"), (float("nan"), float("nan"), "inconnue")])
def test_statuts(part, couv, attendu):
    m = pd.DataFrame({"dispositif_id": ["d"], "part_entreprises": [part], "couverture_type": [couv],
                      "n_beneficiaires_connus": [3], "types_dominants": [""]})
    assert pertinence.statuts(m, REG).iloc[0]["statut"] == attendu


def test_exclusions_et_inclusions_exigent_une_justification():
    m = pd.DataFrame({"dispositif_id": ["a", "b"], "part_entreprises": [0.9, 0.0], "couverture_type": [0.1, 0.9],
                      "n_beneficiaires_connus": [1, 1], "types_dominants": ["", ""]})
    reg = {**REG, "exclusions": [{"dispositif_id": "a", "justification": "bénéficiaires observés : États"}],
           "inclusions_forcees": [{"dispositif_id": "b", "justification": "clients du cabinet"}]}
    s = pertinence.statuts(m, reg).set_index("dispositif_id")
    assert s.loc["a", "statut"] == "hors cible" and "États" in s.loc["a", "motif"]
    assert s.loc["b", "statut"] == "cible" and "clients" in s.loc["b", "motif"]
    for cle in ("exclusions", "inclusions_forcees"):
        with pytest.raises(ValueError):
            pertinence.verifier_reglages({**REG, cle: [{"dispositif_id": "a", "justification": " "}]})
        with pytest.raises(ValueError):
            pertinence.verifier_reglages({**REG, cle: [{"dispositif_id": "a"}]})


def test_reglages_de_mcda_yaml_proposes():
    r = pertinence.charger_reglages()
    assert r["seuil_part_entreprises"] == 0.2 and r["couverture_min"] == 0.3
    assert r["statut"].lower().startswith("propos")
    pertinence.verifier_reglages(r)


@pytest.mark.parametrize("texte,attendu", [
    ("Professionnel - PME < 250,Professionnel - TPE < 10", "cible"),
    ("professionnels", "cible"),
    ("Association - Régie par la loi de 1901", "hors cible"),
    ("Collectivité ou institution - Communes de 10 000 à 20 000 hab,Association - ONG", "hors cible"),
    ("Établissement d'enseignement secondaire,Particulier - Lycéen", "hors cible"),
    ("Professionnel - Chercheur,Établissement de recherche et laboratoire", "hors cible"),
    ("Association - ONG,Professionnel - ETI 5000", "cible"),
    ("Établissement ou organismes de formation (OF, OPCO, FSS, CFA...)", "inconnue"),
    ("Association - ONG,Public mystérieux", "inconnue"),
    ("", "inconnue"), (None, "inconnue"), (float("nan"), "inconnue")])
def test_statut_aap_catalogue_par_mots_cles(texte, attendu):
    assert pertinence.statut_beneficiaires_cibles(texte)[0] == attendu


def test_statut_des_series_aap():
    series = pd.DataFrame({"serie": ["s1", "s2", "s3", "s4"], "origine": ["deduite", "catalogue", "catalogue", "deduite"],
                           "dispositif_id": ["d1", None, None, "inconnu_de_la_table"]})
    cibles = {"s2": "Association - ONG", "s3": "Professionnel - PME < 250"}
    disp = pd.DataFrame({"dispositif_id": ["d1"], "statut": ["hors cible"], "motif": ["m"]}).set_index("dispositif_id")
    out = pertinence.statuts_series(series, cibles, disp).set_index("serie")
    assert out["statut"].to_dict() == {"s1": "hors cible", "s2": "hors cible", "s3": "cible", "s4": "inconnue"}



# ---------------------------------------------------------------------------------------------------------------
# Contrats d'opérateur (HF-79) : moins de `min_beneficiaires` bénéficiaires distincts sur la fenêtre
REG_OP = {**REG, "min_beneficiaires": 3}


def _aides_siren(rows):
    """(dispositif_id, annee, montant, siren) ; le type est « entreprise », le SIREN est donné tel quel (« masque », NA...)."""
    d = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant_eur", "siren"])
    d["beneficiaire_type"], d["siren_statut"], d["naf"] = "entreprise", "verifie", "62.01Z"
    return d


def test_beneficiaires_distincts_siren_verifies_et_lignes_masquees():
    a = _aides_siren([("d", 2024, 1.0, "111111111"), ("d", 2024, 1.0, "111111111"), ("d", 2024, 1.0, "222222222"),
                      ("d", 2024, 1.0, "masque"), ("d", 2024, 1.0, "masque"),   # masquées : une par une
                      ("e", 2024, 1.0, "111111111"), ("e", 2023, 1.0, "111111111"),
                      ("f", 2019, 1.0, "333333333")])                              # hors fenêtre
    m = pertinence.mesurer(a, range(2021, 2026)).set_index("dispositif_id")
    assert m.loc["d", "n_beneficiaires_distincts"] == 4      # 2 SIREN distincts + 2 lignes masquées
    assert m.loc["e", "n_beneficiaires_distincts"] == 1
    assert "f" not in m.index


def test_beneficiaires_distincts_sans_identifiant_compte_les_lignes():
    a = _aides_siren([("d", 2024, 1.0, None), ("d", 2024, 1.0, None), ("d", 2024, 1.0, None), ("d", 2024, 1.0, None)])
    m = pertinence.mesurer(a, range(2021, 2026)).set_index("dispositif_id")
    assert m.loc["d", "n_beneficiaires_distincts"] == 4      # aucune source d'identifiant : une ligne = un bénéficiaire


def test_contrat_d_operateur_hors_cible():
    a = _aides_siren([("op", 2024, 900.0, "111111111"), ("op", 2025, 900.0, "111111111"), ("op", 2025, 50.0, "222222222"),
                      ("ok", 2024, 10.0, "111111111"), ("ok", 2024, 10.0, "222222222"), ("ok", 2024, 10.0, "333333333"),
                      ("mq", 2024, 10.0, "masque"), ("mq", 2024, 10.0, "masque"), ("mq", 2024, 10.0, "masque")])
    s = pertinence.statuts(pertinence.mesurer(a, range(2021, 2026)), REG_OP).set_index("dispositif_id")
    assert s.loc["op", "statut"] == "hors cible"
    assert s.loc["op", "motif"].startswith("contrat d'opérateur (moins de 3 bénéficiaires)")
    assert s.loc["ok", "statut"] == "cible"                 # 3 bénéficiaires : pas un contrat d'opérateur
    assert s.loc["mq", "statut"] == "cible"                 # 3 lignes masquées comptent pour 3 (borne haute prudente)


def test_contrat_d_operateur_prioritaire_sur_la_couverture_et_cede_aux_reglages():
    m = pd.DataFrame({"dispositif_id": ["a", "b", "c"], "part_entreprises": [float("nan")] * 3,
                      "couverture_type": [0.0, 0.9, 0.9], "n_beneficiaires_connus": [0] * 3,
                      "n_beneficiaires_distincts": [1, 2, 2], "types_dominants": [""] * 3})
    reg = {**REG_OP, "inclusions_forcees": [{"dispositif_id": "b", "justification": "clients du cabinet"}],
           "exclusions": [{"dispositif_id": "c", "justification": "établissements publics"}]}
    s = pertinence.statuts(m, reg).set_index("dispositif_id")
    assert s.loc["a", "statut"] == "hors cible" and s.loc["a", "motif"].startswith("contrat d'opérateur")
    assert s.loc["b", "statut"] == "cible" and "clients" in s.loc["b", "motif"]          # inclusion forcée : priorité
    assert s.loc["c", "statut"] == "hors cible" and "établissements publics" in s.loc["c", "motif"]


def test_sans_reglage_min_beneficiaires_la_regle_est_inactive():
    m = pd.DataFrame({"dispositif_id": ["a"], "part_entreprises": [0.9], "couverture_type": [0.9],
                      "n_beneficiaires_connus": [1], "n_beneficiaires_distincts": [1], "types_dominants": [""]})
    assert pertinence.statuts(m, REG).iloc[0]["statut"] == "cible"


def test_reglage_min_beneficiaires_de_mcda_yaml():
    r = pertinence.charger_reglages()
    assert r["min_beneficiaires"] == 3 and "17/12/2026" in r["statut_min_beneficiaires"]


def test_exclusion_programme_ue_sans_beneficiaire_identifiable():
    """HF-80 : le Corps européen de solidarité (aucun type de bénéficiaire observé) est exclu, justification chiffrée."""
    r = pertinence.charger_reglages()
    e = {x["dispositif_id"]: x["justification"] for x in r["exclusions"]}
    j = e["fts_solidarity_corps"]
    for morceau in ("30 aides", "0 %", "2021-2025", "Corps européen de solidarité", "17/12/2026"):
        assert morceau in j, morceau
    m = pd.DataFrame({"dispositif_id": ["fts_solidarity_corps"], "part_entreprises": [float("nan")], "couverture_type": [0.0],
                      "n_beneficiaires_connus": [0], "n_beneficiaires_distincts": [30], "types_dominants": [""]})
    s = pertinence.statuts(m, r).iloc[0]
    assert s["statut"] == "hors cible" and "exclu par réglage" in s["motif"]
