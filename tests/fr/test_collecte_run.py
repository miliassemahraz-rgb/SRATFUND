"""Exécutant hebdomadaire, contrôles, journal, lecture et sources de contexte (sans réseau ; sources simulées)."""
import json
from datetime import date

import pandas as pd
import pytest

import eustrat.runlog as runlog
from frstrat.collecte import controles, journal, lecture, run as crun
from frstrat.collecte.sources import budget_plf, eurostat, insee
from frstrat.config import settings
from frstrat.schema import AIDES_COLUMNS, SchemaError, validate

W50, W51, W52 = date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 21)
FIRM = {"siren": "383474814", "nature_juridique": "5710", "activite_principale": "70.10Z",
        "section_activite_principale": "M", "categorie_entreprise": "GE", "siege": {"region": "76"}}
INDIV = {"siren": "552123457", "nature_juridique": "1000", "activite_principale": "01.11Z",
         "section_activite_principale": "A", "categorie_entreprise": "PME", "siege": {"region": "11"}}


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


def aides(source, rows):
    """rows : (id, siren, annee, montant)."""
    return validate(pd.DataFrame([{
        "aide_id": f"{source}:{i}", "source": source, "annee": a, "montant_eur": m, "siren": s,
        "dispositif_source": "Dispositif confidentiel", "objectif": "texte libre",
        "drapeau_montant": "ajustement_negatif" if m < 0 else None,
        "source_url": "https://x.test", "source_sha256": "ab" * 32} for i, s, a, m in rows]), AIDES_COLUMNS, "aides")


def contexte():
    return pd.DataFrame({"indicateur_id": ["eurostat.x"], "annee": [2024], "valeur": [1.0], "unite": ["u"],
                         "source_url": ["https://x.test"]})


def budget():
    return pd.DataFrame({"programme": ["172"], "annee": [2025], "etape": ["PLF"], "ae_eur": [1.0], "cp_eur": [1.0],
                         "source_url": ["https://x.test"]})


class Fake:
    """Collecteurs simulés ; `state` change d'une semaine à l'autre."""
    def __init__(self):
        self.ademe_rows = [("1", "383474814", 2025, 1_000_000), ("2", "552123457", 2025, 5_000_000),
                           ("3", "383474814", 2024, 200_000)]
        self.fail = set()
        self.cols = None

    def collectors(self):
        def ademe(r, raw):
            if "ademe" in self.fail:
                raise RuntimeError("HTTP 503")
            if self.cols:
                r.input("ademe", colonnes=self.cols)
            return aides("ademe", self.ademe_rows)

        def minimis(r, raw):
            return aides("minimis", [("m1", "383474814", 2026, 3_000)])
        return {"ademe": ademe, "minimis": minimis, "eurostat": lambda r, raw: contexte(),
                "budget_plf": lambda r, raw: budget()}


def go(tmp_path, today, fake, **kw):
    alerts = []
    kw.setdefault("alert", lambda t, b: alerts.append((t, b)))
    m = crun.hebdo(today, base=tmp_path / "data" / "collecte", sources=["ademe", "minimis", "eurostat", "budget_plf",
                                                                    "sirene"],
                   collectors=fake.collectors(), sirene_fetch=lambda s: {"results": [FIRM, INDIV]},
                   journal_dir=tmp_path / "journal", **kw)
    return m, alerts


def test_first_run_no_previous(tmp_path):
    m, alerts = go(tmp_path, W50, Fake())
    assert m["version"] == "2026-S50" and (tmp_path / "data/collecte/LATEST").read_text() == "2026-S50"
    assert m["journal"]["premiere_collecte"] is True and alerts == []
    assert not any("perte" in a for a in m["alertes"])
    assert "Première collecte" in (tmp_path / "journal/2026-S50.md").read_text(encoding="utf-8")


