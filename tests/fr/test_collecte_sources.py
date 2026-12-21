"""Collecteurs d'aides et dédoublonnage (sans réseau ; fixtures au vrai format, noms de personnes masqués)."""
import io
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from eustrat.runlog import Run
from frstrat.collecte import dedup
from frstrat.collecte.sources import ademe, cordis_fr, fonds_vert, minimis, tam
from frstrat.schema import AIDES_COLUMNS, SchemaError

FX = Path(__file__).parent / "fixtures"
URL, SHA = "https://exemple.test/fichier", "ab" * 32


def raw(name):
    return (FX / name).read_bytes()


def check_common(df, source, n):
    assert list(df.columns) == list(AIDES_COLUMNS)
    assert len(df) == n and df["source"].eq(source).all()
    assert df["aide_id"].is_unique and df["aide_id"].str.startswith(source + ":").all()
    assert (df["montant_eur"] >= 0).all()          # nul ou négatif : traités par `nettoyage`, pas par le collecteur
    assert df["annee"].between(2021, 2026).all()
    assert df["siren"].dropna().str.fullmatch(r"\d{9}|masque").all()
    assert (df["source_url"] == URL).all() and (df["source_sha256"] == SHA).all()


def test_parse_ademe_fixture():
    df = ademe.parse(raw("ademe.csv"), URL, SHA)
    check_common(df, "ademe", 7)
    assert df["montant_type"].eq("subvention").all()
    assert df["beneficiaire_type"].isna().all()
    assert df["dispositif_source"].notna().sum() == 5
    assert df["siren"].iloc[0] == "809420037"          # 9 premiers chiffres du SIRET
    assert df["annee"].iloc[0] == pd.Timestamp(df["date_octroi"].iloc[0]).year


def test_parse_fonds_vert_fixture():
    frames = [fonds_vert.parse(raw(f"fonds_vert_{y}.csv"), f"https://x/fonds-vert-{y}-export.csv", SHA)
              for y in (2023, 2024, 2025)]
    assert [f["annee"].unique().tolist() for f in frames] == [[2023], [2024], [2025]]
    assert [len(f) for f in frames] == [5, 5, 7]
    all_ = pd.concat(frames, ignore_index=True)
    assert all_["aide_id"].is_unique
    assert (all_["montant_eur"] > 0).all() and all_["siren"].dropna().str.fullmatch(r"\d{9}|masque").all()
    f25 = frames[2]
    assert set(f25["beneficiaire_type"].dropna()) <= {"collectivite", "entreprise", "association", "personne_physique"}
    assert "collectivite" in set(f25["beneficiaire_type"]) and "entreprise" in set(f25["beneficiaire_type"])
    pp = f25[f25["beneficiaire_type"] == "personne_physique"]
    assert len(pp) == 1 and (pp["siren"] == "masque").all()
    assert frames[0]["beneficiaire_type"].isna().all()   # 2023 : pas de forme juridique
    assert frames[0]["siren"].str.fullmatch(r"\d{9}").all()   # pas de masquage sans forme juridique
    with pytest.raises(SchemaError):
        fonds_vert.parse(raw("fonds_vert_2025.csv"), "https://x/fichier.csv", SHA)   # année introuvable
    check_common(fonds_vert.parse(raw("fonds_vert_2025.csv"), URL, SHA, annee=2025), "fonds_vert", 7)


def test_fonds_vert_forme_juridique_types():
    t = fonds_vert.beneficiaire_type
    assert t("Commune et commune nouvelle") == "collectivite" and t("Syndicat mixte fermé") == "collectivite"
    assert t("SAS, société par actions simplifiée") == "entreprise" and t("SA de HLM à directoire") == "entreprise"
    assert t("Association déclarée") == "association"
    assert t("Établissement public local d'enseignement") == "public"
    assert t("Entrepreneur individuel") == "personne_physique"
    assert t("Syndicat patronal") == "autre" and pd.isna(t(None))


