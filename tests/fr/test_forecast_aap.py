"""Prévision des appels à projets (Task 8b) et éditions déduites : tests sur données synthétiques (sans réseau)."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat import aap_deduites
from frstrat.forecast import aap as F
from frstrat.schema import AAP_COLUMNS, validate

# ---------------------------------------------------------------------------------------------------------------
# Fabrique de données


def ed(titre, financeur, annee, mois=None, budget=np.nan, origine="catalogue", source="aap_idf", famille="innovation",
       dispositif=None, n=0):
    o = pd.Timestamp(year=annee, month=mois, day=10) if mois else pd.NaT
    return {"aap_id": f"{source}:{financeur}:{titre}:{annee}:{n}", "titre": f"{titre} {annee}", "financeur": financeur,
            "famille": famille, "dispositif_id": dispositif, "annee": annee, "date_ouverture": o,
            "date_cloture": pd.NaT, "budget_eur": budget, "origine": origine, "source": source,
            "source_url": "u", "source_sha256": "s"}


def table(lignes):
    d = pd.DataFrame(lignes)
    d["annee"] = d["annee"].astype("Int64")
    d["date_ouverture"] = pd.to_datetime(d["date_ouverture"]).astype("datetime64[ns]")
    d["date_cloture"] = pd.to_datetime(d["date_cloture"]).astype("datetime64[ns]")
    d["budget_eur"] = d["budget_eur"].astype("float64")
    return d


def population():
    """40 séries annuelles (2014-2025), 40 séries arrêtées en 2019, 20 séries irrégulières (une année sur deux)."""
    L = []
    for i in range(40):
        L += [ed(f"Annuel {chr(97 + i % 26)}{i}", "Région A", y, 3, budget=1e6 * (1 + i % 3)) for y in range(2014, 2026)]
    for i in range(40):
        L += [ed(f"Arrete {chr(97 + i % 26)}{i}", "Région B", y, 9) for y in range(2014, 2020)]
    for i in range(20):
        L += [ed(f"Alterne {chr(97 + i % 26)}{i}", "Région C", y, 6) for y in range(2014, 2026, 2)]
    return table(L)


REGL = {"annees_cible": [2024, 2025, 2026], "horizons": [2027, 2028, 2029]}


# ---------------------------------------------------------------------------------------------------------------
# Normalisation des titres et clés de séries


def test_titre_normalise():
    n = F.titre_normalise
    assert n("Appel à projets « Résilience des Territoires » 2024 — 3e édition") == "resilience des territoires"
    assert n("AAP Résilience des territoires (édition 2025)") == n("Appel à projets Résilience des territoires, vague 2")
    assert n("Fonds Vert - Vague 3 / 2023-2024") == "fonds vert"
    assert n("Prix de l'innovation n°12 : édition 2022") == "prix de l innovation"
    assert n("Aide à l'export, 2ème édition") == "aide a l export"
    assert n(None) == ""


def test_cle_ue_sans_annee():
    assert F.cle_ue("aap_eu:HORIZON-MSCA-2024-PF-01-01") == F.cle_ue("aap_eu:HORIZON-MSCA-2025-PF-01-01")
    assert F.cle_ue("DIGITAL-2025-BESTUSE-TECH-09-MDL") == F.cle_ue("DIGITAL-2023-BESTUSE-TECH-04-MDL")
    assert "2025" not in F.cle_ue("LIFE-2025-CET-BUILDSKILLS")
    assert F.cle_ue("HORIZON-CL5-2025-02-D3-06") != F.cle_ue("HORIZON-CL6-2025-02-D3-06")


def test_serie_cles():
    d = table([ed("Appel à projets Alpha", "Région A", 2022), ed("Alpha - édition 2023", "Région A", 2023),
               ed("Alpha", "Région B", 2023),
               {**ed("x", "Commission européenne", 2024, source="aap_eu"), "aap_id": "aap_eu:HORIZON-MSCA-2024-PF-01-01"},
               {**ed("y", "Commission européenne", 2025, source="aap_eu"), "aap_id": "aap_eu:HORIZON-MSCA-2025-PF-01-01"},
               ed("Fonds", "ADEME", 2025, origine="deduite", source="deduite_ademe", dispositif="ademe_x"),
               ed("Fonds bis", "ADEME", 2024, origine="deduite", source="deduite_ademe", dispositif="ademe_x")])
    s = F.preparer(d)["serie"]
    assert s.iloc[0] == s.iloc[1] != s.iloc[2]             # même financeur, titre normalisé identique ; autre financeur
    assert s.iloc[3] == s.iloc[4]                           # UE : préfixe de topic_id sans l'année
    assert s.iloc[5] == s.iloc[6]                           # déduites : le dispositif


# ---------------------------------------------------------------------------------------------------------------
# Variables datées (as of)


def test_aap_as_of():
    base = population()
    ex = F.exemples(base)
    cible = 2022
    # on détruit/gonfle tout ce qui est >= 2022 : les variables de l'année 2022 ne doivent pas bouger
    alt = base.copy()
    futur = alt["annee"] >= cible
    alt.loc[futur, "annee"] = alt.loc[futur, "annee"] + 7
    alt = pd.concat([alt, base[futur].assign(aap_id=lambda d: d["aap_id"] + "x")], ignore_index=True)
    ex2 = F.exemples(alt)
    cols = F.VARIABLES_NUM
    a = ex[ex["annee"] == cible].set_index("serie")[cols].sort_index()
    b = ex2[ex2["annee"] == cible].set_index("serie")[cols].sort_index()
    pd.testing.assert_frame_equal(a, b.loc[a.index], check_exact=False)
    # et directement : aucune édition >= Y dans les comptes utilisés
    assert F.variables({2020: 1, 2021: 1, 2022: 3, 2023: 1}, 2022) == F.variables({2020: 1, 2021: 1}, 2022)


def test_variables_regularite():
    v = F.variables({2018: 1, 2019: 1, 2021: 2}, 2023)
    assert v["n_editions"] == 4 and v["n_annees"] == 3
    assert v["annees_depuis"] == 2                       # dernière édition en 2021, année cible 2023
    assert v["regularite"] == pytest.approx(3 / 5)        # 3 années avec édition sur 2018-2022
    assert v["ecart_type"] == pytest.approx(np.std([1, 2]))
    assert F.variables({2018: 1}, 2018) is None           # aucune édition strictement antérieure


# ---------------------------------------------------------------------------------------------------------------
# Une seule édition, fenêtre, probabilité contre la référence


def test_single_edition_untested():
    d = pd.concat([population(), table([ed("Unique", "Région D", 2025, 5, budget=2e6)])], ignore_index=True)
    res = F.prevoir_aap(d, reglages=REGL, annee_courante=2026)
    u = res["previsions"]
    u = u[u["financeur"] == "Région D"]
    assert len(u) == 3 and set(u["annee"]) == {2027, 2028, 2029}
    assert not u["teste"].any() and u["p_nouvelle_edition"].isna().all()
    assert u["enveloppe_prevue"].isna().all() and u["fenetre_ouverture"].isna().all()
    assert u["justification"].str.contains("récurrence inconnue").all()
    assert (u["n_editions"] == 1).all()


def test_window_from_history():
    L = [ed("Fenêtre", "Région E", y, m) for y, m in [(2020, 3), (2021, 4), (2022, 3), (2023, 5), (2024, 3), (2025, 4)]]
    d = pd.concat([population(), table(L)], ignore_index=True)
    res = F.prevoir_aap(d, reglages=REGL, annee_courante=2026)["previsions"]
    r = res[(res["financeur"] == "Région E") & (res["annee"] == 2027)].iloc[0]
    assert r["ouverture_mois_median"] == 3.5
    assert r["ouverture_mois_q1"] == 3 and r["ouverture_mois_q3"] == 4
    assert "mars" in r["fenetre_ouverture"] or "avril" in r["fenetre_ouverture"]
    # séries sans dates : fenêtre manquante
    s = res[(res["financeur"] == "Région A")].iloc[0]
    sans = table([ed("Sans date", "Région F", y) for y in range(2021, 2026)])
    res2 = F.prevoir_aap(pd.concat([population(), sans], ignore_index=True), reglages=REGL, annee_courante=2026)["previsions"]
    assert res2[res2["financeur"] == "Région F"]["fenetre_ouverture"].isna().all()
    assert s["fenetre_ouverture"] == "mars"


def test_aap_probability_vs_baseline():
    d = population()
    res = F.prevoir_aap(d, reglages=REGL, annee_courante=2026)
    p = res["previsions"]
    p27 = p[p["annee"] == 2027]
    annuels = p27[p27["financeur"] == "Région A"]["p_nouvelle_edition"]
    arretes = p27[p27["financeur"] == "Région B"]["p_nouvelle_edition"]
    assert annuels.min() >= 0.8
    assert arretes.max() <= 0.2
    assert p27[p27["financeur"] == "Région A"]["teste"].all()
    m = res["modeles"]
    assert {"frequence", "logit"} <= set(m["candidats"])
    assert m["choix"]["retenu"] in ("frequence", "logit")
    assert m["candidats"]["frequence"]["metriques"]["brier"] < 0.2
    # la probabilité est une probabilité ; la propagation l'amortit au fil des années pour une série irrégulière
    assert p["p_nouvelle_edition"].dropna().between(0, 1).all()


def test_propagation_exacte():
    class Jouet:                                   # p = 0,8 si une édition l'année précédente, sinon 0,2
        def proba(self, ex):
            return np.where(ex["annees_depuis"].to_numpy() == 1, 0.8, 0.2)
    cats = {"financeur": ["X"], "famille": list(F.FAMILLES)}
    s = {"a": {"comptes": {2024: 1, 2025: 1}, "base": 2025, "origine": "catalogue", "financeur": "X", "famille": "autre"},
         "b": {"comptes": {2023: 1, 2025: 1, 2027: 1}, "base": 2025, "origine": "catalogue", "financeur": "X",
               "famille": "autre"}}
    r = F.propager(s, Jouet(), cats, [2026, 2027, 2028])
    assert r["a"][2026] == pytest.approx(0.8)
    assert r["a"][2027] == pytest.approx(0.8 * 0.8 + 0.2 * 0.2)
    assert r["a"][2028] == pytest.approx(0.68 * 0.8 + 0.32 * 0.2)
    assert r["b"][2027] == 1.0                      # édition déjà annoncée : probabilité 1
    assert r["b"][2028] == pytest.approx(0.8)       # 2027 est présente pour de bon


def test_enveloppe_et_intervalle():
    d = population()
    p = F.prevoir_aap(d, reglages=REGL, annee_courante=2026)["previsions"]
    a = p[(p["financeur"] == "Région A") & (p["annee"] == 2027)]
    assert a["enveloppe_prevue"].notna().all()
    # budgets constants d'une édition à l'autre : résidus nuls -> intervalle réduit au central
    assert (a["enveloppe_bas"] <= a["enveloppe_prevue"]).all() and (a["enveloppe_haut"] >= a["enveloppe_prevue"]).all()
    # séries sans budget : pas d'enveloppe
    b = p[(p["financeur"] == "Région B")]
    assert b["enveloppe_prevue"].isna().all()


def test_enveloppe_croissance_dispositif():
    L = [ed("Dispo", "ADEME", y, 3, budget=1e6, dispositif="d1") for y in range(2021, 2026)]
    d = pd.concat([population(), table(L)], ignore_index=True)
    fd = pd.DataFrame({"dispositif_id": ["d1"] * 3, "horizon": [2027, 2028, 2029], "croissance": [0.5, 0.2, -1.5],
                       "teste": [True] * 3})
    p = F.prevoir_aap(d, reglages=REGL, annee_courante=2026, forecast_dispositifs=fd)["previsions"]
    x = p[(p["financeur"] == "ADEME")].set_index("annee")
    assert x.loc[2027, "enveloppe_prevue"] == pytest.approx(1.5e6)
    assert x.loc[2028, "enveloppe_prevue"] == pytest.approx(1.2e6)
    assert x.loc[2029, "enveloppe_prevue"] == 0.0           # plancher à zéro


def test_justification_texte():
    p = F.prevoir_aap(population(), reglages=REGL, annee_courante=2026)["previsions"]
    j = p[(p["financeur"] == "Région A") & (p["annee"] == 2027)]["justification"].iloc[0]
    assert "12 éditions annuelles consécutives 2014-2025" in j and "mars" in j
    j = p[(p["financeur"] == "Région B") & (p["annee"] == 2027)]["justification"].iloc[0]
    assert "2019" in j and "aucune édition depuis" in j


def test_selection_brier():
    p = F.prevoir_aap(population(), reglages=REGL, annee_courante=2026)
    ch = p["modeles"]["choix"]
    assert ch["metrique"] == "brier" and "raison" in ch


def test_source_incomplete_2026_exclue_du_test():
    # source sans dates : 2026 incomplète (année en cours) ; source datée jusqu'en décembre : complète
    d = table([ed("A", "X", 2024), ed("B", "Y", 2024, 12)])
    assert F.derniere_annee_complete(d, 2026) == {"aap_idf": 2025}
    d2 = table([ed("A", "X", 2025, 3), ed("A", "X", 2026, 12)])
    assert F.derniere_annee_complete(d2, 2026) == {"aap_idf": 2026}


def test_commande_absente(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        F.main(["--out", str(tmp_path), "--collecte", str(tmp_path / "vide")])
    assert e.value.code != 0
    assert "aap" in capsys.readouterr().err


def test_main_catalogue(tmp_path):
    cat = tmp_path / "cat.parquet"
    population().to_parquet(cat)
    out = F.main(["--out", str(tmp_path), "--catalogue", str(cat), "--sans-deduites"])
    assert out.name == "forecast_aap.parquet" and out.is_file() and (tmp_path / "modeles_aap.json").is_file()
    assert {"p_nouvelle_edition", "fenetre_ouverture", "enveloppe_prevue", "teste", "justification", "n_editions",
            "financeur", "famille", "titre"} <= set(pd.read_parquet(out).columns)


# ---------------------------------------------------------------------------------------------------------------
# Éditions déduites


def aides(lignes):
    d = pd.DataFrame(lignes)
    d["date_octroi"] = pd.to_datetime(d["date_octroi"]).astype("datetime64[ns]")
    d["annee"] = d["annee"].astype("Int64")
    d["montant_eur"] = d["montant_eur"].astype("float64")
    d["aide_id"] = [f"a{i}" for i in range(len(d))]
    d["source_url"], d["source_sha256"] = "http://x", "aa"
    return d


REFS = [{"id": "dispo_a", "nom": "Dispositif A", "famille": "energie", "operateur": "ADEME", "programmes_lfi": [],
         "regles": [], "debut": None, "fin": None},
        {"id": "dispo_b", "nom": "Dispositif B", "famille": "numerique", "operateur": "Bpifrance", "programmes_lfi": [],
         "regles": [], "debut": None, "fin": None}]


def test_vagues_deduites():
    A = aides([
        # dispositif A : deux vagues en 2022 (écart 100 jours), une en 2023 ; 59 jours d'écart = même vague
        {"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": "2022-01-10", "annee": 2022, "montant_eur": 100},
        {"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": "2022-02-15", "annee": 2022, "montant_eur": 50},
        {"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": "2022-04-12", "annee": 2022, "montant_eur": 25},
        {"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": "2022-09-01", "annee": 2022, "montant_eur": 10},
        {"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": "2023-03-05", "annee": 2023, "montant_eur": 40},
        # source sans date d'octroi : une édition par année
        {"source": "fonds_vert", "dispositif_id": "dispo_b", "date_octroi": None, "annee": 2023, "montant_eur": 7},
        {"source": "fonds_vert", "dispositif_id": "dispo_b", "date_octroi": None, "annee": 2023, "montant_eur": 3},
        {"source": "fonds_vert", "dispositif_id": "dispo_b", "date_octroi": None, "annee": 2024, "montant_eur": 5},
        # de minimis et dispositif catch-all : écartés
        {"source": "minimis", "dispositif_id": "dispo_a", "date_octroi": "2026-01-10", "annee": 2026, "montant_eur": 1},
        {"source": "ademe", "dispositif_id": "autre:ademe", "date_octroi": "2022-01-10", "annee": 2022, "montant_eur": 1},
    ])
    out = aap_deduites.vagues(A, REFS)
    validate(out, AAP_COLUMNS, "aap")
    assert out["origine"].eq("deduite").all() and out["aap_id"].is_unique
    a = out[out["dispositif_id"] == "dispo_a"].sort_values("aap_id")
    assert list(a["aap_id"]) == ["deduite:dispo_a:2022:1", "deduite:dispo_a:2022:2", "deduite:dispo_a:2023:1"]
    v1 = a.iloc[0]
    assert v1["date_ouverture"] == pd.Timestamp("2022-01-10") and v1["date_cloture"] == pd.Timestamp("2022-04-12")
    assert v1["budget_eur"] == 175 and v1["annee"] == 2022 and v1["financeur"] == "ADEME" and v1["famille"] == "energie"
    assert a.iloc[1]["date_ouverture"] == pd.Timestamp("2022-09-01")
    b = out[out["dispositif_id"] == "dispo_b"].sort_values("annee")
    assert list(b["annee"]) == [2023, 2024] and b["date_ouverture"].isna().all()
    assert list(b["budget_eur"]) == [10, 5] and list(b["aap_id"]) == ["deduite:dispo_b:2023:1", "deduite:dispo_b:2024:1"]
    assert not out["aap_id"].str.contains("autre").any() and len(out) == 5
    # stable : ordre des lignes sans effet, et nouvelle vague ajoutée plus tard sans changer les identifiants antérieurs
    again = aap_deduites.vagues(A.sample(frac=1, random_state=3), REFS)
    assert set(again["aap_id"]) == set(out["aap_id"])


def test_vagues_continues_coupees_par_annee():
    # un dispositif qui octroie sans interruption sur trois ans : une édition par année civile
    jours = pd.date_range("2021-03-01", "2023-10-01", freq="20D")
    A = aides([{"source": "ademe", "dispositif_id": "dispo_a", "date_octroi": j, "annee": j.year, "montant_eur": 1}
               for j in jours])
    out = aap_deduites.vagues(A, REFS)
    assert sorted(out["annee"]) == [2021, 2022, 2023]


# ---------------------------------------------------------------------------------------------------------------
# Intervalles des probabilités et validité de l'horizon (HF-61)


def test_intervalle_contient_p():
    regl = {**REGL, "intervalle": {"tirages": 12, "graine": 1, "percentiles": [10, 90]}}
    p = F.prevoir_aap(population(), reglages=regl, annee_courante=2026)["previsions"]
    t = p[p["teste"]]
    assert len(t) and t[["p_bas", "p_haut"]].notna().all().all()
    assert (t["p_bas"] <= t["p_nouvelle_edition"] + 1e-12).all() and (t["p_nouvelle_edition"] <= t["p_haut"] + 1e-12).all()
    assert (t["p_bas"] >= 0).all() and (t["p_haut"] <= 1).all()
    assert p[~p["teste"]][["p_bas", "p_haut"]].isna().all().all()
    # graine fixe : deux exécutions identiques
    q = F.prevoir_aap(population(), reglages=regl, annee_courante=2026)["previsions"]
    pd.testing.assert_frame_equal(p[["p_bas", "p_haut"]], q[["p_bas", "p_haut"]])


def test_intervalle_jeffreys_frequence():
    from scipy.stats import beta
    lo, hi = F._jeffreys(6, 12, [10, 90])
    assert lo == pytest.approx(beta.ppf(0.10, 6.5, 6.5)) and hi == pytest.approx(beta.ppf(0.90, 6.5, 6.5))
    assert lo < 0.5 < hi
    lo0, hi0 = F._jeffreys(12, 12, [10, 90])           # série toujours présente : borne haute < 1, borne basse haute
    assert hi0 < 1 and lo0 > 0.8
    # modèle publié = fréquence (pas assez d'exemples pour le logit) : intervalle = Jeffreys sur éditions / années observées
    regl = {**REGL, "min_exemples": 10 ** 6}
    p = F.prevoir_aap(population(), reglages=regl, annee_courante=2026)["previsions"]
    a = p[(p["financeur"] == "Région A") & (p["annee"] == 2027)].iloc[0]
    assert a["modele"] == "frequence"
    lo, hi = F._jeffreys(12, 12, [10, 90])
    assert a["p_bas"] == pytest.approx(lo) or a["p_bas"] <= lo
    assert a["p_haut"] >= a["p_nouvelle_edition"]
    alt = p[(p["financeur"] == "Région C") & (p["annee"] == 2027)].iloc[0]
    assert alt["p_bas"] < alt["p_nouvelle_edition"] < alt["p_haut"]


def test_horizon_valide_aap():
    p = F.prevoir_aap(population(), reglages=REGL, annee_courante=2026)["previsions"]
    assert (p["horizon_teste"] == "1 an").all()
    # source sans date : dernière année complète = 2025, donc seul 2026 serait valide ; les horizons 2027-2029 ne le sont pas
    assert p["horizon_valide"].dtype == bool and not p["horizon_valide"].any()
    # année courante 2027 : dernière année complète 2026, l'horizon 2027 est à 1 an
    p2 = F.prevoir_aap(population(), reglages={**REGL, "annees_cible": [2024, 2025]}, annee_courante=2027)["previsions"]
    assert p2[p2["annee"] == 2027]["horizon_valide"].all() and not p2[p2["annee"] != 2027]["horizon_valide"].any()
