"""Recomptage des compteurs de la taxonomie figée après la réextraction (constat C-15)."""
import copy
import json
from types import SimpleNamespace

import pandas as pd
import pytest

COUNTERS = ("n_commitments", "n_documents", "doc_types", "n_recovered")


def _tax():
    ev = [{"commitment_id": "C1", "doc_id": "D1", "doc_title": "Guidelines", "date": "2024-07-18", "unit_id": "D1#1",
           "quote": "We will scale up hydrogen", "url": "https://example.org"}]
    return {
        "version": "v1", "status": "validée", "run_id": "build", "sha256": "x",
        "corpus": {"documents": 3, "commitments": 5, "commitments_in_priorities": 4, "groups": 3, "groups_excluded": 1},
        "excluded_groups": [{"group_id": "G3", "reason": "procédure", "size": 1, "examples": ["x"]}],
        "priorities": [
            {"priority_id": "P01", "domain_id": "D01", "domain_fr": "Énergie", "name_fr": "Hydrogène",
             "name_en": "Hydrogen", "description_en": "Scale up hydrogen.", "group_ids": ["G1"],
             "n_commitments": 3, "n_documents": 2, "first_declared": "2024-07-18",
             "doc_types": {"communication": 2, "discours": 1}, "evidence": ev, "n_recovered": 1},
            {"priority_id": "P02", "domain_id": "D01", "domain_fr": "Énergie", "name_fr": "Réseaux",
             "name_en": "Grids", "description_en": "Grids.", "group_ids": ["G2"],
             "n_commitments": 1, "n_documents": 1, "first_declared": "2025-01-10",
             "doc_types": {"communication": 1}, "evidence": [], "n_recovered": 0}],
        "recovery": {"run_id": "rec", "examined": 2, "recovered": 1},
        "validated": "2026-12-03",
    }


def _assigned():
    rows = [  # 5 engagements validés (4 rattachés), puis 3 récupérés par la réextraction (2 rattachés)
        ("C1", "D1", "2024-07-18", "communication", "G1", "P01", False, False),
        ("C2", "D1", "2024-07-18", "communication", "G1", "P01", False, False),
        ("C3", "D2", "2024-09-01", "discours", None, "P01", True, False),
        ("C4", "D2", "2025-01-10", "communication", "G2", "P02", False, False),
        ("C5", "D3", "2025-02-01", "communication", "G3", None, False, False),
        ("C6", "D3", "2024-01-05", "programme_de_travail", None, "P02", False, True),
        ("C7", "D3", "2025-02-01", "programme_de_travail", None, "P02", False, True),
        ("C8", "D1", "2024-07-18", "communication", None, None, False, True)]
    return pd.DataFrame(rows, columns=["commitment_id", "doc_id", "date", "doc_type", "group_id", "priority_id",
                                       "recovered", "added_reextraction"])


def _strip(tax):
    t = copy.deepcopy(tax)
    t.pop("recount", None)
    t["corpus"].pop("commitments", None)
    t["corpus"].pop("commitments_in_priorities", None)
    for g in t["excluded_groups"]:
        g.pop("size", None)
    for p in t["priorities"]:
        for k in COUNTERS:
            p.pop(k, None)
    return json.dumps(t, indent=1, ensure_ascii=False)


def test_recount_recomputes_counters_from_assigned():
    from eustrat.taxonomy.recount import recount
    new = recount(_tax(), _assigned(), run_id="r1", today="2026-12-05")
    assert new["corpus"]["commitments"] == 8
    assert new["corpus"]["commitments_in_priorities"] == 6
    p1, p2 = new["priorities"]
    assert (p1["n_commitments"], p1["n_documents"], p1["n_recovered"]) == (3, 2, 1)
    assert p1["doc_types"] == {"communication": 2, "discours": 1}
    assert (p2["n_commitments"], p2["n_documents"], p2["n_recovered"]) == (3, 2, 0)
    assert p2["doc_types"] == {"programme_de_travail": 2, "communication": 1}
    assert new["excluded_groups"][0]["size"] == 1


def test_recount_leaves_priorities_and_evidence_byte_identical():
    from eustrat.taxonomy.freeze import _content_hash
    from eustrat.taxonomy.recount import recount
    tax = _tax()
    new = recount(tax, _assigned(), run_id="r1", today="2026-12-05")
    assert _strip(new) == _strip(tax)
    assert new["priorities"][1]["first_declared"] == "2025-01-10"   # date, pas un compteur : inchangée
    assert _content_hash(new) == _content_hash(tax)
    assert tax["corpus"]["commitments"] == 5                       # l'entrée n'est pas modifiée en place


def test_recount_trace_block():
    from eustrat.taxonomy.recount import recount
    rc = recount(_tax(), _assigned(), run_id="r1", today="2026-12-05")["recount"]
    assert rc["date"] == "2026-12-05" and rc["run_id"] == "r1"
    assert rc["engagements_ajoutes"] == 3 and rc["ajoutes_rattaches"] == 2
    assert "3 engagements récupérés après validation" in rc["a_relire"]
    assert "à relire par un humain" in rc["a_relire"]
    assert rc["avant"]["corpus.commitments"] == 5 and rc["apres"]["corpus.commitments"] == 8
    assert rc["avant"]["priorities.P02.n_commitments"] == 1 and rc["apres"]["priorities.P02.n_commitments"] == 3
    assert "priorities.P01.n_commitments" not in rc["avant"]       # seuls les champs modifiés sont listés
    assert rc["first_declared_non_modifie"] == {"P02": {"validee": "2025-01-10", "avec_ajouts": "2024-01-05"}}


def test_recount_twice_keeps_validated_values_as_before():
    from eustrat.taxonomy.recount import recount
    once = recount(_tax(), _assigned(), run_id="r1", today="2026-12-05")
    twice = recount(once, _assigned(), run_id="r2", today="2026-12-06")
    assert twice["recount"]["avant"] == once["recount"]["avant"]
    assert twice["recount"]["apres"] == once["recount"]["apres"]
    assert _strip(twice) == _strip(once)


def test_apply_recount_writes_file_and_cli(tmp_path, monkeypatch):
    from contextlib import contextmanager
    import eustrat.cli as cli
    from eustrat.taxonomy import recount as R
    d = tmp_path / "v1"
    d.mkdir()
    (d / "taxonomy.json").write_text(json.dumps(_tax(), indent=1, ensure_ascii=False), encoding="utf-8")
    _assigned().to_parquet(d / "commitments_assigned.parquet", index=False)
    monkeypatch.setattr(R, "TAX_DIR", lambda version: tmp_path / version)

    @contextmanager
    def fake_run(step):
        yield SimpleNamespace(id="r9", count=lambda *a: None, output=lambda *a, **k: None)
    monkeypatch.setattr(cli, "run", fake_run)
    cli.main(["taxonomy-recount", "--version", "v1"])
    out = json.loads((d / "taxonomy.json").read_text(encoding="utf-8"))
    assert out["corpus"]["commitments"] == 8 and out["recount"]["run_id"] == "r9"
