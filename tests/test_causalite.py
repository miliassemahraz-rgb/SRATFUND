"""Tests H-38 (module causalité) : aucun appel réseau ni modèle."""
import json
import re
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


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


# --- Ajout des programmes de travail 2020 et 2021 à l'historique figé ------------------------------------------

def _run():
    warnings = []                        # comme runlog.Run : les avertissements sont dans record["warnings"]
    return SimpleNamespace(id="t", warnings=warnings, warn=warnings.append, count=lambda *a: None,
                           record={"models": {}, "prompts": {}, "warnings": warnings},
                           output=lambda *a, **k: None)


_TITRES = {"52020DC0037": ("Commission Work Programme 2020", "2020-01-29", "work programme 2020"),
           "52020DC0690": ("Commission Work Programme 2021", "2020-10-19", "work programme 2021")}


def _yaml(tmp_path, celexes):
    import yaml
    docs = [{"doc_id": c, "type": "programme_de_travail", "title": _TITRES[c][0], "date": _TITRES[c][1],
             "source": "cellar", "celex": c, "verifier_titre": _TITRES[c][2]} for c in celexes]
    p = tmp_path / "ajout.yaml"
    p.write_text(yaml.safe_dump({"documents": docs}), encoding="utf-8")
    return p


def _hist(tmp_path, monkeypatch):
    """Historique de 3 engagements et faux accès (CELLAR, extraction, rattachement) ; rend les lignes existantes."""
    from eustrat.corpus import collect as Co
    from eustrat.forecast import history as H, assign as A
    from eustrat.taxonomy import extract as E, freeze as F
    proc, res = tmp_path / "processed", tmp_path / "results"
    proc.mkdir()
    res.mkdir()
    monkeypatch.setattr(A, "HIST_PROCESSED", proc)
    monkeypatch.setattr(A, "HIST_RESULTS", res)
    monkeypatch.setattr(Co, "TEXT_DIR", tmp_path / "text")
    com = pd.DataFrame([{"commitment_id": f"C{i:06d}", "doc_id": "52021DC0645", "unit_id": f"52021DC0645#{i:04d}",
                         "kind": "measure", "statement": f"s{i}", "theme": "t", "quote": f"q{i}", "model": "m",
                         "prompt_version": "v", "run_id": "ancien"} for i in (1, 2, 3)])
    com.to_parquet(proc / "commitments.parquet", index=False)
    old = com.assign(commitment_id="H" + com.commitment_id, date="2021-10-19", doc_type="programme_de_travail",
                     url="u", priority_id=["P01", None, "P02"], exclusion_reason=[None, "hors taxonomie", None],
                     added_reextraction=False)
    old.to_parquet(res / "commitments_assigned.parquet", index=False)
    pd.DataFrame([{"doc_id": "52021DC0645", "type": "programme_de_travail", "title": "WP 2022",
                   "date": "2021-10-19", "url": "u", "format": "xhtml", "sha256": "a", "n_chars": 10,
                   "status": "ok", "fetched_at": "2026-12-05"}]).to_parquet(proc / "corpus_manifest.parquet",
                                                                           index=False)
    pd.DataFrame([{"doc_id": "52021DC0645", "unit_id": "52021DC0645#0001", "section": "s", "page": float("nan"),
                   "start": 0, "end": 10, "text": "x"}]).to_parquet(proc / "corpus_units.parquet", index=False)
    (res / "meta.json").write_text(json.dumps({"run_id": "ancien", "engagements": 3}), encoding="utf-8")

    def collect_one(d, items):
        text = "\n\n".join(f"Paragraph {n} of the work programme: the Commission will propose an ambitious "
                           "action plan." for n in (1, 2))
        row = {**{k: d.get(k) for k in ("doc_id", "type", "title", "date")}, "url": "https://x/" + d["celex"],
               "format": "xhtml", "sha256": "ab" * 8, "n_chars": len(text), "status": "ok",
               "fetched_at": "2026-12-29"}
        return text, row

    def extract(run, units_path, manifest_path, out_path, llm=None):
        units = pd.read_parquet(units_path)
        assert set(units.doc_id) == set(pd.read_parquet(manifest_path).doc_id) == {"52020DC0037"}
        df = pd.DataFrame([{"commitment_id": f"C{i:06d}", "doc_id": "52020DC0037",
                            "unit_id": units.unit_id.iloc[i - 1], "kind": "measure", "statement": f"n{i}",
                            "theme": "t", "quote": "q", "model": "claude-haiku-5-5",
                            "prompt_version": "e5ff0721a2ed", "run_id": run.id} for i in (1, 2)])
        df.to_parquet(out_path, index=False)
        return df

    def assign(commitments, tax, run, llm=None, purpose="forecast-assign"):
        assert purpose == "historique-assign"
        return commitments.assign(priority_id=["P01", None], exclusion_reason=[None, "hors taxonomie"])

    monkeypatch.setattr(H, "verify_celex", lambda celex, pattern, date: {
        "celex": celex, "statut": "vérifiée", "titre": _TITRES[celex][0], "date": date})
    monkeypatch.setattr(H, "cellar_items", lambda celexes: {})
    monkeypatch.setattr(H, "collect_one", collect_one)
    monkeypatch.setattr(E, "extract_commitments", extract)
    monkeypatch.setattr(A, "assign", assign)
    monkeypatch.setattr(F, "current", lambda: {"priorities": []})
    return old


def _files():
    from eustrat.forecast import assign as A
    return {p.name: p.read_bytes() for d in (A.HIST_PROCESSED, A.HIST_RESULTS) for p in d.glob("*.*")}


def test_ajout_programmes_lignes_existantes_inchangees(monkeypatch, tmp_path):
    from eustrat.forecast import history as H, assign as A
    old, run = _hist(tmp_path, monkeypatch), _run()
    others = ("corpus_manifest", "corpus_units", "commitments")
    before = {n: pd.read_parquet(A.HIST_PROCESSED / f"{n}.parquet") for n in others}
    old = pd.read_parquet(A.HIST_RESULTS / "commitments_assigned.parquet")
    res = H.add_flagship_documents(run, yaml_path=_yaml(tmp_path, ["52020DC0037"]))
    new = pd.read_parquet(A.HIST_RESULTS / "commitments_assigned.parquet")
    pd.testing.assert_frame_equal(new.iloc[:3].reset_index(drop=True), old)
    assert list(new.columns) == list(old.columns)
    assert new.commitment_id.iloc[3:].tolist() == ["HC000004", "HC000005"] and res["ids"] == ["HC000004", "HC000005"]
    add = new.iloc[3:]
    assert set(add.doc_type) == {"programme_de_travail"} and set(add.date) == {"2020-01-29"}
    assert add.priority_id.tolist()[0] == "P01" and add.exclusion_reason.tolist()[1] == "hors taxonomie"
    meta = json.loads((A.HIST_RESULTS / "meta.json").read_text())
    assert meta["run_id"] == "ancien" and meta["engagements"] == 3 and meta["ajouts"][0]["run_id"] == run.id
    assert meta["ajouts"][0]["methode"] == H.METHODE_REFERENCE
    for n in others:
        df = pd.read_parquet(A.HIST_PROCESSED / f"{n}.parquet")
        assert len(df) > len(before[n])
        pd.testing.assert_frame_equal(df.iloc[:len(before[n])], before[n])
    assert res["ajoutes"] == ["52020DC0037"] and res["engagements"] == 2 and res["rattaches"] == 1
    assert [p for p in A.HIST_PROCESSED.iterdir() if p.is_dir()] == []


