"""Tests des scénarios 2027-2029 (Task 9) : chocs sur les entrées, modèle retenu ajusté une fois, central = publié."""
import hashlib
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat import panel as panel_mod
from frstrat.config import CONFIG, PROCESSED
from frstrat.forecast import models, scenarios

AS_OF = date(2026, 12, 14)
ANNEES = [2022, 2023, 2024, 2025, 2026]
N = 8
FAMILLES = ["A"] * 4 + ["B"] * 4


def _entrees(seed=0) -> dict:
    """Huit dispositifs, deux familles, cinq années, trois PLF, un indicateur par famille (sens + et -)."""
    rng = np.random.default_rng(seed)
    refs = [{"id": f"d{i}", "famille": FAMILLES[i], "programmes_lfi": [f"P{i}"]} for i in range(N)]
    refs.append({"id": "cir", "famille": "A", "programmes_lfi": []})      # sans données : absent du panel
    lignes = []
    for i in range(N):
        for k, an in enumerate(ANNEES):
            lignes.append({"dispositif_id": f"d{i}", "annee": an, "source": "ademe", "siren": f"{i:09d}",
                           "montant_eur": 1e5 * (i + 1) * (1 + 0.1 * k) * rng.uniform(0.8, 1.2)})
    ctx = []
    for iid, base in (("ind.a", 100.0), ("ind.b", 50.0)):
        for k, an in enumerate(range(2018, 2027)):
            ctx.append({"indicateur_id": iid, "annee": an, "valeur": base * (1 + 0.03 * k) * rng.uniform(0.97, 1.03)})
    ctx += [{"indicateur_id": "pib.libre", "annee": an, "valeur": 1000.0 + 20 * k} for k, an in enumerate(range(2018, 2026))]
    bud = [{"programme": f"P{i}", "annee": n, "etape": "PLF", "ae_eur": 1.0,
            "cp_eur": 1e6 * (i + 1) * rng.uniform(0.8, 1.3), "source_url": "x"} for i in range(N) for n in (2023, 2024, 2025)]
    ind = [{"id": "ind.a", "familles": ["A"], "sens": 1}, {"id": "ind.b", "familles": ["B"], "sens": -1}]
    return {"aides": pd.DataFrame(lignes), "contexte": pd.DataFrame(ctx), "budget": pd.DataFrame(bud), "regl": [],
            "refs": refs, "as_of": AS_OF, "indicateurs": ind, "europe": {}, "reglages": panel_mod.load_reglages(),
            "version_collecte": "test"}


@pytest.fixture(scope="module")
def cfg():
    return scenarios.charger()


@pytest.fixture(scope="module")
def ent():
    return _entrees()


@pytest.fixture(scope="module")
def central(ent):
    return scenarios.panel_central(ent)


def _sc(cfg, sid):
    return next(s for s in cfg["scenarios"] if s["id"] == sid)


def test_config_scenarios_fournis(cfg):
    ids = [s["id"] for s in cfg["scenarios"]]
    assert ids == ["central", "rigueur_budgetaire", "reforme_cir", "ralentissement", "acceleration_transition", "plf_2027"]
    assert all(e["type"] in panel_mod.TYPES_REGL for s in cfg["scenarios"] for e in s["evenements"])


def test_rigueur_lowers_budget_signal(ent, cfg, central):
    p_c = central[0]
    p_s = scenarios.apply(ent, _sc(cfg, "rigueur_budgetaire"), central, cfg)
    by = scenarios.annee_base(p_c)
    a = p_c[p_c["annee"] == by].set_index("dispositif_id")["s_budget"]
    b = p_s[p_s["annee"] == by].set_index("dispositif_id")["s_budget"]
    assert a.notna().all()
    assert (b <= a + 1e-12).all() and (b < a - 1e-6).any()
    assert b.mean() < a.mean()
    assert ((b >= 0) & (b <= 1)).all()


def test_scenario_only_touches_last_year(ent, cfg, central):
    p_c = central[0]
    by = scenarios.annee_base(p_c)
    for sid in ("rigueur_budgetaire", "ralentissement", "acceleration_transition", "reforme_cir"):
        p_s = scenarios.apply(ent, _sc(cfg, sid), central, cfg)
        assert list(p_s.columns) == list(p_c.columns) and len(p_s) == len(p_c)
        pd.testing.assert_frame_equal(p_s[p_s["annee"] < by].reset_index(drop=True),
                                      p_c[p_c["annee"] < by].reset_index(drop=True), check_exact=True)
        # les montants et l'indicateur d'année complète ne sont jamais touchés
        pd.testing.assert_frame_equal(p_s[["dispositif_id", "annee", "montant", "complete"]],
                                      p_c[["dispositif_id", "annee", "montant", "complete"]])
    # et le scénario central ne change rien du tout
    pd.testing.assert_frame_equal(scenarios.apply(ent, _sc(cfg, "central"), central, cfg), p_c)


