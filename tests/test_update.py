"""Tests J5 (mise à jour mensuelle) : aucun appel réseau ni modèle."""
from datetime import date

import pytest


def test_results_version_and_stamp(tmp_path, monkeypatch):
    from eustrat import versions
    monkeypatch.setattr(versions, "RESULTS", tmp_path)
    monkeypatch.setattr(versions, "current", lambda: {"version": "v1"})
    assert versions.results_version() == "v1"
    versions.publish("2027-01")
    assert versions.results_version() == "2027-01"
    d = tmp_path / "q1" / "2027-01"; d.mkdir(parents=True)
    assert versions.stamp(d) is None
    (d / "PUBLISHED").write_text('{"run_id": "r1"}')
    assert versions.stamp(d) == {"run_id": "r1", "kind": "publiée automatiquement"}
    (d / "VALIDATED").write_text('{"run_id": "r0"}')
    assert versions.stamp(d)["kind"] == "validée"
    assert versions.monthly_version(date(2027, 1, 2)) == "2027-01"


class _Stop(Exception):
    pass


def test_q2_accepts_same_month_q1(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from eustrat.matching import q2
    monkeypatch.setattr(q2, "RESULTS", tmp_path)
    monkeypatch.setattr(q2, "current", lambda: {"version": "v1", "priorities": []})
    monkeypatch.setattr(q2, "scope", lambda: (_ for _ in ()).throw(_Stop()))
    (tmp_path / "q1" / "2027-01").mkdir(parents=True)
    (tmp_path / "q1" / "2026-12").mkdir(parents=True)
    run = SimpleNamespace(id="t", record={"models": {}, "prompts": {}})
    with pytest.raises(_Stop):  # garde franchie : Q1 du même mois, pas encore tamponné
        q2.run_q2(run, llm=object(), version="2027-01", q1_version="2027-01")
    with pytest.raises(RuntimeError, match="Q1 doit être validé"):
        q2.run_q2(run, llm=object(), version="2027-01", q1_version="2026-12")
