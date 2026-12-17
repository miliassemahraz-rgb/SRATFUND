"""Expérience « nowcast » (HF-86) : saisonnalité intra-annuelle, partiel simulé sans fuite, variante et repli."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.forecast import nowcast
from frstrat.panel import SIGNAUX


def _aides(lignes):
    """lignes : (source, dispositif, date ISO ou None, montant[, année]). L'année est celle de la date sauf si donnée."""
    out = []
    for l in lignes:
        s, d, dt, m = l[:4]
        an = l[4] if len(l) > 4 else int(dt[:4])
        out.append({"source": s, "dispositif_id": d, "date_octroi": pd.Timestamp(dt) if dt else pd.NaT,
                    "montant_eur": float(m), "annee": an})
    return nowcast.preparer(pd.DataFrame(out), exclure=[])


def test_coupe_est_la_date_de_reference_moins_le_retard():
    assert nowcast.coupe(date(2026, 12, 17), 90) == (9, 18)
    assert nowcast.coupe(date(2026, 12, 17), 0) == (12, 17)
    assert nowcast.date_coupe(2023, (2, 29)) == date(2023, 2, 28)       # 29 février : année non bissextile


def test_parts_saison_causales_et_poolees():
    a = _aides([("s", "d", "2022-03-01", 40), ("s", "d", "2022-11-01", 60),       # 40 % au 30 juin 2022
                ("s", "d", "2023-05-01", 70), ("s", "d", "2023-12-01", 30),       # 70 % au 30 juin 2023
                ("s", "d", "2024-02-01", 999), ("s", "d", "2024-12-01", 1)])      # 2024 : postérieure à l'origine, ignorée
    p = nowcast.parts_saison(a, 2023, (6, 30), annee_min=2022, min_annees=2)
    assert p["s"] == pytest.approx((40 + 70) / 200)
    assert nowcast.parts_saison(a, 2023, (6, 30), 2022, min_annees=3) == {}        # trop peu d'années : pas de projection
    b = _aides([("sans", "e", None, 10, 2022), ("sans", "e", None, 10, 2023)])      # source sans date : repli propre
    assert nowcast.parts_saison(b, 2023, (6, 30), 2022, 2) == {}


def test_parts_saison_respecte_la_derniere_annee_complete():
    a = _aides([("s", "d", "2022-03-01", 50), ("s", "d", "2022-11-01", 50), ("s", "d", "2023-01-10", 100),
                ("s", "d", "2024-03-01", 1000), ("s", "d", "2024-12-01", 1)])
    p = nowcast.parts_saison(a, 2024, (6, 30), 2022, 2, derniere_complete={"s": 2023})
    assert p["s"] == pytest.approx((50 + 100) / 200)


def test_partiels_simules_a_la_meme_date():
    a = _aides([("s", "d", "2025-03-01", 10), ("s", "d", "2025-10-01", 90), ("s", "e", "2025-01-02", 5),
                ("s", "d", "2024-03-01", 7)])
    pt = nowcast.partiels(a, 2025, (6, 30))
    assert pt["d"] == 10.0 and pt["e"] == 5.0                      # le 1er octobre n'est pas encore connu
    assert nowcast.partiels(a, 2025, (12, 31))["d"] == 100.0
    pt2 = nowcast.partiels(a, 2025, (12, 31), coupes={"s": date(2025, 4, 1)})   # production : jamais au-delà de la source
    assert pt2["d"] == 10.0 and pt2["e"] == 5.0


def test_ecart_nowcast():
    assert nowcast.ecart(50.0, 0.5, 100.0, 0.25) == pytest.approx(0.0)
    assert np.isnan(nowcast.ecart(50.0, 0.1, 100.0, 0.25))        # part attendue trop faible
    assert np.isnan(nowcast.ecart(50.0, None, 100.0, 0.25))       # source sans saisonnalité
    assert np.isnan(nowcast.ecart(50.0, 0.5, float("nan"), 0.25))  # pas de moyenne propre
    assert nowcast.ecart(0.0, 0.5, 100.0, 0.25) == pytest.approx(-np.log1p(100.0))   # rien d'attribué à la date


