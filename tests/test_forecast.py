"""Tests J6 (prévision) : aucun appel réseau ni modèle."""
from types import SimpleNamespace

import pandas as pd
import pytest


def test_history_calls_scope(tmp_path, monkeypatch):
    from eustrat.forecast import history
    from eustrat.config import RESULTS
    calls = pd.DataFrame({"topic_id": ["A", "B", "C"], "opening_date": ["2021-03-01", "2022-12-31", "2023-02-01"]})
    monkeypatch.setattr(history.ft, "collect_calls", lambda since, run=None: calls)
    seen = {}
    monkeypatch.setattr(history, "run_q1", lambda run, **k: seen.update(k) or {"meta": {}})
    monkeypatch.setattr(history, "PROCESSED", tmp_path)
    out = history.history_calls(SimpleNamespace(id="t"))
    assert out.topic_id.tolist() == ["A", "B"] and seen["calls"].topic_id.tolist() == ["A", "B"]
    assert seen["out_dir"] == history.HIST
    assert history.HIST not in (RESULTS / "q1" / "v1", RESULTS / "q1" / "2026-12")
    assert (tmp_path / "calls_2021_2022.parquet").exists()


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
