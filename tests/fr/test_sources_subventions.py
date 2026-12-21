"""Occitanie, Île-de-France (associations, entreprises), Caisse des Dépôts : sources de subventions par export CSV (sans réseau)."""
from datetime import date

import pandas as pd

from frstrat.collecte import nettoyage
from frstrat.collecte.sources import cdc_subventions, idf_associations, idf_entreprises, occitanie_subventions
from frstrat.schema import AIDES_COLUMNS

URL, SHA = "https://x.test/e", "ab" * 32
S1, S2 = "383474814", "552100554"
TODAY = date(2026, 12, 21)


def csv(txt: str) -> bytes:
    return txt.encode("utf-8-sig")


def test_occitanie():
    raw = csv("nomattribuant;idattribuant;nombeneficiaire;idbeneficiaire;objet;date_de_decision;referencedecision;montant_vote;"
              "mt_vote_pour_le_tiers_sur_l_annee;annee_decision\n"
              f"Région;20005379100014;NOM SECRET;{S1}00012;Valorisation du massif;2025-12-16;25014446;274624.0;1526596.0;2025\n"
              f"Région;20005379100014;NOM SECRET;{S2}00020;Autre objet;2024-03-01;24000001;30000.0;30000.0;2024\n"
              "Région;20005379100014;NOM SECRET;1;Sans SIRET;2024-03-01;24000002;25000.0;25000.0;2024\n")
    d = occitanie_subventions.parse(raw, URL, SHA)
    assert list(d.columns) == list(AIDES_COLUMNS) and len(d) == 3 and d["source"].eq("occitanie_subventions").all()
    assert d["siren"].tolist() == [S1, S2, pd.NA] or d["siren"].isna().sum() == 1
    assert d["region_code"].eq("76").all() and d["annee"].tolist() == [2025, 2024, 2024] and "NOM SECRET" not in d.to_string()
    out, _, b = nettoyage.appliquer(d, "occitanie_subventions", TODAY)
    assert out["nature_montant"].eq("vote").all() and out["seuil_publication_eur"].eq(23000.0).all() and b["lignes_lues"] == 3


def test_cdc_siret_numerique_et_date_mois():
    siren = next(f"{k:09d}" for k in range(10_000_000, 100_000_000) if nettoyage.luhn_ok(f"{k:09d}"))
    siret_perdu = int("0" + siren[1:] + "00012") if siren.startswith("0") else None
    raw = csv("nomattribuant;idattribuant;dateconvention;referencedecision;idbeneficiaire;nombeneficiaire;objet;montant;nature\n"
              f"CDC;18002002600019;2020-04;;{S1}00010;SECRET;Etude;23400.0;Aide en numéraire\n"
              f"CDC;18002002600019;2021-12;;{S2}00020;SECRET;Avance;50000.0;Avance remboursable\n"
              f"CDC;18002002600019;;;{S1}00010;SECRET;Sans date;1000.0;Aide en numéraire\n")
    d = cdc_subventions.parse(raw, URL, SHA)
    assert len(d) == 2 and d.attrs["dropped"] == 1 and d["date_octroi"].tolist() == [pd.Timestamp("2020-04-01"), pd.Timestamp("2021-12-01")]
    assert d["montant_type"].tolist() == ["subvention", "avance"] and d["siren"].tolist() == [S1, S2]
    out, _, _ = nettoyage.appliquer(d, "cdc_subventions", TODAY)
    assert out["nature_montant"].tolist() == ["attribue", "avance_remboursable"] and out["seuil_publication_eur"].eq(23000.0).all()
    assert siret_perdu is None or cdc_subventions.c.siren_from(siret_perdu) == siren


def test_idf_associations_trois_jeux():
    j1 = csv("annee;nom_de_l_association_ou_de_la_fondation_beneficiaire;ndeg_siren;montant_de_la_subvention;montant_du_pret\n"
             f"2016;SECRET;{S1};10000.0;\n2017;SECRET;;5000.0;\n")
    j2 = csv("idattribuant;nomattribuant;annee;codarticle;codnatjurbenefca;liborgabenef;mtsubv;libprestanat\n"
             "23750007900312;Région;2023;;P1;SECRET;166276.31;\n")
    j3 = csv("idattribuant;nomattribuant;anneeexercice;dateconvention;referencedecision;iddossier;idbeneficiaire;nombeneficiaire;objet;montant;dispositifaide\n"
             f"23750007900312;Région;2025;2022-05-20;CP2022-198;EX1;{S2}00023;SECRET;Tiers-lieu;120000.0;Dispositif régional\n")
    fin = idf_associations.c.finish
    a, b, c = fin(idf_associations.parse_2016_2017(j1, URL, SHA)), fin(idf_associations.parse_2019_2023(j2, URL, SHA)), \
        fin(idf_associations.parse_2024(j3, URL, SHA))
    assert a["annee"].tolist() == [2016, 2017] and a["montant_eur"].tolist() == [10000.0, 5000.0] and a["siren"].tolist()[0] == S1
    assert b["siren"].isna().all() and b["montant_eur"].tolist() == [166276.31] and b["annee"].tolist() == [2023]
    assert c["siren"].tolist() == [S2] and c["objectif"].tolist() == ["Tiers-lieu"] and c["dispositif_libelle"].tolist() == ["Dispositif régional"]
    assert all(x["beneficiaire_type"].eq("association").all() and x["date_octroi"].isna().all() for x in (a, b, c))
    tout = pd.concat([a, b, c])
    assert "SECRET" not in tout.to_string()
    out, _, _ = nettoyage.appliquer(idf_associations.c.finish(tout.reset_index(drop=True)), "idf_associations", TODAY)
    assert out["nature_montant"].eq("verse").all()


def test_idf_entreprises_desaffectation_nettee():
    raw = csv("benef_code_siret_etablissement;benef_code_siren_entreprise;benef_type_d_entreprise;libelle_procedure;"
              "dossier_montant_attribue_subvention;dossier_date_deliberation_attribution;annee_d_attribution;dossier_type_de_decision;dossier_id_iris\n"
              f"{S1}00010;{S1};PME;Politique énergie climat;55 000,00 €;2016-05-18;2016;Affectation;EX1\n"
              f"{S1}00010;{S1};PME;Politique énergie climat;-20 000,00;2016-11-16;2016;Désaffectation;EX1\n"
              f"{S2}00020;{S2};Non renseignée;Autre procédure;1 000;2017-01-27;2017;Désaffectation;EX2\n")
    d = idf_entreprises.parse(raw, URL, SHA)
    assert d["montant_eur"].tolist() == [55000.0, -20000.0, -1000.0]          # une désaffectation est toujours négative
    assert d["categorie"].tolist() == ["PME", "PME", pd.NA] or d["categorie"].isna().sum() == 1
    out, _, b = nettoyage.appliquer(d, "idf_entreprises", TODAY)
    assert b["nettees"] == 1 and b["ajustements_negatifs"] == 1 and len(out) == 2
    assert sorted(out["montant_eur"]) == [-1000.0, 35000.0]
