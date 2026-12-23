"""Sirene en masse (HF-94) : lecture partielle d'un Parquet synthétique, personnes physiques, fusion, rafraîchissement mensuel."""
import json
from datetime import date

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import eustrat.runlog as runlog
from frstrat.collecte.sources import sirene_stock as ss
from frstrat.schema import ENTREPRISES_COLUMNS, validate

TODAY = date(2026, 12, 21)
LIGNES = [  # siren, diffusion, tranche, categorie, etat, nature, naf, nomenclature, + colonnes inutiles à ne pas lire
    ("383474814", "O", "12", "GE", "A", "5710", "70.10Z", "NAFRev2"),
    ("552100554", "O", None, "PME", "A", "1000", "01.11Z", "NAFRev2"),         # entrepreneur individuel
    ("732829320", "P", None, None, "A", "5499", "62.01Z", "NAFRev2"),          # diffusion partielle
    ("005450080", "O", "03", "PME", "C", "9220", "94.99Z", "NAFRev2"),         # association, cessée
    ("111111118", "O", None, None, "A", "7210", "84.11Z", "NAFRev2"),          # commune
    ("999999999", "O", None, None, "A", "5499", "9999Z", "NAP"),               # ancienne nomenclature
    ("222222226", "O", None, None, "A", "5499", "10.11Z", "NAFRev2"),          # non demandé
]


@pytest.fixture
def parquet(tmp_path):
    cols = list(zip(*LIGNES))
    noms = ["siren", "statutDiffusionUniteLegale", "trancheEffectifsUniteLegale", "categorieEntreprise", "etatAdministratifUniteLegale",
            "categorieJuridiqueUniteLegale", "activitePrincipaleUniteLegale", "nomenclatureActivitePrincipaleUniteLegale"]
    t = pa.table({**{n: list(c) for n, c in zip(noms, cols)},
                  "denominationUniteLegale": ["NE JAMAIS LIRE"] * len(LIGNES), "prenom1UniteLegale": ["X"] * len(LIGNES)})
    p = tmp_path / "stock.parquet"
    pq.write_table(t, p, row_group_size=3)         # plusieurs groupes de lignes
    return p


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


def test_section_naf():
    assert ss.section_naf("70.10Z") == "M" and ss.section_naf("84.11Z") == "O" and ss.section_naf("01.11Z") == "A"
    assert ss.section_naf("9999Z") is None and ss.section_naf(None) is None


def test_lecture_seulement_siren_demandes_et_colonnes_utiles(parquet):
    d = ss.lire_stock(parquet, {"383474814", "552100554", "005450080", "inconnu"})
    assert sorted(d["siren"]) == ["005450080", "383474814", "552100554"]
    assert "denomination" not in " ".join(d.columns).lower() and "prenom" not in " ".join(d.columns).lower()
    assert d.set_index("siren").at["005450080", "nature_juridique"] == "9220"      # zéro de tête conservé (texte)


def test_personnes_physiques_et_diffusion_partielle_masquees(parquet):
    d = ss.lire_stock(parquet, {l[0] for l in LIGNES})
    e = ss.vers_entreprises(d).set_index("siren")
    assert bool(e.at["552100554", "personne_physique"]) is True            # catégorie juridique 1000
    assert bool(e.at["732829320", "personne_physique"]) is True            # diffusion partielle
    assert bool(e.at["383474814", "personne_physique"]) is False and bool(e.at["111111118", "personne_physique"]) is False
    assert e.at["383474814", "section_naf"] == "M" and e.at["111111118", "section_naf"] == "O"
    assert pd.isna(e.at["999999999", "naf"])                                # NAF d'une ancienne nomenclature : non retenu
    validate(e.reset_index(), ENTREPRISES_COLUMNS, "entreprises")


