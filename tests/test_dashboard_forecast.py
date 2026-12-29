"""Tableau de bord des prévisions (J6) : fonctions de données et de graphes, testées sur de petits jeux."""
import json
import re

import pandas as pd
import pytest

from eustrat.app import dashboard_forecast as db
from eustrat.forecast.coverage import GROUP_NEW

NAN = float("nan")


def _fc():
    rows = [
        # priority_id, rang, tendance, groupe, publiés, actuel, central
        ("P01", 1, "hausse", "financée", True, 4e6, 5e6),
        ("P02", 2, "hausse", "financée", False, 2e6, 3e6),
        ("P03", 3, "stable", "financée", True, 6e6, 6e6),
        ("P04", 4, "baisse", "financée", True, 8e6, 5e6),
        ("P05", 5, "baisse", "financée", False, 3e6, 1e6),
        ("P06", None, None, GROUP_NEW, True, 0.0, 7e6),
        ("P07", None, None, "sans aide ni appel programmé", False, 0.0, NAN),
    ]
    df = pd.DataFrame(rows, columns=["priority_id", "rang", "tendance", "groupe", "appels_annee_suivante_publies",
                                     "budget_actuel", "budget_central"])
    other = df.assign(horizon="2028-2034", tendance="hausse")          # l'autre horizon ne compte pas
    return pd.concat([df.assign(horizon="2027-2028"), other], ignore_index=True).assign(
        rang=lambda d: d.rang.astype("Int64"))


def _meta():
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 75}
    return {
        "modele": "C", "tendances_affichees": True, "mention_exploratoire": "test exploratoire : déjà connu",
        "backtest_2026": m(.93, .85, .88),
        "references_2026": {"stabilite": m(0, .27, .27), "prolongement": m(-.1, .2, .31),
                            "retour_moyenne": m(.1, .35, .29)},
        "couverture_annee_suivante": {
            "production": {"annee_suivante": 2027, "part": .24,
                           "par_programme": {"HORIZON": {"appels_connus_eur": 1.7e9, "aides_12_mois_eur": 5.6e9,
                                                         "part": .3},
                                             "LIFE": {"appels_connus_eur": 0.0, "aides_12_mois_eur": .3e9,
                                                      "part": 0.0}}},
            "plis": [{"cible": 2022, "usage": "validation hors pli", "part": .76, "spearman_C": .86},
                     {"cible": 2026, "usage": "mesure", "part": .61, "spearman_C": .93}],
            "sous_tous_les_plis": True},
    }


def _spec(chart) -> str:
    return json.dumps(chart.to_dict(), ensure_ascii=False)


# --- 1. Chiffres clés -----------------------------------------------------------------------------------------

def test_key_counts_shown():
    k = db.key_counts(_fc(), shown=True)
    assert k == {"financees": 5, "hausse": 2, "forte_hausse": 0, "stable": 1, "baisse": 2, "baisse_non_publiee": 1,
                 "nouvelles": 1}


def test_key_counts_hidden_has_no_trend():
    k = db.key_counts(_fc(), shown=False)
    assert k == {"financees": 5, "nouvelles": 1}


# --- 2. Fiabilité -----------------------------------------------------------------------------------------------

def test_coverage_frame_reads_folds_and_production():
    f = db.coverage_frame(_meta())
    assert f.libelle.tolist() == ["2022", "2026 (mesure)", "2027 (aujourd'hui)"]
    assert f.part.tolist() == [.76, .61, .24]
    assert f.production.tolist() == [False, False, True]
    assert f.spearman_C.iloc[:2].tolist() == [.86, .93] and pd.isna(f.spearman_C.iloc[2])
    assert f.part_txt.tolist() == ["76 %", "61 %", "24 %"]
    assert f.corr_txt.iloc[0] == "0,86"


@pytest.mark.parametrize("meta", [{}, {"couverture_annee_suivante": {"production": {"part": .2}}},
                                  {"couverture_annee_suivante": {"plis": [], "production": {"part": .2}}}])
def test_coverage_frame_missing_returns_none(meta):
    assert db.coverage_frame(meta) is None


