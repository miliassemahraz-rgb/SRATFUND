"""Tests J6 (prévision) : aucun appel réseau ni modèle."""
from types import SimpleNamespace

import json
import re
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
    assert p.groupe == "sans aide ni appel programmé" and pd.isna(p.tendance) and pd.isna(p.rang)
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
        "modele_retenu": "A", "plis": {"2022": {"modeles": {"A": {"spearman_croissance": .7}}, "references": {}}},
        "mesure_2026": {"modeles": {"A": {"spearman_croissance": .6}}, "references": {}}}))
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
    fc = assemble(raw, norm, score, ref, (-0.5, 0.5), w, horizon="2027-2028", modele="A", teste=True
                  ).set_index("priority_id")
    p = fc.loc["P1"]
    # I3 : comme dans le test sur le passé, classement, tendances et montants sur les seules priorités financées ;
    # une priorité sans aide mais avec des appels programmés est présentée à part, sans tendance ni fourchette
    assert p.groupe == "nouvelle priorité programmée" and pd.isna(p.rang) and pd.isna(p.tendance)
    assert p.budget_central == pytest.approx(5e6) and pd.isna(p.budget_haut) and pd.isna(p.budget_bas)
    f = fc[fc.groupe == "financée"]
    assert sorted(f.rang.astype(int)) == [1, 2, 3] and f.tendance.notna().all()
    assert f.tendance["P2"] == "baisse" and f.rang["P4"] == 1          # quartiles pris parmi les seules financées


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


# --- J6 refonte : croissance à un an, références naïves, plis glissants ---

def _targets(monkeypatch, ys):
    from eustrat.forecast import models as M
    monkeypatch.setattr(M, "target", lambda n: ys.get(n, pd.Series(dtype=float)))
    return M


def test_growth_target_one_year(monkeypatch):
    ys = {2022: pd.Series({"P1": 1e6, "P2": 0.0, "P3": 3e6}), 2023: pd.Series({"P1": 3e6, "P4": 5e6})}
    M = _targets(monkeypatch, ys)
    g = M.growth(2022)
    assert set(g.index) == {"P1", "P3"}                   # financées en 2022 seulement (P2 nul, P4 absent)
    assert g["P1"] == pytest.approx(np.log1p(3) - np.log1p(1))
    assert g["P3"] == pytest.approx(-np.log1p(3))         # plus rien en 2023


def test_past_growth_none_without_data(monkeypatch):
    ys = {2021: pd.Series({"P1": 1e6}), 2022: pd.Series({"P1": 3e6, "P2": 2e6})}
    M = _targets(monkeypatch, ys)
    assert M.past_growth(2021) is None                    # aucune donnée 2020 : rien d'inventé
    pg = M.past_growth(2022)
    assert pg["P1"] == pytest.approx(np.log1p(3) - np.log1p(1))
    assert pg["P2"] == pytest.approx(np.log1p(2))         # 2021 observé, P2 n'y avait rien


def test_baselines_keys(monkeypatch):
    ys = {2021: pd.Series({"P1": 1e6}), 2022: pd.Series({"P1": 3e6, "P2": 2e6})}
    M = _targets(monkeypatch, ys)
    idx = pd.Index(["P1", "P2"])
    b = M.baselines(2022, idx)
    assert set(b) == {"stabilite", "prolongement", "retour_moyenne"}
    assert (b["stabilite"] == 0).all() and list(b["stabilite"].index) == list(idx)
    assert b["retour_moyenne"]["P1"] == pytest.approx(-b["prolongement"]["P1"]) and b["prolongement"]["P1"] > 0
    assert set(M.baselines(2021, idx)) == {"stabilite"}


def test_growth_metrics_ties_no_error():
    from eustrat.forecast.models import growth_metrics
    idx = [f"P{i}" for i in range(40)]
    real = pd.Series(np.linspace(-1, 1, 40), index=idx)
    m = growth_metrics(pd.Series(0.0, index=idx), real)
    assert m["spearman_croissance"] == 0 and m["n_base"] == 40
    assert m["precision_top20_hausse"] == pytest.approx(20 / 40)      # hasard attendu, pas l'ordre des lignes
    assert 0 <= m["tendance_exacte"] <= 1
    p = growth_metrics(real, real)
    assert p["spearman_croissance"] == pytest.approx(1) and p["precision_top20_hausse"] == 1
    assert p["tendance_exacte"] == 1
    small = growth_metrics(real.head(5), real.head(5))
    assert small["precision_top20_hausse"] == 1 and small["n_base"] == 5


def _fold(seed, driver, n=40):
    from eustrat.forecast.models import FEATURES
    rng = np.random.default_rng(seed)
    idx = [f"P{i:02d}" for i in range(n)]
    sig = pd.DataFrame(rng.random((n, len(FEATURES))), index=idx, columns=FEATURES)
    return sig, sig[driver] * 3 + rng.random(n) * 0.1


def test_tune_a_growth_uses_all_folds():
    from eustrat.forecast.models import score_a, tune_a_growth, growth_metrics
    f1, f2 = _fold(0, "prog_budget"), _fold(1, "eco")
    mean = lambda w, folds: np.mean([growth_metrics(score_a(s, w), g)["spearman_croissance"] for s, g in folds])
    w1, w12 = tune_a_growth([f1]), tune_a_growth([f1, f2])
    assert abs(sum(w12.values()) - 1) < 1e-9
    assert w12 != w1 and mean(w12, [f1, f2]) > mean(w1, [f1, f2])
    assert w12["contexte"] > w1["contexte"]


def test_fit_b_growth_uses_past_growth():
    from eustrat.forecast.models import FEATURES, fit_b_growth
    rng = np.random.default_rng(2)
    rows = []
    for o in (2022, 2023, 2024):
        sig, _ = _fold(o, "eco")
        pg = pd.Series(rng.normal(size=len(sig)), index=sig.index)
        rows.append(sig.assign(croissance_passee=pg, y=-pg + rng.normal(size=len(sig)) * 0.05, origine=o,
                               domain_fr=[f"D{i % 5}" for i in range(len(sig))]))
    pan = pd.concat(rows)
    pan.iloc[:5, pan.columns.get_loc("croissance_passee")] = np.nan     # lignes sans croissance passée : exclues
    model, alpha = fit_b_growth(pan)
    assert model.n_features_in_ == len(FEATURES) + 1 and alpha in (0.1, 1, 10, 100)
    assert model.coef_[-1] < -0.5                                       # retour vers la moyenne appris


def _synthetic_backtest(monkeypatch, tmp_path, on_target=None, first_year=2021, foresight=False, kappa=1.0):
    """foresight : prog_suivante égale à la croissance réelle o → o+1 (C parfait, pour tester son choix)."""
    import json
    from eustrat.forecast import backtest as B
    from eustrat.forecast import models as M
    rng = np.random.default_rng(3)
    idx = [f"P{i:02d}" for i in range(40)]
    cols = M.FEATURES + ["prog_suivante"]
    sigs = {o: pd.DataFrame(rng.random((40, len(cols))), index=idx, columns=cols) for o in range(2020, 2026)}
    ys = {n: pd.Series(rng.random(40) * 1e7 * (rng.random(40) > 0.1), index=idx) for n in range(first_year, 2027)}
    if foresight:
        for o in sigs:
            if o in ys and o + 1 in ys:
                sigs[o]["prog_suivante"] = np.log1p(ys[o + 1] / 1e6) - np.log1p(ys[o] / 1e6)

    def target(n):
        if on_target:
            on_target(n)
        return ys.get(n, pd.Series(dtype=float))
    monkeypatch.setattr(B, "check_inputs", lambda: {})
    monkeypatch.setattr(B, "_coverage", lambda asof: {"asof": asof, "appels_connus_eur": 5e6 * (int(asof[:4]) - 2019),
                                                      "aides_12_mois_eur": 1e8, "part": .05 * (int(asof[:4]) - 2019)})
    monkeypatch.setattr(B, "_sig", lambda asof: sigs[int(asof[:4])])

    def r_in(asof):
        o = int(asof[:4])
        aides = ys[o].reindex(idx).fillna(0)
        connus = (1e6 * np.expm1(sigs[o]["prog_suivante"] + np.log1p(aides / 1e6))) if kappa == 1 else aides * 0
        return {"connus": connus, "aides_ip": pd.DataFrame({"HORIZON": aides}), "kappa_p": {"HORIZON": kappa}}
    monkeypatch.setattr(B, "_r_inputs", r_in)
    monkeypatch.setattr(B, "_priorities", lambda: pd.DataFrame({"priority_id": idx,
                                                                "domain_fr": [f"D{i % 5}" for i in range(40)]}))
    monkeypatch.setattr(M, "target", target)
    monkeypatch.setattr(B, "OUT", tmp_path / "backtest.json")
    monkeypatch.setattr(B, "ARCHIVE", tmp_path / "backtest_2023.json")
    monkeypatch.setattr(B, "ARCHIVE_H32", tmp_path / "backtest_h32.json")
    monkeypatch.setattr(B, "ARCHIVE_H33", tmp_path / "backtest_h33.json")
    res = B.run_backtest(SimpleNamespace(id="t"))
    return res, json.loads((tmp_path / "backtest.json").read_text())


def test_rule_written_before_2026(monkeypatch, tmp_path):
    import json
    read = []

    def spy(n):
        if n == 2026:
            p = tmp_path / "backtest.json"
            if not p.exists() or "regle_affichage" not in json.loads(p.read_text()):
                raise AssertionError("2026 lu avant l'écriture de la règle d'affichage")
            read.append(json.loads(p.read_text()))
    res, disk = _synthetic_backtest(monkeypatch, tmp_path, spy)
    assert read and "mesure_2026" not in read[0]                       # la mesure n'existait pas encore
    assert read[0]["regle_affichage"] == disk["regle_affichage"]       # règle inchangée après lecture de 2026
    assert isinstance(disk["tendances_affichees"], bool)
    assert set(disk["mesure_2026"]["modeles"]) == {"A", "B", "A+B", "B+", "C", "R", "R-stab"}
    assert set(disk["mesure_2026"]["references"]) == {"stabilite", "prolongement", "retour_moyenne"}


def test_display_flag_requires_beating_all_baselines():
    from eustrat.forecast.backtest import display_flag, display_rule
    rule = display_rule()
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t}
    refs = {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .28), "retour_moyenne": m(-.1, .2, .22)}
    assert display_flag(rule, m(.3, .4, .35), refs)[0] is True
    assert display_flag(rule, m(.3, .4, .26), {**refs, "prolongement": m(.1, .3, .27)})[0] is False  # tendance ≤ réf
    assert display_flag(rule, m(.3, .3, .35), refs)[0] is False                  # égalité ≠ battre
    low = {k: m(-1, 0, 0) for k in refs}
    assert display_flag(rule, m(.3, .4, .25), low)[0] is False                   # tendance exacte ≤ 25 %
    assert display_flag(rule, m(.3, .4, .35), {"stabilite": refs["stabilite"]})[0] is False  # référence absente


def test_fold_without_past_growth_skips_naive_baselines(monkeypatch, tmp_path):
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    p21, p22 = disk["plis"]["2021"], disk["plis"]["2022"]
    p23 = disk["plis"]["2023"]
    assert set(p21["references"]) == {"stabilite"} and set(p21["modeles"]) == {"C", "R", "R-stab"}   # aucun pli antérieur ; C
    assert set(p22["references"]) == {"stabilite", "prolongement", "retour_moyenne"}  # n'apprend rien
    assert set(p22["modeles"]) == {"A", "C", "R", "R-stab"}                           # B appris sur 2021 : pas de croissance passée
    assert set(p23["modeles"]) == {"A", "B", "A+B", "B+", "C", "R", "R-stab"}
    ch = disk["choix_du_modele"]
    assert ch["plis"] == [2023, 2024]                                  # plis évalués hors pli par tous les modèles
    key = lambda k: (ch["moyennes"][k]["spearman_croissance"], ch["moyennes"][k]["precision_top20_hausse"])
    assert disk["modele_retenu"] == max(ch["moyennes"], key=key)


def test_old_backtest_archived(monkeypatch, tmp_path):
    import json
    (tmp_path / "backtest.json").write_text(json.dumps({"asof": "2023-12-31", "x": 1}))
    _synthetic_backtest(monkeypatch, tmp_path)
    assert json.loads((tmp_path / "backtest_2023.json").read_text()) == {"asof": "2023-12-31", "x": 1}


def _r_in_fake():
    """Deux programmes : PA couverte à 0,2 (P2), PB à 0,9 (P3, P4, P5) ; P1 sans aide."""
    return {"connus": pd.Series({"P1": 8e6, "P2": 2e6, "P3": 20e6, "P5": 9e6}),
            "aides_ip": pd.DataFrame({"PA": [0.0, 10e6, 0.0, 0.0, 0.0], "PB": [0.0, 0.0, 20e6, 40e6, 5e6]},
                                     index=["P1", "P2", "P3", "P4", "P5"]),
            "kappa_p": {"PA": 0.2, "PB": 0.9}}


def _run_forecast(monkeypatch, tmp_path, shown, modele="A+B", extra=None, causal=None):
    import json
    from eustrat.forecast import models as M
    from eustrat.forecast import run as R
    from eustrat.forecast import segments as S
    idx = ["P1", "P2", "P3", "P4", "P5"]
    rng = np.random.default_rng(4)
    raw = pd.DataFrame(rng.random((5, len(M.FEATURES))), columns=M.FEATURES).assign(priority_id=idx)
    raw["prog_suivante"] = [0.5, -2.0, 1.5, -0.3, 0.9]
    raw["aide_budget"] = [0.0, 10e6, 20e6, 40e6, 5e6]
    raw["prog_budget"] = [8e6, 0.0, 0.0, 0.0, 30e6]
    raw["prog_suivante_eur"] = [8e6, 0.0, 20e6, 0.0, 9e6]
    raw["sources"] = [{"politique": "2026-11-01"}] * 5
    res = tmp_path / "results"
    (res / "forecast").mkdir(parents=True)
    w = {"politique": 0.25, "aides": 0.25, "programmation": 0.25, "contexte": 0.25}
    m = {"spearman_croissance": .1, "precision_top20_hausse": .3, "tendance_exacte": .3, "n_base": 5}
    (res / "forecast" / "backtest.json").write_text(json.dumps({
        "poids_A": w, "alpha_B": 1, "modele_retenu": modele, "tendances_affichees": shown,
        "coefficients_B": {c: 0.1 for c in M.FEATURES_B_GROWTH}, "intercept_B": 0.0,
        "fourchettes_relatives": {modele: [-0.5, 0.5]}, "retrait_vers_mediane": {modele: 0.5},
        "regle_affichage": {"texte": "règle"}, "mesure_2026": {"modeles": {modele: m}, "references": {"stabilite": m}},
        **(extra or {})}))
    if causal is not None:
        (res / "forecast" / "vX").mkdir(parents=True)
        (res / "forecast" / "vX" / "causalite.json").write_text(json.dumps(causal, ensure_ascii=False),
                                                                encoding="utf-8")
    monkeypatch.setattr(R, "RESULTS", res)
    monkeypatch.setattr(R, "raw_sources", lambda version: {})
    monkeypatch.setattr(R, "signals", lambda asof, kind, raw=None: raw_df.copy())
    raw_df = raw
    monkeypatch.setattr(M, "target", lambda n: pd.Series({"P2": 8e6, "P3": 25e6, "P4": 30e6}) * (n - 2023))
    monkeypatch.setattr(S, "segments", lambda version: pd.DataFrame({
        "priority_id": idx, "segment": "pme", "n_entreprises": 3, "part_contribution": [.1, .2, .3, .4, .5],
        "concentration_top10": .5, "part_nouveaux": .2}))
    monkeypatch.setattr(R, "_programmed", lambda: pd.DataFrame(columns=["priority_id", "topic_id"]))
    monkeypatch.setattr(R, "programmed_coverage", lambda: {"n": 0, "annees": []})
    monkeypatch.setattr(R, "next_year_coverage", lambda asof, raw=None: _prod_coverage(), raising=False)
    monkeypatch.setattr(R, "r_inputs", lambda asof, raw=None: _r_in_fake(), raising=False)
    out = R.forecast(SimpleNamespace(id="t", count=lambda *a: None), "vX", asof="2026-12-05")
    return out, json.loads((res / "forecast" / "vX" / "meta.json").read_text())


def test_forecast_hides_trends_when_flag_false(monkeypatch, tmp_path):
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=False)
    fc = out["forecast"]
    assert set(fc.tendance) == {"non affichée"}
    for c in ("croissance", "budget_central", "budget_bas", "budget_haut"):
        assert fc[c].isna().all()
    f = fc[fc.horizon == "2027-2028"].set_index("priority_id")
    assert f.budget_actuel["P4"] == 40e6 and f.rang["P4"] == 1          # classement par aides actuelles
    assert f.score["P5"] > f.score["P2"]                                 # 5 M€ actuels + 30 M€ programmés / 2
    assert meta["tendances_affichees"] is False and meta["regle_affichage"] == {"texte": "règle"}
    assert "programmé" in meta["score_matrice"] and "stabilite" in meta["references_2026"]


def test_forecast_shows_trends_when_flag_true(monkeypatch, tmp_path):
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True)
    fc = out["forecast"]
    assert "non affichée" not in set(fc.tendance) and fc.budget_central.notna().all()
    assert meta["tendances_affichees"] is True and meta["backtest_2026"]["tendance_exacte"] == .3