def test_choc_global_visible(ent, cfg, central):
    """Un choc uniforme sur toutes les entrées ne change aucun rang dans l'année : il doit pourtant être visible."""
    p_c = central[0]
    by = scenarios.annee_base(p_c)
    uniforme = {"id": "u", "nom": "u", "description": "u", "chocs_budget": {"suivis": -10},
                "chocs_indicateurs": {"ind.a": 20, "ind.b": -20}, "evenements": []}
    # rang naïf : panel recalculé avec les entrées choquées, rang centile dans l'année -> rien ne bouge
    ctx = scenarios._choquer_contexte(ent["contexte"], uniforme["chocs_indicateurs"], by, [])
    bud = scenarios._choquer_budget(ent["budget"], uniforme["chocs_budget"], ent["refs"], by, ent["as_of"],
                                    ent["reglages"], [])
    naif, _ = scenarios._construire(ent, ctx, bud, [])
    a = p_c[p_c["annee"] == by].set_index("dispositif_id")
    n = naif[naif["annee"] == by].set_index("dispositif_id")
    assert np.allclose(n["s_budget"], a["s_budget"])        # le rang naïf est aveugle au choc budgétaire uniforme
    # le rang historique le rend visible
    b = scenarios.apply(ent, uniforme, central, cfg)
    b = b[b["annee"] == by].set_index("dispositif_id")
    assert b["s_budget"].mean() < a["s_budget"].mean() - 0.05
    assert not np.allclose(b["s_contexte"], a["s_contexte"])
    # les prix des familles A (+20 %, sens +) et B (-20 %, sens -) montent le signal des deux familles
    assert b["s_contexte"].mean() > a["s_contexte"].mean()


def test_evenement_scenario_non_ecrit_dans_reglementation(ent, cfg, central):
    chemin = CONFIG / "reglementation.yaml"
    avant = hashlib.sha256(chemin.read_bytes()).hexdigest()
    sc = {"id": "ev", "nom": "ev", "description": "ev", "chocs_indicateurs": {}, "chocs_budget": {},
          "evenements": [{"dispositifs": ["cir", "d0"], "familles": ["B"], "type": "reduction", "effet": -1}]}
    evs = scenarios.evenements_scenario(sc, ent["refs"], 2025, cfg["evenement_libelle"])
    assert {e["dispositif_id"] for e in evs} == {"cir", "d0", "d4", "d5", "d6", "d7"}
    assert all("Hypothèse de scénario" in e["citation"] and e["scenario"] == "ev" for e in evs)
    p_s = scenarios.apply(ent, sc, central, cfg)
    s = p_s[p_s["annee"] == 2025].set_index("dispositif_id")["s_reglementation"]
    assert s["d0"] == pytest.approx(0.375) and s["d4"] == pytest.approx(0.375)
    assert s[["d1", "d2", "d3"]].isna().all()                # non ciblés : inchangés (manquants)
    assert hashlib.sha256(chemin.read_bytes()).hexdigest() == avant
    assert panel_mod.load_reglementation() == []
    assert ent["regl"] == []                                  # la liste d'entrée n'est pas modifiée


def test_modele_ajuste_une_fois_et_ne_reagit_pas_a_la_reglementation(ent, cfg, monkeypatch):
    appels = []
    vrai = models.creer
    monkeypatch.setattr(models, "creer", lambda *a, **k: appels.append(a) or vrai(*a, **k))
    choix = {"retenu": "ridge", "residus": list(np.linspace(-0.5, 0.5, 20)), "alpha": 0.2}
    res = scenarios.run_all(ent, choix, cfg)
    assert len(appels) == 1
    assert list(res.columns)[0] == "scenario_id" and res.columns[-1] == "ecart_vs_central"
    assert set(res["scenario_id"]) == {s["id"] for s in cfg["scenarios"]}
    cen = res[res["scenario_id"] == "central"]
    assert (cen["ecart_vs_central"].fillna(0) == 0).all()
    meta = res.attrs["meta"]["scenarios"]
    # s_reglementation est entièrement manquant à l'apprentissage : aucune réaction, et le dit
    e = res[res["scenario_id"] == "reforme_cir"]["ecart_vs_central"].abs().max()
    assert e == 0
    assert any("ne réagit pas" in n for n in meta["reforme_cir"]["notes"])
    # la rigueur budgétaire déplace s_budget, que ridge utilise : écart non nul
    assert res[res["scenario_id"] == "rigueur_budgetaire"]["ecart_vs_central"].abs().max() > 0
    # le PIB n'est relié à aucune famille ; les défaillances (ici absentes) n'ont pas d'entrée
    assert any("ne change aucun signal" in n or "absent du contexte" in n for n in meta["ralentissement"]["notes"])
    assert "par_famille" in res.attrs["meta"]["sensibilite"]["rigueur_budgetaire"]


