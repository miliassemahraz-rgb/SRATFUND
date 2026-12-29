"""Le tableau de bord s'affiche sans erreur, avec et sans données."""
import json

import pytest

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
        m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t,
                             "n_base": 120}
        meta = {"tendances_affichees": True, "backtest": {
            "modele_retenu": "A", "tendances_affichees": True,
            "mesure_2026": {"modeles": {"A": {**m(.4, .5, .4), "sous_haut_fourchette": .8}},
                            "references": {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .3),
                                           "retour_moyenne": m(-.1, .2, .2)}}}}
        tax = {"priorities": [{"priority_id": "P01", "name_fr": "Hydrogène", "domain_fr": "Énergie"},
                              {"priority_id": "P02", "name_fr": "Ports", "domain_fr": "Transports"}]}
        pages_forecast.view(fc, fa, fa, opp, meta, tax)
    at = AppTest.from_function(page).run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Fiabilité mesurée sur 2026" in text
    assert "sous le haut de fourchette pour 80\u00a0%" in text and "120 priorités déjà financées" in text
    assert "n'établit pas de lien de cause à effet" in text
    assert "Stabilité" in text and "Retour vers la moyenne" in text        # modèle face aux références
    cols = [list(d.value.columns) for d in at.dataframe if "Priorité" in d.value.columns][0]
    assert "Position" in cols and "Aides prévues par an" in cols


def _forecast_page_hidden():
    import json
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    ui.inject_css()
    sig = json.dumps([{"signal": "aide_budget", "famille": "aides", "contribution": .4, "source": "2025-12-10"}])
    nan = float("nan")
    fc = pd.DataFrame({"priority_id": ["P01", "P02"], "horizon": "2027-2028", "score": [.9, .2], "rang": [1, 2],
                       "tendance": "non affichée", "budget_bas": nan, "budget_central": nan, "budget_haut": nan,
                       "croissance": nan, "budget_actuel": [7e6, 1e6], "confiance": "non affichée", "modele": "A",
                       "teste": True, "signaux_principaux": [sig, sig]})
    fa = fc[["priority_id", "horizon", "score"]]
    opp = pd.DataFrame({"priority_id": ["P01", "P02"], "segment": "pme", "part_contribution": [.3, .1],
                        "part_projets": [.3, .1], "n_entreprises": [4, 2], "concentration_top10": [.5, 1.0],
                        "part_nouveaux": [.5, 0.0], "part_concordant": [.5, .5], "accessibilite": [.8, .2],
                        "croissance": nan, "score": [.9, .2], "quadrant": ["priorité d'action", "secondaire"],
                        "appels_programmes": ["HORIZON-X-2027-01", ""], "horizon": "2027-2028"})
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 70}
    meta = {"tendances_affichees": False, "backtest": {
        "modele_retenu": "B", "tendances_affichees": False, "plis_reglage": [2021, 2022, 2023, 2024],
        "plis_evalues": {"A": [2022, 2023, 2024], "B": [2023, 2024], "A+B": [2023, 2024]},
        "mesure_2026": {"modeles": {"B": {**m(-.05, .2, .2), "sous_haut_fourchette": .9}},
                        "references": {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .3),
                                       "retour_moyenne": m(-.1, .2, .2)}}}}
    tax = {"priorities": [{"priority_id": "P01", "name_fr": "Hydrogène", "domain_fr": "Énergie"},
                          {"priority_id": "P02", "name_fr": "Ports", "domain_fr": "Transports"}]}
    pages_forecast.view(fc, fa, fa, opp, meta, tax)


def test_page_hides_trend_columns_when_flag_false():
    at = AppTest.from_function(_forecast_page_hidden).run(timeout=30)
    assert not at.exception
    tables = [d.value for d in at.dataframe if "Priorité" in d.value.columns and "Rang" in d.value.columns]
    cols = list(tables[0].columns)
    assert not {"Tendance", "Position", "Confiance", "Aides prévues par an", "Haut de fourchette"} & set(cols)
    assert "Aides des 12 derniers mois" in cols
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "ne bat pas les prévisions naïves" in text
    assert "non affichée" not in " ".join(e.label for e in at.expander)
    assert "Modèle A et modèle B" not in " ".join(h.value for h in at.subheader)
    spec = json.dumps([json.loads(c.proto.spec) for c in at.get("vega_lite_chart")], ensure_ascii=False)
    assert "Aides actuelles et programmées" in spec and "Perspective" not in spec


def _forecast_page_with_envelopes():
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    ui.inject_css()
    fc = pd.DataFrame({"priority_id": ["P01", "P01"], "horizon": ["2027-2028", "2028-2034"], "score": [.9, .9],
                       "rang": [1, 1], "tendance": "hausse", "budget_bas": 0.0, "budget_central": 5e6,
                       "budget_haut": 9e6, "confiance": "haute", "modele": "A", "teste": True,
                       "signaux_principaux": "[]"})
    fa = fc[["priority_id", "horizon", "score"]]
    env = pd.DataFrame({"doc_id": ["COM", "UR", "SCP"], "unit_id": ["c1", "u1", "s1"],
                        "instrument": ["European Competitiveness Fund", "Ukraine Reserve", "Social Climate Plans"],
                        "amount_eur": [409e9, 13.5e9, 54.6e9],
                        "quote": ["EUR 409 billion including Horizon Europe", "in a given year EUR 13.5 billion",
                                  "if postponed EUR 54.6 billion"], "statut": "chiffrée",
                        "nature": ["enveloppe 2028-2034", "plafond annuel", "montant conditionnel"],
                        "autres_sources": ["", "u2, u3", ""], "document": ["Communication", "MFF", "Fonds"]})
    meta = {"appels_programmes": {"n": 197, "annees": [2027]}}
    pages_forecast.view(fc, fa, fa, pd.DataFrame(), meta, {"priorities": []}, env=env)