def test_fusion_garde_region_api_et_stock_fait_foi(parquet):
    api = pd.DataFrame([{"siren": "383474814", "naf": None, "section_naf": None, "tranche_effectif": None, "categorie": None,
                         "region_code": "76", "date_creation": pd.Timestamp("2000-01-01"), "nature_juridique": None,
                         "personne_physique": None},
                        {"siren": "444444446", "naf": "10.11Z", "section_naf": "C", "tranche_effectif": None, "categorie": "PME",
                         "region_code": "11", "date_creation": pd.NaT, "nature_juridique": "5499", "personne_physique": False}])
    api = validate(api, ENTREPRISES_COLUMNS, "entreprises")
    ext = ss.lire_stock(parquet, {"383474814", "552100554"})
    m = ss.fusionner(api, ext).set_index("siren")
    assert m.at["383474814", "region_code"] == "76" and m.at["383474814", "naf"] == "70.10Z" and m.at["383474814", "categorie"] == "GE"
    assert bool(m.at["383474814", "personne_physique"]) is False and bool(m.at["552100554", "personne_physique"]) is True
    assert m.at["444444446", "naf"] == "10.11Z"                             # SIREN absent du stock : inchangé
    assert ss.fusionner(api, None) is api


def test_update_telecharge_une_fois_puis_cache_et_supprime_le_fichier(tmp_path, parquet):
    appels = []

    def dl(url, dest):
        appels.append(url)
        dest.write_bytes(parquet.read_bytes())
        return dest.stat().st_size

    with runlog.run("t") as r:
        e1, m1 = ss.update(r, {"383474814", "552100554"}, tmp_path / "c", TODAY, dl, lambda: "https://x.test/stock.parquet")
        assert len(e1) == 2 and m1["rafraichi"] is True and not (tmp_path / "c" / "stock.parquet.tmp").exists()
        e2, m2 = ss.update(r, {"383474814", "552100554", "005450080"}, tmp_path / "c", date(2027, 1, 5), dl, lambda: "u")
        assert len(appels) == 1 and m2["rafraichi"] is False and len(e2) == 2          # moins de 35 jours : pas de nouveau téléchargement
        e3, m3 = ss.update(r, {"383474814", "552100554", "005450080"}, tmp_path / "c", date(2027, 2, 5), dl, lambda: "u")
        assert len(appels) == 2 and m3["rafraichi"] is True and len(e3) == 3            # plus de 35 jours : rafraîchi
    assert json.loads((tmp_path / "c" / "meta.json").read_text())["lignes"] == 3


def test_update_echec_garde_l_extrait_precedent(tmp_path, parquet):
    def ok(url, dest):
        dest.write_bytes(parquet.read_bytes())
        return 1

    def ko(url, dest):
        raise RuntimeError("HTTP 403")

    with runlog.run("t") as r:
        ss.update(r, {"383474814"}, tmp_path / "c", TODAY, ok, lambda: "u")
        e, m = ss.update(r, {"383474814"}, tmp_path / "c", date(2027, 3, 1), ko, lambda: "u")
    assert m["statut"] == "echec" and "403" in m["erreur"] and len(e) == 1
    assert not list((tmp_path / "c").glob("*.tmp"))


def test_extrait_publie_incomplet_dans_une_session_neuve_le_stock_est_refait(tmp_path, parquet, monkeypatch):
    """Session neuve : l'extrait restauré (publiable) n'a plus les personnes physiques ; au-delà de la tolérance, le stock est refait,
    ce qui rend leur statut au cycle et évite de les envoyer à l'API Sirene."""
    monkeypatch.setattr(ss, "MANQUANTS_TOLERES", 0)
    appels = []

    def dl(url, dest):
        appels.append(url)
        dest.write_bytes(parquet.read_bytes())
        return dest.stat().st_size

    demandes = {"383474814", "552100554", "732829320"}
    with runlog.run("t") as r:
        e1, _ = ss.update(r, demandes, tmp_path / "c", TODAY, dl, lambda: "u")
        assert ss.personnes_physiques(e1) == {"552100554", "732829320"}
        ss.extrait_publiable(e1).to_parquet(tmp_path / "c" / "extrait.parquet", index=False)   # ce que restaure la synchronisation
        e2, m2 = ss.update(r, demandes, tmp_path / "c", date(2026, 12, 28), dl, lambda: "u")
    assert len(appels) == 2 and m2["rafraichi"] is True and ss.personnes_physiques(e2) == {"552100554", "732829320"}
