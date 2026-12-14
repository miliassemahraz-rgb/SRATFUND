"""Sources de contexte C6 (sans réseau ; fixtures réduites de vrais bruts)."""
import json
from pathlib import Path

import pandas as pd
import pytest

from frstrat.collecte import actualites
from frstrat.collecte.sources import eurostat, insee_creations, insee_defaillances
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