def test_forecast_page_short_term_says_calls_cover_2027_only():
    at = AppTest.from_function(_forecast_page_with_envelopes).run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "Appels programmés connus : 2027 seulement" in text and "197" in text


def test_forecast_page_lists_envelopes_without_total():
    at = AppTest.from_function(_forecast_page_with_envelopes).run(timeout=30)
    at.radio[0].set_value("2028-2034").run(timeout=30)
    assert not at.exception
    tables = [d.value for d in at.dataframe if "Instrument" in d.value.columns]
    assert len(tables) == 1
    t = tables[0]
    assert list(t.columns) == ["Instrument", "Montant", "Nature", "Remarque", "Document", "Sources"]
    assert t.Sources.tolist() == [1, 3, 1] and t.Montant.iloc[0] == "409,00\u00a0Md€"
    assert "Horizon Europe compris" in t.Remarque.iloc[0]
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "en négociation" in text and "plafond annuel" in text and "montant conditionnel" in text
    everything = text + t.to_string() + " ".join(h.value for h in at.subheader)
    assert "total" not in everything.lower()


def test_mff_envelopes_reader(tmp_path, monkeypatch):
    import pandas as pd
    from eustrat.app import data
    monkeypatch.setattr(data, "RESULTS", tmp_path)
    assert data.mff_envelopes().empty
    (tmp_path / "forecast" / "mff").mkdir(parents=True)
    pd.DataFrame({"instrument": ["Global Europe"], "amount_eur": [2e11]}).to_parquet(
        tmp_path / "forecast" / "mff" / "envelopes_dedup.parquet")
    assert data.mff_envelopes().instrument.tolist() == ["Global Europe"]


def _method_page(monkeypatch, tax):
    import pandas as pd
    from eustrat.app import data
    monkeypatch.setattr(data, "taxonomy", lambda: tax)
    monkeypatch.setattr(data, "table", lambda name: pd.DataFrame())

    def page():
        from eustrat.app import pages, ui
        ui.inject_css()
        pages.method()
    return AppTest.from_function(page).run(timeout=30)


def _texts(at):
    return " ".join(str(getattr(e, "value", "") or getattr(e, "body", "")) for e in
                    [*at.markdown, *at.caption, *at.info, *at.warning])


def test_method_page_mentions_commitments_recovered_after_validation(monkeypatch):
    tax = {"version": "v1", "priorities": [], "recount": {"engagements_ajoutes": 894, "ajoutes_rattaches": 769,
                                                           "date": "2026-12-05"}}
    at = _method_page(monkeypatch, tax)
    assert not at.exception
    t = _texts(at)
    assert "894 engagements" in t and "après la validation" in t and "crochets" in t and "relire" in t


def test_method_page_without_recount_has_no_mention(monkeypatch):
    at = _method_page(monkeypatch, {"version": "v1", "priorities": []})
    assert not at.exception
    assert "après la validation" not in _texts(at)


def test_page_copy_follows_backtest_folds_and_flag():
    """I-5 : plis lus dans le backtest (pas « 2022 à 2025 » en dur) ; ni fourchette ni « devraient monter » quand
    les tendances sont masquées."""
    from eustrat.app import pages_forecast
    at = AppTest.from_function(_forecast_page_hidden).run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "réglé sur 2022 à 2025" not in text and "sous le haut de fourchette" not in text
    assert "hors pli sur les années cibles 2024 et 2025" in text
    assert "réajusté sur les années cibles 2022 à 2025" in text
    assert "monter" not in pages_forecast.intro(False) and "devraient monter" not in pages_forecast.intro(True)
    assert "les mieux placées pour l'an prochain" in pages_forecast.intro(True)


def test_j6_done_when_forecast_validated(monkeypatch, tmp_path):
    import json as _json
    from eustrat.app import data
    (tmp_path / "forecast").mkdir()
    monkeypatch.setattr(data, "RESULTS", tmp_path)
    monkeypatch.setattr(data, "forecast_dir", lambda: tmp_path / "forecast")
    j6 = lambda: next(m for m in data.milestones() if m["code"] == "J6")["state"]
    assert j6() == "à valider"
    import hashlib
    bt = tmp_path / "forecast" / "backtest.json"
    bt.write_text(_json.dumps({"modele_retenu": "C"}))
    sha = hashlib.sha256(bt.read_bytes()).hexdigest()
    (tmp_path / "forecast" / "VALIDATED").write_text(_json.dumps({"validé_le": "2026-12-05", "sha256_backtest": sha}))
    assert j6() == "fait"
    # décision c : des résultats publiés qui ne sont plus ceux validés repassent « à valider »
    bt.write_text(_json.dumps({"modele_retenu": "A+B"}))
    assert j6() == "à valider"
    (tmp_path / "forecast" / "VALIDATED").write_text(_json.dumps({"validé_le": "2026-12-05"}))   # sans empreinte
    assert j6() == "à valider"


