"""Collecte des appels à projets (table `aap`) : parse sur fixtures réduites, schéma, actualités, exécutant (sans réseau).

Fixtures au vrai format (lignes réelles réduites) : les colonnes de contact et de texte libre sont remplacées par des
valeurs fictives pour prouver qu'elles ne sont jamais lues ; les titres de projets ANR sont fictifs.
"""
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

import eustrat.runlog as runlog
from frstrat import dispositifs
from frstrat.collecte import actualites as A, lecture, run as crun, tableau
from frstrat.collecte.sources import aap_anr_dgpie, aap_eu, aap_idf, aap_occitanie, aap_tee
from frstrat.collecte.sources import _aap as a
from frstrat.schema import AAP_COLUMNS, SchemaError, validate

FX = Path(__file__).parent / "fixtures"
URL, SHA = "https://exemple.test/fichier", "ab" * 32
T = date(2026, 12, 14)


def raw(name):
    return (FX / name).read_bytes()


def alltext(df):
    return " ".join(df.astype("string").fillna("").to_numpy().ravel())


def check_schema(df, source):
    assert list(df.columns) == list(AAP_COLUMNS)
    assert df["aap_id"].is_unique and df["aap_id"].str.startswith(source + ":").all()
    assert df["source"].eq(source).all() and (df["source_url"] == URL).all() and (df["source_sha256"] == SHA).all()
    assert df["origine"].eq("catalogue").all()
    assert df["famille"].isin(dispositifs.FAMILLES).all()
    assert df["statut"].dropna().isin(["ouvert", "clos", "a_venir"]).all()
    validate(df, AAP_COLUMNS, "aap")


# --- utilitaires -------------------------------------------------------------------------------------------------
def test_famille_nette_ou_autre():
    assert a.famille("Appel à projets hydrogène et énergies renouvelables") == "energie"
    assert a.famille("Soutien à la formation et à l'apprentissage") == "emploi_formation"
    assert a.famille("Aide à la lecture de loisirs") == "autre"                       # aucun mot-clé
    assert a.famille("Innovation numérique") == "autre"                              # égalité : pas net


def test_statut():
    d = lambda s: pd.Timestamp(s)   # noqa: E731
    assert a.statut(d("2027-01-01"), None, T) == "a_venir"
    assert a.statut(d("2026-01-01"), d("2026-06-01"), T) == "clos"
    assert a.statut(d("2026-01-01"), d("2027-06-01"), T) == "ouvert"
    assert a.statut(None, d("2027-06-01"), T) == "ouvert"
    assert a.statut(d("2026-01-01"), None, T) is None                                 # clôture inconnue : indéterminé
    assert a.statut(d("2026-01-01"), None, T, sans_cloture="ouvert") == "ouvert"
    assert a.statut(None, None, T) is None


def test_dates_paris_et_texte():
    d = a.dates_paris(pd.Series(["2021-02-03T23:00:00+00:00", "n'importe quoi", None]))
    assert d.iloc[0] == pd.Timestamp("2021-02-04") and d.iloc[1:].isna().all()
    assert a.texte("Appel &#171;&nbsp;Énergie&nbsp;&#187; <b>citoyens</b>") == "Appel « Énergie » citoyens"
    assert a.texte(None) is None and a.texte("  ") is None


# --- Île-de-France -----------------------------------------------------------------------------------------------
def test_parse_idf():
    df = aap_idf.parse(raw("aap_idf.csv"), URL, SHA, T)
    check_schema(df, "aap_idf")
    assert len(df) == 6 and df.attrs["dropped"] == 2                  # 2 aides permanentes sans date, écartées
    assert df["financeur"].eq("Région Île-de-France").all() and df["region_code"].eq("11").all()
    ids = set(df["aap_id"])
    assert {"aap_idf:668:2023-12", "aap_idf:430:2021-02", "aap_idf:614:sans-date", "aap_idf:104:2026-03",
            "aap_idf:104:2027-03"} <= ids
    r = df.set_index("aap_id")
    assert r.loc["aap_idf:668:2023-12", "statut"] == "clos" and r.loc["aap_idf:668:2023-12", "annee"] == 2023
    assert r.loc["aap_idf:430:2021-02", "statut"] == "ouvert"                    # ouverte sans clôture : hypothèse documentée
    assert r.loc["aap_idf:430:2021-02", "date_ouverture"] == pd.Timestamp("2021-02-04")      # UTC -> Paris
    assert r.loc["aap_idf:614:sans-date", "annee"] == 2023 and pd.isna(r.loc["aap_idf:614:sans-date", "date_ouverture"])
    futur = r.loc["aap_idf:104:2027-03"]
    assert futur["statut"] == "a_venir" and pd.isna(futur["date_cloture"]) and futur["annee"] == 2027
    assert df["budget_eur"].isna().all() and df["dispositif_id"].isna().all()
    assert df["titre"].notna().all() and df["url"].str.startswith("https://www.iledefrance.fr/").all()