def _hidden_results(tmp_path, shown=False):
    import json
    res = tmp_path / "results"
    d = res / "forecast" / "vX"
    d.mkdir(parents=True)
    (res / "taxonomy" / "v1").mkdir(parents=True)
    (res / "taxonomy" / "v1" / "taxonomy.json").write_text(json.dumps({"priorities": [
        {"priority_id": f"P{i}", "name_fr": f"Priorité {i}", "domain_fr": "D"} for i in range(1, 7)]}))
    nan = float("nan")
    rows = []
    for hz in ("2027-2028", "2028-2034"):
        for i in range(1, 7):
            rows.append({"priority_id": f"P{i}", "horizon": hz, "score": i / 10, "rang": 7 - i,
                         "tendance": "hausse" if shown else "non affichée", "confiance": "basse" if shown else
                         "non affichée", "croissance": .1 if shown else nan,
                         "budget_bas": 1e6 if shown else nan, "budget_central": 2e6 if shown else nan,
                         "budget_haut": 3e6 if shown else nan, "budget_actuel": i * 1e6, "modele": "A",
                         "teste": hz == "2027-2028", "signaux_principaux": "[]", "base_programmee": False})
    pd.DataFrame(rows).to_parquet(d / "forecast.parquet")
    pd.DataFrame({"priority_id": ["P1"], "segment": ["pme"]}).to_parquet(d / "segments.parquet")
    pd.DataFrame({"priority_id": ["P6"], "segment": ["pme"], "quadrant": ["priorité d'action"], "horizon": "2027-2028",
                  "part_contribution": [.3], "appels_programmes": [""], "score": [.9], "accessibilite": [.7]}
                 ).to_parquet(d / "opportunities.parquet")
    pd.DataFrame({"priority_id": [f"P{i}" for i in range(1, 7)] * 2, "aide_budget": 1e6,
                  "horizon": ["2027-2028"] * 6 + ["2028-2034"] * 6}).to_parquet(d / "signals.parquet")
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t, "n_base": 70}
    bt = {"modele_retenu": "A", "tendances_affichees": shown, "plis_reglage": [2021, 2022, 2023, 2024],
          "choix_du_modele": {"plis": [2022, 2023, 2024]},
          "plis": {"2022": {"modeles": {"A": m(.1, .3, .3)}, "references": {"stabilite": m(0, .25, .25)}}},
          "mesure_2026": {"modeles": {"A": {**m(-.05, .2, .2), "sous_haut_fourchette": .7}},
                          "references": {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .3),
                                         "retour_moyenne": m(-.1, .2, .2)}}}
    (res / "forecast" / "backtest.json").write_text(json.dumps(bt))
    (d / "meta.json").write_text(json.dumps({"asof": "2026-12-05", "tendances_affichees": shown,
                                             "appels_programmes": {"n": 3, "annees": [2027]}}))
    return res


def test_note_no_trend_when_flag_false(monkeypatch, tmp_path):
    import json
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path)
    monkeypatch.setattr(N, "RESULTS", res)
    F, _ = N.facts("vX")
    assert not [k for k in F.items if not k.startswith("fiab_")            # fiab_*_tendance : mesure de fiabilité
                and ("tendance" in k or "budget" in k or "prevues" in k or "_n_hausse" in k or "baisse" in k
                     or "position" in k or "placee" in k or "moyenne" in k or "moins_bien" in k)]
    assert {"fiab_modele_spearman", "fiab_stabilite_spearman", "fiab_prolongement_top20",
            "fiab_retour_moyenne_tendance"} <= set(F.items)
    seen = {}

    class Fake:
        def json(self, **k):
            seen["user"] = k["user"]
            r = "Version {F:version}."
            return {"resume": [r], "priorites": [r], "aides": [r],
                    "recommandations": {s: {"court": r, "moyen": r} for s in N.SEGS}}
    monkeypatch.setattr(N.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(N, "to_pdf", lambda p: None)
    N.build_note(SimpleNamespace(id="t", output=lambda *a, **k: None), "vX", llm=Fake())
    spec = json.loads((res / "forecast" / "vX" / "note.json").read_text())
    blob = json.dumps(spec, ensure_ascii=False)
    assert "ne bat pas" in blob and "aides actuelles" in blob and "n'établit pas de lien de cause à effet" in blob
    for t in (b for b in spec["blocs"] if b["type"] == "table" and b["titre"] != "Faits cités"):
        assert not {"Tendance", "Aides par an, central", "Haut de fourchette", "Confiance"} & set(t["colonnes"])
    assert "non affichée" not in blob and "tendances ne sont pas affichées" in seen["user"]


def test_export_hides_predicted_amounts(tmp_path, monkeypatch):
    from eustrat import export
    res = _hidden_results(tmp_path)
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    df = export._forecast("priorites")
    assert not {"tendance", "confiance", "croissance", "budget_bas", "budget_central", "budget_haut"} & set(df.columns)
    assert "budget_actuel" in df.columns
    fiab = export._forecast("fiabilite")
    assert {"stabilite", "A"} <= set(fiab["Modèle ou référence"]) and {2023, 2026} <= set(fiab["Cible"])   # pli d'origine 2022 → cible 2023
    assert set(fiab.Usage) == {"validation hors pli", "mesure"}
    shown = _hidden_results(tmp_path / "s", shown=True)
    monkeypatch.setattr(export, "RESULTS", shown)
    assert "budget_central" in export._forecast("priorites").columns


def test_note_shows_trends_when_flag_true(monkeypatch, tmp_path):
    import json
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path, shown=True)
    monkeypatch.setattr(N, "RESULTS", res)
    F, _ = N.facts("vX")
    assert {"court_top1_position", "court_top1_budget", "court_n_mieux_placees", "fiab_sous_haut"} <= set(F.items)

    class Fake:
        def json(self, **k):
            r = "Version {F:version}."
            return {"resume": [r], "priorites": [r], "aides": [r],
                    "recommandations": {s: {"court": r, "moyen": r} for s in N.SEGS}}
    monkeypatch.setattr(N.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(N, "to_pdf", lambda p: None)
    N.build_note(SimpleNamespace(id="t", output=lambda *a, **k: None), "vX", llm=Fake())
    spec = json.loads((res / "forecast" / "vX" / "note.json").read_text())
    assert any("Position" in b.get("colonnes", []) for b in spec["blocs"] if b["type"] == "table")
    assert "bat les trois références" in json.dumps(spec, ensure_ascii=False)


def test_cli_backtest_prints_models_references_and_flag(monkeypatch, capsys):
    from contextlib import contextmanager
    import eustrat.cli as cli
    from eustrat.forecast import backtest as B

    @contextmanager
    def fake_run(step):
        yield _run()
    m = {"spearman_croissance": .1234, "precision_top20_hausse": .3, "tendance_exacte": .25, "n_base": 70}
    monkeypatch.setattr(cli, "run", fake_run)
    monkeypatch.setattr(B, "run_backtest", lambda r: {"modele_retenu": "A", "tendances_affichees": False,
                                                      "mesure_2026": {"modeles": {"A": m},
                                                                      "references": {"stabilite": m}}})
    cli.main(["forecast-backtest"])
    out = capsys.readouterr().out
    assert "stabilite" in out and "0.123" in out and "tendances affichées : False" in out


def test_backtest_out_of_fold_never_sees_evaluated_fold(monkeypatch, tmp_path):
    """I-1 : un modèle qui mémorise ses données d'apprentissage n'obtient pas un score hors pli parfait ; chaque pli
    évalué n'a été prédit qu'avec A réglé et B ajusté sur les plis d'origine antérieure."""
    from eustrat.forecast import backtest as B
    from eustrat.forecast import models as M
    fits, tunes = [], []

    class Memo:
        def __init__(self, panel):
            self.table = {tuple(np.round(r, 9)): y for r, y in
                          zip(panel[M.FEATURES_B_GROWTH].to_numpy(float), panel["y"].to_numpy(float))}
            self.coef_, self.intercept_ = np.zeros(len(M.FEATURES_B_GROWTH)), 0.0

        def predict(self, X):
            return np.array([self.table.get(tuple(np.round(r, 9)), 0.0) for r in X])

    def fake_fit(panel):
        fits.append(sorted(set(panel["origine"])))
        return Memo(panel[panel["croissance_passee"].notna()]), 1.0
    real_tune = B.tune_a_growth

    def spy_tune(folds, *a, **k):
        tunes.append(len(folds))
        return real_tune(folds, *a, **k)
    monkeypatch.setattr(B, "fit_b_growth", fake_fit)
    monkeypatch.setattr(B, "tune_a_growth", spy_tune)
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    for o, pl in disk["plis"].items():
        if "B" in pl["modeles"]:
            assert pl["modeles"]["B"]["spearman_croissance"] < 0.99, o      # mémoriser ne paie pas hors pli
    for o, pl in disk["plis"].items():
        if "B" in pl["modeles"]:
            assert all(x < int(o) for x in pl["appris_sur"]["B"])
        if "A" in pl["modeles"]:
            assert pl["appris_sur"]["A"] and all(x < int(o) for x in pl["appris_sur"]["A"])
    assert fits[:-1] == [[2022], [2022, 2023]] and fits[-1] == [2022, 2023, 2024]   # réajustement final
    assert tunes == [1, 2, 3, 4]
    assert disk["plis_evalues"] == {"A": [2022, 2023, 2024], "B": [2023, 2024], "A+B": [2023, 2024],
                                    "B+": [2023, 2024], "C": [2021, 2022, 2023, 2024]}
    for o, pl in disk["plis"].items():
        if "B+" in pl["modeles"]:
            assert pl["appris_sur"]["B+"] and all(x < int(o) for x in pl["appris_sur"]["B+"])


def test_call_2026_with_work_programme_adopted_after_origin_not_in_signals():
    """I-2 : un appel 2026 réalisé n'entre dans prog_budget à l'origine 31/12/2025 que si son programme de travail
    était adopté à cette date ; adopté après, il n'apparaît pas."""
    from eustrat.forecast.signals import signals
    raw = _raw()
    late = pd.DataFrame({"topic_id": ["t26"], "priority_id": ["P2"], "score": [0.9], "category": ["décliné"],
                         "opening_date": ["2026-04-01"], "budget_eur": [50e6], "programme": ["HORIZON"],
                         "source": ["v1"]})
    raw["links"] = pd.concat([raw["links"], late], ignore_index=True)
    raw["config"] = {**raw["config"], "programmes_de_travail": {
        "HORIZON": [{"nom": "HE 2026-2027", "adopte": "2026-01-20", "annees": [2026, 2027]}]}}
    s = signals("2025-12-31", raw=raw).set_index("priority_id")
    assert s.prog_budget["P2"] == 0
    raw["config"]["programmes_de_travail"]["HORIZON"][0]["adopte"] = "2025-12-10"
    assert signals("2025-12-31", raw=raw).set_index("priority_id").prog_budget["P2"] > 0     # connu : repris


def test_work_programme_dates_cite_a_source():
    """I-2 : chaque date d'adoption de programme de travail cite sa source (URL ou référence de décision), ou est
    explicitement marquée « non vérifiée »."""
    import yaml
    from eustrat.config import CONFIG_DIR
    cfg = yaml.safe_load((CONFIG_DIR / "forecast_indicators.yaml").read_text(encoding="utf-8"))
    for prog, wps in cfg["programmes_de_travail"].items():
        for w in wps:
            assert w.get("source"), (prog, w["nom"])
            assert w.get("verifiee") in (True, False), (prog, w["nom"])


def test_note_reads_flag_from_version_meta(monkeypatch, tmp_path):
    """I-3 : la note lit le drapeau dans meta.json de la version (comme la page et l'export), backtest.json en
    secours seulement."""
    import json
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path, shown=False)
    p = res / "forecast" / "backtest.json"
    p.write_text(json.dumps({**json.loads(p.read_text()), "tendances_affichees": True}))   # relance partielle
    monkeypatch.setattr(N, "RESULTS", res)
    F, ctx = N.facts("vX")
    assert ctx["shown"] is False and "court_top1_tendance" not in F.items
    m = res / "forecast" / "vX" / "meta.json"
    m.write_text(json.dumps({k: v for k, v in json.loads(m.read_text()).items() if k != "tendances_affichees"}))
    assert N.facts("vX")[1]["shown"] is True                                              # secours


def test_matrix_score_uses_annual_programmed_budget(monkeypatch, tmp_path):
    """I-4 : tendances masquées, l'axe de la matrice additionne des aides annuelles (12 mois) et le budget annuel
    des appels programmés (prog_budget, fenêtre de 24 mois, divisé par 2)."""
    from eustrat.forecast.run import hide_trends
    out = pd.DataFrame({"priority_id": ["X", "Y"], "tendance": "t", "confiance": "c", "croissance": 0.0,
                        "budget_bas": 0.0, "budget_central": 0.0, "budget_haut": 0.0, "score": 0.0,
                        "budget_actuel": [0.0, 15e6]})
    s = hide_trends(out, [24e6, 0.0]).set_index("priority_id").score
    assert s["Y"] > s["X"]                                   # 15 M€/an contre 24 M€ sur deux ans = 12 M€/an
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=False)
    assert "par an" in meta["score_matrice"] and "deux" in meta["score_matrice"]


def test_note_rejects_trend_words_when_flag_false():
    """I-6 : tendances masquées, l'invite ne demande plus « quelles aides devraient monter ou baisser » et un texte du
    modèle qui annonce une tendance est rejeté comme un chiffre en dur (3 tentatives puis échec explicite)."""
    from eustrat.forecast.note import SEGS, note_commentary
    from eustrat.report.facts import Facts
    F = Facts()
    F.txt("version", "Version", "vX", "x")
    seen = []

    class Fake:
        def json(self, **k):
            seen.append(k["user"])
            r = "Les aides de {F:version} vont augmenter."
            return {"resume": [r], "priorites": [], "aides": [],
                    "recommandations": {s: {"court": "{F:version}", "moyen": "{F:version}"} for s in SEGS}}
    with pytest.raises(RuntimeError, match="augmenter"):
        note_commentary(F, Fake(), shown=False)
    assert len(seen) == 3 and not any("monter ou baisser" in u for u in seen)
    with pytest.raises(RuntimeError, match="position"):     # tendances affichées : contrôle des positions
        note_commentary(F, Fake(), shown=True)
    from eustrat.forecast.note import trend_words
    for w in ("hausse", "baisses", "augmentera", "diminution", "progressent", "recule", "croîtra", "montera"):
        assert trend_words(f"Les aides {w} ici."), w
    assert not trend_words("Le montant des aides actuelles ; la croissance n'a pas pu être prévue.")


def test_note_folds_follow_out_of_fold_validation(monkeypatch, tmp_path):
    """I-1 dans la note : années hors pli du modèle retenu et années de réajustement, lues dans backtest.json."""
    import json
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path)
    p = res / "forecast" / "backtest.json"
    p.write_text(json.dumps({**json.loads(p.read_text()), "plis_evalues": {"A": [2022, 2023, 2024]}}))
    monkeypatch.setattr(N, "RESULTS", res)
    F, _ = N.facts("vX")
    assert F.items["plis"]["texte"] == "2023, 2024, 2025" and "hors pli" in F.items["plis"]["libelle"]
    assert F.items["plis_reajustement"]["texte"] == "2022, 2023, 2024, 2025"


def test_edf_2026_work_programme_listed():
    """Variable programmation : le programme de travail FED 2026 (adopté le 17/12/2025) est connu au 31/12/2025."""
    import yaml
    from eustrat.config import CONFIG_DIR
    cfg = yaml.safe_load((CONFIG_DIR / "forecast_indicators.yaml").read_text(encoding="utf-8"))
    wps = [w for w in cfg["programmes_de_travail"]["EDF"] if 2026 in w["annees"]]
    assert len(wps) == 1 and wps[0]["adopte"] == "2025-12-17" and wps[0]["annees"] == [2026]
    assert "2025-12-17" in wps[0]["source"] or "17/12/2025" in wps[0]["source"]


def _raw_programmed():
    """_raw() au 31/12/2023, plus des appels programmés : 2024 et 2025 (programme de travail adopté en 2023),
    et un appel 2024 dont aucun programme de travail n'était adopté à l'origine (inconnu)."""
    raw = _raw()
    fut = pd.DataFrame({"topic_id": ["n1", "n2", "n3", "n4"], "priority_id": ["P1", "P1", "P2", "P1"],
                        "score": [0.9] * 4, "category": ["décliné"] * 4,
                        "opening_date": ["2024-03-01", "2025-03-01", "2024-06-01", "2024-05-01"],
                        "budget_eur": [10e6, 50e6, 5e6, 70e6], "programme": ["HORIZON", "HORIZON", "HORIZON", "EDF"],
                        "source": ["v1"] * 4})
    raw["links"] = pd.concat([raw["links"], fut], ignore_index=True)
    raw["config"] = {**raw["config"], "programmes_de_travail": {
        "HORIZON": [{"nom": "HE 2024-2025", "adopte": "2023-06-01", "annees": [2024, 2025]}],
        "EDF": [{"nom": "FED 2024", "adopte": "2024-03-15", "annees": [2024]}]}}
    return raw