def _forecast_page_exploratory():
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    from eustrat.forecast.backtest import MENTION
    ui.inject_css()
    nan = float("nan")
    fc = pd.DataFrame({"priority_id": ["P01", "P02"], "horizon": "2027-2028", "score": [.9, .2], "rang": [1, 2],
                       "tendance": "non affichée", "budget_bas": nan, "budget_central": nan, "budget_haut": nan,
                       "croissance": nan, "budget_actuel": [7e6, 1e6], "confiance": "non affichée", "modele": "C",
                       "teste": True, "signaux_principaux": ["[]", "[]"]})
    fa = fc[["priority_id", "horizon", "score"]]
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 70}
    meta = {"tendances_affichees": False, "mention_exploratoire": MENTION, "backtest": {
        "modele_retenu": "C", "tendances_affichees": False, "mention_exploratoire": MENTION,
        "plis_reglage": [2021, 2022, 2023, 2024], "regle_verdict": {"ok_2026": True, "hors_pli": {"ok": False}},
        "regle_affichage": {"condition_hors_pli": {"texte": "hors pli"}},
        "mesure_2026": {"modeles": {"A+B": m(.1, .2, .2), "B+": m(.15, .25, .3), "C": m(.3, .4, .4)},
                        "references": {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .3),
                                       "retour_moyenne": m(-.1, .2, .2)}}}}
    pages_forecast.view(fc, fa, fa, pd.DataFrame(), meta, {"priorities": []})


def test_page_shows_exploratory_mention_and_new_candidates():
    from eustrat.forecast.backtest import MENTION
    at = AppTest.from_function(_forecast_page_exploratory).run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    html = " ".join(str(h.proto) for h in at.get("html")) if at.get("html") else ""
    blob = text + html
    assert MENTION in blob
    assert "Candidat B+" in blob and "Modèle C" in blob                 # B+ face aux références, C retenu
    assert "mais pas en moyenne de ses prévisions hors pli" in blob      # raison exacte du masquage
    assert "sur 2026, le modèle ne bat pas" not in blob and "ne bat pas les prévisions naïves sur 2026" not in blob
    assert "n'établit pas de lien de cause à effet" in blob


def test_folds_text_for_unfitted_candidate_c():
    """C n'apprend rien : la page dit sur quelles années cibles il a été choisi (plis communs) et qu'il n'est ni
    réglé ni réajusté ; les autres modèles gardent le texte de H-32."""
    from eustrat.app.pages_forecast import folds_text
    bt = {"plis_reglage": [2021, 2022, 2023, 2024], "choix_du_modele": {"plis": [2023, 2024]},
          "plis_evalues": {"A+B": [2023, 2024], "C": [2021, 2022, 2023, 2024]}}
    t = folds_text(bt, "C")
    assert "2024 et 2025" in t and "réajusté" not in t and "aucun réglage" in t
    assert folds_text(bt, "A+B").endswith("réajusté sur les années cibles 2022 à 2025")


def _forecast_page_c_with_coverage():
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    from eustrat.forecast.coverage import MEDIUM_COPY, coverage_meta
    ui.inject_css()
    nan = float("nan")
    rows = []
    for hz in ("2027-2028", "2028-2034"):
        rows += [{"priority_id": "P01", "horizon": hz, "score": .9, "rang": 1, "tendance": "hausse", "confiance": "haute",
                  "budget_bas": 0.0, "budget_central": 5e6, "budget_haut": 9e6, "budget_actuel": 4e6,
                  "groupe": "financée", "appels_annee_suivante_publies": True},
                 {"priority_id": "P02", "horizon": hz, "score": -2.0, "rang": 2, "tendance": "baisse",
                  "confiance": "basse", "budget_bas": 0.0, "budget_central": 1e6, "budget_haut": 2e6,
                  "budget_actuel": 3e6, "groupe": "financée", "appels_annee_suivante_publies": False},
                 {"priority_id": "P03", "horizon": hz, "score": 1.5, "rang": None, "tendance": None, "confiance": None,
                  "budget_bas": nan, "budget_central": 6e6, "budget_haut": nan, "budget_actuel": 0.0,
                  "groupe": "nouvelle priorité programmée", "appels_annee_suivante_publies": True}]
    fc = pd.DataFrame(rows).assign(modele="C", teste=lambda d: d.horizon == "2027-2028", signaux_principaux="[]",
                                   rang=lambda d: d.rang.astype("Int64"))
    fa = fc[["priority_id", "horizon", "score"]]
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 75}
    cov = lambda o, p: {"asof": f"{o}-12-31", "part": p, "part_sur_aides_cible": p}
    bt = {"modele_retenu": "C", "tendances_affichees": True, "choix_du_modele": {"plis": [2023, 2024]},
          "plis": {"2024": {"cible": 2025, "modeles": {"C": m(.43, .5, .3)}, "references": {"retour_moyenne": m(.57, .7, .5)},
                            "couverture_annee_suivante": cov(2024, .38)}},
          "mesure_2026": {"modeles": {"C": {**m(.93, .85, .88), "sous_haut_fourchette": .97}},
                          "references": {"stabilite": m(0, .25, .25), "prolongement": m(-.1, .2, .3),
                                         "retour_moyenne": m(.1, .35, .29)},
                          "couverture_annee_suivante": cov(2025, .61)}}
    p = lambda a, b, wp: {"appels_connus_eur": a, "aides_12_mois_eur": b, "part": a / b if b else None,
                          "programme_de_travail_adopte": wp}
    prod = {"asof": "2026-12-05", "fenetre": {"apres": "2026-12-05", "jusqu_au": "2027-12-05"}, "annee_suivante": 2027,
            "appels_connus_eur": 1.7e9, "aides_12_mois_eur": 7.1e9, "part": 1.7 / 7.1,
            "par_programme": {"HORIZON": p(1.7e9, 5.6e9, True), "LIFE": p(0, .3e9, True)},
            "programmes_sans_appels_publies": ["LIFE"]}
    meta = {"tendances_affichees": True, "backtest": bt, "couverture_annee_suivante": coverage_meta(prod, bt),
            "mention_moyen_terme": MEDIUM_COPY}
    tax = {"priorities": [{"priority_id": f"P0{i}", "name_fr": f"Priorité {i}", "domain_fr": "D"} for i in (1, 2, 3)]}
    pages_forecast.view(fc, fa, fa, pd.DataFrame(), meta, tax)