def test_ajout_refus_acces_rien_ecrit(monkeypatch, tmp_path):
    from eustrat.forecast import history as H
    from eustrat.http import SourceError
    _hist(tmp_path, monkeypatch)
    before = _files()
    monkeypatch.setattr(H, "collect_one", lambda d, items: (_ for _ in ()).throw(SourceError("HTTP 403")))
    with pytest.raises(RuntimeError, match="interrompu"):
        H.add_flagship_documents(_run(), yaml_path=_yaml(tmp_path, ["52020DC0037"]))
    assert _files() == before


def test_ajout_reference_introuvable_signalee(monkeypatch, tmp_path):
    from eustrat.forecast import history as H, assign as A
    _hist(tmp_path, monkeypatch)
    run, asked = _run(), []
    ok = H.verify_celex

    def verify(celex, pattern, date):
        asked.append(celex)
        if celex == "52020DC0690":
            return {"celex": celex, "statut": "introuvable", "titre": None, "date": None}
        return ok(celex, pattern, date)

    monkeypatch.setattr(H, "verify_celex", verify)
    res = H.add_flagship_documents(run, yaml_path=_yaml(tmp_path, ["52020DC0037", "52020DC0690"]))
    assert asked == ["52020DC0037", "52020DC0690"]
    assert "52020DC0690" not in set(pd.read_parquet(A.HIST_PROCESSED / "corpus_manifest.parquet").doc_id)
    assert [(x["celex"], x["statut"]) for x in res["introuvables"]] == [("52020DC0690", "introuvable")]
    assert len(run.warnings) == 1 and "52020DC0690" in run.warnings[0]


def test_ajout_methode_differente_refusee(monkeypatch, tmp_path):
    from eustrat.forecast import history as H
    _hist(tmp_path, monkeypatch)
    calls = []
    cfg = json.loads(json.dumps(H.settings()))
    cfg["llm"]["models"]["classification"] = "claude-sonnet-5-5"
    monkeypatch.setattr(H, "settings", lambda: cfg)
    monkeypatch.setattr(H, "verify_celex", lambda *a: calls.append("verify"))
    monkeypatch.setattr(H, "collect_one", lambda *a: calls.append("collect"))
    with pytest.raises(RuntimeError, match="méthode différente"):
        H.add_flagship_documents(_run(), yaml_path=_yaml(tmp_path, ["52020DC0037"]))
    assert calls == []


def test_ajout_idempotent(monkeypatch, tmp_path):
    from eustrat.forecast import history as H
    from eustrat.taxonomy import extract as E
    _hist(tmp_path, monkeypatch)
    y = _yaml(tmp_path, ["52020DC0037"])
    H.add_flagship_documents(_run(), yaml_path=y)
    before = _files()
    monkeypatch.setattr(E, "extract_commitments", lambda *a, **k: pytest.fail("extraction non relancée"))
    res = H.add_flagship_documents(_run(), yaml_path=y)
    assert res["deja_presents"] == ["52020DC0037"] and res["ajoutes"] == [] and res["ids"] == []
    assert _files() == before


def test_ajout_lot_extraction_en_echec_rien_ecrit(monkeypatch, tmp_path):
    from eustrat.forecast import history as H, assign as A
    from eustrat.taxonomy import extract as E
    real = E.extract_commitments
    _hist(tmp_path, monkeypatch)
    monkeypatch.setattr(E, "extract_commitments", real)
    monkeypatch.setattr(E, "json_batch", lambda llm, items, **kw: {
        items[0][0]: RuntimeError("relais : erreur"),
        items[1][0]: {"items": [{"unit_id": "52020DC0690#0001", "kind": "measure", "statement": "n", "theme": "t",
                                 "quote": "Commission will propose an ambitious action plan"}]}})
    monkeypatch.setattr(A, "assign", lambda c, tax, run, llm=None, purpose="": c.assign(
        priority_id="P01", exclusion_reason=None))
    before, run = _files(), _run()
    with pytest.raises(RuntimeError, match=r"1 avertissement.*rien n'est écrit"):
        H.add_flagship_documents(run, yaml_path=_yaml(tmp_path, ["52020DC0037", "52020DC0690"]), llm=object())
    assert _files() == before


def test_ajout_lot_rattachement_en_echec_rien_ecrit(monkeypatch, tmp_path):
    import numpy as np
    from eustrat.forecast import history as H, assign as A
    from eustrat.taxonomy import freeze as F
    real = A.assign
    _hist(tmp_path, monkeypatch)
    monkeypatch.setattr(A, "assign", real)
    monkeypatch.setattr(A, "embed", lambda texts, kind: np.ones((len(texts), 2)))
    monkeypatch.setattr(A, "json_batch", lambda llm, items, **kw: {items[0][0]: RuntimeError("relais : erreur")})
    monkeypatch.setattr(F, "current", lambda: {"priorities": [
        {"priority_id": "P01", "name_en": "n", "description_en": "d"}]})
    before = _files()
    with pytest.raises(RuntimeError, match=r"1 avertissement.*rien n'est écrit"):
        H.add_flagship_documents(_run(), yaml_path=_yaml(tmp_path, ["52020DC0037"]), llm=object())
    assert _files() == before


def test_ajout_ecriture_partielle_refusee(monkeypatch, tmp_path):
    """Engagements déjà rattachés mais document absent du manifeste : ajout interrompu auparavant."""
    from eustrat.forecast import history as H, assign as A
    _hist(tmp_path, monkeypatch)
    man = (A.HIST_PROCESSED / "corpus_manifest.parquet").read_bytes()
    y = _yaml(tmp_path, ["52020DC0037"])
    H.add_flagship_documents(_run(), yaml_path=y)
    (A.HIST_PROCESSED / "corpus_manifest.parquet").write_bytes(man)
    before = _files()
    with pytest.raises(RuntimeError, match="incohérent"):
        H.add_flagship_documents(_run(), yaml_path=y)
    assert _files() == before


