"""Pertinence entreprises dans la stratégie : retrait des « hors cible », exports, fiches, feuille de route."""
import numpy as np
import pandas as pd
import pytest

from frstrat import mcda, run_strategie, strategie
from frstrat.justification import fiche
from tests.fr import test_strategie as ts


def _pert(statuts: dict) -> pd.DataFrame:
    return pd.DataFrame([{"dispositif_id": k, "statut": v, "part_entreprises": 0.9 if v == "cible" else 0.05,
                          "couverture_type": 0.9 if v != "inconnue" else 0.1, "n_beneficiaires_connus": 12,
                          "types_dominants": "collectivité 90 %", "motif": "m"} for k, v in statuts.items()])


@pytest.fixture(scope="module")
def base():
    rng = np.random.default_rng(7)
    refs = ts._refs()
    fd, fc, acc = ts._fd(refs, rng), ts._fc(rng), ts._acc(refs, rng)
    md, mc, ma = ts._modeles()
    opts = {"dispositif": strategie.options_dispositifs(fd, fc, acc, refs, run_strategie.fiabilite_dispositifs(md)),
            "aap": strategie.options_aap(ts._faap(refs, rng), acc, ma, ts.date(2026, 12, 14))}
    return refs, opts


def test_hors_cible_retires_des_options_et_exportes(base):
    refs, opts = base
    pert = _pert({"d01": "hors cible", "d02": "inconnue", "d03": "cible"})
    serie = pd.DataFrame({"serie": ["FIN|appel 1", "FIN|appel 2"], "statut": ["hors cible", "inconnue"], "motif": ["a", "b"]})
    out, hors = strategie.appliquer_pertinence(opts, pert, serie)
    assert "d01" not in set(out["dispositif"]["option_id"]) and "d02" in set(out["dispositif"]["option_id"])
    assert "FIN|appel 1" not in set(out["aap"]["option_id"]) and "FIN|appel 2" in set(out["aap"]["option_id"])
    assert len(out["dispositif"]) == len(opts["dispositif"]) - 3          # 3 horizons
    assert set(hors["type"]) == {"dispositif", "aap"} and "d01" in set(hors["option_id"])
    d = out["dispositif"].drop_duplicates("option_id").set_index("option_id")
    assert d.loc["d02", "statut_pertinence"] == "inconnue" and d.loc["d03", "part_entreprises"] == 0.9
    # un dispositif absent de la mesure reste classé, statut « inconnue »
    assert d.loc["d05", "statut_pertinence"] == "inconnue" and pd.isna(d.loc["d05", "part_entreprises"])


def test_entree_non_modifiee(base):
    refs, opts = base
    n = len(opts["dispositif"])
    strategie.appliquer_pertinence(opts, _pert({"d01": "hors cible"}), None)
    assert len(opts["dispositif"]) == n and "statut_pertinence" not in opts["dispositif"].columns


def test_classement_sans_hors_cible_et_robustesse():
    pert = _pert({f"d{i:02d}": "hors cible" for i in range(0, 4)})
    rng = np.random.default_rng(7)
    refs = ts._refs()
    fd, fc, acc = ts._fd(refs, rng), ts._fc(rng), ts._acc(refs, rng)
    md, mc, ma = ts._modeles()
    opts = {"dispositif": strategie.options_dispositifs(fd, fc, acc, refs, run_strategie.fiabilite_dispositifs(md))}
    out, hors = strategie.appliquer_pertinence(opts, pert, None)
    cfg = mcda.charger_config()
    cfg["robustesse"] = {**cfg["robustesse"], "tirages": 40}
    w, _ = strategie.poids_ahp(cfg)
    res = strategie.mcda_complet(out, cfg["criteres"], w, [], {}, cfg, None)
    ids = set(res["mcda"]["option_id"])
    assert not ({"d00", "d01", "d02", "d03"} & ids)
    assert set(res["robustesse"]["option_id"]) == ids


def test_feuille_porte_la_part_entreprises_et_l_avertissement():
    pert = _pert({"d00": "cible", "d01": "inconnue"})
    rng = np.random.default_rng(7)
    refs = ts._refs()
    fd, fc, acc = ts._fd(refs, rng), ts._fc(rng), ts._acc(refs, rng)
    md, mc, ma = ts._modeles()
    opts = {"dispositif": strategie.options_dispositifs(fd, fc, acc, refs, run_strategie.fiabilite_dispositifs(md))}
    out, _ = strategie.appliquer_pertinence(opts, pert, None)
    cfg = mcda.charger_config()
    cfg["robustesse"] = {**cfg["robustesse"], "tirages": 40}
    w, _ = strategie.poids_ahp(cfg)
    res = strategie.mcda_complet(out, cfg["criteres"], w, [], {}, cfg, None)
    ment = strategie.mentions(md, mc, ma)
    f = strategie.feuille_de_route(res["mcda"], res["robustesse"], None, False, ment, 2025, {})
    p = f[(f["rubrique"] == "priorite") & (f["annee"] == 2027)]
    assert {"part_entreprises", "statut_pertinence"} <= set(f.columns)
    l0 = p[p["element_id"] == "d00"]
    if len(l0):
        assert "90 % des montants" in l0.iloc[0]["detail"] and l0.iloc[0]["part_entreprises"] == 0.9
    for _, x in p[p["statut_pertinence"] == "inconnue"].iterrows():
        assert "pertinence pour les entreprises non établie" in x["detail"]


def test_phrase_et_fiche_de_justification():
    ligne = {"dispositif_id": "d00", "statut": "cible", "part_entreprises": 0.87, "couverture_type": 0.92,
             "n_beneficiaires_connus": 1813, "types_dominants": "entreprise 87 %, collectivité 7 %", "motif": "m"}
    t = strategie.phrase_pertinence(ligne)
    assert "87 % des montants" in t and "92 %" in t and "1\u202f813 bénéficiaires" in t
    t2 = strategie.phrase_pertinence({**ligne, "statut": "inconnue", "couverture_type": 0.28})
    assert "28 %" in t2 and "non établie" in t2
    assert strategie.phrase_pertinence(None) is None


def test_fiche_dispositif_contient_la_pertinence():
    feuille, just, res, ctx, options = ts._chaine()
    ctx = {**ctx, "pertinence": pd.DataFrame([{"dispositif_id": "d00", "statut": "cible", "part_entreprises": 0.87,
                                              "couverture_type": 0.92, "n_beneficiaires_connus": 50,
                                              "types_dominants": "entreprise 87 %", "motif": "m"}])}
    f = fiche({"type": "dispositif", "id": "d00", "horizon": 2027, "libelle": "x"}, ctx)
    assert f["pertinence"]["statut"] == "cible" and "87 % des montants" in f["pertinence"]["phrase"]
    g = fiche({"type": "dispositif", "id": "d01", "horizon": 2027, "libelle": "x"}, ctx)
    assert g["pertinence"] is None or g["pertinence"]["statut"] == "inconnue"
