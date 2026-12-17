"""Documentation de la pertinence : base de connaissances de l'assistant et registre des hypothèses."""
import pytest

from frstrat import assistant, pertinence
from frstrat import tableau_strat as ts


def test_base_de_connaissances_conforme_aux_reglages():
    g = {x["id"]: x["d"] for x in assistant.base()["glossaire"]}
    r = pertinence.charger_reglages()
    assert r["seuil_part_entreprises"] == 0.2 and "20 %" in g["pertinence_entreprises"] and "20 %" in g["hors_cible"]
    assert r["couverture_min"] == 0.3 and "30 %" in g["pertinence_entreprises"] and "30 %" in g["couverture_type"]
    assert r["fenetre_annees"] == 5 and "cinq dernières années" in g["pertinence_entreprises"]


def test_hypotheses_72_a_76_enregistrees_proposees():
    h = {x["id"]: x for x in ts.hypotheses()}
    for i in range(72, 77):
        assert f"HF-{i}" in h and h[f"HF-{i}"]["statut"] == "proposée", i


def test_hypothese_79_contrat_d_operateur_proposee_avec_accord():
    h = {x["id"]: x for x in ts.hypotheses()}
    assert h["HF-79"]["statut"] == "proposée" and "17/12/2026" in h["HF-79"]["texte"]
    g = {x["id"]: x["d"] for x in assistant.base()["glossaire"]}
    assert "contrat d'opérateur" in g["hors_cible"] and "3 bénéficiaires" in g["hors_cible"]


def test_hypothese_80_exclusions_ue_proposee_avec_accord():
    h = {x["id"]: x for x in ts.hypotheses()}
    assert h["HF-80"]["statut"] == "proposée" and "17/12/2026" in h["HF-80"]["texte"]


def test_hypothese_81_priorisation_sirene_proposee():
    h = {x["id"]: x for x in ts.hypotheses()}
    assert h["HF-81"]["statut"] == "proposée" and "429" in h["HF-81"]["texte"]
