"""Ciblage par profil de client : agrégats observés par dispositif, règle d'accessibilité, tailles visées par un appel."""
import pandas as pd
import pytest

from frstrat import ciblage_profil as cp

REGLES = {"part_min": {"c": 0.10, "s": 0.05, "r": 0.05, "k": 0.02}, "min_observations": 3, "min_observations_profil": 4,
          "liste_courte": 8}


def _aides(rows):
    d = pd.DataFrame(rows, columns=["dispositif_id", "annee", "montant_eur", "siren", "categorie", "region_code", "naf"])
    d["aide_id"] = [f"a{i}" for i in range(len(d))]
    return d


def _sirens(k, debut=100000000):
    return [f"{debut + i}" for i in range(k)]


@pytest.fixture
def aides():
    rows = [("d1", 2024, 100.0, s, "PME", "53", "10.11Z") for s in _sirens(4)]                # C, PME, Bretagne : 400
    rows += [("d1", 2024, 600.0, s, "GE", "11", "62.01Z") for s in _sirens(3, 200000000)]     # J, GE, IDF : 1800
    rows += [("d1", 2024, 50.0, "masque", "PME", "53", "10.11Z")]                              # masqué : montant seul
    rows += [("d1", 2020, 999.0, s, "PME", "53", "10.11Z") for s in _sirens(2, 300000000)]    # hors fenêtre
    rows += [("d1", 2024, 70.0, "400000001", "inconnue", None, None)]                          # dimensions inconnues
    rows += [("d2", 2023, 10.0, "100000000", "PME", None, "10.11Z")]                           # d2 : région inconnue
    rows += [("hors_liste", 2024, 5.0, "100000000", "PME", "53", "10.11Z")]
    return _aides(rows)


def _cle(agr, d, dim, cle):
    x = agr[(agr["dispositif_id"] == d) & (agr["dim"] == dim) & (agr["cle"] == cle)]
    return None if x.empty else (float(x["montant_eur"].iloc[0]), int(x["n_beneficiaires"].iloc[0]))


def test_agregats_par_dimension_fenetre_et_masque(aides):
    agr = cp.agregats(aides, ["d1", "d2"], range(2021, 2026))
    assert set(agr["dispositif_id"]) == {"d1", "d2"}                       # le dispositif non demandé est absent
    assert _cle(agr, "d1", "c", "PME") == (450.0, 4)                       # 400 + 50 masqué ; le masqué n'est pas compté
    assert _cle(agr, "d1", "c", "GE") == (1800.0, 3)
    assert _cle(agr, "d1", "c", "*") == (2250.0, 7)                        # total à catégorie connue : 'inconnue' exclue
    assert _cle(agr, "d1", "s", "C") == (450.0, 4) and _cle(agr, "d1", "s", "J") == (1800.0, 3)
    assert _cle(agr, "d1", "r", "53") == (450.0, 4) and _cle(agr, "d1", "r", "*") == (2250.0, 7)
    assert _cle(agr, "d1", "k", "C|PME") == (450.0, 4) and _cle(agr, "d1", "k", "J|GE") == (1800.0, 3)
    assert _cle(agr, "d2", "r", "53") is None and _cle(agr, "d2", "r", "*") is None      # région inconnue : pas de ligne
    assert _cle(agr, "d2", "c", "PME") == (10.0, 1)


def test_observations_entreprises_distinctes_tous_dispositifs(aides):
    obs = cp.observations(aides, ["d1", "d2"], range(2021, 2026)).set_index(["dim", "cle"])["n_entreprises"]
    assert obs[("c", "PME")] == 4                     # 100000000 compté une fois même vu dans d1 et d2
    assert obs[("k", "C|PME")] == 4 and obs[("r", "53")] == 4 and obs[("c", "*")] == 7


