"""Tests du panel dispositif × année (signaux, année incomplète, fuite d'information)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat import panel

REFS = [
    {"id": "d_innov", "nom": "Innovation", "famille": "innovation", "operateur": "X", "programmes_lfi": ["190"],
     "debut": None, "fin": None, "regles": []},
    {"id": "d_innov2", "nom": "Innovation 2", "famille": "innovation", "operateur": "X", "programmes_lfi": ["191"],
     "debut": None, "fin": None, "regles": []},
    {"id": "d_ener", "nom": "Énergie", "famille": "energie", "operateur": "X", "programmes_lfi": [],
     "debut": None, "fin": None, "regles": []},
    {"id": "d_eu", "nom": "Horizon", "famille": "recherche", "operateur": "CE", "programmes_lfi": [],
     "debut": None, "fin": None, "regles": []},
]
REGL_PARAMS = {"annees": [2022, 2023, 2024, 2025, 2026], "exclure_sources": ["minimis"],
               "complete": {"ademe": 2025, "cordis_fr": 2025, "scdl_subventions": 2023},
               "plf_publication": {"mois": 10, "jour": 1}, "duree_effet_annees": 3,
               "echelle_reglementation": 4, "sources_europeennes": ["cordis_fr"], "q1_dir": "inexistant"}
INDIC = [{"id": "ind.a", "familles": ["innovation"], "sens": 1, "justification": "x"}]


def _aides(rows):
    d = pd.DataFrame(rows, columns=["dispositif_id", "source", "annee", "montant_eur", "siren"])
    d["aide_id"] = [f"a{i}" for i in range(len(d))]
    return d


def _aides_std():
    rows = []
    for ann, m in [(2022, 100.0), (2023, 200.0), (2024, 400.0), (2025, 800.0), (2026, 50.0)]:
        rows.append(("d_innov", "ademe", ann, m, "111111111"))
        rows.append(("d_innov2", "ademe", ann, 1000.0 - m, "222222222"))
        rows.append(("d_ener", "ademe", ann, 10.0 * (ann - 2021), "333333333"))
    return _aides(rows)


def _contexte(valeurs, ind="ind.a"):
    return pd.DataFrame({"indicateur_id": ind, "annee": list(valeurs), "valeur": list(valeurs.values())})


def _budget(cp_par_annee, prog="190"):
    return pd.DataFrame({"programme": prog, "annee": list(cp_par_annee), "etape": "PLF",
                         "ae_eur": list(cp_par_annee.values()), "cp_eur": list(cp_par_annee.values())})


def _build(aides=None, contexte=None, budget=None, regl=None, as_of=date(2026, 12, 14), **kw):
    kw.setdefault("indicateurs", INDIC)
    kw.setdefault("europe", {})
    kw.setdefault("reglages", REGL_PARAMS)
    return panel.build(aides if aides is not None else _aides_std(),
                       contexte if contexte is not None else _contexte({2020: 1.0, 2021: 2.0, 2022: 3.0}),
                       budget if budget is not None else _budget({2024: 100.0, 2025: 110.0}),
                       regl if regl is not None else [], REFS, as_of, **kw)


SIGNAUX = ["s_tendance", "s_budget", "s_reglementation", "s_contexte", "s_programmation", "s_europe"]


def test_panel_columns_and_grid():
    p = _build()
    assert {"dispositif_id", "annee", "famille", "source_principale", "montant", "n_aides", "n_beneficiaires",
            "complete", *SIGNAUX} <= set(p.columns)
    assert len(p) == 3 * 5                      # d_eu sans aide : absent ; une ligne par dispositif × année
    assert p["s_programmation"].isna().all()
    l = p[(p.dispositif_id == "d_innov") & (p.annee == 2025)].iloc[0]
    assert l.montant == 800.0 and l.n_aides == 1 and l.n_beneficiaires == 1


def test_panel_marks_incomplete_year():
    # ademe complète jusqu'en 2025 ; scdl jusqu'en 2023 ; as_of=2026-12-14 -> 2026 incomplète
    rows = [("d_innov", "ademe", a, 100.0, "111111111") for a in range(2022, 2027)]
    rows += [("d_ener", "scdl_subventions", a, 50.0, "333333333") for a in range(2022, 2027)]
    p = _build(aides=_aides(rows))
    c = p.set_index(["dispositif_id", "annee"])["complete"]
    assert c[("d_innov", 2025)] and not c[("d_innov", 2026)]
    assert c[("d_ener", 2023)] and not c[("d_ener", 2024)]
    # as_of borne aussi : année > as_of.year - 1 incomplète
    p2 = _build(aides=_aides(rows), as_of=date(2024, 12, 31))
    c2 = p2.set_index(["dispositif_id", "annee"])["complete"]
    assert c2[("d_innov", 2023)] and not c2[("d_innov", 2024)]


def test_incomplete_year_is_not_read_as_decline():
    # la chute 2026 (50 contre 800) ne doit pas faire baisser la tendance : années incomplètes exclues
    p = _build()
    p25 = p[(p.dispositif_id == "d_innov") & (p.annee == 2025)]["s_tendance"].iloc[0]
    p26 = p[(p.dispositif_id == "d_innov") & (p.annee == 2026)]["s_tendance"].iloc[0]
    assert p25 == p26


def test_tendance_na_with_less_than_two_complete_years():
    p = _build(as_of=date(2023, 12, 31))        # seule 2022 complète
    assert p["s_tendance"].isna().all()


def test_tendance_ranks_growth_above_decline():
    p = _build()
    t = p[p.annee == 2025].set_index("dispositif_id")["s_tendance"]
    assert t["d_innov"] > t["d_innov2"]         # d_innov croît, d_innov2 décroît


def test_signals_in_unit_interval():
    regl = [{"date": date(2023, 5, 1), "dispositif_id": "d_innov", "type": "renforcement", "effet": 2,
             "source_url": "https://www.economie.gouv.fr/x", "citation": "c"}]
    p = _build(regl=regl, budget=pd.concat([_budget({2024: 100.0, 2025: 130.0}),
                                            _budget({2024: 100.0, 2025: 60.0}, "191")]))
    for s in SIGNAUX:
        v = p[s].dropna()
        assert ((v >= 0) & (v <= 1)).all(), s
    assert p["s_budget"].notna().any() and p["s_reglementation"].notna().any()


def test_contexte_sens_inverts():
    hausse = _contexte({2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 4.0, 2024: 5.0, 2025: 6.0})
    a = _build(contexte=hausse, indicateurs=[{"id": "ind.a", "familles": ["innovation", "energie"], "sens": 1}],
               ).query("annee == 2025").set_index("dispositif_id")["s_contexte"]
    b = _build(contexte=hausse, indicateurs=[{"id": "ind.a", "familles": ["innovation"], "sens": 1},
                                             {"id": "ind.b", "familles": ["energie"], "sens": 1}],
               ).query("annee == 2025").set_index("dispositif_id")["s_contexte"]
    # ind.b absent du contexte : énergie sans valeur
    assert b["d_ener"] != b["d_ener"]
    # l'indicateur en hausse oriente +1 : innovation au-dessus (ou égale) ; avec -1, strictement l'inverse
    plus = _build(contexte=pd.concat([hausse, _contexte({2024: 5.0, 2025: 2.0}, "ind.c").assign(valeur=[5.0, 2.0])]),
                  indicateurs=[{"id": "ind.a", "familles": ["innovation"], "sens": 1},
                               {"id": "ind.c", "familles": ["energie"], "sens": 1}]
                  ).query("annee == 2025").set_index("dispositif_id")["s_contexte"]
    moins = _build(contexte=pd.concat([hausse, _contexte({2024: 5.0, 2025: 2.0}, "ind.c").assign(valeur=[5.0, 2.0])]),
                   indicateurs=[{"id": "ind.a", "familles": ["innovation"], "sens": 1},
                                {"id": "ind.c", "familles": ["energie"], "sens": -1}]
                   ).query("annee == 2025").set_index("dispositif_id")["s_contexte"]
    assert plus["d_innov"] > plus["d_ener"]      # ind.c baisse, sens +1 : énergie plus bas
    assert moins["d_ener"] > moins["d_innov"]    # sens -1 : la baisse devient un signal haussier
    assert a["d_innov"] == a["d_innov2"]         # même famille, même signal


def test_contexte_published_by_as_of():
    # la valeur 2025 n'est réputée publiée qu'à partir de 2026 : à as_of=2024-12-31, non utilisée
    c = _contexte({2021: 1.0, 2022: 2.0, 2023: 3.0, 2024: 100.0, 2025: 1000.0})
    ind = [{"id": "ind.a", "familles": ["innovation"], "sens": 1}, {"id": "ind.z", "familles": ["energie"], "sens": 1}]
    cz = pd.concat([c, _contexte({2021: 10.0, 2022: 9.0, 2023: 8.0, 2024: 7.0, 2025: 6.0}, "ind.z")])
    a = _build(contexte=cz, indicateurs=ind, as_of=date(2024, 12, 31))
    b = _build(contexte=cz[~cz["annee"].isin([2024, 2025])], indicateurs=ind, as_of=date(2024, 12, 31))
    assert a["s_contexte"].fillna(-1).tolist() == b["s_contexte"].fillna(-1).tolist()


def test_signals_respect_as_of():
    base_regl = [{"date": date(2023, 5, 1), "dispositif_id": "d_innov", "type": "renforcement", "effet": 1,
                  "source_url": "https://www.economie.gouv.fr/x", "citation": "c"}]
    futur = base_regl + [{"date": date(2025, 3, 1), "dispositif_id": "d_innov", "type": "suppression",
                          "effet": -2, "source_url": "https://www.legifrance.gouv.fr/x", "citation": "c"}]
    b0 = _budget({2024: 100.0, 2025: 110.0})
    b1 = pd.concat([b0, _budget({2026: 500.0})])          # PLF 2026, publié le 2025-10-01
    ctx1 = _contexte({2021: 1.0, 2022: 2.0, 2023: 3.0, 2024: 4.0})
    ctx2 = pd.concat([ctx1, _contexte({2025: 99.0, 2026: 5.0})])
    kw = dict(as_of=date(2024, 12, 31))
    p0 = _build(regl=base_regl, budget=b0, contexte=ctx1, **kw)
    p1 = _build(regl=futur, budget=b1, contexte=ctx2, **kw)
    pd.testing.assert_frame_equal(p0[SIGNAUX], p1[SIGNAUX])
    # et la version publiée après as_of change bien les signaux quand as_of avance
    p2 = _build(regl=futur, budget=b1, contexte=ctx2, as_of=date(2026, 12, 14))
    assert not p2["s_reglementation"].equals(p0["s_reglementation"])


def test_budget_plf_publication_date():
    # le PLF 2025 est publié le 2024-10-01 : absent la veille, présent le jour même
    b = _budget({2024: 100.0, 2025: 150.0})
    avant = _build(budget=b, as_of=date(2024, 9, 30))
    jour = _build(budget=b, as_of=date(2024, 10, 1))
    assert avant["s_budget"].isna().all()                # un seul PLF publié : pas de variation
    assert jour["s_budget"].notna().any()
    assert panel.date_publication_plf(2025, REGL_PARAMS["plf_publication"]) == date(2024, 10, 1)


def test_budget_na_without_programme():
    p = _build()
    assert p[p.dispositif_id == "d_ener"]["s_budget"].isna().all()    # aucun programme lié


def test_budget_variation_orders_signal():
    b = pd.concat([_budget({2024: 100.0, 2025: 130.0}), _budget({2024: 100.0, 2025: 60.0}, "191")])
    p = _build(budget=b, as_of=date(2026, 12, 14))
    s = p[p.annee == 2025].set_index("dispositif_id")["s_budget"]
    assert s["d_innov"] > s["d_innov2"]


def test_reglementation_na_when_empty_and_active_window():
    assert _build()["s_reglementation"].isna().all()
    regl = [{"date": date(2022, 1, 1), "dispositif_id": "d_innov", "type": "creation", "effet": 2,
             "source_url": "https://www.economie.gouv.fr/x", "citation": "c"}]
    p = _build(regl=regl).set_index(["dispositif_id", "annee"])["s_reglementation"]
    assert p[("d_innov", 2023)] > 0.5
    assert p[("d_innov", 2026)] == 0.5          # effet expiré après 3 ans (2022-01-01 + 3 ans < 2026-12-31)
    assert p[("d_ener", 2023)] == 0.5


def _q1(tmp_path, nom, budget_a, budget_b):
    d = tmp_path / nom
    d.mkdir(parents=True)
    pd.DataFrame({"priority_id": ["P1", "P2"], "domain_fr": ["Recherche et innovation", "Énergie"],
                  "budget_weighted_eur": [budget_a, budget_b]}).to_parquet(d / "priorities_summary.parquet")


def test_europe_na_before_version(tmp_path):
    _q1(tmp_path, "2026-12", 300.0, 100.0)
    par = dict(REGL_PARAMS, q1_dir=str(tmp_path))
    rows = [("d_eu", "cordis_fr", a, 100.0 + a, "111111111") for a in range(2022, 2027)]
    rows += [("d_ener", "cordis_fr", a, 50.0, "222222222") for a in range(2022, 2027)]
    rows2 = rows + [("d_innov", "ademe", a, 10.0, "333333333") for a in range(2022, 2027)]
    eur = {"recherche": ["Recherche et innovation"], "energie": ["Énergie"]}
    avant = _build(aides=_aides(rows2), europe=eur, reglages=par, as_of=date(2024, 12, 31))
    assert avant["s_europe"].isna().all()
    apres = _build(aides=_aides(rows2), europe=eur, reglages=par, as_of=date(2026, 12, 31))
    s = apres.query("annee == 2026").set_index("dispositif_id")["s_europe"]
    assert s["d_eu"] > s["d_ener"]               # 300/400 contre 100/400, rang centile
    assert s["d_innov"] != s["d_innov"]          # dispositif non européen : NA
    avant_mois = _build(aides=_aides(rows2), europe=eur, reglages=par, as_of=date(2026, 11, 30))
    assert avant_mois["s_europe"].isna().all()   # version 2026-12 postérieure à as_of


def test_minimis_exclu():
    rows = [("d_innov", "ademe", 2024, 100.0, "111111111"), ("d_ener", "minimis", 2026, 5e6, "222222222"),
            ("autre:minimis", "minimis", 2026, 5e6, "222222222")]
    p = _build(aides=_aides(rows))
    assert set(p["dispositif_id"]) == {"d_innov"}


def test_autre_source_est_une_ligne():
    rows = [("autre:ademe", "ademe", a, 10.0, "111111111") for a in range(2022, 2026)]
    p = _build(aides=_aides(rows))
    assert set(p["dispositif_id"]) == {"autre:ademe"} and set(p["famille"]) == {"autre"}


def test_principal_source_is_largest_amount():
    rows = [("d_innov", "cordis_fr", 2022, 10.0, "111111111"), ("d_innov", "ademe", 2022, 90.0, "222222222")]
    p = _build(aides=_aides(rows))
    assert set(p["source_principale"]) == {"ademe"}


def test_load_reglementation_rejects_invalid(tmp_path):
    f = tmp_path / "r.yaml"
    f.write_text("- {date: 2025-03-01, dispositif_id: d, type: creation, effet: 1, source_url: 'http://x', "
                 "citation: ''}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="citation|source_url"):
        panel.load_reglementation(f)


def test_reglementation_yaml_du_depot_est_valide():
    assert isinstance(panel.load_reglementation(), list)


# --- Historique allongé (HF-91) : début du panel configurable, années en rupture exclues de l'apprentissage ----------
def test_annees_du_panel_derivees_de_annee_debut_et_fin():
    par = {k: v for k, v in REGL_PARAMS.items() if k != "annees"}
    par.update(annee_debut=2019, annee_fin=2026)
    assert panel.annees_du_panel(par) == list(range(2019, 2027))
    assert panel.annees_du_panel(REGL_PARAMS) == [2022, 2023, 2024, 2025, 2026]       # liste explicite prioritaire


def test_annee_en_rupture_exclue_de_l_apprentissage():
    par = dict(REGL_PARAMS, annees_exclues={"ademe": [2022]})
    p = _build(reglages=par)
    ligne = p[(p["dispositif_id"] == "d_innov") & (p["annee"] == 2022)].iloc[0]
    assert not ligne["complete"] and ligne["montant"] == 100.0           # le montant reste affiché, mais n'apprend pas
    assert p[(p["dispositif_id"] == "d_innov") & (p["annee"] == 2023)]["complete"].iloc[0]


def test_annees_avant_la_premiere_publication_de_la_source_non_observees():
    # HF-101 : fonds_vert ne publie qu'à partir de 2024 ; 2022-2023 ne sont pas des zéros observés
    rows = [("d_innov", "ademe", a, 100.0, "111111111") for a in range(2022, 2027)]
    rows += [("d_ener", "fonds_vert", a, 50.0, "333333333") for a in (2024, 2025)]
    regl = {**REGL_PARAMS, "debut_par_source": "auto"}
    c = _build(aides=_aides(rows), reglages=regl).set_index(["dispositif_id", "annee"])["complete"]
    assert not c[("d_ener", 2022)] and not c[("d_ener", 2023)] and c[("d_ener", 2024)]
    assert c[("d_innov", 2022)]
    c0 = _build(aides=_aides(rows)).set_index(["dispositif_id", "annee"])["complete"]   # sans le réglage : ancien comportement
    assert c0[("d_ener", 2022)]


def test_etalement_montants_repartis_comptes_a_la_signature():
    # HF-99 : montant étalé sur 2023-2024 ; l'aide reste comptée en 2023
    d = _aides([("d_innov", "cordis_fr", 2023, 730.0, "111111111"), ("d_innov2", "ademe", 2023, 10.0, "222222222")])
    d["date_octroi"] = pd.to_datetime(["2023-01-01", "2023-01-01"])
    d["date_debut"] = pd.to_datetime(["2023-01-01", None])
    d["date_fin"] = pd.to_datetime(["2024-12-31", None])
    regl = {**REGL_PARAMS, "etalement": {"sources": ["cordis_fr"]}}
    p = _build(aides=d, reglages=regl).set_index(["dispositif_id", "annee"])
    assert p.loc[("d_innov", 2023), "montant"] == pytest.approx(730.0 * 365 / 731)      # 2024 bissextile
    assert p.loc[("d_innov", 2024), "montant"] == pytest.approx(730.0 * 366 / 731)
    assert p.loc[("d_innov", 2023), "n_aides"] == 1 and p.loc[("d_innov", 2024), "n_aides"] == 0


def _raccord():
    lignes = [("d_eu", "cordis_h2020", an, 100.0, "111111111") for an in range(2016, 2022)]
    lignes += [("d_eu", "cordis_fr", an, 10.0, "111111111") for an in range(2021, 2026)]
    lignes += [("d_innov", "cordis_h2020", an, 10.0, "222222222") for an in range(2016, 2022)]
    return _aides(lignes)


REGL_RACCORD = {**REGL_PARAMS, "annees": list(range(2016, 2027)), "debut_par_source": "auto",
                "complete": {"cordis_h2020": 2020, "cordis_fr": 2025}, "annees_exclues": {"cordis_fr": [2021]}}


def test_serie_raccordee_complete_si_une_de_ses_sources_l_est():
    c = _build(aides=_raccord(), reglages=REGL_RACCORD).set_index(["dispositif_id", "annee"])["complete"]
    assert [an for an in range(2016, 2027) if c[("d_eu", an)]] == [2016, 2017, 2018, 2019, 2020, 2022, 2023, 2024, 2025]
    assert [an for an in range(2016, 2027) if c[("d_innov", an)]] == [2016, 2017, 2018, 2019, 2020]   # source unique


def test_censure_a_gauche_des_sources_etalees():
    d = _raccord()
    h = d["source"] == "cordis_h2020"
    d["date_debut"] = pd.to_datetime(d["annee"].astype(str) + "-01-01").where(h)
    d["date_fin"] = pd.to_datetime((d["annee"] + 2).astype(str) + "-07-01").where(h)      # 2,5 ans : arrondi à 3
    par = {**REGL_RACCORD, "etalement": {"sources": ["cordis_h2020"]}, "censure_a_gauche": {"sources": ["cordis_h2020"]}}
    assert panel.debut_non_censure(d, par) == {"cordis_h2020": 2019}
    assert panel.debut_non_censure(d, {**par, "etalement": {"sources": []}}) == {}        # seulement si étalée
    c = _build(aides=d, reglages=par).set_index(["dispositif_id", "annee"])["complete"]
    assert [an for an in range(2016, 2027) if c[("d_eu", an)]] == [2019, 2020, 2022, 2023, 2024, 2025]
    assert [an for an in range(2016, 2027) if c[("d_innov", an)]] == [2019, 2020]


def test_raccord_sans_effet_sur_les_autres_dispositifs_du_panel_reel(monkeypatch):
    from frstrat import dispositifs
    from frstrat.collecte import lecture
    try:
        brut = lecture.load_aides_series()
    except FileNotFoundError:
        pytest.skip("pas de collecte locale")
    refs = dispositifs.load()
    a = dispositifs.assign(brut, refs)
    refs = dispositifs.etendre(refs, a)
    vide_c = pd.DataFrame(columns=["indicateur_id", "annee", "valeur"])
    masque = lambda: panel.build(a, vide_c, pd.DataFrame(), [], refs, date(2026, 12, 28), indicateurs=[], europe={}
                                 ).set_index(["dispositif_id", "annee"])["complete"]
    avec = masque()
    monkeypatch.setattr(panel, "SOURCE_RACCORDEE", "aucune")
    sans = masque()
    change = set(avec[avec != sans].index.get_level_values("dispositif_id"))
    src = a.groupby("dispositif_id")["source"].agg(lambda s: set(s.astype(str)))
    raccordes = {d for d, s in src.items() if "cordis_h2020" in s and len(s) > 1}
    assert change and change <= raccordes
