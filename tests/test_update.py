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