def test_coverage_chart_distinguishes_production():
    s = _spec(db.coverage_chart(db.coverage_frame(_meta()), "light"))
    assert "production" in s and db.EMPH["light"][1] in s and db.EMPH["light"][0] in s


# --- 3. Modèle face aux références ------------------------------------------------------------------------------

def test_model_vs_refs_frame_top_level_keys():
    f = db.model_vs_refs_frame(_meta())
    assert set(f.mesure) == set(db.MEASURES.values()) and len(f) == 12
    mod = f[f.retenu]
    assert set(mod.serie) == {"Modèle retenu (C)"}
    assert mod.set_index("mesure").valeur[db.MEASURES["tendance_exacte"]] == .88
    assert "Stabilité" in set(f.serie)


def test_model_vs_refs_frame_falls_back_to_backtest():
    m = lambda s: {"spearman_croissance": s, "precision_top20_hausse": .5, "tendance_exacte": .5}
    meta = {"backtest": {"modele_retenu": "B", "mesure_2026": {"modeles": {"B": m(.4)},
                                                               "references": {"stabilite": m(0)}}}}
    f = db.model_vs_refs_frame(meta)
    assert set(f.serie) == {"Modèle retenu (B)", "Stabilité"} and len(f) == 6
    assert db.model_vs_refs_frame({}) is None


# --- 4. Tendances par domaine -----------------------------------------------------------------------------------

def test_trends_by_domain_counts_and_unknown_domain():
    domains = {"P01": "Énergie", "P02": "Énergie", "P03": "Santé", "P04": "Santé"}     # P05 sans domaine
    f = db.trends_by_domain(_fc(), domains, shown=True)
    got = {(r.domaine, r.categorie): r.n for r in f.itertuples()}
    assert got == {("Énergie", db.TREND_CATS[0]): 2, ("Santé", db.TREND_CATS[1]): 1, ("Santé", db.TREND_CATS[2]): 1,
                   ("Autre", db.TREND_CATS[3]): 1}
    assert not f.domaine.isna().any()


def test_trends_by_domain_hidden_counts_only():
    f = db.trends_by_domain(_fc(), {"P01": "Énergie"}, shown=False)
    assert dict(zip(f.domaine, f.n)) == {"Autre": 4, "Énergie": 1} and "categorie" not in f


# --- 5. Premières priorités -------------------------------------------------------------------------------------

def test_top_priorities_excludes_new_and_missing_central():
    fc = _fc()
    fc.loc[(fc.priority_id == "P02") & (fc.horizon == "2027-2028"), "budget_central"] = NAN
    f = db.top_priorities(fc, {"P01": "Hydrogène"}, n=3, shown=True)
    assert f.priorite.unique().tolist() == ["P01 Hydrogène", "P03", "P04"]
    assert set(f.serie) == set(db.AMOUNT_SERIES)
    assert len(f) == 6


def test_top_priorities_hidden_has_current_aid_only():
    f = db.top_priorities(_fc(), {}, n=2, shown=False)
    assert f.priorite.tolist() == ["P01", "P02"] and set(f.serie) == {db.AMOUNT_SERIES[0]}
    assert f.montant.tolist() == [4e6, 2e6]


# --- 6. Par programme -------------------------------------------------------------------------------------------

def test_programme_frame():
    f = db.programme_frame(_meta())
    assert set(f.programme) == {"Horizon Europe", "LIFE"}
    h = f[f.programme == "Horizon Europe"].set_index("serie").montant
    assert h["Aides des 12 derniers mois"] == 5.6e9 and h["Appels connus pour 2027"] == 1.7e9
    assert f.programme.iloc[0] == "Horizon Europe"                       # trié par aides décroissantes
    assert db.programme_frame({}) is None


# --- 7. Types d'entreprises -------------------------------------------------------------------------------------

def test_targets_by_type_excludes_countries():
    opp = pd.DataFrame({"segment": ["pme", "pme", "FR", "ue13", "habitue", "pme"],
                        "quadrant": ["priorité d'action"] * 4 + ["secondaire", "priorité d'action"],
                        "horizon": ["2027-2028"] * 5 + ["2028-2034"]})
    f = db.targets_by_type(opp)
    assert dict(zip(f.segment, f.n)) == {"PME": 2, "Entreprises de l'UE-13": 1}
    assert not any(len(s) == 2 for s in f.segment)