def test_failed_source_reuses_previous(tmp_path):
    f = Fake()
    m1, _ = go(tmp_path, W50, f)
    n_ademe = m1["sources"]["ademe"]["lignes"]
    f.fail.add("ademe")
    m2, alerts = go(tmp_path, W51, f)
    s = m2["sources"]["ademe"]
    assert s["statut"] == "reprise" and s["reprise_de"] == "2026-S50" and s["lignes"] == n_ademe
    assert m2["statut"] == "partielle" and alerts and "ademe" in alerts[0][1]
    pub = lecture.load("aides", base=tmp_path / "data/collecte")
    assert (pub["source"] == "ademe").sum() == n_ademe          # jamais une table vide
    # la reprise se propage telle quelle la semaine suivante
    m3, _ = go(tmp_path, W52, f)
    assert m3["sources"]["ademe"]["reprise_de"] == "2026-S50"


def test_failed_source_without_previous_is_echec(tmp_path):
    f = Fake()
    f.fail.add("ademe")
    m, _ = go(tmp_path, W50, f)
    assert m["sources"]["ademe"]["statut"] == "echec" and m["statut"] == "partielle"
    assert m["sources"]["minimis"]["statut"] == "ok"


def test_schema_change_alerts(tmp_path):
    f = Fake()
    f.cols = ["a", "b", "c"]
    go(tmp_path, W50, f)
    f.cols = ["a", "b", "c", "nouvelle_colonne"]      # colonne ignorée en silence par validate : doit alerter
    f.ademe_rows = [("9", "383474814", 2025, 1)]
    m, alerts = go(tmp_path, W51, f)
    assert any("colonnes changées" in a for a in m["alertes"]) and alerts
    s = m["sources"]["ademe"]
    assert s["statut"] == "reprise" and s["reprise_de"] == "2026-S50"
    pub = lecture.load("aides", base=tmp_path / "data/collecte")
    assert "ademe:9" not in set(pub["aide_id"])        # aucune ligne du fichier modifié n'est lue


def test_volume_loss_alerts_but_keeps_data(tmp_path):
    f = Fake()
    go(tmp_path, W50, f)
    f.ademe_rows = f.ademe_rows[:1]
    m, alerts = go(tmp_path, W51, f)
    assert any("perte de lignes" in a for a in m["alertes"]) and m["sources"]["ademe"]["statut"] == "ok"


def test_rerun_same_week_idempotent(tmp_path):
    f = Fake()
    go(tmp_path, W50, f)
    m1, _ = go(tmp_path, W51, f)
    a1 = lecture.load("aides", base=tmp_path / "data/collecte").sort_values("aide_id").reset_index(drop=True)
    m2, _ = go(tmp_path, W51, f)
    a2 = lecture.load("aides", base=tmp_path / "data/collecte").sort_values("aide_id").reset_index(drop=True)
    pd.testing.assert_frame_equal(a1, a2)
    assert a1["aide_id"].is_unique and lecture.versions(tmp_path / "data/collecte") == ["2026-S50", "2026-S51"]
    assert m1["journal"] == m2["journal"]
    assert not list((tmp_path / "data/collecte").glob("*.tmp"))


def test_published_tables_masked(tmp_path):
    m, _ = go(tmp_path, W50, Fake())
    base = tmp_path / "data/collecte"
    a = lecture.load("aides", base=base)
    e = lecture.load("entreprises", base=base)
    ind = a[a["aide_id"] == "ademe:2"].iloc[0]
    assert ind["siren"] == "masque" and ind["siren_statut"] == "masque_personne_physique"
    assert ind["dispositif_source"] == "Dispositif confidentiel" and pd.isna(ind["objectif"])   # dispositif conservé
    ok = a[a["aide_id"] == "ademe:1"].iloc[0]
    assert ok["siren"] == "383474814" and ok["siren_statut"] == "verifie"
    assert "552123457" not in set(e["siren"]) and "383474814" in set(e["siren"])
    assert "552123457" not in a.to_csv()
    assert set(lecture.load("contexte", base=base)["indicateur_id"]) == {"eurostat.x"}
    assert lecture.load("budget", base=base)["programme"].tolist() == ["172"]


