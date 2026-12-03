"""Tests sans appel réseau : le LLM est simulé."""
import json
from types import SimpleNamespace

import pytest

from eustrat import llm as llm_mod
from eustrat.corpus.segment import segment_text
from eustrat.taxonomy.extract import quote_ok


class FakeStream:
    def __init__(self, resp): self.resp = resp
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def get_final_message(self): return self.resp


class FakeClient:
    def __init__(self, payloads, stop="end_turn"):
        self.payloads, self.calls, self.stop = list(payloads), 0, stop
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **kw):
        self.calls += 1
        text = json.dumps(self.payloads.pop(0))
        usage = SimpleNamespace(to_dict=lambda: {"input_tokens": 1000, "output_tokens": 200})
        return FakeStream(SimpleNamespace(stop_reason=self.stop, usage=usage,
                                          content=[SimpleNamespace(type="text", text=text)]))


SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"], "additionalProperties": False}


def make(tmp_path, payloads, **kw):
    ledger = llm_mod.CostLedger(path=tmp_path / "l.sqlite")
    return llm_mod.LLM(client=FakeClient(payloads, **kw), ledger=ledger), ledger


def call(l, user="u"):
    return l.json(purpose="t", model="claude-haiku-5-5", system="s", user=user, schema=SCHEMA, effort="low",
                  prompt_version="p", max_tokens=100)


def test_cache_and_cost(tmp_path):
    l, ledger = make(tmp_path, [{"x": 1}])
    assert call(l) == {"x": 1}
    assert call(l) == {"x": 1}            # deuxième appel servi par le cache
    assert l.client.calls == 1
    assert ledger.spent_usd() == pytest.approx((1000 * 0.10 + 200 * 0.50) / 1e6)


def test_schema_violation_rejected(tmp_path):
    l, _ = make(tmp_path, [{"x": "pas un entier"}])
    with pytest.raises(Exception):
        call(l)


def test_refusal(tmp_path):
    l, _ = make(tmp_path, [{"x": 1}], stop="refusal")
    with pytest.raises(llm_mod.LLMRefusal):
        call(l)


def test_budget_cap(tmp_path, monkeypatch):
    l, ledger = make(tmp_path, [{"x": 1}])
    monkeypatch.setattr(ledger, "cap_usd", lambda: 0.0)
    with pytest.raises(llm_mod.BudgetExceeded):
        call(l, user="autre")


def test_quote_check():
    unit = "We will propose a European Biotech Act in 2025 to make it easier to scale up."
    assert quote_ok("propose a European Biotech Act in 2025", unit)
    assert quote_ok("propose a  European\nBiotech Act", unit)          # espaces normalisés
    assert not quote_ok("propose a European Space Act", unit)           # citation inventée
    assert not quote_ok("Biotech", unit)                                # trop courte pour prouver


def test_segment_offsets():
    text = "Title\n\nWe will strengthen the Single Market by removing barriers for services and goods across the Union.\n\nShort\n\nA second paragraph that is long enough to be kept as a unit of analysis here."
    units = segment_text("D1", text, is_pdf=False)
    assert len(units) == 2
    for u in units:
        assert " ".join(text[u["start"]:u["end"]].split()) == u["text"]
    assert units[1]["section"] == "Short"