@pytest.mark.parametrize("opp", [pd.DataFrame(), pd.DataFrame({"segment": ["pme"], "quadrant": ["secondaire"],
                                                                "horizon": ["2027-2028"]})])
def test_targets_by_type_empty_returns_none(opp):
    assert db.targets_by_type(opp) is None


# --- Contraintes transversales ----------------------------------------------------------------------------------

def _all_charts(shown: bool, mode: str = "light"):
    fc, meta = _fc(), _meta()
    opp = pd.DataFrame({"segment": ["pme"], "quadrant": ["priorité d'action"], "horizon": ["2027-2028"]})
    return [db.coverage_chart(db.coverage_frame(meta), mode),
            db.model_vs_refs_chart(db.model_vs_refs_frame(meta), mode),
            db.trends_chart(db.trends_by_domain(fc, {}, shown), mode),
            db.top_chart(db.top_priorities(fc, {}, 15, shown), mode),
            db.programme_chart(db.programme_frame(meta), mode),
            db.targets_chart(db.targets_by_type(opp), mode)]


@pytest.mark.parametrize("shown", [True, False])
def test_dashboard_never_sums_predicted_amounts(shown):
    for ch in _all_charts(shown):
        s = _spec(ch)
        assert '"sum"' not in s and "joinaggregate" not in s
    top = _spec(db.top_chart(db.top_priorities(_fc(), {}, 15, shown), "light"))
    assert '"stack"' not in top or '"stack": null' in top                 # montants jamais empilés
    k = db.key_counts(_fc(), shown)
    assert all(isinstance(v, int) for v in k.values())                  # des comptes, jamais des montants


def test_dashboard_hidden_mode_no_trends():
    """Éléments 1, 4 et 5 (spec) : ni tendance ni montant prévu ; 2, 3, 6 et 7 restent inchangés."""
    fc = _fc()
    for ch in (db.trends_chart(db.trends_by_domain(fc, {}, False), "light"),
               db.top_chart(db.top_priorities(fc, {}, 15, False), "light")):
        s = _spec(ch).lower()
        assert "hausse" not in s and "baisse" not in s and "stable" not in s and "budget_central" not in s
        assert db.AMOUNT_SERIES[1].lower() not in s
        assert "5000000" not in s and "5e6" not in s                     # montant prévu de P01 absent des données
    assert not {"hausse", "stable", "baisse", "baisse_non_publiee"} & set(db.key_counts(fc, False))


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_charts_have_tooltips_and_mode_palette(mode):
    for ch in _all_charts(True, mode):
        assert "tooltip" in _spec(ch)
    assert db.TRENDS[mode][0] in _spec(_all_charts(True, mode)[2])


# --- Correctifs de relecture (passe finale) ---------------------------------------------------------------------

def _fc_strong():
    """Jeu avec une « forte hausse » (produite par forecast/run.py quand le quartile haut croît de plus de 25 %)."""
    fc = _fc()
    fc.loc[(fc.priority_id == "P01") & (fc.horizon == "2027-2028"), "tendance"] = "forte hausse"
    return fc


def test_forte_hausse_counted_in_hausse_tile():
    k = db.key_counts(_fc_strong(), shown=True)
    assert k["hausse"] == 2 and k["forte_hausse"] == 1
    assert k["hausse"] + k["stable"] + k["baisse"] == k["financees"]


def test_forte_hausse_in_domain_chart_and_sum_invariant():
    fc = _fc_strong()
    f = db.trends_by_domain(fc, {"P01": "Énergie"}, shown=True)
    assert f[(f.domaine == "Énergie")].set_index("categorie").n[db.TREND_CATS[0]] == 1
    assert int(f.n.sum()) == db.key_counts(fc, shown=True)["financees"]


