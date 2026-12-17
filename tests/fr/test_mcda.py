"""Tests du moteur multicritère : AHP, entropie, PROMETHEE II, TOPSIS, robustesse."""
import math

import numpy as np
import pandas as pd
import pytest

from frstrat import mcda
from frstrat.mcda import ahp, entropie, promethee, robustesse, topsis


# ----------------------------------------------------------------------------- AHP
def _coherente(w):
    w = np.asarray(w, float)
    return w[:, None] / w[None, :]


def test_ahp_consistent_matrix():
    # matrice parfaitement cohérente a_ij = w_i / w_j : λmax = n, IC = 0, RC = 0, poids retrouvés
    m = _coherente([4, 2, 1])
    r = ahp.poids(m)
    assert r.lambda_max == pytest.approx(3.0, abs=1e-9)
    assert r.ic == pytest.approx(0.0, abs=1e-9)
    assert r.rc == pytest.approx(0.0, abs=1e-9)
    assert r.poids == pytest.approx([4 / 7, 2 / 7, 1 / 7])
    assert r.poids.sum() == pytest.approx(1.0)


def test_ahp_known_example_and_ia_table():
    # Exemple 3×3 classique : A12 = 3, A13 = 5, A23 = 2 (réciproques sous la diagonale).
    # λmax = 3,0037 ; IC = (3,0037 − 3) / 2 = 0,00185 ; IA(3) = 0,58 ; RC = 0,00319.
    m = np.array([[1, 3, 5], [1 / 3, 1, 2], [1 / 5, 1 / 2, 1]])
    r = ahp.poids(m)
    assert r.lambda_max == pytest.approx(3.0037, abs=5e-4)
    assert r.ic == pytest.approx((r.lambda_max - 3) / 2)
    assert r.rc == pytest.approx(r.ic / 0.58)
    assert ahp.IA == {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}
    assert r.poids[0] > r.poids[1] > r.poids[2]


def test_ahp_two_criteria_always_coherent():
    r = ahp.poids(np.array([[1, 5], [1 / 5, 1]]))
    assert r.rc == 0.0
    assert r.poids == pytest.approx([5 / 6, 1 / 6])


def test_ahp_rejects_inconsistent():
    # A > B (9), B > C (9) mais C > A (9) : cycle, RC très élevé
    m = np.array([[1, 9, 1 / 9], [1 / 9, 1, 9], [9, 1 / 9, 1]])
    with pytest.raises(ahp.AHPIncoherent, match="ratio de cohérence"):
        ahp.poids(m)
    # analyser() ne refuse pas, il mesure
    assert ahp.analyser(m).rc >= 0.10


@pytest.mark.parametrize("m, msg", [
    (np.array([[1, 2], [2, 1]]), "réciproque"),
    (np.array([[2, 2], [0.5, 1]]), "diagonale"),
    (np.array([[1, 10], [0.1, 1]]), "1/9"),
    (np.ones((2, 3)), "carrée"),
    (np.array([[1, np.nan], [np.nan, 1]]), "non finie"),
])
def test_ahp_validates_matrix(m, msg):
    with pytest.raises(ValueError, match=msg):
        ahp.analyser(m)


def test_ahp_from_judgments():
    ordre = ["A", "B", "C"]
    j = [{"a": "A", "b": "B", "plus_important": "A", "intensite": 2, "justification": "x"},
         {"a": "A", "b": "C", "plus_important": "egal", "intensite": 1, "justification": "x"},
         {"a": "B", "b": "C", "plus_important": "C", "intensite": 3, "justification": "x"}]
    m = ahp.matrice_depuis_jugements(ordre, j)
    assert m[0, 1] == 2 and m[1, 0] == 0.5 and m[0, 2] == 1 and m[2, 1] == 3 and m[1, 2] == pytest.approx(1 / 3)
    with pytest.raises(ValueError, match="manquant"):
        ahp.matrice_depuis_jugements(ordre, j[:2])