def test_journal_counts_new_aids(tmp_path):
    f = Fake()
    go(tmp_path, W50, f)
    f.ademe_rows = f.ademe_rows + [("4", "383474814", 2026, 9_000_000), ("5", "552123457", 2026, 99_000_000)]
    m, _ = go(tmp_path, W51, f)
    j = m["journal"]
    assert j["premiere_collecte"] is False and j["nouvelles"] == 2
    assert j["par_source"]["ademe"]["n"] == 2 and j["par_source"]["ademe"]["montant_eur"] == 108_000_000
    assert j["par_section_naf"]["M"]["n"] == 1 and j["par_section_naf"]["A"]["n"] == 1   # NAF conservé, SIREN masqué
    ids = [x["aide_id"] for x in j["plus_grosses"]]
    assert ids == ["ademe:4"]                       # la personne physique (99 M) n'est jamais listée
    assert j["non_listees_siren_non_verifie"] == 1
    txt = (tmp_path / "journal/2026-S51.md").read_text(encoding="utf-8")
    assert "383474814" in txt and "552123457" not in txt
    assert json.loads((tmp_path / "journal/2026-S51.json").read_text(encoding="utf-8"))["nouvelles"] == 2


def test_journal_top20_and_famille():
    rows = [(str(i), "383474814", 2025, 1000 + i) for i in range(30)]
    a = aides("ademe", rows)
    a["siren_statut"] = "verifie"
    a["famille"] = "climat"
    j = journal.semaine(None, a)
    assert len(j["plus_grosses"]) == 20 and j["plus_grosses"][0]["montant_eur"] == 1029
    assert "par_famille" in j and "par_source" not in j


def test_load_latest(tmp_path):
    base = tmp_path / "data/collecte"
    f = Fake()
    go(tmp_path, W50, f)
    go(tmp_path, W51, f)
    assert lecture.versions(base) == ["2026-S50", "2026-S51"]
    assert lecture.manifest(base=base)["version"] == "2026-S51"
    assert lecture.manifest("2026-S50", base=base)["version"] == "2026-S50"
    assert len(lecture.load("aides", base=base)) == len(lecture.load("aides", "2026-S51", base=base))
    with pytest.raises(FileNotFoundError):
        lecture.load("aides", "2000-S01", base=base)
    with pytest.raises(FileNotFoundError):
        lecture.load("aides", base=tmp_path / "vide")
    with pytest.raises(ValueError):
        lecture.load("inconnue", base=base)


def test_settings_not_mutated_and_sirene_max(tmp_path):
    before = json.dumps(settings(), sort_keys=True)
    f = Fake()
    calls = []
    crun.hebdo(W50, base=tmp_path / "data" / "collecte", sources=["ademe", "sirene"], collectors=f.collectors(),
               sirene_fetch=lambda s: calls.append(s) or {"results": [FIRM, INDIV]}, sirene_max=1,
               journal_dir=tmp_path / "j", alert=lambda t, b: None)
    assert len(calls) == 1 and json.dumps(settings(), sort_keys=True) == before


def test_alert_failure_does_not_crash(tmp_path):
    f = Fake()
    f.fail.add("ademe")

    def boom(t, b):
        raise OSError("gh absent")
    m, _ = go(tmp_path, W50, f, alert=boom)
    assert m["sources"]["ademe"]["statut"] == "echec"


def test_controles_compare():
    df = pd.DataFrame({"a": range(100)})
    prev = {"sources": {"s": {"lignes": 100, "colonnes_sha": controles.colonnes_sha(["a"])}}}
    assert controles.compare(None, "s", df) == [] and controles.compare(prev, "autre", df) == []
    assert controles.compare(prev, "s", df) == []
    assert any("perte" in a for a in controles.compare(prev, "s", df.head(79)))
    assert controles.compare(prev, "s", df.head(80)) == []
    assert any("colonnes" in a for a in controles.compare(prev, "s", df, colonnes=["a", "b"]))


# --- sources de contexte -------------------------------------------------------------------------------------
def jsonstat(values, unit=None, extra_dim=False):
    dims = {"time": {"category": {"index": {str(2017 + i): i for i in range(len(values))}}}}
    ids, size = ["freq", "geo", "time"], [1, 1, len(values)]
    if unit:
        ids.insert(0, "unit")
        size.insert(0, 1)
        dims["unit"] = {"category": {"index": {"U": 0}, "label": {"U": unit}}}
    if extra_dim:
        size[0] = 2
    return {"id": ids, "size": size, "dimension": dims, "updated": "2026-12-09T23:00:00+0100",
            "value": {str(i): v for i, v in enumerate(values) if v is not None}}


