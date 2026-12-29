"""Module causalité : vérification CELEX et collecte d'un document (hors ligne)."""
import re


def test_verify_celex_statuts(monkeypatch):
    from eustrat.corpus import candidates as Cd
    rep = {"52020DC0037": [("2020-01-29", "Commission Work Programme 2020 A Union that strives for more")],
           "52020DC0690": [("2020-10-19", "Report on competition policy")]}

    def fake(url, params=None, headers=None):
        c = re.search(r'"(\d{5}DC\d{4})"', params["query"]).group(1)
        return {"results": {"bindings": [{"date": {"value": d}, "title": {"value": t}} for d, t in rep.get(c, [])]}}

    monkeypatch.setattr(Cd, "fetch_json", fake)
    ok = Cd.verify_celex("52020DC0037", r"work programme 2020", "2020-01-29")
    assert ok["statut"] == "vérifiée" and ok["date"] == "2020-01-29" and ok["titre"].startswith("Commission")
    assert Cd.verify_celex("52020DC0690", r"work programme 2021", "2020-10-19")["statut"] == "non conforme"
    assert Cd.verify_celex("52020DC9999", r"work programme", "2020-01-01")["statut"] == "introuvable"


def test_collect_one_ligne_de_manifeste(monkeypatch, tmp_path):
    from eustrat.corpus import collect as Co
    meta = {"format": "xhtml", "url": "https://publications.europa.eu/resource/celex/52020DC0037",
            "files": [{"sha256": "ab" * 32, "fetched_at": "2026-12-29T00:00:00+00:00"}]}
    monkeypatch.setattr(Co, "TEXT_DIR", tmp_path)
    monkeypatch.setattr(Co, "fetch_cellar", lambda celex, items: ("texte du programme", meta))
    d = {"doc_id": "52020DC0037", "type": "programme_de_travail", "title": "WP 2020", "date": "2020-01-29",
         "source": "cellar", "celex": "52020DC0037"}
    text, row = Co.collect_one(d, {})
    assert list(row) == ["doc_id", "type", "title", "date", "url", "format", "sha256", "n_chars", "status",
                         "fetched_at"]
    assert row["status"] == "ok" and row["sha256"] == "ab" * 8 and row["url"] == meta["url"]
    assert (tmp_path / "52020DC0037.txt").read_text(encoding="utf-8") == text