def test_parse_minimis_fixture():
    df = minimis.parse(raw("minimis.csv"), URL, SHA)
    check_common(df, "minimis", 7)
    assert (df["montant_type"] == "esb").all() and (df["annee"] == 2026).all()
    assert set(df["dispositif_source"]) == {"Minimis", "Minimis_SIEG"}
    assert df["naf"].iloc[0] == "43.12" and "K" in set(df["naf"])
    assert df["aide_id"].iloc[0] == "minimis:10014"


def test_minimis_drops_missing_amount():
    csv = ("index;regime;identifiant_beneficiaire;montant_esb;instrument_aide;secteur_aide;date_octroi\n"
           "1;Minimis;500000001;;Subvention directe;K;2026-01-01\n"
           "2;Minimis;500000002;100;Subvention directe;K;2026-01-01\n").encode()
    df = minimis.parse(csv, URL, SHA)
    assert len(df) == 1 and df.attrs["dropped"] == 1


def test_parse_cordis_fr_fixture():
    df = cordis_fr.parse(raw("cordis_fr.zip"), URL, SHA)
    check_common(df, "cordis_fr", 4)            # FR + PRC ; la contribution nulle passe (le nettoyage la met en quarantaine)
    assert df.attrs["dropped"] == 1             # contribution absente
    assert (df["montant_type"] == "subvention").all() and (df["beneficiaire_type"] == "entreprise").all()
    assert (df["annee"] == 2022).all() and df["dispositif_source"].str.startswith("HORIZON").all()
    assert "PME" in set(df["categorie"].dropna())
    assert "383474814" in set(df["siren"])


def test_cordis_siren_from_vat():
    assert cordis_fr.siren_from_vat("FR12383474814") == "383474814"
    assert pd.isna(cordis_fr.siren_from_vat("DE286308427")) and pd.isna(cordis_fr.siren_from_vat(None))
    assert pd.isna(cordis_fr.siren_from_vat("FR1238347"))


def test_parse_tam_fixture():
    df = tam.parse(raw("tam.csv"), URL, SHA)
    check_common(df, "tam", 5)
    assert df["montant_eur"].iloc[0] == 1_000_000.0
    assert df["siren"].tolist()[:2] == ["552123456", "552123457"] and pd.isna(df["siren"].iloc[2])
    assert df["montant_type"].tolist() == ["subvention", "pret", "garantie", "subvention", "avance"]
    assert df["categorie"].tolist()[:2] == ["PME", "GE"]


def test_tam_missing_columns_fail():
    with pytest.raises(SchemaError):
        tam.parse(b"a,b\n1,2\n", URL, SHA)


def test_tam_empty_depot_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(tam, "ROOT", tmp_path)
    (tmp_path / "data/fr/depot/tam").mkdir(parents=True)
    run = Run("test")
    df = tam.collect(run, tmp_path / "raw")
    assert len(df) == 0 and list(df.columns) == list(AIDES_COLUMNS)
    assert any("tam" in w for w in run.record["warnings"])
    monkeypatch.setattr(tam, "ROOT", tmp_path / "absent")      # dossier absent : même comportement
    assert len(tam.collect(Run("test"), tmp_path / "raw")) == 0


def test_tam_collect_reads_depot(tmp_path, monkeypatch):
    monkeypatch.setattr(tam, "ROOT", tmp_path)
    d = tmp_path / "data/fr/depot/tam"
    d.mkdir(parents=True)
    (d / "export.csv").write_bytes(raw("tam.csv"))
    df = tam.collect(Run("test"), tmp_path / "raw")
    assert len(df) == 5


def test_stable_ids_distinguish_identical_rows():
    d = ademe.parse(raw("ademe.csv") + raw("ademe.csv").split(b"\n", 1)[1], URL, SHA)
    assert len(d) == 14 and d["aide_id"].is_unique