def test_default_matrix_is_coherent_and_justified():
    cfg = mcda.charger_config()
    ids = [c["id"] for c in cfg["criteres"]]
    assert ids == [f"C{i}" for i in range(1, 9)]
    for c in cfg["criteres"]:
        assert {"id", "libelle", "sens", "unite", "source"} <= set(c) and c["sens"] in (1, -1)
    assert [c["id"] for c in cfg["criteres"] if c["sens"] == -1] == ["C5"]
    assert "J3" in cfg["statut"]
    jug = cfg["ahp"]["jugements"]
    assert len(jug) == 8 * 7 // 2                       # un jugement par paire
    assert all(len(j["justification"]) > 25 for j in jug)
    r = ahp.poids(ahp.matrice_depuis_jugements(cfg["ahp"]["ordre"], jug))
    assert r.rc < 0.10
    assert r.poids.sum() == pytest.approx(1.0)
    # l'avis du cabinet : la fiabilité pèse plus que la croissance, la concentration est le critère le plus léger
    p = dict(zip(ids, r.poids))
    assert p["C6"] > p["C1"] and min(p, key=p.get) == "C5"


# ----------------------------------------------------------------------------- entropie
def test_entropy_weights_sum_one():
    rng = np.random.default_rng(1)
    X = rng.random((30, 5))
    w = entropie.poids(X, np.ones(5))
    assert w.sum() == pytest.approx(1.0) and (w >= 0).all()


def test_entropy_constant_column_has_zero_weight_and_divergence():
    X = np.array([[1.0, 5.0, 2.0], [2.0, 5.0, 9.0], [3.0, 5.0, 1.0], [10.0, 5.0, 4.0]])
    w = entropie.poids(X, np.ones(3))
    assert w[1] == 0.0
    det = entropie.detail(X, np.ones(3))
    assert det["divergence"][1] == 0.0 and det["entropie"][1] == pytest.approx(1.0)
    assert det["divergence"] == pytest.approx(1 - det["entropie"])


def test_entropy_hand_computed():
    # colonne [0, 0, 0, 1] (min-max) : p = (0,0,0,1) → e = 0, d = 1 ; colonne [0, 1/3, 2/3, 1] : p = (0, 1/6, 1/3, 1/2)
    # e = −(1/ln 4) · (1/6 ln 1/6 + 1/3 ln 1/3 + 1/2 ln 1/2) = 0,7296 ; d = 0,2704 ; w = (1, 0,2704) / 1,2704
    X = np.array([[0.0, 0.0], [0.0, 1.0], [0.0, 2.0], [1.0, 3.0]])
    k = 1 / math.log(4)
    e2 = -k * (1 / 6 * math.log(1 / 6) + 1 / 3 * math.log(1 / 3) + 1 / 2 * math.log(1 / 2))
    w = entropie.poids(X, np.ones(2))
    assert e2 == pytest.approx(0.7296, abs=1e-3)
    assert w == pytest.approx(np.array([1.0, 1 - e2]) / (2 - e2))


def test_entropy_direction_is_normalised_min_max():
    # un critère de sens − est retourné avant normalisation : mêmes poids qu'avec les valeurs opposées en sens +
    X = np.array([[1.0, 4.0], [2.0, 1.0], [8.0, 2.0], [3.0, 7.0]])
    a = entropie.poids(X, np.array([-1.0, 1.0]))
    b = entropie.poids(X * np.array([-1.0, 1.0]), np.array([1.0, 1.0]))
    assert a == pytest.approx(b)
    r = entropie.normaliser(X, np.array([-1.0, 1.0]))
    assert r[0, 0] == 1.0 and r[2, 0] == 0.0           # la plus petite valeur d'un critère de coût est la meilleure


def test_entropy_ignores_missing():
    X = np.array([[1.0, 2.0], [np.nan, 5.0], [3.0, 1.0], [9.0, 8.0]])
    w = entropie.poids(X, np.ones(2))
    assert np.isfinite(w).all() and w.sum() == pytest.approx(1.0)


# ----------------------------------------------------------------------------- PROMETHEE II
def test_promethee_dominance():
    # l'option 1 domine partout, l'option 2 est dominée partout
    X = np.array([[5.0, 5.0, 5.0], [9.0, 9.0, 9.0], [1.0, 1.0, 1.0], [4.0, 6.0, 3.0]])
    r = promethee.classer(X, np.array([0.5, 0.3, 0.2]), np.ones(3), q=np.zeros(3), p=np.ones(3))
    assert r["rang"].tolist()[1] == 1 and r["rang"].tolist()[2] == 4
    assert r["phi"][1] == pytest.approx(1.0) and r["phi"][2] == pytest.approx(-1.0)


def test_promethee_flows_are_consistent():
    rng = np.random.default_rng(3)
    X = rng.random((12, 4))
    r = promethee.classer(X, np.array([0.4, 0.3, 0.2, 0.1]), np.array([1, 1, -1, 1]))
    assert r["phi"] == pytest.approx(r["phi_plus"] - r["phi_moins"])
    assert r["phi"].sum() == pytest.approx(0.0, abs=1e-12)
    assert (r["phi_plus"] >= 0).all() and (r["phi_moins"] >= 0).all()