# ---- variante sur monde synthétique -------------------------------------------------------------------------------

ANNEES = [2022, 2023, 2024, 2025, 2026]
REF = date(2026, 12, 14)


def _monde(n=120, seed=0):
    """Niveaux qui évoluent au hasard ; la moitié du montant annuel est attribuée avant le 30 juin (dates connues) : le
    partiel d'une année renseigne donc exactement sur son total."""
    rng = np.random.default_rng(seed)
    m = np.zeros((n, len(ANNEES)))
    m[:, 0] = rng.uniform(100, 1000, n)
    for k in range(1, len(ANNEES)):
        m[:, k] = m[:, k - 1] * np.exp(rng.normal(0, 0.4, n))
    aides = []
    for i in range(n):
        for k, an in enumerate(ANNEES):
            for mois in (3, 10):
                aides.append({"source": "ademe", "dispositif_id": f"d{i:03d}", "date_octroi": pd.Timestamp(an, mois, 1),
                              "montant_eur": m[i, k] / 2, "annee": an})
    return m, pd.DataFrame(aides)


def _panel(m, as_of):
    rng = np.random.default_rng(1)
    rows = []
    for i in range(len(m)):
        for k, an in enumerate(ANNEES):
            rows.append({"dispositif_id": f"d{i:03d}", "annee": an, "famille": "f", "source_principale": "ademe",
                         "montant": m[i, k], "n_aides": 2, "n_beneficiaires": 1, "complete": an <= as_of.year - 1,
                         **{s: rng.uniform(0, 1) for s in SIGNAUX}})
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def monde_evalue():
    from frstrat.forecast import dispositifs
    m, aides = _monde(n=60)
    res = dispositifs.evaluer(lambda as_of: _panel(m, as_of), [2024, 2025], REF, aides=aides, nowcast_coupe=(6, 30))
    return m, aides, res


def test_variante_nowcast_publiee_si_elle_bat_publie_et_references(monde_evalue):
    m, aides, res = monde_evalue
    ex = res["experience_nowcast"]
    v = res["candidats"][nowcast.VARIANTE]["moyenne_communes"]["mase"]
    pub = res["candidats"]["ridge_contraint_relatif"]["moyenne_communes"]["mase"]
    assert v < 0.7 * pub                                           # le partiel annonce le total : gain net sur ce monde simulé
    assert ex["variante"] == nowcast.VARIANTE and ex["origines"] == res["origines_communes"]
    assert ex["mase_variante"] == pytest.approx(v) and ex["jour_coupe"] == "06-30" and ex["n_origines"] == 1
    assert "retard" in " ".join(ex["notes"]).lower() and "biais" in " ".join(ex["notes"]).lower()
    assert ex["publiee"] and res["choix"]["retenu"] == nowcast.VARIANTE and res["choix"]["modele_remplace"]
    assert ex["mase_variante"] < ex["mase_publie"] and ex["mase_variante"] < ex["mase_reference"]
    assert "nowcast" in res["choix"]["raison"].lower() and len(res["choix"]["residus"]) > 0
    assert ex["sensibilite_retard"] and {"retard_jours", "mase"} <= set(ex["sensibilite_retard"][0])


