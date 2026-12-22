"""Subventions hors schéma SCDL (HF-98) : découverte sur liste blanche, heuristique de colonnes, licences, motifs d'écart (sans réseau)."""
import pandas as pd
import pytest

from frstrat.collecte.sources import scdl_hors_schema as sh
from frstrat.schema import SchemaError

CFG = {"url": "https://www.data.gouv.fr/api/1/datasets/", "tabular": "https://tabular-api.data.gouv.fr/api/resources/{rid}/",
       "mots_cles": ["subventions", "aides attribuées"], "plafond_jeux": 3, "annee_min": 2016, "page_size": 200, "pages_max": 5,
       "editeurs": [{"id": "ORG1", "nom": "Département A", "type": "departement"}, {"id": "ORG2", "nom": "Ville B", "type": "commune"}],
       "licences_acceptees": {"fr-lo": "Licence Ouverte 1.0", "lov2": "Licence Ouverte 2.0", "odc-odbl": "ODbL"}}


def _ds(i, org="ORG1", lic="lov2", res=1, titre=None):
    return {"id": f"ds{i}", "title": titre or f"Subventions {i}", "license": lic, "organization": {"id": org},
            "resources": [{"id": f"r{i}{k}", "format": "csv", "type": "main", "url": f"https://exemple.test/{i}{k}.csv"} for k in range(res)]}


def test_choix_colonnes_reconnues_et_jamais_les_noms():
    en_tete = ["Nom du bénéficiaire", "SIRET", "Montant voté (€)", "Date de la décision", "Objet de la subvention", "Collectivité attributrice"]
    choix = sh.choisir_colonnes(en_tete)
    assert choix["montant"] == "Montant voté (€)" and choix["siret"] == "SIRET" and choix["date"] == "Date de la décision"
    assert choix["objet"] == "Objet de la subvention" and choix["attribuant"] == "Collectivité attributrice"
    assert "Nom du bénéficiaire" not in choix.values()


def test_colonnes_essentielles_absentes_ecartent_le_jeu_avec_motif():
    with pytest.raises(SchemaError, match="montant"):
        sh.choisir_colonnes(["siret", "date", "objet"])
    with pytest.raises(SchemaError, match="année ou date"):
        sh.choisir_colonnes(["siret", "montant", "objet"])


def test_annee_seule_suffit():
    assert sh.choisir_colonnes(["Exercice", "Montant", "SIRET"])["annee"] == "Exercice"


def test_decouverte_liste_blanche_plafond_exclusions_licences():
    reponses = {"ORG1": [_ds(1), _ds(2, lic="notspecified"), _ds(3)], "ORG2": [_ds(4), _ds(1)]}
    appels = []

    def get(url, params=None):
        appels.append(params)
        return {"data": reponses[params["organization"]] if params["q"] == "subventions" else [], "next_page": None}
    exclus = {"ds3"}
    retenus, ecartes = sh.decouvrir(CFG, get, exclus=exclus)
    ids = [d["id"] for d in retenus]
    assert ids == ["ds1", "ds4"]                                    # ds1 une seule fois ; ds3 déjà collecté ; ds2 licence non précisée
    motifs = {e["jeu"]: e["motif"] for e in ecartes}
    assert "licence" in motifs["ds2"] and "déjà collecté" in motifs["ds3"]
    assert all(p["organization"] in ("ORG1", "ORG2") for p in appels)           # jamais d'éditeur hors liste blanche
    assert len(appels) == 2 * 2                                      # 2 éditeurs x 2 mots-clés


def test_plafond_de_jeux():
    cfg = {**CFG, "plafond_jeux": 2}
    tout = [_ds(i) for i in range(1, 6)]
    retenus, ecartes = sh.decouvrir(cfg, lambda url, params=None: {"data": tout if params["organization"] == "ORG1" and params["q"] == "subventions" else [], "next_page": None}, exclus=set())
    assert len(retenus) == 2 and sum("plafond" in e["motif"] for e in ecartes) == 3


