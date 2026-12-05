"""Tests J6 (prévision) : aucun appel réseau ni modèle."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def test_history_calls_scope(tmp_path, monkeypatch):
    from eustrat.forecast import history
    from eustrat.config import RESULTS
    calls = pd.DataFrame({"topic_id": ["A", "B", "C"], "opening_date": ["2021-03-01", "2022-12-31", "2023-02-01"],
                          "description": ["x" * 300, "court", "x" * 300]})
    monkeypatch.setattr(history.ft, "collect_calls", lambda since, run=None: calls)
    seen = {}
    monkeypatch.setattr(history, "run_q1", lambda run, **k: seen.update(k) or {"meta": {}})
    monkeypatch.setattr(history, "PROCESSED", tmp_path)
    out = history.history_calls(SimpleNamespace(id="t"))
    assert out.topic_id.tolist() == ["A", "B"] and seen["calls"].topic_id.tolist() == ["A", "B"]
    assert seen["out_dir"] == history.HIST
    assert history.HIST not in (RESULTS / "q1" / "v1", RESULTS / "q1" / "2026-12")
    assert (tmp_path / "calls_2021_2022.parquet").exists()
    assert seen["calls"].has_text.tolist() == [True, False]          # colonnes attendues par run_q1
    assert seen["calls"].opening_year.tolist() == [2021, 2022] and (seen["calls"].window == "historique").all()


def _tax():
    return {"priorities": [{"priority_id": f"P0{i}", "name_en": f"n{i}", "description_en": f"d{i}"} for i in (1, 2)]}


def test_assign_never_creates_priority(monkeypatch):
    import numpy as np
    from eustrat.forecast import assign as A
    monkeypatch.setattr(A, "embed", lambda texts, kind="query": np.eye(max(len(texts), 2))[:len(texts), :2] + 0.1)

    def fake_batch(llm, items, **k):
        return {items[0][0]: {"decisions": [
            {"commitment_id": "c1", "priority_id": "P99", "reason": "x"},
            {"commitment_id": "c2", "priority_id": "none", "reason": "procédure"}]}}
    monkeypatch.setattr(A, "json_batch", fake_batch)
    c = pd.DataFrame({"commitment_id": ["c1", "c2"], "statement": ["a", "b"]})
    out = A.assign(c, _tax(), SimpleNamespace(id="t", record={"models": {}, "prompts": {}}, warn=print), llm=object())
    assert out.priority_id.isna().all()
    assert set(out.exclusion_reason) == {"hors taxonomie"}


def test_history_paths_isolated():
    import inspect
    from eustrat.config import CONFIG_DIR, PROCESSED
    from eustrat.corpus import collect, segment
    from eustrat.forecast import assign as A
    from eustrat.taxonomy import extract
    d = inspect.signature(collect.collect).parameters
    assert d["manifest_path"].default == PROCESSED / "corpus_manifest.parquet"
    assert d["candidates_csv"].default == CONFIG_DIR / "corpus_candidates.csv"
    assert inspect.signature(segment.segment_all).parameters["units_path"].default == PROCESSED / "corpus_units.parquet"
    assert inspect.signature(extract.extract_commitments).parameters["out_path"].default == PROCESSED / "commitments.parquet"
    for p in (A.HIST_PROCESSED, A.HIST_RESULTS):
        assert "historique" in p.parts


def test_parse_jsonstat():
    from eustrat.sources.eurostat import parse_jsonstat
    payload = {"id": ["geo", "time"], "size": [1, 3],
               "dimension": {"geo": {"category": {"index": {"EU27_2020": 0}}},
                             "time": {"category": {"index": {"2021": 0, "2022": 1, "2023": 2}}}},
               "value": {"0": 1.5, "1": 2.0}}
    assert list(parse_jsonstat(payload).itertuples(index=False, name=None)) == [(2021, 1.5), (2022, 2.0)]


def test_indicator_config():
    import json
    import yaml
    from eustrat.config import CONFIG_DIR, RESULTS
    cfg = yaml.safe_load((CONFIG_DIR / "forecast_indicators.yaml").read_text(encoding="utf-8"))
    domains = {p["domain_fr"] for p in json.loads((RESULTS / "taxonomy/v1/taxonomy.json").read_text())["priorities"]}
    ind = cfg["indicateurs"]
    assert {i["id"] for i in ind} == {"pib", "production_industrielle", "prix_electricite_industrie", "rd_pib",
                                      "chomage", "chomage_jeunes", "defense_pib", "dependance_energetique"}
    for i in ind:
        assert i["sens"] in (1, -1) and i["famille"] in ("économique", "social", "géopolitique")
        assert set(i["domaines"]) <= domains and i["domaines"]
    assert cfg["programmes_de_travail"]


def test_programmed_calls_window(monkeypatch):
    from eustrat.forecast import programme as P
    calls = pd.DataFrame({"topic_id": list("abcd"), "programme": ["HORIZON"] * 4, "description": ["x" * 300] * 4,
                          "opening_date": ["2026-06-01", "2027-01-15", "2028-02-01", "2029-01-01"],
                          "budget_eur": [1.0, 2.0, 3.0, 4.0]})
    monkeypatch.setattr(P.ft, "collect_calls", lambda since, run=None: calls)
    seen = {}
    monkeypatch.setattr(P, "run_q1", lambda run, calls=None, **k: seen.setdefault("ids", list(calls.topic_id))
                        and seen.setdefault("has_text", "has_text" in calls))
    monkeypatch.setattr(P, "_save", lambda df: None)
    out = P.programmed_calls(SimpleNamespace(id="t"))
    assert list(out.topic_id) == ["b", "c"] == seen["ids"] and seen["has_text"]
    assert list(out.columns) == ["topic_id", "programme", "opening_date", "budget_eur"]


def test_envelope_requires_quote(monkeypatch):
    from eustrat.forecast import programme as P
    units = pd.DataFrame({"doc_id": ["D", "D"], "unit_id": ["u1", "u2"],
                          "text": ["The European Competitiveness Fund shall have EUR 409 billion.", "Other text."]})

    def fake_batch(llm, items, **k):
        return {items[0][0]: {"envelopes": [
            {"unit_id": "u1", "instrument": "ECF", "amount_eur": 409e9,
             "quote": "The European Competitiveness Fund shall have EUR 409 billion"},
            {"unit_id": "u2", "instrument": "Horizon Europe", "amount_eur": 175e9,
             "quote": "Horizon Europe shall have EUR 175 billion"}]}}
    monkeypatch.setattr(P, "json_batch", fake_batch)
    run = SimpleNamespace(id="t", record={"models": {}, "prompts": {}}, warn=print)
    out = P.extract_envelopes(units, {"D": "MFF"}, run, llm=object()).set_index("instrument")
    assert out.loc["ECF", "amount_eur"] == 409e9 and out.loc["ECF", "statut"] == "chiffrée"
    assert out.loc["Horizon Europe", "amount_eur"] is None or pd.isna(out.loc["Horizon Europe", "amount_eur"])
    assert out.loc["Horizon Europe", "statut"] == "non chiffrée"


def test_envelope_accepts_bracketed_unit_id(monkeypatch):
    """Le prompt affiche « [id] texte » : le modèle renvoie parfois l'identifiant avec ses crochets."""
    from eustrat.forecast import programme as P
    units = pd.DataFrame({"doc_id": ["D"], "unit_id": ["D#0001"],
                          "text": ["The European Competitiveness Fund shall have EUR 409 billion."]})

    def fake_batch(llm, items, **k):
        return {items[0][0]: {"envelopes": [
            {"unit_id": "[D#0001]", "instrument": "ECF", "amount_eur": 409e9,
             "quote": "The European Competitiveness Fund shall have EUR 409 billion"}]}}
    monkeypatch.setattr(P, "json_batch", fake_batch)
    run = SimpleNamespace(id="t", record={"models": {}, "prompts": {}}, warn=print)
    out = P.extract_envelopes(units, {"D": "MFF"}, run, llm=object())
    row = out.iloc[0]
    assert row.statut == "chiffrée" and row.amount_eur == 409e9 and row.unit_id == "D#0001"


