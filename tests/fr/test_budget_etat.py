"""Source `budget_etat` : crédits de l'État par mission, programme et action (LFI 2021-2026, PLF 2027). Sans réseau ; fixtures extraites
des jeux réels (programmes 181 et 134 seulement)."""
import json
from pathlib import Path

import pandas as pd
import pytest

from eustrat.http import Fetched
from eustrat import runlog
from frstrat.collecte.sources import budget_etat as be
from frstrat.schema import BUDGET_ETAT_COLUMNS, SchemaError, validate

FX = Path(__file__).parent / "fixtures"


def rows(name):
    return json.loads((FX / name).read_text(encoding="utf-8"))


def test_nombres_francais_et_codes():
    assert be._num("533 092 043") == 533092043.0 and be._num("1\u00a0234,5") == 1234.5
    assert pd.isna(be._num("")) and pd.isna(be._num(None)) and pd.isna(be._num("abc"))
    assert be._prog("181.0") == "181" and be._prog(181) == "181" and be._prog(None) is None and be._prog("x") is None
    assert be._action("181", "12") == "181-12" and be._action("181", "181-12") == "181-12" and be._action("181", None) is None


def test_csv_lfi_porte_lfi_et_plf_de_l_annee():
    d = be.parse_csv_lfi((FX / "budget_etat_lfi2021.csv").read_bytes(), 2021)
    assert set(d["etape"]) == {"lfi", "plf"} and set(d["annee"]) == {2021}
    assert set(d["programme_code"]) == {"134", "181"} and (d["perimetre"] == "credits_programme").all()
    assert d["action"].str.match(r"^(134|181)-\d{2}$").all()
    assert d["ae"].notna().all() and d["cp"].notna().all() and (d["cp"] >= 0).all()
    assert d["programme_libelle"].str.contains("Prévention des risques|Développement des entreprises").all()   # accents lus (cp1252)
    # une seule ligne par (étape, action) après agrégation des sous-actions et catégories
    assert not d.duplicated(["etape", "programme_code", "action"]).any()


def test_csv_lfi_colonnes_inattendues():
    with pytest.raises(SchemaError):
        be.parse_csv_lfi(b"a;b\n1;2\n", 2021)


def test_lfi_2023_est_plf_plus_amendements():
    r = rows("budget_etat_lfi2023.json")
    d = be.parse_ods_lfi_amd(r, 2023)
    assert set(d["etape"]) == {"lfi", "plf"}
    cp_plf = sum(x["cp_t2_plf_2023"] + x["cp_hors_t2_plf_2023"] for x in r)
    cp_amd = sum(x["cp_t2_amendements_2023"] + x["cp_hors_t2_amendements_2023"] for x in r)
    assert d.loc[d["etape"] == "plf", "cp"].sum() == pytest.approx(cp_plf)
    assert d.loc[d["etape"] == "lfi", "cp"].sum() == pytest.approx(cp_plf + cp_amd)
    with pytest.raises(SchemaError):
        be.parse_ods_lfi_amd([{"programme": 1}], 2023)


def test_plf_2024_et_2025_formats_differents():
    d24 = be.parse_ods_plf(rows("budget_etat_plf2024.json"), 2024)
    d25 = be.parse_ods_plf(rows("budget_etat_plf2025.json"), 2025)
    for d, an in ((d24, 2024), (d25, 2025)):
        assert (d["annee"] == an).all() and (d["etape"] == "plf").all() and d["cp"].notna().all()
        assert d["action"].str.match(r"^\d{3}-\d{2}$").all() and d["mission"].notna().all()
    assert d25["cp"].sum() == pytest.approx(sum(x["credit_de_paiement"] for x in rows("budget_etat_plf2025.json")))
    with pytest.raises(SchemaError):
        be.parse_ods_plf([{"programme": 1}], 2025)


def test_budget_vert_garde_les_credits_budgetaires_et_deux_etapes():
    d = be.parse_ods_budget_vert(rows("budget_etat_budget_vert2026.json"))
    assert set(zip(d["annee"], d["etape"])) == {(2025, "lfi"), (2026, "plf")}      # dépenses fiscales écartées
    assert (d["perimetre"] == "budget_vert").all() and d["ae"].isna().all() and d["cp"].notna().all()
    assert set(d["programme_code"]) <= {"134", "181"}
    with pytest.raises(SchemaError):
        be.parse_ods_budget_vert([{"numero_programme": 1}])