def test_eurostat_parse():
    df = eurostat.parse(jsonstat([1.0, 2.0, None, 4.0], unit="Million euro"), "nama_10_gdp", "https://e.test")
    assert set(df["annee"]) == {2018, 2020}      # 2017 écartée (avant 2018), valeur manquante 2019 absente
    assert df["indicateur_id"].eq("eurostat.nama_10_gdp").all() and df["unite"].eq("Million euro").all()
    with pytest.raises(SchemaError):
        eurostat.parse(jsonstat([1.0, 2.0], extra_dim=True), "x", "u")


def test_insee_parse():
    obs = "".join(f'<Obs TIME_PERIOD="2024-{m:02d}" OBS_VALUE="{100 + m}"/>' for m in range(1, 13))
    obs += '<Obs TIME_PERIOD="2026-01" OBS_VALUE="90"/><Obs TIME_PERIOD="2026-02" OBS_VALUE="94"/>'
    obs += '<Obs TIME_PERIOD="2010-01" OBS_VALUE="50"/>'
    xml = f'<m:Message xmlns:m="urn:x"><m:DataSet><Series IDBANK="1" LAST_UPDATE="2026-11-20">{obs}</Series></m:DataSet></m:Message>'
    df = insee.parse(xml.encode(), "https://i.test")
    assert df["annee"].tolist() == [2024, 2026] and df["valeur"].tolist() == [106.5, 92.0]
    assert "2 mois" in df["unite"].iloc[1]
    with pytest.raises(SchemaError):
        insee.parse(b"<a/>", "u")


def test_budget_parse_aggregates_per_programme():
    rows = [{"exercice": 2025, "programme": "172", "autorisation_engagement": 10.0, "credit_de_paiement": 4.0},
            {"exercice": 2025, "programme": "172", "autorisation_engagement": 5.0, "credit_de_paiement": 1.0},
            {"exercice": 2025, "programme": "134", "autorisation_engagement": 1.0, "credit_de_paiement": 2.0}]
    df = budget_plf.parse(rows, "plf25-depenses-2025-selon-destination", "https://b.test")
    d = df.set_index("programme")
    assert d.loc["172", "ae_eur"] == 15 and d.loc["172", "cp_eur"] == 5 and df["etape"].eq("PLF").all()
    old = [{"programme": 224.0, "ae_plf": 7.0, "cp_plf": 8.0}]       # PLF 2024 : année déduite du nom du jeu
    d24 = budget_plf.parse(old, "plf-2024-depenses-2024-selon-nomenclatures-destination-et-nature", "u")
    assert d24["annee"].tolist() == [2024] and d24["programme"].tolist() == ["224"]
    with pytest.raises(SchemaError):
        budget_plf.parse([{"programme": "1"}], "plf25-x", "u")


# --- correctif round 1 -----------------------------------------------------------------------------------------
def test_sources_flag_reuses_other_enabled_sources(tmp_path, monkeypatch):
    monkeypatch.setitem(settings()["collecte"]["sources"]["minimis"], "enabled", True)   # restauré par monkeypatch
    monkeypatch.setitem(settings()["collecte"]["sources"]["ademe"], "enabled", True)
    for n in set(settings()["collecte"]["sources"]) - {"ademe", "minimis", "eurostat", "budget_plf", "sirene"}:
        monkeypatch.setitem(settings()["collecte"]["sources"][n], "enabled", False)
    f = Fake()
    base = tmp_path / "data/collecte"
    alerts = []
    kw = dict(collectors=f.collectors(), sirene_fetch=lambda s: {"results": [FIRM, INDIV]},
              journal_dir=tmp_path / "j", alert=lambda t, b: alerts.append(b))
    crun.hebdo(W50, base=base, **kw)
    m = crun.hebdo(W51, base=base, sources=["ademe"], **kw)
    assert m["statut"] == "partielle" and alerts == []
    for n in ("minimis", "eurostat", "budget_plf"):
        assert m["sources"][n]["statut"] == "non_demandee" and m["sources"][n]["reprise_de"] == "2026-S50"
    pub = lecture.load("aides", base=base)
    assert {"ademe", "minimis"} <= set(pub["source"]) and len(lecture.load("budget", base=base)) == 1
    assert m["journal"]["nouvelles"] == 0