def test_prog_suivante_next_year_only():
    """prog_suivante à l'origine o : seuls les appels connus au 31/12/o qui ouvrent en o+1 (pas ceux de o+2, pas
    ceux dont le programme de travail est adopté après l'origine), rapportés aux aides de o (log1p, M€)."""
    from eustrat.forecast.signals import signals
    s = signals("2023-12-31", raw=_raw_programmed()).set_index("priority_id")
    assert s.aide_budget["P1"] > 0
    assert s.prog_budget["P1"] == pytest.approx(60e6)                 # 2024 et 2025 dans prog_budget (24 mois)
    assert s.prog_suivante["P1"] == pytest.approx(np.log1p(10) - np.log1p(s.aide_budget["P1"] / 1e6))
    assert s.prog_suivante["P3"] == 0.0
    for c in ("pol_n", "aide_budget", "prog_budget"):                 # colonnes existantes inchangées
        pd.testing.assert_series_equal(s[c], signals("2023-12-31", raw=_raw()).set_index("priority_id")[c]
                                       if c != "prog_budget" else s[c])


def test_prog_suivante_zero_aid():
    """Aides de o nulles : la variable reste définie (log1p(0) = 0), sans infini."""
    from eustrat.forecast.signals import signals
    s = signals("2023-12-31", raw=_raw_programmed()).set_index("priority_id")
    assert s.aide_budget["P2"] == 0
    assert s.prog_suivante["P2"] == pytest.approx(np.log1p(5))
    assert np.isfinite(s.prog_suivante).all()


def test_c_has_no_fitted_parameters(monkeypatch, tmp_path):
    """C = prog_suivante telle quelle : aucun paramètre appris, sur aucun pli ; ses prévisions hors pli et 2026
    sont exactement celles de la variable."""
    from eustrat.forecast import backtest as B
    from eustrat.forecast import models as M
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    for o, pl in disk["plis"].items():
        sig = B._sig(f"{o}-12-31")
        g = M.growth(int(o))
        g = g[g.index.isin(sig.index)]
        assert pl["appris_sur"]["C"] == []
        assert pl["modeles"]["C"] == M.growth_metrics(sig["prog_suivante"], g)
    s26 = B._sig("2025-12-31")
    g26 = M.growth(2025)
    assert ({k: v for k, v in disk["mesure_2026"]["modeles"]["C"].items() if k != "sous_haut_fourchette"}
            == M.growth_metrics(s26["prog_suivante"], g26[g26.index.isin(s26.index)]))
    assert not [k for k in disk if k.startswith(("coefficients", "intercept", "alpha", "poids")) and "C" in k]
    s = pd.DataFrame({"prog_suivante": [.3, -1.0], "pol_n": [1, 2]}, index=["X", "Y"])
    pd.testing.assert_series_equal(M.score_c(s), s["prog_suivante"])


def test_display_requires_out_of_fold_win():
    """La condition hors pli s'ajoute (ET) à la règle de H-32 : le modèle retenu doit aussi battre strictement chaque
    référence sur chaque mesure, en moyenne des plis communs."""
    from eustrat.forecast.backtest import display_flag, display_rule, final_flag
    rule = display_rule()
    assert rule["texte"].startswith("Les étiquettes de tendance") and rule["seuil_tendance_exacte"] == 0.25
    assert "hors pli" in rule["condition_hors_pli"]["texte"]
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t}
    refs = {"stabilite": m(0, .25, .25), "prolongement": m(.1, .3, .28), "retour_moyenne": m(-.1, .2, .22)}
    good, tie = m(.3, .4, .35), m(.3, .3, .35)
    assert display_flag(rule, good, refs)[0] is True
    ok, detail = final_flag(rule, good, refs, good, refs)
    assert ok is True and detail["hors_pli"]["ok"] is True
    ok, detail = final_flag(rule, good, refs, tie, refs)            # 2026 passe, hors pli à égalité : masqué
    assert ok is False and detail["hors_pli"]["ok"] is False and detail["ok_2026"] is True
    assert final_flag(rule, tie, refs, good, refs)[0] is False      # hors pli passe, 2026 non : masqué
    assert final_flag(rule, good, refs, good, {"stabilite": refs["stabilite"]})[0] is False   # réf. absente


def test_exploratory_mention_when_new_candidate_retained(monkeypatch, tmp_path):
    """B+ ou C retenu : la mention « test exploratoire » est écrite dans backtest.json avant la lecture de 2026."""
    import json
    from eustrat.forecast.backtest import MENTION, exploratory_mention
    assert "2026 était déjà connu" in MENTION
    assert exploratory_mention("C") == exploratory_mention("B+") == MENTION
    assert exploratory_mention("A+B") is None and exploratory_mention("A") is None
    read = []

    def spy(n):
        if n == 2026 and (tmp_path / "backtest.json").exists():
            read.append(json.loads((tmp_path / "backtest.json").read_text()))
    res, disk = _synthetic_backtest(monkeypatch, tmp_path, spy, foresight=True)
    assert disk["modele_retenu"] in ("B+", "C") and disk["mention_exploratoire"] == MENTION
    assert read and read[0]["mention_exploratoire"] == MENTION and "mesure_2026" not in read[0]
    assert disk["tendances_affichees"] is True and disk["regle_verdict"]["hors_pli"]["ok"] is True
    sub = tmp_path / "x"
    sub.mkdir()
    res, disk = _synthetic_backtest(monkeypatch, sub)
    assert disk["mention_exploratoire"] == exploratory_mention(disk["modele_retenu"])


def test_h32_backtest_archived(monkeypatch, tmp_path):
    """L'ancien backtest.json (H-32 : sans B+ ni C) est archivé en backtest_h32.json, une seule fois."""
    import json
    old = {"choix_du_modele": {"moyennes": {"A": {}, "B": {}, "A+B": {}}}, "modele_retenu": "A+B"}
    (tmp_path / "backtest.json").write_text(json.dumps(old))
    _synthetic_backtest(monkeypatch, tmp_path)
    assert json.loads((tmp_path / "backtest_h32.json").read_text()) == old
    _synthetic_backtest(monkeypatch, tmp_path)                       # relance : l'archive n'est pas écrasée
    assert json.loads((tmp_path / "backtest_h32.json").read_text()) == old


def test_forecast_runs_with_new_candidates(monkeypatch, tmp_path):
    """run.py : C = prog_suivante telle quelle ; B+ = ridge avec prog_suivante ; mention exploratoire dans meta."""
    from eustrat.forecast import models as M
    from eustrat.forecast.backtest import MENTION
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C",
                              extra={"mention_exploratoire": MENTION})
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert list(f.dropna(subset=["rang"]).sort_values("rang").index) == ["P3", "P5", "P4", "P2"]   # prog_suivante ; P2 (κ 0,2) classée avec remarque
    assert f.groupe["P1"] == "nouvelle priorité programmée" and pd.isna(f.rang["P1"])     # sans aide : à part
    assert meta["modele"] == "C" and meta["mention_exploratoire"] == MENTION
    coef = {c: 0.0 for c in M.FEATURES_BPLUS}
    coef["prog_suivante"] = -1.0
    out, meta = _run_forecast(monkeypatch, tmp_path / "b", shown=True, modele="B+",
                              extra={"coefficients_B+": coef, "intercept_B+": 0.0, "mention_exploratoire": MENTION})
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert list(f.dropna(subset=["rang"]).sort_values("rang").index) == ["P2", "P4", "P5", "P3"]   # inversé
    out, meta = _run_forecast(monkeypatch, tmp_path / "a", shown=False)
    assert meta["mention_exploratoire"] is None


def test_note_shows_exploratory_mention_and_new_candidates(monkeypatch, tmp_path):
    """Note : B+ et C face aux références, mention exploratoire quand B+ ou C est retenu, et raison exacte du
    masquage quand 2026 passe mais pas la condition hors pli."""
    import json
    from eustrat.forecast import note as N
    from eustrat.forecast.backtest import MENTION
    res = _hidden_results(tmp_path)
    p = res / "forecast" / "backtest.json"
    bt = json.loads(p.read_text())
    m = lambda s, p_, t: {"spearman_croissance": s, "precision_top20_hausse": p_, "tendance_exacte": t, "n_base": 70}
    bt["modele_retenu"] = "C"
    bt["mention_exploratoire"] = MENTION
    bt["mesure_2026"]["modeles"] = {"A": m(.1, .2, .2), "B+": m(.2, .3, .3), "C": m(.3, .4, .4)}
    bt["regle_verdict"] = {"ok_2026": True, "hors_pli": {"ok": False}}
    p.write_text(json.dumps(bt))
    monkeypatch.setattr(N, "RESULTS", res)
    F, ctx = N.facts("vX")
    assert {"fiab_bplus_spearman", "fiab_bplus_top20", "fiab_bplus_tendance", "fiab_modele_spearman"} <= set(F.items)
    assert "fiab_c_spearman" not in F.items                         # C retenu : déjà la ligne « modèle »

    class Fake:
        def json(self, **k):
            r = "Version {F:version}."
            return {"resume": [r], "priorites": [r], "aides": [r],
                    "recommandations": {s: {"court": r, "moyen": r} for s in N.SEGS}}
    monkeypatch.setattr(N.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(N, "to_pdf", lambda p: None)
    N.build_note(SimpleNamespace(id="t", output=lambda *a, **k: None), "vX", llm=Fake())
    blob = json.dumps(json.loads((res / "forecast" / "vX" / "note.json").read_text()), ensure_ascii=False)
    assert MENTION in blob and "hors pli" in blob and "n'établit pas de lien de cause à effet" in blob
    assert "H-33" in blob


def test_export_fiabilite_shows_new_candidates_and_mention(tmp_path, monkeypatch):
    """Export : B+ et C face aux références, moyennes hors pli des plis communs (condition H-33) et mention."""
    import json
    from eustrat import export
    from eustrat.forecast.backtest import MENTION
    res = _hidden_results(tmp_path)
    p = res / "forecast" / "backtest.json"
    bt = json.loads(p.read_text())
    m = lambda s, p_, t: {"spearman_croissance": s, "precision_top20_hausse": p_, "tendance_exacte": t, "n_base": 70}
    bt.update({"modele_retenu": "C", "mention_exploratoire": MENTION,
               "choix_du_modele": {"plis": [2023, 2024], "moyennes": {"A": m(.1, .2, .2), "B+": m(.2, .3, .3),
                                                                       "C": m(.3, .4, .4)},
                                   "references": {"stabilite": m(0, .25, .25)}}})
    bt["mesure_2026"]["modeles"].update({"B+": m(.2, .3, .3), "C": m(.3, .4, .4)})
    p.write_text(json.dumps(bt))
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    fiab = export._forecast("fiabilite")
    assert {"B+", "C", "stabilite"} <= set(fiab["Modèle ou référence"])
    oof = fiab[fiab.Usage == "moyenne hors pli (choix et condition)"]
    assert set(oof["Modèle ou référence"]) == {"A", "B+", "C", "stabilite"} and set(oof.Cible) == {"2024, 2025"}
    assert set(fiab["Mention"]) == {MENTION}


def test_note_fiab_text_for_unfitted_candidate_c(monkeypatch, tmp_path):
    """Note : C retenu, le texte de fiabilité dit qu'il a été choisi sur les plis communs, sans réglage ni
    réajustement (il n'apprend rien)."""
    import json
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path, shown=True)
    p = res / "forecast" / "backtest.json"
    bt = json.loads(p.read_text())
    bt.update({"modele_retenu": "C", "choix_du_modele": {"plis": [2023, 2024]},
               "plis_evalues": {"C": [2021, 2022, 2023, 2024]}})
    bt["mesure_2026"]["modeles"]["C"] = bt["mesure_2026"]["modeles"]["A"]
    p.write_text(json.dumps(bt))
    monkeypatch.setattr(N, "RESULTS", res)
    F, _ = N.facts("vX")
    assert F.items["plis"]["texte"] == "2024, 2025"

    class Fake:
        def json(self, **k):
            r = "Version {F:version}."
            return {"resume": [r], "priorites": [r], "aides": [r],
                    "recommandations": {s: {"court": r, "moyen": r} for s in N.SEGS}}
    monkeypatch.setattr(N.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(N, "to_pdf", lambda p: None)
    N.build_note(SimpleNamespace(id="t", output=lambda *a, **k: None), "vX", llm=Fake())
    spec = json.loads((res / "forecast" / "vX" / "note.json").read_text())
    fiab = [b["texte"] for b in spec["blocs"] if b["type"] == "p" and "prévisions naïves" in b["texte"]][0]
    assert "réajusté" not in fiab and "aucun paramètre" in fiab


# --- Correctifs de la relecture finale (couverture de production, 5/12/2026) ---------------------------------

def _raw_midyear():
    """Appels programmés connus au 05/12/2026 : un en décembre 2026 (dans la fenêtre glissante, pas dans « 2027 »),
    un en mars 2027 (dans les deux), un le 10/12/2027 (dans « 2027 », hors fenêtre glissante de 12 mois)."""
    raw = _raw()
    fut = pd.DataFrame({"topic_id": ["m1", "m2", "m3"], "priority_id": ["P1", "P1", "P2"], "score": [0.9] * 3,
                        "category": ["décliné"] * 3, "opening_date": ["2026-12-20", "2027-03-01", "2027-12-10"],
                        "budget_eur": [4e6, 6e6, 9e6], "programme": ["HORIZON"] * 3, "source": ["v1"] * 3})
    raw["links"] = pd.concat([raw["links"], fut], ignore_index=True)
    raw["config"] = {**raw["config"], "programmes_de_travail": {
        "HORIZON": [{"nom": "HE 2026-2027", "adopte": "2025-12-11", "annees": [2026, 2027]}]}}
    return raw


def test_prog_suivante_rolling_window_mid_year():
    """I1 : prog_suivante porte sur la fenêtre (asof, asof + 12 mois], pas sur l'année civile année(asof)+1 ; au
    31/12 les deux coïncident (le test sur le passé ne change pas)."""
    from eustrat.forecast.signals import signals
    s = signals("2026-12-05", raw=_raw_midyear()).set_index("priority_id")
    assert s.prog_suivante["P1"] == pytest.approx(np.log1p(10) - np.log1p(s.aide_budget["P1"] / 1e6))
    assert s.prog_suivante["P2"] == pytest.approx(0.0 - np.log1p(s.aide_budget["P2"] / 1e6))
    raw = _raw_programmed()                                       # 31/12 : année o+1 entière, jusqu'au 31/12
    late = raw["links"].iloc[[-4]].assign(topic_id="n5", opening_date="2024-12-30", budget_eur=3e6)
    raw["links"] = pd.concat([raw["links"], late], ignore_index=True)
    e = signals("2023-12-31", raw=raw).set_index("priority_id")
    assert e.prog_suivante["P1"] == pytest.approx(np.log1p(13) - np.log1p(e.aide_budget["P1"] / 1e6))


def _raw_coverage():
    """Au 05/12/2026 : aides des 12 derniers mois HORIZON 20 M€ (P1) et LIFE 10 M€ (P2) ; appels connus dans la
    fenêtre : HORIZON 10 M€ (P1) ; programme de travail LIFE couvrant 2027 adopté, aucun appel LIFE publié."""
    raw = _raw_midyear()
    past = pd.DataFrame({"topic_id": ["c1", "c2"], "priority_id": ["P1", "P2"], "score": [0.9, 0.9],
                         "category": ["décliné"] * 2, "opening_date": ["2026-05-01", "2026-06-01"],
                         "budget_eur": [20e6, 10e6], "programme": ["HORIZON", "LIFE"], "source": ["v1"] * 2})
    raw["links"] = pd.concat([raw["links"], past], ignore_index=True)
    raw["config"]["programmes_de_travail"]["LIFE"] = [{"nom": "LIFE 2025-2027", "adopte": "2025-04-15",
                                                       "annees": [2025, 2026, 2027]}]
    return raw


def test_next_year_coverage_production():
    """Correctif 1 : part de l'année suivante déjà couverte par des appels connus (fenêtre glissante) / aides des 12
    derniers mois, au total et par programme ; programmes financés sans appel publié pour la fenêtre."""
    from eustrat.forecast.signals import next_year_coverage, signals
    c = next_year_coverage("2026-12-05", raw=_raw_coverage())
    assert c["fenetre"] == {"apres": "2026-12-05", "jusqu_au": "2027-12-05"}
    assert c["appels_connus_eur"] == pytest.approx(10e6) and c["aides_12_mois_eur"] == pytest.approx(30e6)
    assert c["part"] == pytest.approx(1 / 3)
    h, life = c["par_programme"]["HORIZON"], c["par_programme"]["LIFE"]
    assert h["part"] == pytest.approx(0.5) and life["part"] == 0.0 and life["programme_de_travail_adopte"] is True
    assert c["programmes_sans_appels_publies"] == ["LIFE"]
    s = signals("2026-12-05", raw=_raw_coverage()).set_index("priority_id")
    assert s.prog_suivante_eur.to_dict() == pytest.approx({"P1": 10e6, "P2": 0.0, "P3": 0.0})


def test_backtest_records_next_year_coverage_per_fold(monkeypatch, tmp_path):
    """Correctif 1 : chaque pli (et la mesure 2026) garde la part de l'année suivante couverte par des appels connus
    à l'origine (même calcul qu'en production), et la même part rapportée aux aides réalisées de o+1 (H-33)."""
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    for o, pl in disk["plis"].items():
        c = pl["couverture_annee_suivante"]
        assert c["asof"] == f"{o}-12-31" and c["part"] == pytest.approx(.05 * (int(o) - 2019))
        assert "part_sur_aides_cible" in c
    c26 = disk["mesure_2026"]["couverture_annee_suivante"]
    assert c26["asof"] == "2025-12-31" and c26["part"] == pytest.approx(.3) and c26["part_sur_aides_cible"] > 0


def _bt_with_coverage():
    """backtest.json minimal : couverture et C par pli, référence retour vers la moyenne (C perd au pli le moins
    couvert, cible 2025)."""
    m = lambda s: {"spearman_croissance": s, "precision_top20_hausse": .5, "tendance_exacte": .5, "n_base": 60}
    cov = lambda o, p, pc: {"asof": f"{o}-12-31", "part": p, "part_sur_aides_cible": pc}
    plis = {"2021": {"cible": 2022, "modeles": {"C": m(.86), "R": m(.88), "R-stab": m(.80)},
                     "references": {"stabilite": m(0)},
                     "couverture_annee_suivante": cov(2021, .76, .71)},
            "2024": {"cible": 2025, "modeles": {"C": m(.43), "R": m(.60), "R-stab": m(.55)},
                     "references": {"retour_moyenne": m(.57)},
                     "couverture_annee_suivante": cov(2024, .38, .31)}}
    return {"modele_retenu": "C", "plis": plis,
            "mesure_2026": {"modeles": {"C": m(.93), "R": m(.94), "R-stab": m(.90)},
                            "references": {"retour_moyenne": m(.10)},
                            "couverture_annee_suivante": cov(2025, .61, .90)},
            "adoption_R": {"adopte": True, "applique": False}}


def _prod_coverage():
    p = lambda a, b, wp: {"appels_connus_eur": a, "aides_12_mois_eur": b, "part": a / b if b else None,
                          "programme_de_travail_adopte": wp}
    return {"asof": "2026-12-05", "fenetre": {"apres": "2026-12-05", "jusqu_au": "2027-12-05"},
            "annee_suivante": 2027, "appels_connus_eur": 1.7e9, "aides_12_mois_eur": 7.1e9, "part": 1.7 / 7.1,
            "par_programme": {"HORIZON": p(1.7e9, 5.6e9, True), "LIFE": p(0, .3e9, True), "EDF": p(0, .4e9, False)},
            "programmes_sans_appels_publies": ["EDF", "LIFE"]}


def test_coverage_meta_and_warning_lines():
    """Correctif 1 : couverture de production face aux plis testés (lus dans backtest.json, avec la corrélation de
    C), pli perdu contre le retour vers la moyenne, programmes sans appel publié pour l'année suivante."""
    from eustrat.forecast.coverage import coverage_lines, coverage_meta
    cm = coverage_meta(_prod_coverage(), _bt_with_coverage())
    assert [p["cible"] for p in cm["plis"]] == [2022, 2025, 2026]
    assert cm["plis"][1] == {"cible": 2025, "usage": "validation hors pli", "part": .38, "part_sur_aides_cible": .31,
                             "spearman_C": .43, "spearman_retour_moyenne": .57, "spearman_R": .60,
                             "spearman_R_stab": .55}
    assert cm["sous_tous_les_plis"] is True and cm["plis_perdus_contre_retour_moyenne"] == [2025]
    text = " ".join(coverage_lines(cm))
    assert "24 %" in text and "38 %" in text and "0,43" in text and "0,57" in text
    assert "retour vers la moyenne" in text and "plus faible que dans tous les cas du test sur le passé" in text
    assert "LIFE (programme de travail 2027 adopté, appels non publiés)" in text
    assert "FED (aucun programme de travail 2027 connu)" in text
    assert "Horizon Europe : 30 %" in text
    assert cm["mention_J7"] == "test exploratoire : le pli 2025 était connu quand R a été conçu"


def test_below_all_folds_line_chiffres():
    """Ajustement 2 : la ligne de mention renforcée lit tous ses chiffres de cm (part de production, minimum des plis
    mesure comprise, corrélation de rang de C à la mesure) ; vide si la couverture n'est pas sous tous les plis."""
    from eustrat.forecast.coverage import below_all_folds_line, coverage_lines, coverage_meta
    cm = coverage_meta(_prod_coverage(), _bt_with_coverage())
    line = below_all_folds_line(cm).replace("\xa0", " ").replace("\u202f", " ")
    assert line == ("Couverture de production : 24 % des appels de l'an prochain publiés, plus faible que dans tous "
                    "les cas du test sur le passé (minimum 38 %). La fiabilité mesurée (corrélation de rang de C : "
                    "0,93 en 2026) ne s'applique donc pas directement à ces classements : à lire comme fragiles.")
    assert below_all_folds_line(cm) in coverage_lines(cm)
    cm2 = {**cm, "production": {**cm["production"], "part": .42},
           "plis": [{**r, "part": .30} if r["usage"] == "mesure" else r for r in cm["plis"]]}
    other = below_all_folds_line(cm2).replace("\xa0", " ")
    assert "42 %" in other and "minimum 30 %" in other and "24 %" not in other
    assert below_all_folds_line({**cm, "sous_tous_les_plis": False}) == ""
    assert below_all_folds_line({**cm, "sous_tous_les_plis": False}) not in coverage_lines(
        {**cm, "sous_tous_les_plis": False})


def test_note_mention_couverture_faits(monkeypatch, tmp_path):
    """Ajustement 2 : la note porte la mention renforcée en faits tracés (part de production, minimum des plis,
    corrélation 2026 de C), au début de la section des classements et dans la section de fiabilité ; la consigne
    au modèle de langue change donc de version."""
    from eustrat.forecast import note as N
    spec, faits, seen = _build_note_c(monkeypatch, tmp_path)
    assert faits["cov_min_plis"]["valeur"] == pytest.approx(.38) and "backtest.json" in faits["cov_min_plis"]["source"]
    assert faits["cov_part"]["valeur"] == pytest.approx(1.7 / 7.1)
    c26 = faits["cov_pli_2026_c"]          # corrélation de C à la mesure 2026, telle que lue dans backtest.json
    assert "backtest.json" in c26["source"]
    norm = lambda t: t.replace("\xa0", " ").replace("\u202f", " ")
    cle = "ne s'applique donc pas directement à ces classements"
    fiab = norm(" ".join(b.get("texte", "") for b in _section(spec, "Fiabilité")))
    assert "plus faible que dans tous les cas du test sur le passé (minimum 38 %)" in fiab and cle in fiab
    assert f"{c26['texte']} en 2026" in fiab and "{F:" not in fiab
    classements = _section(spec, "Où vont les priorités de l'UE")
    assert classements[0]["type"] == "p" and cle in norm(classements[0]["texte"])
    assert "Couverture de production : 24 %" in norm(classements[0]["texte"])
    assert "couverture de production" in N.J7_USER.lower() and "sous tous les cas" in N.J7_USER
    assert len(N.PROMPT_VERSION) > 0
    assert N.PROMPT_VERSION != "9e1a9d5d6d8e"       # valeur avant l'ajustement 2


def test_forecast_meta_coverage_published_calls_and_medium_term(monkeypatch, tmp_path):
    """Correctifs 1, 2 et 7 : meta.json garde la couverture de production et celles des plis ; chaque priorité dit si
    des appels de l'année suivante sont publiés ; C retenu : le moyen terme recopie le court terme, et meta le dit."""
    from eustrat.forecast.coverage import MEDIUM_COPY
    bt = _bt_with_coverage()
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C",
                              extra={"plis": bt["plis"], "mesure_2026": {**bt["mesure_2026"], "references": {
                                  "stabilite": bt["mesure_2026"]["modeles"]["C"]}}})
    cov = meta["couverture_annee_suivante"]
    assert cov["production"]["part"] == pytest.approx(1.7 / 7.1) and [p["cible"] for p in cov["plis"]] == [2022, 2025,
                                                                                                          2026]
    assert cov["sous_tous_les_plis"] is True
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert f.appels_annee_suivante_publies.to_dict() == {"P1": True, "P2": False, "P3": True, "P4": False, "P5": True}
    assert meta["mention_moyen_terme"] == MEDIUM_COPY
    out, meta = _run_forecast(monkeypatch, tmp_path / "ab", shown=True)
    assert meta["mention_moyen_terme"] is None