def test_top_priorities_carries_high_bound_in_tooltip_and_table():
    fc = _fc().assign(budget_haut=lambda d: d.budget_central * 6.7)
    f = db.top_priorities(fc, {}, n=2, shown=True)
    assert f.haut_txt.notna().all() and "33,5" in f.haut_txt.iloc[0]
    assert "Haut de fourchette" in _spec(db.top_chart(f, "light"))
    t = db.top_table(f, shown=True)
    assert t.columns.tolist() == ["Rang", "Priorité", *db.AMOUNT_SERIES, "Haut de fourchette"]
    hidden = db.top_priorities(fc, {}, n=2, shown=False)
    assert "haut" not in hidden and "Haut de fourchette" not in db.top_table(hidden, shown=False)


def test_top_table_affiche_part_publiee_et_remarque():
    """Tableau équivalent du graphe 5 : couverture de l'an prochain des programmes financeurs (κ_i) et remarque, comme la page."""
    from eustrat.forecast.coverage import REMARQUE_COUVERTURE_C
    fc = _fc().assign(couverture_priorite=.9, modele="C", non_classee=False)
    fc.loc[fc.priority_id == "P02", "couverture_priorite"] = .2
    f = db.top_priorities(fc, {}, n=5, shown=True)
    t = db.top_table(f, shown=True).set_index("Priorité")
    assert "Couverture de l'an prochain des programmes financeurs" in t and "Remarque" in t
    low = t.loc[[i for i in t.index if i.startswith("P02")][0]]
    assert low["Couverture de l'an prochain des programmes financeurs"].replace("\xa0", " ") == "20 %" and low["Remarque"] == REMARQUE_COUVERTURE_C
    assert (t.drop(index=[i for i in t.index if i.startswith("P02")]).Remarque == "").all()


def _oklab(h: str):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c]
    l, m, s = [(.4122214708 * r + .5363325363 * g + .0514459929 * b) ** (1 / 3),
               (.2119034982 * r + .6806995451 * g + .1073969566 * b) ** (1 / 3),
               (.0883024619 * r + .2817188376 * g + .6299787005 * b) ** (1 / 3)]
    return (.2104542553 * l + .7936177850 * m - .0040720468 * s, 1.9779984951 * l - 2.4285922050 * m + .4505937099 * s,
            .0259040371 * l + .7827717662 * m - .8086757660 * s)


def _lum(h: str) -> float:
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * r + .7152 * g + .0722 * b


def test_pair_dark_is_well_separated_on_dark_paper():
    """Haltères en mode sombre : les deux nuances nettement distinctes (ΔE OKLab ×100 ≥ 17, contre 15,5 avant),
    chacune à 3:1 au moins sur le fond paper et sur la surface sombres, lumière dans la bande sombre."""
    from eustrat.app import ui
    a, b = db.PAIR["dark"]
    de = 100 * sum((x - y) ** 2 for x, y in zip(_oklab(a), _oklab(b))) ** .5
    assert de >= 17
    for bg in (ui.TOKENS["dark"]["paper"], ui.TOKENS["dark"]["surface"]):
        for c in (a, b):
            assert (_lum(c) + .05) / (_lum(bg) + .05) >= 3
    assert all(.48 <= _oklab(c)[0] <= .70 for c in (a, b))


# --- Libellés de position (spec 2026-12-06-j6-libelles-position) ------------------------------------------------

def test_position_labels_in_dashboard_legend_title_and_note():
    """Légende du graphe 4, titre et note : position relative, plus « hausse » ni « baisse » ; couleurs inchangées."""
    from eustrat.forecast.coverage import NON_CLASSEE, NOT_PUBLISHED
    assert db.TREND_CATS == ["Mieux ou très bien placée", "Dans la moyenne", "Moins bien placée",
                             NOT_PUBLISHED[0].upper() + NOT_PUBLISHED[1:], NON_CLASSEE[0].upper() + NON_CLASSEE[1:]]
    assert db.TITLES[4] == "Positions par domaine"
    assert "« mieux placée »" in db.TREND_NOTE and "hausse" not in db.TREND_NOTE.lower()
    s = _spec(db.trends_chart(db.trends_by_domain(_fc_strong(), {}, True), "light"))
    assert "hausse" not in s.lower() and "baisse" not in s.lower() and '"title": "Position"' in s
    assert db.TRENDS["light"][:4] == ["#2A5FC0", "#878E9C", "#B84420", "#EA9471"]
    assert len(db.TRENDS["light"]) == len(db.TRENDS["dark"]) == len(db.TREND_CATS)