def test_rerun_same_alerts_opens_one_issue(tmp_path):
    f = Fake()
    f.fail.add("ademe")
    _, a1 = go(tmp_path, W50, f)
    _, a2 = go(tmp_path, W50, f)
    assert len(a1) == 1 and a2 == []


def test_backfill_does_not_move_latest_back(tmp_path):
    f = Fake()
    go(tmp_path, W51, f)
    go(tmp_path, W50, f)
    assert (tmp_path / "data/collecte/LATEST").read_text() == "2026-S51"


def test_alert_error_in_journal_json(tmp_path):
    f = Fake()
    f.fail.add("ademe")

    def boom(t, b):
        raise OSError("gh absent")
    go(tmp_path, W50, f, alert=boom)
    assert "gh absent" in json.loads((tmp_path / "journal/2026-S50.json").read_text(encoding="utf-8"))["alerte_erreur"]


def test_reprise_dans_la_meme_semaine(tmp_path):
    """Relance de la même semaine : la source qui échoue reprend la version DE LA SEMAINE, pas la précédente."""
    f = Fake()
    go(tmp_path, W50, f)                                   # semaine précédente : 3 lignes ademe
    f.ademe_rows = f.ademe_rows + [("4", "383474814", 2026, 10), ("5", "383474814", 2026, 20)]
    m1, _ = go(tmp_path, W51, f)                           # 5 lignes ademe, publiées en S51
    assert m1["sources"]["ademe"]["lignes"] == 5
    f.fail.add("ademe")
    m2, alerts = go(tmp_path, W51, f)                      # même semaine, ademe échoue
    s = m2["sources"]["ademe"]
    assert s["statut"] == "ok" and s["lignes"] == 5 and s["reprise_de"] is None   # donnée de la même semaine
    assert alerts
    pub = lecture.load("aides", base=tmp_path / "data/collecte")
    assert (pub["source"] == "ademe").sum() == 5 and {"ademe:4", "ademe:5"} <= set(pub["aide_id"])
    # une troisième exécution de la semaine reste fidèle à l'origine de la reprise
    m3, _ = go(tmp_path, W51, f)
    assert m3["sources"]["ademe"]["lignes"] == 5 and m3["sources"]["ademe"]["statut"] == "ok"


def test_reprise_meme_semaine_echec_sans_donnee_retombe_sur_la_precedente(tmp_path):
    f = Fake()
    go(tmp_path, W50, f)
    f.fail.add("ademe")
    go(tmp_path, W51, f)                                   # S51 : ademe repris de S50
    m, _ = go(tmp_path, W51, f)                            # relance : toujours repris de S50
    assert m["sources"]["ademe"]["statut"] == "reprise" and m["sources"]["ademe"]["reprise_de"] == "2026-S50"
    assert m["sources"]["ademe"]["lignes"] == 3


def _monkey_sources(monkeypatch):
    monkeypatch.setitem(settings()["collecte"]["sources"]["minimis"], "enabled", True)
    monkeypatch.setitem(settings()["collecte"]["sources"]["ademe"], "enabled", True)
    for n in set(settings()["collecte"]["sources"]) - {"ademe", "minimis", "eurostat", "budget_plf", "sirene"}:
        monkeypatch.setitem(settings()["collecte"]["sources"][n], "enabled", False)


def test_sources_meme_semaine_garde_les_statuts(tmp_path, monkeypatch):
    _monkey_sources(monkeypatch)
    f = Fake()
    base = tmp_path / "data/collecte"
    kw = dict(collectors=f.collectors(), sirene_fetch=lambda s: {"results": [FIRM, INDIV]},
              journal_dir=tmp_path / "j", alert=lambda t, b: None)
    m1 = crun.hebdo(W50, base=base, **kw)
    assert m1["statut"] == "complete"
    m2 = crun.hebdo(W50, base=base, sources=["ademe"], **kw)
    assert m2["statut"] == "complete"
    for n in ("ademe", "minimis", "eurostat", "budget_plf"):
        s, s1 = m2["sources"][n], m1["sources"][n]
        assert s["statut"] == "ok" and s["reprise_de"] is None
        assert s["lignes"] == s1["lignes"] and s.get("colonnes") == s1.get("colonnes") and "duree_s" in s


