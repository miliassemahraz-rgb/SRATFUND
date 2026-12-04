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


def _cache(path, entries, calls):
    import sqlite3
    path.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path / "llm.sqlite")
    from eustrat.update.state import _ensure
    _ensure(c)
    c.executemany("INSERT INTO cache VALUES (?, ?, ?)", entries)
    c.executemany("INSERT INTO calls (ts, run_id, purpose, model, request_id) VALUES (?, ?, ?, ?, ?)", calls)
    c.commit(); c.close()


def test_snapshot_restore_roundtrip(tmp_path):
    import sqlite3
    import numpy as np
    from eustrat.update.state import restore, snapshot
    src = tmp_path / "src"
    _cache(src, [("k1", '{"a": 1}', "t1"), ("k2", '{"b": 2}', "t2")], [("t1", "r1", "q1", "m", "req1")])
    (src / "emb" / "m1").mkdir(parents=True)
    np.save(src / "emb" / "m1" / "h1.npy", np.arange(3.0))
    etat = tmp_path / "etat"
    assert snapshot(etat, "2027-01-02", cache=src) == {"llm": 3, "emb": 1}
    assert snapshot(etat, "2027-01-02", cache=src) == {"llm": 0, "emb": 0}
    dst = tmp_path / "dst"
    assert restore(etat, cache=dst) == {"llm": 3, "emb": 1}
    c = sqlite3.connect(dst / "llm.sqlite")
    assert dict(c.execute("SELECT key, response FROM cache")) == {"k1": '{"a": 1}', "k2": '{"b": 2}'}
    assert (dst / "emb" / "m1" / "h1.npy").exists()


def test_restore_missing_branch(tmp_path):
    from eustrat.update.state import restore
    assert restore(tmp_path / "absent", cache=tmp_path / "c") == {"llm": 0, "emb": 0}


def test_snapshot_refuses_raw(tmp_path):
    from eustrat.update.state import snapshot
    (tmp_path / "etat" / "raw").mkdir(parents=True)
    (tmp_path / "etat" / "raw" / "x").write_text("x")
    with pytest.raises(ValueError):
        snapshot(tmp_path / "etat", "2027-01-02", cache=tmp_path / "c")


def _stage(d, n=100, drop=None):
    import pandas as pd
    from eustrat.update.checks import EXPECTED
    d.mkdir(parents=True, exist_ok=True)
    for name, cols in EXPECTED.items():
        df = pd.DataFrame({c: ["x"] * n for c in cols if c != drop})
        df.to_parquet(d / f"{name}.parquet", index=False)


def test_check_sources(tmp_path):
    from eustrat.update.checks import EXPECTED, check, volumes
    assert set(EXPECTED) == {"calls", "ft_projects", "ft_participants", "cordis_projects", "cordis_participants",
                             "fts"}
    _stage(tmp_path / "ok")
    assert check(tmp_path / "ok", None) == []
    _stage(tmp_path / "bad", drop="description")
    assert any("colonne absente" in m for m in check(tmp_path / "bad", None))
    prev = {k: 100 for k in volumes(tmp_path / "ok")}
    _stage(tmp_path / "low", n=79)
    assert any("seuil 80 %" in m for m in check(tmp_path / "low", prev))
    _stage(tmp_path / "edge", n=80)
    assert check(tmp_path / "edge", prev) == []
    (tmp_path / "edge" / "fts.parquet").unlink()
    assert any("fichier absent" in m for m in check(tmp_path / "edge", prev))


def _version_dir(root, v, calls, projects, statuses, declined, partial):
    import pandas as pd
    (root / "q1" / v).mkdir(parents=True); (root / "q2" / v).mkdir(parents=True)
    pd.DataFrame({"topic_id": calls}).to_parquet(root / "q1" / v / "calls_summary.parquet")
    pd.DataFrame({"priority_id": ["P01", "P02"], "n_calls_declined": declined, "n_calls_partial": partial}
                 ).to_parquet(root / "q1" / v / "priorities_summary.parquet")
    pd.DataFrame({"project_id": projects, "status": statuses}).to_parquet(root / "q2" / v / "projects_summary.parquet")


