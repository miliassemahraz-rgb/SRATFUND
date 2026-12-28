"""Fonds européens des Régions et i-Nov (HF-107) : données simulées, aucun réseau."""
import json
from datetime import date

import pandas as pd
import pytest

from eustrat import runlog
from eustrat.http import SourceError
from frstrat import dispositifs, panel
from frstrat.collecte import garde_publication as g, identification as ident, masque
from frstrat.collecte.sources import fonds_ue_regions as ue, inov_laureats as inov
from frstrat.config import settings
from frstrat.schema import AIDES_COLUMNS, SchemaError

TODAY = date(2026, 12, 28)
ALPHA, BETA, PERS = "Sté Alpha Énergie SAS", "Commune de Bêta", "Monsieur Jean Exemple"
JEU = {"id": "t", "code": "53", "nom": "Région Bretagne", "montant": "calcule", "taux_unite": "pourcent", "geo_mode": "insee",
       "colonnes": {"beneficiaire": "ben", "operation": "op", "debut": "d1", "fin": "d2", "fonds": "fonds", "cout": "cout", "taux": "taux",
                    "geo": "insee", "etat": "etat", "type_beneficiaire": "type"}}


def ligne(ben=ALPHA, fonds="FEDER", cout=1000, taux="40,00%", etat="Programmé", type_=None, op="projet", d1="2022-03-01", d2="2024-02-28"):
    return {"ben": ben, "op": op, "d1": d1, "d2": d2, "fonds": fonds, "cout": cout, "taux": taux, "insee": 35238.0, "etat": etat,
            "type": type_}


def lire(lignes, jeu=JEU):
    return ue.parse(json.dumps(lignes).encode(), jeu, "https://exemple.test/x", "s")


def test_montant_calcule_et_explicite():
    d = lire([ligne(), ligne(taux="#DIV/0!", op="b")])
    assert d["montant_eur"].tolist() == [400.0] and d.attrs["dropped"] == 1
    assert d.loc[0, "annee"] == 2022 and str(d.loc[0, "date_fin"].date()) == "2024-02-28" and d.loc[0, "region_code"] == "53"
    jeu = {**JEU, "montant": "explicite", "colonnes": {**JEU["colonnes"], "montant_ue": "ue"}}
    d = lire([{**ligne(), "ue": "123,5"}], jeu)
    assert d["montant_eur"].tolist() == [123.5]
    frac = {**JEU, "taux_unite": "fraction"}
    assert lire([ligne(taux=0.5)], frac)["montant_eur"].tolist() == [500.0]


def test_filtrage_par_etat_et_colonnes_requises():
    d = lire([ligne(), ligne(etat="Abandonné", op="b"), ligne(etat="Dossier refusé", op="c"), ligne(etat="Déprogrammé", op="d")])
    assert len(d) == 1 and d.attrs["ecartes_etat"] == 3
    with pytest.raises(SchemaError):
        lire([{"ben": "x"}])


def test_fonds_normalises():
    assert ue.fonds_normalise("Fonds européen de développement régional (Feder)") == "FEDER"
    assert ue.fonds_normalise("Initiative pour l’emploi des jeunes") == "IEJ"
    assert ue.fonds_normalise("Fonds social européen (FSE)") == "FSE" == ue.fonds_normalise("FSE+")
    assert ue.fonds_normalise("FEDER", "REACT EU FEDER") == "REACT-EU" and ue.fonds_normalise("FTJ") == "FTJ"
    assert ue.fonds_normalise("autre chose") is None


def test_normalisation_des_noms():
    assert ident.normaliser("S.A.S. Alpha-Énergie") == ident.normaliser("ALPHA ENERGIE") == "alpha energie"
    assert ident.normaliser("Association Les Amis, SARL") == "les amis"
    assert ident.personne_probable(PERS) and ident.personne_probable("Mme Exemple") and not ident.personne_probable("Mutuelle X")


def resultat(siren="383474814", nom="ALPHA ENERGIE", nj="5710", dep="35"):
    return {"siren": siren, "nom_raison_sociale": nom, "nom_complet": f"{nom} (AE)", "nature_juridique": nj, "siege": {"departement": dep}}