def test_cli_history_add_flagship(monkeypatch, capsys):
    from contextlib import contextmanager
    import eustrat.cli as cli
    from eustrat.forecast import history
    calls = []

    @contextmanager
    def fake_run(step):
        calls.append(step)
        yield _run()
    monkeypatch.setattr(cli, "run", fake_run)
    monkeypatch.setattr(history, "add_flagship_documents", lambda r: calls.append("ajout") or {
        "ajoutes": ["52020DC0037"], "deja_presents": [], "engagements": 2, "rattaches": 1,
        "introuvables": [{"celex": "52020DC0690", "statut": "introuvable"}], "ids": ["HC000004", "HC000005"]})
    cli.main(["history-add-flagship"])
    out = capsys.readouterr().out
    assert calls == ["history-add-flagship", "ajout"]
    assert "52020DC0037" in out and "52020DC0690" in out and "2 engagements" in out and "1 rattachés" in out


# --- Années d'entrée et panneau du résultat (Task 4) ---

def _com(rows):
    cols = ["commitment_id", "priority_id", "doc_id", "date", "doc_type", "url", "exclusion_reason"]
    return pd.DataFrame(rows, columns=cols)


def test_entry_years_document_phare():
    from eustrat.forecast.causalite import entry_years
    com = _com([("C1", "P1", "COM-A", "2019-03-01", "communication", "u0", None),
                ("C2", "P1", "WP22", "2021-10-19", "programme_de_travail", "u1", None),
                ("C3", "P2", "PG19", "2019-07-16", "orientations_politiques", "u2", None),
                ("C4", "P3", "WP23", "2022-10-18", "programme_de_travail", "u3", None),
                ("C5", "P4", "COM-B", "2023-05-01", "communication", "u4", None)])
    e = entry_years(com, ["P1", "P2", "P3", "P4"])
    assert e.annee.to_dict() == {"P1": 2021, "P2": 2019, "P3": 2022, "P4": None}   # pandas 3 : to_dict rend None
    assert e.annee.dtype == "Int64" and e.annee["P4"] is pd.NA
    assert e.loc["P1", "doc_id"] == "WP22" and e.loc["P1", "url"] == "u1" and e.loc["P1", "date"] == "2021-10-19"
    assert pd.isna(entry_years(com, ["P3"], asof="2021-12-31").annee["P3"])         # pas encore connue


def test_entry_years_egalites_et_doublons(tmp_path):
    from eustrat.forecast.causalite import entry_years, load_commitments
    v1 = _com([("C9", "P1", "PG-2024-2029", "2024-07-18", "orientations_politiques", "u-pg", None),
               ("C1", "P1", "WP-EXCLU", "2022-10-18", "programme_de_travail", "u-x", "hors taxonomie"),
               ("C2", None, "WP-SANS", "2021-10-19", "programme_de_travail", "u-n", None)])
    hist = _com([("C9", "P1", "PG-2024-2029", "2024-07-18", "orientations_politiques", "u-pg", None),
                 ("C3", "P1", "52024DC0100", "2024-07-18", "programme_de_travail", "u-wp", None)])
    paths = (tmp_path / "v1.parquet", tmp_path / "historique.parquet")
    v1.assign(statement="texte").to_parquet(paths[0])
    hist.to_parquet(paths[1])
    com = load_commitments(paths)
    assert list(com.columns) == ["commitment_id", "priority_id", "doc_id", "date", "doc_type", "url",
                                 "exclusion_reason"]
    assert sorted(com.commitment_id) == ["C3", "C9"]
    e = entry_years(com, ["P1"])
    assert e.loc["P1", "doc_id"] == "52024DC0100" and e.loc["P1", "url"] == "u-wp" and e.annee["P1"] == 2024
    assert entry_years(com.iloc[::-1], ["P1"]).equals(e)                            # ordre des lignes indifférent
    assert entry_years(v1, ["P1"]).annee["P1"] == 2024                              # l'exclue ne compte jamais


def test_outcome_panel_zeros_et_sans_annee_future(monkeypatch):
    from eustrat.forecast import models as M
    from eustrat.forecast.causalite import outcome_panel
    seen = []
    monkeypatch.setattr(M, "target", lambda t: seen.append(t) or (pd.Series({"P1": 1e6}) if t != 2022 else pd.Series(dtype=float)))
    Y = outcome_panel(["P1", "P2"], last=2023)
    assert list(Y.columns) == [2021, 2022, 2023] and max(seen) == 2023
    assert Y.loc["P1", 2021] == pytest.approx(np.log1p(1.0)) and Y.loc["P1", 2022] == 0 and (Y.loc["P2"] == 0).all()


def test_echantillon_exclut_vagues_sans_annee_avant():
    from eustrat.forecast.causalite import echantillon
    E = pd.Series({"A": 2019, "B": 2020, "C": 2021, "D": 2022, "E": 2025, "F": 2026, "G": pd.NA}, dtype="Int64")
    assert list(echantillon(E)) == ["D", "E", "F", "G"]


# --- ATT(g, t), minimum de témoins, agrégation par délai (Task 5) ---

def _panel(effects={0: .5, 1: 1.0, 2: 1.5}, sizes={2022: 3, 2023: 3, 2024: 3, 2025: 3}, never=6, noise=0.0,
           seed=1):
    """Panneau synthétique 2021…2026 : effet fixe i/10, tendance commune, effet par délai après l'entrée."""
    years = range(2021, 2027)
    entries = [g for g, n in sizes.items() for _ in range(n)] + [None] * never
    idx = [f"P{i:03d}" for i in range(1, len(entries) + 1)]
    Y = pd.DataFrame([[i / 10 + 0.1 * (t - 2021) + (effects[min(t - g, 2)] if g is not None and t >= g else 0.0)
                       for t in years] for i, g in enumerate(entries, 1)], index=idx, columns=list(years))
    Y += noise * np.random.default_rng(seed).standard_normal(Y.shape)
    return Y, pd.Series([pd.NA if g is None else g for g in entries], index=idx, dtype="Int64")


def test_att_valeurs_exactes():
    from eustrat.forecast.causalite import estimate
    Y, E = _panel()
    est = estimate(Y, E)
    d = est["delais"]
    assert d[0]["effet"] == pytest.approx(.5) and d[1]["effet"] == pytest.approx(1.0) and d[2]["effet"] == pytest.approx(1.5)
    assert d[-3]["effet"] == pytest.approx(0) and d[-2]["effet"] == pytest.approx(0) and d[-1]["effet"] == 0.0
    assert (d[0]["n_traites"], d[1]["n_traites"], d[2]["n_traites"]) == (12, 12, 9)
    assert est["apres"]["effet"] == pytest.approx(31.5 / 33)
    c = est["cases"].set_index(["g", "t"])
    assert c.loc[(2025, 2022), "e"] == -3 and c.loc[(2024, 2026), "n_temoins"] == 6
    assert (2022, 2021) not in c.index                                   # t = g − 1 : base, pas de case


