"""Sources de contexte C6 (sans réseau ; fixtures réduites de vrais bruts)."""
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from frstrat.collecte import actualites
from frstrat.collecte.sources import bodacc, cdc_laureats, eurostat, insee_creations, insee_defaillances
from frstrat.schema import CONTEXTE_COLUMNS, SchemaError

FX = Path(__file__).parent / "fixtures"
URL = "https://exemple.test/x"


def test_insee_creations_annees_completes_et_perimetre():
    df = insee_creations.parse((FX / "insee_creations.zip").read_bytes(), URL)
    assert list(df.columns) == list(CONTEXTE_COLUMNS)
    tot = df[df["indicateur_id"] == "insee.creations_entreprises"].set_index("annee")["valeur"]
    assert set(tot.index) == {2024, 2025}                      # 2017 hors période ; 2026 partielle (5 mois) écartée
    assert tot[2025] > tot[2024] > 1e6 * 0.9                    # sommes annuelles du total France (réel : 1,17 M en 2025)
    assert df["unite"].eq(insee_creations.UNITE).all() and (df["source_url"] == URL).all()
    ids = set(df["indicateur_id"])
    assert {"insee.creations_micro", "insee.creations_activite.FZ", "insee.creations_activite.BE"} <= ids
    assert "insee.creations_activite.C" not in ids              # regroupement qui se recouvre : écarté
    fz = df[df["indicateur_id"] == "insee.creations_activite.FZ"]["annee"].tolist()
    assert fz == [2025]                                         # 2024 : un mois manquant, année incomplète écartée
    micro = df[df["indicateur_id"] == "insee.creations_micro"].set_index("annee")["valeur"]
    assert (micro < tot.loc[micro.index]).all()


def test_insee_creations_format_inattendu():
    with pytest.raises(SchemaError):
        insee_creations.parse(b"pas un zip", URL)
    import io, zipfile
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x_data.csv", '"A";"B"\n"1";"2"\n')
    with pytest.raises(SchemaError):
        insee_creations.parse(b.getvalue(), URL)


def test_insee_defaillances_annees_completes():
    df = insee_defaillances.parse((FX / "insee_defaillances.xml").read_bytes(), URL)
    assert list(df.columns) == list(CONTEXTE_COLUMNS)
    assert df["indicateur_id"].eq("insee.defaillances_entreprises").all()
    assert df["annee"].tolist() == [2024, 2025]                  # 2023 : 2 trimestres ; 2026 : 2 trimestres
    assert df["valeur"].tolist() == [17667 + 16401 + 13710 + 18345, 18073 + 17259 + 14507 + 18701]
    assert df["date_publication"].iloc[0] == pd.Timestamp("2026-08-26")
    with pytest.raises(SchemaError):
        insee_defaillances.parse(b"<a/>", URL)


def test_eurostat_electricite_semestriel():
    js = json.loads((FX / "eurostat_nrg_pc_205.json").read_text(encoding="utf-8"))
    df = eurostat.parse(js, "nrg_pc_205", URL)
    assert df["indicateur_id"].eq("eurostat.nrg_pc_205").all()
    assert df["annee"].tolist() == [2024, 2025]                  # 2026 : un seul semestre
    assert df["valeur"].tolist() == [round((0.238 + 0.2142) / 2, 5), round((0.2234 + 0.1946) / 2, 5)]
    assert "kWh" in df["unite"].iloc[0] and "TVA" in df["unite"].iloc[0]


def test_actualites_indicateurs_c6():
    ctx = pd.DataFrame({"indicateur_id": ["insee.creations_entreprises"] * 2 + ["insee.creations_activite.FZ"] * 2,
                        "annee": [2024, 2025] * 2, "valeur": [1000.0, 1100.0] * 2, "unite": "u", "source_url": URL})
    man = {"version": "2026-S51", "date": "2026-12-14", "statut": "complete", "alertes": [], "sources": {}}
    res = actualites.actualites(pd.DataFrame(columns=["source", "annee"]), ctx, pd.DataFrame(), man, {})
    ids = [x["id"] for x in res if x["rubrique"] == "Contexte"]
    assert ids == ["contexte:insee.creations_entreprises:2025"]    # pas d'actualité par secteur
    assert "+10" in res[0]["resume"].replace("\xa0", " ")


