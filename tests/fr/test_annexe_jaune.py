"""Annexe jaune : schémas variables, SIREN NR/CHORUS, montants en texte, Latin-1, classeur Excel (sans réseau)."""
import io

import pandas as pd

from frstrat.collecte.sources import annexe_jaune as aj
from frstrat.schema import AIDES_COLUMNS

URL, SHA = "https://x.test/aj", "ab" * 32
S1, S2 = "383474814", "552100554"


def csv_recent():
    return ("programme;siren;nic;denomination;montant;objet_2023;convention_2022;categorie_juridique\n"
            f"163;{S1};00012;NOM A NE PAS LIRE;12500.0;Action sportive;;9220\n"
            '216;"NR\nCHORUS";;AUTRE NOM;10000.0;Prévention;;9220\n'
            f"110;{S2};00020;GROS;1000000000.0;Subvention à un seul bénéficiaire;;7210\n"
            f"163;{S1};00012;NOM A NE PAS LIRE;0.0;Montant nul;;9220\n"
            "163;123;;SIREN COURT;50.0;Objet;;9220\n").encode("utf-8-sig")


def test_csv_recent():
    d = aj.parse(csv_recent(), 2023, "csv", URL, SHA)
    assert list(d.columns) == list(AIDES_COLUMNS) and len(d) == 5 and d["source"].eq("annexe_jaune").all()
    assert d["annee"].eq(2023).all() and d["aide_id"].is_unique
    assert d["siren"].tolist()[0] == S1 and d["siren"].isna().sum() == 2        # NR/CHORUS, SIREN court
    assert d["beneficiaire_type"].eq("association").sum() == 4 and d["beneficiaire_type"].isna().sum() == 1     # catégorie 7210 : à Sirene
    assert d["dispositif_libelle"].tolist()[0] == "Programme 163" and d["montant_eur"].max() == 1e9
    assert not any("nom" in c.lower() and c != "nic" for c in d.columns) and "NOM A NE PAS LIRE" not in d.to_string()


def test_csv_ancien_latin1_montant_texte_programme_2016():
    raw = ("Programme;SIREN;NIC;Dénomination;Montant;Objet 2020;Convention 2020;Catégorie juridique\n"
           f"101;{S1};88;APSIS;\xa0\xa0\xa01\xa0190,00;intervention au profit de bénéficiaires;;9220\n").encode("cp1252")
    d = aj.parse(raw, 2020, "csv", URL, SHA)
    assert d["montant_eur"].tolist() == [1190.0] and d["objectif"].iloc[0].startswith("intervention")
    raw16 = (f"programme_2016;siren;nic;denomination;montant;objet;parlementaire;convention_2016;nomenclature_juridique\n"
             f"147;{S1};00011;ASS;12500.0;1411- Pratiques;;;9220\n").encode("utf-8-sig")
    d = aj.parse(raw16, 2016, "csv", URL, SHA)
    assert d["dispositif_libelle"].iloc[0] == "Programme 147" and d["montant_eur"].iloc[0] == 12500.0


def test_classeur_excel_entete_decalee():
    brut = pd.DataFrame([["Crédits attribués au monde associatif en 2021"] + [None] * 5, [None] * 6,
                         ["Programme", "SIREN", "NIC", "Dénomination", "Montant", "Objet 2021"],
                         ["101", S1, "88", "APSIS", "3 850,00", "médiation"], ["101", "NR", None, "X", "10,00", "aide"]])
    buf = io.BytesIO()
    brut.to_excel(buf, header=False, index=False)
    d = aj.parse(buf.getvalue(), 2021, "xlsx", URL, SHA)
    assert d["montant_eur"].tolist() == [3850.0, 10.0] and d["siren"].tolist()[0] == S1 and pd.isna(d["siren"].iloc[1])