def test_sources_semaine_anterieure_reste_reprise(tmp_path, monkeypatch):
    _monkey_sources(monkeypatch)
    f = Fake()
    base = tmp_path / "data/collecte"
    kw = dict(collectors=f.collectors(), sirene_fetch=lambda s: {"results": [FIRM, INDIV]},
              journal_dir=tmp_path / "j", alert=lambda t, b: None)
    crun.hebdo(W50, base=base, **kw)
    m = crun.hebdo(W51, base=base, sources=["ademe"], **kw)
    assert m["statut"] == "partielle"
    assert m["sources"]["minimis"]["statut"] == "non_demandee" and m["sources"]["minimis"]["reprise_de"] == "2026-S50"
    m2 = crun.hebdo(W51, base=base, sources=["ademe"], **kw)      # même semaine ensuite : statuts d'origine gardés
    assert m2["statut"] == "partielle" and m2["sources"]["minimis"]["statut"] == "non_demandee"


def test_sirene_priorite_par_montant_et_arret_propre_sur_429(tmp_path, monkeypatch):
    """HF-81 : sans stratégie publiée, le SIREN au plus gros montant est résolu en premier ; un 429 arrête sans perte."""
    from eustrat.http import SourceError
    from frstrat.collecte.sources import sirene
    monkeypatch.setattr(sirene, "statuts_courants", lambda *a, **k: None)
    f, appels, alertes = Fake(), [], []

    def fetch(siren):
        appels.append(siren)
        if len(appels) == 2:
            raise SourceError("u -> HTTP 429")
        return {"results": [{**FIRM, "siren": siren}]}
    m = crun.hebdo(W50, base=tmp_path / "data" / "collecte", sources=["ademe", "sirene"], collectors=f.collectors(),
                   sirene_fetch=fetch, journal_dir=tmp_path / "j", alert=lambda t, b: alertes.append((t, b)))
    assert appels == ["552123457", "383474814"]                      # 5 M€ avant 1,2 M€
    src = m["sources"]["sirene"]
    assert src["statut"] == "ok" and src["arret"] == "429" and src["resolus"] == 1 and src["restants"] == 1
    assert (tmp_path / "data/cache/sirene/552123457.json").is_file()   # le SIREN déjà résolu est gardé
    assert any("429" in a for a in m["alertes"]) and alertes


# --- Qualité des données (HF-92) --------------------------------------------------------------------------------
def test_qualite_dans_le_manifeste(tmp_path):
    m, _ = go(tmp_path, W50, Fake())
    q = m["sources"]["ademe"]["qualite"]
    assert q["sante"] in ("vert", "orange", "rouge") and q["lignes"] == 3 and q["fraicheur"]["retard_jours"] is not None
    assert set(m["qualite"]) >= {"vert", "orange", "rouge", "sources_a_surveiller"}
    relu = lecture.manifest(base=tmp_path / "data/collecte")
    assert relu["sources"]["ademe"]["qualite"]["sante"] == q["sante"]


def test_qualite_source_en_echec_rouge_et_alerte_de_transition(tmp_path):
    f = Fake()
    f.ademe_rows = f.ademe_rows + [("9", "383474814", 2026, 1_000)]
    go(tmp_path, W50, f)
    f.fail.add("ademe")
    m2, _ = go(tmp_path, W51, f)
    assert m2["sources"]["ademe"]["qualite"]["sante"] == "orange"          # reprise de la version précédente
    assert any(t["source"] == "ademe" for t in m2["transitions_qualite"])
    assert m2["sources"]["ademe"]["qualite"]["ecart_lignes"] == 0.0