def identifier(tmp_path, resultats, demandes):
    vus = []

    def fetch(nom):
        vus.append(nom)
        return {"results": resultats}
    with runlog.run("test.identification") as r:
        out = ident.identifier(r, demandes, tmp_path, TODAY, fetch=fetch, sleep=lambda s: None)
    return out, vus


def test_identification_unique_exact_cache_personnes_morales(tmp_path):
    out, vus = identifier(tmp_path, [resultat(), resultat("552123457", "ALPHA ENERGIE SERVICES")], [(ALPHA, frozenset({"35"}))])
    assert out == ["383474814"] and len(vus) == 1
    fichiers = list(tmp_path.glob("*.json"))
    assert len(fichiers) == 1 and json.loads(fichiers[0].read_text())["siren"] == "383474814"
    out, vus = identifier(tmp_path, [], [(ALPHA, frozenset())])          # relu dans le cache, sans requête
    assert out == ["383474814"] and vus == []


@pytest.mark.parametrize("resultats", [
    [resultat(), resultat("552123457")],                                 # homonymes
    [resultat(nom="ALPHA ENERGIE SERVICES")],                            # pas de nom identique
    [resultat(nj="1000")],                                               # personne physique
    [resultat(nj=None)],
    [resultat(dep="29")],                                                # autre département
])
def test_identification_refusee(tmp_path, resultats):
    out, _ = identifier(tmp_path, resultats, [(ALPHA, frozenset({"35"}))])
    assert out == [None] and list(tmp_path.glob("*.json")) == []


def test_personne_physique_aucune_requete(tmp_path):
    out, vus = identifier(tmp_path, [resultat()], [(PERS, frozenset())])
    assert out == [None] and vus == []
    d = lire([ligne(ben="Nom Prénom", type_="Personne physique"), ligne(ben=PERS, op="b")])
    with runlog.run("test.identification") as r:
        d = ue.identifier_beneficiaires(r, d, tmp_path, TODAY, 10, fetch_fn=lambda n: pytest.fail("requête interdite"))
    assert d["siren"].isna().all() and d["beneficiaire_type"].tolist() == ["personne_physique"] * 2


def test_erreur_ne_journalise_pas_le_nom(tmp_path):
    def fetch(nom):
        raise SourceError(f"https://exemple.test/search?q={nom} -> HTTP 429")
    with runlog.run("test.identification") as r:
        assert ident.identifier(r, [(ALPHA, frozenset()), (BETA, frozenset())], tmp_path, TODAY, fetch=fetch) == [None, None]
    assert r.record["counts"]["identification_arret"] == "429" and "Alpha" not in json.dumps(r.record, ensure_ascii=False)


def aides(tmp_path):
    d = lire([ligne(), ligne(ben=BETA, op="b"), ligne(ben=PERS, fonds="FSE+", op="c")])
    with runlog.run("test.identification") as r:
        d = ue.identifier_beneficiaires(r, d, tmp_path, TODAY, 10, fetch_fn=lambda n: {"results": [resultat()]})
    return ue.assemble([d])


def test_aucun_nom_dans_la_table_et_masquage(tmp_path):
    d = aides(tmp_path)
    assert list(d.columns) == list(AIDES_COLUMNS) and d["objectif"].isna().all()
    ent = pd.DataFrame([{"siren": "383474814", "naf": None, "categorie": None, "region_code": None, "nature_juridique": "5710",
                         "personne_physique": False}])
    out, _ = masque.apply(d, ent)
    out.to_parquet(tmp_path / "aides.parquet")
    texte = pd.read_parquet(tmp_path / "aides.parquet").astype(str).to_csv()
    for nom in ("Alpha", "Bêta", "Exemple"):
        assert nom not in texte
    assert sorted(out["siren"]) == ["383474814", "masque", "masque"]
    non_verifie, _ = masque.apply(d, ent.iloc[0:0])
    assert set(non_verifie["siren"]) == {"masque"}