def aid(i, source, siren, annee, montant):
    return dict(aide_id=f"{source}:{i}", source=source, annee=annee, montant_eur=montant, siren=siren,
                source_url="u", source_sha256="s")


def test_dedup_cross_source():
    df = pd.DataFrame([aid("t", "tam", "123456789", 2024, 1_000_000), aid("a", "ademe", "123456789", 2024, 1_005_000)])
    out = dedup.cross_source(df)
    assert len(out) == 1 and out["source"].iloc[0] == "ademe" and out["doublons"].iloc[0] == "tam:t"


def test_dedup_priority_order_and_multiple_sources():
    df = pd.DataFrame([aid("m", "minimis", "123456789", 2026, 1000), aid("c", "cordis_fr", "123456789", 2026, 1001),
                       aid("f", "fonds_vert", "123456789", 2026, 1002), aid("t", "tam", "123456789", 2026, 999)])
    out = dedup.cross_source(df)
    assert out["aide_id"].tolist() == ["fonds_vert:f"]
    assert set(out["doublons"].iloc[0].split(";")) == {"cordis_fr:c", "tam:t", "minimis:m"}


def test_dedup_keeps_distinct_amounts():
    df = pd.DataFrame([aid("t", "tam", "123456789", 2024, 1_000_000), aid("a", "ademe", "123456789", 2024, 1_200_000)])
    out = dedup.cross_source(df)
    assert len(out) == 2 and out["doublons"].isna().all()


def test_dedup_other_keys_and_same_source():
    df = pd.DataFrame([aid("1", "ademe", "123456789", 2024, 100), aid("2", "tam", "123456789", 2025, 100),
                       aid("3", "tam", "987654321", 2024, 100), aid("4", "ademe", "123456789", 2024, 100),
                       aid("5", "tam", pd.NA, 2024, 100), aid("6", "ademe", pd.NA, 2024, 100),
                       aid("7", "tam", "masque", 2024, 100), aid("8", "ademe", "masque", 2024, 100)])
    out = dedup.cross_source(df)
    assert len(out) == 8                      # autre année, autre SIREN, même source, SIREN NA ou masqué


def _depot(tmp_path, monkeypatch, files):
    monkeypatch.setattr(tam, "ROOT", tmp_path)
    d = tmp_path / "data/fr/depot/tam"
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("*.csv"):
        f.unlink()
    for name, text in files.items():
        (d / name).write_text(text, encoding="utf-8")
    return tam.collect(Run("test"), tmp_path / "raw")


_H = "Reference Number,National ID,Nominal Amount (EUR),Date of granting,Measure Title\n"
_A = "SA.1,552123456,1000,01/01/2024,M\n"
_B = "SA.2,552123457,2000,01/02/2024,M\n"


def test_tam_ids_unique_across_files_and_order_independent(tmp_path, monkeypatch):
    f1 = _depot(tmp_path, monkeypatch, {"a.csv": _H + _A, "b.csv": _H + _A + _B})
    assert len(f1) == 2 and f1["aide_id"].is_unique      # A figure dans les deux exports cumulatifs : comptée une fois
    f2 = _depot(tmp_path, monkeypatch, {"a.csv": _H + _A + _B, "b.csv": _H + _A})
    assert set(f1["aide_id"]) == set(f2["aide_id"])


def test_tam_ids_stable_when_later_export_has_na_ref(tmp_path, monkeypatch):
    before = _depot(tmp_path, monkeypatch, {"a.csv": _H + _A + _B})
    after = _depot(tmp_path, monkeypatch, {"a.csv": _H + _A + _B, "b.csv": _H + ",552123458,500,01/03/2024,M\n"})
    assert len(after) == 3 and set(before["aide_id"]) <= set(after["aide_id"])


def test_dedup_picks_closest_amount():
    df = pd.DataFrame([aid("a", "ademe", "123456789", 2024, 1000), aid("t1", "tam", "123456789", 2024, 990),
                       aid("t2", "tam", "123456789", 2024, 1005)])
    out = dedup.cross_source(df)
    assert out["doublons"].iloc[0] == "tam:t2" and sorted(out["aide_id"]) == ["ademe:a", "tam:t1"]