def test_commitment_accepts_bracketed_unit_id(monkeypatch, tmp_path):
    from eustrat.taxonomy import extract as X
    pd.DataFrame({"doc_id": ["D"], "unit_id": ["D#0001"],
                  "text": ["The Commission will propose a European Competitiveness Fund in 2025."]}
                 ).to_parquet(tmp_path / "u.parquet")
    pd.DataFrame({"doc_id": ["D"], "title": ["T"], "type": ["communication"], "date": ["2025-01-01"]}
                 ).to_parquet(tmp_path / "m.parquet")

    def fake_batch(llm, items, **k):
        return {items[0][0]: {"items": [
            {"unit_id": "[D#0001]", "kind": "commitment", "statement": "ECF", "theme": "industry",
             "quote": "The Commission will propose a European Competitiveness Fund"}]}}
    monkeypatch.setattr(X, "json_batch", fake_batch)
    run = SimpleNamespace(id="t", record={"models": {}, "prompts": {}}, warn=print, count=lambda *a: None)
    out = X.extract_commitments(run, llm=object(), units_path=tmp_path / "u.parquet",
                                manifest_path=tmp_path / "m.parquet", out_path=tmp_path / "c.parquet")
    assert len(out) == 1 and out.iloc[0].unit_id == "D#0001"


def _raw(asof_extra=True):
    from eustrat.forecast.signals import WEIGHTS  # noqa: F401  (module présent)
    com = pd.DataFrame({"priority_id": ["P1", "P1", "P2", "P1"], "doc_id": ["a", "b", "c", "z"],
                        "date": ["2023-03-01", "2023-09-01", "2022-06-01", "2024-05-01"],
                        "doc_type": ["communication", "programme_de_travail", "discours", "communication"]})
    links = pd.DataFrame({"topic_id": ["t1", "t2", "t3", "t9"], "priority_id": ["P1", "P2", "P1", "P2"],
                          "score": [0.8, 0.7, 0.9, 0.9], "category": ["décliné"] * 4,
                          "opening_date": ["2023-02-01", "2022-05-01", "2023-11-01", "2025-03-01"],
                          "budget_eur": [10e6, 5e6, 20e6, 99e6], "programme": ["HORIZON", "LIFE", "HORIZON", "EDF"],
                          "source": ["v1"] * 4})
    ctx = pd.DataFrame({"indicator": ["chomage"] * 6, "famille": ["social"] * 6,
                        "year": [2018, 2019, 2020, 2021, 2022, 2024], "value": [7.0, 6.8, 7.2, 7.0, 6.2, 5.9]})
    pri = pd.DataFrame({"priority_id": ["P1", "P2", "P3"],
                        "domain_fr": ["Emploi, droits sociaux, égalité et démocratie", "Énergie", "Énergie"]})
    cfg = {"indicateurs": [{"id": "chomage", "famille": "social", "sens": 1,
                            "domaines": ["Emploi, droits sociaux, égalité et démocratie"]}],
           "programmes_de_travail": {"EDF": [{"nom": "FED 2025", "adopte": "2025-04-01", "annees": [2025]}]}}
    raw = {"commitments": com, "links": links, "context": ctx, "priorities": pri, "config": cfg,
           "mff": pd.DataFrame(columns=["priority_id", "date"])}
    if not asof_extra:
        raw["commitments"] = com[com.date <= "2023-12-31"]
        raw["links"] = links[links.opening_date <= "2023-12-31"]
        raw["context"] = ctx[ctx.year <= 2023]
    return raw


