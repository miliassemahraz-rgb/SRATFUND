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