def test_qualite_ecart_de_lignes_avec_la_version_precedente(tmp_path):
    f = Fake()
    f.ademe_rows = f.ademe_rows + [("9", "383474814", 2026, 1_000)]
    go(tmp_path, W50, f)
    f.ademe_rows = f.ademe_rows + [(str(i), "383474814", 2026, 1000 + i) for i in range(10, 20)]
    m2, _ = go(tmp_path, W51, f)
    q = m2["sources"]["ademe"]["qualite"]
    assert q["lignes_precedentes"] == 4 and q["lignes"] == 14 and q["sante"] == "orange"


def test_nettoyage_applique_quarantaine_bilan_et_reprise(tmp_path):
    f = Fake()
    f.ademe_rows = [("1", "383474814", 2025, 1_000_000), ("2", "383474814", 2025, 0), ("3", "383474814", 2030, 5),
                    ("4", "123456789", 2025, 70), ("5", "383474814", 2024, -50_000), ("6", "383474814", 2024, 200_000)]
    m, _ = go(tmp_path, W50, f)
    b = m["sources"]["ademe"]["nettoyage"]
    assert b["lignes_lues"] == 6 and b["quarantaine"] == 2 and b["nettees"] == 1 and b["identifiants_invalides"] == 1
    assert b["montant_avant_eur"] == 1_150_075 and b["montant_apres_eur"] == 1_150_070
    assert m["nettoyage"]["total"]["quarantaine"] == 2
    base = tmp_path / "data/collecte"
    q = lecture.load("quarantaine", base=base)
    assert sorted(q["motif"]) == ["année hors plage", "montant nul"] and (q["version"] == "2026-S50").all()
    assert not {"siren", "nom"} & set(q.columns)
    a = lecture.load("aides", base=base)
    assert "ademe:5" not in set(a["aide_id"]) and (a["montant_eur"] >= 0).all()
    assert a.set_index("aide_id").at["ademe:6", "montant_eur"] == 150_000.0
    assert a.set_index("aide_id").at["ademe:6", "nature_montant"] == "attribue"
    f.fail.add("ademe")                                   # reprise : la quarantaine et le bilan suivent la donnée reprise
    m2, _ = go(tmp_path, W51, f)
    assert m2["sources"]["ademe"]["statut"] == "reprise" and m2["sources"]["ademe"]["nettoyage"]["quarantaine"] == 2
    assert len(lecture.load("quarantaine", base=base)) == 2