def test_page_coverage_warning_unpublished_baisse_and_new_priorities():
    """Correctifs 1, 2, 4 et 6 : encadré « Lire avant d'utiliser » avec la couverture de production face aux plis ;
    baisse sans appel publié marquée ; priorités sans aide présentées à part ; pas de fourchette citée pour C."""
    from eustrat.forecast.coverage import NOT_PUBLISHED
    at = AppTest.from_function(_forecast_page_c_with_coverage).run(timeout=30)
    assert not at.exception
    html = " ".join(m.value for m in at.markdown)
    box = html[html.index("Lire avant d"):]
    assert "24 %" in box or "24 %" in box
    assert "plus faible que dans tous les cas du test sur le passé" in box and "retour vers la moyenne" in box and "LIFE" in box
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert "sous le haut de fourchette" not in text + html
    main = [d.value for d in at.dataframe if "Position" in d.value.columns][0]
    assert NOT_PUBLISHED in main.Position.tolist() and not main["Priorité"].str.startswith("P03").any()
    assert "Nouvelles priorités programmées" in " ".join(h.value for h in at.subheader)
    assert any(e.label.endswith(NOT_PUBLISHED) for e in at.expander)
    new = [d.value for d in at.dataframe if "Appels programmés par an" in d.value.columns][0]
    assert new["Priorité"].tolist() == ["P03 Priorité 3"] and "Position" not in new.columns


def test_page_medium_term_says_it_copies_short_term():
    """Correctif 7 (décision b) : C retenu, le moyen terme garde la copie du court terme, avec une mention."""
    from eustrat.forecast.coverage import MEDIUM_COPY
    at = AppTest.from_function(_forecast_page_c_with_coverage).run(timeout=30)
    at.radio[0].set_value("2028-2034").run(timeout=30)
    assert not at.exception
    text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
    assert MEDIUM_COPY[0].upper() + MEDIUM_COPY[1:] in text


def _forecast_tabs(shown: bool = True):
    """Page complète avec onglets (Tableau de bord, Détail), données proches de la version publiée."""
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    from eustrat.forecast.backtest import MENTION
    from eustrat.forecast.coverage import coverage_meta
    ui.inject_css()
    nan = float("nan")
    rows = [{"priority_id": "P01", "rang": 1, "tendance": "hausse", "budget_central": 5e6, "budget_actuel": 4e6,
             "groupe": "financée", "appels_annee_suivante_publies": True},
            {"priority_id": "P02", "rang": 2, "tendance": "baisse", "budget_central": 1e6, "budget_actuel": 3e6,
             "groupe": "financée", "appels_annee_suivante_publies": False},
            {"priority_id": "P03", "rang": None, "tendance": None, "budget_central": 6e6, "budget_actuel": 0.0,
             "groupe": "nouvelle priorité programmée", "appels_annee_suivante_publies": True}]
    fc = pd.DataFrame(rows).assign(horizon="2027-2028", score=[.9, -2.0, 1.5], confiance="haute", budget_bas=0.0,
                                   budget_haut=9e6, modele="C", teste=True, signaux_principaux="[]",
                                   rang=lambda d: d.rang.astype("Int64"))
    if not shown:
        fc = fc.assign(tendance="non affichée", budget_central=nan, budget_haut=nan, confiance="non affichée")
    fa = fc[["priority_id", "horizon", "score"]]
    opp = pd.DataFrame({"priority_id": ["P01", "P01", "P02"], "segment": ["pme", "FR", "ue13"],
                        "part_contribution": .3, "part_projets": .3, "n_entreprises": 4, "concentration_top10": .5,
                        "part_nouveaux": .5, "part_concordant": .5, "accessibilite": .8, "croissance": .3,
                        "score": .9, "quadrant": "priorité d'action", "appels_programmes": "", "horizon": "2027-2028"})
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 75}
    cov = lambda o, p: {"asof": f"{o}-12-31", "part": p, "part_sur_aides_cible": p}
    bt = {"modele_retenu": "C", "tendances_affichees": shown, "choix_du_modele": {"plis": [2023, 2024]},
          "plis": {"2024": {"cible": 2025, "modeles": {"C": m(.43, .5, .3)},
                            "references": {"retour_moyenne": m(.57, .7, .5)},
                            "couverture_annee_suivante": cov(2024, .38)}},
          "mesure_2026": {"modeles": {"C": m(.93, .85, .88)},
                          "references": {"stabilite": m(0, .25, .25), "prolongement": m(-.1, .2, .3),
                                         "retour_moyenne": m(.1, .35, .29)},
                          "couverture_annee_suivante": cov(2025, .61)}}
    p = lambda a, b: {"appels_connus_eur": a, "aides_12_mois_eur": b, "part": a / b if b else None,
                      "programme_de_travail_adopte": True}
    prod = {"asof": "2026-12-05", "fenetre": {"apres": "2026-12-05", "jusqu_au": "2027-12-05"}, "annee_suivante": 2027,
            "appels_connus_eur": 1.7e9, "aides_12_mois_eur": 7.1e9, "part": 1.7 / 7.1,
            "par_programme": {"HORIZON": p(1.7e9, 5.6e9), "LIFE": p(0, .3e9)}, "programmes_sans_appels_publies": ["LIFE"]}
    meta = {"modele": "C", "tendances_affichees": shown, "mention_exploratoire": MENTION, "backtest": bt,
            "couverture_annee_suivante": coverage_meta(prod, bt)}
    tax = {"priorities": [{"priority_id": f"P0{i}", "name_fr": f"Priorité {i}", "domain_fr": "Énergie"}
                          for i in (1, 2, 3)]}
    pages_forecast.page(fc, fa, fa, opp, meta, tax)