def test_promethee_hand_computed_linear_v():
    # 3 options, 1 critère (+), q = 1, p = 3. Valeurs 0, 2, 6.
    # π(b,a) : d = 2 → (2−1)/(3−1) = 0,5 ; π(c,a) : d = 6 ≥ p → 1 ; π(c,b) : d = 4 → 1 ; sens inverse = 0.
    # φ+ = (0 ; 0,5 ; 1 + 1) / 2 → (0 ; 0,25 ; 1) ; φ− = (0,5 + 1 ; 0 + 1 ; 0) / 2 → (0,75 ; 0,5 ; 0)
    X = np.array([[0.0], [2.0], [6.0]])
    r = promethee.classer(X, np.array([1.0]), np.ones(1), q=np.array([1.0]), p=np.array([3.0]))
    assert r["phi_plus"] == pytest.approx([0.0, 0.25, 1.0])
    assert r["phi_moins"] == pytest.approx([0.75, 0.5, 0.0])
    assert r["phi"] == pytest.approx([-0.75, -0.25, 1.0])


def test_promethee_indifference_threshold():
    # écart inférieur à q → préférence nulle : aucune option ne l'emporte
    X = np.array([[1.0], [1.4]])
    r = promethee.classer(X, np.array([1.0]), np.ones(1), q=np.array([0.5]), p=np.array([2.0]))
    assert r["phi"] == pytest.approx([0.0, 0.0])


def test_promethee_cost_criterion_direction():
    X = np.array([[1.0], [5.0]])
    r = promethee.classer(X, np.array([1.0]), np.array([-1.0]), q=np.array([0.0]), p=np.array([1.0]))
    assert r["rang"].tolist() == [1, 2]


def test_promethee_default_thresholds_are_quantiles_of_gaps():
    X = np.arange(0, 11, dtype=float).reshape(-1, 1)          # écarts absolus entre paires : 1..10
    q, p = promethee.seuils_defaut(X)
    iu = np.triu_indices(11, 1)
    ecarts = np.abs(X[iu[0], 0] - X[iu[1], 0])
    assert q[0] == pytest.approx(np.quantile(ecarts, 0.10)) and p[0] == pytest.approx(np.quantile(ecarts, 0.90))
    assert q[0] < p[0]


def test_missing_criterion_redistributes():
    # PROMETHEE : sans la valeur du critère 2, la paire n'est comparée que sur le critère 1, poids renormalisé
    X = np.array([[1.0, np.nan], [2.0, 9.0], [3.0, 1.0]])
    q, p = np.array([0.0, 0.0]), np.array([1.0, 1.0])
    r = promethee.classer(X, np.array([0.5, 0.5]), np.ones(2), q=q, p=p)
    # paire (0,1) : critère 1 seul, poids 1 → π(1,0) = 1 ; paire (0,2) : π(2,0) = 1 ;
    # paire (1,2) : critère 1 : 2 vs 3 → c préféré (0,5) ; critère 2 : 9 vs 1 → b préféré (0,5) → π(2,1) = π(1,2) = 0,5
    assert r["phi_moins"] == pytest.approx([1.0, 0.5 / 2, 0.5 / 2])
    assert r["phi_plus"] == pytest.approx([0.0, 0.75, 0.75])
    assert r["criteres_manquants"].tolist() == [1, 0, 0]
    # φ = (−1 ; 0,5 ; 0,5) : options 1 et 2 ex æquo, l'option 0 dernière
    assert r["rang"].tolist() == [3, 1, 1]


def test_missing_all_criteria_gives_zero_preference():
    X = np.array([[np.nan, np.nan], [1.0, 2.0]])
    r = promethee.classer(X, np.array([0.5, 0.5]), np.ones(2), q=np.zeros(2), p=np.ones(2))
    assert r["phi"] == pytest.approx([0.0, 0.0])