def _c_results(tmp_path):
    """Résultats publiés avec C retenu, tendances affichées : couverture de production et des plis, une baisse sans
    appel publié (P1), une nouvelle priorité programmée (P7), mention du moyen terme."""
    import json
    from eustrat.forecast.coverage import MEDIUM_COPY, coverage_meta
    res = _hidden_results(tmp_path, shown=True)
    d = res / "forecast" / "vX"
    tax = res / "taxonomy" / "v1" / "taxonomy.json"
    t = json.loads(tax.read_text())
    t["priorities"].append({"priority_id": "P7", "name_fr": "Priorité 7", "domain_fr": "D"})
    tax.write_text(json.dumps(t))
    fc = pd.read_parquet(d / "forecast.parquet")
    fc["groupe"], fc["appels_annee_suivante_publies"] = "financée", fc.priority_id != "P1"
    fc.loc[fc.priority_id == "P1", "tendance"] = "baisse"
    new = fc[fc.priority_id == "P6"].assign(priority_id="P7", rang=None, tendance=None, confiance=None,
                                            budget_bas=float("nan"), budget_haut=float("nan"), budget_central=4e6,
                                            budget_actuel=0.0, groupe="nouvelle priorité programmée")
    fc = pd.concat([fc, new], ignore_index=True).assign(rang=lambda x: x.rang.astype("Int64"))
    fc.to_parquet(d / "forecast.parquet")
    bt = json.loads((res / "forecast" / "backtest.json").read_text())
    c = _bt_with_coverage()
    bt.update({"modele_retenu": "C", "choix_du_modele": {"plis": [2023, 2024]}, "plis": c["plis"],
               "mention_exploratoire": "test exploratoire"})
    bt["mesure_2026"]["modeles"]["C"] = {**bt["mesure_2026"]["modeles"]["A"], "sous_haut_fourchette": .97}
    bt["mesure_2026"]["couverture_annee_suivante"] = c["mesure_2026"]["couverture_annee_suivante"]
    bt["mesure_2026"]["modeles"].update({k: c["mesure_2026"]["modeles"][k] for k in ("R", "R-stab")})
    bt.update({"adoption_R": c["adoption_R"], "mention_J7": "test exploratoire : le pli 2025 était connu quand R a "
                                                           "été conçu"})
    (res / "forecast" / "backtest.json").write_text(json.dumps(bt))
    meta = json.loads((d / "meta.json").read_text())
    meta.update({"couverture_annee_suivante": coverage_meta(_prod_coverage(), bt), "mention_moyen_terme": MEDIUM_COPY})
    (d / "meta.json").write_text(json.dumps(meta))
    return res


def _build_note_c(monkeypatch, tmp_path, llm_text="Version {F:version}.", edit=None):
    import json
    from eustrat.forecast import note as N
    res = _c_results(tmp_path)
    if edit:
        edit(res)
    monkeypatch.setattr(N, "RESULTS", res)
    seen = {}

    class Fake:
        def json(self, **k):
            seen["user"] = k["user"]
            return {"resume": [llm_text], "priorites": [llm_text], "aides": [llm_text],
                    "recommandations": {s: {"court": llm_text, "moyen": llm_text} for s in N.SEGS}}
    monkeypatch.setattr(N.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(N, "to_pdf", lambda p: None)
    N.build_note(SimpleNamespace(id="t", output=lambda *a, **k: None), "vX", llm=Fake())
    d = res / "forecast" / "vX"
    return json.loads((d / "note.json").read_text()), json.loads((d / "faits.json").read_text()), seen


def _section(spec, title):
    i = next(k for k, b in enumerate(spec["blocs"]) if b["type"] == "h1" and b["texte"] == title)
    out = []
    for b in spec["blocs"][i + 1:]:
        if b["type"] == "h1":
            break
        out.append(b)
    return out


def _edit_bt(**changes):
    """Modifie backtest.json (une valeur None retire la clé)."""
    def edit(res):
        import json
        f = res / "forecast" / "backtest.json"
        bt = json.loads(f.read_text())
        for k, v in changes.items():
            bt.pop(k, None) if v is None else bt.__setitem__(k, v)
        f.write_text(json.dumps(bt))
    return edit


def test_note_faits_j7(monkeypatch, tmp_path):
    """J7 : couverture par programme, R et R-stab face à C, verdict d'adoption et mention exacte, en faits tracés ;
    aucun total prévu, aucun libellé de position détourné."""
    from eustrat.forecast.note import position_words, volume_words
    from eustrat.forecast.coverage import MENTION_J7
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path)
    assert faits["adoption_r"]["texte"] == "non adopté : C gardé" and faits["mention_j7"]["texte"] == MENTION_J7
    assert faits["hyp_h36"]["texte"] == "H-36"
    assert faits["cov_prog_horizon_part"]["texte"].replace("\xa0", " ") == "30 %"
    assert faits["cov_prog_horizon_nom"]["texte"] == "Horizon Europe"
    assert faits["cov_prog_life_part"]["texte"].replace("\xa0", " ") == "0 %"
    assert faits["cov_pli_2025_r"]["texte"] == "0,60" and faits["cov_pli_2025_c"]["texte"] == "0,43"
    assert {"fiab_r_spearman", "fiab_rstab_top20", "fiab_rstab_tendance"} <= set(faits)
    assert "candidat R (test exploratoire)" in faits["fiab_r_spearman"]["libelle"]
    assert "candidat R-stab (test exploratoire)" in faits["fiab_rstab_spearman"]["libelle"]
    fiab = " ".join(b.get("texte", "") for b in _section(spec, "Fiabilité")).replace("\xa0", " ").replace("\u202f", " ")
    assert MENTION_J7 in fiab and "non adopté : C gardé" in fiab and "Horizon Europe" in fiab
    assert "0,60" in fiab and "0,43" in fiab and "{F:" not in fiab
    assert "Horizon Europe 30 %" in fiab and "LIFE 0 %" in fiab
    assert "court_n_remarque_couverture" in faits and "court_n_tendance_passee" not in faits
    assert "court_n_non_classees" not in faits and "non classée" not in fiab
    blob = " ".join(b.get("texte", "") for b in spec["blocs"] if "texte" in b)
    assert not volume_words(blob) and not position_words(blob)
    assert "Un score n'établit pas de lien de cause à effet" in spec["mention"]


def test_note_remarque_couverture_fait(monkeypatch, tmp_path):
    """Modèle C amendé : aucune priorité non classée ; le nombre de priorités classées portant la remarque de couverture
    (κ_i < 0,5) est un fait tracé, cité dans la note ; la remarque figure dans le tableau ; la consigne ne parle plus
    de « non classée »."""
    from eustrat.forecast import note as N
    from eustrat.forecast.coverage import REMARQUE_COUVERTURE_C
    def edit(res):
        f = res / "forecast" / "vX" / "forecast.parquet"
        fc = pd.read_parquet(f)
        fc["couverture_priorite"], fc["non_classee"] = 0.8, False
        fc.loc[fc.priority_id == "P6", "couverture_priorite"] = 0.2
        # N-1 : P1 (baisse, appels de l'an prochain non publiés : position NOT_PUBLISHED) est aussi sous le seuil ;
        # elle ne porte pas la remarque (pas de double mention), donc n'est pas comptée
        fc.loc[fc.priority_id == "P1", "couverture_priorite"] = 0.2
        fc["rang"] = fc.rang.astype("Int64")
        fc.to_parquet(f)
    spec, faits, seen = _build_note_c(monkeypatch, tmp_path, edit=edit)
    fait = faits["court_n_remarque_couverture"]
    assert fait["valeur"] == 1 and faits["moyen_n_remarque_couverture"]["valeur"] == 1
    assert "forecast.parquet" in fait["source"] and "n_non_classees" not in " ".join(faits)
    fiab = " ".join(b.get("texte", "") for b in _section(spec, "Fiabilité")).replace("\xa0", " ").replace("\u202f", " ")
    assert REMARQUE_COUVERTURE_C in fiab and "non classée" not in fiab and "{F:" not in fiab
    tables = " ".join(str(b.get("lignes")) for b in spec["blocs"] if b["type"] == "table" and "lignes" in b
                      and "Faits cités" not in b.get("titre", ""))
    assert "Priorité 5" in tables
    rows = [str(r) for b in spec["blocs"] if b["type"] == "table" and "lignes" in b
            and "Faits cités" not in b.get("titre", "") for r in b["lignes"]]
    p1 = [r for r in rows if "Priorité 1" in r]
    assert p1 and all(REMARQUE_COUVERTURE_C not in r for r in p1)
    assert any("Priorité 6" in r and REMARQUE_COUVERTURE_C in r for r in rows)
    assert "non classée" not in N.J7_USER and REMARQUE_COUVERTURE_C in N.J7_USER


def test_note_modele_r_applique(monkeypatch, tmp_path):
    """R retenu (adoption_R.applique) : modèle lu dans applique, « adopté », R mesuré comme modèle, remarque sur la
    tendance passée comptée, aucun candidat R en double."""
    def edit(res):
        f = res / "forecast" / "vX" / "forecast.parquet"
        fc = pd.read_parquet(f)
        fc["couverture_priorite"] = 0.8
        fc.loc[fc.priority_id.isin(["P5", "P6"]), "couverture_priorite"] = 0.3
        fc["modele"] = "R"
        fc.to_parquet(f)
        _edit_bt(modele_retenu="R", adoption_R={"adopte": True, "applique": True})(res)
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=edit)
    assert faits["modele"]["texte"] == "R" and faits["adoption_r"]["texte"] == "adopté"
    assert faits["fiab_modele_spearman"]["texte"] == "0,94"
    assert "fiab_r_spearman" not in faits and "fiab_rstab_spearman" in faits
    assert faits["court_n_tendance_passee"]["valeur"] == 2 and "court_n_non_classees" not in faits
    fiab = " ".join(b.get("texte", "") for b in _section(spec, "Fiabilité"))
    assert "il n'apprend aucun paramètre" in fiab and "estimée en partie par la tendance passée" in fiab
    assert "adopté" in fiab


