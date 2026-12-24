"""Tableau de bord de la collecte : agrégats seulement (aucun SIREN, aucun nom), sans réseau."""
import json
import re

import pandas as pd
import pytest

import eustrat.runlog as runlog
from frstrat.collecte import lecture, tableau
from tests.fr.test_collecte_run import W51, Fake, go


# gabarit réduit : les trois marqueurs de l'assistant (obligatoires) et celui des données
GABARIT_MINIMAL = ("<style>/*ASSISTANT_CSS*/</style><script type=\"application/json\">/*ASSISTANT_BASE*/null</script>"
                   "<script>/*ASSISTANT_JS*/</script><script>const DONNEES = /*DONNEES*/null;</script>")


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


@pytest.fixture
def base(tmp_path):
    go(tmp_path, W51, Fake())
    return tmp_path / "data" / "collecte"


def test_donnees_cles_et_json(base, tmp_path):
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    for k in ("manifeste", "aides", "siren", "entreprises", "contexte", "budget", "journal", "prochaine", "genere"):
        assert k in d
    json.dumps(d, allow_nan=False)                         # sérialisable, sans NaN
    m = d["manifeste"]
    assert m["version"] == "2026-S51" and m["date"] == "2026-12-14" and m["statut"] in ("complete", "partielle")
    assert {s["nom"] for s in m["sources"]} >= {"ademe", "minimis", "sirene"}
    assert d["prochaine"] == "2026-12-21"                  # lundi suivant
    assert d["journal"]["nouvelles"] == 4 and d["journal"]["premiere_collecte"] is True


def test_totaux_coherents(base, tmp_path):
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    a = lecture.load("aides", base=base)
    a = a[a["annee"] >= 2021]
    n = sum(p["n"] for s in d["aides"]["sources"] for p in s["annees"])
    assert n == len(a) == d["aides"]["total_n"]
    assert sum(p["montant_eur"] for s in d["aides"]["sources"] for p in s["annees"]) == pytest.approx(
        float(a["montant_eur"].sum()))
    assert d["aides"]["annee_en_cours"] == 2026 and 2026 in d["aides"]["annees"]
    sir = {x["statut"]: x for x in d["siren"]}
    assert sum(x["n"] for x in sir.values()) == len(lecture.load("aides", base=base))
    assert sum(x["part"] for x in sir.values()) == pytest.approx(1.0)
    e = lecture.load("entreprises", base=base)
    assert sum(x["n"] for x in d["entreprises"]["par_section"]) == len(e)
    assert sum(x["n"] for x in d["entreprises"]["par_categorie"]) == len(e)
    assert d["contexte"][0]["serie"][0]["valeur"] == 1.0
    assert d["budget"] == [{"annee": 2025, "cp_eur": 1.0}]


def test_html_sans_siren_ni_nom(base, tmp_path):
    out = tableau.ecrire(tmp_path / "t.html", base=base, journal_dir=tmp_path / "journal")
    html = out.read_text(encoding="utf-8")
    assert "/*DONNEES*/null" not in html and html.count("const DONNEES") == 1
    a = lecture.load("aides", base=base)
    for s in set(a["siren"].dropna()):
        if s != "masque":
            assert s not in html
    trouves = set(re.findall(r"\b\d{9}\b", html))
    assert not trouves & {"383474814", "552123457"}
    for mot in ("plus_grosses", "nomBeneficiaire", "Dispositif confidentiel"):
        assert mot not in html


def test_script_echappe(base, tmp_path, monkeypatch):
    gab = tmp_path / "g.html"
    gab.write_text(GABARIT_MINIMAL, encoding="utf-8")
    monkeypatch.setattr(tableau, "GABARIT", gab)
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    d["manifeste"]["alertes"] = ["x </script><b>"]
    monkeypatch.setattr(tableau, "donnees", lambda *a, **k: d)
    html = tableau.ecrire(tmp_path / "o.html", base=base).read_text(encoding="utf-8")
    assert html.count("</script>") == 3 and "<\\/script>" in html


def test_partielle_reprise(tmp_path):
    f = Fake()
    go(tmp_path, pd.Timestamp("2026-12-07").date(), f)
    f.fail.add("ademe")
    go(tmp_path, W51, f)
    d = tableau.donnees(base=tmp_path / "data" / "collecte", journal_dir=tmp_path / "journal")
    s = {x["nom"]: x for x in d["manifeste"]["sources"]}
    assert d["manifeste"]["statut"] == "partielle" and s["ademe"]["statut"] == "reprise"
    assert s["ademe"]["reprise_de"] == "2026-S50"