def test_dedup_zero_amounts_not_merged():
    df = pd.DataFrame([aid("a", "ademe", "123456789", 2024, 0), aid("t", "tam", "123456789", 2024, 0)])
    assert len(dedup.cross_source(df)) == 2


def test_fonds_vert_natural_person_forms():
    for f in ("Artisan", "Exploitant agricole à titre individuel", "Profession libérale", "entrepreneur individuel à responsabilité limitée"):
        assert fonds_vert.beneficiaire_type(f) == "personne_physique"


def test_tam_cumulative_reexports_not_double_counted(tmp_path, monkeypatch):
    df = _depot(tmp_path, monkeypatch, {"2025.csv": _H + _A + _B, "2026.csv": _H + _A + _B + "SA.3,552123458,500,01/03/2024,M\n"})
    assert len(df) == 3 and df["montant_eur"].sum() == 3500
    # deux lignes identiques DANS un même fichier restent deux aides (rang), mais pas répétées entre fichiers
    d2 = _depot(tmp_path, monkeypatch, {"a.csv": _H + _A + _A, "b.csv": _H + _A + _A})
    assert len(d2) == 2 and d2["aide_id"].is_unique


def test_fonds_vert_collect_skips_p113_exports(tmp_path, monkeypatch):
    base = "https://static.exemple.test/"
    meta = {"resources": [{"format": "csv", "url": base + "fonds-vert-p113-2025-export.csv.csv"},
                          {"format": "csv", "url": base + "fonds-vert-2025-export.csv"}]}
    monkeypatch.setattr(fonds_vert, "fetch_json", lambda url: meta)
    seen = []

    class F:
        content, sha256 = raw("fonds_vert_2025.csv"), SHA

    def fake_download(run, name, url, raw_dir, filename, **kw):
        seen.append(url)
        return F
    monkeypatch.setattr(fonds_vert.c, "download", fake_download)
    run = Run("test")
    df = fonds_vert.collect(run, tmp_path)
    assert seen == [base + "fonds-vert-2025-export.csv"] and len(df) > 0
    assert any("P113" in w for w in run.record["warnings"])


def test_user_agent_fr_strat():
    import frstrat.collecte  # noqa: F401  (pose le User-Agent)
    from eustrat import http
    assert http.session().headers["User-Agent"].startswith("fr-strat-collecte/")


# --- SCDL (subventions des collectivités) --------------------------------------------------------------------
def test_scdl_savoie_cp1252_virgule_decimale_exercice():
    from frstrat.collecte.sources import scdl_subventions as scdl
    df = scdl.parse(raw("scdl_savoie.csv"), URL, SHA, "ds1")
    assert len(df) == 7 and df.attrs["dropped"] == 1            # montant vide écarté ; le négatif passe (nettoyage : netté ou signalé)
    assert df["annee"].eq(2021).all()
    assert df["montant_eur"].iloc[0] == 60782.25                 # « 60 782,25 »
    assert df["siren"].iloc[0] == "383482296"                    # 9 premiers chiffres du SIRET
    assert df["dispositif_source"].eq("Département de la Savoie").all()   # cp1252 décodé
    assert pd.Timestamp(df["date_octroi"].iloc[0]) == pd.Timestamp("2021-09-10")   # datesPeriodeVersement
    assert "nomBeneficiaire" not in df.columns and "nombeneficiaire" not in df.columns


def test_scdl_quimper_horodatage_unix_sans_identifiant():
    from frstrat.collecte.sources import scdl_subventions as scdl
    df = scdl.parse(raw("scdl_quimper.csv"), URL, SHA, "ds2")
    assert len(df) == 10 and df["annee"].eq(2025).all()          # 1735689600 = 1er janvier 2025
    assert df["siren"].isna().all() and df["montant_type"].eq("subvention").all()
    assert df["dispositif_source"].eq("QUIMPER BRETAGNE OCCIDENTALE").all()


