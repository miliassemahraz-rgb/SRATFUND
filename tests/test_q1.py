"""Q1 de bout en bout avec embeddings et Batch API simulés."""
import json
from types import SimpleNamespace

import numpy as np
import pandas as pd

from eustrat import llm as llm_mod
from eustrat.matching import q1


class FakeBatches:
    def __init__(self, responder):
        self.responder, self.store = responder, {}

    def create(self, requests):
        bid = f"b{len(self.store)}"
        self.store[bid] = requests
        return SimpleNamespace(id=bid)

    def retrieve(self, bid):
        return SimpleNamespace(processing_status="ended")

    def results(self, bid):
        for r in self.store[bid]:
            data = self.responder(r["params"]["messages"][0]["content"])
            usage = SimpleNamespace(to_dict=lambda: {"input_tokens": 3000, "output_tokens": 500})
            msg = SimpleNamespace(stop_reason="end_turn", usage=usage,
                                  content=[SimpleNamespace(type="text", text=json.dumps(data))])
            yield SimpleNamespace(custom_id=r["custom_id"], result=SimpleNamespace(type="succeeded", message=msg))


def responder(user):
    # le faux modèle donne 0.9 à P01 avec une citation exacte de l'appel, 0.1 aux autres
    pids = [l.split("]")[0][1:] for l in user.split("\n") if l.startswith("[P")]
    quote = "develop clean hydrogen valleys" if "hydrogen" in user else "invented sentence not in call"
    return {"assessments": [{"priority_id": p, "score": 0.9 if p == "P01" else 0.1,
                             "justification": "test", "call_quote": quote if p == "P01" else "",
                             "evidence_id": f"E{p}-1"} for p in pids]}


def test_q1(tmp_path, monkeypatch):
    pri = [{"priority_id": f"P0{i}", "domain_fr": "D", "name_fr": f"n{i}", "name_en": f"n{i}",
            "description_en": f"d{i}", "first_declared": "2024-07-18",
            "evidence": [{"quote": f"quote {i}", "doc_id": "X", "doc_title": "T", "date": "2024-07-18",
                          "url": "u"}]} for i in (1, 2, 3)]
    monkeypatch.setattr(q1, "current", lambda allow_draft=False: {"version": "vt", "priorities": pri, "sha256": "x"})
    monkeypatch.setattr(q1, "embed", lambda texts, kind: np.eye(len(texts), 768)[:, :768] + 0.01)
    calls = pd.DataFrame([{"topic_id": f"T{i}", "call_id": "C", "programme": "HORIZON", "title": "t",
                           "expected_outcome": "We will develop clean hydrogen valleys across Europe." if i < 2
                           else "Unrelated text about archives.", "objective": "", "scope": "",
                           "description": "x" * 500, "has_text": True, "opening_date": "2025-01-01",
                           "opening_year": 2025, "window": "2024-2026", "budget_eur": 1e6, "budget_shared": False,
                           "url": "u"} for i in range(4)])
    proc, res = tmp_path / "p", tmp_path / "r"
    proc.mkdir()
    calls.to_parquet(proc / "calls.parquet")
    monkeypatch.setattr(q1, "PROCESSED", proc)
    monkeypatch.setattr(q1, "RESULTS", res)
    monkeypatch.setattr(llm_mod, "CACHE", tmp_path)
    ledger = llm_mod.CostLedger(path=tmp_path / "l.sqlite")
    fake = SimpleNamespace(messages=SimpleNamespace(batches=FakeBatches(responder)))
    l = llm_mod.LLM(client=fake, ledger=ledger)

    class R:
        id = "t"
        record = {"models": {}, "prompts": {}}
        def count(self, *a): pass
        def warn(self, *a): pass

    out = q1.run_q1(R(), llm=l, stability_share=0.5)
    links = out["links"]
    p1 = links[links.priority_id == "P01"].set_index("topic_id")
    assert p1.loc["T0", "category"] == "décliné"               # citation vérifiée
    assert p1.loc["T3", "category"] == "non décliné"           # citation inventée : déclassé
    assert not p1.loc["T3", "call_quote_verified"]
    assert out["calls"].set_index("topic_id").loc["T3", "orphan"]
    assert out["meta"]["stability"]["échantillon"] == 2
    assert links.confidence.between(0, 1).all()
    pr = out["priorities"].set_index("priority_id")
    assert pr.loc["P01", "budget_weighted_eur"] == 2e6         # 2 appels déclinés, budget entièrement attribué
    assert ledger.spent_usd() > 0