def test_idf_ne_lit_aucune_coordonnee():
    df = aap_idf.parse(raw("aap_idf.csv"), URL, SHA, T)
    texte = alltext(df)
    assert "example.test" not in texte and "@" not in texte and "mailto" not in texte
    assert "Contact" not in " ".join(df.columns)


def test_idf_colonnes_manquantes():
    with pytest.raises(SchemaError):
        aap_idf.parse(b"a;b\n1;2\n", URL, SHA, T)


# --- Occitanie ---------------------------------------------------------------------------------------------------
def test_parse_occitanie():
    df = aap_occitanie.parse(raw("aap_occitanie.csv"), URL, SHA)
    check_schema(df, "aap_occitanie")
    assert len(df) == 4 and df.attrs["dropped"] == 2                  # 2 « Aides » (dispositifs permanents) écartées
    assert df["date_ouverture"].isna().all() and df["date_cloture"].isna().all()
    assert df["annee"].isna().all() and df["statut"].isna().all() and df["budget_eur"].isna().all()
    assert df["financeur"].eq("Région Occitanie").all() and df["region_code"].eq("76").all()
    assert not df["titre"].str.contains("&#|&nbsp;").any()
    assert df["aap_id"].str.contains("[A-Za-z]").all() and not df["aap_id"].str.contains("https?:").any()
    assert "Chapeau" not in " ".join(df.columns) and "Texte libre" not in alltext(df)


# --- ANR ---------------------------------------------------------------------------------------------------------
def test_parse_anr_dgpie():
    df = aap_anr_dgpie.parse(raw("aap_anr_dgpie.csv"), URL, SHA, "60ca244980d5c4f0aecd07d1")
    check_schema(df, "aap_anr_dgpie")
    assert df.attrs["dropped"] == 1                                   # édition « n/a »
    assert sorted(df["aap_id"]) == ["aap_anr_dgpie:IDEX:2011", "aap_anr_dgpie:LABX:2011", "aap_anr_dgpie:PESA:2026"]
    r = df.set_index("aap_id")
    assert r.loc["aap_anr_dgpie:LABX:2011", "budget_eur"] == pytest.approx(13177862 + 3267948 + 3800000)
    assert pd.isna(r.loc["aap_anr_dgpie:PESA:2026", "budget_eur"])                  # aide allouée nulle : NA
    assert df["statut"].eq("clos").all() and df["famille"].eq("recherche").all() and df["financeur"].eq("ANR").all()
    assert df["date_ouverture"].isna().all() and (df["annee"] == [2011, 2011, 2026]).all()
    assert "Titre de projet de test" not in alltext(df)     # aucun texte de projet
    assert df["url"].eq("https://www.data.gouv.fr/datasets/60ca244980d5c4f0aecd07d1/").all()


def test_anr_ressource_par_id_puis_par_nom():
    meta = {"resources": [{"id": "x", "format": "csv", "url": "https://s/x-partenaires.csv"},
                          {"id": "y", "format": "csv", "url": "https://s/x-projets.csv"}]}
    assert aap_anr_dgpie.ressource(meta, "y")["url"].endswith("projets.csv")
    assert aap_anr_dgpie.ressource(meta, "inconnu")["id"] == "y"                    # jamais le fichier « partenaires »
    with pytest.raises(Exception):
        aap_anr_dgpie.ressource({"resources": [meta["resources"][0]]}, "inconnu")