def test_bodacc_ouvertures_par_annee():
    df = bodacc.parse((FX / "bodacc_procedures_collectives.json").read_bytes(), URL, date(2026, 12, 14))
    assert list(df.columns) == list(CONTEXTE_COLUMNS) and df["indicateur_id"].eq("bodacc.procedures_collectives").all()
    assert df["annee"].tolist() == list(range(2018, 2027))
    assert df.set_index("annee")["valeur"].loc[[2018, 2021, 2024, 2026]].tolist() == [60178, 36039, 73341, 71793]
    assert df["date_publication"].eq(pd.Timestamp("2026-12-13")).all() and (df["source_url"] == URL).all()
    cours = df[df["annee"] == 2026]["unite"].iloc[0]
    assert "année en cours, incomplète au 13/12/2026" in cours
    assert df[df["annee"] < 2026]["unite"].eq(bodacc.UNITE).all()           # années passées : aucune réserve
    # l'année suivante, 2026 devient une année passée : plus de réserve
    assert bodacc.parse((FX / "bodacc_procedures_collectives.json").read_bytes(), URL,
                        date(2027, 1, 4))["unite"].eq(bodacc.UNITE).all()


def test_bodacc_une_requete_d_agregation_sans_annonce_individuelle():
    p = bodacc.PARAMS
    assert "count(*)" in p["select"] and p["group_by"].startswith("year(dateparution)")
    assert 'familleavis="collective"' in p["where"] and 'typeavis="annonce"' in p["where"]
    assert "Jugement d" in p["where"] and "2018-01-01" in p["where"]          # ouvertures seulement, depuis 2018
    brut = (FX / "bodacc_procedures_collectives.json").read_text(encoding="utf-8")
    assert set(json.loads(brut)["results"][0]) == {"annee", "n", "derniere"}  # que des comptes : ni nom ni annonce


def test_bodacc_format_inattendu_ou_pagine():
    with pytest.raises(SchemaError):
        bodacc.parse(b"<html>", URL, date(2026, 12, 14))
    with pytest.raises(SchemaError):
        bodacc.parse(b'{"total_count": 1, "results": [{"x": 1}]}', URL, date(2026, 12, 14))
    with pytest.raises(SchemaError):                                         # plus de groupes que reçus : pas de pagination
        bodacc.parse(b'{"total_count": 150, "results": [{"annee": 2024, "n": 1, "derniere": "2024-12-31T00:00:00+00:00"}]}',
                     URL, date(2026, 12, 14))
    with pytest.raises(SchemaError):                                         # rien depuis 2018
        bodacc.parse(b'{"total_count": 1, "results": [{"annee": 2010, "n": 1, "derniere": "2010-12-31T00:00:00+00:00"}]}',
                     URL, date(2026, 12, 14))


def test_cdc_plan_relance_cumul_fin_d_annee():
    df = cdc_laureats.parse((FX / "cdc_plan_relance_volets.csv").read_bytes(), URL)
    assert list(df.columns) == list(CONTEXTE_COLUMNS) and df["indicateur_id"].eq("cdc.plan_relance_realise").all()
    assert df["annee"].tolist() == [2020, 2021, 2022, 2023]
    assert df["valeur"].tolist() == [10894.0, 25893.0, 37977.0, 46779.0]       # somme des 9 volets au T4 (M€ cumulés)
    assert df["unite"].eq(cdc_laureats.UNITE).all() and (df["source_url"] == URL).all()
    assert df["valeur"].is_monotonic_increasing                              # cumul : jamais en baisse


def test_cdc_annee_sans_t4_ou_volets_manquants_ecartee():
    csv = ("annee_1;trimestre;volets;montant_meur\n"
           "2021;4;HABITAT;100\n2021;4;TEE;50\n"
           "2022;4;HABITAT;120\n"                      # TEE absent : somme partielle, écartée
           "2023;3;HABITAT;130\n2023;3;TEE;70\n")      # pas de T4 : écartée
    df = cdc_laureats.parse(csv.encode(), URL)
    assert df["annee"].tolist() == [2021] and df["valeur"].tolist() == [150.0]


def test_cdc_format_inattendu():
    with pytest.raises(SchemaError):
        cdc_laureats.parse(b"a;b\n1;2\n", URL)
    with pytest.raises(SchemaError):
        cdc_laureats.parse(b"annee_1;trimestre;volets;montant_meur\n2023;1;HABITAT;5\n", URL)


def test_actualite_annee_incomplete_sans_variation():
    ctx = pd.DataFrame({"indicateur_id": ["bodacc.procedures_collectives"] * 2, "annee": [2025, 2026],
                        "valeur": [76769.0, 71793.0], "source_url": [URL] * 2,
                        "unite": [bodacc.UNITE, bodacc.UNITE + " ; année en cours, incomplète au 13/12/2026"]})
    res = [x for x in actualites.actualites(pd.DataFrame(), ctx, pd.DataFrame(), {"version": "2026-S51", "date": "2026-12-14",
           "statut": "complete", "alertes": [], "sources": {}}, {}) if x["rubrique"] == "Contexte"]
    assert len(res) == 1 and "BODACC" in res[0]["titre"]
    assert not any(c["libelle"] == "Variation" for c in res[0]["chiffres"])  # une année partielle ne se compare pas
    assert "incomplète" in res[0]["detail"]["unite"] and "incomplète" in res[0]["resume"]