def test_note_adopte_sans_applique_reste_non_adopte(monkeypatch, tmp_path):
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path,
                                   edit=_edit_bt(adoption_R={"adopte": True}))
    assert faits["adoption_r"]["texte"] == "non adopté : C gardé"


def test_note_tolere_backtest_reduit(monkeypatch, tmp_path):
    """backtest.json réduit (sans choix_du_modele, adoption_R, mention_J7 ni mesures de R) : aucune exception, faits
    J7 absents plutôt qu'inventés."""
    def edit(res):
        import json
        f = res / "forecast" / "backtest.json"
        bt = json.loads(f.read_text())
        for k in ("choix_du_modele", "adoption_R", "mention_J7"):
            bt.pop(k, None)
        for k in ("R", "R-stab"):
            bt["mesure_2026"]["modeles"].pop(k, None)
        for pl in bt["plis"].values():
            pl["modeles"].pop("R", None)
            pl["modeles"].pop("R-stab", None)
        f.write_text(json.dumps(bt))
        meta = json.loads((res / "forecast" / "vX" / "meta.json").read_text())
        meta["couverture_annee_suivante"].pop("mention_J7", None)
        for r in meta["couverture_annee_suivante"]["plis"]:
            r.pop("spearman_R", None)
        (res / "forecast" / "vX" / "meta.json").write_text(json.dumps(meta))
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=edit)
    assert not {"adoption_r", "mention_j7", "fiab_r_spearman", "cov_pli_2025_r"} & set(faits)
    assert faits["cov_prog_horizon_part"]["texte"].replace("\xa0", " ") == "30 %"
    assert any(b["type"] == "h1" and b["texte"] == "Fiabilité" for b in spec["blocs"])


def test_note_fiabilite_warns_on_production_coverage(monkeypatch, tmp_path):
    """Correctif 1 : section Fiabilité de la note : couverture actuelle face aux plis testés, pli perdu contre le
    retour vers la moyenne, programmes sans appel publié ; faits tracés {F:id} (fiche en annexe)."""
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path)
    fiab = " ".join(b.get("texte", "") for b in _section(spec, "Fiabilité")).replace("\xa0", " ").replace("\u202f", " ")
    assert "24 %" in fiab and "38 %" in fiab and "plus faible que dans tous les cas du test sur le passé" in fiab
    assert "retour vers la moyenne" in fiab and "0,43" in fiab and "LIFE" in fiab
    assert {"cov_part", "cov_appels", "cov_aides", "cov_non_publies", "cov_pli_2025_part", "cov_pli_2025_c"} <= set(faits)
    annex = [r[0] for b in spec["blocs"] if b.get("titre") == "Faits cités" for r in b["lignes"]]
    assert faits["cov_part"]["libelle"] in annex


def test_note_marks_unpublished_baisse_and_new_priorities(monkeypatch, tmp_path):
    """Correctifs 2 et 4 : une baisse sans appel publié est marquée ; les priorités sans aide sont à part."""
    from eustrat.forecast.coverage import NOT_PUBLISHED
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path)
    t = [b for b in spec["blocs"] if b["type"] == "table" and b["titre"].startswith("Priorités les plus porteuses, 2027")][0]
    rows = {r[0].split(". ", 1)[1].split()[0]: r for r in t["lignes"]}
    assert rows["P1"][1] == NOT_PUBLISHED and "P7" not in rows
    assert faits["court_n_moins_bien_non_publies"]["valeur"] == 1
    new = [b for b in spec["blocs"] if b["type"] == "table" and b["titre"].startswith("Nouvelles priorités programmées")]
    assert new and new[0]["lignes"][0][0].startswith("P7") and "Tendance" not in new[0]["colonnes"]
    assert "<NA>" not in str(spec)


def test_note_no_total_and_rejects_volume_wording(monkeypatch, tmp_path):
    """Correctif 5 : aucun total des montants prévus (ni dans la note, ni dans la fiche donnée au modèle) ; une
    formulation sur le volume ou le total fait rejeter le texte du modèle."""
    from eustrat.forecast.note import SEGS, note_commentary, volume_words
    from eustrat.report.facts import Facts
    spec, faits, seen = _build_note_c(monkeypatch, tmp_path)
    assert not [k for k in faits if k.endswith("aides_prevues")] and "Aides prévues par an, toutes" not in seen["user"]
    for w in ("volume global", "Au total", "se resserrent", "resserrement", "enveloppe globale", "montant total"):
        assert volume_words(f"Les aides {w} ici."), w
    assert not volume_words("Les aides actuelles de la priorité.")
    F = Facts()
    F.txt("version", "Version", "vX", "x")
    calls = []

    class Fake:
        def json(self, **k):
            calls.append(k["user"])
            r = "Au total, le volume global de {F:version} se resserre."
            return {"resume": [r], "priorites": [], "aides": [],
                    "recommandations": {s: {"court": "{F:version}", "moyen": "{F:version}"} for s in SEGS}}
    for shown in (True, False):
        with pytest.raises(RuntimeError, match="volume"):
            note_commentary(F, Fake(), shown=shown)
    assert "volume global" in calls[-1]                     # la raison du rejet est renvoyée au modèle


def test_note_c_no_upper_bound_medium_term_mention_and_parameters(monkeypatch, tmp_path):
    """Correctifs 6, 7 et 9 : C retenu, ni « sous le haut de fourchette » ni fait fiab_sous_haut ; mention du moyen
    terme recopié ; « aucun paramètre de classement (retrait et fourchette viennent des erreurs hors pli) »."""
    from eustrat.forecast.coverage import MEDIUM_COPY
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path)
    blob = json.dumps(spec, ensure_ascii=False)
    assert "fiab_sous_haut" not in faits and "sous le haut de fourchette" not in blob
    assert MEDIUM_COPY in blob
    assert "aucun paramètre de classement (retrait et fourchette viennent des erreurs hors pli)" in blob
    assert "il n'apprend aucun paramètre (" not in blob


def test_export_coverage_warning_unpublished_baisse_and_medium_term(tmp_path, monkeypatch):
    """Correctifs 1, 2, 4 et 7 dans l'export : onglet d'avertissements (couverture actuelle face aux plis, programmes
    sans appel publié, moyen terme recopié) ; baisse sans appel publié marquée ; groupe de la priorité."""
    from eustrat import export
    from eustrat.forecast.coverage import MEDIUM_COPY, NOT_PUBLISHED
    res = _c_results(tmp_path)
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    df = export._forecast("priorites").set_index(["horizon", "priority_id"])
    assert df.tendance[("2027-2028", "P1")] == NOT_PUBLISHED and df.tendance[("2027-2028", "P2")] == "mieux placée"
    assert df.groupe[("2027-2028", "P7")] == "nouvelle priorité programmée"
    assert not df.appels_annee_suivante_publies[("2027-2028", "P1")]
    cols = dict(next(c for n, src, c in export.SHEETS if src == "prev:priorites"))
    assert cols["appels_annee_suivante_publies"] and cols["groupe"]
    w = " ".join(export._forecast("avertissements")["Avertissement"]).replace("\xa0", " ")
    assert "24 %" in w and "plus faible que dans tous les cas du test sur le passé" in w and "LIFE" in w
    assert MEDIUM_COPY in w and "n'établit pas de lien de cause à effet" in w
    assert ("Prévisions avertissements", "prev:avertissements") in [(n, s) for n, s, c in export.SHEETS]


def test_export_mention_feuille_previsions(tmp_path, monkeypatch):
    """Ajustement 2 : la ligne de mention renforcée figure en tête (cellule A1) de la feuille des prévisions, l'en-tête
    des colonnes passe en ligne 2 ; absente quand la couverture n'est pas sous tous les plis."""
    import json
    from openpyxl import load_workbook
    from eustrat import export
    from eustrat.forecast.coverage import below_all_folds_line
    res = _c_results(tmp_path)
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    real = export._load
    monkeypatch.setattr(export, "_load", lambda n: real(n) if n.startswith("prev:") else pd.DataFrame())
    meta = json.loads((res / "forecast" / "vX" / "meta.json").read_text())
    line = below_all_folds_line(meta["couverture_annee_suivante"])
    assert line.startswith("Couverture de production : 24 %") or "24" in line
    out = export.build(tmp_path / "out")
    ws = load_workbook(out["xlsx"])["Prévisions priorités"]
    assert ws["A1"].value == line and ws["A2"].value == "Priorité" and ws["A3"].value
    assert load_workbook(out["xlsx"])["Prévisions segments"]["A1"].value != line
    meta["couverture_annee_suivante"]["sous_tous_les_plis"] = False
    (res / "forecast" / "vX" / "meta.json").write_text(json.dumps(meta))
    out = export.build(tmp_path / "out2")
    assert load_workbook(out["xlsx"])["Prévisions priorités"]["A1"].value == "Priorité"


def test_export_mention_feuille_opportunites(tmp_path, monkeypatch):
    """La ligne de mention renforcée figure en A1 de la feuille des opportunités, en-tête en ligne 2, filtres et volets
    décalés ; les CSV restent sans la ligne ; absente quand la couverture n'est pas sous tous les plis."""
    import json
    from openpyxl import load_workbook
    from eustrat import export
    from eustrat.forecast.coverage import below_all_folds_line
    res = _c_results(tmp_path)
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    real = export._load
    monkeypatch.setattr(export, "_load", lambda n: real(n) if n.startswith("prev:") else pd.DataFrame())
    meta = json.loads((res / "forecast" / "vX" / "meta.json").read_text())
    line = below_all_folds_line(meta["couverture_annee_suivante"])
    assert line
    out = export.build(tmp_path / "out")
    if "Prévisions opportunités" not in out["sheets"]:
        raise AssertionError("feuille absente des données de test")
    ws = load_workbook(out["xlsx"])["Prévisions opportunités"]
    assert ws["A1"].value == line and ws["A2"].value == "Horizon" and ws["A3"].value
    assert ws.freeze_panes == "A3" and ws.auto_filter.ref.startswith("A2:")
    assert line not in (tmp_path / "out" / "prev_opportunites.csv").read_text(encoding="utf-8-sig")
    meta["couverture_annee_suivante"]["sous_tous_les_plis"] = False
    (res / "forecast" / "vX" / "meta.json").write_text(json.dumps(meta))
    out = export.build(tmp_path / "out2")
    assert load_workbook(out["xlsx"])["Prévisions opportunités"]["A1"].value == "Horizon"
    # tendances masquées : couverture sous tous les plis mais aucune mention
    meta["couverture_annee_suivante"]["sous_tous_les_plis"] = True
    meta["tendances_affichees"] = False
    (res / "forecast" / "vX" / "meta.json").write_text(json.dumps(meta))
    bp = res / "forecast" / "backtest.json"
    bt = json.loads(bp.read_text())
    bt["tendances_affichees"] = False
    bp.write_text(json.dumps(bt))
    out = export.build(tmp_path / "out3")
    wb = load_workbook(out["xlsx"])
    assert wb["Prévisions opportunités"]["A1"].value == "Horizon"
    assert wb["Prévisions priorités"]["A1"].value != line and "Prévisions priorités" in wb.sheetnames


# --- Libellés de position (spec 2026-12-06-j6-libelles-position) ------------------------------------------------

def test_position_labels_map():
    """Source unique : la valeur stockée (quartile de croissance prévue) s'affiche comme une position relative."""
    from eustrat.forecast.coverage import NOT_PUBLISHED, POSITION_LABELS, trend_label
    assert POSITION_LABELS == {"forte hausse": "très bien placée", "hausse": "mieux placée",
                               "stable": "dans la moyenne", "baisse": "moins bien placée"}
    assert NOT_PUBLISHED == "moins bien placée (appels de l'an prochain non publiés)"
    assert trend_label("baisse", False) == NOT_PUBLISHED
    assert trend_label("baisse", True) == trend_label("baisse", None) == "moins bien placée"
    assert trend_label("forte hausse", True) == "très bien placée" and trend_label("hausse", False) == "mieux placée"
    assert trend_label("stable", False) == "dans la moyenne"
    assert trend_label("non affichée", None) == "non affichée"          # mode tendances masquées inchangé
    assert trend_label(None, True) is None


def test_export_position_column_and_labels(tmp_path, monkeypatch):
    """Export : colonne « Position » et libellés de position ; mode masqué inchangé (colonne absente)."""
    from eustrat import export
    cols = dict(next(c for n, src, c in export.SHEETS if src == "prev:priorites"))
    assert cols["tendance"] == "Position"
    res = _c_results(tmp_path)
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    vals = set(export._forecast("priorites").tendance.dropna())
    assert vals == {"mieux placée", "moins bien placée (appels de l'an prochain non publiés)"}


def test_note_position_facts_table_and_prompt(monkeypatch, tmp_path):
    """Note, tendances affichées : faits, tableau et consignes en libellés de position ; aucun libellé ni identifiant
    de fait (hors mesures de fiabilité) ne parle de hausse ou de baisse."""
    import re
    from eustrat.forecast.coverage import NOT_PUBLISHED
    spec, faits, seen = _build_note_c(monkeypatch, tmp_path)
    assert {"court_top1_position", "court_n_tres_bien_placees", "court_n_mieux_placees", "court_n_dans_la_moyenne",
            "court_n_moins_bien_placees", "court_n_moins_bien_non_publies", "court_moins_bien1"} <= set(faits)
    assert faits["court_n_moins_bien_non_publies"]["valeur"] == 1
    assert faits["court_top1_position"]["texte"] == "mieux placée"
    bad = [k for k, v in faits.items() if not k.startswith("fiab_")
           and re.search(r"hauss|baiss|tendance", f"{k} {v['libelle']} {v['texte']}", re.I)]
    assert not bad, bad
    t = [b for b in spec["blocs"] if b["type"] == "table" and b["titre"].startswith("Priorités les plus porteuses, 2027")][0]
    assert t["colonnes"][1] == "Position" and "Tendance" not in t["colonnes"]
    assert {r[1] for r in t["lignes"]} == {"mieux placée", NOT_PUBLISHED}
    u = seen["user"]
    assert "très bien placée" in u and "moins bien placée" in u and "pas le sens du montant" in u
    assert "monter ou baisser" not in u
    blob = json.dumps(spec, ensure_ascii=False).lower()
    assert "classée en baisse" not in blob and "n'établit pas de lien de cause à effet" in blob


def test_note_hidden_mode_prompt_has_no_position_wording(monkeypatch, tmp_path):
    from eustrat.forecast import note as N
    res = _hidden_results(tmp_path)
    monkeypatch.setattr(N, "RESULTS", res)
    F, _ = N.facts("vX")
    seen = {}

    class Fake:
        def json(self, **k):
            seen["user"] = k["user"]
            r = "Version {F:version}."
            return {"resume": [r], "priorites": [r], "aides": [r],
                    "recommandations": {s: {"court": r, "moyen": r} for s in N.SEGS}}
    N.note_commentary(F, Fake(), shown=False)
    assert "placée" not in seen["user"] and "tendances ne sont pas affichées" in seen["user"]


def test_note_rejects_position_told_as_hausse_or_baisse():
    """Tendances affichées : une priorité dite « en hausse » (ou des aides qui augmentent) fait rejeter le texte ;
    les noms de mesures « Top 20 des hausses », « vingt plus fortes hausses » restent permis."""
    from eustrat.forecast.note import SEGS, note_commentary, position_words
    from eustrat.report.facts import Facts
    for t in ("La priorité P12 est en hausse.", "P3, en forte baisse.", "Les aides de P4 vont diminuer.",
              "P5 augmentera.", "P6 recule."):
        assert position_words(t), t
    assert not position_words("Part des vingt plus fortes hausses retrouvées ; Top 20 des hausses ; tendance exacte.")
    assert not position_words("P12 est mieux placée, P3 moins bien placée ; croissance prévue ; montant actuel.")
    F = Facts()
    F.txt("version", "Version", "vX", "x")
    calls = []

    def fake(text):
        class Fake:
            def json(self, **k):
                calls.append(k["user"])
                return {"resume": [text], "priorites": [], "aides": [],
                        "recommandations": {s: {"court": "{F:version}", "moyen": "{F:version}"} for s in SEGS}}
        return Fake()
    with pytest.raises(RuntimeError, match="position"):
        note_commentary(F, fake("La priorité {F:version} est en hausse."), shown=True)
    assert len(calls) == 3 and "en hausse" in calls[-1]
    assert note_commentary(F, fake("La priorité {F:version} est mieux placée."), shown=True)["resume"] == [
        "La priorité vX est mieux placée."]


def test_position_words_targets_amount_direction_only():
    """I1 : seul un sens de montant attribué à une priorité ou aux aides est rejeté ; « augmenter leurs chances »,
    « augmenter la part des PME » et les noms de mesures restent permis."""
    from eustrat.forecast.note import position_words
    for t in ("Les aides de P76 vont augmenter.", "Cette priorité est en hausse.", "Priorités en baisse.",
              "Les financements devraient diminuer.", "Une hausse des aides est attendue.", "Recul des montants."):
        assert position_words(t), t
    for t in ("Les PME peuvent augmenter leurs chances.", "Il faut augmenter la part des PME dans les consortiums.",
              "Part des plus fortes hausses réelles retrouvées.", "Top 20 des hausses.",
              "Part des vingt plus fortes hausses retrouvées."):
        assert not position_words(t), t