# --- transition écologique --------------------------------------------------------------------------------------
def test_parse_tee():
    df = aap_tee.parse(raw("aap_tee.csv"), URL, SHA, T)
    check_schema(df, "aap_tee")
    assert len(df) == 4 and df.attrs["dropped"] == 2                  # 2 dispositifs permanents sans clôture
    assert "ADEME" in set(df["financeur"]) and not df["financeur"].str.contains("Mission transition").any()
    r = df.set_index("titre")
    assert r.loc["Baisse Les Watts", "statut"] == "clos" and r.loc["Programme PAMI", "statut"] == "ouvert"
    assert r.loc["Programme PAMI", "date_cloture"] == pd.Timestamp("2027-01-10")
    assert not df["url"].str.contains(r"\?").any()
    assert df["region_code"].isna().all()                              # plusieurs régions ou national : NA


def test_tee_financeur():
    assert aap_tee.financeur('[{"nom":"AGENCE DE L ENVIRONNEMENT ET DE LA MAITRISE DE L ENERGIE (ADEME)"}]') == "ADEME"
    assert aap_tee.financeur('[{"nom":"BPIFRANCE"}]') == "Bpifrance"
    assert aap_tee.financeur('[{"nom":"CMA FRANCE (APCM)"}]') == "CMA France"
    assert aap_tee.financeur('[{"nom":"MINISTERE DE LA TRANSITION ECOLOGIQUE, DE LA FORET"}]').startswith("Ministère")
    assert aap_tee.financeur('[{"nom":""}]') == aap_tee.DEFAUT and aap_tee.financeur("pas du json") == aap_tee.DEFAUT
    assert aap_tee._region("REG-76") == "76" and pd.isna(aap_tee._region("REG-76|REG-11"))


# --- appels UE ----------------------------------------------------------------------------------------------------
def test_parse_eu():
    b = raw("aap_eu_links.parquet")
    df = aap_eu.parse(b, URL, SHA, T)
    check_schema(df, "aap_eu")
    assert len(df) == 10 and df["financeur"].eq("Commission européenne").all()
    r = df.set_index("aap_id")
    assert r.loc["aap_eu:HORIZON-MSCA-2023-CITIZENS-01-01", "dispositif_id"] == "horizon_msca"
    assert r.loc["aap_eu:HORIZON-MSCA-2023-CITIZENS-01-01", "famille"] == "recherche"
    assert r.loc["aap_eu:HORIZON-EIC-2024-PATHFINDEROPEN-01-01", "dispositif_id"] == "horizon_eic_pathfinder_transition"
    assert r.loc["aap_eu:DIGITAL-2025-AI-08-DS-SUPPORT", "dispositif_id"] == "fts_digital_europe"
    assert r.loc["aap_eu:LIFE-2023-CET-BETTERRENO", "famille"] == "energie"
    assert pd.isna(r.loc["aap_eu:HORIZON-JU-CBE-2023-2-S-01", "dispositif_id"])        # pas de règle évidente
    assert r.loc["aap_eu:HORIZON-EURATOM-2023-NRT-01-01", "dispositif_id"] == "euratom"
    assert df["date_cloture"].isna().all() and df["date_ouverture"].notna().all()
    assert (df["statut"] == "a_venir").sum() == 1 and df["statut"].isna().sum() == 9      # sans clôture : indéterminé
    assert df["budget_eur"].notna().all() and (df["annee"] == pd.to_datetime(df["date_ouverture"]).dt.year).all()


def test_eu_dispositif_ids_existent_au_referentiel():
    ids = {d["id"] for d in dispositifs.load()}
    fam = {d["id"]: d["famille"] for d in dispositifs.load()}
    for _motif, f, disp in aap_eu.REGLES:
        if disp:
            assert disp in ids, disp
            assert fam[disp] == f or f in dispositifs.FAMILLES


def test_eu_parquet_illisible():
    with pytest.raises(SchemaError):
        aap_eu.parse(b"pas du parquet", URL, SHA, T)