def test_scdl_assemble_ids_stables_et_doublons_entre_ressources():
    from frstrat.collecte.sources import scdl_subventions as scdl
    a = scdl.parse(raw("scdl_savoie.csv"), URL, SHA, "ds1")
    b = scdl.parse(raw("scdl_savoie.csv"), URL + "2", SHA, "ds1")          # même jeu, cumul republié
    c = scdl.parse(raw("scdl_savoie.csv"), URL, SHA, "ds9")                # autre jeu : lignes distinctes
    out = scdl.assemble([a, b, c])
    assert len(out) == 14 and out.attrs["doublons_entre_ressources"] == 7
    assert out["aide_id"].is_unique and out["aide_id"].str.startswith("scdl_subventions:").all()
    assert scdl.assemble([a, b, c])["aide_id"].tolist() == out["aide_id"].tolist()      # stable
    assert out.attrs["dropped"] == 3
    assert list(out.columns) == list(AIDES_COLUMNS)


def test_scdl_ressource_illisible():
    from frstrat.collecte.sources import scdl_subventions as scdl
    with pytest.raises(SchemaError):
        scdl.parse(b"a;b\n1;2\n", URL, SHA, "x")
    with pytest.raises(SchemaError):
        scdl.parse(b"idBeneficiaire;montant\n1;2\n", URL, SHA, "x")        # aucune colonne de date


def test_scdl_selection_des_ressources():
    from frstrat.collecte.sources import scdl_subventions as scdl
    ds = [{"id": "b", "resources": [{"id": "1", "type": "main", "format": "csv", "url": "https://h/a.csv"},
                                    {"id": "2", "type": "documentation", "format": "csv", "url": "https://h/b.csv"},
                                    {"id": "3", "type": "main", "format": "pdf", "url": "https://h/c.pdf"},
                                    {"id": "4", "type": "main", "format": "", "url": "https://h/d.CSV?x=1"},
                                    {"id": "5", "type": "main", "format": "csv", "url": "https://h/e.csv", "filesize": 10**9}]},
          {"id": "a", "resources": [{"id": "9", "type": "main", "format": "csv", "url": "https://h/z.csv"}]}]
    assert [(d, r["id"]) for d, r in scdl.ressources(ds)] == [("a", "9"), ("b", "1"), ("b", "4")]


def test_scdl_variantes_reelles_utf16_en_tetes_libres_dates_hors_bornes():
    from frstrat.collecte.sources import scdl_subventions as scdl
    csv = ("Nom attributaire*;Identification de l'attributaire*;Date de convention*;Référence de la décision;"
           "Identification du bénéficiaire*;Objet de la convention;Montant total de la subvention*;Nature\n"
           "Ville X;21750001600019;12/03/2021;D1;38348229600035;Aide au commerce;1 500,00;aide en numéraire\n"
           "Ville X;21750001600019;08/03/5019;D2;38348229600035;Date aberrante;900,00;aide en numéraire\n")
    for raw_csv in (csv.encode("utf-8"), b"\xff\xfe" + csv.encode("utf-16-le")):
        df = scdl.parse(raw_csv, URL, SHA, "ds")
        assert len(df) == 1 and df.attrs["dropped"] == 1               # date de l'an 5019 : ligne écartée, pas d'erreur
        assert df["annee"].iloc[0] == 2021 and df["montant_eur"].iloc[0] == 1500.0
        assert df["siren"].iloc[0] == "383482296" and df["dispositif_source"].iloc[0] == "Ville X"