def test_exclusion_par_ressource():
    d = _ds(1)
    retenus, ecartes = sh.decouvrir(CFG, lambda url, params=None: {"data": [d] if params["organization"] == "ORG1" and params["q"] == "subventions" else [], "next_page": None},
                                    exclus=set(), ressources_exclues={"r10"})
    assert not retenus and "déjà collecté" in ecartes[0]["motif"]


def test_parse_normalise_et_ne_garde_pas_les_noms():
    raw = ("SIRET;Montant voté;Date de la décision;Objet;Collectivité attributrice\n"
           "55210055400013;1 500,50;2022-03-04;Soutien;Département A\n"
           "123;800;2022-05-01;Autre;Département A\n"
           ";0;2022-05-01;Zéro;Département A\n").encode()
    d = sh.parse(raw, "https://t/r1", "abc", {"id": "ds1", "nom": "Département A", "licence": "Licence Ouverte 2.0"}, 2016)
    assert list(d["montant_eur"]) [:2] == [1500.5, 800.0] and d["source"].eq(sh.NAME).all()
    assert d["siren"].iloc[0] == "552100554" and d["siren"].iloc[1] is pd.NA or pd.isna(d["siren"].iloc[1])
    assert d["annee"].tolist() == [2022, 2022, 2022] and d["dispositif_source"].iloc[0] == "Département A"
    assert "nom" not in " ".join(d.columns).lower().replace("nom_", "x")


def test_parse_retire_les_annees_hors_fenetre():
    raw = "Montant;Annee\n10;2010\n20;2020\n".encode()
    d = sh.parse(raw, "u", "s", {"id": "ds1", "nom": "X"}, 2016)
    assert d["annee"].tolist() == [2020] and d.attrs["hors_fenetre"] == 1


def test_motif_d_arret_sur_refus_ou_limitation():
    assert sh.est_refus("https://x -> HTTP 403") and sh.est_refus("u -> HTTP 429") and sh.est_refus("u -> HTTP 401")
    assert not sh.est_refus("u -> HTTP 404") and not sh.est_refus("u -> HTTP 500")


def test_repli_sur_noms_longs_et_annee_deduite():
    choix = sh.choisir_colonnes(["Date de la convention de subvention", "Identification du bénéficiaire", "Montant total de la subvention", "Nom du bénéficiaire"])
    assert choix["date"] == "Date de la convention de subvention" and choix["siret"] == "Identification du bénéficiaire"
    choix = sh.choisir_colonnes(["Bénéficiaire", "Nature subventions", "Montant 2013 "], "Subventions versées à des tiers - 2012 - Ville")
    assert choix["annee_fixe"] == "2013" and "annee" not in choix
    assert sh.choisir_colonnes(["Bénéficiaire", "Montant"], "Subventions 2021 Blagnac")["annee_fixe"] == "2021"
    with pytest.raises(SchemaError, match="année ou date"):
        sh.choisir_colonnes(["Bénéficiaire", "Montant"], "Subventions 2020 et 2021")


def test_agregat_sans_beneficiaire_est_ecarte():
    with pytest.raises(SchemaError, match="agrégat sans bénéficiaire"):
        sh.choisir_colonnes(["COLLECTIVITE", "EXERCICE", "MONTANT"])


def test_parse_avec_annee_deduite_du_titre():
    raw = "Montant versé;Code SIRET\n1000;55210055400013\n".encode()
    d = sh.parse(raw, "u", "s", {"id": "ds1", "nom": "X", "titre": "Subventions versées 2019 - Y"}, 2016)
    assert d["annee"].tolist() == [2019] and d["siren"].iloc[0] == "552100554"


def test_annee_lue_dans_un_libelle_et_titre_multi_annees_refuse():
    raw = "Publication;Montant de la subvention;Nom de l'organisme bénéficiaire\nCA 2018;2000;X\nCA 2021;50;Y\n".encode()
    d = sh.parse(raw, "u", "s", {"id": "ds1", "nom": "Ville de Paris", "titre": "Subventions versées à partir de 2018"}, 2016)
    assert sorted(d["annee"].tolist()) == [2018, 2021]
    with pytest.raises(SchemaError, match="année ou date"):
        sh.choisir_colonnes(["Bénéficiaire", "Montant"], "Subventions versées - Annexe à partir de 2018")