def test_sirene_en_masse_verifie_les_personnes_morales(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq
    noms = ["siren", "statutDiffusionUniteLegale", "trancheEffectifsUniteLegale", "categorieEntreprise", "etatAdministratifUniteLegale",
            "categorieJuridiqueUniteLegale", "activitePrincipaleUniteLegale", "nomenclatureActivitePrincipaleUniteLegale"]
    lignes = [("732829320", "O", None, "PME", "A", "5499", "62.01Z", "NAFRev2"),       # personne morale, absente de l'API
              ("552100554", "O", None, "PME", "A", "1000", "01.11Z", "NAFRev2")]       # entrepreneur individuel
    pq_f = tmp_path / "stock.parquet"
    pq.write_table(pa.table({n: [l[i] for l in lignes] for i, n in enumerate(noms)}), pq_f)

    f = Fake()
    f.ademe_rows = [("1", "383474814", 2025, 1_000), ("2", "732829320", 2025, 2_000), ("3", "552100554", 2025, 3_000)]
    base = tmp_path / "data" / "collecte"
    demandes = []
    m = crun.hebdo(W50, base=base, sources=["ademe", "sirene"], collectors=f.collectors(), journal_dir=tmp_path / "journal",
                   sirene_fetch=lambda s: demandes.append(s) or {"results": [FIRM] if s == "383474814" else []}, alert=lambda t, b: None,
                   stock_fns=(lambda url, dest: dest.write_bytes(pq_f.read_bytes()) or 1, lambda: "https://x.test/s.parquet"))
    assert "552100554" not in demandes and "383474814" in demandes     # personne physique connue du stock : pas d'appel à l'API
    a = lecture.load("aides", base=base).set_index("aide_id")
    assert a.at["ademe:1", "siren_statut"] == "verifie" and a.at["ademe:2", "siren_statut"] == "verifie"
    assert a.at["ademe:2", "naf"] == "62.01Z" and a.at["ademe:2", "siren"] == "732829320"
    assert a.at["ademe:3", "siren_statut"] == "masque_personne_physique" and a.at["ademe:3", "siren"] == "masque"
    assert m["sources"]["sirene"]["stock"]["rafraichi"] is True
    assert "552100554" not in set(lecture.load("entreprises", base=base)["siren"])


def test_aucun_fichier_de_la_version_ne_contient_de_personne_physique(tmp_path):
    """Toute la version est publiée (dépôt public) : les fichiers par source sont masqués comme la table consolidée."""
    go(tmp_path, W50, Fake())
    v = tmp_path / "data/collecte/2026-S50"
    fichiers = sorted(v.rglob("*.parquet"))
    assert any(p.parent.name == "aides" for p in fichiers)
    for p in fichiers:
        txt = pd.read_parquet(p).to_csv()
        assert "552123457" not in txt, p
    part = pd.read_parquet(v / "aides" / "ademe.parquet").set_index("aide_id")
    assert part.at["ademe:2", "siren"] == "masque" and pd.isna(part.at["ademe:2", "objectif"])
    assert part.at["ademe:1", "siren"] == "383474814"


def test_reprise_d_une_source_repart_des_fichiers_masques(tmp_path):
    f = Fake()
    go(tmp_path, W50, f)
    f.fail = {"ademe"}
    go(tmp_path, W51, f)
    part = pd.read_parquet(tmp_path / "data/collecte/2026-S51" / "aides" / "ademe.parquet")
    assert "552123457" not in part.to_csv()


def test_changement_de_colonnes_declare_ne_stoppe_pas_la_source():
    from frstrat.collecte import controles
    prev = {"sources": {"x": {"colonnes_sha": controles.colonnes_sha(["a"]), "colonnes": ["a"], "lignes": 1}}}
    df = pd.DataFrame({"a": [1], "b": [2]})
    imprevu = controles.compare(prev, "x", df, ["a", "b"])
    assert imprevu and "colonnes changées (" in imprevu[0]
    declare = controles.compare(prev, "x", df, ["a", "b"], [controles.colonnes_sha(["a", "b"])])
    assert declare and controles.ACCEPTEES in declare[0] and "colonnes changées (" not in declare[0]


def test_collecte_sans_sirene_applique_l_extrait_du_stock_deja_present(tmp_path):
    """Une source seule (Sirene non demandée) : une personne physique que seul le stock reconnaît reste masquée."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    noms = ["siren", "statutDiffusionUniteLegale", "trancheEffectifsUniteLegale", "categorieEntreprise", "etatAdministratifUniteLegale",
            "categorieJuridiqueUniteLegale", "activitePrincipaleUniteLegale", "nomenclatureActivitePrincipaleUniteLegale"]
    pq_f = tmp_path / "stock.parquet"
    pq.write_table(pa.table({n: [v] for n, v in zip(noms, ("383474814", "O", None, "GE", "A", "1000", "70.10Z", "NAFRev2"))}), pq_f)
    f = Fake()
    f.ademe_rows = [("1", "383474814", 2025, 1_000)]
    base = tmp_path / "data" / "collecte"
    kw = dict(base=base, collectors=f.collectors(), journal_dir=tmp_path / "journal", alert=lambda t, b: None,
              sirene_fetch=lambda s: {"results": [FIRM]})
    crun.hebdo(W50, sources=["ademe", "sirene"], **kw)            # API seule : « société », mise en cache comme vérifiée
    crun.hebdo(W51, sources=["ademe", "sirene"], stock_fns=(lambda url, dest: dest.write_bytes(pq_f.read_bytes()) or 1, lambda: "u"), **kw)
    assert "383474814" not in set(lecture.load("entreprises", base=base)["siren"])   # le stock (entrepreneur individuel) fait foi
    crun.hebdo(W52, sources=["ademe"], **kw)        # source seule : le cache de l'API dit « société », l'extrait doit encore primer
    assert "383474814" not in set(lecture.load("entreprises", base=base)["siren"])
    assert lecture.load("aides", base=base).iloc[0]["siren"] == "masque"
