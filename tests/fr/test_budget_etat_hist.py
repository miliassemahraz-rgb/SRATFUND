"""Jeux historiques du budget de l'État (HF-103) : lecteur générique décrit par la configuration (sans réseau)."""
import json

import pytest

from frstrat.collecte.sources import budget_etat as be
from frstrat.config import settings
from frstrat.schema import SchemaError

PREAMBULE = ("Gestion;2016;;;;;;;;;;;\nType Budget;Budget général;;;;;;;;;;;\n;;;;;Données;;;;;;;\n"
             "Mission;Programme;Action;Libellé action;Titre;AELF 2015;AEPLF;AEAMT;AELF;CPLF 2015;CPPLF;CPAMT;CPLF\n"
             "Recherche;172;1;Pilotage;2;1 000;1 100;0;1 100;900;1 000;0;1 000\n"
             "Recherche;172;1;;6;500;500;10;510;400;400;10;410\n"
             "Recherche;192;2;Innovation;6;;300;0;300;;250;0;250\n").encode("cp1252")
ENTETE = ("Exercice;loi;typeBudget;ministere;mission;programme;action;sous_action;categorie;titre;AE LFI 2020;CP LFI 2020\n"
          "2020;LFI;BG;10;JA;101;101-01;;31;3;50 000;40 000\n"
          "2020;LFI;CAS;10;JA;741;741-01;;31;3;9 999;9 999\n").encode()
JSON = json.dumps([{"code_programme": "172", "programme": "Recherche", "mission": "Recherche", "type_de_budget": "Budget général",
                    "ae_t2_hors_t2_lfi2019": 7000, "cp_t2_hors_t2_lfi_2019": 6900},
                   {"code_programme": "741", "programme": "CAS", "mission": "X", "type_de_budget": "Compte d'affectation spéciale",
                    "ae_t2_hors_t2_lfi2019": 1, "cp_t2_hors_t2_lfi_2019": 1}]).encode()


def _jeu(id_):
    return next(j for j in settings()["collecte"]["sources"]["budget_etat"]["jeux"] if j["id"] == id_)


def test_csv_avec_preambule_trois_etapes_et_titres_sommes():
    d = be.parse(_jeu("lfi2016"), PREAMBULE).set_index(["annee", "etape", "programme_code", "action"])
    assert d.loc[(2016, "lfi", "172", "172-01"), "cp"] == 1410 and d.loc[(2016, "plf", "172", "172-01"), "ae"] == 1600
    assert d.loc[(2015, "lfi", "172", "172-01"), "cp"] == 1300
    assert (2015, "lfi", "192", "192-02") not in d.index          # LFI 2015 vide : pas une ligne à zéro
    assert d.loc[(2016, "plf", "192", "192-02"), "cp"] == 250
    assert (d["perimetre"] == "credits_programme").all()


def test_csv_en_tete_en_premiere_ligne_filtre_budget_general():
    d = be.parse(_jeu("lfi2020"), ENTETE)
    assert d["programme_code"].tolist() == ["101"] and d["cp"].tolist() == [40000] and d["action"].tolist() == ["101-01"]


def test_json_niveau_programme():
    d = be.parse(_jeu("lfi2019"), JSON)
    assert d["programme_code"].tolist() == ["172"] and d["cp"].tolist() == [6900] and d["action"].isna().all()


def test_colonnes_absentes_refusees():
    with pytest.raises(SchemaError):
        be.parse(_jeu("lfi2017"), "Mission;Programme;Action\nX;1;1\n".encode())


def test_variations_historiques_plf_contre_lfi_precedente():
    from frstrat import budget_etat
    import pandas as pd
    parts = [be.parse(_jeu("lfi2016"), PREAMBULE).assign(jeu="lfi2016")]
    b = pd.concat(parts, ignore_index=True)
    v = budget_etat.variations_programmes(b)
    r = v[(v["programme_code"] == "172") & (v["annee"] == 2016)].iloc[0]
    assert r["var_cp"] == pytest.approx(1400 / 1300 - 1)