def test_actualites_dans_donnees(base, tmp_path):
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    ids = [x["id"] for x in d["actualites"]]
    assert ids and len(ids) == len(set(ids))
    assert any(x["rubrique"] == "Sources" and x["version"] == "2026-S51" for x in d["actualites"])
    jr = json.loads((tmp_path / "journal" / "2026-S51.json").read_text(encoding="utf-8"))
    assert [x["id"] for x in jr["actualites"]] == [x["id"] for x in d["actualites"]]     # écrites dans le journal
    json.dumps(d, allow_nan=False)


def test_actualites_calculees_a_la_volee_et_historique(base, tmp_path):
    jdir = tmp_path / "journal"
    f = jdir / "2026-S51.json"
    jr = json.loads(f.read_text(encoding="utf-8"))
    jr.pop("actualites")
    f.write_text(json.dumps(jr), encoding="utf-8")                  # journal ancien, sans actualités
    ancien = {"id": "sources:alerte:abc:2026-S43", "version": "2026-S43", "date": "2026-10-19", "rubrique": "Sources",
              "titre": "Ancienne", "resume": "x", "chiffres": [], "detail": {}, "importance": 1.0}
    doublon = {**ancien, "id": "budget:2025", "version": "2026-S42", "titre": "Plus vieux"}
    (jdir / "2026-S43.json").write_text(json.dumps({"actualites": [ancien, doublon]}), encoding="utf-8")
    d = tableau.donnees(base=base, journal_dir=jdir)
    par_id = {x["id"]: x for x in d["actualites"]}
    assert par_id["sources:alerte:abc:2026-S43"]["version"] == "2026-S43"
    assert any(x["version"] == "2026-S51" for x in d["actualites"])
    assert d["actualites"][0]["version"] == "2026-S51"              # version courante en tête
    assert par_id["budget:2025"]["version"] == "2026-S51"            # doublon : la plus récente gagne


def test_actualites_echappees(base, tmp_path, monkeypatch):
    gab = tmp_path / "g.html"
    gab.write_text(GABARIT_MINIMAL, encoding="utf-8")
    monkeypatch.setattr(tableau, "GABARIT", gab)
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    d["actualites"][0]["titre"] = "x </script><img src=x onerror=1>"
    monkeypatch.setattr(tableau, "donnees", lambda *a, **k: d)
    html = tableau.ecrire(tmp_path / "o.html", base=base).read_text(encoding="utf-8")
    assert html.count("</script>") == 3 and "<\\/script>" in html


def test_historique_evenement_garde_premiere_semaine_etat_garde_la_plus_recente(base, tmp_path):
    jdir = tmp_path / "journal"
    f = jdir / "2026-S51.json"
    jr = json.loads(f.read_text(encoding="utf-8"))
    ev = {"id": "dispositif-nouveau:ademe:abcd1234", "version": "2026-S51", "date": "2026-12-14", "rubrique": "Dispositifs",
          "titre": "récent", "resume": "x", "chiffres": [], "detail": {}, "importance": 5.0}
    etat = {**ev, "id": "budget:2025", "rubrique": "Budget"}
    jr["actualites"] = [ev, etat]
    f.write_text(json.dumps(jr), encoding="utf-8")
    for v, t in (("2026-S45", "premier"), ("2026-S48", "deuxième")):
        (jdir / f"{v}.json").write_text(json.dumps({"actualites": [
            {**ev, "version": v, "titre": t}, {**etat, "version": v, "titre": t}]}), encoding="utf-8")
    d = tableau.donnees(base=base, journal_dir=jdir)
    par_id = {x["id"]: x for x in d["actualites"]}
    assert par_id["dispositif-nouveau:ademe:abcd1234"]["version"] == "2026-S45"     # événement : première semaine
    assert par_id["budget:2025"]["version"] == "2026-S51"                           # état : la plus récente


def test_donnees_qualite(base, tmp_path):
    """HF-92 : la section « Qualité des données » lit le manifeste ; aucun SIREN, montants arrondis."""
    d = tableau.donnees(base=base, journal_dir=tmp_path / "journal")
    q = d["qualite"]
    assert q["synthese"]["vert"] + q["synthese"]["orange"] + q["synthese"]["rouge"] == len(q["sources"]) >= 3
    ademe = next(x for x in q["sources"] if x["nom"] == "ademe")
    assert ademe["sante"] in ("vert", "orange", "rouge") and "motifs" in ademe and ademe["lignes"] == 3
    assert ademe["fraicheur"]["retard_jours"] is not None
    assert set(q["seuils"]) >= {"ecart_lignes", "doublons", "fraicheur"} and q["seuils"]["statut"] == "approuve"
    json.dumps(q, allow_nan=False)
    assert not re.search(r"(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)", json.dumps(q))