def _dash_text(at) -> str:
    tab = at.tabs[0]
    return " ".join([m.value for m in tab.markdown] + [c.value for c in tab.caption] + [h.value for h in tab.subheader]
                    + [f"{x.label} {x.value}" for x in tab.metric])


def test_forecast_tabs_dashboard_first_with_seven_titles_and_warnings():
    from eustrat.app import dashboard_forecast as db
    from eustrat.forecast.backtest import MENTION
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    assert [t.label for t in at.tabs] == ["Tableau de bord", "Détail"]
    text = _dash_text(at)
    heads = [h.value for h in at.tabs[0].subheader]
    assert len(heads) == 8 and heads[0] == db.TITLES[1] and heads[-2] == db.TITLES[7] and heads[-1] == db.TITLES[8]
    assert "n'établit pas de lien de cause à effet" in text
    assert _mention_line() in text and "24 %" in text
    assert MENTION in text
    assert len(at.tabs[0].get("vega_lite_chart")) == 6
    assert "Fiabilité mesurée sur 2026" in " ".join(m.value for m in at.tabs[1].markdown)   # Détail = view()


def _ordered(tab):
    """(type, texte) des éléments d'un onglet, dans l'ordre d'affichage."""
    return [(e.type, e.value if e.type in ("markdown", "subheader", "caption") else "") for e in tab.children.values()]


def _mention_line():
    from eustrat.forecast.backtest import MENTION  # noqa: F401
    return "plus faible que dans tous les cas du test sur le passé"


def test_page_mention_au_dessus_classements():
    """Ajustement 2 : la page répète la ligne de couverture juste au-dessus du tableau classé des priorités."""
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    els = _ordered(at.tabs[1])
    i = next(k for k, (t, v) in enumerate(els) if t == "subheader" and v == "Priorités les plus porteuses")
    j = next(k for k in range(i, len(els)) if els[k][0] == "dataframe")
    assert any(_mention_line() in v and "ne s'applique donc pas directement" in v for t, v in els[i + 1:j])


def test_dashboard_mention_au_dessus_classements():
    """Ajustement 2 : le tableau de bord met la ligne en gras juste au-dessus du tableau des premières priorités."""
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    els = _ordered(at.tabs[0])
    i = next(k for k, (t, v) in enumerate(els) if t == "subheader" and v.startswith("Les 2 "))
    j = next(k for k in range(i, len(els)) if els[k][0] == "expander")      # le tableau est dans un dépliant
    bold = [v for t, v in els[i + 1:j] if _mention_line() in v]
    assert els[j - 1][0] == "markdown" and _mention_line() in els[j - 1][1]       # juste au-dessus du tableau
    assert bold and bold[0].startswith("**") and bold[0].endswith("**")
    assert "0,93 en 2026" in bold[0].replace("\xa0", " ") and "minimum 38 %" in bold[0].replace("\xa0", " ")


def test_page_mention_au_dessus_matrice():
    """La page répète la ligne de couverture juste au-dessus du nuage des opportunités (matrice types x priorités)."""
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    els = _ordered(at.tabs[1])
    i = next(k for k, (t, v) in enumerate(els) if t == "subheader" and v.startswith("Opportunités"))
    assert els[i + 1][0] == "markdown" and _mention_line() in els[i + 1][1]
    assert els[i + 2][0] not in ("markdown", "subheader")                      # le nuage suit directement
    hid = _ordered(AppTest.from_function(_forecast_tabs, kwargs={"shown": False}).run(timeout=30).tabs[1])
    k = next(n for n, (t, v) in enumerate(hid) if t == "subheader" and v.startswith("Opportunités"))
    assert not any(_mention_line() in v for t, v in hid[k + 1:k + 3])          # tendances masquées : pas de mention


def test_dashboard_mention_au_dessus_matrice():
    """Le tableau de bord met la ligne en gras juste au-dessus du graphique des types d'entreprises."""
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    els = _ordered(at.tabs[0])
    i = next(k for k, (t, v) in enumerate(els) if t == "subheader" and "Types d'entreprises" in v)
    assert els[i + 1][0] == "markdown" and _mention_line() in els[i + 1][1]
    assert els[i + 1][1].startswith("**") and els[i + 1][1].endswith("**")
    assert els[i + 2][0] not in ("markdown", "subheader")
    hid = _ordered(AppTest.from_function(_forecast_tabs, kwargs={"shown": False}).run(timeout=30).tabs[0])
    k = next(n for n, (t, v) in enumerate(hid) if t == "subheader" and "Types d'entreprises" in v)
    assert not any(_mention_line() in v for t, v in hid[k + 1:k + 3])             # tendances masquées : rien