def test_planchers_de_publication():
    # une case de moins de `min_observations` bénéficiaires n'est jamais publiée (confidentialité et solidité)
    d = _aides([("d", 2024, 10.0, s, "PME", "53", "10.11Z") for s in _sirens(2)]
               + [("d", 2024, 10.0, s, "ETI", "53", "10.11Z") for s in _sirens(5, 200000000)])
    agr = cp.agregats(d, ["d"], range(2021, 2026), plancher=3)
    assert _cle(agr, "d", "c", "PME") is None and _cle(agr, "d", "c", "ETI") == (50.0, 5)
    assert _cle(agr, "d", "c", "*") == (70.0, 7)      # le total garde tout


def test_evaluer_profil_complet(aides):
    agr = cp.agregats(aides, ["d1", "d2"], range(2021, 2026))
    obs = cp.observations(aides, ["d1", "d2"], range(2021, 2026))
    r = cp.evaluer(agr, obs, {"section_naf": "C", "categorie": "PME", "region_code": "*"}, REGLES)
    assert r["suffisant"] is True and r["n_profil"] == 4
    ids = [x["id"] for x in r["dispositifs"]]
    assert ids == ["d1"]                                    # d2 : 1 seul bénéficiaire, sous le seuil de 3
    assert r["dispositifs"][0]["part"] == pytest.approx(450 / 2250) and r["dispositifs"][0]["n"] == 4


def test_evaluer_region_et_independance(aides):
    agr = cp.agregats(aides, ["d1", "d2"], range(2021, 2026))
    obs = cp.observations(aides, ["d1", "d2"], range(2021, 2026))
    r = cp.evaluer(agr, obs, {"section_naf": "C", "categorie": "PME", "region_code": "53"}, REGLES)
    # part = part(C|PME) × part(région 53) : indépendance supposée entre région et case secteur × catégorie
    assert r["dispositifs"][0]["part"] == pytest.approx((450 / 2250) * (450 / 2250))
    assert r["suffisant"] is True


def test_evaluer_donnees_insuffisantes(aides):
    agr = cp.agregats(aides, ["d1", "d2"], range(2021, 2026))
    obs = cp.observations(aides, ["d1", "d2"], range(2021, 2026))
    r = cp.evaluer(agr, obs, {"section_naf": "J", "categorie": "GE", "region_code": "*"}, REGLES)   # 3 entreprises < 4
    assert r["suffisant"] is False and r["dispositifs"] == [] and r["n_profil"] == 3


def test_evaluer_dimension_seule_et_seuil_de_part(aides):
    agr = cp.agregats(aides, ["d1", "d2"], range(2021, 2026))
    obs = cp.observations(aides, ["d1", "d2"], range(2021, 2026))
    r = cp.evaluer(agr, obs, {"section_naf": "*", "categorie": "PME", "region_code": "*"}, REGLES)
    assert [x["id"] for x in r["dispositifs"]] == ["d1"] and r["dispositifs"][0]["part"] == pytest.approx(450 / 2250)
    haut = {**REGLES, "part_min": {**REGLES["part_min"], "c": 0.9}}
    assert cp.evaluer(agr, obs, {"section_naf": "*", "categorie": "PME", "region_code": "*"}, haut)["dispositifs"] == []


def test_evaluer_refuse_un_profil_sans_dimension(aides):
    agr = cp.agregats(aides, ["d1"], range(2021, 2026))
    obs = cp.observations(aides, ["d1"], range(2021, 2026))
    with pytest.raises(ValueError):
        cp.evaluer(agr, obs, {"section_naf": "*", "categorie": "*", "region_code": "*"}, REGLES)


def test_tailles_visees():
    assert cp.tailles_visees("Professionnel - TPE < 10,Professionnel - PME < 250") == ["PME"]
    assert cp.tailles_visees("Professionnel - ETI 5000,Professionnel - PME < 250,Professionnel - TPE < 10") == ["PME", "ETI"]
    assert cp.tailles_visees("grandes entreprises, grands groupes") == ["GE"]
    assert cp.tailles_visees("Professionnel - Agriculture et alimentation") == []        # taille non précisée
    assert cp.tailles_visees(None) == [] and cp.tailles_visees("") == []
    assert cp.tailles_visees("Professionnel - ETI < 5000") == ["ETI"]