def test_note_position_tables_carry_fixed_definition(monkeypatch, tmp_path):
    """M2 : phrase fixe (hors modèle de langue) à côté des tableaux « Position », même texte que le tableau de bord."""
    from eustrat.app.dashboard_forecast import TREND_NOTE
    from eustrat.forecast.coverage import POSITION_NOTE
    assert TREND_NOTE == POSITION_NOTE and "pas le sens du montant prévu" in POSITION_NOTE
    spec, _, _ = _build_note_c(monkeypatch, tmp_path)
    blocs = spec["blocs"]
    i = next(k for k, b in enumerate(blocs) if b["type"] == "table" and "Position" in b.get("colonnes", []))
    assert any(b["type"] == "p" and b["texte"] == POSITION_NOTE for b in blocs[i - 1:i + 4])


def test_opportunities_hors_prevision():
    """D4 : une priorité sans aide ni appel programmé n'est jamais « priorité d'action » ; elle reste visible à part."""
    from eustrat.forecast.run import opportunities
    from eustrat.forecast.coverage import HORS_PREVISION
    seg = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4"], "segment": "pme",
                        "part_contribution": [.1, .2, .3, .9], "part_projets": .5, "n_entreprises": 3,
                        "concentration_top10": [.9, .8, .7, .1], "part_nouveaux": [.1, .2, .3, .9],
                        "part_concordant": .5})
    fc = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4"], "horizon": "2027-2028",
                       "croissance": [-.5, -.2, .3, np.nan], "score": [-1.0, -.5, .5, 0.0],
                       "groupe": ["financée"] * 3 + ["sans aide ni appel programmé"]})
    none = pd.DataFrame(columns=["priority_id", "topic_id"])
    q = opportunities(fc, seg, none).set_index("priority_id").quadrant
    assert q.to_dict() == {"P1": "secondaire", "P2": "secondaire", "P3": "priorité d'action", "P4": HORS_PREVISION}
    only = opportunities(fc[fc.priority_id == "P4"], seg[seg.priority_id == "P4"], none)
    assert (only.quadrant == HORS_PREVISION).all()                    # Review Focus 5


def test_opportunities_hors_prevision_mediane_et_accessibilite():
    """Spec § 8 : médianes calculées sans les lignes hors prévision ; accessibilité calculée sur toutes les lignes."""
    from eustrat.forecast.run import opportunities
    seg = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4", "P5"], "segment": "pme",
                        "part_contribution": [.1, .2, .5, .6, .9], "part_projets": .5, "n_entreprises": 3,
                        "concentration_top10": [.9, .8, .5, .4, .1], "part_nouveaux": [.1, .2, .5, .6, .9],
                        "part_concordant": .5})
    fc = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4", "P5"], "horizon": "2027-2028",
                       "croissance": [-.5, -.3, 0, .3, np.nan], "score": [-1., -.6, -.2, .5, 0.0],
                       "groupe": ["financée"] * 4 + ["sans aide ni appel programmé"]})
    o = opportunities(fc, seg, pd.DataFrame(columns=["priority_id", "topic_id"])).set_index("priority_id")
    # rangs sur les 5 lignes (P5 compris) : l'accessibilité de P3 vaut 8/15
    assert o.accessibilite.loc["P3"] == pytest.approx(8 / 15)
    # P3 : score -0,2 > médiane des financées (-0,4) mais pas > médiane avec P5 (-0,2) ; accessibilité 8/15 > médiane
    # des financées (13/30) mais pas > médiane avec P5 (8/15)
    assert o.quadrant.loc["P3"] == "priorité d'action"


def test_adoption_verdict_bornes():
    from eustrat.forecast.backtest import adoption_rule, adoption_verdict
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t}
    C = m(.60, .50, .40)
    plis = {str(o): {"modeles": {"C": C, "R": m(.62, .50, .40)}} for o in (2021, 2022, 2023, 2024)}
    m26 = {"C": m(.932, .850, .880), "R": m(.912, .830, .860)}           # exactement −0,02 : passe
    assert adoption_verdict(adoption_rule(), plis, m26, True)[0] is True
    assert adoption_verdict(adoption_rule(), plis, m26, False)[0] is False                    # règle 2026 ratée
    eq = {o: {"modeles": {"C": C, "R": C}} for o in plis}
    assert adoption_verdict(adoption_rule(), eq, m26, True)[0] is False                       # égalité ≠ battre
    bad = {**plis, "2023": {"modeles": {"C": C, "R": m(.75, .47, .40)}}}                      # −0,03 sur un pli
    assert adoption_verdict(adoption_rule(), bad, m26, True)[0] is False
    low = {"C": m26["C"], "R": m(.932, .820, .880)}
    assert adoption_verdict(adoption_rule(), plis, low, True)[0] is False                     # −0,03 en 2026