@pytest.mark.skipif(not (PROCESSED / "forecast_dispositifs.parquet").exists()
                    or not (PROCESSED / "modeles_dispositifs.json").exists(),
                    reason="sorties de la Task 8a absentes (python -m frstrat.forecast.dispositifs)")
def test_central_equals_baseline():
    try:
        entrees = scenarios.charger_entrees()
    except Exception as e:      # pragma: no cover - données de collecte absentes
        pytest.skip(f"collecte absente : {e}")
    base = pd.read_parquet(PROCESSED / "forecast_dispositifs.parquet")
    with open(PROCESSED / "modeles_dispositifs.json", encoding="utf-8") as f:
        choix = json.load(f)["choix"]
    res = scenarios.run_all(entrees, choix)
    cen = res[res["scenario_id"] == "central"].drop(columns=["scenario_id", "effet_ml", "effet_structurel", "ecart_vs_central"]).reset_index(drop=True)
    ref = base[cen.columns].reset_index(drop=True)
    for d in (cen, ref):        # le parquet relit les listes en tableaux numpy
        d["top_variables"] = d["top_variables"].map(lambda v: list(v))
    pd.testing.assert_frame_equal(cen, ref, check_exact=True)
    assert (res[res["scenario_id"] == "central"]["ecart_vs_central"].fillna(0) == 0).all()


# ---------------------------------------------------------------------------------------------------------------
# Couche structurelle (HF-44)

def test_elasticite_budget(cfg):
    """Programme 380 −10 % : Fonds vert −10 % × élasticité directe (1,0) ; programme non direct : × 0,5."""
    from frstrat import dispositifs
    refs = dispositifs.load()
    bud = pd.DataFrame([{"programme": p, "annee": n, "etape": "PLF", "ae_eur": 1.0, "cp_eur": 1e6, "source_url": "x"}
                        for p in ("380", "181", "172") for n in (2023, 2024, 2025)])
    ent = {"refs": refs, "budget": bud, "as_of": AS_OF, "reglages": panel_mod.load_reglages()}
    el = cfg["elasticites"]["budget"]
    assert el["directe"] == 1.0 and el["defaut"] == 0.5 and "380" in el["programmes_directs"]
    ids = ["fv_territoires_industrie", "cir", "ademe_fonds_chaleur_reseaux"]
    sc = {"chocs_budget": {"380": -10}, "chocs_indicateurs": {}, "evenements": []}
    eff = scenarios.effets_structurels(ent, sc, ids, 2025, cfg)
    assert eff["fv_territoires_industrie"] == pytest.approx(-0.10 * el["directe"])
    assert eff["cir"] == 0 and eff["ademe_fonds_chaleur_reseaux"] == 0
    eff = scenarios.effets_structurels(ent, {**sc, "chocs_budget": {"172": -10}}, ids, 2025, cfg)
    assert eff["cir"] == pytest.approx(-0.10 * el["defaut"])         # programme 172, élasticité par défaut
    eff = scenarios.effets_structurels(ent, {**sc, "chocs_budget": {"suivis": -10}}, ids, 2025, cfg)
    assert eff["ademe_fonds_chaleur_reseaux"] == pytest.approx(-0.10)


def test_effet_ml_et_structurel_separes(ent, cfg):
    choix = {"retenu": "ridge", "residus": list(np.linspace(-0.5, 0.5, 20)), "alpha": 0.2}
    ev = {"id": "ev", "nom": "ev", "description": "ev", "chocs_indicateurs": {}, "chocs_budget": {},
          "evenements": [{"dispositifs": ["d0"], "type": "renforcement", "effet": 1}]}
    c2 = {**cfg, "scenarios": [_sc(cfg, "central"), _sc(cfg, "rigueur_budgetaire"), ev]}
    res = scenarios.executer(ent, choix, c2)[0]
    assert list(res.columns[-3:]) == ["effet_ml", "effet_structurel", "ecart_vs_central"]
    r = res[res["scenario_id"] == "rigueur_budgetaire"]
    assert r["effet_ml"].abs().max() > 0 and r["effet_structurel"].abs().max() > 0     # deux origines, distinctes
    assert np.allclose(r["effet_structurel"], -0.05)           # programmes non directs : 0,5 × (−10 %)
    assert np.allclose((1 + r["effet_ml"]) * (1 + r["effet_structurel"]) - 1, r["ecart_vs_central"], equal_nan=True)
    e = res[res["scenario_id"] == "ev"]
    assert (e["effet_ml"].fillna(0) == 0).all()                # le ridge ignore s_reglementation (manquant à l'apprentissage)
    d0 = e[e["dispositif_id"] == "d0"]
    assert np.allclose(d0["effet_structurel"], 0.15) and np.allclose(d0["ecart_vs_central"], 0.15)
    assert (e[e["dispositif_id"] != "d0"]["effet_structurel"] == 0).all()