# ----------------------------------------------------------------------------- TOPSIS
def test_topsis_known_example():
    # Exemple de manuel (Hwang et Yoon) : 4 options, 4 critères de bénéfice, poids (0,1 ; 0,4 ; 0,3 ; 0,2).
    # X = [[7,9,9,8],[8,7,8,7],[9,6,8,9],[6,7,8,6]]
    # normes de colonnes : √230 = 15,1658 ; √215 = 14,6629 ; √273 = 16,5227 ; √230 = 15,1658
    # idéal v+ = (0,0593 ; 0,2455 ; 0,1634 ; 0,1187), anti-idéal v− = (0,0396 ; 0,1637 ; 0,1453 ; 0,0791)
    # S+ = (0,0187 ; 0,0636 ; 0,0838 ; 0,0725), S− = (0,0881 ; 0,0330 ; 0,0442 ; 0,0273)
    # C = S− / (S+ + S−) = (0,8253 ; 0,3419 ; 0,3454 ; 0,2733)
    X = np.array([[7, 9, 9, 8], [8, 7, 8, 7], [9, 6, 8, 9], [6, 7, 8, 6]], float)
    r = topsis.classer(X, np.array([0.1, 0.4, 0.3, 0.2]), np.ones(4))
    assert r["c"] == pytest.approx([0.8253, 0.3419, 0.3454, 0.2733], abs=5e-4)
    assert r["rang"].tolist() == [1, 3, 2, 4]


def test_topsis_cost_criterion():
    # deux options, un critère de coût : la moins chère est à l'idéal (C = 1), l'autre à l'anti-idéal (C = 0)
    r = topsis.classer(np.array([[10.0], [20.0]]), np.array([1.0]), np.array([-1.0]))
    assert r["c"] == pytest.approx([1.0, 0.0])


def test_topsis_missing_renormalises_weights_per_option():
    # option 0 sans le critère 2 : comparée sur le critère 1 seul, avec son poids ramené à 1
    X = np.array([[1.0, np.nan], [3.0, 4.0], [2.0, 2.0]])
    r = topsis.classer(X, np.array([0.5, 0.5]), np.ones(2))
    assert r["criteres_manquants"].tolist() == [1, 0, 0]
    assert np.isfinite(r["c"]).all() and ((r["c"] >= 0) & (r["c"] <= 1)).all()
    # option 0 : r(critère 1) = 1/√14 ; idéal 3/√14, anti-idéal 1/√14 → S− = 0 → C = 0
    assert r["c"][0] == pytest.approx(0.0)


# ----------------------------------------------------------------------------- robustesse
def _jeu(n=15, m=4, graine=0):
    rng = np.random.default_rng(graine)
    return rng.random((n, m))


def test_monte_carlo_stable_when_dominant():
    X = _jeu()
    X[0] = X.max(axis=0) + 1.0                               # l'option 0 domine partout, avec marge
    bas, haut = X * 0.98, X * 1.02
    w = np.array([0.4, 0.3, 0.2, 0.1])
    out = robustesse.monte_carlo(bas, haut, w, np.ones(4), n=300, top_k=3, graine=7)
    assert out.loc[0, "p_top_k"] == pytest.approx(1.0)
    assert out.loc[0, "rang_median"] == 1.0
    assert out.loc[0, "label"] == "robuste"


def test_monte_carlo_reproducible_and_bounded():
    X = _jeu()
    bas, haut = X * 0.8, X * 1.2
    w = np.array([0.25, 0.25, 0.25, 0.25])
    a = robustesse.monte_carlo(bas, haut, w, np.ones(4), n=120, top_k=5, graine=11)
    b = robustesse.monte_carlo(bas, haut, w, np.ones(4), n=120, top_k=5, graine=11)
    c = robustesse.monte_carlo(bas, haut, w, np.ones(4), n=120, top_k=5, graine=12)
    pd.testing.assert_frame_equal(a, b)
    assert not a["p_top_k"].equals(c["p_top_k"])
    assert a["p_top_k"].between(0, 1).all()
    assert a["p_top_k"].sum() == pytest.approx(5.0)          # exactement k options dans le top k à chaque tirage
    assert set(a["label"]) <= {"robuste", "non robuste"}
    assert (a["label"].eq("robuste") == (a["p_top_k"] >= 0.7)).all()


def test_monte_carlo_without_interval_only_weights_vary():
    X = _jeu(8, 3)
    w = np.array([0.6, 0.3, 0.1])
    out = robustesse.monte_carlo(X, X, w, np.ones(3), n=100, top_k=3, graine=1, concentration=5000)
    central = promethee.classer(X, w, np.ones(3))
    # concentration très forte : les poids tirés restent ≈ les poids centraux, le top 3 central est quasi certain
    top3 = np.argsort(central["rang"])[:3]
    assert (out["p_top_k"].to_numpy()[top3] > 0.9).all()