def test_regle_adoption_ecrite_et_archive_h33(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    old = {"choix_du_modele": {"moyennes": {"C": {}}}, "modele_retenu": "C"}
    (tmp_path / "backtest.json").write_text(json.dumps(old))
    monkeypatch.setattr(B, "OUT", tmp_path / "backtest.json")
    monkeypatch.setattr(B, "ARCHIVE_H33", tmp_path / "backtest_h33.json")
    B._write_rule_first(SimpleNamespace(id="t"))
    disk = json.loads((tmp_path / "backtest.json").read_text())
    assert disk["regle_adoption_R"]["seuil_non_regression"] == 0.02 and disk["regle_adoption_R"]["ecrite_le"]
    assert disk["regle_adoption_R"]["mention"] == B.MENTION_J7
    assert json.loads((tmp_path / "backtest_h33.json").read_text()) == old
    B._write_rule_first(SimpleNamespace(id="t"))                     # relance : archive non écrasée
    assert json.loads((tmp_path / "backtest_h33.json").read_text()) == old


def test_regle_adoption_horodatage_conserve(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    monkeypatch.setattr(B, "OUT", tmp_path / "backtest.json")
    monkeypatch.setattr(B, "ARCHIVE_H33", tmp_path / "backtest_h33.json")
    same = {**B.adoption_rule(), "ecrite_le": "2026-01-01T00:00:00+00:00"}
    (tmp_path / "backtest.json").write_text(json.dumps({"regle_adoption_R": same, "R": "calculé"}))
    B._write_rule_first(SimpleNamespace(id="t"))
    disk = json.loads((tmp_path / "backtest.json").read_text())
    assert disk["regle_adoption_R"] == same                         # règle et horodatage inchangés
    changed = {**same, "seuil_non_regression": 0.05}
    (tmp_path / "backtest.json").write_text(json.dumps({"regle_adoption_R": changed}))
    B._write_rule_first(SimpleNamespace(id="t"))
    new = json.loads((tmp_path / "backtest.json").read_text())["regle_adoption_R"]
    assert new["seuil_non_regression"] == 0.02 and new["ecrite_le"] > "2026-01-01T00:00:00+00:00"
    assert new["regles_precedentes"] == [changed]


def test_run_backtest_ecrit_la_regle_avant_les_plis(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    seen = []
    orig = B._origin

    def spy(o, dom):
        if not seen:                                    # premier calcul d'un pli : la règle est déjà sur disque
            seen.append(json.loads((tmp_path / "backtest.json").read_text()))
        return orig(o, dom)
    monkeypatch.setattr(B, "_origin", spy)
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    assert seen and "regle_adoption_R" in seen[0] and seen[0]["etat"].startswith("règle d'adoption écrite")
    assert disk["regle_adoption_R"] == seen[0]["regle_adoption_R"] == res["regle_adoption_R"]


def test_rule_adoption_written_before_any_r(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    seen = []
    real = B.score_r

    def spy(*a, **k):
        disk = json.loads((tmp_path / "backtest.json").read_text())
        assert "regle_adoption_R" in disk, "R calculé avant l'écriture de la règle d'adoption"
        seen.append(disk["regle_adoption_R"]["ecrite_le"])
        return real(*a, **k)
    monkeypatch.setattr(B, "score_r", spy)
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    assert seen and disk["regle_adoption_R"]["ecrite_le"] == seen[0] <= disk["R_calcule_apres"]


def test_backtest_r_egal_c_si_couverture_complete(monkeypatch, tmp_path):
    from eustrat.forecast.backtest import MENTION_J7
    res, disk = _synthetic_backtest(monkeypatch, tmp_path, kappa=1.0)
    for pl in disk["plis"].values():
        assert pl["modeles"]["R"]["spearman_croissance"] == pytest.approx(pl["modeles"]["C"]["spearman_croissance"])
    assert disk["adoption_R"]["adopte"] is False                    # égalité : R ne bat pas C strictement
    assert disk["modele_retenu"] == disk["modele_retenu_H33"] and disk["mention_J7"] == MENTION_J7


def test_backtest_r_pli_2021_sans_rm(monkeypatch, tmp_path):
    res, disk = _synthetic_backtest(monkeypatch, tmp_path, kappa=0.0)
    p21, p23 = disk["plis"]["2021"]["modeles"], disk["plis"]["2023"]
    assert p21["R"] == p21["R-stab"]                                  # pas de RM inventé en 2021
    assert p23["modeles"]["R"]["spearman_croissance"] == pytest.approx(
        p23["references"]["retour_moyenne"]["spearman_croissance"])  # κ = 0, aucun appel : R = RM
    assert p23["modeles"]["R-stab"]["spearman_croissance"] == 0.0
    assert set(disk["adoption_R"]["par_pli"]) == {"2021", "2022", "2023", "2024"}


def _force_adoption(monkeypatch):
    """Verdict d'adoption forcé à vrai ; final_flag rend un verdict distinct pour le modèle retenu puis pour R."""
    from eustrat.forecast import backtest as B
    calls = iter([(False, {"qui": "C"}), (True, {"qui": "R"})])
    monkeypatch.setattr(B, "final_flag", lambda *a, **k: next(calls))
    monkeypatch.setattr(B, "adoption_verdict", lambda *a, **k: (True, {"ok": True}))


def test_backtest_r_adopte_bascule_modele_retenu(monkeypatch, tmp_path):
    from eustrat.forecast.backtest import MENTION
    from eustrat.forecast import backtest as B
    _force_adoption(monkeypatch)
    monkeypatch.setattr(B, "CANDIDATES", ["C", "A", "B", "A+B", "B+"])      # égalité parfaite : C d'abord
    res, disk = _synthetic_backtest(monkeypatch, tmp_path, foresight=True)
    assert disk["modele_retenu_H33"] == "C" and disk["adoption_R"]["adopte"] is True
    assert disk["adoption_R"]["applique"] is True and disk["modele_retenu"] == "R"
    assert disk["regle_verdict"] == {"qui": "R"} and disk["tendances_affichees"] is True
    assert disk["mention_exploratoire"] == MENTION


def test_backtest_r_adopte_mais_retenu_pas_c(monkeypatch, tmp_path):
    _force_adoption(monkeypatch)
    res, disk = _synthetic_backtest(monkeypatch, tmp_path)
    assert disk["modele_retenu_H33"] != "C" and disk["adoption_R"]["adopte"] is True
    assert disk["adoption_R"]["applique"] is False
    assert disk["modele_retenu"] == disk["modele_retenu_H33"] and disk["regle_verdict"] == {"qui": "C"}


def test_score_r_extremes():
    """κ = 1 partout : R = C (prog_suivante) ; κ = 0 sans appel connu : R ordonne comme le retour vers la moyenne."""
    from eustrat.forecast.models import score_r
    aides = pd.DataFrame({"HORIZON": [10e6, 20e6, 5e6]}, index=["P1", "P2", "P3"])
    connus = pd.Series([12e6, 10e6, 5e6], index=aides.index)
    rm = pd.Series([.3, -.2, .1], index=aides.index)
    r = score_r(connus, aides, {"HORIZON": 1.0}, rm)
    assert r.score.to_numpy() == pytest.approx((np.log1p(connus / 1e6) - np.log1p(aides.HORIZON / 1e6)).to_numpy())
    r0 = score_r(connus * 0, aides, {"HORIZON": 0.0}, rm)
    assert r0.score.to_numpy() == pytest.approx(rm.to_numpy()) and (r0.part_reference_naive == 1).all()
    assert (score_r(connus * 0, aides, {"HORIZON": 0.0}, rm, stab=True).score == 0).all()


def test_score_r_melange_et_plafond():
    from eustrat.forecast.models import score_r
    aides = pd.DataFrame({"HORIZON": [30e6], "LIFE": [10e6], "INNOVFUND": [0.0]}, index=["P1"])
    r = score_r(pd.Series([9e6], index=["P1"]), aides, {"HORIZON": .3, "LIFE": 0.0, "INNOVFUND": 1.31},
                pd.Series([.4], index=["P1"]))
    assert r.couverture_priorite["P1"] == pytest.approx(.75 * .3)                   # parts 3/4 et 1/4
    a_hat = 9e6 + .7 * 30e6 + 1.0 * 10e6
    expected = np.log1p(a_hat / 1e6) - np.log1p(40) + (1 - .225) * .4
    assert r.score["P1"] == pytest.approx(expected) and np.isfinite(r.score).all()


def test_score_r_plafond_kappa():
    """κ_p brut > 1 (appels connus > aides, aides > 0) plafonné à 1 : κ_i = 1, aucune part non couverte négative ;
    κ_p brut < 0 ramené à 0."""
    from eustrat.forecast.models import score_r
    aides = pd.DataFrame({"FI": [10e6, 0.0], "H": [0.0, 10e6]}, index=["P1", "P2"])
    connus = pd.Series([15e6, 2e6], index=aides.index)
    rm = pd.Series([.4, .4], index=aides.index)
    r = score_r(connus, aides, {"FI": 1.5, "H": -0.5}, rm)
    assert r.couverture_priorite["P1"] == pytest.approx(1.0)
    assert r.part_reference_naive["P1"] == pytest.approx(0.0)
    assert r.score["P1"] == pytest.approx(np.log1p(15) - np.log1p(10))          # Â = connus : pas de part négative
    assert r.couverture_priorite["P2"] == pytest.approx(0.0)
    assert r.score["P2"] == pytest.approx(np.log1p((2e6 + 10e6) / 1e6) - np.log1p(10) + .4)


def test_score_r_programme_sans_aides():
    from eustrat.forecast.models import score_r
    aides = pd.DataFrame({"EDIP": [0.0, 0.0], "HORIZON": [5e6, 0.0]}, index=["P1", "P2"])
    r = score_r(pd.Series([1e6, 4e6], index=["P1", "P2"]), aides, {"EDIP": None, "HORIZON": .5}, None)
    assert r.couverture_priorite["P1"] == pytest.approx(.5) and pd.isna(r.couverture_priorite["P2"])
    assert r.score["P2"] == pytest.approx(np.log1p(4))                               # non financée : comme C


def test_r_inputs_coherent_with_signals():
    from eustrat.forecast.signals import r_inputs, signals
    d = r_inputs("2026-12-05", raw=_raw_coverage())
    s = signals("2026-12-05", raw=_raw_coverage()).set_index("priority_id")
    assert d["aides_ip"].sum(axis=1).reindex(s.index).fillna(0).to_dict() == pytest.approx(s.aide_budget.to_dict())
    assert d["connus"].reindex(s.index).fillna(0).to_dict() == pytest.approx(s.prog_suivante_eur.to_dict())
    assert d["kappa_p"]["HORIZON"] == pytest.approx(.5) and d["kappa_p"]["LIFE"] == 0.0


def test_assemble_c_sans_non_classee(monkeypatch, tmp_path):
    """Modèle C : plus aucune priorité « non classée » (colonne conservée, False), rang présent même à κ_i < 0,5,
    y compris à la frontière 0,49 / 0,5 ; non financée NaN."""
    from eustrat.forecast import run as R
    from eustrat.forecast.coverage import SEUIL_COUVERTURE
    assert SEUIL_COUVERTURE == 0.5
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C")
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert "non_classee" in f and not f.non_classee.any() and not pd.isna(f.rang["P2"]) and f.tendance["P2"] is not None
    assert f.couverture_priorite["P2"] == pytest.approx(0.2) and f.couverture_priorite["P3"] == pytest.approx(0.9)
    assert pd.isna(f.couverture_priorite["P1"])
    assert (f.part_reference_naive.dropna() == 0.0).all() and pd.isna(f.part_reference_naive["P1"])
    assert set(f.rang.dropna().index) == {"P2", "P3", "P4", "P5"}
    raw = pd.DataFrame({"aide_budget": [10e6, 10e6], "prog_budget": [0.0, 0.0], "sources": [{}, {}],
                       "aide_croissance": [0.0, 0.0]},
                       index=["X", "Y"])
    from eustrat.forecast.models import FEATURES
    norm = pd.DataFrame(0.5, index=["X", "Y"], columns=FEATURES)
    k = pd.Series({"X": 0.5, "Y": 0.49})
    df = R.assemble(raw, norm, pd.Series({"X": 1.0, "Y": 2.0}), pd.Series(dtype=float), (-.1, .1), {"politique": .25, "aides": .25, "programmation": .25, "contexte": .25},
                    "2027-2028", "C", True, 1.0, couverture=k)
    d = df.set_index("priority_id")
    assert not d.non_classee.any() and d.rang["Y"] == 1 and d.rang["X"] == 2


def test_forecast_modele_r(monkeypatch, tmp_path):
    from eustrat.forecast.backtest import MENTION_J7
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="R",
                              extra={"mention_J7": MENTION_J7, "adoption_R": {"adopte": True, "applique": True}})
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert not f.non_classee.any() and (f.modele == "R").all()
    fin = f[f.budget_actuel > 0]
    assert fin.part_reference_naive.to_numpy() == pytest.approx((1 - fin.couverture_priorite).to_numpy())
    assert pd.isna(f.part_reference_naive["P1"])
    from eustrat.forecast import models as M
    rin = _r_in_fake()
    rr = M.score_r(rin["connus"], rin["aides_ip"], rin["kappa_p"], None)
    assert list(fin.sort_values("rang").index) == list(rr.score[fin.index].sort_values(ascending=False).index)
    assert meta["mention_J7"] == MENTION_J7 and meta["adoption_R"] == {"adopte": True, "applique": True}
    assert meta["mention_moyen_terme"]


def test_prospective_c_r_figee(monkeypatch, tmp_path):
    import hashlib
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C")
    p = tmp_path / "results" / "forecast" / "vX" / "prospective_c_r.parquet"
    d = pd.read_parquet(p)
    assert list(d.columns) == ["priority_id", "score_C", "score_R", "couverture_priorite", "rang_C", "rang_R"]
    pr = meta["prospective"]
    assert pr["fichier"] == "prospective_c_r.parquet" and pr["cible"] == 2027
    assert pr["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest() and len(pr["sha256"]) == 64
    assert pr["comparaison"] == "aides 2027, lisibles vers janvier 2028"
    d = d.set_index("priority_id")
    assert pd.isna(d.rang_C["P1"]) and pd.isna(d.rang_R["P1"]) and d.rang_C.dropna().min() == 1
    assert meta["mention_moyen_terme"] and "adoption_R" in meta


# --- J7 tâche 6 : non classée, remarque, avertissement par programme, export ----------------------------------

def test_position_label_seuil():
    """Sous C la position habituelle est conservée quelle que soit κ_i (plus de « non classée »)."""
    from eustrat.forecast.coverage import NOT_PUBLISHED, MENTION_TENDANCE, trend_label, position_remark
    assert trend_label("forte hausse", True, .49, "C") == "très bien placée"
    assert trend_label("baisse", False, .5, "C") == NOT_PUBLISHED
    assert trend_label("baisse", False, .1, "C") == NOT_PUBLISHED                 # H-35 inchangé
    assert trend_label("hausse", True, float("nan"), "C") == "mieux placée"
    assert trend_label("non affichée", False, .1, "C") == "non affichée"
    assert trend_label("baisse", False, .1, "R") == "moins bien placée"
    assert position_remark(.1, "R") == MENTION_TENDANCE and position_remark(.5, "R") == ""
    assert position_remark(.1, "C") != MENTION_TENDANCE


def test_c_classe_avec_remarque_couverture(monkeypatch, tmp_path):
    """Sous C, κ_i = 0,2 : position C normale, remarque de couverture, rang présent, aucune « non classée »."""
    from eustrat.forecast.coverage import REMARQUE_COUVERTURE_C, trend_label, position_remark
    assert REMARQUE_COUVERTURE_C == "programmes financeurs : appels de l'an prochain en majorité non publiés"
    assert trend_label("hausse", True, .2, "C") == "mieux placée"
    assert position_remark(.2, "C") == REMARQUE_COUVERTURE_C
    assert position_remark(.2, "R") != REMARQUE_COUVERTURE_C
    out, _ = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C")
    f = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert f.couverture_priorite["P2"] == pytest.approx(0.2)
    assert not f.non_classee.any() and not pd.isna(f.rang["P2"])


def test_c_remarque_seuil():
    from eustrat.forecast.coverage import REMARQUE_COUVERTURE_C, position_remark
    assert position_remark(.5, "C") == "" and position_remark(.49, "C") == REMARQUE_COUVERTURE_C
    assert position_remark(float("nan"), "C") == "" and position_remark(None, "C") == ""


def test_coverage_lines_par_programme():
    from eustrat.forecast.coverage import MENTION_TENDANCE, coverage_lines, coverage_meta
    cm = coverage_meta(_prod_coverage(), _bt_with_coverage())
    lines = coverage_lines(cm)
    assert lines[0].startswith("Horizon Europe : 30 %") and "d'appels connus pour" in lines[0]
    assert any("de R" in x for x in lines)
    for x in lines:
        assert "hauss" not in x and "baiss" not in x, x
    cm["modele"] = "R"
    assert MENTION_TENDANCE in " ".join(coverage_lines(cm)) and "moins bien placée" not in " ".join(coverage_lines(cm))


def test_mention_j7_identique_au_backtest():
    from eustrat.forecast import backtest, coverage
    assert coverage.MENTION_J7 == backtest.MENTION_J7


def test_export_j7_colonnes_remarque_et_fiabilite(tmp_path, monkeypatch):
    import json
    from eustrat import export
    from eustrat.forecast.coverage import MENTION_J7, MENTION_TENDANCE, NOT_PUBLISHED, REMARQUE_COUVERTURE_C
    res = _c_results(tmp_path)
    d = res / "forecast" / "vX"
    fc = pd.read_parquet(d / "forecast.parquet")
    fc["modele"] = "C"
    fc["couverture_priorite"] = [.2 if p == "P1" else .9 for p in fc.priority_id]
    fc["part_reference_naive"], fc["non_classee"] = 0.0, False
    fc.to_parquet(d / "forecast.parquet")
    bt = json.loads((res / "forecast" / "backtest.json").read_text())
    c = _bt_with_coverage()
    bt["plis"], bt["adoption_R"] = c["plis"], {"adopte": True, "applique": False}
    bt["mesure_2026"]["modeles"]["R"] = c["mesure_2026"]["modeles"]["R"]
    (res / "forecast" / "backtest.json").write_text(json.dumps(bt))
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    cols = dict(next(c for n, src, c in export.SHEETS if src == "prev:priorites"))
    assert cols["couverture_priorite"] == "Couverture de l'an prochain des programmes financeurs"
    assert cols["part_reference_naive"] == "Part estimée par la tendance passée"
    assert cols["non_classee"] == "Non classée" and cols["remarque"] == "Remarque"
    df = export._forecast("priorites").set_index(["horizon", "priority_id"])
    assert df.tendance[("2027-2028", "P1")] != "non classée : programme sans appels publiés pour l'an prochain"
    assert df.tendance[("2027-2028", "P2")] == "mieux placée" and not df.non_classee.any()
    p1 = df.tendance[("2027-2028", "P1")]
    # F3 : la position NOT_PUBLISHED porte déjà l'information, pas de remarque redondante
    assert df.remarque[("2027-2028", "P1")] == ("" if p1 == NOT_PUBLISHED else REMARQUE_COUVERTURE_C)
    assert df.remarque[("2027-2028", "P2")] == ""
    fc["modele"] = "R"
    fc.to_parquet(d / "forecast.parquet")
    df = export._forecast("priorites").set_index(["horizon", "priority_id"])
    assert df.remarque[("2027-2028", "P1")] == MENTION_TENDANCE and df.remarque[("2027-2028", "P2")] == ""
    fiab = export._forecast("fiabilite")
    r = fiab[fiab["Modèle ou référence"].isin(["R", "R-stab"])]
    assert len(r) and r.Mention.str.contains(MENTION_J7, regex=False).all()
    assert (fiab["Modèle ou référence"] == "adoption de R").any()


def test_opportunities_hors_prevision_seulement_sans_aide_ni_appel():
    """J7 amendé : non_classee ne rend plus une priorité « hors prévision » ; D4 reste (sans aide ni appel programmé)."""
    import pandas as pd
    from eustrat.forecast import run
    fc = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4"],
                       "groupe": ["financée", "financée", "financée", "sans aide ni appel programmé"],
                       "croissance": [.1, .2, .9, .0], "score": [.1, .2, .9, .0],
                       "non_classee": [False, False, True, False]})
    seg = pd.DataFrame({"priority_id": ["P1", "P2", "P3", "P4"], "segment": "pme", "n_entreprises": 3,
                        "part_contribution": [.1, .2, .9, .5], "concentration_top10": [.5, .4, .1, .5],
                        "part_nouveaux": [.1, .2, .9, .5]})
    o = run.opportunities(fc, seg, pd.DataFrame({"priority_id": [], "topic_id": []})).set_index("priority_id")
    assert o.loc["P4", "quadrant"] == run.HORS_PREVISION
    assert (o.drop(index="P4").quadrant != run.HORS_PREVISION).all()


# --- J7 corrections finales : F1 (libellé), F3 (remarque redondante) ---------------------------------------------

def test_f1_libelle_couverture_programmes():
    from eustrat.forecast.coverage import COL_COUVERTURE, REMARQUE_COUVERTURE_C
    assert COL_COUVERTURE == "Couverture de l'an prochain des programmes financeurs"
    assert REMARQUE_COUVERTURE_C.startswith("programmes financeurs : ")


def test_f3_pas_de_remarque_quand_position_not_published():
    """Position NOT_PUBLISHED déjà porteuse de l'information : pas de remarque de couverture ; sinon inchangé."""
    from eustrat.forecast.coverage import NOT_PUBLISHED, REMARQUE_COUVERTURE_C, MENTION_TENDANCE, position_remark, trend_label
    assert trend_label("baisse", False, .2, "C") == NOT_PUBLISHED
    assert position_remark(.2, "C", "baisse", False) == ""
    assert position_remark(.2, "C", "baisse", True) == REMARQUE_COUVERTURE_C
    assert position_remark(.2, "C", "hausse", False) == REMARQUE_COUVERTURE_C
    assert position_remark(.2, "C") == REMARQUE_COUVERTURE_C
    assert position_remark(.2, "R", "baisse", False) == MENTION_TENDANCE


def test_f3_note_cellule_position_sans_double_parenthese(tmp_path, monkeypatch):
    from eustrat.forecast import note as N
    from eustrat.forecast.coverage import NOT_PUBLISHED, REMARQUE_COUVERTURE_C
    r = SimpleNamespace(tendance="baisse", appels_annee_suivante_publies=False, couverture_priorite=.2)
    assert N.position_cell(r, "C") == NOT_PUBLISHED
    r = SimpleNamespace(tendance="baisse", appels_annee_suivante_publies=True, couverture_priorite=.2)
    assert N.position_cell(r, "C").endswith(f"({REMARQUE_COUVERTURE_C})")
    r = SimpleNamespace(tendance="hausse", appels_annee_suivante_publies=False, couverture_priorite=.2)
    assert N.position_cell(r, "C") == f"mieux placée ({REMARQUE_COUVERTURE_C})"


def test_f3_export_remarque_vide_si_not_published(tmp_path, monkeypatch):
    from eustrat import export
    from eustrat.forecast.coverage import NOT_PUBLISHED
    res = _c_results(tmp_path)
    d = res / "forecast" / "vX"
    fc = pd.read_parquet(d / "forecast.parquet")
    fc["modele"], fc["couverture_priorite"] = "C", .2
    fc["part_reference_naive"], fc["non_classee"] = 0.0, False
    fc.loc[fc.priority_id == "P1", ["tendance", "appels_annee_suivante_publies"]] = ["baisse", False]
    fc.to_parquet(d / "forecast.parquet")
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    import eustrat.app.data as D
    monkeypatch.setattr(D, "RESULTS", res)
    df = export._forecast("priorites").set_index(["horizon", "priority_id"])
    assert df.tendance[("2027-2028", "P1")] == NOT_PUBLISHED and df.remarque[("2027-2028", "P1")] == ""
    assert df.remarque[("2027-2028", "P2")] != ""


# --- H-38 : variante causale dans la prévision ---

_CAUSAL_C = {"P1": .5, "P2": -2.0, "P3": 1.5, "P4": -.3, "P5": .9}
_CAUSAL_COLS = ("annee_entree_phare", "effet_annonce", "score_variante_causale")


def _causal_json(decision, adoptee, theta=None):
    return {"decision": {"decision": decision},
            "variante": {"adoptee": adoptee, "theta_production": theta or {"0": .3, "1": .5, "2": .6}},
            "annees_entree": [{"priority_id": "P3", "annee": 2025}, {"priority_id": "P5", "annee": 2026},
                              {"priority_id": "P2", "annee": 2019}, {"priority_id": "P4", "annee": None}]}


def _causal_extra(*models):
    m = {"spearman_croissance": .1, "precision_top20_hausse": .3, "tendance_exacte": .3, "n_base": 5}
    band = {"C+causal": [-0.5, 0.5], "C": [-0.4, 0.4]}
    return {"fourchettes_relatives": {k: band[k] for k in models},
            "retrait_vers_mediane": {k: 0.5 for k in models},
            "mesure_2026": {"modeles": {k: m for k in models}, "references": {"stabilite": m}}}


def test_forecast_variante_causale_appliquee(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import DEMONTRE, MENTION_CAUSALE
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C+causal",
                              causal=_causal_json(DEMONTRE, True), extra=_causal_extra("C+causal", "C"))
    fc = out["forecast"].set_index(["horizon", "priority_id"])
    assert fc.loc[("2027-2028", "P3"), "score"] == pytest.approx(1.5 + .1)
    assert fc.loc[("2027-2028", "P5"), "score"] == pytest.approx(.9 + .2)
    assert fc.loc[("2027-2028", "P2"), "score"] == pytest.approx(-2.0)
    court = fc.xs("2027-2028")
    assert court.score_variante_causale.to_dict() == pytest.approx(court.score.to_dict())
    assert court.effet_annonce.to_dict() == pytest.approx({"P1": 0, "P2": 0, "P3": .1, "P4": 0, "P5": .2})
    long = fc.xs("2028-2034")
    assert long.score.to_dict() == pytest.approx(_CAUSAL_C) and set(long.modele) == {"C"}
    assert long.effet_annonce.isna().all() and long.score_variante_causale.isna().all()
    assert set(court.modele) == {"C+causal"} and fc.loc[("2027-2028", "P3"), "annee_entree_phare"] == 2025
    assert str(fc.annee_entree_phare.dtype) == "Int64" and pd.isna(fc.loc[("2027-2028", "P4"), "annee_entree_phare"])
    assert meta["modele"] == "C+causal" and meta["mention_moyen_terme"]
    assert meta["causalite"]["adoptee"] is True and len(meta["causalite"]["sha256"]) == 64
    assert meta["causalite"]["decision"] == DEMONTRE and meta["causalite"]["mention"] == MENTION_CAUSALE
    assert meta["causalite"]["fichier"] == "causalite.json"


def test_forecast_causal_demontre_non_adopte_score_inchange(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import DEMONTRE
    theta = {"0": .3, "1": None, "2": .6}                       # effet manquant : Δθ = 0 aux délais 1 et 2
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C",
                              causal=_causal_json(DEMONTRE, False, theta))
    court = out["forecast"][out["forecast"].horizon == "2027-2028"].set_index("priority_id")
    assert court.score.to_dict() == pytest.approx(_CAUSAL_C) and set(court.modele) == {"C"}
    assert court.effet_annonce.to_dict() == {p: 0.0 for p in _CAUSAL_C}
    assert court.score_variante_causale.to_dict() == pytest.approx(_CAUSAL_C)
    assert meta["causalite"]["adoptee"] is False


def test_forecast_sans_causalite_inchange(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import NON_DEMONTRE
    out, meta = _run_forecast(monkeypatch, tmp_path / "a", shown=True, modele="C")
    fc = out["forecast"]
    saved = pd.read_parquet(tmp_path / "a" / "results" / "forecast" / "vX" / "forecast.parquet")
    for c in _CAUSAL_COLS:
        assert fc[c].isna().all() and c in saved.columns
    for _, h in fc.groupby("horizon"):
        assert dict(zip(h.priority_id, h.score)) == _CAUSAL_C          # prog_suivante, à l'identique
    assert meta["causalite"] is None
    out, meta = _run_forecast(monkeypatch, tmp_path / "b", shown=True, modele="C",
                              causal=_causal_json(NON_DEMONTRE, False))
    fc2 = out["forecast"]
    assert fc2.effet_annonce.isna().all() and fc2.score_variante_causale.isna().all()
    pd.testing.assert_frame_equal(fc2.drop(columns=list(_CAUSAL_COLS)), fc.drop(columns=list(_CAUSAL_COLS)))
    assert fc2.set_index(["horizon", "priority_id"]).loc[("2027-2028", "P3"), "annee_entree_phare"] == 2025
    assert meta["causalite"]["decision"] == NON_DEMONTRE


def test_forecast_causalite_regle_seule(monkeypatch, tmp_path):
    """Fichier laissé par un calcul interrompu (règle écrite, rien calculé) : scores inchangés."""
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C",
                              causal={"regle": {}, "etat": "règle écrite ; rien n'est calculé"})
    fc = out["forecast"]
    for c in _CAUSAL_COLS:
        assert fc[c].isna().all()
    assert meta["causalite"]["decision"] is None and meta["causalite"]["adoptee"] is False


@pytest.mark.parametrize("causal", ["absent", "non_demontre", "non_adoptee"])
def test_forecast_causal_suffixe_non_justifie_refuse(monkeypatch, tmp_path, causal):
    """backtest.json retient « C+causal » : sans causalite.json qui la justifie, rien n'est publié."""
    from eustrat.forecast.causalite import DEMONTRE, NON_DEMONTRE
    fichier = {"absent": None, "non_demontre": _causal_json(NON_DEMONTRE, True),
               "non_adoptee": _causal_json(DEMONTRE, False)}[causal]
    with pytest.raises(RuntimeError, match="lancer forecast-causalite"):
        _run_forecast(monkeypatch, tmp_path, shown=True, modele="C+causal", causal=fichier,
                      extra=_causal_extra("C+causal", "C"))
    assert not (tmp_path / "results" / "forecast" / "vX" / "forecast.parquet").exists()


def test_forecast_causal_tendances_masquees(monkeypatch, tmp_path):
    """Tendances masquées : le score reste le rang des aides ; les colonnes de la variante gardent base + Δθ."""
    from eustrat.forecast.causalite import DEMONTRE
    out, _ = _run_forecast(monkeypatch, tmp_path, shown=False, modele="C+causal",
                           causal=_causal_json(DEMONTRE, True), extra=_causal_extra("C+causal", "C"))
    fc = out["forecast"]
    assert set(fc.tendance) == {"non affichée"} and fc.budget_central.isna().all()
    court = fc[fc.horizon == "2027-2028"].set_index("priority_id")
    delta = {"P1": 0, "P2": 0, "P3": .1, "P4": 0, "P5": .2}
    assert court.effet_annonce.to_dict() == pytest.approx(delta)
    assert court.score_variante_causale.to_dict() == pytest.approx({p: _CAUSAL_C[p] + delta[p] for p in delta})
    assert court.score.between(0, 1).all() and court.score["P2"] != pytest.approx(_CAUSAL_C["P2"])
    long = fc[fc.horizon == "2028-2034"]
    assert long.effet_annonce.isna().all() and long.score_variante_causale.isna().all()


# --- H-38 : note, section « Effet des annonces phares » ---

_TITRE_CAUSAL = "Effet des annonces phares"


def _causal_note_json(decision, adoptee=False):
    """`causalite.json` minimal (formes de `causalite_run.build`)."""
    from eustrat.forecast.causalite import DEMONTRE, INSUFFISANT
    vide = decision == INSUFFISANT
    ok = decision == DEMONTRE

    def delai(e, effet):
        known = effet is not None
        return {"delai": e, "effet": effet, "bas": effet - .1 if known else None,
                "haut": effet + .1 if known else None, "n_traites": 7 if known else 0, "cases": 2 if known else 0,
                "statut": "estimé" if known else "non estimable"}
    values = {-3: .02, -2: -.04, -1: 0.0, 0: None if vide else .25, 1: None if vide else .5, 2: None}
    return {"decision": {"decision": decision, "texte": decision if vide or ok else
                         decision + " : intervalle de l'effet après contenant 0",
                         "conditions": {}, "condition_echouee": []},
            "tests": {"tendances_avant": not vide, "effet_apres": ok, "placebos": ok},
            "vagues": {"2022": 4, "2023": 3, "2024": 0, "2025": 2},
            "delais": [delai(e, v) for e, v in values.items()],
            "effet_apres": {"effet": None if vide else .4, "bas": None if vide else .1,
                            "haut": None if vide else .7, "n_traites": 0 if vide else 9},
            "controle_effets_fixes": {"coefficients": {"-4": .9, "-3": None, "-2": -.01, "0": .12, "1": 0.0,
                                                       "2": None}, "mention": "x"},
            "placebos": {"p": None if vide else .012, "n": 50, "resume": {}},
            "variante": {"calculee": ok, "adoptee": adoptee}}


def _with_causal(decision, adoptee=False):
    def edit(res):
        (res / "forecast" / "vX" / "causalite.json").write_text(
            json.dumps(_causal_note_json(decision, adoptee), ensure_ascii=False), encoding="utf-8")
    return edit


def _section_text(spec):
    text = " ".join(b.get("texte", "") + " ".join(b.get("items", [])) for b in _section(spec, _TITRE_CAUSAL))
    return text.replace("\xa0", " ").replace("\u202f", " ")


def test_note_section_annonces_phares(monkeypatch, tmp_path):
    from eustrat.forecast.note import position_words, trend_words, volume_words
    from eustrat.forecast.causalite import MENTION_CAUSALE, MENTION_CONTROLE, NON_DEMONTRE
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=_with_causal(NON_DEMONTRE))
    text = _section_text(spec)
    assert MENTION_CAUSALE in text and MENTION_CONTROLE in text and "{F:" not in text
    assert not position_words(text) and not trend_words(text) and not volume_words(text)
    assert not re.search(r"hauss|baiss", text, re.I) and not re.search(r"None|\bnan\b", text)
    assert faits["caus_variante"]["texte"] == "non calculée : effet non démontré" and faits["hyp_h38"]["texte"] == "H-38"
    assert "Pas d'effet démontrable" in text and "non remplie" in text
    assert faits["caus_apres"]["texte"] == "+0,40" and faits["caus_n_traites"]["valeur"] == 9
    assert faits["caus_vague_2022"]["valeur"] == 4 and faits["caus_vague_2024"]["valeur"] == 0
    assert faits["caus_e_m2"]["texte"] == "-0,04" and faits["caus_e_2"]["texte"] == "non estimable"
    assert faits["caus_e_2_bas"]["texte"] == faits["caus_fe_m3"]["texte"] == "non estimable"
    assert faits["caus_fe_1"]["texte"] == "0,00" and faits["caus_fe_2"]["texte"] == "non estimable"
    assert "2019, 2020 et 2021" in text and faits["caus_p_placebo"]["texte"].replace("\xa0", " ") == "1,2 %"
    assert all(v["source"] for v in faits.values())
    assert faits["caus_apres"]["source"] == "results/forecast/vX/causalite.json"
    titres = [b["texte"] for b in spec["blocs"] if b["type"] == "h1"]
    assert titres.index("Fiabilité") + 1 == titres.index(_TITRE_CAUSAL)
    annex = [r[0] for b in spec["blocs"] if b.get("titre") == "Faits cités" for r in b["lignes"]]
    assert faits["caus_apres"]["libelle"] in annex
    assert "H-27 à H-38" in json.dumps(spec, ensure_ascii=False)
    assert "Un score n'établit pas de lien de cause à effet" in spec["mention"]


def test_note_annonces_phares_donnees_insuffisantes(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import INSUFFISANT
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=_with_causal(INSUFFISANT))
    text = _section_text(spec)
    assert INSUFFISANT in text and "non testé" in text
    assert "remplie" not in text and "échec" not in text and "contenant 0" not in text and "Placebos :" not in text
    assert faits["caus_apres"]["texte"] == faits["caus_e_0"]["texte"] == "non estimable"
    assert faits["caus_p_placebo"]["texte"] == "non estimable"
    assert not re.search(r"None|\bnan\b", text)


@pytest.mark.parametrize("contenu", [None, {"regle": {}, "etat": "règle écrite ; rien n'est calculé"}])
def test_note_sans_causalite_pas_de_section(monkeypatch, tmp_path, contenu):
    def edit(res):
        if contenu is not None:
            (res / "forecast" / "vX" / "causalite.json").write_text(json.dumps(contenu), encoding="utf-8")
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=edit)
    assert _TITRE_CAUSAL not in [b.get("texte") for b in spec["blocs"]]
    assert not [k for k in faits if k.startswith("caus_")]


