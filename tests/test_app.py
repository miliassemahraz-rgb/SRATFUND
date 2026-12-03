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