def test_signals_no_leakage():
    from eustrat.forecast.signals import signals
    a = signals("2023-12-31", raw=_raw(True))
    b = signals("2023-12-31", raw=_raw(False))
    cols = [c for c in a.columns if c != "sources"]
    pd.testing.assert_frame_equal(a[cols], b[cols])
    for d in a.sources.iloc[0].values():
        assert d is None or d <= "2023-12-31"


def test_signals_empty_priority():
    from eustrat.forecast.signals import signals
    s = signals("2023-12-31", raw=_raw()).set_index("priority_id")
    num = s.drop(columns="sources")
    assert not num.isna().any().any()
    assert (num.loc["P3"] == 0).all()


def test_context_missing_year():
    from eustrat.forecast.signals import context_signal
    raw = _raw()
    v, used = context_signal(raw["context"], raw["config"], "2023-12-31")
    assert used["chomage"] == "2022-12-31"          # pas de valeur 2023 : 2022 est la dernière connue
    assert v["chomage"] < 0                          # 6.2 sous la moyenne 2019-2021


def test_metrics_known():
    from eustrat.forecast.models import metrics
    y = pd.Series(range(1, 41), index=[f"P{i}" for i in range(40)], dtype=float)
    m = metrics(y, y)
    assert m["spearman"] == pytest.approx(1) and m["precision_top20"] == 1
    assert metrics(-y, y)["spearman"] == pytest.approx(-1)


def test_tune_respects_constraints():
    import numpy as np
    from eustrat.forecast.models import FAMILIES, tune_a
    rng = np.random.default_rng(0)
    cols = [c for f in FAMILIES.values() for c in f]
    sig = pd.DataFrame(rng.random((30, len(cols))), columns=cols, index=[f"P{i}" for i in range(30)])
    y = sig["pol_n"] * 3 + rng.random(30)           # la politique seule explique y : la contrainte doit tenir
    w = tune_a(sig, y)
    assert abs(sum(w.values()) - 1) < 1e-9 and min(w.values()) >= 0.05 - 1e-12
    assert w["programmation"] >= w["politique"]


def test_combination_rule():
    from eustrat.forecast.backtest import keep_combination
    a = {"spearman": 0.5, "precision_top20": 0.4}
    assert keep_combination({"spearman": 0.6, "precision_top20": 0.5}, a) is True
    assert keep_combination({"spearman": 0.6, "precision_top20": 0.35}, a) is False
    assert keep_combination({"spearman": 0.4, "precision_top20": 0.5}, a) is False


def test_tuning_never_sees_2026(monkeypatch, tmp_path):
    import numpy as np
    from eustrat.forecast import backtest as B
    monkeypatch.setattr(B, "check_inputs", lambda: {})
    from eustrat.forecast.models import FAMILIES
    cols = [c for f in FAMILIES.values() for c in f]
    idx = [f"P{i:02d}" for i in range(30)]
    rng = np.random.default_rng(1)
    events, state = [], {"tuning": False}
    pri = pd.DataFrame({"priority_id": idx, "domain_fr": [f"D{i % 5}" for i in range(30)]})
    monkeypatch.setattr(B, "signals", lambda asof, horizon="court", raw=None: pd.DataFrame(
        rng.random((30, len(cols))), columns=cols).assign(priority_id=idx, sources=[{}] * 30))
    monkeypatch.setattr(B, "_priorities", lambda: pri)

    def target(year):
        events.append(("target", year))
        if year == 2026 and state["tuning"]:
            raise AssertionError("2026 lu pendant le réglage")
        return pd.Series(rng.random(30) * 1e7, index=idx)
    monkeypatch.setattr(B, "target", target)
    real_tune, real_fit = B.tune_a, B.fit_b

    def tune(*a, **k):
        state["tuning"] = True
        events.append(("tune",))
        try:
            return real_tune(*a, **k)
        finally:
            state["tuning"] = False

    def fit(*a, **k):
        state["tuning"] = True
        events.append(("fit",))
        try:
            return real_fit(*a, **k)
        finally:
            state["tuning"] = False
    monkeypatch.setattr(B, "tune_a", tune)
    monkeypatch.setattr(B, "fit_b", fit)
    monkeypatch.setattr(B, "OUT", tmp_path / "backtest.json")
    res = B.run_backtest(SimpleNamespace(id="t"))
    last_tuning = max(i for i, e in enumerate(events) if e[0] in ("tune", "fit"))
    assert events.index(("target", 2026)) > last_tuning
    assert set(res["mesure_2026"]) >= {"A", "B", "A+B"} and (tmp_path / "backtest.json").exists()


def _fc_inputs():
    from eustrat.forecast.models import FEATURES
    idx = ["P1", "P2", "P3", "P4"]
    raw = pd.DataFrame({c: [0.0] * 4 for c in FEATURES}, index=idx)
    raw.loc[:, "aide_budget"] = [0.0, 10e6, 20e6, 40e6]
    raw.loc[:, "aide_croissance"] = [0.0, 0.1, 0.2, 0.3]
    raw["sources"] = [{"politique": "2026-11-01"}] * 4
    norm = raw.drop(columns="sources").rank(pct=True)
    score = pd.Series([0.1, 0.2, 0.3, 0.9], index=idx)
    ref = pd.Series([-0.5, 0.0, 0.3, 0.8])          # croissances observées (log, millions)
    return raw, norm, score, ref


