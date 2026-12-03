import json

import pytest

from eustrat_relay import ClaudeCodeRelay, RelayError, RelayRateLimited, RelayRefusal, Request, parse_output

OK = {"type": "result", "subtype": "success", "is_error": False, "stop_reason": "tool_use", "result": '{"n": 2}',
      "structured_output": {"n": 2}, "total_cost_usd": 0.0004, "duration_ms": 500, "session_id": "s",
      "usage": {"input_tokens": 2, "output_tokens": 50, "cache_creation_input_tokens": 2000},
      "modelUsage": {"claude-haiku-5-5": {}}}
SCHEMA = {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}


def test_parse_success():
    r = parse_output(0, json.dumps(OK), "", "claude-haiku-5-5")
    assert r.data == {"n": 2} and r.model == "claude-haiku-5-5" and r.usage["output_tokens"] == 50


def test_parse_errors():
    with pytest.raises(RelayRateLimited):
        parse_output(1, json.dumps({**OK, "is_error": True, "subtype": "error", "api_error_status": 429,
                                    "result": "rate limited"}), "", "m")
    with pytest.raises(RelayRateLimited):
        parse_output(1, "", "Claude usage limit reached. Resets at 5pm", "m")
    with pytest.raises(RelayRefusal):
        parse_output(0, json.dumps({**OK, "stop_reason": "refusal"}), "", "m")
    with pytest.raises(RelayError):
        parse_output(1, "not json", "", "m")


def test_isolation_and_no_api_key(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    seen = {}

    def runner(argv, stdin, env, cwd, timeout):
        seen.update(argv=argv, stdin=stdin, env=env, cwd=cwd,
                    system=open(argv[argv.index("--system-prompt-file") + 1]).read())
        return 0, json.dumps(OK), ""

    r = ClaudeCodeRelay(claude_bin="claude", runner=runner).complete("claude-haiku-5-5", "SYS", "USER", SCHEMA, "low")
    assert r.data == {"n": 2}
    a = seen["argv"]
    assert "ANTHROPIC_API_KEY" not in seen["env"]
    assert a[a.index("--tools") + 1] == "" and a[a.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in a and "--no-session-persistence" in a and a[a.index("--effort") + 1] == "low"
    assert seen["stdin"] == "USER" and seen["system"] == "SYS"


def test_rate_limit_waits_then_succeeds(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = iter([(1, "", "usage limit reached"), (0, json.dumps(OK), "")])
    r = ClaudeCodeRelay(runner=lambda *a: next(calls), rate_limit_wait_seconds=1)
    assert r.complete("m", "s", "u", SCHEMA).data == {"n": 2}


def test_map_collects_failures(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)

    def runner(argv, stdin, env, cwd, timeout):
        return (0, json.dumps(OK), "") if stdin != "bad" else (1, "garbage", "")

    got = []
    out = ClaudeCodeRelay(runner=runner, max_retries=1).map(
        [Request("a", "m", "s", "good", SCHEMA), Request("b", "m", "s", "bad", SCHEMA)], concurrency=2,
        on_result=lambda req, res: got.append(req.id))
    assert out["a"].data == {"n": 2} and isinstance(out["b"], RelayError) and sorted(got) == ["a", "b"]
