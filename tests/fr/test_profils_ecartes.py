"""Profils écartés avant le classement : sections NAF exclues (config) et profils non actionnables (HF-89, HF-90)."""
import pandas as pd
import pytest

from frstrat import ciblage_profil as cp
from frstrat import strategie

REGLES = {"part_min": {"c": 0.10, "s": 0.05, "r": 0.0, "k": 0.02}, "min_observations": 3, "min_observations_profil": 4,
          "liste_courte": 8, "sections_exclues": [{"section": "O", "justification": "Aucune entreprise cliente observée."}]}


def _aides():
    rows = []
    for i in range(5):
        rows.append(("d1", 2024, 100.0, f"1000000{i:02d}", "PME", "53", "10.11Z"))         # C|PME : 5 entreprises
        rows.append(("d1", 2024, 100.0, f"2000000{i:02d}", "PME", "53", "84.11Z"))         # O|PME : 5 entreprises
        rows.append(("d1", 2024, 100.0, f"3000000{i:02d}", "GE", "11", "41.20A"))          # F|GE : 5 entreprises, mais case trop petite
    rows += [("d1", 2024, 100.0, f"4000000{i:02d}", "ETI", "11", "62.01Z") for i in range(2)]   # J|ETI : 2 < 4
    d = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant_eur", "siren", "categorie", "region_code", "naf"])
    d["aide_id"] = [f"a{i}" for i in range(len(d))]
    return d


def _tables(regles=REGLES):
    a = _aides()
    return cp.agregats(a, ["d1"], range(2021, 2026), plancher=3), cp.observations(a, ["d1"], range(2021, 2026))


def test_sections_exclues_lues_avec_justification():
    s = cp.sections_exclues(REGLES)
    assert s == {"O": "Aucune entreprise cliente observée."}
    assert cp.sections_exclues({}) == {}


def test_reglages_refusent_une_section_sans_justification(tmp_path):
    with pytest.raises(ValueError):
        cp.sections_exclues({"sections_exclues": [{"section": "O", "justification": " "}]})
    with pytest.raises(ValueError):
        cp.sections_exclues({"sections_exclues": [{"section": "OO", "justification": "x"}]})


def test_config_exclut_la_section_o_avec_justification_et_approbation():
    r = cp.charger_reglages()
    s = cp.sections_exclues(r)
    assert set(s) == {"O"}                                  # seule section exclue : les autres sont signalées, pas retirées
    assert "20/12/2026" in r["sections_exclues"][0]["approbation"]
    assert "collectivit" in s["O"] and "%" in s["O"]       # justification factuelle (nature des bénéficiaires, parts)


def test_profils_ecartes_trois_motifs():
    agr, obs = _tables()
    profils = [("C", "PME"), ("O", "PME"), ("J", "ETI"), ("F", "GE"), ("Z", "ETI")]
    e = cp.profils_ecartes(profils, agr, obs, REGLES).set_index("option_id")
    assert "C|PME" not in e.index                           # actionnable : conservé
    assert e.loc["O|PME", "motif_code"] == "section_exclue" and "Aucune entreprise cliente" in e.loc["O|PME", "motif"]
    assert e.loc["J|ETI", "motif_code"] == "observations_insuffisantes" and e.loc["J|ETI", "n_entreprises"] == 2
    assert e.loc["Z|ETI", "motif_code"] == "observations_insuffisantes" and e.loc["Z|ETI", "n_entreprises"] == 0
    assert e.loc["O|PME", "n_entreprises"] == 5 and e.loc["O|PME", "n_dispositifs"] == 1     # chiffres informatifs, motif inchangé
    assert e.loc["J|ETI", "n_dispositifs"] == 0


def test_profil_sans_dispositif_accessible_est_ecarte():
    agr, obs = _tables()
    forts = {**REGLES, "part_min": {**REGLES["part_min"], "k": 0.9}}            # aucune case n'atteint 90 % du dispositif
    e = cp.profils_ecartes([("C", "PME")], agr, obs, forts)
    assert e.iloc[0]["motif_code"] == "aucun_dispositif" and "HF-89" in e.iloc[0]["motif"]


def test_la_section_exclue_prime_sur_les_autres_motifs():
    agr, obs = _tables()
    e = cp.profils_ecartes([("O", "PME")], agr, obs, {**REGLES, "min_observations_profil": 99})
    assert e.iloc[0]["motif_code"] == "section_exclue"


def test_aucun_ecart_donne_un_tableau_vide_aux_bonnes_colonnes():
    agr, obs = _tables()
    e = cp.profils_ecartes([("C", "PME")], agr, obs, {**REGLES, "sections_exclues": []})
    assert e.empty and list(e.columns) == cp.COLONNES_ECARTES


def test_ecarter_profils_retire_avant_classement():
    opt = pd.DataFrame({"type": "profil", "horizon": [2027, 2027, 2028, 2028], "option_id": ["C|PME", "O|PME"] * 2,
                        "libelle": ["C × PME", "O × PME"] * 2, "section_naf": ["C", "O"] * 2, "categorie": "PME", "C3": [1.0, 9.0, 1.0, 9.0]})
    ec = pd.DataFrame({"option_id": ["O|PME"], "section_naf": ["O"], "categorie": ["PME"], "motif_code": ["section_exclue"],
                       "motif": ["x"], "n_entreprises": [5], "n_dispositifs": [0]})
    out, liste = strategie.ecarter_profils({"profil": opt, "dispositif": pd.DataFrame({"option_id": ["d"]})}, ec)
    assert set(out["profil"]["option_id"]) == {"C|PME"} and len(out["dispositif"]) == 1
    assert len(opt) == 4                                                          # entrée non modifiée
    assert list(liste["option_id"]) == ["O|PME"] and liste.iloc[0]["libelle"] == "O × PME" and liste.iloc[0]["type"] == "profil"


def test_ecarter_profils_sans_profils_ou_sans_ecart():
    assert strategie.ecarter_profils({"dispositif": pd.DataFrame()}, pd.DataFrame())[1].empty
    opt = {"profil": pd.DataFrame({"option_id": ["C|PME"], "libelle": ["C × PME"]})}
    out, liste = strategie.ecarter_profils(opt, pd.DataFrame(columns=cp.COLONNES_ECARTES))
    assert len(out["profil"]) == 1 and liste.empty