def test_trend_and_range():
    from eustrat.forecast.run import assemble
    raw, norm, score, ref = _fc_inputs()
    w = {"politique": 0.25, "aides": 0.25, "programmation": 0.25, "contexte": 0.25}
    fc = assemble(raw, norm, score, ref, (-0.5, 0.5), w, horizon="2027-2028", modele="A", teste=True).set_index("priority_id")
    p = fc.loc["P1"]
    assert (p.budget_bas, p.budget_central, p.budget_haut) == (0, 0, 0)
    assert p.tendance == "stable" and p.confiance == "basse"
    assert fc.loc["P4", "tendance"] in ("hausse", "forte hausse")
    assert (fc.budget_bas <= fc.budget_central).all() and (fc.budget_central <= fc.budget_haut).all()


def test_medium_term_untested():
    from eustrat.forecast.run import assemble
    raw, norm, score, ref = _fc_inputs()
    w = {"politique": 0.25, "aides": 0.25, "programmation": 0.25, "contexte": 0.25}
    fc = assemble(raw, norm, score, ref, (-0.5, 0.5), w, horizon="2028-2034", modele="A", teste=False)
    assert not fc.teste.any() and set(fc.horizon) == {"2028-2034"}


def _seg_inputs():
    cp = pd.DataFrame({"pic": ["1", "2", "3", "1"], "priority_id": ["P1", "P1", "P2", "P2"],
                       "signal": ["activité"] * 4, "eur": [5.0, 3.0, 2.0, 1.0], "n_projects": [1, 1, 1, 1]})
    co = pd.DataFrame({"pic": ["1", "2", "3"], "country": ["FR", "PL", "DE"], "sme": [False, False, True],
                       "natural_person": [False, False, False]})
    return cp, co, {"2"}


def test_segment_empty_excluded():
    from eustrat.forecast.segments import build_segments
    from eustrat.forecast.run import opportunities
    cp, co, habitues = _seg_inputs()
    seg = build_segments(cp, co, habitues)
    assert not ((seg.priority_id == "P1") & (seg.segment == "pme")).any()      # aucune PME sur P1
    fc = pd.DataFrame({"priority_id": ["P1", "P2"], "horizon": "2027-2028", "croissance": [0.3, 0.1],
                       "score": [0.9, 0.2]})
    opp = opportunities(fc, seg, programmed=pd.DataFrame(columns=["priority_id", "topic_id"]))
    assert not ((opp.priority_id == "P1") & (opp.segment == "pme")).any()
    assert opp.accessibilite.notna().all()


def test_no_names_in_outputs():
    from eustrat.forecast.segments import build_segments
    from eustrat.forecast.run import opportunities
    cp, co, habitues = _seg_inputs()
    co["name"] = ["A", "B", "C"]
    seg = build_segments(cp, co, habitues)
    fc = pd.DataFrame({"priority_id": ["P1", "P2"], "horizon": "2027-2028", "croissance": [0.3, 0.1],
                       "score": [0.9, 0.2]})
    opp = opportunities(fc, seg, programmed=pd.DataFrame(columns=["priority_id", "topic_id"]))
    for df in (seg, opp):
        assert not {"name", "pic"} & set(df.columns)


def test_export_forecast_sheets(tmp_path, monkeypatch):
    import json
    from eustrat import export
    res = tmp_path / "results"
    d = res / "forecast" / "vX"
    d.mkdir(parents=True)
    pd.DataFrame({"priority_id": ["P1"], "horizon": ["2027-2028"], "rang": [1]}).to_parquet(d / "forecast.parquet")
    pd.DataFrame({"priority_id": ["P1"], "segment": ["pme"]}).to_parquet(d / "segments.parquet")
    pd.DataFrame({"priority_id": ["P1"], "segment": ["pme"], "quadrant": ["secondaire"]}).to_parquet(
        d / "opportunities.parquet")
    (res / "forecast" / "backtest.json").write_text(json.dumps({
        "modele_retenu": "A", "reglage_2025": {"A": {"spearman": .7}}, "mesure_2026": {"A": {"spearman": .6}}}))
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    real = export._load
    monkeypatch.setattr(export, "_load", lambda n: real(n) if n.startswith("prev:") else pd.DataFrame())
    out = export.build(tmp_path / "out")
    assert {"Prévisions priorités", "Prévisions segments", "Prévisions opportunités",
            "Prévisions fiabilité"} <= set(out["sheets"])


def test_note_rejects_digits():
    from eustrat.forecast.note import SEGS, note_commentary
    from eustrat.report.facts import Facts
    F = Facts()
    F.pct("part", "Part", 0.42, "x")
    bad = {"resume": ["Les PME captent 42 % des aides."], "priorites": [], "aides": [],
           "recommandations": {k: {"court": "{F:part}", "moyen": "{F:part}"} for k in SEGS}}

    class Fake:
        calls = 0

        def json(self, **k):
            Fake.calls += 1
            return bad
    with pytest.raises(RuntimeError, match="42"):
        note_commentary(F, Fake())
    assert Fake.calls == 3
    good = {**bad, "resume": ["Les PME captent {F:part} des aides."]}
    Fake.json = lambda self, **k: good
    assert note_commentary(F, Fake())["resume"] == ["Les PME captent 42,0\xa0% des aides."]