def test_forecast_tabs_dashboard_hidden_mode_has_no_trend():
    at = AppTest.from_function(_forecast_tabs, kwargs={"shown": False}).run(timeout=30)
    assert not at.exception
    text = _dash_text(at).lower()
    specs = " ".join(c.proto.spec for c in at.tabs[0].get("vega_lite_chart")).lower()
    assert "hausse" not in text and "aides prévues" not in specs + text
    assert "tendances et montants prévus non affichés" in text


def test_forecast_tabs_dashboard_explains_trend_and_rank():
    from eustrat.app import dashboard_forecast as db
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    tab = at.tabs[0]
    caps = [c.value for c in tab.caption]
    assert sum(db.TREND_NOTE in c for c in caps) == 3                    # éléments 1, 4 et 5
    assert any(db.RANK_NOTE in c for c in caps)
    heads = [h.value for h in tab.subheader]
    assert "Les 2 priorités financées les mieux classées (croissance prévue)" in heads


def test_forecast_tabs_dashboard_top_shows_range():
    from eustrat.app import pages_forecast
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    text = _dash_text(at)
    assert pages_forecast.RANGE_NOTE in text                            # graphe 5 : bas de fourchette nul
    df = " ".join(" ".join(map(str, d.value.columns)) for d in at.tabs[0].dataframe)
    assert "Haut de fourchette" in df


def test_forecast_tabs_dashboard_reliability_shows_lost_fold_and_missing_programmes():
    from eustrat.forecast.coverage import lost_fold_lines, missing_programmes_line
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    text = _dash_text(at)
    assert "Au pli de la cible 2025 (couverture 38 %), C n'a pas battu" in text
    assert "sans aucun appel publié pour l'année suivante : LIFE" in text
    assert callable(lost_fold_lines) and callable(missing_programmes_line)


# --- Libellés de position (spec 2026-12-06-j6-libelles-position) ------------------------------------------------

def _no_position_trend(text: str) -> list[str]:
    """Mots hausse/baisse restants, hors noms de mesures permis (« Top 20 des hausses »)."""
    import re
    t = text.lower().replace("top 20 des hausses", "")
    return re.findall(r"\b(?:hauss|baiss)\w*", t)


def test_forecast_tabs_position_labels_dashboard_and_detail():
    from eustrat.forecast.coverage import NOT_PUBLISHED
    at = AppTest.from_function(_forecast_tabs).run(timeout=30)
    assert not at.exception
    tiles = [x.label for x in at.tabs[0].metric]
    assert tiles[:3] == ["Priorités financées mieux placées", "Priorités financées dans la moyenne",
                         "Priorités financées moins bien placées"]
    assert not _no_position_trend(_dash_text(at))
    det = at.tabs[1]
    main = [d.value for d in det.dataframe if "Position" in d.value.columns][0]
    assert main.Position.tolist() == ["mieux placée", NOT_PUBLISHED] and "Tendance" not in main.columns
    assert any(e.label.endswith(": mieux placée") for e in det.expander)
    det_text = " ".join([m.value for m in det.markdown] + [c.value for c in det.caption]
                        + [h.value for h in det.subheader] + [e.label for e in det.expander])
    assert "« Moins bien placée (appels de l'an prochain non publiés) »" in det_text
    assert not _no_position_trend(det_text)


# --- J7 : page et tableau de bord avec R, non classées, meta réduit -----------------------------------------------

def _page_j7(adoption=None, reduced=False, with_r=True, hidden=False, hp=False, nc_row=True):
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    from eustrat.forecast.coverage import coverage_meta
    ui.inject_css()
    nan = float("nan")
    rows = [("P01", 1, "hausse", .9, False), ("P02", 2, "stable", .8, False), ("P03", None, "baisse", .2, True)]
    fc = pd.DataFrame(rows, columns=["priority_id", "rang", "tendance", "couverture_priorite", "non_classee"]).assign(
        horizon="2027-2028", score=[.9, .1, -2.0], confiance="haute", budget_bas=0.0, budget_central=3e6,
        budget_haut=9e6, budget_actuel=2e6, modele="C", teste=True, signaux_principaux="[]", groupe="financée",
        appels_annee_suivante_publies=[True, True, False], rang=lambda d: d.rang.astype("Int64"))
    if hidden:
        fc = fc.assign(tendance="non affichée", budget_central=nan, budget_haut=nan, confiance="non affichée")
    if reduced:
        fc = fc.drop(columns=["couverture_priorite", "non_classee", "modele"]).assign(rang=[1, 2, 3])
    fa = fc[["priority_id", "horizon", "score"]]
    if "non_classee" in fc:
        fa = fa.assign(non_classee=fc.non_classee)
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 75}
    models = {"C": m(.93, .85, .88)}
    if with_r:
        models |= {"R": m(.94, .86, .89), "R-stab": m(.9, .8, .8)}
    bt = {"modele_retenu": "C", "tendances_affichees": not hidden,
          "mesure_2026": {"modeles": models, "references": {"stabilite": m(0, .25, .25)}}}
    meta = {"modele": "C", "tendances_affichees": not hidden, "backtest": bt}
    if not reduced:
        meta["mention_J7"] = "x"
        if adoption is not None:
            meta["adoption_R"] = adoption
            bt["adoption_R"] = adoption
        prod = {"asof": "2026-12-05", "annee_suivante": 2027, "appels_connus_eur": 1e9, "aides_12_mois_eur": 4e9,
                "part": .25, "fenetre": {"apres": "2026-12-05", "jusqu_au": "2027-12-05"}, "par_programme": {}}
        meta["couverture_annee_suivante"] = coverage_meta(prod, bt)
    opp = pd.DataFrame()
    if hp:
        if not nc_row and not reduced:
            fc = fc.assign(non_classee=False, rang=pd.array([1, 2, 3], dtype="Int64"))
        opp = pd.DataFrame({"priority_id": ["P01", "P03"], "segment": "pme", "part_contribution": [.3, .1],
                            "part_projets": [.3, .1], "n_entreprises": [4, 2], "concentration_top10": [.5, 1.0],
                            "part_nouveaux": [.5, 0.0], "part_concordant": [.5, .5], "accessibilite": [.8, .2],
                            "croissance": [.3, nan], "score": [.9, -2.0],
                            "quadrant": ["priorité d'action", "hors prévision"], "appels_programmes": ["", ""],
                            "horizon": "2027-2028"})
    pages_forecast.page(fc, fa, fa, opp, meta, {"priorities": []})