def test_min_temoins_quatre_cinq():
    from eustrat.forecast.causalite import att_cells, aggregate
    for never, ok in ((4, False), (5, True)):
        Y, E = _panel(never=never)
        c = att_cells(Y, E).set_index(["g", "t"])
        assert bool(c.loc[(2025, 2025), "estimable"]) is ok and (np.isnan(c.loc[(2025, 2025), "att"]) is not ok)
    Y, E = _panel(never=4)
    agg = aggregate(att_cells(Y, E))
    assert agg["delais"][2]["n_traites"] == 3 and agg["delais"][2]["effet"] == pytest.approx(1.5)   # vague 2022 seule


def test_apres_sans_case_estimable():
    from eustrat.forecast.causalite import estimate
    Y, E = _panel(sizes={2025: 3}, never=0)
    est = estimate(Y, E)
    assert est["apres"]["effet"] is None and est["delais"][0]["effet"] is None and est["delais"][0]["estimable"] is False


def test_att_priorite_sans_annee_entree_jamais_temoin():
    """Une ligne de Y absente de E (entrée avant 2022 ou hors échantillon) n'est pas une « jamais entrée »."""
    from eustrat.forecast.causalite import att_cells
    Y, E = _panel(never=4)
    plus = pd.concat([Y, pd.DataFrame([[9.0, 0.0, 9.0, 0.0, 9.0, 0.0]], index=["HORS"], columns=Y.columns)])
    ref, got = att_cells(Y, E), att_cells(plus, E)
    assert got.n_temoins.tolist() == ref.n_temoins.tolist()
    pd.testing.assert_frame_equal(got, ref)


# --- Intervalles, contrôle à effets fixes, placebos (Task 6) ---

def test_bootstrap_sans_bruit_intervalle_ponctuel_et_reproductible():
    from eustrat.forecast.causalite import bootstrap
    Y, E = _panel()
    a, b = bootstrap(Y, E, n=50), bootstrap(Y, E, n=50)
    assert a == b
    assert a["delais"][1]["bas"] == pytest.approx(1.0) and a["delais"][1]["haut"] == pytest.approx(1.0)
    assert a["delais"][-1] == {"bas": 0.0, "haut": 0.0} and a["tirages_valides"]["apres"] == 50


def test_bootstrap_bruit_encadre_l_estimation():
    from eustrat.forecast.causalite import bootstrap, estimate
    Y, E = _panel(noise=.3, seed=7)
    ci, est = bootstrap(Y, E, n=200), estimate(Y, E)
    assert ci["apres"]["bas"] < est["apres"]["effet"] < ci["apres"]["haut"]


def test_twfe_effet_homogene():
    from eustrat.forecast.causalite import twfe, MENTION_CONTROLE
    Y, E = _panel(effects={0: 1.0, 1: 1.0, 2: 1.0})
    t = twfe(Y, E)
    assert t["mention"] == MENTION_CONTROLE and set(t["coefficients"]) == {-3, -2, 0, 1, 2}
    assert [t["coefficients"][e] for e in (0, 1, 2)] == pytest.approx([1.0, 1.0, 1.0], abs=1e-9)
    assert [t["coefficients"][e] for e in (-3, -2)] == pytest.approx([0.0, 0.0], abs=1e-9)


def test_twfe_delai_jamais_observe_absent():
    """Seule la vague 2023 : aucune année à −3, le coefficient est absent (None) et non un zéro."""
    from eustrat.forecast.causalite import twfe
    Y, E = _panel(sizes={2023: 6})
    c = twfe(Y, E)["coefficients"]
    assert c[-3] is None and c[-2] == pytest.approx(0.0, abs=1e-9)


def test_placebo_une_seule_vague():
    from eustrat.forecast.causalite import placebo, estimate
    Y, E = _panel(sizes={2023: 6})
    obs = estimate(Y, E)["apres"]["effet"]
    p = placebo(Y, E, obs, n=30)
    assert p["p"] == 1.0 and p["n"] == 30 and set(p["resume"]) == {"min", "q05", "mediane", "q95", "max"}
    assert placebo(Y, E, None, n=30)["p"] is None


def test_inference_ligne_de_y_sans_annee_entree_ignoree():
    """Une ligne de Y absente de E ne change ni les intervalles, ni le contrôle, ni les placebos."""
    from eustrat.forecast.causalite import bootstrap, twfe, placebo, estimate
    Y, E = _panel(noise=.3, seed=7)
    hors = pd.DataFrame([[9.0, 0.0, 9.0, 0.0, 9.0, 0.0]], index=["HORS"], columns=Y.columns)
    plus = pd.concat([hors, Y])
    obs = estimate(Y, E)["apres"]["effet"]
    assert twfe(plus, E) == twfe(Y, E)
    assert placebo(plus, E, obs, n=20) == placebo(Y, E, obs, n=20)
    assert bootstrap(plus, E, n=20) == bootstrap(Y, E, n=20)


def _est(avant=(.02, -.04), apres=.4):
    return {"delais": {-3: {"effet": avant[0], "estimable": True}, -2: {"effet": avant[1], "estimable": True},
                       -1: {"effet": 0.0, "estimable": True}}, "apres": {"effet": apres}}


CI = {"delais": {-3: {"bas": -.1, "haut": .12}, -2: {"bas": -.15, "haut": .07}}, "apres": {"bas": .1, "haut": .7}}


def test_decide_trois_conditions():
    from eustrat.forecast.causalite import decide, decision_rule, DEMONTRE, NON_DEMONTRE
    r = decision_rule()
    ok = decide(r, _est(), CI, {"p": .01})
    assert ok["decision"] == DEMONTRE and ok["condition_echouee"] == []
    assert decide(r, _est(), CI, {"p": .05})["condition_echouee"] == ["placebos"]              # 5 % : pas < 5 %
    assert decide(r, _est(), {**CI, "apres": {"bas": -.01, "haut": .7}}, {"p": .01})["condition_echouee"] == ["effet_apres"]
    pre = {**CI, "delais": {**CI["delais"], -2: {"bas": .01, "haut": .2}}}
    assert decide(r, _est(), pre, {"p": .01})["condition_echouee"] == ["tendances_avant"]
    big = decide(r, _est(avant=(.2, .2)), CI, {"p": .01})                                      # 0,2 = moitié de 0,4 : pas <
    assert big["decision"] == NON_DEMONTRE and big["texte"].startswith(NON_DEMONTRE + " : tendances avant")


def test_decide_insuffisant_et_avant_non_estimable():
    from eustrat.forecast.causalite import decide, decision_rule, INSUFFISANT
    ko = decide(decision_rule(), _est(apres=None), CI, {"p": None})
    assert ko["decision"] == INSUFFISANT and ko["texte"] == INSUFFISANT
    est = _est()
    est["delais"][-3] = est["delais"][-2] = {"effet": None, "estimable": False}
    assert decide(decision_rule(), est, CI, {"p": .01})["conditions"]["tendances_avant"] is False


