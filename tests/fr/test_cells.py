"""Tests des cellules famille × section NAF × catégorie et des activités (Task 8b)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import cells
from frstrat.panel import SIGNAUX

PAR = {"exclure_sources": ["minimis"], "periode_debut": "2021-S1", "derniere_annee_complete": None, "min_aides": 3,
       "facteur_hausse": 1.10, "min_aides_cellule": 1}


def _aides(n_par_periode, periodes, naf="62.01Z", cat="PME", famille="innovation", source="ademe"):
    rows = []
    for p, n in zip(periodes, n_par_periode):
        a, s = int(p[:4]), int(p[-1])
        for k in range(n):
            rows.append({"aide_id": f"{p}-{k}-{naf}-{cat}", "source": source, "famille": famille, "annee": a,
                         "date_octroi": pd.Timestamp(a, 3 if s == 1 else 9, 10), "montant_eur": 100.0 * (k + 1),
                         "siren": f"{abs(hash((p, k, naf))) % 10**9:09d}", "naf": naf, "categorie": cat})
    return pd.DataFrame(rows)


PERIODES = ["2021-S1", "2021-S2", "2022-S1", "2022-S2", "2023-S1", "2023-S2", "2024-S1", "2024-S2"]


def _panel(as_of):
    return pd.DataFrame({"famille": ["innovation"] * 4, "annee": [2021, 2022, 2023, 2024], "dispositif_id": "d",
                         **{s: [0.1, 0.2, 0.3, 0.4] for s in SIGNAUX}})


def test_cells_targets_use_next_period_only():
    a = _aides([1, 1, 5, 2, 4, 0, 3, 3], PERIODES)
    c = cells.build(a, _panel, date(2024, 12, 31), reglages=PAR)
    r = c.set_index("periode")
    # la ligne 2022-S1 vise 2022-S2 (2 aides) : pas 3
    assert r.loc["2022-S1", "n_cible"] == 2 and r.loc["2022-S1", "y_finance"] == 0
    # 2021-S2 ne figure pas (2 retards requis) ; 2022-S2 vise 2023-S1 (4 aides) ; 2023-S1 vise 2023-S2 (0)
    assert r.loc["2022-S2", "y_finance"] == 1 and r.loc["2023-S1", "y_finance"] == 0
    # dernière ligne : cible inconnue
    assert np.isnan(r.loc["2024-S2", "y_finance"])
    # y_hausse : montant 2022-S2 comparé à la moyenne de 2022-S1 et 2021-S2, × 1,10
    m = lambda n: sum(100.0 * (k + 1) for k in range(n))
    assert r.loc["2022-S1", "y_hausse"] == float(m(2) > (m(5) + m(1)) / 2 * 1.10)
    # changer une aide de 2023-S2 ne change ni la cible ni les variables de 2022-S1
    b = a.copy()
    b.loc[b["aide_id"].str.startswith("2023-S2"), "montant_eur"] = 1e9
    rb = cells.build(b, _panel, date(2024, 12, 31), reglages=PAR).set_index("periode")
    pd.testing.assert_series_equal(r.loc["2022-S1"], rb.loc["2022-S1"], check_names=False)


def test_cells_features_respect_as_of():
    a = _aides([1, 1, 5, 2, 4, 3, 3, 3], PERIODES)
    as_of = date(2023, 12, 31)
    c1 = cells.build(a, _panel, as_of, reglages=PAR)
    futur = a[a["date_octroi"] > pd.Timestamp(as_of)]
    assert len(futur) > 0
    b = a.copy()
    b.loc[futur.index, "montant_eur"] = 7e9      # modifier le futur ne change rien
    b.loc[futur.index, "naf"] = "01.11Z"
    c2 = cells.build(b, _panel, as_of, reglages=PAR)
    pd.testing.assert_frame_equal(c1.reset_index(drop=True), c2.reset_index(drop=True))
    assert c1["periode"].max() == "2023-S2" and c1.attrs["fin"] == cells.idx_depuis_texte("2023-S2")
    assert np.isnan(c1[c1["periode"] == "2023-S2"]["y_finance"]).all()   # 2024-S1 non observée
    # signaux : S1 → information de l'année précédente, S2 → de l'année
    r = c1.set_index("periode")
    assert r.loc["2023-S1", "s_budget"] == pytest.approx(0.2) and r.loc["2023-S2", "s_budget"] == pytest.approx(0.3)


def test_section_from_naf():
    assert cells.section_naf("62.01Z") == "J" and cells.section_naf("01.11Z") == "A"
    assert cells.section_naf("35.11Z") == "D" and cells.section_naf("84.11Z") == "O"
    assert cells.section_naf("99.00Z") == "U" and cells.section_naf("47.11B") == "G"
    assert cells.section_naf("10.11Z") == "C" and cells.section_naf("33.12Z") == "C" and cells.section_naf("36.00Z") == "E"
    assert cells.section_naf("00.00Z") == "inconnue"


def test_inconnue_kept():
    a = pd.concat([_aides([3] * 8, PERIODES, naf="62.01Z"),
                   _aides([2] * 8, PERIODES, naf=None, cat=None, famille="energie")], ignore_index=True)
    a.loc[a["naf"].isna(), "naf"] = np.nan
    c = cells.build(a, _panel, date(2024, 12, 31), reglages=PAR)
    assert ((c["section_naf"] == "inconnue") & (c["categorie"] == "inconnue")).any()
    assert c.attrs["n_aides"] == len(a)                          # aucune aide jetée
    ligne = c[(c["section_naf"] == "inconnue") & (c["periode"] == "2022-S1")].iloc[0]
    assert ligne["sec_inconnue"] == 1.0 and ligne["cat_inconnue"] == 1.0 and ligne["fam_energie"] == 1.0


def test_annual_source_goes_to_s2():
    a = _aides([4] * 8, PERIODES)
    a["date_octroi"] = pd.NaT                                   # source sans date : année seule
    c = cells.build(a, _panel, date(2024, 12, 31), reglages=PAR).set_index("periode")
    # toutes les aides d'une année tombent en S2 : S1 vaut 0, S2 vaut les 8 aides de l'année
    assert c.loc["2022-S2", "n_l1"] == 0 and c.loc["2022-S2", "n_l0"] == pytest.approx(np.log1p(8))


def test_activites_aggregate_sections():
    from frstrat.forecast import activites
    par = {**PAR, "bootstrap": {"n": 3, "quantiles": [0.1, 0.9], "graine": 0}, "activites": {"min_aides_division": 5},
           "suggestion": {"forte_p_bas": 0.7, "probable_p": 0.5}}
    a = pd.concat([_aides([4] * 8, PERIODES, naf="62.01Z", cat="PME"), _aides([4] * 8, PERIODES, naf="62.02A", cat="ETI"),
                   _aides([1] * 8, PERIODES, naf="01.11Z", cat="PME")], ignore_index=True)
    c = cells.build(a, _panel, date(2024, 12, 31), reglages=PAR)
    cles = c[c["periode"] == "2024-S2"][["famille", "section_naf", "categorie"]].reset_index(drop=True)
    n = len(cles)
    P = np.column_stack([np.full(n, 0.5), np.full(n, 0.5)])
    meta = {"cibles": {"y_finance": {"final": {"modele": "frequence"}, "choix": {},
                                      "candidats": {"frequence": {"metriques": {"auc": 0.6}}}}},
            "horizons": {"prochains_6_mois": {"horizon_valide": True, "n_pas_propagation": 1},
                         "2027": {"horizon_valide": False, "n_pas_propagation": 3}}}
    Ph = np.column_stack([np.full(n, 0.8), np.full(n, 0.8)])
    res = {"fin": c.attrs["fin"], "horizons": ["prochains_6_mois", "2027"], "cles": cles,
           "point": {"y_finance": P, "y_hausse": Ph}, "draws": {"y_finance": np.stack([P] * 3), "y_hausse": np.stack([Ph] * 3)},
           "meta": meta}
    t = activites.agreger(a, c, res, date(2024, 12, 31), par)
    s = t[(t["niveau"] == "section") & (t["code"] == "J")].set_index("horizon")
    assert s.loc["prochains_6_mois", "p_finance"] == pytest.approx(1 - 0.5 ** 2)      # 2 cellules (PME, ETI)
    assert s.loc["prochains_6_mois", "n_cellules"] == 2
    assert s.loc["prochains_6_mois", "n_aides_historique"] == 64 and "siren" not in " ".join(t.columns).lower()
    assert s.loc["prochains_6_mois", "p_hausse"] == pytest.approx(1 - 0.2 ** 2)
    assert s.loc["prochains_6_mois", "suggestion"] == "Forte probabilité" and bool(s.loc["prochains_6_mois", "horizon_valide"])
    assert not bool(s.loc["2027", "horizon_valide"])
    assert (t["niveau"] == "division").any() and t["p_bas"].le(t["p_finance"] + 1e-12).all()


def test_inconnue_not_recommendable_in_activites():
    from frstrat.forecast import activites
    par = {**PAR, "bootstrap": {"n": 2, "quantiles": [0.1, 0.9], "graine": 0}, "activites": {"min_aides_division": 5},
           "suggestion": {"forte_p_bas": 0.7, "probable_p": 0.5, "quasi_certain_p_bas": 0.95}}
    a = pd.concat([_aides([4] * 8, PERIODES, naf="62.01Z"), _aides([4] * 8, PERIODES, naf=None, cat=None)],
                  ignore_index=True)
    c = cells.build(a, _panel, date(2024, 12, 31), reglages=PAR)
    cles = c[c["periode"] == "2024-S2"][["famille", "section_naf", "categorie"]].reset_index(drop=True)
    P = np.full((len(cles), 1), 0.9)
    meta = {"cibles": {"y_finance": {"final": {"modele": "frequence"}, "choix": {},
                                      "candidats": {"frequence": {"metriques": {"auc": 0.6}}}}},
            "horizons": {"prochains_6_mois": {"horizon_valide": True, "n_pas_propagation": 1}}}
    res = {"fin": c.attrs["fin"], "horizons": ["prochains_6_mois"], "cles": cles,
           "point": {"y_finance": P, "y_hausse": P}, "draws": {"y_finance": np.stack([P] * 2), "y_hausse": np.stack([P] * 2)},
           "meta": meta}
    t = activites.agreger(a, c, res, date(2024, 12, 31), par)
    s = t[t["niveau"] == "section"].set_index("code")
    assert not s.loc["inconnue", "recommandable"] and s.loc["inconnue", "raison_non_recommandable"]
    assert s.loc["J", "recommandable"] and s.loc["J", "rang_recommande"] == 1 and np.isnan(s.loc["inconnue", "rang_recommande"])