def _page_blob(at) -> str:
    html = " ".join(str(h.proto) for h in at.get("html")) if at.get("html") else ""
    return (" ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
            + " ".join(s.value for s in at.subheader) + html)


def test_reliability_mentionne_r():
    from eustrat.forecast.coverage import MENTION_J7
    at = AppTest.from_function(_page_j7).run(timeout=30)
    assert not at.exception
    blob = _page_blob(at)
    assert MENTION_J7 in blob and "R-stab" in blob and "Candidat R" in blob
    assert "n'établit pas de lien de cause à effet" in blob


@pytest.mark.parametrize("adoption,attendu,absent", [
    ({"adopte": True, "applique": True}, "Adoption de R : oui", "non appliquée"),
    ({"adopte": True, "applique": False}, "Adoption de R : non (règle réussie mais non appliquée)", "Adoption de R : oui"),
    ({"adopte": False, "applique": False}, "Adoption de R : non", "Adoption de R : oui")])
def test_adoption_r_lit_applique(adoption, attendu, absent):
    at = AppTest.from_function(_page_j7, kwargs={"adoption": adoption}).run(timeout=30)
    assert not at.exception
    blob = _page_blob(at)
    assert attendu in blob and absent not in blob


def test_page_liste_non_classees_a_part():
    from eustrat.forecast.coverage import NON_CLASSEE
    at = AppTest.from_function(_page_j7, kwargs={"adoption": {"adopte": False, "applique": False}}).run(timeout=30)
    assert not at.exception
    blob = _page_blob(at)
    assert "Non classées : programme sans appels publiés pour l'an prochain" in blob
    tabs = [d.value for d in at.dataframe]
    ranked = next(t for t in tabs if "Remarque" in t.columns)
    assert "P03" not in " ".join(ranked["Priorité"]) and "Couverture de l'an prochain des programmes financeurs" in ranked.columns
    assert any("P03" in " ".join(t["Priorité"]) and (t.get("Position") == NON_CLASSEE).all()
               for t in tabs if "Position" in t.columns and "Remarque" not in t.columns)

@pytest.mark.parametrize("kwargs", [{"reduced": True, "with_r": False}, {"reduced": True, "with_r": True},
                                    {"with_r": False}])
def test_page_et_tableau_de_bord_tolerent_backtest_reduit(kwargs):
    """Sans choix_du_modele ni adoption_R (ni colonnes de couverture) : pas d'exception, ce qui existe est affiché."""
    at = AppTest.from_function(_page_j7, kwargs=kwargs).run(timeout=30)
    assert not at.exception
    assert "Adoption de R" not in _page_blob(at)
    assert "n'établit pas de lien de cause à effet" in _page_blob(at)


def test_modeles_a_b_excluent_non_classees():
    at = AppTest.from_function(_page_j7, kwargs={"adoption": {"adopte": False, "applique": False}}).run(timeout=30)
    assert not at.exception
    ab = [d.value for d in at.dataframe if list(d.value.columns) == ["Rang", "Priorité"]]
    assert len(ab) == 2 and all("P03" not in " ".join(t["Priorité"]) for t in ab)


def test_non_classees_listees_a_part_tendances_masquees():
    at = AppTest.from_function(_page_j7, kwargs={"hidden": True}).run(timeout=30)
    assert not at.exception
    assert "Non classées : programme sans appels publiés pour l'an prochain" in [h.value for h in at.tabs[1].subheader]
    ranked = next(d.value for d in at.dataframe if "Aides des 12 derniers mois" in d.value.columns
                  and "Rang" in d.value.columns)
    assert "P03" not in " ".join(ranked["Priorité"])


def _legende_hors_prevision(kwargs):
    at = AppTest.from_function(_page_j7, kwargs=kwargs).run(timeout=30)
    assert not at.exception
    sub = [h.value for h in at.tabs[1].subheader]
    assert "Hors prévision (sans aide ni appel programmé)" in sub
    return " ".join(c.value for c in at.tabs[1].caption)