def test_decide_condition_non_testable_echoue():
    from eustrat.forecast.causalite import decide, decision_rule, NON_DEMONTRE
    none = {"bas": None, "haut": None}
    ci = {"delais": {**CI["delais"], -2: none}, "apres": none}
    d = decide(decision_rule(), _est(), ci, {"p": None})
    assert d["decision"] == NON_DEMONTRE
    assert d["conditions"] == {"tendances_avant": False, "effet_apres": False, "placebos": False}
    assert d["texte"] == (NON_DEMONTRE + " : tendances avant l'entrée non parallèles ; intervalle de l'effet après "
                          "contenant 0 ; effet non distinguable des placebos (part de 5 % ou plus)")


def test_decision_rule_valeurs_fixees():
    from eustrat.forecast.causalite import decision_rule
    r = decision_rule()
    assert (r["n_tirages"], r["graine"], r["min_temoins"], r["seuil_placebo"], r["rapport_avant_apres"]) == (999, 20261229, 5, .05, .5)
    assert len(r["conditions"]) == 3 and not re.search(r"hauss|baiss", json.dumps(r, ensure_ascii=False))


def test_decision_rule_conditions_mot_pour_mot():
    from pathlib import Path
    from eustrat.forecast.causalite import decision_rule
    spec = Path(__file__).parents[1] / "docs/superpowers/specs/2026-12-29-causalite-design.md"
    section = spec.read_text(encoding="utf-8").split("## 6.")[1].split("## 7.")[0]
    points = [" ".join(p.replace("**", "").split())
              for p in re.findall(r"(?ms)^\d\. (.*?)(?=^\d\. |^>|^\s*$|\Z)", section)]
    # Correction datée de la spec § 6 : le nombre de priorités traitées (périmé) est retiré
    points = [p.replace("des 34 priorités traitées", "des priorités traitées") for p in points]
    assert decision_rule()["conditions"] == points


# --- Δθ et réestimation de θ par pli, sans fuite (Task 8) ---

def _com_from(E):
    """Une ligne phare par priorité entrée, datée du 1er mars de son année d'entrée."""
    return _com([(f"C-{p}", p, f"WP-{p}", f"{g}-03-01", "programme_de_travail", f"u-{p}", None)
                 for p, g in E.dropna().items()])


def test_delta_theta_increments():
    from eustrat.forecast.causalite_variante import delta_theta
    th = {0: .3, 1: .5, 2: .6}
    assert delta_theta(th, 0) == pytest.approx(.3) and delta_theta(th, 1) == pytest.approx(.2)
    assert delta_theta(th, 2) == pytest.approx(.1) and delta_theta(th, 3) == 0.0 == delta_theta(th, -1)
    gap = {0: .3, 1: None, 2: .6}
    assert delta_theta(gap, 1) == 0.0 == delta_theta(gap, 2)


def test_delta_for_vagues_exclues():
    from eustrat.forecast.causalite_variante import delta_for
    E = pd.Series({"P1": 2019, "P2": 2021, "P3": 2025, "P4": 2026, "P5": pd.NA, "P6": 2020, "P7": 2024}, dtype="Int64")
    d = delta_for(E, 2027, {0: .3, 1: .5, 2: .6})
    assert d.to_dict() == pytest.approx({"P1": 0, "P2": 0, "P3": .1, "P4": .2, "P5": 0, "P6": 0, "P7": 0})
    # cible 2022 : le délai des vagues 2020 et 2021 est 2 et 1, mais Δθ reste nul avant 2022
    d = delta_for(E, 2022, {0: .3, 1: .5, 2: .6})
    assert d[["P2", "P6"]].tolist() == [0.0, 0.0]


def test_fold_theta_sans_fuite(monkeypatch):
    from eustrat.forecast import models as M
    from eustrat.forecast.causalite_variante import fold_theta
    Y, E = _panel()
    seen = []
    monkeypatch.setattr(M, "target", lambda t: seen.append(t) or pd.Series(np.expm1(Y[t]) * 1e6))
    com = _com_from(E)
    f22 = fold_theta(com, 2022, list(Y.index))
    assert max(seen) == 2022 and f22["estimable"] is True and f22["theta"][1] is None
    assert f22["theta"][0] == pytest.approx(.5) and f22["theta"][2] is None
    assert f22["annees_entree"].isna().sum() == 6 + 9                 # entrées 2023-2025 inconnues fin 2022
    seen.clear()
    assert fold_theta(com, 2021, list(Y.index))["estimable"] is False
    assert max(seen) == 2021


def test_fold_theta_hors_index_jamais_temoin(monkeypatch):
    """`models.target` couvre plus de priorités que le pli : elles ne servent pas de témoins."""
    from eustrat.forecast import models as M
    from eustrat.forecast.causalite_variante import fold_theta
    Y, E = _panel()
    monkeypatch.setattr(M, "target", lambda t: pd.Series(np.expm1(Y[t]) * 1e6))
    index = list(E.index[E == 2022]) + list(E.index[E.isna()][:4])     # 3 traitées, 4 témoins (< 5)
    f = fold_theta(_com_from(E), 2022, index)
    assert f["estimable"] is False and f["theta"] == {0: None, 1: None, 2: None}
    assert sorted(f["annees_entree"].index) == sorted(index)