def test_eu_collect_lecture_locale(tmp_path, _runs):
    (tmp_path / "q1" / "2026-12").mkdir(parents=True)
    (tmp_path / "q1" / "2026-11").mkdir(parents=True)
    src = FX / "aap_eu_links.parquet"
    for v in ("2026-11", "2026-12"):
        (tmp_path / "q1" / v / "links.parquet").write_bytes(src.read_bytes())
    (tmp_path / "CURRENT").write_text("2026-11\n")
    assert aap_eu.fichier_links(tmp_path) == tmp_path / "q1" / "2026-11" / "links.parquet"       # CURRENT prime
    (tmp_path / "CURRENT").unlink()
    assert aap_eu.fichier_links(tmp_path) == tmp_path / "q1" / "2026-12" / "links.parquet"       # à défaut, la plus récente
    with runlog.run("collecte.aap_eu") as r:                              # aucune requête : lecture du fichier local
        df = aap_eu.collect(r, tmp_path, today=T, racine=tmp_path)
    assert len(df) == 10 and df["source_sha256"].str.fullmatch("[0-9a-f]{64}").all()
    assert r.record["inputs"]["aap_eu"]["colonnes"] == aap_eu.COLONNES
    with pytest.raises(Exception):
        aap_eu.fichier_links(tmp_path / "vide")


# --- actualités ---------------------------------------------------------------------------------------------------
MAN = {"version": "2026-S51", "date": "2026-12-14", "statut": "complete", "alertes": [], "sources": {}}


def table(*rows):
    base = {"titre": "Appel test", "financeur": "Région A", "programme": None, "famille": "autre", "dispositif_id": None,
            "annee": 2026, "date_ouverture": pd.Timestamp("2026-11-01"), "date_cloture": pd.Timestamp("2027-02-01"),
            "budget_eur": 1_000_000.0, "beneficiaires_cibles": None, "secteurs": None, "region_code": None,
            "url": "https://x.test/a", "statut": "ouvert", "origine": "catalogue", "source": "aap_idf",
            "source_url": "https://x.test", "source_sha256": SHA}
    return validate(pd.DataFrame([{**base, **r} for r in rows]), AAP_COLUMNS, "aap")


def actus(aap, prec=None):
    return A.actualites(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), MAN, {}, aap=aap, aap_precedent=prec)


def rub(res):
    return [x for x in res if x["rubrique"] == "Appels à projets"]


def test_actualite_etat_ouverts_a_venir_par_financeur():
    t = table({"aap_id": "aap_idf:1"}, {"aap_id": "aap_idf:2", "statut": "a_venir"},
              {"aap_id": "aap_idf:3", "statut": "clos"},
              {"aap_id": "aap_eu:1", "financeur": "Commission européenne", "source": "aap_eu", "statut": None})
    x = rub(actus(t))
    assert [y["id"] for y in x] == ["aap:etat"]                        # première collecte : aucun événement
    e = x[0]
    assert e["titre"] == "Appels à projets : 1 ouverts, 1 à venir"
    assert {"libelle": "Région A", "valeur": "1 ouverts, 1 à venir"} in e["chiffres"]
    assert {"libelle": "Commission européenne", "valeur": "0 ouverts, 0 à venir"} in e["chiffres"]
    assert any("clôture" in s for s in e["detail"]["a_savoir"]) is False       # toutes les clôtures renseignées sauf EU
    assert not A.est_evenement("aap:etat")


def test_actualite_nouveaux_appels_premiere_semaine():
    prec = table({"aap_id": "aap_idf:1"})
    cour = table({"aap_id": "aap_idf:1"}, {"aap_id": "aap_idf:2", "titre": "Appel nouveau"},
                 {"aap_id": "aap_idf:3", "statut": "a_venir", "titre": "Autre nouveau"},
                 {"aap_id": "aap_eu:9", "financeur": "Commission européenne", "source": "aap_eu"})   # source absente avant
    x = rub(actus(cour, prec))
    ev = [y for y in x if y["id"].startswith("aap-nouveau:")]
    assert len(ev) == 1 and A.est_evenement(ev[0]["id"])             # la source `aap_eu` est nouvelle : pas un « nouvel appel »
    assert ev[0]["id"].startswith("aap-nouveau:region-a:")
    assert {"libelle": "Nouveaux appels", "valeur": "2"} in ev[0]["chiffres"]
    assert "2 nouveaux appels" in ev[0]["resume"] and "Appel nouveau" in ev[0]["resume"]
    assert "Autre nouveau" in ev[0]["resume"]
    # même table la semaine suivante : plus aucun nouvel appel
    assert not [y for y in rub(actus(cour, cour)) if y["id"].startswith("aap-nouveau:")]