def test_diff(tmp_path, monkeypatch):
    from eustrat.update import journal
    monkeypatch.setattr(journal, "RESULTS", tmp_path)
    _version_dir(tmp_path, "v1", ["T1", "T2"], ["P1", "P2"], ["concordant", "réorienté"], [2, 0], [0, 1])
    _version_dir(tmp_path, "2027-01", ["T1", "T2", "T3"], ["P1", "P2", "P3"],
                 ["concordant", "réorienté", "réorienté"], [0, 0], [1, 1])
    d = journal.diff("v1", "2027-01")
    assert d["new_calls"] == ["T3"] and d["new_projects"] == ["P3"]
    assert abs(d["status_shares"]["concordant"]["écart"] - (1 / 3 - 1 / 2)) < 1e-9
    assert d["priority_changes"] == [{"priority_id": "P01", "avant": "décliné", "après": "partiel"}]
    journal.write(tmp_path / "updates" / "2027-01", {"version": "2027-01", "diff": d, "steps": []})
    assert (tmp_path / "updates" / "2027-01" / "journal.json").exists()
    assert "2027-01" in (tmp_path / "updates" / "2027-01" / "journal.md").read_text(encoding="utf-8")


def test_queued_texts():
    import pandas as pd
    from eustrat.update.journal import queued_texts
    known = pd.DataFrame({"celex": ["A", "B"]})
    cands = pd.DataFrame({"celex": ["A", "B", "C"], "subject": ["a", "b", "c"]})
    assert queued_texts(cands, known).celex.tolist() == ["C"]


@pytest.fixture
def monthly_env(tmp_path, monkeypatch):
    """Orchestration avec toutes les étapes lourdes simulées ; sources conformes dans un stage temporaire."""
    from eustrat import versions
    from eustrat.update import journal, monthly
    res = tmp_path / "results"
    for mod in (versions, journal, monthly):
        monkeypatch.setattr(mod, "RESULTS", res)
    monkeypatch.setattr(versions, "current", lambda: {"version": "v1"})
    stage = tmp_path / "stage"
    monkeypatch.setattr(monthly, "STAGE", stage)
    calls = []

    def rec(name, effect=None):
        def f(*a, **k):
            calls.append(name)
            if effect:
                effect()
        return f

    def q_out():
        for q in ("q1", "q2"):
            (res / q / "2027-01").mkdir(parents=True, exist_ok=True)
            (res / q / "2027-01" / "meta.json").write_text("{}")

    monkeypatch.setattr(monthly, "_restore", rec("restore"))
    monkeypatch.setattr(monthly, "_snapshot", rec("snapshot"))
    monkeypatch.setattr(monthly, "_collect", rec("collect", lambda: _stage(stage)))
    monkeypatch.setattr(monthly, "_build", rec("build"))
    monkeypatch.setattr(monthly, "_q1", rec("q1", q_out))
    for n in ("_q2", "_origin", "_persons", "_resummarise", "_export", "_report"):
        monkeypatch.setattr(monthly, n, rec(n.strip("_")))
    monkeypatch.setattr(monthly, "_candidates", lambda: __import__("pandas").DataFrame({"celex": []}))
    monkeypatch.setattr(monthly, "_diff", lambda a, b: {})
    monkeypatch.setattr(monthly, "_alert", lambda title, body: calls.append("alert") or "https://issue")
    versions.publish("v1")
    return SimpleNS(monthly=monthly, res=res, calls=calls, etat=tmp_path / "etat")


class SimpleNS:
    def __init__(self, **k): self.__dict__.update(k)


def test_monthly_failure_keeps_current(monthly_env):
    e = monthly_env
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2), simulate_format_change=True)
    assert not out["ok"]
    assert (e.res / "CURRENT").read_text().strip() == "v1"
    assert "q1" not in e.calls and "snapshot" in e.calls
    failed = [s for s in out["steps"] if s["status"] == "échec"]
    assert failed and "colonne absente" in failed[0]["detail"]
    assert out["journal"].exists()


def test_monthly_success_publishes(monthly_env):
    e = monthly_env
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert out["ok"], out["steps"]
    assert (e.res / "CURRENT").read_text().strip() == "2027-01"
    assert (e.res / "q1" / "2027-01" / "PUBLISHED").exists()
    assert (e.res / "q2" / "2027-01" / "PUBLISHED").exists()


def test_corpus_blocked_is_not_failure(monthly_env, monkeypatch):
    from eustrat.http import SourceError
    e = monthly_env
    monkeypatch.setattr(e.monthly, "_candidates", lambda: (_ for _ in ()).throw(SourceError("429")))
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert out["ok"]
    assert [s["status"] for s in out["steps"] if s["step"] == "textes en file"] == ["non faite"]


def test_source_error_is_failure(monthly_env, monkeypatch):
    from eustrat.http import SourceError
    e = monthly_env
    monkeypatch.setattr(e.monthly, "_collect", lambda r: (_ for _ in ()).throw(SourceError("F&T 503")))
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert not out["ok"]
    assert (e.res / "CURRENT").read_text().strip() == "v1"
    assert [s["status"] for s in out["steps"] if s["step"] == "collecte"] == ["échec"]