def _synthetic_variant(monkeypatch, tmp_path):
    """backtest.json synthétique (mêmes monkeypatch de `B` et `M`) et entrées 2022-2025 par blocs de 8."""
    from tests.test_forecast import _synthetic_backtest
    _, bt = _synthetic_backtest(monkeypatch, tmp_path)
    E = pd.Series({f"P{i:02d}": 2022 + i // 8 for i in range(32)}, dtype="Int64")
    return bt, _com_from(E)


def test_variant_backtest_plis_et_coherence(monkeypatch, tmp_path):
    from eustrat.forecast.causalite_variante import variant_backtest
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    vb = variant_backtest("C", com, bt)
    p = vb["plis"]
    assert p["2021"]["estimable"] is False and p["2022"]["estimable"] is True
    for o in ("2021", "2022"):                         # Δθ_1 inconnu fin 2022 : la variante vaut C
        assert p[o]["modeles"]["C+causal"] == p[o]["modeles"]["C"]
    assert p["2023"]["theta"][1] is not None and set(vb["fourchettes_relatives"]) == {"C+causal"}


def test_variant_backtest_delta_nul_redonne_le_calcul_de_base(monkeypatch, tmp_path):
    """Δθ nul : retrait, fourchette, moyennes et règle d'affichage sont ceux que run_backtest a écrits pour C."""
    from eustrat.forecast import causalite_variante as V
    from eustrat.forecast.backtest import display_rule, final_flag
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    vide = pd.Series(pd.NA, index=[f"P{i:02d}" for i in range(40)], dtype="Int64")
    monkeypatch.setattr(V, "fold_theta", lambda com, o, index: {
        "theta": {0: None, 1: None, 2: None}, "estimable": False, "annees_entree": vide})
    vb = V.variant_backtest("C", com, bt)
    assert vb["retrait_vers_mediane"]["C+causal"] == pytest.approx(bt["retrait_vers_mediane"]["C"])
    assert vb["fourchettes_relatives"]["C+causal"] == pytest.approx(bt["fourchettes_relatives"]["C"])
    attendu = final_flag(display_rule(), bt["mesure_2026"]["modeles"]["C"], bt["mesure_2026"]["references"],
                         bt["choix_du_modele"]["moyennes"]["C"], bt["choix_du_modele"]["references"])
    assert (vb["regle_affichage"]["ok"], vb["regle_affichage"]["detail"]) == attendu
    assert vb["moyennes_plis_estimables"] is None


def test_variant_backtest_ajoute_delta_au_score(monkeypatch, tmp_path):
    from eustrat.forecast import backtest as B
    from eustrat.forecast import causalite_variante as V
    from eustrat.forecast.models import growth_metrics
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    tous = [f"P{i:02d}" for i in range(40)]
    E = pd.Series([2022 + i // 8 if i < 32 else pd.NA for i in range(40)], index=tous, dtype="Int64")
    theta, vus = {0: 5.0, 1: 7.0, 2: 8.0}, []

    def faux(com, o, index):
        vus.append((o, sorted(index)))
        return {"theta": theta, "estimable": True, "annees_entree": E}

    monkeypatch.setattr(V, "fold_theta", faux)
    vb = V.variant_backtest("C", com, bt)
    assert vus == [(o, tous) for o in (2021, 2022, 2023, 2024, 2025)]     # θ sur toutes les priorités
    dom = B._priorities().set_index("priority_id").domain_fr
    for o, cle in ((2023, vb["plis"]["2023"]), (2025, vb["mesure_2026"])):
        f = B._with_outcome(B._origin(o, dom))
        score = f["sig"].loc[f["g"].index, "prog_suivante"]
        attendu = growth_metrics(score + V.delta_for(E, o + 1, theta).reindex(score.index), f["g"])
        assert cle["modeles"]["C+causal"] == attendu and attendu != cle["modeles"]["C"]
    assert set(vb["moyennes_plis_estimables"]) == {"C", "C+causal"}


def test_variant_backtest_pli_sans_modele_de_base(monkeypatch, tmp_path):
    """B n'existe pas avant o = 2023 : ces plis ne comptent pas comme estimables."""
    from eustrat.forecast.causalite_variante import variant_backtest
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    vb = variant_backtest("B", com, bt)
    assert vb["plis"]["2022"] == {**vb["plis"]["2022"], "estimable": False, "modeles": {}}
    assert set(vb["plis"]["2023"]["modeles"]) == {"B", "B+causal"}


def test_variante_refuse_backtest_perime(monkeypatch, tmp_path):
    from eustrat.forecast.causalite_variante import variant_backtest
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    bt["plis"]["2023"]["modeles"]["C"]["spearman_croissance"] += .01
    with pytest.raises(RuntimeError, match="ne correspond plus"):
        variant_backtest("C", com, bt)
    bt["plis"]["2023"]["modeles"]["C"]["spearman_croissance"] -= .01
    bt["mesure_2026"]["modeles"]["C"]["tendance_exacte"] += .01
    with pytest.raises(RuntimeError, match="ne correspond plus"):
        variant_backtest("C", com, bt)


def _m(s, p, t):
    return {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t}


def _vb():
    C = _m(.6, .5, .4)
    return {"plis": {"2021": {"estimable": False, "modeles": {"C": C, "C+causal": C}},
                     **{str(o): {"estimable": True, "modeles": {"C": C, "C+causal": _m(.62, .5, .4)}}
                        for o in (2022, 2023, 2024)}},
            "mesure_2026": {"modeles": {"C": _m(.932, .85, .88), "C+causal": _m(.912, .80, .70)}},
            "base": "C", "variante": "C+causal"}


def test_verdict_causal_bornes():
    from eustrat.forecast.causalite_variante import adoption_verdict_causal, variant_rule
    from eustrat.forecast.causalite import DEMONTRE, NON_DEMONTRE
    vb = _vb()
    C = _m(.6, .5, .4)
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, vb)[0] is True          # recul exactement 0,02 : passe
    assert adoption_verdict_causal(variant_rule(), NON_DEMONTRE, vb)[0] is False
    eq = {**vb, "plis": {o: {**v, "modeles": {"C": C, "C+causal": C}} for o, v in vb["plis"].items()}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, eq)[0] is False         # égalité : ne bat pas
    low = {**vb, "mesure_2026": {"modeles": {"C": _m(.932, .85, .88), "C+causal": _m(.911, .85, .88)}}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, low)[0] is False
    none = {**vb, "plis": {o: {**v, "estimable": False} for o, v in vb["plis"].items()}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, none)[1]["raison"] == "aucun pli estimable"
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, None)[0] is False


def _fichiers_backtest(tmp_path):
    """backtest.json et VALIDATED (empreinte exacte) dans tmp_path."""
    import hashlib
    d = tmp_path / "results" / "forecast"
    d.mkdir(parents=True)
    bt = {"modele_retenu": "C", "plis": {str(o): {"modeles": {"C": _m(.6, .5, .4)}} for o in range(2021, 2025)},
          "mesure_2026": {"modeles": {"C": _m(.9, .8, .8)}}, "fourchettes_relatives": {"C": [-.5, .5]},
          "retrait_vers_mediane": {"C": .6}, "tendances_affichees": False, "regle_verdict": {}}
    (d / "backtest.json").write_text(json.dumps(bt), encoding="utf-8")
    sha = hashlib.sha256((d / "backtest.json").read_bytes()).hexdigest()
    (d / "VALIDATED").write_text(json.dumps({"sha256_backtest": sha}), encoding="utf-8")
    vb = {**_vb(), "fourchettes_relatives": {"C+causal": [-.4, .4]}, "retrait_vers_mediane": {"C+causal": .62},
          "regle_affichage": {"ok": True, "detail": {"ok_2026": True}}}
    return d / "backtest.json", vb


def test_apply_adoption_invalide_validated(monkeypatch, tmp_path):
    import eustrat.app.data as D
    from eustrat.forecast.causalite import MENTION_CAUSALE
    from eustrat.forecast.causalite_variante import apply_adoption
    path, vb = _fichiers_backtest(tmp_path)
    monkeypatch.setattr(D, "RESULTS", tmp_path / "results")
    stamp = (path.parent / "VALIDATED").read_bytes()
    assert D.forecast_validated() is True
    verdict = {"ok": True, "effet_demontre": True}
    assert apply_adoption(path, vb, verdict) is True
    bt = json.loads(path.read_text(encoding="utf-8"))
    assert bt["modele_retenu"] == "C+causal" and bt["modele_retenu_avant_causal"] == "C"
    assert bt["fourchettes_relatives"] == {"C": [-.5, .5], "C+causal": [-.4, .4]}
    assert bt["retrait_vers_mediane"]["C+causal"] == .62
    assert bt["plis"]["2023"]["modeles"]["C+causal"] == _m(.62, .5, .4)
    assert bt["mesure_2026"]["modeles"]["C+causal"] == _m(.912, .80, .70)
    assert bt["tendances_affichees"] is True and bt["regle_verdict"] == {"ok_2026": True}
    assert bt["adoption_causale"] == verdict and bt["mention_causale"] == MENTION_CAUSALE
    assert (path.parent / "VALIDATED").read_bytes() == stamp and D.forecast_validated() is False


def test_apply_adoption_idempotente_et_neutre(tmp_path):
    from eustrat.forecast.causalite_variante import apply_adoption
    path, vb = _fichiers_backtest(tmp_path)
    before = path.read_bytes()
    assert apply_adoption(path, vb, {"ok": False}) is False and path.read_bytes() == before
    assert apply_adoption(path, vb, {"ok": True}) is True
    once = path.read_bytes()
    assert apply_adoption(path, vb, {"ok": True}) is True and path.read_bytes() == once
    assert json.loads(once)["modele_retenu"] == "C+causal"


def test_modele_applique():
    from eustrat.forecast.causalite_variante import base_model, modele_applique
    assert modele_applique({"modele_retenu": "C", "adoption_R": {"applique": True}}) == "R"
    assert modele_applique({"modele_retenu": "C+causal"}) == "C+causal" and base_model("C+causal") == "C"


# --- Assemblage, sorties et commande (Task 10) ---

def _out(tmp_path):
    return tmp_path / "results" / "forecast" / "vX" / "causalite.json"


def _backtest_file(tmp_path):
    return tmp_path / "results" / "forecast" / "backtest.json"


def _build(monkeypatch, tmp_path, **panel):
    """`build` sur entrées synthétiques ; toutes les écritures restent dans tmp_path."""
    from eustrat.forecast import backtest as B, causalite_run as CR
    monkeypatch.setattr(CR, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(B, "OUT", _backtest_file(tmp_path))
    monkeypatch.setattr(B, "_origin", lambda *a, **k: pytest.fail("un test de build lit les plis réels"))
    if not B.OUT.exists():
        B.OUT.parent.mkdir(parents=True, exist_ok=True)
        B.OUT.write_text(json.dumps({"modele_retenu": "C"}), encoding="utf-8")
    Y, E = _panel(**panel)
    inputs = {"com": _com_from(E), "priorities": list(Y.index), "Y": Y, "bt": {"modele_retenu": "C"}}
    return CR.build(_run(), "vX", inputs=inputs, n_tirages=50)


def _placebos(monkeypatch, p):
    """Part des placebos imposée : sur le panneau sans bruit, les permutations ne départagent pas."""
    from eustrat.forecast import causalite as K
    monkeypatch.setattr(K, "placebo", lambda *a, **k: {"p": p, "n": 50, "resume": {}})


def _strict(path):
    def interdit(c):
        raise ValueError(f"constante non JSON : {c}")
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=interdit)


def _csv(tmp_path, name):
    return pd.read_csv(_out(tmp_path).parent / name, encoding="utf-8-sig")


def _sans_mesures(texte):
    return texte.replace("precision_top20_hausse", "")          # nom de mesure, seule exception permise


def test_build_regle_ecrite_avant_calcul(monkeypatch, tmp_path):
    from eustrat.forecast import causalite as K
    seen = []
    real = K.att_cells

    def spy(*a, **k):
        disk = json.loads(_out(tmp_path).read_text())
        assert "regle" in disk and disk["ecrite_le"], "ATT calculé avant l'écriture de la règle"
        seen.append(disk["ecrite_le"])
        return real(*a, **k)
    monkeypatch.setattr(K, "att_cells", spy)
    res = _build(monkeypatch, tmp_path)
    assert seen and res["ecrite_le"] == seen[0] <= res["calcule_le"]
    assert set(res["regle"]) == {"seuil", "variante"}


def test_build_sorties(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import MENTION_CAUSALE
    from eustrat.forecast.causalite_run import HEADERS_DELAIS
    res = _build(monkeypatch, tmp_path)
    assert _strict(_out(tmp_path)) == res
    assert set(res) >= {"regle", "ecrite_le", "calcule_le", "run_id", "version", "annees_entree", "vagues",
                        "exclues_sans_annee_avant", "att", "delais", "effet_apres", "tests", "decision",
                        "controle_effets_fixes", "placebos", "variante", "mentions", "limites", "empreintes",
                        "graine", "n_tirages"}
    assert res["graine"] == 20261229 and res["n_tirages"] == 50 and res["version"] == "vX"
    assert [d["delai"] for d in res["delais"]] == [-3, -2, -1, 0, 1, 2]
    assert res["delais"][2]["statut"] == "0 par construction" and res["delais"][3]["statut"] == "estimé"
    assert set(res["variante"]) == {"calculee", "base", "plis", "mesure_2026", "verdict", "adoptee",
                                    "theta_production"}
    assert set(res["variante"]["theta_production"]) == {"0", "1", "2"}
    assert any(k.endswith("backtest.json") for k in res["empreintes"])
    d = _csv(tmp_path, "causalite_delais.csv")
    assert list(d.columns) == list(HEADERS_DELAIS.values()) and d["Délai (années)"].tolist() == [-3, -2, -1, 0, 1, 2]
    assert (d["Mention"] == MENTION_CAUSALE).all()
    s = _csv(tmp_path, "causalite_site.csv")
    assert s.bloc.tolist()[:3] == ["constat", "decision", "controle"] and MENTION_CAUSALE in s.texte.tolist()
    assert s.bloc.tolist()[-2:] == ["mention", "mention_scores"]
    blob = json.dumps(res, ensure_ascii=False) + " ".join(s.texte)
    assert not re.search(r"hauss|baiss", _sans_mesures(blob))
    assert '"pic"' not in blob and '"name"' not in blob and "NaN" not in blob
    assert {r["priority_id"]: r["doc_id"] for r in res["annees_entree"] if r["annee"]}       # source citée
    assert all(r["doc_id"] and r["date"] and r["url"] for r in res["annees_entree"] if r["annee"])


def test_build_vagues_publiees_depuis_les_donnees(monkeypatch, tmp_path):
    from eustrat.forecast.causalite_run import LIMITES
    _placebos(monkeypatch, 1.0)
    res = _build(monkeypatch, tmp_path, sizes={2019: 1, 2020: 2, 2021: 1, 2022: 3, 2023: 4, 2025: 2})
    assert res["vagues"] == {"2022": 3, "2023": 4, "2024": 0, "2025": 2}
    assert res["exclues_sans_annee_avant"] == {"2019": 1, "2020": 2, "2021": 1}
    assert res["limites"] == list(LIMITES)
    texte = " ".join(LIMITES)
    assert "seules les priorités de la vague 2025 sont concernées" in texte and "2019, 2020 et 2021" in texte
    assert not re.search(r"au plus|\b34\b|\d+ priorités", texte) and not re.search(r"hauss|baiss", texte)


def test_build_non_demontre_backtest_intact(monkeypatch, tmp_path):
    from eustrat.forecast import causalite_variante as V
    from eustrat.forecast.causalite import DEMONTRE
    monkeypatch.setattr(V, "variant_backtest", lambda *a, **k: pytest.fail("variante calculée sans effet démontré"))
    _backtest_file(tmp_path).parent.mkdir(parents=True)
    _backtest_file(tmp_path).write_bytes(b'{"modele_retenu":   "C"}\n')
    res = _build(monkeypatch, tmp_path, effects={0: 0, 1: 0, 2: 0}, noise=.3)
    assert res["decision"]["decision"] != DEMONTRE
    assert res["variante"]["calculee"] is False and res["variante"]["adoptee"] is False
    assert res["variante"]["base"] == "C" and res["variante"]["verdict"]["ok"] is False
    assert _backtest_file(tmp_path).read_bytes() == b'{"modele_retenu":   "C"}\n'
    s = _csv(tmp_path, "causalite_site.csv").set_index("bloc").texte
    assert s["constat"].startswith("Pas d'effet démontrable")
    assert s["mention_scores"] == "Un score n'établit pas de lien de cause à effet."


@pytest.mark.parametrize("ok", [True, False])
def test_build_demontre_variante_et_adoption(monkeypatch, tmp_path, ok):
    from eustrat.forecast import causalite_variante as V
    from eustrat.forecast.causalite import DEMONTRE, MENTION_SCORE_VARIANTE
    calls = []
    vb = {"base": "C", "variante": "C+causal", "plis": {}, "mesure_2026": {"modeles": {}}}
    monkeypatch.setattr(V, "variant_backtest", lambda base, com, bt: calls.append(base) or vb)
    monkeypatch.setattr(V, "adoption_verdict_causal", lambda rule, decision, v: (ok, {"ok": ok}))
    monkeypatch.setattr(V, "apply_adoption", lambda path, v, verdict: calls.append(path) or verdict["ok"])
    _placebos(monkeypatch, 0.0)
    res = _build(monkeypatch, tmp_path, noise=.05, seed=7)
    assert res["decision"]["decision"] == DEMONTRE and calls == ["C", _backtest_file(tmp_path)]
    assert res["variante"]["calculee"] is True and res["variante"]["adoptee"] is ok
    s = _csv(tmp_path, "causalite_site.csv").set_index("bloc").texte
    assert s["constat"].startswith("Après l'entrée d'une priorité dans un document phare")
    assert "+" in s["constat"] and "," in s["constat"]
    assert (s["mention_scores"] == MENTION_SCORE_VARIANTE) is ok


def test_build_donnees_insuffisantes_json_valide(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import ECHECS, INSUFFISANT
    res = _build(monkeypatch, tmp_path, sizes={2025: 3}, never=0)
    assert res["decision"]["decision"] == INSUFFISANT and len(res["decision"]["condition_echouee"]) == 3
    assert _strict(_out(tmp_path))["effet_apres"]["effet"] is None
    d = _csv(tmp_path, "causalite_delais.csv").set_index("Délai (années)")
    for e in (0, 1, 2):
        assert d.loc[e, "Statut"] == "non estimable" and d.loc[e, "Effet (écart de log)"] == "non estimable"
        assert d.loc[e, "Bas (95 %)"] == "non estimable" and d.loc[e, "Haut (95 %)"] == "non estimable"
    s = _csv(tmp_path, "causalite_site.csv")
    assert s.set_index("bloc").texte["decision"] == INSUFFISANT
    assert not any(label in t for t in s.texte for label in ECHECS.values())


def test_site_texts_valeurs_absentes():
    from eustrat.forecast.causalite import DEMONTRE, MENTION_CONTROLE
    from eustrat.forecast.causalite_run import site_texts
    res = {"decision": {"decision": DEMONTRE, "texte": DEMONTRE},
           "effet_apres": {"effet": -.125, "bas": None, "haut": None},
           "controle_effets_fixes": {"coefficients": {"-3": None, "0": .12, "1": 0.0}},
           "variante": {"adoptee": False}}
    s = {r["bloc"]: r["texte"] for r in site_texts(res)}
    assert "-0,12" in s["constat"] or "-0,13" in s["constat"]
    assert "intervalle à 95 % : non estimable à non estimable" in s["constat"]
    assert MENTION_CONTROLE in s["controle"] and "-3 : non estimable" in s["controle"]
    assert "0 : +0,12" in s["controle"] and "+2 : non estimable" in s["controle"]
    assert not re.search(r"None|nan", " ".join(s.values()))


def test_regle_horodatage_conserve(monkeypatch, tmp_path):
    from eustrat.forecast import causalite as K, causalite_run as CR
    first = _build(monkeypatch, tmp_path)
    avant = "2000-01-01T00:00:00+00:00"
    disk = json.loads(_out(tmp_path).read_text(encoding="utf-8"))
    _out(tmp_path).write_text(json.dumps({**disk, "ecrite_le": avant}), encoding="utf-8")
    second = _build(monkeypatch, tmp_path)
    assert second["ecrite_le"] == avant and second["regle"] == first["regle"] and "regles_precedentes" not in second
    rule = K.decision_rule()
    monkeypatch.setattr(K, "decision_rule", lambda: {**rule, "texte": "autre règle"})
    third = _build(monkeypatch, tmp_path)
    assert third["ecrite_le"] != avant and third["regle"]["seuil"]["texte"] == "autre règle"
    assert len(third["regles_precedentes"]) == 1
    assert third["regles_precedentes"][0]["ecrite_le"] == avant
    assert third["regles_precedentes"][0]["regle"] == first["regle"]
    again = CR._write_rule_first(_out(tmp_path), _run())              # l'historique des règles n'est pas perdu
    assert again["ecrite_le"] == third["ecrite_le"] and again["regles_precedentes"] == third["regles_precedentes"]


def test_cli_forecast_causalite(monkeypatch, capsys):
    from contextlib import contextmanager
    import eustrat.cli as cli
    from eustrat.forecast import causalite_run as CR
    from eustrat.forecast.causalite import MENTION_CAUSALE
    calls = []

    @contextmanager
    def fake_run(step):
        calls.append(step)
        yield _run()
    monkeypatch.setattr(cli, "run", fake_run)
    monkeypatch.setattr(CR, "build", lambda r, version: calls.append(version) or {
        "decision": {"texte": "effet non démontré (données insuffisantes)"},
        "effet_apres": {"effet": None, "bas": None, "haut": None}, "placebos": {"p": None},
        "variante": {"adoptee": False}})
    cli.main(["forecast-causalite", "--version", "vX"])
    out = capsys.readouterr().out
    assert calls == ["forecast-causalite", "vX"]
    assert "effet non démontré (données insuffisantes)" in out and MENTION_CAUSALE in out
    assert "variante adoptée : False" in out and "non estimable" in out and "None" not in out