def test_central_inchange(ent, cfg):
    choix = {"retenu": "ridge", "residus": list(np.linspace(-0.5, 0.5, 20)), "alpha": 0.2}
    res = scenarios.run_all(ent, choix, cfg)
    cen = res[res["scenario_id"] == "central"]
    assert (cen["effet_structurel"] == 0).all() and (cen["effet_ml"].fillna(0) == 0).all()
    assert (cen["ecart_vs_central"].fillna(0) == 0).all()
    # sans choc structurel (reforme_cir : cir absent), le montant du scénario est celui du central
    r = res[res["scenario_id"] == "reforme_cir"]
    np.testing.assert_array_equal(r["montant_central"].to_numpy(), cen["montant_central"].to_numpy())
    notes = " ".join(res.attrs["meta"]["scenarios"]["reforme_cir"]["notes"])
    assert "CIR/CII absents des données ouvertes par bénéficiaire" in notes


# ---- scénario « PLF 2027 » (HF-88) ---------------------------------------------------------------------------------

def _entrees_plf():
    vp = {"annee": 2027, "dispositifs": {
        "a": {"programmes": ["181"], "var_cp": 0.10, "perimetre": "subventions_operateurs", "cp_base": 100.0, "cp_cible": 110.0},
        "b": {"programmes": ["424"], "var_cp": 1.20, "perimetre": "subventions_operateurs", "cp_base": 50.0, "cp_cible": 110.0},
        "c": {"programmes": ["380"], "var_cp": None}, "d": {"programmes": ["386"], "var_cp": None}}}
    return {"refs": [], "variations_plf": vp}


def test_plf_2027_plafonne_et_sans_effet_si_variation_absente(cfg):
    sc = _sc(cfg, "plf_2027")
    d = scenarios.detail_plf(_entrees_plf(), sc, cfg)
    assert d["a"]["effet"] == pytest.approx(0.10) and not d["a"]["plafonnee"]
    assert d["b"]["var_brute"] == pytest.approx(1.20) and d["b"]["var_plafonnee"] == pytest.approx(0.30) and d["b"]["plafonnee"]
    assert d["c"]["effet"] is None and d["d"]["effet"] is None and d["c"]["raison"]
    eff = scenarios.effets_structurels(_entrees_plf(), sc, ["a", "b", "c", "d", "e"], 2025, cfg)
    assert eff["a"] == pytest.approx(0.10) and eff["b"] == pytest.approx(0.30) and eff[["c", "d", "e"]].abs().sum() == 0


def test_plf_2027_plafond_configurable(cfg):
    import copy
    c2 = copy.deepcopy(cfg)
    c2["elasticites"]["plf_2027"]["plafond"] = 0.5
    c2["elasticites"]["plf_2027"]["elasticite"] = 0.5
    d = scenarios.detail_plf(_entrees_plf(), _sc(c2, "plf_2027"), c2)
    assert d["b"]["var_plafonnee"] == pytest.approx(0.5) and d["b"]["effet"] == pytest.approx(0.25)


def test_plf_2027_absent_de_la_collecte_aucun_effet(cfg):
    ent = {"refs": [], "variations_plf": {}}
    assert scenarios.detail_plf(ent, _sc(cfg, "plf_2027"), cfg) == {}
    notes = []
    eff = scenarios.effets_structurels(ent, _sc(cfg, "plf_2027"), ["a"], 2025, cfg, notes)
    assert eff["a"] == 0 and any("budget_etat absente" in n for n in notes)


def test_config_plf_invalide_refusee(tmp_path, cfg):
    import copy, yaml
    c2 = copy.deepcopy(cfg)
    del c2["elasticites"]["plf_2027"]
    f = tmp_path / "s.yaml"
    f.write_text(yaml.safe_dump(c2, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ValueError, match="plf_2027"):
        scenarios.charger(f)
