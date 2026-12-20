"""Tests du banc de test temporel, des références naïves et du modèle A (Task 7)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import backtest, baselines, grid
from frstrat.forecast.backtest import metriques, mase
from frstrat.panel import SIGNAUX

ANNEES = [2022, 2023, 2024, 2025, 2026]


def _panel_synth(as_of: date, n=300, seed=0, graine_signaux=None, bornes=None):
    """Panel synthétique : croissance de l'année y+1 = 0,4 × (s_budget(y) − 0,5) ; les autres signaux sont du bruit.
    Les montants ne dépendent pas de as_of ; seul `complete` en dépend (année <= année(as_of) − 1)."""
    rng = np.random.default_rng(seed)
    sig = {s: rng.uniform(0, 1, (n, len(ANNEES))) for s in SIGNAUX}
    sig["s_reglementation"][:] = np.nan
    sig["s_programmation"][:] = np.nan
    m = np.zeros((n, len(ANNEES)))
    m[:, 0] = rng.uniform(100, 1000, n)
    for k in range(1, len(ANNEES)):
        m[:, k] = m[:, k - 1] * (1 + 0.4 * (sig["s_budget"][:, k - 1] - 0.5))
    rows = []
    for i in range(n):
        for k, an in enumerate(ANNEES):
            rows.append({"dispositif_id": f"d{i:03d}", "annee": an, "famille": "f", "source_principale": "ademe",
                         "montant": m[i, k], "n_aides": 1, "n_beneficiaires": 1,
                         "complete": an <= as_of.year - 1, **{s: sig[s][i, k] for s in SIGNAUX}})
    return pd.DataFrame(rows)


def _builder(appels=None, **kw):
    def b(as_of):
        if appels is not None:
            appels.append(as_of)
        return _panel_synth(as_of, **kw)
    return b


REF = date(2026, 12, 14)


def test_origins_respect_as_of():
    appels = []
    origs, ign = backtest.origins(_builder(appels), [2024, 2025], as_of_reference=REF)
    assert [o.cible for o in origs] == [2024, 2025] and ign == []
    assert [o.as_of for o in origs] == [date(2024, 1, 1), date(2025, 1, 1)]
    for o in origs:
        # aucune ligne d'année > cible − 1 dans l'apprentissage, et toutes sont complètes
        assert o.apprentissage["annee"].max() == o.cible - 1
        assert o.apprentissage["complete"].all()
        assert o.as_of in appels
        # le panel d'origine ne déclare complète aucune année postérieure à as_of
        assert not o.panel[o.panel["annee"] > o.cible - 1]["complete"].any()


def test_origins_refuse_panel_qui_fuit():
    def fuit(as_of):
        p = _panel_synth(as_of, n=5)
        p["complete"] = True if as_of.year < 2026 else p["complete"]
        return p
    with pytest.raises(ValueError, match="Fuite"):
        backtest.origins(fuit, [2024], as_of_reference=REF)


def test_backtest_skips_incomplete_target():
    origs, ign = backtest.origins(_builder(), [2024, 2026], as_of_reference=REF)
    assert [o.cible for o in origs] == [2024]
    assert ign[0]["cible"] == 2026 and "incomplète" in ign[0]["raison"]
    res = backtest.run(_builder(n=60), [2024, 2025, 2026], as_of_reference=REF)
    assert res["cibles"] == [2024, 2025] and res["ignorees"][0]["cible"] == 2026


def test_baselines():
    p = pd.DataFrame({"dispositif_id": "x", "annee": [2022, 2023, 2024, 2025], "montant": [100.0, 200.0, 400.0, 800.0],
                      "complete": [True, True, True, False], **{s: 0.5 for s in SIGNAUX}})
    pers = baselines.persistance(p, 2024).iloc[0]
    assert pers["central"] == 400.0 and pers["n_hist"] == 3
    cm = baselines.croissance_moyenne(p, 2024).iloc[0]
    assert cm["central"] == pytest.approx(800.0)                       # taux géométrique 2
    assert baselines.croissance_moyenne(p, 2024, h=2).iloc[0]["central"] == pytest.approx(1600.0)
    # l'année incomplète (2025) n'est jamais lue
    assert baselines.persistance(p, 2025).empty
    assert baselines.frequence_historique([1, 0, 0, 1, 1, 0, 0, 0]) == pytest.approx(0.375)


def test_score_redistributes_na_weight():
    s = pd.DataFrame({"s_tendance": [0.8, 0.8, np.nan], "s_budget": [0.2, np.nan, np.nan]})
    sc = grid.score(s, {"s_tendance": 0.5, "s_budget": 0.5})
    assert sc[0] == pytest.approx(0.5)
    assert sc[1] == pytest.approx(0.8)           # poids du signal manquant redistribué
    assert np.isnan(sc[2])
    assert grid.score(s, {"s_tendance": 0.0, "s_budget": 0.0}).isna().all()


def test_tendance_thresholds():
    assert grid.tendance(0.16) == "forte hausse"
    assert grid.tendance(0.0) == "stable"
    assert grid.tendance(0.05) == "hausse" and grid.tendance(-0.05) == "baisse" and grid.tendance(-0.2) == "forte baisse"


def test_forecast_new_dispositif_untested():
    rows = []
    for an, m in [(2022, 100.0), (2023, 120.0), (2024, 140.0)]:
        rows.append(("vieux", an, m))
    rows.append(("nouveau", 2024, 50.0))
    p = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant"])
    for an in (2022, 2023):
        p = pd.concat([p, pd.DataFrame([{"dispositif_id": "nouveau", "annee": an, "montant": 0.0}])])
    p["complete"] = True
    for s in SIGNAUX:
        p[s] = 0.5
    erreurs = pd.Series(np.linspace(-0.2, 0.3, 20))
    f = grid.forecast(p, {"s_tendance": 1.0}, 2024, horizons=[2025, 2026], erreurs=erreurs)
    nv, vx = f[f["dispositif_id"] == "nouveau"], f[f["dispositif_id"] == "vieux"]
    assert not nv["teste"].any() and nv["montant_bas"].isna().all() and nv["montant_haut"].isna().all()
    assert vx["teste"].all() and vx["montant_bas"].notna().all()
    # fourchette élargie par √h
    h1, h2 = vx[vx["horizon"] == 2025].iloc[0], vx[vx["horizon"] == 2026].iloc[0]
    assert (h2["montant_haut"] / h2["montant_central"] - 1) == pytest.approx((h1["montant_haut"] / h1["montant_central"] - 1) * np.sqrt(2))


def test_mase_definition():
    # historique 10, 20, 40 -> écart absolu moyen 15 ; prévu 30, réel 40 -> erreur 10 : MASE = 10 / 15
    assert mase([10.0], [15.0]) == pytest.approx(10 / 15)
    df = pd.DataFrame({"dernier": [40.0, 100.0], "central": [30.0, 90.0], "reel": [40.0, 100.0], "hist_mad": [15.0, 5.0]})
    assert metriques(df)["mase"] == pytest.approx(((10 + 10) / 2) / ((15 + 5) / 2))
    h = baselines.historique(pd.DataFrame({"dispositif_id": "x", "annee": [2022, 2023, 2024], "montant": [10.0, 20.0, 40.0],
                                          "complete": True, **{s: 0.5 for s in SIGNAUX}}), 2024)
    assert h.iloc[0]["hist_mad"] == pytest.approx(15.0)


def test_backtest_recovers_known_weights():
    origs, _ = backtest.origins(_builder(), [2024, 2025], as_of_reference=REF)
    r = backtest.regler_grille(origs)
    assert r["poids"]["s_budget"] == max(r["poids"].values())
    assert r["poids"]["s_budget"] > 0.5
    assert sum(r["poids"].values()) == pytest.approx(1.0)
    # signaux entièrement manquants : poids 0, et signalés
    assert r["poids"]["s_reglementation"] == 0 and "s_reglementation" in r["signaux_inactifs"]
    assert all(w >= 0.05 - 1e-9 for s, w in r["poids"].items() if s not in r["signaux_inactifs"])
    assert 0.3 <= r["a"] <= 0.5


def test_run_serialisable_et_bat_reference(tmp_path):
    import json
    res = backtest.run(_builder(n=120), [2024, 2025], as_of_reference=REF)
    for nom in ("persistance", "croissance_moyenne", "grille_A", "grille_A_causale"):
        assert set(res["modeles"][nom]["par_origine"]) == {2024, 2025}
        assert "moyenne" in res["modeles"][nom]
    assert res["modeles"]["grille_A"]["bat_reference"] is True      # le signal est réel sur ces données
    chemin = backtest.ecrire(res, tmp_path / "b.json")
    assert json.loads(chemin.read_text(encoding="utf-8"))["cibles"] == [2024, 2025]


def test_metriques_proba():
    y = np.array([1, 1, 0, 0, 1, 0])
    p = np.array([0.9, 0.8, 0.2, 0.3, 0.6, 0.1])
    m = backtest.metriques_proba(y, p)
    assert m["auc"] == 1.0 and m["brier"] == pytest.approx(np.mean((p - y) ** 2))


def test_premiere_origine_configurable():
    """HF-91 : `premiere_origine` écarte (sans les compter comme ignorées) les cibles antérieures."""
    par = {**backtest.load_reglages(), "annees_cible": [2023, 2024, 2025], "premiere_origine": 2025}
    origs, ign = backtest.origins(_builder(), None, as_of_reference=REF, reglages=par)
    assert [o.cible for o in origs] == [2025] and ign == []
    par["premiere_origine"] = None
    origs, _ = backtest.origins(_builder(), None, as_of_reference=REF, reglages=par)
    assert [o.cible for o in origs] == [2023, 2024, 2025]