def test_subventions_operateurs_lfi_n_1_et_plf_n():
    r = rows("budget_etat_operateurs2027.json")
    d = be.parse_ods_operateurs(r, 2027)
    assert set(zip(d["annee"], d["etape"])) == {(2026, "lfi"), (2027, "plf")}
    assert (d["perimetre"] == "subventions_operateurs").all() and d["operateur"].notna().all()
    ademe = d[(d["programme_code"] == "181") & d["operateur"].str.startswith("ADEME")].set_index("etape")
    brut = next(x for x in r if x["programme"] == 181 and x["operateur"].startswith("ADEME"))
    assert ademe.loc["lfi", "cp"] == pytest.approx(sum(v for k, v in brut.items() if k.startswith("lfi_n_1_cp") and v))
    assert ademe.loc["plf", "ae"] == pytest.approx(sum(v for k, v in brut.items() if k.startswith("plf_n_ae") and v))
    assert d[d["programme_code"] == "386"].query("etape == 'lfi'")["cp"].sum() == 0     # programme créé en 2027


def test_licence_et_date_depuis_les_metadonnees():
    assert be.licence_et_date({"license": "lov2", "created_at": "2026-11-09T10:00:00+00:00"}, "x") == ("Licence Ouverte 2.0", "2026-11-09")
    assert be.licence_et_date(None, "Licence Ouverte 2.0") == ("Licence Ouverte 2.0", None)
    assert be.licence_et_date({"license": "odc-odbl"}, "x")[0] == "Open Database License (ODbL)"
    assert be.licence_et_date({"license": "notspecified", "last_modified": "2023-10-03T18:39:10+00:00"}, "x") == (
        "Non spécifiée par le producteur (data.gouv.fr et data.economie.gouv.fr)", "2023-10-03")


def _jeu(f, an, i):
    return {"id": i, "format": f, "annee": an}


def test_finir_complete_les_libelles_et_valide():
    a = be.parse(_jeu("ods_plf", 2025, "plf2025"), (FX / "budget_etat_plf2025.json").read_bytes()).assign(
        jeu="plf2025", source_url="u", licence="Licence Ouverte 2.0", publie_le="2024-10-11")
    b = be.parse(_jeu("ods_plf", 2025, "x"), (FX / "budget_etat_plf2025.json").read_bytes()).assign(
        annee=2024, programme_libelle=None, mission=None, jeu="plf2024", source_url="u", licence="L", publie_le=None)
    df = be.finir([a, b])
    assert list(df.columns) == list(BUDGET_ETAT_COLUMNS)
    assert df["programme_libelle"].notna().all() and df["mission"].notna().all()       # hérités de l'autre jeu
    assert str(df["publie_le"].dtype).startswith("datetime64")


def test_schema_refuse_etape_et_perimetre_inconnus():
    d = be.parse(_jeu("ods_plf", 2025, "p"), (FX / "budget_etat_plf2025.json").read_bytes()).assign(
        jeu="p", source_url="u", licence="L", publie_le=pd.NaT)
    validate(d, BUDGET_ETAT_COLUMNS, "budget_etat")
    with pytest.raises(SchemaError):
        validate(d.assign(etape="PLF"), BUDGET_ETAT_COLUMNS, "budget_etat")
    with pytest.raises(SchemaError):
        validate(d.assign(perimetre="autre"), BUDGET_ETAT_COLUMNS, "budget_etat")


def test_collect_complet_avec_reseau_simule(monkeypatch, tmp_path):
    jeux = [
        {"id": "lfi2021", "format": "csv_lfi", "annee": 2021, "url": "https://a.test/lfi2021.csv", "datagouv": "dg1"},
        {"id": "plf2025", "format": "ods_plf", "annee": 2025, "url": "https://a.test/plf2025.json", "datagouv": "dg2"},
        {"id": "operateurs2027", "format": "ods_operateurs", "annee": 2027, "url": "https://a.test/op.json"},
    ]
    contenus = {"https://a.test/lfi2021.csv": (FX / "budget_etat_lfi2021.csv").read_bytes(),
                "https://a.test/plf2025.json": (FX / "budget_etat_plf2025.json").read_bytes(),
                "https://a.test/op.json": (FX / "budget_etat_operateurs2027.json").read_bytes(),
                "https://d.test/api/dg1/": json.dumps({"license": "lov2", "created_at": "2021-02-11T13:00:00"}).encode(),
                "https://d.test/api/dg2/": json.dumps({"license": "lov2", "created_at": "2024-10-11T08:00:00"}).encode()}
    vus = []

    def faux_fetch(url, **kw):
        vus.append(url)
        if url == "https://d.test/api/":
            return Fetched(url, url, 200, "application/json", "00", None, "2026-12-17T00:00:00+00:00",
                           json.dumps({"data": [{"title": "Projet de loi de finances pour 2027 (PLF 2027) - opérateurs"}]}).encode())
        if url not in contenus:
            raise RuntimeError("hors périmètre simulé : " + url)
        return Fetched(url, url, 200, "text/plain", "ab" * 32, None, "2026-12-17T00:00:00+00:00", contenus[url])

    cfg = {"licence": "Licence Ouverte 2.0", "datagouv": "https://d.test/api", "annee_plf": 2027, "jeux": jeux, "organisation": "o"}
    monkeypatch.setattr(be, "fetch", faux_fetch)
    monkeypatch.setattr(be, "settings", lambda: {"collecte": {"sources": {"budget_etat": cfg}}})
    with runlog.run("test.budget_etat") as run:
        df = be.collect(run, tmp_path / "raw")
    assert list(df.columns) == list(BUDGET_ETAT_COLUMNS)
    assert set(df["jeu"]) == {"lfi2021", "plf2025", "operateurs2027"} and (df["licence"] == "Licence Ouverte 2.0").all()
    assert df.loc[df["jeu"] == "plf2025", "publie_le"].iloc[0] == pd.Timestamp("2024-10-11")
    assert df.loc[df["jeu"] == "operateurs2027", "publie_le"].isna().all()               # pas de métadonnées : date inconnue, pas inventée
    assert set(zip(df["annee"], df["etape"])) >= {(2021, "lfi"), (2025, "plf"), (2026, "lfi"), (2027, "plf")}
    assert run.record["counts"]["budget_etat.jeux_lfi_2027_publies"] == 0              # un PLF n'est pas une LFI
    assert all(u.startswith(("https://a.test", "https://d.test")) for u in vus)