def test_reglages_proposes_et_coherents():
    r = cp.charger_reglages()
    assert "propos" in r["statut"] and r["min_observations"] >= 3          # jamais sous le plancher approuvé (HF-79)
    assert set(r["part_min"]) == {"c", "s", "r", "k"} and r["liste_courte"] >= 1


def test_ecrire_tables_et_meta(aides, tmp_path):
    meta = cp.ecrire(aides, ["d1", "d2"], range(2021, 2026), tmp_path, REGLES)
    agr, obs = pd.read_parquet(tmp_path / "ciblage_profils.parquet"), pd.read_parquet(tmp_path / "ciblage_observations.parquet")
    assert list(agr.columns) == cp.COLONNES and {"dim", "cle", "n_entreprises"} <= set(obs.columns)
    assert meta["fenetre"] == [2021, 2025] and meta["n_dispositifs"] == 2 and meta["min_observations"] == 3
    # plancher : aucune case (hors total) sous `min_observations` bénéficiaires n'est écrite
    cases = agr[agr["cle"] != "*"]
    assert (cases["n_beneficiaires"] >= 3).all() and not ((agr["dispositif_id"] == "d2") & (agr["cle"] == "PME")).any()


def test_javascript_identique_a_la_reference_python(tmp_path):
    """Le bloc CIBLAGE du gabarit (navigateur) donne les mêmes dispositifs et parts que `evaluer` (Python) sur les vrais résultats."""
    import json
    import shutil
    import subprocess

    from frstrat import tableau_strat as ts
    if shutil.which("node") is None or ts.dossier_courant() is None:
        pytest.skip("node ou résultats absents")
    dossier = ts.dossier_courant()
    agr, obs = pd.read_parquet(dossier / "ciblage_profils.parquet"), pd.read_parquet(dossier / "ciblage_observations.parquet")
    regles = cp.charger_reglages()
    d = ts.donnees()["ciblage"]
    gab = ts.GABARIT.read_text(encoding="utf-8")
    bloc = gab.split("/*CIBLAGE_DEBUT*/")[1].split("/*CIBLAGE_FIN*/")[0]
    profils = [("C", "PME", "*"), ("C", "PME", "53"), ("J", "GE", "*"), ("*", "ETI", "*"), ("*", "*", "11"), ("A", "GE", "*"), ("F", "PME", "76")]
    code = bloc + "\nconst C = " + json.dumps(d) + ";\nconst P = " + json.dumps(profils) + ";\n" + \
        "console.log(JSON.stringify(P.map(p => ciblEvaluer(C, {s: p[0] === '*' ? '' : p[0], k: p[1] === '*' ? '' : p[1], r: p[2] === '*' ? '' : p[2]}))));"
    f = tmp_path / "t.js"
    f.write_text(code, encoding="utf-8")
    sortie = json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)
    for (s, k, r), js in zip(profils, sortie):
        py = cp.evaluer(agr, obs, {"section_naf": s, "categorie": k, "region_code": r}, regles)
        assert js["suffisant"] == py["suffisant"] and js["nProfil"] == py["n_profil"], (s, k, r)
        # montants arrondis au k€ dans la page : les listes de dispositifs doivent coïncider, les parts à 2 % près
        ids_js, ids_py = {x["id"] for x in js["dispositifs"]}, {x["id"] for x in py["dispositifs"]}
        assert len(ids_js ^ ids_py) <= max(1, len(ids_py) // 20), (s, k, r, ids_js ^ ids_py)
        pj, pp = {x["id"]: x["part"] for x in js["dispositifs"]}, {x["id"]: x["part"] for x in py["dispositifs"]}
        for i in ids_js & ids_py:
            assert pj[i] == pytest.approx(pp[i], rel=0.02, abs=1e-4)
