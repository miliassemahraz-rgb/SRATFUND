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


# --- C-14 : expiration de la mise à jour mensuelle (option A)
_LIMIT = (1, "", "usage limit reached")


class _Clock:
    """Horloge simulée : sleep avance le temps (aucune attente réelle)."""
    def __init__(self): self.t = 0.0
    def now(self): return self.t
    def sleep(self, s): self.t += s


def _relay(clock, logs, **k):
    from eustrat_relay import ClaudeCodeRelay
    return ClaudeCodeRelay(runner=lambda *a: _LIMIT, rate_limit_wait_seconds=300, clock=clock.now,
                           sleep=clock.sleep, on_wait=logs.append, **k)


def test_relay_rate_limit_max_wait_logged_then_explicit_error():
    import re
    from eustrat_relay import RelayRateLimited
    clock, logs = _Clock(), []
    r = _relay(clock, logs, rate_limit_max_wait_seconds=1200)
    with pytest.raises(RelayRateLimited, match="limite d'usage toujours active après 1200 s"):
        r.complete("m", "s", "u", {"type": "object"})
    assert clock.t == 1200 and len(logs) == 4
    assert all(re.fullmatch(r"limite d'usage, nouvel essai à \d\d:\d\d UTC.*", m) for m in logs), logs


def test_relay_rate_limit_deadline_shared_between_calls():
    """Une fois l'attente maximale épuisée, les requêtes suivantes échouent sans nouvelle attente."""
    from eustrat_relay import RelayRateLimited
    clock, logs = _Clock(), []
    r = _relay(clock, logs, rate_limit_max_wait_seconds=600)
    for _ in range(3):
        with pytest.raises(RelayRateLimited):
            r.complete("m", "s", "u", {"type": "object"})
    assert clock.t == 600


def test_relay_batch_rate_limit_fails_step(monkeypatch):
    from eustrat import llm
    from eustrat_relay import RelayRateLimited

    class FakeRelay:
        def map(self, reqs, concurrency, on_result):
            for q in reqs:
                on_result(q, RelayRateLimited("limite d'usage toujours active après 1200 s"))

    class Ledger:
        def cache_get(self, k): return None

    L = llm.LLM(ledger=Ledger(), backend="claude-code", relay=FakeRelay())
    with pytest.raises(RelayRateLimited):
        llm.json_batch(L, purpose="p", model="m", effort="low", prompt_version="1", schema={"type": "object"},
                       items=[("a", "s", "u")])


def test_monthly_settings_h31():
    from eustrat.config import settings
    m = settings()["monthly"]
    assert m["timeout_minutes"] == 100 and m["timeout_minutes"] < 120
    assert m["rate_limit_max_wait_seconds"] == 1200
    assert settings()["llm"]["relay"]["rate_limit_max_wait_seconds"] == 18000   # autres usages inchangés


def test_relay_max_wait_monthly_override(monkeypatch):
    from eustrat import llm
    assert llm.LLM(backend="claude-code").relay.rl_max_wait == 18000
    with llm.relay_overrides(rate_limit_max_wait_seconds=1200):
        assert llm.LLM(backend="claude-code").relay.rl_max_wait == 1200
    assert llm.LLM(backend="claude-code").relay.rl_max_wait == 18000


def test_monthly_writes_current_step(monthly_env, monkeypatch, tmp_path):
    import json
    from eustrat import llm
    e = monthly_env
    sf = tmp_path / "runs" / "monthly_step.json"
    seen = {}

    def q2(r, v):
        seen.update(json.loads(sf.read_text(encoding="utf-8")))
        seen["max_wait"] = llm._RELAY_OVERRIDES.get("rate_limit_max_wait_seconds")
    monkeypatch.setattr(e.monthly, "_q2", q2)
    out = e.monthly.run_monthly(e.etat, date(2027, 1, 2), step_file=sf)
    assert out["ok"], out["steps"]
    assert seen["step"] == "Q2" and seen["version"] == "2027-01" and seen["shown"] == "v1"
    assert "Q1" in seen["done"] and seen["max_wait"] == 1200
    assert llm._RELAY_OVERRIDES == {}


def test_record_expiry(monthly_env, monkeypatch, tmp_path):
    import json
    e = monthly_env
    alerts = []
    monkeypatch.setattr(e.monthly, "_alert", lambda t, b: alerts.append((t, b)) or "https://issue/9")
    e.monthly.publish("2027-01")   # tué après la publication : la version affichée doit revenir à v1
    sf = tmp_path / "runs" / "monthly_step.json"
    sf.parent.mkdir(parents=True)
    sf.write_text(json.dumps({"version": "2027-01", "shown": "v1", "run_id": "r1", "step": "rapport",
                              "step_started_at": "2027-01-02T10:00:00+00:00", "done": ["collecte", "Q1"]}))
    step = e.monthly.record_expiry(e.etat, sf, "délai de 100 min dépassé", date(2027, 1, 2))
    assert step == "rapport"
    assert alerts and "expiration à l'étape rapport" in alerts[0][0]
    assert "snapshot" in e.calls
    assert (e.res / "CURRENT").read_text().strip() == "v1"
    j = json.loads((e.etat / "journal" / "2027-01.json").read_text(encoding="utf-8"))
    assert j["ok"] is False and j["issue"] == "https://issue/9"
    x = [s for s in j["steps"] if "expiration" in s["status"]]
    assert [s["step"] for s in x] == ["rapport"] and "délai de 100 min" in x[0]["detail"]
    assert [s["step"] for s in j["steps"][:2]] == ["collecte", "Q1"]
    assert (e.res / "updates" / "2027-01" / "journal.md").exists()