def _table_fixture():
    d = be.parse(_jeu("ods_operateurs", 2027, "operateurs2027"), (FX / "budget_etat_operateurs2027.json").read_bytes())
    return be.finir([d.assign(jeu="operateurs2027", source_url="https://x.test", licence="Licence Ouverte 2.0", publie_le="2026-11-09")])


def test_hebdo_publie_la_table_et_reprend_la_derniere_version_valide(tmp_path, monkeypatch):
    from datetime import date

    import eustrat.runlog as runlog
    from frstrat.collecte import lecture, run as crun
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))
    etat = {"echec": False}

    def collecteur(r, raw):
        if etat["echec"]:
            raise RuntimeError("HTTP 503")
        return _table_fixture()
    base = tmp_path / "data" / "collecte"
    kw = dict(base=base, sources=["budget_etat"], collectors={"budget_etat": collecteur}, journal_dir=tmp_path / "journal",
              alert=lambda t, b: None, sirene_fetch=lambda s: {"results": []})
    m1 = crun.hebdo(date(2026, 12, 14), **kw)
    n = m1["sources"]["budget_etat"]["lignes"]
    assert n > 0 and m1["lignes"]["budget_etat"] == n and len(lecture.load("budget_etat", base=base)) == n
    etat["echec"] = True
    m2 = crun.hebdo(date(2026, 12, 21), **kw)
    s = m2["sources"]["budget_etat"]
    assert s["statut"] == "reprise" and s["reprise_de"] == "2026-S51" and s["lignes"] == n
    assert len(lecture.load("budget_etat", base=base)) == n                      # jamais une table vide


def _be(cible_181=120.0):
    import pandas as pd
    r = []
    for etape, an, prog, cp in [("lfi", 2026, "181", 100.0e6), ("plf", 2027, "181", cible_181 * 1e6),
                                ("lfi", 2026, "424", 50.0e6), ("plf", 2027, "424", 40.0e6)]:
        r.append({"perimetre": "subventions_operateurs", "etape": etape, "annee": an, "programme_code": prog, "cp": cp,
                  "publie_le": pd.Timestamp("2026-11-09"),
                  "source_url": "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/plf-2027-pap/exports/json"})
    return pd.DataFrame(r)


def test_actualites_budget_etat_faits_et_changements():
    import pandas as pd
    from frstrat.collecte import actualites as A
    man = {"version": "2026-S52", "date": "2026-12-21", "statut": "complete", "alertes": [], "sources": {}}
    res = A.actualites(pd.DataFrame(columns=["source", "annee"]), pd.DataFrame(), pd.DataFrame(), man, {},
                       budget_etat=_be(), budget_etat_precedent=_be(110.0))
    ids = {x["id"]: x for x in res}
    x = ids["budget-etat:plf2027"]
    assert x["rubrique"] == "Budget" and "09/11/2026" in x["titre"] and "deposé" not in x["resume"]
    assert x["detail"]["source_url"] == "https://data.economie.gouv.fr/explore/dataset/plf-2027-pap/"
    assert "1 programme(s) en hausse, 1 en baisse" in x["resume"] and "PLF 2027 déposé" in x["resume"]
    assert "budget-etat:changements:2027" in ids
    sans = A.actualites(pd.DataFrame(columns=["source", "annee"]), pd.DataFrame(), pd.DataFrame(), man, {},
                        budget_etat=_be(), budget_etat_precedent=_be())
    assert "budget-etat:changements:2027" not in {y["id"] for y in sans}
