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
    from eustrat import runlog
    from eustrat.update import journal, monthly
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(monthly, "CACHE", tmp_path / "cache")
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
    monkeypatch.setattr(monthly, "_collect", lambda r: calls.append("collect") or _stage(stage) or {"calls": [0] * 100})
    monkeypatch.setattr(monthly, "_build", rec("build"))
    monkeypatch.setattr(monthly, "_q1", rec("q1", q_out))
    monkeypatch.setattr(monthly, "_persons", lambda r: __import__("pandas").DataFrame({"checked": [True]}))
    for n in ("_q2", "_origin", "_resummarise", "_forecast", "_export", "_report", "_note"):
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


# --- corrections de la relecture finale
def test_corpus_docs_without_manifest(tmp_path, monkeypatch):
    from eustrat.report import facts
    monkeypatch.setattr(facts, "PROCESSED", tmp_path / "processed")
    monkeypatch.setattr(facts, "RESULTS", tmp_path)
    (tmp_path / "taxonomy" / "v1").mkdir(parents=True)
    (tmp_path / "taxonomy" / "v1" / "corpus.json").write_text('{"documents_ok": 155}')
    assert facts.corpus_docs("v1") == (155, "results/taxonomy/v1/corpus.json")


def test_v1_baseline_committed():
    import json
    from eustrat.config import RESULTS
    from eustrat.update.checks import EXPECTED
    j = json.loads((RESULTS / "updates" / "v1" / "journal.json").read_text(encoding="utf-8"))
    assert set(j["sources"]) == set(EXPECTED) and all(n > 0 for n in j["sources"].values())
    assert (RESULTS / "taxonomy" / "v1" / "corpus.json").exists()


def test_same_month_rerun(monthly_env, monkeypatch):
    import json
    e = monthly_env
    seen = []
    monkeypatch.setattr(e.monthly, "_diff", lambda a, b: seen.append((a, b)) or {})
    (e.res / "updates" / "2027-01").mkdir(parents=True)
    (e.res / "updates" / "2027-01" / "journal.json").write_text(json.dumps({"avant": "v1"}))
    (e.res / "updates" / "2027-01" / "textes_en_file.md").write_text("ancien")
    (e.res / "q2" / "2027-01" / "origin").mkdir(parents=True)
    (e.res / "q2" / "2027-01" / "origin" / "links.parquet").write_text("ancien")
    e.monthly.publish("2027-01")
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 20))
    assert out["ok"], out["steps"]
    assert seen == [("v1", "2027-01")]
    assert not (e.res / "updates" / "2027-01" / "textes_en_file.md").exists()
    assert not (e.res / "q2" / "2027-01" / "origin" / "links.parquet").exists()


def test_never_clears_validated(monthly_env):
    e = monthly_env
    (e.res / "q1" / "2027-01").mkdir(parents=True)
    (e.res / "q1" / "2027-01" / "VALIDATED").write_text("{}")
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert not out["ok"] and (e.res / "q1" / "2027-01" / "VALIDATED").exists()


def test_unchecked_persons_fail(monthly_env, monkeypatch):
    import pandas as pd
    e = monthly_env
    monkeypatch.setattr(e.monthly, "_persons", lambda r: pd.DataFrame({"checked": [True, False]}))
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert not out["ok"]
    assert [s["status"] for s in out["steps"] if s["step"] == "entrepreneurs individuels"] == ["échec"]


def test_topic_detail_failures_fail(monthly_env, monkeypatch):
    e = monthly_env
    real = e.monthly._collect

    def collect(r):
        real(r)
        r.record["warnings"] += [f"topic T{i} : fiche indisponible (503)" for i in range(10)]
        return {"calls": list(range(100))}
    monkeypatch.setattr(e.monthly, "_collect", collect)
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert not out["ok"]
    assert "fiches d'appel indisponibles" in [s for s in out["steps"] if s["step"] == "collecte"][0]["detail"]


def test_alert_crash_still_writes_journal(monthly_env, monkeypatch):
    e = monthly_env
    monkeypatch.setattr(e.monthly, "_alert", lambda t, b: (_ for _ in ()).throw(FileNotFoundError("gh")))
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2), simulate_format_change=True)
    assert not out["ok"] and out["journal"].exists()
    assert (e.etat / "journal" / "2027-01.json").exists()  # trace sans nom ni trace d'appel, sur la branche etat
    assert "traceback" not in (e.etat / "journal" / "2027-01.json").read_text(encoding="utf-8")


def test_rollback_after_publish(monthly_env, monkeypatch):
    e = monthly_env
    monkeypatch.setattr(e.monthly, "_report", lambda r, v: (_ for _ in ()).throw(RuntimeError("rapport")))
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert not out["ok"] and (e.res / "CURRENT").read_text().strip() == "v1"


def test_journal_counts_model_calls(monthly_env):
    import json
    e = monthly_env
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    j = json.loads(out["journal"].read_text(encoding="utf-8"))
    assert "appels_modele" in j and "sources_dates" in j


def test_same_month_failure_keeps_shown_version(monthly_env):
    import json
    e = monthly_env
    (e.res / "updates" / "2027-01").mkdir(parents=True)
    (e.res / "updates" / "2027-01" / "journal.json").write_text(json.dumps({"avant": "v1"}))
    e.monthly.publish("2027-01")
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 20), simulate_format_change=True)
    assert not out["ok"]
    assert (e.res / "CURRENT").read_text().strip() == "2027-01"


def test_monthly_runs_forecast(monthly_env):
    e = monthly_env
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2))
    assert out["ok"], out["steps"]
    c = e.calls
    assert c.index("forecast") > c.index("resummarise") and c.index("note") > c.index("report")
