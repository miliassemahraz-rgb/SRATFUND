"""Le tableau de bord s'affiche sans erreur, avec et sans données."""
from streamlit.testing.v1 import AppTest


def _tax_page():
    from eustrat.app import pages, ui
    ui.inject_css()
    pages._taxonomy({
        "version": "v1", "status": "proposée",
        "corpus": {"documents": 2, "commitments": 3, "commitments_in_priorities": 2},
        "priorities": [{"priority_id": "P01", "domain_id": "D1", "domain_fr": "Compétitivité", "name_fr": "Hydrogène",
                        "name_en": "Hydrogen", "description_en": "Scale up renewable hydrogen.", "n_commitments": 2,
                        "n_documents": 1, "first_declared": "2024-07-18",
                        "evidence": [{"quote": "We will <scale> hydrogen", "doc_title": "Guidelines",
                                      "date": "2024-07-18", "url": "https://example.org"}]}],
        "excluded_groups": [{"group_id": "G9", "size": 1, "reason": "procédure", "examples": ["x"]}],
    })


def test_taxonomy_page_renders():
    at = AppTest.from_function(_tax_page).run(timeout=30)
    assert not at.exception
    assert any("Hydrogène" in e.label for e in at.expander)


def test_call_sheet_without_links():
    def page():
        import pandas as pd
        from eustrat.app import pages
        calls = pd.DataFrame([{"topic_id": "T-1", "title": "Titre", "programme_nom": "LIFE", "opening_date": "2025-01-01",
                               "deadline_date": "", "budget_eur": 1e6, "budget_shared": False, "url": "https://x",
                               "expected_outcome": "", "scope": "", "objective": "", "description": ""}])
        pages._call_sheet("T-1", calls)
    at = AppTest.from_function(page).run(timeout=30)
    assert not at.exception


def test_forecast_page_renders():
    def page():
        import json
        import pandas as pd
        from eustrat.app import pages_forecast, ui
        ui.inject_css()
        sig = json.dumps([{"signal": "prog_budget", "famille": "programmation", "contribution": .4,
                           "source": "2025-12-10"}])
        fc = pd.DataFrame({"priority_id": ["P01", "P02"], "horizon": "2027-2028", "score": [.9, .2], "rang": [1, 2],
                           "tendance": ["hausse", "baisse"], "budget_bas": [0.0, 0.0], "budget_central": [5e6, 1e6],
                           "budget_haut": [9e6, 2e6], "confiance": ["haute", "basse"], "modele": "A", "teste": True,
                           "signaux_principaux": [sig, sig]})
        fa = fc[["priority_id", "horizon", "score"]]
        opp = pd.DataFrame({"priority_id": ["P01", "P02"], "segment": "pme", "part_contribution": [.3, .1],
                            "part_projets": [.3, .1], "n_entreprises": [4, 2], "concentration_top10": [.5, 1.0],
                            "part_nouveaux": [.5, 0.0], "part_concordant": [.5, .5], "accessibilite": [.8, .2],
                            "croissance": [.3, -.2], "score": [.9, .2], "quadrant": ["priorité d'action", "secondaire"],
                            "appels_programmes": ["HORIZON-X-2027-01", ""], "horizon": "2027-2028"})
        meta = {"backtest": {"modele_retenu": "A", "mesure_2026": {"A": {"spearman": .6, "precision_top20": .55,
                                                                        "tendance_exacte": .2, "sous_haut_fourchette": .8, "spearman_croissance": .1, "precision_top20_hausse": .3, "n_base": 120}}}}
        tax = {"priorities": [{"priority_id": "P01", "name_fr": "Hydrogène", "domain_fr": "Énergie"},
                              {"priority_id": "P02", "name_fr": "Ports", "domain_fr": "Transports"}]}
        pages_forecast.view(fc, fa, fa, opp, meta, tax)
    at = AppTest.from_function(page).run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Fiabilité mesurée sur 2026" in text
    assert "sous le haut de fourchette pour 80\u00a0%" in text and "120 priorités déjà financées" in text
    assert "n'établit pas de lien de cause à effet" in text