def test_position_legend_wraps_on_two_columns():
    """Le libellé « Moins bien placée (appels de l'an prochain non publiés) » est long : légende sur deux colonnes,
    sinon la dernière entrée est coupée à droite (capture du 10/12/2026)."""
    d = db.trends_chart(db.trends_by_domain(_fc(), {}, True), "light").to_dict()
    assert d["encoding"]["color"]["legend"]["columns"] == 2


def test_targets_by_type_ignore_hors_prevision():
    opp = pd.DataFrame({"segment": ["pme", "pme", "pme"], "horizon": ["2027-2028"] * 3,
                        "quadrant": ["priorité d'action", "priorité d'action", "hors prévision"]})
    f = db.targets_by_type(opp)
    assert dict(zip(f.code, f.n)) == {"pme": 2}


# --- J7 : couverture par priorité, non classées, C et R par pli ---------------------------------------------------

def test_top_priorities_exclut_non_classees():
    fc = _fc().assign(non_classee=False, couverture_priorite=.8)
    fc.loc[(fc.priority_id == "P01") & (fc.horizon == "2027-2028"), ["non_classee", "rang"]] = [True, pd.NA]
    f = db.top_priorities(fc, {}, n=5, shown=True)
    assert "P01" not in set(f.priorite) and f.priorite.nunique() == 4
    assert db.non_classees(fc).priority_id.tolist() == ["P01"]


def test_coverage_frame_c_et_r():
    meta = _meta()
    meta["couverture_annee_suivante"]["plis"][0]["spearman_R"] = .9
    f = db.coverage_frame(meta)
    assert f.spearman_R.iloc[0] == .9 and pd.isna(f.spearman_R.iloc[1]) and pd.isna(f.spearman_R.iloc[2])
    assert f.corr_R_txt.tolist() == ["0,90", "sans objet", "sans objet"]
    s = _spec(db.coverage_chart(f, "light"))
    assert '"R"' in s and '"C"' in s


def test_coverage_frame_sans_r_ne_montre_que_c():
    f = db.coverage_frame(_meta())
    assert f.spearman_R.isna().all() and '"R"' not in _spec(db.coverage_chart(f, "light"))


def test_trend_cat_c_classe_avec_remarque_pas_de_tuile_non_classees():
    """Modèle C amendé : κ_i < 0,5 ne crée plus de catégorie « non classée » ; la priorité garde sa position."""
    fc = _fc().assign(couverture_priorite=.8, non_classee=False, modele="C")
    fc.loc[fc.priority_id == "P05", "couverture_priorite"] = .1
    k = db.key_counts(fc, shown=True)
    assert "non_classees" not in k and db.non_classees(fc).empty
    assert db._trend_cat("baisse", False, .1, "C") == db.TREND_CATS[3]
    assert db._trend_cat("hausse", True, .1, "C") == db.TREND_CATS[0]
    assert db._trend_cat("baisse", False, .1, "R") == db.TREND_CATS[2]
    assert db.TREND_CATS[4] not in set(db._cats(db._funded(fc)))


def test_tableaux_dashboard_tolerent_meta_reduit():
    assert db.coverage_frame({"backtest": {"modele_retenu": "C"}}) is None
    assert db.model_vs_refs_frame({"backtest": {"modele_retenu": "C"}}) is None
    assert db.programme_frame({"backtest": {}}) is None


def test_couleur_non_classee_contraste_et_distincte():
    from eustrat.app import ui
    for mode in ("light", "dark"):
        c = db.TRENDS[mode][4]
        bg = ui.TOKENS[mode]["paper"]
        hi, lo = max(_lum(c), _lum(bg)), min(_lum(c), _lum(bg))
        assert (hi + .05) / (lo + .05) >= 3
        assert c not in db.TRENDS[mode][:4]