def test_monte_carlo_methodes():
    X = _jeu(10, 3)
    for m in ("promethee", "topsis"):
        out = robustesse.monte_carlo(X * 0.9, X * 1.1, np.array([0.5, 0.3, 0.2]), np.ones(3), n=50, top_k=3,
                                     graine=2, methode=m)
        assert len(out) == 10
    with pytest.raises(ValueError, match="méthode"):
        robustesse.monte_carlo(X, X, np.array([0.5, 0.3, 0.2]), np.ones(3), n=5, methode="zzz")


def test_kendall_tau():
    assert robustesse.kendall([1, 2, 3, 4], [1, 2, 3, 4]) == pytest.approx(1.0)
    assert robustesse.kendall([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # une inversion sur 6 paires : (5 − 1) / 6
    assert robustesse.kendall([1, 2, 3, 4], [1, 2, 4, 3]) == pytest.approx(4 / 6)
    with pytest.raises(ValueError):
        robustesse.kendall([1, 2], [1, 2, 3])


def test_promethee_and_topsis_agree_on_clear_ordering():
    X = np.array([[9.0, 9.0], [6.0, 6.0], [3.0, 3.0], [1.0, 1.0]])
    w = np.array([0.5, 0.5])
    t = robustesse.kendall(promethee.classer(X, w, np.ones(2))["rang"], topsis.classer(X, w, np.ones(2))["rang"])
    assert t == pytest.approx(1.0)


# ----------------------------------------------------------------------------- paliers de priorité (HF-82)
def test_paliers_a_partir_des_rangs_simules():
    # option 0 : toujours 1re (palier A) ; 1 option sur 40 est trop floue pour le top 20 mais reste dans le top 40
    X = _jeu(60, 4)
    X[0] = X.max(axis=0) + 1.0
    w = np.array([0.25] * 4)
    out = robustesse.monte_carlo(X * 0.9, X * 1.1, w, np.ones(4), n=200, top_k=10, graine=3,
                                 paliers={"A": 20, "B": 40}, seuil_palier=0.7)
    assert {"p_top_20", "p_top_40", "palier"} <= set(out.columns)
    assert out.loc[0, "palier"] == "A" and out.loc[0, "p_top_20"] == pytest.approx(1.0)
    # monotonie : P(top 10) ≤ P(top 20) ≤ P(top 40)
    assert (out["p_top_k"] <= out["p_top_20"] + 1e-12).all() and (out["p_top_20"] <= out["p_top_40"] + 1e-12).all()
    # règle : A si P(top 20) ≥ 0,7 ; sinon B si P(top 40) ≥ 0,7 ; sinon C
    attendu = np.where(out["p_top_20"] >= 0.7, "A", np.where(out["p_top_40"] >= 0.7, "B", "C"))
    assert out["palier"].tolist() == attendu.tolist()
    assert set(out["palier"]) <= {"A", "B", "C"}


def test_paliers_ne_changent_pas_la_regle_top_10():
    X = _jeu(60, 4)
    w = np.array([0.25] * 4)
    sans = robustesse.monte_carlo(X * 0.9, X * 1.1, w, np.ones(4), n=100, top_k=10, graine=3)
    avec = robustesse.monte_carlo(X * 0.9, X * 1.1, w, np.ones(4), n=100, top_k=10, graine=3,
                                  paliers={"A": 20, "B": 40})
    for c in ("rang_median", "rang_p10", "rang_p90", "p_top_k", "label"):
        assert sans[c].tolist() == avec[c].tolist()
    assert "palier" not in sans.columns


def test_palier_non_calcule_quand_le_groupe_est_trop_petit():
    # 15 options : « top 20 » ne départage rien, le palier n'est pas affiché (None) plutôt que « A » pour tous
    X = _jeu(15, 4)
    out = robustesse.monte_carlo(X * 0.9, X * 1.1, np.array([0.25] * 4), np.ones(4), n=50, top_k=5, graine=1,
                                 paliers={"A": 20, "B": 40})
    assert out["palier"].isna().all()


def test_config_paliers_proposes_a_valider():
    cfg = mcda.charger_config()["robustesse"]
    assert cfg["seuil_robuste"] == 0.7 and cfg["top_k"] == 10          # règle approuvée inchangée
    p = cfg["paliers"]
    assert p["niveaux"] == {"A": 20, "B": 40} and p["seuil"] == 0.7
    assert "proposé" in p["statut"] and "J3" in p["statut"]
