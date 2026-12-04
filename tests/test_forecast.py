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