def test_f3_tableau_remarque_vide_si_not_published():
    """P05 : baisse sans appel publié (position NOT_PUBLISHED), κ_i = 0,2 : pas de remarque redondante."""
    fc = _fc().assign(couverture_priorite=.2, modele="C", non_classee=False)
    f = db.top_priorities(fc, {}, n=5, shown=True)
    t = db.top_table(f, shown=True).set_index("Priorité")
    p5 = t.loc[[i for i in t.index if i.startswith("P05")][0]]
    p1 = t.loc[[i for i in t.index if i.startswith("P01")][0]]
    assert p5["Remarque"] == "" and p1["Remarque"] != ""


# --- 8. Causalité (H-38) ----------------------------------------------------------------------------------------

def _causal():
    d = lambda e, v, b, h, n, s="estimé": {"delai": e, "effet": v, "bas": b, "haut": h, "n_traites": n, "statut": s}
    return {"delais": [d(-3, .01, -.2, .2, 15), d(-2, -.02, -.2, .1, 25), d(-1, 0.0, 0.0, 0.0, 34, "0 par construction"),
                       d(0, .1, -.1, .3, 34), d(1, .2, -.05, .5, 29), d(2, None, None, None, 0, "non estimable")],
            "effet_apres": {"effet": .14, "bas": -.02, "haut": .33, "n_traites": 34},
            "decision": {"decision": "effet non démontré", "texte": "effet non démontré : intervalle de l'effet après contenant 0"},
            "placebos": {"p": .21}, "controle_effets_fixes": {"coefficients": {"0": .12}},
            "variante": {"calculee": False, "adoptee": False}}


def test_causal_frame_et_non_estimable():
    f = db.causal_frame(_causal())
    assert f.libelle.tolist() == ["−3", "−2", "−1", "0", "+1", "+2"] and f.statut.iloc[-1] == "non estimable"
    assert f.columns.tolist() == ["delai", "libelle", "effet", "bas", "haut", "n_traites", "statut"]
    assert f[["effet", "bas", "haut"]].iloc[-1].isna().all()          # jamais 0 à la place d'un effet absent
    assert db.causal_frame({}) is None
    assert db.causal_frame({"etat": "règle écrite ; rien n'est calculé"}) is None


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_causal_chart_infobulles(mode):
    spec = _spec(db.causal_chart(db.causal_frame(_causal()), mode))
    assert "tooltip" in spec and "Priorités traitées" in spec and db.EMPH[mode][1] in spec


def test_causal_chart_aucun_point_pour_un_effet_absent():
    spec = db.causal_chart(db.causal_frame(_causal()), "light").to_dict()
    marks = 0
    for layer in spec["layer"]:
        data = spec["datasets"][(layer.get("data") or spec.get("data"))["name"]]
        if layer["mark"]["type"] == "point":
            assert [r["delai"] for r in data] == [-3, -2, -1, 0, 1] and all(r["effet"] is not None for r in data)
            marks += 1
        if layer["mark"]["type"] == "text":                                  # trou étiqueté, hors de l'échelle y
            assert [r["delai"] for r in data] == [2] and "value" in layer["encoding"]["y"]
            assert layer["encoding"]["text"]["value"] == "non estimable"
            marks += 1
    assert marks == 2


def test_causal_lines_mention_sans_hausse():
    from eustrat.forecast.causalite import MENTION_CAUSALE
    from eustrat.forecast.causalite_run import MENTION_SCORE
    lines = db.causal_lines(_causal())
    assert MENTION_CAUSALE in lines and not any(re.search(r"hauss|baiss", l, re.I) for l in lines)
    assert MENTION_SCORE not in lines and lines[1] == _causal()["decision"]["texte"]


def test_data_causalite(tmp_path, monkeypatch):
    from eustrat.app import data
    monkeypatch.setattr(data, "forecast_dir", lambda: None)
    assert data.causalite() == {}
    monkeypatch.setattr(data, "forecast_dir", lambda: tmp_path)
    assert data.causalite() == {}
    (tmp_path / "causalite.json").write_text(json.dumps(_causal()), encoding="utf-8")
    assert data.causalite() == _causal()