def test_dispositif_par_fonds_et_region(tmp_path):
    d = aides(tmp_path)
    x = dispositifs.assign(d, dispositifs.load())
    assert sorted(x["dispositif_id"]) == ["ue:feder:53", "ue:feder:53", "ue:fse:53"]
    refs = {r["id"]: r for r in dispositifs.etendre(dispositifs.load(), x)}
    assert refs["ue:feder:53"]["famille"] == "territoires" and refs["ue:fse:53"]["famille"] == "emploi_formation"
    assert refs["ue:feder:53"]["nom"] == "Fonds européens FEDER - Région Bretagne"


def test_inov_sans_nom_et_dispositif():
    raw = [{"siren": "383474814", "subvention": 500000.0, "montantprojet": 1e6, "datepublication": "2023-01-01", "vague": "Vague 10",
            "thematique": "Santé", "reg_nom": "Bretagne", "dep_nom": "Finistère"},
           {"siren": "383474814", "subvention": None, "montantprojet": 1e6, "datepublication": "2018-01-01", "vague": "Vague 1",
            "thematique": "Santé", "reg_nom": None, "dep_nom": None}]
    d = inov.parse(json.dumps(raw).encode(), "u", "s")
    assert len(d) == 1 and d.attrs["dropped"] == 1 and d.loc[0, "annee"] == 2023 and d.loc[0, "region_code"] == "53"
    assert "entreprise" not in inov.COLONNES
    assert dispositifs.assign(d, dispositifs.load()).loc[0, "dispositif_id"] == "i_nov"


def test_premiere_annee_par_region():
    par = panel.load_reglages()
    assert par["premiere_annee_region"]["fonds_ue_regions"]["28"] == 2021
    assert "fonds_ue_regions" in par["etalement"]["sources"] and par["complete"]["fonds_ue_regions"] == 2024


def test_jeu_odbl_actif_avec_attribution():
    from frstrat.collecte.tableau import LICENCES
    jeux = {j["id"]: j for j in settings()["collecte"]["sources"]["fonds_ue_regions"]["jeux"]}
    pdl = jeux["pays_de_la_loire"]
    assert pdl["actif"] and pdl["licence"] == "ODbL" and pdl["attribution"] == "Région des Pays de la Loire, ODbL"
    assert "Région des Pays de la Loire, ODbL" in LICENCES["fonds_ue_regions"]


def test_siret_de_la_liste_sans_requete(tmp_path):
    jeu = {**JEU, "colonnes": {**JEU["colonnes"], "siret": "siret"}}
    d = lire([{**ligne(), "siret": "38347481400015"}], jeu)
    with runlog.run("test.identification") as r:
        d = ue.identifier_beneficiaires(r, d, tmp_path, TODAY, 10, fetch_fn=lambda n: pytest.fail("requête inutile"))
    assert d["siren"].tolist() == ["383474814"]


def test_cache_des_noms_jamais_publie(tmp_path):
    cache = tmp_path / "cache"
    identifier(cache / ident.DOSSIER, [resultat()], [(ALPHA, frozenset())])
    stage = tmp_path / "stage"
    b = g.preparer(stage if stage.mkdir() is None else stage, cache / "sirene", cache / "sirene_stock")
    assert b["noms_caches"] == [] and not list(stage.rglob(ident.DOSSIER))
    (stage / ident.DOSSIER).mkdir()
    (stage / ident.DOSSIER / "x.json").write_text("{}")
    assert g.main([str(stage), "--cache", str(cache / "sirene"), "--stock", str(cache / "sirene_stock")]) == 1
    script = open("scripts/hebdo_fr.sh", encoding="utf-8").read()
    assert ident.DOSSIER not in script and "data/fr/cache/*" not in script


def test_derniere_annee_par_region():
    par = panel.load_reglages()
    assert par["derniere_annee_region"]["fonds_ue_regions"]["52"] == 2021
    assert par["censure_a_gauche"]["statut"] == "approuve" and par["censure_a_gauche"]["sources"] == ["cordis_h2020"]