# --- FTS : bénéficiaires français des subventions directes de l'UE ---------------------------------------------
def test_fts_fr_filtres_et_correspondances():
    from frstrat.collecte.sources import fts_fr
    df = fts_fr.assemble([fts_fr.parse(raw("fts_fr.xlsx"), URL, SHA)])
    assert list(df.columns) == list(AIDES_COLUMNS) and df["source"].eq("fts_fr").all()
    assert len(df) == 9 and df.attrs["dropped"] == 0                  # montant négatif conservé, signalé (nettoyage : netté)
    assert df["aide_id"].is_unique and df["aide_id"].str.startswith("fts_fr:").all()
    assert not df["dispositif_source"].str.contains("Horizon", na=False).any()      # Horizon : déjà dans cordis_fr
    assert df["instrument"].eq("Action Grant").all()                  # le contrat informatique et la Belgique sont écartés
    assert df["annee"].eq(2024).all()
    assert {"Erasmus+", "Connecting Europe Facility (CEF) - Transport"} <= set(df["dispositif_source"])
    cef = df[df["dispositif_source"].str.startswith("Connecting")].iloc[0]
    assert cef["siren"] == "439556952"                                 # TVA FR03439556952
    pp = df[df["beneficiaire_type"] == "personne_physique"]
    assert len(pp) == 1 and pp["siren"].iloc[0] == "masque"            # personne physique : masquée dès la source
    assert df["siren"].isna().sum() == 3                               # TVA « - » : pas de SIREN


def test_fts_fr_colonnes_changees():
    from frstrat.collecte.sources import fts_fr
    import io
    b = io.BytesIO()
    pd.DataFrame({"Year": ["2024"], "Autre": ["x"]}).to_excel(b, index=False)
    with pytest.raises(SchemaError):
        fts_fr.parse(b.getvalue(), URL, SHA)


# --- Historique allongé (lot 1, HF-91) : CORDIS Horizon 2020 et FTS 2016-2020 -----------------------------------
def test_cordis_h2020_source_distincte_et_fenetre():
    from frstrat.collecte.sources import cordis_h2020
    df = cordis_h2020.parse(raw("cordis_fr.zip"), URL, SHA, annee_min=2016)
    assert list(df.columns) == list(AIDES_COLUMNS) and len(df) == 4
    assert df["source"].eq("cordis_h2020").all() and df["aide_id"].str.startswith("cordis_h2020:").all()
    assert df["aide_id"].is_unique
    # une signature antérieure à la fenêtre est écartée et comptée, jamais lue comme une aide
    plus_tard = cordis_h2020.parse(raw("cordis_fr.zip"), URL, SHA, annee_min=2023)
    assert len(plus_tard) == 0 and plus_tard.attrs["hors_fenetre"] == 4


def test_cordis_h2020_aucun_nom_ni_coordonnee():
    from frstrat.collecte.sources import cordis_h2020
    df = cordis_h2020.parse(raw("cordis_fr.zip"), URL, SHA, annee_min=2016)
    assert not {"name", "street", "geolocation"} & set(df.columns)


def test_fts_fr_exclut_horizon_2020_deja_dans_cordis_h2020():
    from frstrat.collecte.sources import fts_fr
    assert fts_fr.EXCLUS_PROGRAMMES.search("Horizon 2020") and fts_fr.EXCLUS_PROGRAMMES.search("Horizon Europe")
    assert not fts_fr.EXCLUS_PROGRAMMES.search("Erasmus+")


def test_actualite_qualite_source_passee_a_orange():
    from frstrat.collecte import actualites
    man = {"version": "2026-S51", "date": "2026-12-20", "statut": "complete", "alertes": [],
           "sources": {"ademe": {"statut": "ok", "lignes": 3}},
           "transitions_qualite": [{"source": "ademe", "avant": "vert", "apres": "orange", "motifs": ["hausse de 300 %"],
                                    "premier_releve": False}]}
    items = actualites._sources(man, {}, None)
    q = [x for x in items if x["id"].startswith("sources:qualite:ademe")]
    assert len(q) == 1 and "orange" in q[0]["titre"] and "hausse de 300" in q[0]["resume"]