def test_actualite_aap_sans_donnee():
    assert not rub(actus(None))
    assert not rub(actus(table({"aap_id": "aap_idf:1"}).iloc[0:0]))


# --- exécutant, manifeste, publication ----------------------------------------------------------------------------
@pytest.fixture
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


def test_hebdo_publie_aap_et_nouveaux_appels(tmp_path, _runs):
    etat = {"rows": [{"aap_id": "aap_idf:1"}]}

    def idf(r, raw_dir):
        return table(*etat["rows"])
    base = tmp_path / "data" / "collecte"
    kw = dict(base=base, sources=["aap_idf"], collectors={"aap_idf": idf}, sirene_fetch=lambda s: {"results": []},
              journal_dir=tmp_path / "journal", alert=lambda t, b: None)
    m1 = crun.hebdo(date(2026, 12, 7), **kw)
    assert m1["sources"]["aap_idf"]["statut"] == "ok" and m1["sources"]["aap_idf"]["lignes"] == 1
    assert m1["lignes"]["aap"] == 1 and len(lecture.load("aap", "2026-S50", base)) == 1
    assert [x["id"] for x in m1["journal"]["actualites"] if x["rubrique"] == "Appels à projets"] == ["aap:etat"]
    etat["rows"] = [{"aap_id": "aap_idf:1"}, {"aap_id": "aap_idf:2", "titre": "Appel inédit"}]
    m2 = crun.hebdo(date(2026, 12, 14), **kw)
    assert m2["lignes"]["aap"] == 2
    ev = [x for x in m2["journal"]["actualites"] if x["id"].startswith("aap-nouveau:")]
    assert len(ev) == 1 and "Appel inédit" in ev[0]["resume"]
    m3 = crun.hebdo(date(2026, 12, 14), **kw)                          # relance de la même semaine : même événement
    assert [x["id"] for x in m3["journal"]["actualites"] if x["id"].startswith("aap-nouveau:")] == [ev[0]["id"]]
    # semaine suivante identique : l'événement ne reparaît pas
    m4 = crun.hebdo(date(2026, 12, 21), **kw)
    assert not [x for x in m4["journal"]["actualites"] if x["id"].startswith("aap-nouveau:")]


def test_hebdo_aap_en_echec_reprend_la_version_precedente(tmp_path, _runs):
    etat = {"ko": False}

    def idf(r, raw_dir):
        if etat["ko"]:
            raise RuntimeError("HTTP 503")
        return table({"aap_id": "aap_idf:1"})
    base = tmp_path / "data" / "collecte"
    kw = dict(base=base, sources=["aap_idf"], collectors={"aap_idf": idf}, sirene_fetch=lambda s: {"results": []},
              journal_dir=tmp_path / "journal", alert=lambda t, b: None)
    crun.hebdo(date(2026, 12, 7), **kw)
    etat["ko"] = True
    m = crun.hebdo(date(2026, 12, 14), **kw)
    s = m["sources"]["aap_idf"]
    assert s["statut"] == "reprise" and s["reprise_de"] == "2026-S50" and len(lecture.load("aap", "2026-S51", base)) == 1


def test_enregistrement_des_sources():
    from frstrat.config import settings
    for n in ("aap_eu", "aap_idf", "aap_occitanie", "aap_anr_dgpie", "aap_tee"):
        assert crun.TABLE_OF[n] == "aap" and n in crun.ORDRE and n in crun.default_collectors()
        assert settings()["collecte"]["sources"][n]["enabled"] is True and n in A.NOMS and n in tableau.LICENCES
    assert "aap" in lecture.TABLES
    gab = (Path(tableau.GABARIT)).read_text(encoding="utf-8")
    assert "'Appels à projets'" in gab and "aap_eu:" in gab


def test_tableau_tolere_une_version_sans_table_aap(tmp_path):
    assert tableau._aap("2026-S50", tmp_path) == (None, None)