def test_legende_hors_prevision_sans_non_classee():
    """F2 : aucune priorité non classée (modèle C amendé) : la légende n'évoque pas de priorités « non classées »."""
    cap = _legende_hors_prevision({"hp": True, "nc_row": False})
    assert "ni aide sur les douze derniers mois ni appel programmé" in cap
    assert "classées" not in cap.split("Ces priorités n'ont ni aide")[1].split("jamais en priorité d'action")[0]


def test_legende_hors_prevision_avec_non_classee():
    """F2 : une ancienne version qui contient des non classées garde la mention."""
    cap = _legende_hors_prevision({"hp": True, "nc_row": True})
    assert "ne sont pas classées" in cap


# --- H-38 : causalité -----------------------------------------------------------------------------------------

def test_cause_text_variante():
    from eustrat.app.pages_forecast import CAUSE, cause_text, folds_text, model_used
    from eustrat.forecast.causalite import MENTION_SCORE_VARIANTE
    bt = {"modele_retenu": "C+causal", "choix_du_modele": {"plis": [2023, 2024]}}
    assert cause_text({"backtest": bt}) == MENTION_SCORE_VARIANTE
    t = folds_text(bt, "C+causal")
    assert "sans aucun réglage" in t and "effet des annonces phares" in t and "réglé sur" not in t
    assert cause_text({"backtest": {"modele_retenu": "C"}}) == CAUSE
    assert "effet des annonces phares" not in folds_text(bt, "C")
    r = {"backtest": {"modele_retenu": "R+causal", "adoption_R": {"applique": True}}}
    assert model_used(r) == "R+causal" and cause_text(r) == MENTION_SCORE_VARIANTE
    assert model_used({"backtest": {"modele_retenu": "C", "adoption_R": {"applique": True}}}) == "R"


def _causal_tab(causal, variant=False):
    import pandas as pd
    from eustrat.app import pages_forecast, ui
    ui.inject_css()
    fc = pd.DataFrame([{"priority_id": "P01", "rang": 1, "tendance": "hausse", "budget_central": 5e6,
                        "budget_actuel": 4e6, "groupe": "financée", "appels_annee_suivante_publies": True}]
                      ).assign(horizon="2027-2028", score=.9, confiance="haute", budget_bas=0.0, budget_haut=9e6,
                               modele="C", teste=True, signaux_principaux="[]", rang=lambda d: d.rang.astype("Int64"))
    opp = pd.DataFrame(columns=["priority_id", "segment", "quadrant", "horizon"])
    meta = {"tendances_affichees": True, "backtest": {"modele_retenu": "C+causal" if variant else "C"}}
    from eustrat.app import dashboard_forecast
    dashboard_forecast.render(fc, opp, meta, {"priorities": []}, causal=causal)


def _causal_result():
    d = lambda e, v, n, s="estimé": {"delai": e, "effet": v, "bas": v, "haut": v, "n_traites": n, "statut": s}
    return {"delais": [d(-1, 0.0, 3, "0 par construction"), d(0, .1, 3), d(2, None, 0, "non estimable")],
            "effet_apres": {"effet": .1, "bas": .05, "haut": .2, "n_traites": 3},
            "decision": {"decision": "effet démontré", "texte": "effet démontré"},
            "controle_effets_fixes": {"coefficients": {}}, "variante": {"calculee": True, "adoptee": True}}


def test_dashboard_bloc_causalite():
    from eustrat.app import dashboard_forecast as db
    from eustrat.forecast.causalite import MENTION_CAUSALE, MENTION_SCORE_VARIANTE
    at = AppTest.from_function(_causal_tab, args=(_causal_result(), True)).run(timeout=30)
    assert not at.exception
    assert [h.value for h in at.subheader][-1] == db.TITLES[8]
    assert [c.value for c in at.caption].count(MENTION_CAUSALE) == 1
    assert "effet démontré" in [m.value for m in at.markdown]
    table = at.dataframe[-1].value
    assert table["Effet (écart de log)"].tolist() == ["0,00", "+0,10", "non estimable"]
    assert MENTION_SCORE_VARIANTE in " ".join(m.value for m in at.markdown)          # en tête d'onglet


def test_dashboard_bloc_causalite_sans_fichier():
    from eustrat.app import dashboard_forecast as db
    at = AppTest.from_function(_causal_tab, args=({},)).run(timeout=30)
    assert not at.exception
    assert [h.value for h in at.subheader][-1] == db.TITLES[8]
    assert "Étude causale non lancée" in " ".join(m.value for m in at.markdown)


def test_forecast_page_lit_causalite(monkeypatch):
    """La page lit causalite.json par `data.causalite` et le passe au tableau de bord."""
    import pandas as pd
    from eustrat.app import data, pages_forecast
    seen = {}
    monkeypatch.setattr(data, "forecast_meta", lambda: {})
    monkeypatch.setattr(data, "forecast", lambda name="forecast": pd.DataFrame({"priority_id": ["P01"]}))
    monkeypatch.setattr(data, "taxonomy", lambda: None)
    monkeypatch.setattr(data, "mff_envelopes", lambda: pd.DataFrame())
    monkeypatch.setattr(data, "causalite", lambda: {"delais": []})
    monkeypatch.setattr(pages_forecast.ui, "header", lambda *a: None)
    monkeypatch.setattr(pages_forecast, "page", lambda *a, **k: seen.update(k))
    pages_forecast.forecast()
    assert seen["causal"] == {"delais": []}