def test_backtest_requires_history(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    monkeypatch.setattr(B, "INPUTS", {"liens_historiques": tmp_path / "absent.parquet"})
    with pytest.raises(RuntimeError, match="liens_historiques"):
        B.check_inputs()


def test_growth_metrics_and_upper_bound():
    from eustrat.forecast.models import metrics
    idx = [f"P{i}" for i in range(30)]
    base = pd.Series([10e6] * 30, index=idx)
    y = pd.Series([10e6 * (1 + i / 10) for i in range(30)], index=idx)
    pred = pd.Series(range(30), index=idx, dtype=float)
    m = metrics(pred, y, base, (-1.0, 0.5), pd.Series(np.linspace(0, 1, 30)))
    assert m["spearman_croissance"] == pytest.approx(1) and m["precision_top20_hausse"] == 1
    assert "couverture" not in m and 0 <= m["sous_haut_fourchette"] <= 1


def test_programmed_without_current_budget():
    from eustrat.forecast.run import assemble
    raw, norm, score, ref = _fc_inputs()
    raw.loc["P1", "prog_budget"] = 10e6               # aucune aide en cours, appels déjà programmés
    w = {"politique": 0.25, "aides": 0.25, "programmation": 0.25, "contexte": 0.25}
    p = assemble(raw, norm, score, ref, (-0.5, 0.5), w, horizon="2027-2028", modele="A", teste=True
                 ).set_index("priority_id").loc["P1"]
    assert p.budget_central == pytest.approx(5e6) and p.budget_haut >= p.budget_central
    assert p.tendance in ("hausse", "forte hausse")


def test_model_chosen_on_2025(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    from eustrat.forecast.models import FEATURES
    rng = np.random.default_rng(0)
    idx = [f"P{i}" for i in range(40)]
    sig = pd.DataFrame(rng.random((40, len(FEATURES))), index=idx, columns=FEATURES)
    ys = {n: pd.Series(rng.random(40) * 1e7 + 1e6, index=idx) for n in (2023, 2025, 2026)}
    pan = pd.concat([sig.assign(y=rng.random(40), year=n, domain_fr=[f"D{i % 4}" for i in range(40)])
                     for n in (2022, 2023)])
    seen = []
    keep = B.keep_combination
    monkeypatch.setattr(B, "check_inputs", lambda: {})
    monkeypatch.setattr(B, "_sig", lambda asof: sig)
    monkeypatch.setattr(B, "target", lambda n: ys[n])
    monkeypatch.setattr(B, "panel", lambda: pan)
    monkeypatch.setattr(B, "OUT", tmp_path / "bt.json")
    monkeypatch.setattr(B, "keep_combination", lambda c, a: seen.append((c, a)) or keep(c, a))
    res = B.run_backtest(type("R", (), {"id": "t"})())
    assert seen == [(res["reglage_2025"]["A+B"], res["reglage_2025"]["A"])]


def test_collect_dedupes_doc_listed_in_yaml_and_csv(tmp_path, monkeypatch):
    """Un texte présent dans corpus_fixed (yaml) et retenu dans la liste des candidats (csv) n'est collecté qu'une fois."""
    from eustrat.corpus import collect as C
    (tmp_path / "fixed.yaml").write_text(
        "documents:\n  - {doc_id: X1, type: programme_de_travail, title: WP, date: '2021-10-19', source: cellar,"
        " celex: X1}\nspeeches: {title_pattern: z, search_text: z}\nmission_letters: []\n", encoding="utf-8")
    pd.DataFrame({"celex": ["X1", "X2"], "date": ["2021-10-19", "2021-11-01"],
                  "subject": ["Commission work programme 2022", "Other"], "decision": ["inclure", "inclure"]}
                 ).to_csv(tmp_path / "cand.csv", index=False)
    monkeypatch.setattr(C, "TEXT_DIR", tmp_path)
    monkeypatch.setattr(C, "find_speeches", lambda *a: [])
    monkeypatch.setattr(C, "cellar_items", lambda celexes: {})
    monkeypatch.setattr(C, "fetch_cellar", lambda celex, items: (
        "texte", {"format": "xhtml", "url": celex, "files": [{"sha256": "0" * 16, "fetched_at": "t"}]}))
    man = C.collect("2021-01-01", "2023-12-31", SimpleNamespace(warn=print), candidates_csv=tmp_path / "cand.csv",
                    fixed_yaml=tmp_path / "fixed.yaml", manifest_path=tmp_path / "m.parquet")
    assert man.doc_id.tolist() == ["X1", "X2"]
    assert man.set_index("doc_id").loc["X1", "type"] == "programme_de_travail"


# --- Réextraction : réutilisation des rattachements existants ------------------------------------------------

def _old_v1():
    return pd.DataFrame({"commitment_id": ["C000001", "C000002"], "doc_id": ["D1", "D1"], "unit_id": ["u1", "u3"],
                         "kind": ["measure", "objective"], "statement": ["s1", "s3"], "theme": ["t", "t"],
                         "quote": ["q1", "q3"], "group_id": ["G001", "G002"], "priority_id": ["P01", None],
                         "recovered": [False, True], "exclusion_reason": [None, "procédure"]})


def _reextracted():
    # extraction rejouée : l'engagement de u2 était rejeté (identifiant entre crochets), il s'insère au milieu
    return pd.DataFrame({"commitment_id": ["C000001", "C000002", "C000003"], "doc_id": ["D1", "D1", "D1"],
                         "unit_id": ["u1", "u2", "u3"], "kind": ["measure", "measure", "objective"],
                         "statement": ["s1", "s2", "s3"], "theme": ["t", "t", "t"], "quote": ["q1", "q2", "q3"]})


def test_reuse_keeps_old_ids_and_review_fields():
    from eustrat.forecast import assign as A
    out, st = A.reuse_assignments(_reextracted(), _old_v1())
    old = out[~out.added_reextraction].set_index("unit_id")
    assert old.loc["u1", "commitment_id"] == "C000001" and old.loc["u3", "commitment_id"] == "C000002"
    assert old.loc["u1", "priority_id"] == "P01" and old.loc["u3", "exclusion_reason"] == "procédure"
    assert bool(old.loc["u3", "recovered"]) and old.loc["u3", "group_id"] == "G002"
    new = out[out.added_reextraction]
    assert new.unit_id.tolist() == ["u2"] and new.commitment_id.tolist() == ["C000003"]   # numérotés à la suite
    assert new.priority_id.isna().all()
    assert out.commitment_id.is_unique and out.commitment_id.tolist() == sorted(out.commitment_id)
    assert st == {"avant": 2, "apres": 3, "reutilises": 2, "nouveaux": 1, "anciens_absents": 0}


def test_reuse_numbers_after_prefixed_ids_and_handles_duplicates():
    from eustrat.forecast import assign as A
    old = _old_v1().assign(commitment_id=["HC000007", "HC000009"])
    new = pd.concat([_reextracted(), _reextracted().iloc[[0]]], ignore_index=True)   # u1 extrait deux fois
    out, st = A.reuse_assignments(new, old)
    assert sorted(out[out.added_reextraction].commitment_id) == ["HC000010", "HC000011"]
    assert st["reutilises"] == 2 and st["nouveaux"] == 2 and st["apres"] == 4


def test_reuse_keeps_old_rows_missing_from_new_extraction():
    from eustrat.forecast import assign as A
    out, st = A.reuse_assignments(_reextracted().iloc[[1, 2]], _old_v1())
    assert "C000001" in set(out.commitment_id) and st["anciens_absents"] == 1 and st["apres"] == 3


def test_assign_reusing_sends_only_new_commitments(monkeypatch):
    from eustrat.forecast import assign as A
    monkeypatch.setattr(A, "embed", lambda texts, kind="query": np.eye(max(len(texts), 2))[:len(texts), :2] + 0.1)
    sent = []

    def fake_batch(llm, items, **k):
        sent.extend(u for _, _, u in items)
        return {items[0][0]: {"decisions": [{"commitment_id": "C000003", "priority_id": "P02", "reason": "x"}]}}
    monkeypatch.setattr(A, "json_batch", fake_batch)
    run = SimpleNamespace(id="t", record={"models": {}, "prompts": {}}, warn=print)
    out, st = A.assign_reusing(_reextracted(), _old_v1(), _tax(), run, llm=object(), purpose="p")
    assert len(sent) == 1 and "C000003" in sent[0] and "C000001" not in sent[0] and "C000002" not in sent[0]
    got = out.set_index("commitment_id")
    assert got.loc["C000003", "priority_id"] == "P02" and got.loc["C000001", "priority_id"] == "P01"
    assert pd.isna(got.loc["C000002", "priority_id"]) and got.loc["C000002", "exclusion_reason"] == "procédure"
    assert st["nouveaux"] == 1 and st["nouveaux_rattaches"] == 1


def test_assign_reusing_without_previous_run_assigns_all(monkeypatch):
    from eustrat.forecast import assign as A
    monkeypatch.setattr(A, "assign", lambda c, tax, run, llm=None, purpose="": c.assign(priority_id="P01",
                                                                                     exclusion_reason=None))
    out, st = A.assign_reusing(_reextracted(), None, _tax(), SimpleNamespace(), purpose="p")
    assert len(out) == 3 and st is None


def _fake_assign(c, tax, run, llm=None, purpose=""):
    return c.assign(priority_id="P02", exclusion_reason=None)


def _run():
    return SimpleNamespace(id="r2", record={"models": {}, "prompts": {}}, warn=print, count=lambda *a: None)


def _texts(tmp_path, man_name, units_name):
    man = pd.DataFrame({"doc_id": ["D1"], "type": ["communication"], "title": ["t"], "date": ["2022-01-01"],
                        "url": ["https://x"], "status": ["ok"]})
    man.to_parquet(tmp_path / man_name, index=False)
    pd.DataFrame({"doc_id": ["D1"], "unit_id": ["u1"], "text": ["x"]}).to_parquet(tmp_path / units_name, index=False)
    return man


def test_history_texts_reextraction_reuses_previous_assignments(tmp_path, monkeypatch):
    import json
    from eustrat.corpus import collect
    from eustrat.forecast import assign as A, history
    from eustrat.taxonomy import extract, freeze
    monkeypatch.setattr(A, "HIST_PROCESSED", tmp_path)
    monkeypatch.setattr(A, "HIST_RESULTS", tmp_path)
    _texts(tmp_path, "corpus_manifest.parquet", "corpus_units.parquet")
    _old_v1().assign(commitment_id=["HC000001", "HC000002"]).to_parquet(tmp_path / "commitments_assigned.parquet")
    monkeypatch.setattr(collect, "collect", lambda *a, **k: pytest.fail("textes déjà collectés : pas de collecte"))
    monkeypatch.setattr(extract, "extract_commitments", lambda run, **k: _reextracted())
    monkeypatch.setattr(freeze, "current", _tax)
    monkeypatch.setattr(A, "assign", _fake_assign)
    out = history.history_texts(_run(), reuse_texts=True)
    got = out.set_index("commitment_id")
    assert list(got.index) == ["HC000001", "HC000002", "HC000003"]
    assert got.loc["HC000001", "priority_id"] == "P01" and got.loc["HC000003", "priority_id"] == "P02"
    assert got.loc["HC000003", "date"] == "2022-01-01"
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["engagements"] == 3 and meta["reextraction"]["avant"] == 2 and meta["reextraction"]["nouveaux"] == 1


def test_mff_commitments_reuses_previous_assignments(tmp_path, monkeypatch):
    import json
    from eustrat.forecast import assign as A, programme
    from eustrat.taxonomy import extract, freeze
    monkeypatch.setattr(programme, "MFF_PROCESSED", tmp_path)
    monkeypatch.setattr(programme, "MFF_DIR", tmp_path)
    _texts(tmp_path, "manifest.parquet", "units.parquet")
    _old_v1().assign(commitment_id=["MC000001", "MC000002"]).to_parquet(tmp_path / "commitments_assigned.parquet")
    (tmp_path / "meta.json").write_text(json.dumps({"run_id": "r1", "engagements": 2, "enveloppes_chiffrees": 11}))
    monkeypatch.setattr(extract, "extract_commitments", lambda run, **k: _reextracted())
    monkeypatch.setattr(freeze, "current", _tax)
    monkeypatch.setattr(A, "assign", _fake_assign)
    out = programme.mff_commitments(_run())
    assert sorted(out.commitment_id) == ["MC000001", "MC000002", "MC000003"]
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["engagements"] == 3 and meta["rattaches"] == 2 and meta["enveloppes_chiffrees"] == 11
    assert meta["reextraction"]["reutilises"] == 2 and meta["reextraction"]["run_id"] == "r2"


def test_reextract_v1_keeps_ids_and_taxonomy(tmp_path, monkeypatch):
    import json
    from eustrat.forecast import assign as A
    from eustrat.taxonomy import extract, freeze
    proc, base = tmp_path / "p", tmp_path / "v1"
    proc.mkdir(), base.mkdir()
    _texts(proc, "corpus_manifest.parquet", "corpus_units.parquet")
    _old_v1().assign(date="2025-01-01", doc_type="communication", url="https://x", model="m", prompt_version="pv",
                     run_id="r1").to_parquet(base / "commitments_assigned.parquet")
    (base / "taxonomy.json").write_text('{"gelée": true}')
    monkeypatch.setattr(extract, "extract_commitments", lambda run, **k: _reextracted().assign(
        model="m", prompt_version="pv", run_id="r2"))
    monkeypatch.setattr(freeze, "current", _tax)
    monkeypatch.setattr(A, "assign", _fake_assign)
    st = A.reextract_v1(_run(), base=base, processed=proc)
    out = pd.read_parquet(base / "commitments_assigned.parquet").set_index("commitment_id")
    assert list(out.index) == ["C000001", "C000002", "C000003"]
    assert out.loc["C000003", "unit_id"] == "u2" and out.loc["C000003", "priority_id"] == "P02"
    assert pd.isna(out.loc["C000003", "group_id"]) and not out.loc["C000003", "recovered"]
    assert out.loc["C000003", "date"] == "2022-01-01" and out.loc["C000001", "group_id"] == "G001"
    assert (base / "taxonomy.json").read_text() == '{"gelée": true}'
    proc_c = pd.read_parquet(proc / "commitments.parquet")
    assert proc_c.commitment_id.tolist() == ["C000001", "C000002", "C000003"] and "priority_id" not in proc_c
    meta = json.loads((base / "meta.json").read_text())
    assert meta["reextraction"]["avant"] == 2 and meta["reextraction"]["apres"] == 3 and meta["run_id"] == "r2"
    assert st["nouveaux"] == 1


def test_cli_reextraction_commands(monkeypatch):
    from contextlib import contextmanager
    import eustrat.cli as cli
    from eustrat.forecast import assign as A, history, programme
    calls = []

    @contextmanager
    def fake_run(step):
        calls.append(step)
        yield _run()
    monkeypatch.setattr(cli, "run", fake_run)
    monkeypatch.setattr(A, "reextract_v1", lambda r: calls.append("v1") or
                        {"avant": 1, "apres": 2, "reutilises": 1, "nouveaux": 1, "anciens_absents": 0,
                         "nouveaux_rattaches": 1})
    monkeypatch.setattr(history, "history_texts", lambda r, reuse_texts=False: calls.append(("hist", reuse_texts))
                        or _old_v1())
    monkeypatch.setattr(programme, "programmed_calls", lambda r: pytest.fail("appels programmés non relancés"))
    monkeypatch.setattr(programme, "mff_signals", lambda r: pytest.fail("ni collecte ni enveloppes"))
    monkeypatch.setattr(programme, "mff_commitments", lambda r: calls.append("mff") or _old_v1())
    cli.main(["taxonomy-reextract"])
    cli.main(["history-texts", "--reuse-texts"])
    cli.main(["forecast-sources", "--mff-commitments-only"])
    assert "v1" in calls and ("hist", True) in calls and "mff" in calls


def test_mff_signals_writes_deduplicated_envelopes(tmp_path, monkeypatch):
    """Enveloppes brutes gardées pour l'audit ; liste dédoublonnée écrite à côté et comptée dans meta.json."""
    import json
    from eustrat.corpus import collect as C, segment
    from eustrat.forecast import programme
    docs = [{"celex": "COM", "type": "communication", "title": "A dynamic EU Budget", "date": "2025-07-16"},
            {"celex": "GE", "type": "proposition_reglement", "title": "Proposal establishing Global Europe",
             "date": "2025-07-16"}]
    monkeypatch.setattr(programme, "MFF_PROCESSED", tmp_path / "p")
    monkeypatch.setattr(programme, "MFF_DIR", tmp_path / "r")
    monkeypatch.setattr(programme, "mff_config", lambda: {"documents": docs})
    monkeypatch.setattr(C, "TEXT_DIR", tmp_path)
    monkeypatch.setattr(C, "cellar_items", lambda celexes: {})
    monkeypatch.setattr(C, "fetch_cellar", lambda celex, items: ("texte", {"url": celex, "format": "xhtml"}))
    monkeypatch.setattr(segment, "segment_all", lambda **k: pd.DataFrame({"doc_id": [], "unit_id": [], "text": []}))
    monkeypatch.setattr(programme, "_mff_commitments", lambda run: (pd.DataFrame({"priority_id": ["P01"]}), None))
    env = pd.DataFrame({"doc_id": ["GE", "GE", "COM", "COM"], "unit_id": ["g1", "g2", "c1", "c2"],
                        "instrument": ["Global Europe", "Global Europe", "Global Europe", "Horizon Europe"],
                        "amount_eur": [200.3e9, 200.3e9, 200e9, None],
                        "quote": ["EUR 200 300 million", "EUR 200 300 million", "EUR 200 billion", "x"],
                        "statut": ["chiffrée", "chiffrée", "chiffrée", "non chiffrée"]})
    monkeypatch.setattr(programme, "extract_envelopes", lambda units, titles, run: env)
    programme.mff_signals(_run())
    assert len(pd.read_parquet(tmp_path / "r" / "envelopes.parquet")) == 4
    dd = pd.read_parquet(tmp_path / "r" / "envelopes_dedup.parquet")
    assert dd.unit_id.tolist() == ["g1"] and dd.autres_sources.tolist() == ["g2, c1"]
    assert dd.document.tolist() == ["Proposal establishing Global Europe"]
    meta = json.loads((tmp_path / "r" / "meta.json").read_text())
    assert meta["enveloppes_chiffrees"] == 3 and meta["enveloppes_dedoublonnees"] == 1


def test_programmed_coverage_reports_years(tmp_path, monkeypatch):
    """Les appels programmés connus ne couvrent que 2027 : l'année est lue dans les données, pas supposée."""
    from eustrat.forecast import run as R
    monkeypatch.setattr(R, "PROG_DIR", tmp_path)
    assert R.programmed_coverage() == {"n": 0, "annees": []}
    pd.DataFrame({"topic_id": ["A", "B", "C"], "programme": "HORIZON",
                  "opening_date": ["2027-01-15", "2027-05-06", "2027-09-01"], "budget_eur": [1e6, 2e6, 3e6]}
                 ).to_parquet(tmp_path / "calls.parquet")
    assert R.programmed_coverage() == {"n": 3, "annees": [2027]}


def _dedup():
    return pd.DataFrame({
        "doc_id": ["COM", "GE", "UR", "SCP"], "unit_id": ["c1", "g1", "u1", "s1"],
        "instrument": ["European Competitiveness Fund", "Global Europe", "Ukraine Reserve (annual cap)",
                       "Social Climate Plans (if postponed)"],
        "amount_eur": [409e9, 200.309e9, 13.5e9, 54.6e9],
        "quote": ["a total envelope of EUR 409 billion including Horizon Europe", "EUR 200 309 000 000",
                  "in a given year shall not exceed EUR 13.5 billion", "if the ETS is postponed, EUR 54.6 billion"],
        "statut": "chiffrée", "nature": ["enveloppe 2028-2034", "enveloppe 2028-2034", "plafond annuel",
                                          "montant conditionnel"],
        "autres_sources": ["", "c4", "", ""], "document": ["Communication", "Global Europe", "MFF", "Fund"]})


def test_note_envelope_section_traced_without_total():
    from eustrat.forecast.note import envelope_section
    from eustrat.report.facts import Facts
    F = Facts()
    blocks = envelope_section(F, _dedup(), {"n": 197, "annees": [2027]}, "results/forecast/mff/x.parquet")
    text = " ".join(b.get("texte", "") + " ".join(b.get("items", [])) for b in blocks)
    assert "409,00" in text and "200,31" in text and "Horizon Europe compris" in text
    assert "négociation" in text and "total" not in text.lower()
    assert "appels programmés connus : 2027 seulement" in text and "197" in text
    assert "plafonds annuels : 1" in text and "montants conditionnels : 1" in text   # pas « 1 montants »
    env_facts = [k for k in F.items if k.startswith("env_")]
    assert len([k for k in env_facts if F.items[k]["valeur"] in (409e9, 200.309e9)]) == 2
    assert all(F.items[k]["source"] == "results/forecast/mff/x.parquet" for k in env_facts)
    assert not any("total" in F.items[k]["libelle"].lower() for k in F.items)


def test_note_envelope_section_skips_sub_envelopes():
    """Une sous-enveloppe (« within … », « Chapter … ») n'est pas un instrument principal."""
    from eustrat.forecast.note import envelope_section
    from eustrat.report.facts import Facts
    dd = _dedup().iloc[:2].copy()
    sub = dd.iloc[[1]].assign(instrument="CAP interventions (within NRP Plans)", amount_eur=295.7e9, unit_id="n2")
    ch = dd.iloc[[1]].assign(instrument="European Competitiveness Fund, Chapter IV 'Clean Transition'",
                             amount_eur=25.331e9, unit_id="h4")
    F = Facts()
    envelope_section(F, pd.concat([dd, sub, ch], ignore_index=True), {"n": 1, "annees": [2027]})
    names = {F.items[k]["valeur"] for k in F.items if k.startswith("env_") and k.endswith("_nom")}
    assert names == {"European Competitiveness Fund", "Global Europe"}