@pytest.mark.parametrize("base", ["C", "R"])
def test_note_variante_retenue_mention(monkeypatch, tmp_path, base):
    from eustrat.forecast.causalite import DEMONTRE, MENTION_SCORE_VARIANTE
    nom = base + "+causal"

    def edit(res):
        f = res / "forecast" / "backtest.json"
        bt = json.loads(f.read_text())
        bt["mesure_2026"]["modeles"][nom] = {**bt["mesure_2026"]["modeles"][base], "spearman_croissance": .91}
        bt["modele_retenu"] = nom
        bt["plis_evalues"] = {base: [2021, 2022, 2023, 2024]}
        if base == "R":
            bt["adoption_R"] = {"adopte": True, "applique": True}
        f.write_text(json.dumps(bt))
        _with_causal(DEMONTRE, adoptee=True)(res)
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=edit)
    assert faits["modele"]["texte"] == nom and faits["fiab_modele_spearman"]["texte"] == "0,91"
    # plis de la base : C lit les plis du choix (H-33), R les plis de réglage (H-36)
    assert faits["plis"]["texte"] == ("2024, 2025" if base == "C" else "2022, 2023, 2024, 2025")
    assert f"fiab_{base.lower()}_spearman" not in faits          # la base n'est pas un « candidat » en double
    assert MENTION_SCORE_VARIANTE in spec["mention"]
    assert "Un score n'établit pas de lien de cause à effet" not in json.dumps(spec, ensure_ascii=False)
    fiab = " ".join(b.get("texte", "") for b in _section(spec, "Fiabilité"))
    assert "effet des annonces phares (H-38)" in fiab and "sans réglage" in fiab and "aucun paramètre" in fiab
    assert ("Règle d'adoption de R : adopté" in fiab) is (base == "R")
    text = _section_text(spec)
    assert faits["caus_variante"]["texte"] == "adoptée" and "s'écarte en moyenne de +0,40" in text
    assert "95 %" in text and faits["caus_niveau"]["texte"].replace("\xa0", " ") == "95 %"


def test_note_annonces_phares_variante_non_adoptee(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import DEMONTRE
    _, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=_with_causal(DEMONTRE))
    assert faits["caus_variante"]["texte"] == "non adoptée : modèle retenu inchangé"


# --- H-38 : export de la causalité, mention de la variante ------------------------------------------------------

def _causal_export(tmp_path, monkeypatch, causal):
    import json
    from eustrat import export
    import eustrat.app.data as D
    res = _c_results(tmp_path)
    if causal is not None:
        (res / "forecast" / "vX" / "causalite.json").write_text(json.dumps(causal), encoding="utf-8")
    monkeypatch.setattr(export, "RESULTS", res)
    monkeypatch.setattr(export, "_version", lambda: "vX")
    monkeypatch.setattr(D, "RESULTS", res)
    real = export._load
    monkeypatch.setattr(export, "_load", lambda n: real(n) if n.startswith("prev:") else pd.DataFrame())
    return res, export


def _causal_res(decision="effet non démontré"):
    d = lambda e, v, n, s="estimé": {"delai": e, "effet": v, "bas": v, "haut": v, "n_traites": n, "statut": s}
    return {"delais": [d(-3, .01, 5), d(-2, -.02, 7), d(-1, 0.0, 9, "0 par construction"), d(0, .1, 9), d(1, .2, 6),
                       d(2, None, 0, "non estimable")],
            "effet_apres": {"effet": .14, "bas": -.02, "haut": .33, "n_traites": 9},
            "decision": {"decision": decision, "texte": decision}, "placebos": {"p": .21},
            "controle_effets_fixes": {"coefficients": {"0": .12, "1": None}},
            "variante": {"calculee": False, "adoptee": False}}


def test_export_feuille_causalite(tmp_path, monkeypatch):
    from openpyxl import load_workbook
    from eustrat.forecast.causalite import MENTION_CAUSALE, MENTION_CONTROLE
    from eustrat.forecast.causalite_run import HEADERS_DELAIS
    _, export = _causal_export(tmp_path, monkeypatch, _causal_res())
    names = [n for n, s, c in export.SHEETS]
    assert names.index("Causalité") == names.index("Prévisions avertissements") + 1
    out = export.build(tmp_path / "out")
    assert "Causalité" in out["sheets"]
    rows = list(load_workbook(out["xlsx"])["Causalité"].iter_rows(values_only=True))
    head, rows = list(rows[0]), [dict(zip(rows[0], r)) for r in rows[1:]]
    assert head == list(HEADERS_DELAIS.values()) and not {"pic", "name"} & set(head)
    assert [r["Délai (années)"] for r in rows] == [-3, -2, -1, 0, 1, 2, "Effet moyen après", "Décision",
                                                   "Part des placebos", "Contrôle à effets fixes", "Variante"]
    assert all(r["Mention"] == MENTION_CAUSALE for r in rows)
    assert [rows[5][k] for k in ("Effet (écart de log)", "Bas (95 %)", "Haut (95 %)")] == ["non estimable"] * 3
    by = {r["Délai (années)"]: r for r in rows}
    assert by["Effet moyen après"]["Effet (écart de log)"] == .14
    assert by["Décision"]["Statut"] == "effet non démontré" and by["Part des placebos"]["Statut"] == "0,210"
    ctl = by["Contrôle à effets fixes"]["Statut"]
    assert MENTION_CONTROLE in ctl and "+1 : non estimable" in ctl
    assert by["Variante"]["Statut"] == "non calculée"


def test_export_causalite_donnees_insuffisantes(tmp_path, monkeypatch):
    from eustrat.forecast.causalite import INSUFFISANT
    res = _causal_res(INSUFFISANT)
    res["effet_apres"] = {"effet": None, "bas": None, "haut": None, "n_traites": 0}
    res["placebos"] = {"p": None}
    _, export = _causal_export(tmp_path, monkeypatch, res)
    by = export._forecast("causalite").set_index("Délai (années)")
    assert by.loc["Part des placebos", "Statut"] == "non testé"
    assert by.loc["Effet moyen après", "Effet (écart de log)"] == "non estimable"
    assert by.loc["Effet moyen après", "Statut"] == "non estimable"
    assert not by.Statut.astype(str).str.contains("échec").any()


@pytest.mark.parametrize("causal", [None, {"etat": "règle écrite ; rien n'est calculé"}])
def test_export_sans_causalite(tmp_path, monkeypatch, causal):
    from openpyxl import load_workbook
    _, export = _causal_export(tmp_path, monkeypatch, causal)
    out = export.build(tmp_path / "out")
    assert "Causalité" not in out["sheets"] and "Causalité" in out["missing"]
    wb = load_workbook(out["xlsx"])
    assert "Causalité" not in wb.sheetnames
    assert any("Causalité : pas encore produit" in str(r[0]) for r in wb["Lisez-moi"].iter_rows(values_only=True))


@pytest.mark.parametrize("shown", [True, False])
def test_export_score_variante_jamais_si_tendances_masquees(tmp_path, monkeypatch, shown):
    res, export = _causal_export(tmp_path, monkeypatch, None)
    d = res / "forecast" / "vX"
    pd.read_parquet(d / "forecast.parquet").assign(score_variante_causale=.5).to_parquet(d / "forecast.parquet")
    if not shown:
        for p in (d / "meta.json", res / "forecast" / "backtest.json"):
            j = json.loads(p.read_text())
            j["tendances_affichees"] = False
            p.write_text(json.dumps(j))
        assert "score_variante_causale" not in export._forecast("priorites")
    out = export.build(tmp_path / "out")
    assert "score_variante_causale" not in (tmp_path / "out" / "prev_priorites.csv").read_text(encoding="utf-8-sig")
    assert "Prévisions priorités" in out["sheets"]


@pytest.mark.parametrize("base", ["C", "R"])
def test_coverage_libelles_de_la_variante(base):
    from eustrat.forecast.coverage import missing_programmes_line, position_remark, trend_label
    for args in (("baisse", False, .2), ("hausse", True, .2), ("baisse", True, .9)):
        t, pub, k = args
        assert trend_label(t, pub, k, base + "+causal") == trend_label(t, pub, k, base)
        assert position_remark(k, base + "+causal", t, pub) == position_remark(k, base, t, pub)
    assert trend_label("hausse", True, .9, None) == "mieux placée"
    cm = lambda m: {"modele": m, "production": {"annee_suivante": 2027, "programmes_sans_appels_publies": ["LIFE"]}}
    assert missing_programmes_line(cm(base + "+causal")) == missing_programmes_line(cm(base))


def test_export_variante_mention_et_remarques(tmp_path, monkeypatch):
    from eustrat.forecast.backtest import MENTION  # noqa: F401
    from eustrat.forecast.causalite import MENTION_SCORE_VARIANTE
    from eustrat.forecast.coverage import MENTION_J7, MENTION_TENDANCE
    res, export = _causal_export(tmp_path, monkeypatch, None)
    d = res / "forecast" / "vX"
    fc = pd.read_parquet(d / "forecast.parquet")
    fc["modele"] = "R+causal"
    fc["couverture_priorite"] = [.2 if p == "P1" else .9 for p in fc.priority_id]
    fc.to_parquet(d / "forecast.parquet")
    meta = json.loads((d / "meta.json").read_text())
    (d / "meta.json").write_text(json.dumps({**meta, "modele": "R+causal"}))
    bp = res / "forecast" / "backtest.json"
    bt = json.loads(bp.read_text())
    bt["modele_retenu"] = "R+causal"
    bt["mesure_2026"]["modeles"]["R+causal"] = bt["mesure_2026"]["modeles"]["R"]
    bp.write_text(json.dumps(bt))
    df = export._forecast("priorites").set_index(["horizon", "priority_id"])
    assert df.remarque[("2027-2028", "P1")] == MENTION_TENDANCE
    w = export._forecast("avertissements")["Avertissement"].tolist()
    assert any(MENTION_SCORE_VARIANTE in x for x in w)
    assert not any("Un score de prévision n'établit pas" in x for x in w)
    fiab = export._forecast("fiabilite")
    assert fiab[fiab["Modèle ou référence"] == "R+causal"].Mention.str.contains(MENTION_J7, regex=False).all()
    assert fiab[fiab["Modèle ou référence"] == "adoption de R"].Retenu.all()
