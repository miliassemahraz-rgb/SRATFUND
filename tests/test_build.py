"""Construction de la taxonomie de bout en bout, embeddings et LLM simulés."""
import json

import numpy as np
import pandas as pd

from eustrat.taxonomy import build, freeze
from tests.test_core import make


def test_build_end_to_end(tmp_path, monkeypatch):
    rng = np.random.default_rng(0)
    centers = rng.normal(size=(3, 768))
    stmts, vecs = [], []
    for i in range(90):
        stmts.append(f"statement {i % 3}-{i}")
        v = centers[i % 3] + 0.01 * rng.normal(size=768)
        vecs.append(v / np.linalg.norm(v))
    c = pd.DataFrame({"commitment_id": [f"C{i:06d}" for i in range(90)], "doc_id": [f"D{i % 5}" for i in range(90)],
                      "unit_id": "u", "kind": "measure", "statement": stmts, "theme": "t", "quote": "q"})
    proc, res = tmp_path / "p", tmp_path / "r"
    proc.mkdir()
    c.to_parquet(proc / "commitments.parquet")
    pd.DataFrame({"doc_id": [f"D{i}" for i in range(5)], "date": "2025-01-01", "title": "T", "type": "communication",
                  "url": "http://x", "status": "ok"}).to_parquet(proc / "corpus_manifest.parquet")
    monkeypatch.setattr(build, "PROCESSED", proc)
    monkeypatch.setattr(build, "RESULTS", res)
    monkeypatch.setattr(freeze, "RESULTS", res)
    lookup = dict(zip(stmts, vecs))
    monkeypatch.setattr(build, "embed", lambda texts, kind: np.array([lookup.get(t, vecs[0]) for t in texts]))
    monkeypatch.setattr(build, "cluster", lambda c, v: np.array([i % 3 for i in range(len(c))]))

    first = {"domains": [{"domain_id": "D01", "name_en": "Dom", "name_fr": "Dom", "priorities": [
        {"priority_id": "P01", "name_en": "A", "name_fr": "A", "description_en": "desc a", "group_ids": ["G000"]},
        {"priority_id": "P02", "name_en": "B", "name_fr": "B", "description_en": "desc b", "group_ids": ["G001"]}]}],
        "excluded": []}
    repair = {"placements": [{"group_id": "G002", "priority_id": "P02", "reason": "proche de B"}]}
    llm, _ = make(tmp_path, [first, repair])

    class R:
        id = "test"
        record = {"models": {}, "prompts": {}}
        def warn(self, m): pass
        def output(self, *a, **k): pass
        def count(self, *a): pass

    tax = build.build_taxonomy(R(), version="vt", llm=llm)
    assert llm.client.calls == 2                       # construction + réparation du groupe oublié
    assert {p["priority_id"]: p["n_commitments"] for p in tax["priorities"]} == {"P01": 30, "P02": 60}
    assert (res / "taxonomy" / "vt" / "REVUE.md").exists()
    import pytest
    with pytest.raises(RuntimeError):
        freeze.current()                               # non validée : refusée
    freeze.validate("vt")
    assert freeze.current()["status"] == "validée"
    p = res / "taxonomy" / "vt" / "taxonomy.json"
    t = json.loads(p.read_text())
    t["priorities"][0]["description_en"] = "modifiée"
    p.write_text(json.dumps(t))
    with pytest.raises(RuntimeError):
        freeze.current()                               # modifiée après validation : refusée


def test_shared_envelope_counted_once():
    import json
    import pandas as pd
    from eustrat.sources.ft import budget_envelopes, envelope_total
    acts = [{"action": f"IF-{x} - Lump sum", "budgetYearMap": {"2023": "4000000000"}} for x in "ABCDE"]
    own = [{"action": "IF-F - Grants", "budgetYearMap": {"2023": "100000000"}}]
    m = {"budgetOverview": [json.dumps({"budgetTopicActionMap": {"1": acts, "2": own}})]}
    b, shared, envs = budget_envelopes(m, "IF-A")
    assert shared and b == 800_000_000
    rows = []
    for t in "ABCDEF":
        b, s, e = budget_envelopes(m, f"IF-{t}")
        rows.append({"topic_id": t, "budget_eur": b, "budget_envelopes": json.dumps(e)})
    df = pd.DataFrame(rows)
    assert envelope_total(df) == 4_100_000_000           # et non 5 x 4 Md€ + 0,1
    assert envelope_total(df.iloc[:2]) == 1_600_000_000  # deux topics sur cinq : leur part


def test_export_writes_available_tables(tmp_path, monkeypatch):
    import pandas as pd
    from eustrat import export
    tables = {"calls": pd.DataFrame([{"topic_id": "T", "title": "x", "budget_eur": 1e6, "budget_shared": False}])}
    monkeypatch.setattr(export, "_load", lambda n: tables.get(n, pd.DataFrame()))
    res = export.build(tmp_path)
    assert res["sheets"] == ["Appels"] and "Liens priorité-appel" in res["missing"]
    xl = pd.ExcelFile(res["xlsx"])
    assert xl.sheet_names == ["Lisez-moi", "Appels"]
    assert list(pd.read_excel(xl, "Appels").columns[:2]) == ["Appel (topic)", "Titre"]