def test_decision_conserve_le_modele_publie_si_la_variante_ne_gagne_pas(monde_evalue):
    from frstrat.forecast import dispositifs
    _, _, res = monde_evalue
    cands = {n: {"moyenne_communes": dict(c["moyenne_communes"])} for n, c in res["candidats"].items()}
    publie = res["choix"]["modele_remplace"]
    base = {"retenu": publie, "reference": res["choix"]["reference"], "valeur_reference": res["choix"]["valeur_reference"],
            "origines_communes": res["origines_communes"], "raison": "base"}
    # MASE de la variante dégradé au-dessus du modèle publié : conservé, avec la raison
    cands[nowcast.VARIANTE]["moyenne_communes"]["mase"] = cands[publie]["moyenne_communes"]["mase"] * 1.1
    exp = {"n_origines": 1, "jour_coupe": "06-30", "retard_publication_jours": 90}
    ch = dispositifs._decider_nowcast(dict(base), exp, cands, "mase", False)
    assert ch["retenu"] == publie and not exp["publiee"] and "non inférieur" in exp["raison"]
    # meilleure que le publié mais couverture effondrée : conservé
    cands[nowcast.VARIANTE]["moyenne_communes"].update({"mase": 0.1, "couverture": 0.2})
    cands[publie]["moyenne_communes"]["couverture"] = 0.8
    exp = {"n_origines": 1, "jour_coupe": "06-30", "retard_publication_jours": 90}
    ch = dispositifs._decider_nowcast(dict(base), exp, cands, "mase", False)
    assert ch["retenu"] == publie and "couverture" in exp["raison"]
    # exclue au contrôle du plancher : conservé
    cands[nowcast.VARIANTE]["moyenne_communes"]["couverture"] = 0.8
    exp = {"n_origines": 1, "jour_coupe": "06-30", "retard_publication_jours": 90}
    assert dispositifs._decider_nowcast(dict(base), exp, cands, "mase", True)["retenu"] == publie
    # gagnante : publiée
    exp = {"n_origines": 1, "jour_coupe": "06-30", "retard_publication_jours": 90}
    assert dispositifs._decider_nowcast(dict(base), exp, cands, "mase", False)["retenu"] == nowcast.VARIANTE and exp["publiee"]


def test_repli_sans_date_d_attribution_ou_sans_saisonnalite():
    from frstrat.forecast import dispositifs
    m, aides = _monde(n=40)
    par = dispositifs.load_reglages()
    p = _panel(m, REF)
    base = dispositifs._prevoir_ml(nowcast.BASE, par)(p, 2025).set_index("dispositif_id")["central"]
    vide = nowcast.preparer(aides.iloc[0:0], exclure=[])
    v = dispositifs._prevoir_nowcast(par, vide, (6, 30))(p, 2025).set_index("dispositif_id")
    assert not v["nowcast"].any() and (v["central"] - base).abs().max() == 0.0          # repli exact sur le ridge relatif
    sans_date = aides.assign(date_octroi=pd.NaT)
    v2 = dispositifs._prevoir_nowcast(par, nowcast.preparer(sans_date, exclure=[]), (6, 30))(p, 2025)
    assert not v2["nowcast"].any()
    plein = dispositifs._prevoir_nowcast(par, nowcast.preparer(aides, exclure=[]), (6, 30))(p, 2025)
    assert plein["nowcast"].all()


def test_prevoir_variante_niveau_maintenu_apres_l_annee_en_cours(monde_evalue):
    from frstrat.forecast import dispositifs
    m, aides, res = monde_evalue
    prev = dispositifs.prevoir(_panel(m, REF), res["choix"], "v", aides=aides, nowcast_coupe=(6, 30),
                               couverture={"ademe": {"derniere_date": date(2026, 12, 1), "couverture": 0.92}})
    t = prev[prev["dispositif_id"] == "d000"].set_index("horizon")
    assert t["modele"].iloc[0] == nowcast.VARIANTE
    assert t.loc[2027, "montant_central"] == pytest.approx(t.loc[2028, "montant_central"])
    assert t.loc[2027, "montant_central"] == pytest.approx(t.loc[2029, "montant_central"])
    assert t.loc[2027, "montant_central"] == pytest.approx(t.loc[2027, "montant_central_annee_en_cours"])
    assert abs(t.loc[2027, "montant_central"] / m[0, 4] - 1) < 0.25      # la projection suit le total de 2026 (monde simulé)