def test_record_expiry_without_step_file(monthly_env, tmp_path):
    e = monthly_env
    step = e.monthly.record_expiry(e.etat, tmp_path / "absent.json", "signal TERM", date(2027, 1, 2))
    assert step == "démarrage" and "alert" in e.calls


# --- scripts/monthly.sh sous délai : faux python, git et gh (aucun réseau, aucun push réel)
_FAKE_PY = r"""#!/usr/bin/env bash
echo "python $*" >> "$CALLS"
if [ "$3" = monthly ]; then
  shift 3
  while [ $# -gt 0 ]; do [ "$1" = --step-file ] && printf '{"version": "2027-01", "step": "Q1"}' > "$2"; shift; done
  sleep "${FAKE_SLEEP:-0}"
  exit "${FAKE_RC:-0}"
fi
if [ "$3" = monthly-expired ]; then
  [ -n "${FAKE_EXPIRED_FAIL:-}" ] && exit 1
  echo "journal partiel écrit"; echo "Q1"; exit 0
fi
exit 0
"""
_FAKE_GIT = r"""#!/usr/bin/env bash
echo "git $*" >> "$CALLS"
case "$*" in
  "config user.email"|"config user.name") echo x ;;
  ls-remote*) exit 2 ;;
  *"status --porcelain"*) echo " M llm/2027-01-02.jsonl.gz" ;;
  "remote get-url origin") echo "https://github.com/o/r.git" ;;
esac
exit 0
"""
_FAKE_GH = """#!/usr/bin/env bash
echo "gh $*" >> "$CALLS"
echo '{"html_url": "https://issue"}'
"""


@pytest.fixture
def sh_env(tmp_path):
    import os
    import shutil
    from eustrat.config import ROOT
    p = tmp_path / "proj"
    (p / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "monthly.sh", p / "scripts")
    (p / "config").mkdir()
    shutil.copy(ROOT / "config" / "settings.yaml", p / "config")
    (p / "results").mkdir()
    (p / "results" / "CURRENT").write_text("v1\n")
    (p / "data" / "etat").mkdir(parents=True)
    b = tmp_path / "bin"
    b.mkdir()
    (p / ".venv" / "bin").mkdir(parents=True)
    for f, s in ((p / ".venv" / "bin" / "python", _FAKE_PY), (b / "git", _FAKE_GIT), (b / "gh", _FAKE_GH)):
        f.write_text(s)
        f.chmod(0o755)
    calls = tmp_path / "calls.log"
    calls.write_text("")
    env = {**os.environ, "PATH": f"{b}:{os.environ['PATH']}", "CALLS": str(calls)}
    return SimpleNS(proj=p, calls=calls, env=env)


def _sh(e, timeout=60, **env):
    import subprocess
    return subprocess.run(["bash", str(e.proj / "scripts" / "monthly.sh")], env={**e.env, **env},
                          capture_output=True, text=True, timeout=timeout)


def test_monthly_sh_timeout_from_settings(sh_env):
    p = _sh(sh_env)
    assert p.returncode == 0, p.stderr
    assert "délai de l'étape Python : 100m" in p.stdout


def test_monthly_sh_expiry(sh_env):
    import time
    t0 = time.monotonic()
    p = _sh(sh_env, EUSTRAT_MONTHLY_TIMEOUT="1s", FAKE_SLEEP="30")
    assert p.returncode == 5, (p.stdout, p.stderr)
    assert time.monotonic() - t0 < 20
    log = sh_env.calls.read_text().splitlines()
    exp = [i for i, l in enumerate(log) if "monthly-expired" in l]
    assert exp and "délai" in log[exp[0]] and "--step-file" in log[exp[0]]
    push = [i for i, l in enumerate(log) if l.startswith("git -C data/etat push")]
    assert push and push[0] > exp[0]
    assert not any("HEAD:main" in l for l in log)          # rien n'est publié sur main
    assert not any(l.startswith("git -C data/etat add") and " -A" not in l for l in log)
    assert "expiration à l'étape Q1" in p.stderr + p.stdout


def test_monthly_sh_expiry_fallback_alert(sh_env):
    p = _sh(sh_env, EUSTRAT_MONTHLY_TIMEOUT="1s", FAKE_SLEEP="30", FAKE_EXPIRED_FAIL="1")
    assert p.returncode == 5
    gh = [l for l in sh_env.calls.read_text().splitlines() if l.startswith("gh ")]
    assert gh and "expiration à l'étape Q1" in gh[0]


def test_monthly_sh_signal(sh_env):
    import signal
    import subprocess
    import time
    sf = sh_env.proj / "data" / "runs" / "monthly_step.json"
    pr = subprocess.Popen(["bash", str(sh_env.proj / "scripts" / "monthly.sh")], env={**sh_env.env, "FAKE_SLEEP": "30"},
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    for _ in range(100):
        if sf.exists() and "Q1" in sf.read_text():
            break
        time.sleep(0.1)
    pr.send_signal(signal.SIGTERM)
    out, err = pr.communicate(timeout=20)
    assert pr.returncode == 5, (out, err)
    log = sh_env.calls.read_text()
    assert "monthly-expired" in log and "signal TERM" in log and "git -C data/etat push" in log


def test_monthly_sh_failure_code_unchanged(sh_env):
    p = _sh(sh_env, FAKE_RC="1")
    assert p.returncode == 1
    assert "monthly-expired" not in sh_env.calls.read_text()
