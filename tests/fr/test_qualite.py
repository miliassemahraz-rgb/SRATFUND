"""Surveillance de la qualité des données (HF-92) : fraîcheur, écarts, colonnes, montants, doublons, santé, transitions."""
from datetime import date

import pandas as pd

from frstrat.collecte import qualite

AUJ = date(2026, 12, 20)
S = qualite.charger_seuils()


def aides(n=100, **kw):
    d = pd.DataFrame({"aide_id": [f"x:{i}" for i in range(n)], "source": "ademe", "annee": 2026,
                      "date_octroi": pd.Timestamp("2026-12-01"), "montant_eur": 1000.0 + pd.Series(range(n)),
                      "siren": [f"{i:09d}" for i in range(n)], "dispositif_source": "A", "dispositif_libelle": pd.NA,
                      "instrument": "s", "objectif": [f"o{i}" for i in range(n)]})
    for k, v in kw.items():
        d[k] = v
    return d


def test_source_saine_est_verte():
    q = qualite.evaluer("ademe", "aides", aides(), {"statut": "ok", "lignes": 100, "colonnes": ["a"]},
                        {"lignes": 98, "colonnes": ["a"]}, AUJ, S)
    assert q["sante"] == "vert" and q["motifs"] == []
    assert q["fraicheur"]["retard_jours"] == 19 and q["fraicheur"]["precision"] == "jour"
    assert q["ecart_lignes"] == round(100 / 98 - 1, 4)


def test_baisse_de_lignes_orange_puis_rouge():
    ms = {"statut": "ok", "lignes": 100}
    assert qualite.evaluer("ademe", "aides", aides(), ms, {"lignes": 130}, AUJ, S)["sante"] == "orange"
    assert qualite.evaluer("ademe", "aides", aides(), ms, {"lignes": 250}, AUJ, S)["sante"] == "rouge"
    q = qualite.evaluer("ademe", "aides", aides(), ms, {"lignes": 30}, AUJ, S)      # hausse de 233 %
    assert q["sante"] == "orange" and "hausse" in q["motifs"][0]


def test_colonnes_ajoutees_et_retirees():
    q = qualite.evaluer("ademe", "aides", aides(), {"statut": "ok", "lignes": 100, "colonnes": ["a", "c"]},
                        {"lignes": 100, "colonnes": ["a", "b"]}, AUJ, S)
    assert q["colonnes_ajoutees"] == ["c"] and q["colonnes_retirees"] == ["b"] and q["sante"] == "orange"


def test_fraicheur_selon_le_type_de_source():
    vieux = aides(date_octroi=pd.Timestamp("2026-03-01"))                     # 294 jours
    assert qualite.evaluer("ademe", "aides", vieux, {"statut": "ok"}, None, AUJ, S)["sante"] == "rouge"
    assert qualite.evaluer("fonds_vert", "aides", vieux, {"statut": "ok"}, None, AUJ, S)["sante"] == "vert"   # annuelle
    assert qualite.evaluer("cordis_h2020", "aides", aides(date_octroi=pd.Timestamp("2021-01-01")),
                           {"statut": "ok"}, None, AUJ, S)["sante"] == "vert"       # source figée : non jugée


def test_fraicheur_a_defaut_de_date_utilise_l_annee():
    d = aides(date_octroi=pd.NaT, annee=2025)
    q = qualite.evaluer("fts_fr", "aides", d, {"statut": "ok"}, None, AUJ, S)
    assert q["fraicheur"]["precision"] == "annee" and q["fraicheur"]["derniere_date"] == "2025-12-31"


def test_montants_nuls_negatifs_doublons_aberrants():
    d = aides(montant_eur=[0.0] * 10 + [5.0] * 90)
    q = qualite.evaluer("ademe", "aides", d, {"statut": "ok", "ecartees": 0}, None, AUJ, S)
    assert q["part_montants_nuls_ou_negatifs"]["n"] == 10 and q["sante"] == "orange"
    q = qualite.evaluer("ademe", "aides", aides(), {"statut": "ok", "ecartees": 40}, None, AUJ, S)   # 40 écartées sur 140
    assert q["sante"] == "rouge"
    dbl = pd.concat([aides(10), aides(10)], ignore_index=True)
    assert qualite.evaluer("ademe", "aides", dbl, {"statut": "ok"}, None, AUJ, S)["doublons"]["n"] == 10
    ab = aides(2000, montant_eur=[2e9] + [5.0] * 1999)
    q = qualite.evaluer("ademe", "aides", ab, {"statut": "ok"}, None, AUJ, S)
    assert q["aberrants"]["n"] == 1 and q["sante"] == "orange"


def test_echec_et_reprise():
    assert qualite.evaluer("ademe", "aides", None, {"statut": "echec", "lignes": 0}, None, AUJ, S)["sante"] == "rouge"
    q = qualite.evaluer("ademe", "aides", aides(), {"statut": "reprise", "reprise_de": "2026-S50"}, None, AUJ, S)
    assert q["sante"] == "orange" and "2026-S50" in q["motifs"][0]


def test_table_vide_ne_plante_pas():
    q = qualite.evaluer("ademe", "aides", aides(0), {"statut": "ok", "lignes": 0}, None, AUJ, S)
    assert q["fraicheur"]["derniere_date"] is None and q["sante"] == "vert"


def test_transitions_et_synthese():
    cour = {"a": {"sante": "orange", "motifs": ["m"]}, "b": {"sante": "vert", "motifs": []}, "c": {"sante": "rouge", "motifs": ["x"]},
            "d": {"sante": "orange", "motifs": ["y"]}}
    prec = {"a": {"sante": "vert"}, "c": {"sante": "orange"}, "d": {"sante": "orange"}}
    t = {x["source"]: x for x in qualite.transitions(cour, prec)}
    assert set(t) == {"a", "c"} and t["a"]["avant"] == "vert" and t["c"]["apres"] == "rouge"
    assert qualite.synthese(cour) == {"vert": 1, "orange": 2, "rouge": 1, "sources_a_surveiller": ["a", "c", "d"]}
    assert qualite.transitions(cour, None)[0]["premier_releve"] is True


def test_aucune_donnee_individuelle():
    q = qualite.evaluer("ademe", "aides", aides(), {"statut": "ok"}, None, AUJ, S)
    assert "siren" not in str(q).lower()
