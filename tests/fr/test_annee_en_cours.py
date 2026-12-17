"""Signal « année en cours déjà au-dessus de la prévision » (HF-85) : couverture par source et drapeau de dépassement."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import annee_en_cours as aec, dispositifs

PAR = {"seuil_depassement": 1.0, "seuil_depassement_fort": 1.0, "couverture_min": 0.5}
REF = date(2026, 12, 17)


def _aides(lignes):
    """lignes : (source, date_octroi ou None, montant, annee)."""
    return pd.DataFrame([{"source": s, "date_octroi": pd.Timestamp(d) if d else pd.NaT, "montant_eur": m, "annee": a}
                         for s, d, m, a in lignes])


def test_couverture_par_source():
    a = _aides([("ademe", "2026-03-01", 10, 2026), ("ademe", "2026-12-11", 5, 2026), ("ademe", "2025-12-30", 7, 2025),
                ("scdl", "2026-05-26", 1, 2026), ("fonds_vert", None, 9, 2025),
                ("regions", "2026-12-31", 4, 2026)])            # date postérieure à la collecte : ignorée
    c = aec.couverture_sources(a, 2026, REF)
    assert c["ademe"]["derniere_date"] == date(2026, 12, 11)
    assert c["ademe"]["couverture"] == pytest.approx(345 / 365)
    assert c["scdl"]["couverture"] == pytest.approx(146 / 365)
    assert c["regions"]["derniere_date"] is None or c["regions"]["derniere_date"] <= REF
    assert c["fonds_vert"] == {"derniere_date": None, "couverture": None}


def test_signal_depassement_et_niveau():
    s = aec.signal(845.0, 480.0, 483.0, 0.94, PAR)
    assert s["depassement"] and s["niveau"] == "fort"
    assert s["ratio_annee_en_cours"] == pytest.approx(845 / 480) and s["ratio_prevision_suivante"] == pytest.approx(845 / 483)
    # au-dessus de la prévision de l'année en cours mais sous celle de l'année suivante : niveau simple
    s = aec.signal(500.0, 480.0, 600.0, 0.94, PAR)
    assert s["depassement"] and s["niveau"] == "simple"
    # sous la prévision : aucun signal
    s = aec.signal(300.0, 480.0, 483.0, 0.94, PAR)
    assert not s["depassement"] and s["niveau"] is None


def test_signal_exige_couverture_et_donnees():
    assert not aec.signal(845.0, 480.0, 483.0, 0.30, PAR)["depassement"]          # année trop peu couverte
    assert not aec.signal(845.0, 480.0, 483.0, None, PAR)["depassement"]          # source sans date
    assert not aec.signal(0.0, 480.0, 483.0, 0.9, PAR)["depassement"]             # rien de versé
    assert not aec.signal(845.0, float("nan"), 483.0, 0.9, PAR)["depassement"]    # pas de prévision (non testé)
    assert aec.signal(845.0, 480.0, float("nan"), 0.9, PAR)["niveau"] == "simple"


def _panel(partiel, source="ademe"):
    rows = []
    for an, m in {2022: 100.0, 2023: 110.0, 2024: 120.0, 2025: 130.0}.items():
        rows.append({"dispositif_id": "d1", "annee": an, "famille": "f", "source_principale": source, "montant": m,
                     "n_aides": 1, "n_beneficiaires": 1, "complete": True})
    rows.append({"dispositif_id": "d1", "annee": 2026, "famille": "f", "source_principale": source, "montant": partiel,
                 "n_aides": 1, "n_beneficiaires": 1, "complete": False})
    p = pd.DataFrame(rows)
    for s in ("s_tendance", "s_budget", "s_reglementation", "s_contexte", "s_programmation", "s_europe"):
        p[s] = 0.5
    return p


def test_prevoir_porte_le_signal():
    choix = {"retenu": "moyenne_propre", "residus": list(np.linspace(-0.3, 0.3, 20)), "alpha": 0.2}
    cov = {"ademe": {"derniere_date": date(2026, 12, 11), "couverture": 0.945}}
    prev = dispositifs.prevoir(_panel(845.0), choix, "v", couverture=cov)
    r = prev[prev["horizon"] == 2027].iloc[0]
    assert bool(r["depassement_annee_en_cours"]) and r["niveau_depassement"] == "fort"
    assert r["montant_central_annee_en_cours"] > 0 and r["ratio_annee_en_cours"] == pytest.approx(845.0 / r["montant_central_annee_en_cours"])
    assert r["date_derniere_donnee"] == "2026-12-11" and r["couverture_annee_en_cours"] == pytest.approx(0.945)
    # source trop peu couverte : pas de signal, même si le partiel dépasse la prévision
    prev2 = dispositifs.prevoir(_panel(845.0), choix, "v", couverture={"ademe": {"derniere_date": date(2026, 3, 1), "couverture": 0.16}})
    assert not prev2["depassement_annee_en_cours"].any()
    # sans couverture fournie : pas de signal (jamais inventé)
    prev3 = dispositifs.prevoir(_panel(845.0), choix, "v")
    assert not prev3["depassement_annee_en_cours"].any()
    # partiel modeste : pas de signal
    prev4 = dispositifs.prevoir(_panel(50.0), choix, "v", couverture=cov)
    assert not prev4["depassement_annee_en_cours"].any()


def test_synthese():
    prev = pd.DataFrame({"dispositif_id": ["a", "a", "b", "b", "c", "c"], "horizon": [2027, 2028] * 3,
                         "depassement_annee_en_cours": [True, True, True, True, False, False],
                         "niveau_depassement": ["fort", "fort", "simple", "simple", None, None]})
    s = aec.synthese(prev, {"ademe": {"derniere_date": date(2026, 12, 11), "couverture": 0.945},
                            "fonds_vert": {"derniere_date": None, "couverture": None}}, 2026, PAR)
    assert s["n"] == 2 and s["n_forts"] == 1 and s["ids"] == ["a", "b"] and s["annee"] == 2026
    assert s["sources"][0]["source"] == "ademe" and s["sources"][0]["derniere_date"] == "2026-12-11"
    assert s["sources"][1]["derniere_date"] is None
