"""Tests H-37 (lissage et groupes, exploratoire) : aucun appel réseau ni modèle."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def test_ses_valeurs_a_la_main():
    from eustrat.forecast.lissage import ses
    lvl, err = ses(np.array([[1.0, 2, 3, 4]]), 0.5)
    assert lvl[0] == pytest.approx(3.125)
    assert (err ** 2).sum() == pytest.approx(6.3125)


def test_holt_valeurs_a_la_main():
    from eustrat.forecast.lissage import holt, holt_forecast
    l, b, err = holt(np.array([[1.0, 2, 3, 4]]), 0.5, 0.5, 0.9)
    assert l[0] == pytest.approx(3.84471875) and b[0] == pytest.approx(0.875828125)
    assert err.shape == (1, 2) and (err ** 2).sum() == pytest.approx(0.14375531640625)
    assert holt_forecast(l, b, 0.9, 1)[0] == pytest.approx(4.6329640625)
    assert holt_forecast(l, b, 0.9, 2)[0] == pytest.approx(5.34238484375)


def test_tune_grille():
    from eustrat.forecast.lissage import tune
    Y = np.array([[0, 1, 2, 3, 4, 5.0], [1, 1.5, 2, 2.5, 3, 3.5]])
    p = tune(Y)
    assert p["holt"] == {"alpha": 0.9, "beta": 0.9, "phi": 0.98} and p["ses"] == {"alpha": 0.9}


def test_tune_egalite_premier_de_la_grille():
    from eustrat.forecast.lissage import tune
    p = tune(np.full((3, 6), 2.0))                     # série constante : toutes les erreurs nulles
    assert p["holt"] == {"alpha": 0.1, "beta": 0.1, "phi": 0.8} and p["ses"] == {"alpha": 0.1}


def test_tune_ignore_les_series_courtes():
    from eustrat.forecast.lissage import eligible, panel_from
    P = panel_from({2021: pd.Series({"A": 1e6, "B": 0.0}), 2022: pd.Series({"A": 2e6}),
                    2023: pd.Series({"A": 3e6, "B": 5e6})}, years=(2021, 2022, 2023))
    assert list(eligible(P, 2023)) == ["A"]            # B : une seule année financée


def _fake_target(monkeypatch, data):
    from eustrat.forecast import models as M
    monkeypatch.setattr(M, "target", lambda y: pd.Series(data.get(y, {}), dtype=float))


def _data(n=12, seed=0):
    rng = np.random.default_rng(seed)
    return {y: {f"P{i:02d}": float(rng.uniform(1, 50)) * 1e6 for i in range(n)} for y in range(2021, 2027)}


def test_fiabilite_plis(monkeypatch):
    from eustrat.forecast import lissage as L
    _fake_target(monkeypatch, _data())
    tab, info = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    assert set(tab.cible) == {2024, 2025, 2026, "moyenne"}
    assert info["plis_omis"] == {2023: "historique de moins de 3 points"}
    assert {"SES", "Holt", "C", "stabilite", "prolongement", "retour_moyenne"} <= set(tab.methode)
    assert set(tab.mesure) == {"Corrélation de rang (croissance)", "Top 20 des hausses", "Tendance exacte"}


def test_fiabilite_sans_fuite(monkeypatch):
    from eustrat.forecast import lissage as L
    d = _data()
    _fake_target(monkeypatch, d)
    a, ia = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    d[2026] = {k: v * 7 for k, v in d[2026].items()}
    _fake_target(monkeypatch, d)
    b, ib = L.fiabilite(L.panel(), lambda o: pd.Series(dtype=float))
    for c in (2024, 2025):
        assert ia["plis"][c]["parametres"] == ib["plis"][c]["parametres"]
        pd.testing.assert_frame_equal(a[a.cible == c].reset_index(drop=True), b[b.cible == c].reset_index(drop=True))


def _P(rows):  # rows: {pid: [y2021..y2026] en M€}
    from eustrat.forecast.lissage import panel_from
    return panel_from({2021 + t: pd.Series({k: v[t] * 1e6 for k, v in rows.items()}) for t in range(6)})


def _fc(pids):
    return pd.DataFrame({"priority_id": pids, "tendance": "stable", "appels_annee_suivante_publies": True})


def test_lissage_annees_a_zero():
    from eustrat.forecast.lissage import lissage_table, tune, eligible
    P = _P({"A": [9, 6, 3, 1, 0, 0], "B": [1, 2, 3, 4, 5, 6], "C": [2, 2, 2, 2, 2, 2], "D": [5, 0, 5, 0, 5, 0]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(list("ABCD")), {}).set_index("priority_id")
    assert t.statut.tolist() == ["non financée en 2026 : position non évaluée", "prévue", "prévue",
                                 "non financée en 2026 : position non évaluée"]
    assert t.annees_financees["A"] == 4
    assert (t[["ses_2027_meur", "holt_2027_meur", "holt_2028_meur"]] >= 0).all().all()
    assert t[["ses_2027_meur", "holt_2027_meur", "holt_2028_meur"]].notna().all().all()
    assert np.isfinite(t.score_ses[["B", "C"]]).all()


def test_priorite_non_financee_2026_hors_quartiles():
    from eustrat.forecast.coverage import POSITION_LABELS
    from eustrat.forecast.lissage import lissage_table, NON_FINANCEE_2026
    P = _P({"Z": [3, 4, 5, 6, 7, 0], "A": [1, 2, 3, 4, 5, 6], "B": [6, 5, 4, 3, 2, 2], "C": [2, 2, 2, 2, 2, 2],
            "D": [1, 3, 2, 4, 3, 5]})
    params = {"ses": {"alpha": 0.5}, "holt": {"alpha": 0.5, "beta": 0.5, "phi": 0.9}}
    t = lissage_table(P, params, _fc([]), {}).set_index("priority_id")
    assert NON_FINANCEE_2026 == "non financée en 2026 : position non évaluée"
    assert t.statut["Z"] == NON_FINANCEE_2026 and t.annees_financees["Z"] == 5
    assert t.loc["Z", ["ses_2027_meur", "holt_2027_meur", "holt_2028_meur"]].notna().all()
    assert np.isnan(t.score_ses["Z"]) and t.position["Z"] == ""
    # quartiles sur A, B, C, D seulement : une priorité par quartile
    assert sorted(t.loc[list("ABCD"), "position"]) == sorted(POSITION_LABELS[k] for k in
                                                              ("baisse", "stable", "hausse", "forte hausse"))


def test_position_selon_ses_et_non_holt():
    from eustrat.forecast import lissage as L
    from eustrat.forecast.coverage import POSITION_LABELS
    P = _P({"A": [1, 2, 3, 4, 5, 6], "B": [6, 5, 4, 3, 2, 3], "C": [2, 2, 2, 2, 2, 2.5], "D": [1, 4, 1, 4, 1, 4],
            "E": [3, 1, 4, 1, 5, 9], "F": [2, 7, 1, 8, 2, 8], "G": [5, 5, 5, 1, 1, 1], "H": [1, 1, 1, 5, 5, 5]})
    params = {"ses": {"alpha": 0.9}, "holt": {"alpha": 0.9, "beta": 0.9, "phi": 0.98}}
    Y = P.to_numpy(dtype=float)
    ls, _ = L.ses(Y, 0.9)
    lh, th, _ = L.holt(Y, 0.9, 0.9, 0.98)
    s_ses = pd.Series(ls - Y[:, -1], index=P.index)
    s_holt = pd.Series(L.holt_forecast(lh, th, 0.98, 1) - Y[:, -1], index=P.index)
    quart = ("baisse", "stable", "hausse", "forte hausse")

    def pos(s):
        r = s.rank(method="first").to_numpy()
        return pd.Series([POSITION_LABELS[quart[i]] for i in np.floor((r - 1) * 4 / len(s)).astype(int)], index=s.index)
    assert not pos(s_ses).equals(pos(s_holt))                  # les deux méthodes divergent bien
    t = L.lissage_table(P, params, _fc([]), {}).set_index("priority_id")
    assert t.position.equals(pos(s_ses)) and np.allclose(t.score_ses, s_ses)
    assert "score_holt" not in t.columns


def test_lissage_historique_court():
    from eustrat.forecast.lissage import lissage_table, tune, eligible, HISTORIQUE_COURT
    P = _P({"A": [1, 2, 3, 4, 5, 6], "B": [0, 0, 0, 0, 1, 2], "Z": [0] * 6, "C": [3, 3, 3, 3, 3, 3],
            "D": [1, 1, 1, 1, 1, 1]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(["A"]), {}).set_index("priority_id")
    assert t.loc[["B", "Z"], "statut"].eq(HISTORIQUE_COURT).all()
    assert t.loc[["B", "Z"], ["holt_2027_meur", "score_ses"]].isna().all().all()
    assert t.loc[["B", "Z"], "position"].fillna("").eq("").all()
    assert t.position_C["B"] == "non classée par C"


def test_positions_egalites():
    from eustrat.forecast.coverage import POSITION_LABELS
    from eustrat.forecast.lissage import lissage_table
    P = _P({f"P{i}": [2, 2, 2, 2, 2, 2] for i in (7, 3, 5, 1, 8, 2, 6, 4)})   # 8 scores égaux
    params = {"ses": {"alpha": 0.5}, "holt": {"alpha": 0.5, "beta": 0.5, "phi": 0.9}}
    t = lissage_table(P, params, _fc([]), {})
    assert t.priority_id.tolist() == [f"P{i}" for i in range(1, 9)]
    assert t.position.tolist() == [POSITION_LABELS[k] for k in ("baisse", "baisse", "stable", "stable",
                                                                "hausse", "hausse", "forte hausse", "forte hausse")]
    assert t.equals(lissage_table(P, params, _fc([]), {}))


def _cp_co():
    cp = pd.DataFrame({"pic": ["1", "1", "2", "3", "4", "5"], "priority_id": ["P1", "P2", "P1", "P2", "P1", "P1"],
                       "signal": ["activité", "activité", "activité", "activité", "appel", "activité"],
                       "eur": [6.0, 4.0, 0.0, 5.0, 9.0, 1.0], "n_projects": [1, 1, 1, 2, 1, 1]})
    co = pd.DataFrame({"pic": ["1", "2", "3", "4", "5"], "country": ["FR", "PL", "DE", "FR", "FR"],
                       "sme": pd.array([True, None, False, True, True], dtype="boolean"),
                       "natural_person": [False, False, False, False, True], "n_projects": [1, 1, 2, 1, 1],
                       "eu_contribution_eur": [12.0, 3.0, 5.0, 9.0, 1.0]})
    return cp, co


def test_features_univers():
    from eustrat.forecast.groupes import company_features
    cp, co = _cp_co()
    F = company_features(cp, co, old={"3"}, bien_placees={"P1"})
    assert sorted(F.index) == ["1", "2", "3"]          # 4 : appel seulement ; 5 : personne physique
    assert F.part_bien_placees.to_dict() == {"1": 0.6, "2": 0.0, "3": 0.0}   # 2 : montant aligné nul → 0
    assert F.pme.to_dict() == {"1": 1, "2": 0, "3": 0} and F.ue13["2"] == 1
    assert F.nouveau.to_dict() == {"1": 1, "2": 1, "3": 0} and F.n_projets["3"] == 2 and F.n_priorites["1"] == 2


def test_kmeans_blocs_et_graine():
    from eustrat.forecast.groupes import kmeans
    rng = np.random.default_rng(1)
    X = np.vstack([rng.normal(c, 0.1, (30, 2)) for c in (0, 5, 10)])
    lab, _ = kmeans(X, 3)
    assert len(set(lab[:30])) == len(set(lab[30:60])) == len(set(lab[60:])) == 1 and len(set(lab)) == 3
    assert (kmeans(X, 3)[0] == lab).all()


def test_silhouette_a_la_main():
    from eustrat.forecast.groupes import silhouette
    assert silhouette(np.array([[0.0], [1], [10], [11]]), np.array([0, 0, 1, 1])) == pytest.approx(0.899749373433584)


def test_choose_k_egalite(monkeypatch):
    from eustrat.forecast import groupes as G
    monkeypatch.setattr(G, "silhouette", lambda X, lab, **k: 0.5)
    k, _, sil = G.choose_k(np.random.default_rng(0).normal(size=(40, 3)))
    assert k == 3 and set(sil) == {3, 4, 5, 6}


def test_silhouette_sans_tenseur_3d(monkeypatch):
    from eustrat.forecast import groupes as G
    orig = G._d2

    def garde(A, B):
        assert not (len(A) > 1000 and len(B) > 1000), "tenseur n x n x d interdit"
        return orig(A, B)
    monkeypatch.setattr(G, "_d2", garde)
    rng = np.random.default_rng(3)
    X = rng.normal(size=(1500, 7))
    lab = rng.integers(0, 3, 1500)
    s = G.silhouette(X, lab, sample=1500)
    # référence naïve sur les 1500 points
    D = np.sqrt(((X[:, None, :] - X[None, :, :]) ** 2).sum(axis=2))
    tot = 0.0
    for i in range(1500):
        own = lab == lab[i]
        a = D[i, own].sum() / (own.sum() - 1)
        b = min(D[i, lab == g].mean() for g in range(3) if g != lab[i])
        tot += (b - a) / max(a, b)
    assert s == pytest.approx(tot / 1500)


def test_lloyd_centres_vides_distincts():
    from eustrat.forecast.groupes import _lloyd
    X = np.repeat(np.array([[0.0], [1], [2], [3]]), 5, axis=0)
    C = np.array([[0.0], [0.0], [0.0], [1.0]])   # deux groupes vides à la première itération
    lab, _ = _lloyd(X, C.copy(), max_iter=1)
    assert len(set(lab)) == 4


REF = {"mediane_n_projets": 4, "p75_n_projets": 6, "p75_n_priorites": 5, "part_montant_bien_placees": 0.4}


def test_nom_groupe_regles():
    from eustrat.forecast.groupes import nom_groupe
    g = {"part_pme": 0.8, "part_nouveaux": 0.8, "part_ue13": 0.1, "mediane_n_projets": 2,
         "mediane_montant_eur": 5.0, "mediane_n_priorites": 2, "part_montant_bien_placees": 0.42}
    assert nom_groupe(g, REF) == "PME primo-accédantes, peu de projets"
    g2 = {**g, "part_pme": 0.2, "part_nouveaux": 0.1, "part_ue13": 0.6, "mediane_n_projets": 9,
          "mediane_n_priorites": 8, "part_montant_bien_placees": 0.6}
    assert nom_groupe(g2, REF) == ("Entreprises hors PME habituées, surtout UE-13, nombreux projets, "
                                   "nombreuses priorités, montant surtout dans les priorités bien placées par C")


_G = {"part_pme": 0.8, "part_nouveaux": 0.8, "part_ue13": 0.1, "mediane_n_projets": 4,
      "mediane_montant_eur": 5.0, "mediane_n_priorites": 2, "part_montant_bien_placees": 0.4}


def test_nom_groupe_seuils_taille_experience():
    from eustrat.forecast.groupes import nom_groupe
    assert nom_groupe({**_G, "part_pme": 0.75, "part_nouveaux": 0.75}, REF) == "PME primo-accédantes"
    assert nom_groupe({**_G, "part_pme": 0.25, "part_nouveaux": 0.25}, REF) == "Entreprises hors PME habituées"
    assert nom_groupe({**_G, "part_pme": 0.749, "part_nouveaux": 0.5}, REF) == "PME et hors PME (75 % de PME)"
    assert nom_groupe({**_G, "part_pme": 0.33, "part_nouveaux": 0.251}, REF) == "PME et hors PME (33 % de PME)"


def test_nom_groupe_montant_median_nul():
    from eustrat.forecast.groupes import nom_groupe
    g = {**_G, "part_pme": 0.1, "part_nouveaux": 0.9, "mediane_montant_eur": 0.0, "mediane_n_projets": 2}
    assert nom_groupe(g, REF) == "Entreprises hors PME primo-accédantes, peu de projets, montant reçu médian nul"
    assert nom_groupe({**g, "mediane_n_projets": 4, "part_montant_bien_placees": 0.5}, REF).endswith(
        "bien placées par C, montant reçu médian nul")


def test_noms_distincts_sans_suffixe():
    from eustrat.forecast.groupes import group_table
    F = _F(40)
    F["pme"] = 0
    F["montant_eur"] = [5.0] * 20 + [0.0] * 20
    cp = pd.DataFrame({"pic": F.index, "priority_id": "P1", "eur": 1.0})
    lab = np.array([0] * 20 + [1] * 20)
    t, _ = group_table(F, lab, cp, set(), {})
    assert len(set(t.groupe)) == 2 and not any("(groupe" in x for x in t.groupe)


def _F(n):
    return pd.DataFrame({"n_projets": 1, "montant_eur": 1.0, "n_priorites": 1, "part_bien_placees": 0.0,
                         "pme": 1, "ue13": 0, "nouveau": 1}, index=[str(i) for i in range(n)])


def test_fusion_petits_groupes():
    from eustrat.forecast.groupes import group_table, AUTRES
    F = _F(40)
    cp = pd.DataFrame({"pic": F.index, "priority_id": "P1", "eur": 1.0})
    lab = np.array([0] * 25 + [1] * 6 + [2] * 5 + [3] * 4)
    t, info = group_table(F, lab, cp, set(), {})
    assert t.groupe.iloc[-1] == AUTRES and t.effectif.tolist() == [25, 15] and info["entreprises_non_publiees"] == 0
    t2, info2 = group_table(F.iloc[:31], lab[:31], cp.iloc[:31], set(), {})
    assert AUTRES not in set(t2.groupe) and info2["entreprises_non_publiees"] == 6
    assert not {"pic", "name"} & set(t.columns) and (t.effectif >= 10).all()


def test_top5_egalites():
    from eustrat.forecast.groupes import group_table
    F = _F(10)
    cp = pd.DataFrame({"pic": list(F.index) * 6, "priority_id": [f"P{j}" for j in (6, 5, 4, 3, 2, 1) for _ in range(10)],
                       "eur": 1.0})
    t, _ = group_table(F, np.zeros(10, int), cp, set(), {"P1": "Un"})
    assert t.priorites_principales.iloc[0] == "P1 Un ; P2 ; P3 ; P4 ; P5"


def test_groupe_montant_nul_sans_priorites_principales():
    from eustrat.forecast.groupes import group_table
    F = _F(30)
    F["montant_eur"] = [0.0] * 10 + [5.0] * 20
    cp = pd.DataFrame({"pic": list(F.index[10:]) * 2, "priority_id": ["P2"] * 20 + ["P3"] * 20, "eur": 1.0})
    cp.loc[cp.priority_id == "P3", "eur"] = 0.0
    lab = np.array([0] * 10 + [1] * 20)
    t, _ = group_table(F, lab, cp, {"P2"}, {})
    nul, plein = t.iloc[1], t.iloc[0]                         # effectifs 20 puis 10
    assert plein.effectif == 20 and plein.priorites_principales == "P2"
    assert nul.effectif == 10 and nul.priorites_principales == "sans objet (aucun montant reçu)"
    assert np.isnan(nul.part_montant_bien_placees) and np.isnan(nul.mediane_part_bien_placees)
    assert not np.isnan(plein.part_montant_bien_placees)


def _inputs():
    from eustrat.forecast.lissage import panel_from
    rng = np.random.default_rng(2)
    P = panel_from({y: pd.Series({f"P{i}": float(rng.uniform(0, 9)) * 1e6 for i in range(8)}) for y in range(2021, 2027)},
                   index=["P8"])
    fc = pd.DataFrame({"priority_id": [f"P{i}" for i in range(8)], "horizon": "2027-2028",
                       "tendance": ["forte hausse", "hausse", "stable", "baisse"] * 2, "appels_annee_suivante_publies": True})
    n = 60
    cp = pd.DataFrame({"pic": [str(i) for i in range(n)], "priority_id": [f"P{i % 8}" for i in range(n)],
                       "signal": "activité", "eur": rng.uniform(0, 1e6, n), "n_projects": 1})
    co = pd.DataFrame({"pic": [str(i) for i in range(n)], "country": ["FR", "PL"] * (n // 2), "sme": [True, False] * (n // 2),
                       "natural_person": False, "n_projects": rng.integers(1, 9, n), "eu_contribution_eur": rng.uniform(0, 2e6, n),
                       "name": [f"Société {i}" for i in range(n)]})
    return {"P": P, "fc": fc, "cp": cp, "co": co, "old": {"1", "2"}, "names": {}}


def _build(tmp_path, monkeypatch):
    from eustrat.forecast import exploratoire as E
    d = tmp_path / "forecast" / "vX"
    d.mkdir(parents=True)
    pd.DataFrame({"a": [1]}).to_parquet(d / "forecast.parquet")
    monkeypatch.setattr(E, "RESULTS", tmp_path)
    return E, E.build(SimpleNamespace(id="t"), "vX", c_scores=lambda o: pd.Series(dtype=float), inputs=_inputs()), d


def test_build_fichiers_et_mentions(tmp_path, monkeypatch):
    E, res, d = _build(tmp_path, monkeypatch)
    for f in ("lissage.parquet", "lissage.csv", "lissage_fiabilite.csv", "groupes_entreprises.parquet",
              "groupes_entreprises.csv", "lissage_meta.json"):
        assert (d / f).exists()
    for k in ("lissage", "groupes"):
        assert (res[k].mention_exploratoire == "exploratoire : non retenu par le test d'adoption").all()
        assert (res[k].mention_causalite == "un score n'établit pas de lien de cause à effet ; "
                                            "fiabilité non vérifiée par des humains").all()
    assert (d / "lissage.csv").read_bytes().startswith(b"\xef\xbb\xbf")


def test_build_sorties_propres(tmp_path, monkeypatch):
    import re
    E, res, d = _build(tmp_path, monkeypatch)
    allowed = {"Top 20 des hausses", "precision_top20_hausse"}
    for f in ("lissage.csv", "lissage_fiabilite.csv", "groupes_entreprises.csv", "lissage_meta.json"):
        txt = (d / f).read_text(encoding="utf-8-sig")
        for a in allowed:
            txt = txt.replace(a, "")
        assert not re.search(r"hauss|baiss", txt, re.I), f
        assert "Société" not in txt and not re.search(r"total", txt, re.I), f
    for df in (res["lissage"], res["groupes"]):
        assert not {"pic", "name"} & set(df.columns)
    assert (res["groupes"].effectif >= 10).all()


def test_build_mention_comparaison(tmp_path, monkeypatch):
    import json
    E, res, d = _build(tmp_path, monkeypatch)
    m = ("positions du lissage et de C non strictement comparables : C exige en plus une croissance prévue "
         "supérieure à 25 % pour « très bien placée »")
    assert E.MENTION_COMPARAISON == m
    cols = list(res["lissage"].columns)
    assert (res["lissage"].mention_comparaison == m).all()
    assert cols[cols.index("position_C") + 1] == "mention_comparaison"
    head = (d / "lissage.csv").read_text(encoding="utf-8-sig").splitlines()[0].split(",")
    assert head[head.index("Position selon C") + 1] == "Mention de comparaison"
    assert json.loads((d / "lissage_meta.json").read_text(encoding="utf-8"))["mentions"]["comparaison"] == m
    assert head[head.index("Position (lissage simple SES)")] and "Position (lissage de Holt)" not in head


def test_build_position_c_horizon_2027_2028(tmp_path, monkeypatch):
    from eustrat.forecast import exploratoire as E
    from eustrat.forecast.coverage import trend_label
    inp = _inputs()
    autre = inp["fc"].assign(horizon="2028-2034", tendance="baisse")
    inp["fc"] = pd.concat([inp["fc"], autre], ignore_index=True)       # lignes 2028-2034 en dernier
    d = tmp_path / "forecast" / "vX"
    d.mkdir(parents=True)
    pd.DataFrame({"a": [1]}).to_parquet(d / "forecast.parquet")
    monkeypatch.setattr(E, "RESULTS", tmp_path)
    res = E.build(SimpleNamespace(id="t"), "vX", c_scores=lambda o: pd.Series(dtype=float), inputs=inp)
    pc = res["lissage"].set_index("priority_id").position_C
    assert pc["P0"] == trend_label("forte hausse", True) and pc["P2"] == trend_label("stable", True)


def test_build_garde_empreintes(tmp_path, monkeypatch):
    from eustrat.forecast import exploratoire as E
    calls = iter([{"x": "a"}, {"x": "b"}])
    monkeypatch.setattr(E, "fingerprints", lambda paths: next(calls))
    with pytest.raises(RuntimeError):
        _build(tmp_path, monkeypatch)


def test_cli_forecast_lissage(monkeypatch):
    from contextlib import contextmanager
    from eustrat import cli
    from eustrat.forecast import exploratoire as E

    @contextmanager
    def fake_run(step):                                   # convention de test_cli_backtest_prints_models_…
        yield SimpleNamespace(id="t", count=lambda *a: None, output=lambda *a, **k: None)
    monkeypatch.setattr(cli, "run", fake_run)
    seen = {}
    monkeypatch.setattr(E, "build", lambda run, version, **k: seen.setdefault("v", version) and {
        "lissage": pd.DataFrame(), "groupes": pd.DataFrame({"groupe": [], "effectif": []}),
        "fiabilite": pd.DataFrame(), "meta": {"k": 3}})
    cli.main(["forecast-lissage", "--version", "vX"])
    assert seen["v"] == "vX"
