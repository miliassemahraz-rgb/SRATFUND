# Lissage exponentiel, Holt amorti et groupes d'entreprises : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** publier, à côté de C et sans le modifier, un module exploratoire : prévisions par lissage (SES, Holt amorti) avec leur fiabilité mesurée sur les plis, et des groupes d'entreprises par profil d'activité (k-moyennes), sous forme de parquet + CSV dans `results/forecast/2026-12/`.

**Architecture :** deux modules de calcul purs (`eustrat/forecast/lissage.py` : séries, SES/Holt vectorisés en numpy sur une matrice priorités × années, grille de paramètres, fiabilité par plis ; `eustrat/forecast/groupes.py` : variables par entreprise, k-moyennes, silhouette, nommage par règles, profils) et un module d'assemblage (`eustrat/forecast/exploratoire.py`) qui lit les entrées, ajoute les mentions, écrit parquet/CSV/meta et vérifie que les empreintes des fichiers de C n'ont pas bougé. Une commande CLI `forecast-lissage` régénère le tout.

**Tech Stack :** Python 3.13, numpy, pandas, pytest (`uv run pytest -q`). Aucune nouvelle dépendance ; ni statsmodels ni sklearn dans ces modules.

**Spec :** `docs/superpowers/specs/2026-12-13-lissage-holt-segmentation-design.md`

**Exécution :** développeurs sonnet, TDD strict (chaque test vu en échec avant le code). Seul l'orchestrateur commit : les étapes « Commit » sont à faire par l'orchestrateur. Au départ : `uv run pytest -q` → 204 passed.

## Global Constraints

- Ne jamais écrire dans `results/forecast/backtest.json`, `results/forecast/VALIDATED`, `results/forecast/2026-12/forecast.parquet` ni `meta.json` ; `sha256(backtest.json)[:16]` reste `f7e401040caddb83`. Ne pas appeler `run.forecast()` ni `backtest.run_backtest()`.
- Aucun total des montants prévus (ni ligne, ni colonne, ni somme dans le meta).
- Jamais « hausse » / « baisse » (ni « hauss* » / « baiss* ») dans une valeur ou un nom de colonne publié, sauf les noms de mesures : libellé « Top 20 des hausses » et clé `precision_top20_hausse`. Positions : uniquement les libellés H-35 de `coverage.POSITION_LABELS` (« très bien placée », « mieux placée », « dans la moyenne », « moins bien placée »).
- Aucune colonne `pic` ni `name` dans les sorties ; personnes physiques (`natural_person` vrai) exclues ; groupe de moins de 10 entreprises fusionné dans « autres ».
- Mentions, texte exact, sur chaque ligne de `lissage` et `groupes_entreprises` et dans le meta :
  `MENTION_EXPLORATOIRE = "exploratoire : non retenu par le test d'adoption"`,
  `MENTION_CAUSALITE = "un score n'établit pas de lien de cause à effet ; fiabilité non vérifiée par des humains"`,
  `MENTION_HORIZON2 = "horizon deux ans : plus incertain"` (colonne 2028 seulement),
  `HISTORIQUE_COURT = "historique trop court"`.
- Série : `y_t = log1p(aides_t / 1e6)`, t = 2021…2026, 0 les années sans aide ; aides = `models.target(t)`.
- Grille : α, β ∈ {0,1 ; … ; 0,9} (`round(0.1*i, 1)`, i = 1…9), φ ∈ {0,8 ; 0,9 ; 0,98}. Égalité de critère : premier dans l'ordre (α, puis β, puis φ croissants).
- Graine fixe `SEED = 20261213` (k-moyennes et échantillon de silhouette) ; k ∈ {3, 4, 5, 6} ; 20 départs ; échantillon de silhouette 3 000.
- CSV : `index=False, encoding="utf-8-sig"`, en-têtes français (convention de `eustrat/export.py`).

## Review Focus

1. **Priorité avec des années à zéro** (y compris 2026 = 0) : elle reste prévue si elle a ≥ 3 années financées ; les zéros entrent dans la série ; une prévision Holt négative en log est publiée à 0 M€ (jamais un montant négatif) et son score reste fini. → `test_lissage_annees_a_zero` (Task 3).
2. **Priorité financée moins de 3 années** (ou jamais) : présente dans `lissage` avec statut « historique trop court », sans prévision ni position, et absente du réglage et des quartiles. → `test_lissage_historique_court` (Task 3), `test_tune_ignore_les_series_courtes` (Task 1).
3. **Groupe de moins de 10 entreprises** : fusionné dans « autres » ; si « autres » reste sous 10, il n'est pas publié et le meta compte les entreprises non publiées. → `test_fusion_petits_groupes` (Task 5).
4. **Entreprise sans lien « activité »** (seulement « appel »), personne physique, PME inconnue, montant aligné nul : la première et la deuxième sont exclues, `sme` absent vaut 0, une part sur montant nul vaut 0 (pas NaN). → `test_features_univers` (Task 4).
5. **Égalités de rang** : quartiles de position départagés par `priority_id` (ordre stable), top 5 des priorités départagé par montant puis `priority_id`, k départagé vers le plus petit, grille vers le premier. → `test_positions_egalites` (Task 3), `test_top5_egalites` (Task 5), `test_choose_k_egalite` (Task 4).

---

## Fichiers

- Create : `eustrat/forecast/lissage.py` (SES, Holt, grille, panel, éligibilité, fiabilité, table de production)
- Create : `eustrat/forecast/groupes.py` (variables, standardisation, k-moyennes, silhouette, nommage, profils)
- Create : `eustrat/forecast/exploratoire.py` (mentions, lecture des entrées, écriture, garde d'empreintes)
- Modify : `eustrat/cli.py` (commande `forecast-lissage`)
- Modify : `docs/HYPOTHESES.md` (ligne H-37 après H-36)
- Test : `tests/test_exploratoire.py` (nouveau ; même style que `tests/test_forecast.py` : imports dans les tests, aucun réseau, `monkeypatch`, `tmp_path`)
  En-tête du fichier : docstring `"""Tests H-37 (lissage et groupes, exploratoire) : aucun appel réseau ni modèle."""` puis `from types import SimpleNamespace`, `import numpy as np`, `import pandas as pd`, `import pytest`.

---

### Task 1 : SES et Holt amorti, grille de paramètres

**Files :** Create `eustrat/forecast/lissage.py` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Produces :
  - `YEARS = tuple(range(2021, 2027))`, `GRID_AB = tuple(round(0.1 * i, 1) for i in range(1, 10))`, `GRID_PHI = (0.8, 0.9, 0.98)`, `MIN_YEARS = 3`
  - `ses(Y: np.ndarray, alpha: float) -> tuple[np.ndarray, np.ndarray]` : Y de forme (n, T) ; renvoie (niveau final (n,), erreurs à un pas (n, T−1) pour t = 1…T−1).
  - `holt(Y: np.ndarray, alpha: float, beta: float, phi: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]` : (niveau final (n,), tendance finale (n,), erreurs à un pas (n, T−2) pour t = 2…T−1).
  - `holt_forecast(level, trend, phi: float, h: int) -> np.ndarray` = `level + (φ + … + φ^h) · trend`.
  - `tune(Y: np.ndarray) -> dict` → `{"ses": {"alpha": a}, "holt": {"alpha": a, "beta": b, "phi": p}, "sse_ses": float, "sse_holt": float}` ; Y = lignes déjà filtrées (éligibles).

Récurrences (spec § 4, initialisation imposée) :
- SES : `l_0 = y_0` ; pour t ≥ 1 : prévision `l_{t−1}`, `l_t = α y_t + (1−α) l_{t−1}`. Erreurs comptées pour t ≥ 1.
- Holt : `l_0 = y_0`, `b_0 = y_1 − y_0` ; pour t ≥ 1 : prévision `f_t = l_{t−1} + φ b_{t−1}`, `l_t = α y_t + (1−α) f_t`, `b_t = β (l_t − l_{t−1}) + (1−β) φ b_{t−1}`. Erreurs comptées pour t ≥ 2 seulement (la prévision de t = 1 utilise y_1 via b_0).
- Critère : somme des erreurs au carré, toutes lignes confondues ; SES et Holt réglés séparément.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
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
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -q` → FAIL (`ModuleNotFoundError: eustrat.forecast.lissage`).

- [ ] **Step 3 : implémenter** `ses`, `holt`, `holt_forecast`, `tune` dans `eustrat/forecast/lissage.py`, vectorisés sur les lignes (boucle sur t seulement, puis sur la grille : 243 combinaisons Holt). Docstring de module : exploratoire, non retenu par le test d'adoption, aucune causalité. Comparaison stricte `sse < best - 1e-12` pour garder le premier en cas d'égalité.

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → 4 passed.

- [ ] **Step 5 : test de Review Focus 2 (réglage)** — ajouter puis voir échouer si `tune` est appelé sur un panel non filtré :

```python
def test_tune_ignore_les_series_courtes():
    from eustrat.forecast.lissage import eligible, panel_from
    P = panel_from({2021: pd.Series({"A": 1e6, "B": 0.0}), 2022: pd.Series({"A": 2e6}),
                    2023: pd.Series({"A": 3e6, "B": 5e6})}, years=(2021, 2022, 2023))
    assert list(eligible(P, 2023)) == ["A"]            # B : une seule année financée
```

  Ajouter à `lissage.py` : `panel_from(aides: dict[int, pd.Series], years=YEARS, index=None) -> pd.DataFrame` (lignes = union des priorités et de `index`, colonnes = années, valeurs = `log1p(aides/1e6)`, 0 si absent, index trié) ; `panel(index=None) -> pd.DataFrame` = `panel_from({t: M.target(t) for t in YEARS}, index=index)` ; `eligible(P, last: int) -> pd.Index` = priorités avec au moins `MIN_YEARS` années > 0 parmi les colonnes ≤ `last`. Importer `from . import models as M` et appeler `M.target` par l'attribut du module (les tests le remplacent par `monkeypatch`). Run → PASS.

- [ ] **Step 6 : Commit (orchestrateur)** — `git add eustrat/forecast/lissage.py tests/test_exploratoire.py && git commit -m "lissage : SES, Holt amorti et grille de paramètres (H-37)"`

---

### Task 2 : fiabilité indicative sur les plis

**Files :** Modify `eustrat/forecast/lissage.py` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Consumes : `panel`, `eligible`, `tune`, `ses`, `holt`, `holt_forecast` (Task 1) ; `models.growth(o)`, `models.baselines(o, index)`, `models.growth_metrics(pred, real)` ; `backtest.MEASURES`.
- Produces :
  - `TARGETS = (2023, 2024, 2025, 2026)` (cibles de la spec).
  - `MEASURE_LABELS = {"spearman_croissance": "Corrélation de rang (croissance)", "precision_top20_hausse": "Top 20 des hausses", "tendance_exacte": "Tendance exacte"}` (mêmes libellés que `app/dashboard_forecast.MEASURES`).
  - `fold_predictions(P: pd.DataFrame, o: int, params: dict) -> dict[str, pd.Series]` → `{"SES": ..., "Holt": ...}`, croissance prévue `ŷ_{o+1} − y_o` sur `eligible(P, o)`.
  - `fiabilite(P: pd.DataFrame, c_scores: Callable[[int], pd.Series]) -> tuple[pd.DataFrame, dict]` : table longue (colonnes `cible, methode, type, mesure, valeur, n_base`) et `{"plis": {cible: {"parametres": ..., "n_base": ...}}, "plis_omis": {cible: raison}}`.
  - `c_scores_backtest(o: int) -> pd.Series` : `backtest._sig(f"{o}-12-31")["prog_suivante"]` (lecture seule, même C que H-33).

Règles :
- Pli d'origine o = cible − 1. Historique à l'origine : colonnes de P ≤ o, soit `o − 2020` points. Un pli à moins de 3 points est omis avec la raison `"historique de moins de 3 points"` (cible 2023 : 2 points ; voir Questions). Le pli 2022 n'est jamais calculé.
- Paramètres réglés par `tune` sur `P.loc[eligible(P, o), colonnes ≤ o]` seulement : aucune valeur de o+1 ou après.
- Base du pli : `idx = M.growth(o).index ∩ eligible(P, o)` (financées en o, prévisibles). Réel : `M.growth(o).loc[idx]`. Mesures : `M.growth_metrics(pred.reindex(idx), real)` pour SES, Holt, C (`c_scores(o).reindex(idx)`, valeurs absentes → 0) et chaque référence de `M.baselines(o, idx)` : mêmes mesures et mêmes références que H-32/H-33, sur la même base.
- `type` : `"lissage"` (SES, Holt), `"modèle"` (C), `"référence"` (clés de `REFERENCES`). `mesure` : libellé de `MEASURE_LABELS`. Lignes `cible = "moyenne"` : moyenne des plis calculés, par méthode et mesure. Aucune décision ni drapeau d'adoption.

- [ ] **Step 1 : écrire les tests qui échouent** (faux `M.target`, convention de `tests/test_forecast.py` l. 762)

```python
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
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -k fiabilite -q` → FAIL (`AttributeError: fiabilite`).

- [ ] **Step 3 : implémenter** `fold_predictions`, `fiabilite`, `c_scores_backtest`, `TARGETS`, `MEASURE_LABELS` dans `lissage.py`. Prévision SES de o+1 = niveau final ; Holt = `holt_forecast(..., h=1)` ; croissance = prévision − `P[o]`.

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → tout PASS.

- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "lissage : fiabilité indicative sur les plis 2024-2026 (H-37)"`

---

### Task 3 : table de production du lissage et positions

**Files :** Modify `eustrat/forecast/lissage.py` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Consumes : Task 1 ; `coverage.POSITION_LABELS`, `coverage.trend_label`.
- Produces : `lissage_table(P: pd.DataFrame, params: dict, fc_c: pd.DataFrame, names: dict[str, str]) -> pd.DataFrame`, `fc_c` = `forecast.parquet` filtré sur `horizon == "2027-2028"`. Colonnes, dans cet ordre :
  `priority_id, priority_name_fr, annees_financees, statut, niveau_lisse_meur, ses_2027_meur, holt_2027_meur, holt_2028_meur, mention_2028, score_holt, position, position_C`.
  - `statut` : `"prévue"` ou `HISTORIQUE_COURT` (constante définie dans `lissage.py`, réexportée par `exploratoire`).
  - Montants en M€ = `max(0, expm1(valeur log))` : niveau lissé = niveau Holt 2026, SES 2027, Holt 2027 (h = 1), Holt 2028 (h = 2). NaN pour les « historique trop court ».
  - `mention_2028` = `MENTION_HORIZON2` si prévue, sinon vide.
  - `score_holt` = Holt 2027 − y_2026 (échelle log, non borné).
  - `position` : rang `score_holt` parmi les prévues, ordre stable (lignes triées par `priority_id`, `rank(method="first")`), `q = floor((rang − 1) · 4 / n)` ; q = 3 → `POSITION_LABELS["forte hausse"]`, 2 → `["hausse"]`, 1 → `["stable"]`, 0 → `["baisse"]`. Vide si non prévue.
  - `position_C` : `trend_label(tendance, appels_annee_suivante_publies)` de `fc_c` ; `"non classée par C"` si absente ou tendance vide.
  - Toutes les priorités de `P` (P construit sur l'index de la taxonomie, Task 6) ; tri par `priority_id`.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def _P(rows):  # rows: {pid: [y2021..y2026] en M€}
    from eustrat.forecast.lissage import panel_from
    return panel_from({2021 + t: pd.Series({k: v[t] * 1e6 for k, v in rows.items()}) for t in range(6)})

def _fc(pids):
    return pd.DataFrame({"priority_id": pids, "tendance": "stable", "appels_annee_suivante_publies": True})

def test_lissage_annees_a_zero():
    from eustrat.forecast.lissage import lissage_table, tune, eligible
    P = _P({"A": [9, 6, 3, 1, 0, 0], "B": [1, 2, 3, 4, 5, 6], "C": [2, 2, 2, 2, 2, 2], "D": [5, 0, 5, 0, 5, 0]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(list("ABCD")), {}).set_index("priority_id")
    assert (t.statut == "prévue").all() and t.annees_financees["A"] == 4
    assert (t[["ses_2027_meur", "holt_2027_meur", "holt_2028_meur"]] >= 0).all().all()
    assert np.isfinite(t.score_holt).all()

def test_lissage_historique_court():
    from eustrat.forecast.lissage import lissage_table, tune, eligible, HISTORIQUE_COURT
    P = _P({"A": [1, 2, 3, 4, 5, 6], "B": [0, 0, 0, 0, 1, 2], "Z": [0] * 6, "C": [3, 3, 3, 3, 3, 3],
            "D": [1, 1, 1, 1, 1, 1]})
    t = lissage_table(P, tune(P.loc[eligible(P, 2026)].to_numpy()), _fc(["A"]), {}).set_index("priority_id")
    assert t.loc[["B", "Z"], "statut"].eq(HISTORIQUE_COURT).all()
    assert t.loc[["B", "Z"], ["holt_2027_meur", "score_holt"]].isna().all().all()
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
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -k "lissage_ or positions" -q` → FAIL (`ImportError: lissage_table`).

- [ ] **Step 3 : implémenter** `lissage_table` et la constante `HISTORIQUE_COURT = "historique trop court"`, `MENTION_HORIZON2 = "horizon deux ans : plus incertain"` dans `lissage.py`.

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → tout PASS.

- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "lissage : table de production et positions H-35 (H-37)"`

---

### Task 4 : variables par entreprise, k-moyennes et silhouette

**Files :** Create `eustrat/forecast/groupes.py` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Consumes : `segments.UE13`, `segments.habitues` (dans Task 6 seulement).
- Produces :
  - `VARIABLES = ["log_projets", "log_montant", "n_priorites", "part_bien_placees", "pme", "ue13", "nouveau"]`
  - `company_features(cp: pd.DataFrame, co: pd.DataFrame, old: set[str], bien_placees: set[str]) -> pd.DataFrame` : index `pic` (usage interne, jamais publié), colonnes brutes `n_projets, montant_eur, n_priorites, montant_aligne_eur, montant_bien_place_eur` + `VARIABLES`.
  - `standardize(F: pd.DataFrame) -> np.ndarray` : `(x − moyenne) / écart-type (ddof=0)` sur `VARIABLES` ; colonne constante → 0.
  - `kmeans(X: np.ndarray, k: int, n_init: int = 20, seed: int = SEED) -> tuple[np.ndarray, float]` : (étiquettes, inertie du meilleur départ).
  - `silhouette(X: np.ndarray, labels: np.ndarray, sample: int = 3000, seed: int = SEED) -> float`
  - `choose_k(X: np.ndarray, ks=(3, 4, 5, 6)) -> tuple[int, np.ndarray, dict[int, float]]` : (k retenu, étiquettes, silhouettes par k).
  - `SEED = 20261213`

Définition des variables (décisions à confirmer, voir Questions) :
- Univers : `pic` ayant au moins une ligne `signal == "activité"` dans `cp`, présents dans `co`, `natural_person` faux.
- `n_projets` = `co.n_projects` (projets distincts ; la somme des `n_projects` de `cp` compte un projet une fois par priorité) ; `log_projets = log1p(n_projets)`.
- `montant_eur` = `co.eu_contribution_eur` ; `log_montant = log1p(montant_eur)`.
- `n_priorites` = nombre de `priority_id` distincts en « activité ».
- `part_bien_placees` = somme `eur` « activité » sur `bien_placees` / somme `eur` « activité » ; 0 si le dénominateur est nul. `bien_placees` = priorités dont la `tendance` de C (horizon 2027-2028) est « forte hausse » ou « hausse » (libellés « très bien placée », « mieux placée »).
- `pme` = `co.sme` (absent → 0) ; `ue13` = `country ∈ UE13` ; `nouveau` = `pic ∉ old`.

Algorithmes :
- `kmeans` : `rng = np.random.default_rng(seed)` créé une fois ; 20 départs k-means++ ; Lloyd jusqu'à étiquettes inchangées (max 100 itérations) ; centre vide → remplacé par le point le plus éloigné de son centre ; meilleur départ = plus petite inertie (premier en cas d'égalité). Étiquettes renumérotées par effectif décroissant puis plus petit indice de point.
- `silhouette` : si n > `sample`, indices `default_rng(seed).choice(n, sample, replace=False)` ; distances euclidiennes ; `a` = distance moyenne aux autres membres du groupe, `b` = plus petite distance moyenne à un autre groupe ; `s = (b − a)/max(a, b)`, 0 pour un groupe d'un seul point de l'échantillon ; moyenne.
- `choose_k` : meilleure silhouette, égalité → plus petit k.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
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
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -k "features or kmeans or silhouette or choose_k" -q` → FAIL (`ModuleNotFoundError: eustrat.forecast.groupes`).

- [ ] **Step 3 : implémenter** les fonctions de l'Interface dans `eustrat/forecast/groupes.py` (docstring : exploratoire, aucune entreprise nommée, aucun PIC en sortie).

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → tout PASS.

- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "groupes : variables d'entreprise, k-moyennes et silhouette (H-37)"`

---

### Task 5 : profils, nommage par règles, fusion des petits groupes

**Files :** Modify `eustrat/forecast/groupes.py` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Consumes : `company_features`, `VARIABLES` (Task 4).
- Produces :
  - `MIN_GROUPE = 10`, `AUTRES = "autres"`
  - `nom_groupe(g: dict, ref: dict) -> str`
  - `group_table(F: pd.DataFrame, labels: np.ndarray, cp_act: pd.DataFrame, bien_placees: set[str], names: dict[str, str]) -> tuple[pd.DataFrame, dict]` ; `cp_act` = lignes « activité » de `cp` restreintes à `F.index`. Renvoie la table et `{"entreprises_non_publiees": int, "groupes_fusionnes": int}`.
  - Colonnes : `groupe, effectif, mediane_n_projets, mediane_montant_eur, mediane_n_priorites, mediane_part_bien_placees, part_pme, part_ue13, part_nouveaux, priorites_principales, part_montant_bien_placees`. Aucune colonne `pic`/`name`.

Règles :
- Fusion : tout groupe d'effectif < `MIN_GROUPE` rejoint `AUTRES` ; si `AUTRES` a moins de `MIN_GROUPE` entreprises, il n'est pas publié et ses entreprises sont comptées dans `entreprises_non_publiees`. `AUTRES` en dernière ligne ; les autres par effectif décroissant.
- `priorites_principales` : 5 priorités au plus, rangées par part du groupe dans l'`eur` « activité » de la priorité (somme groupe / somme toutes entreprises de `F`), puis `eur` du groupe décroissant, puis `priority_id` ; priorités à total nul exclues ; texte `"P012 Nom ; P034 Nom"` (`names.get(pid, "")`, sans nom → identifiant seul).
- `part_montant_bien_placees` = `eur` du groupe sur `bien_placees` / `eur` du groupe (0 si nul).
- `nom_groupe` (ref = mêmes statistiques sur l'ensemble des entreprises, plus `p75_n_projets`, `p75_n_priorites`), qualificatifs joints par « , » :
  1. `"PME"` si `part_pme ≥ 0,5`, sinon `"Entreprises hors PME"` ; suivi de `" primo-accédantes"` si `part_nouveaux ≥ 0,5`, sinon `" habituées"` ;
  2. `"surtout UE-13"` si `part_ue13 ≥ 0,5` ;
  3. `"peu de projets"` si `mediane_n_projets < ref["mediane_n_projets"]`, `"nombreux projets"` si `> ref["p75_n_projets"]` ;
  4. `"nombreuses priorités"` si `mediane_n_priorites > ref["p75_n_priorites"]` ;
  5. `"montant surtout dans les priorités bien placées par C"` si `part_montant_bien_placees ≥ ref["part_montant_bien_placees"] + 0,10`.
  Deux groupes de même nom : suffixe `" (groupe 2)"`, `" (groupe 3)"` au moins nombreux.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
REF = {"mediane_n_projets": 4, "p75_n_projets": 6, "p75_n_priorites": 5, "part_montant_bien_placees": 0.4}

def test_nom_groupe_regles():
    from eustrat.forecast.groupes import nom_groupe
    g = {"part_pme": 0.8, "part_nouveaux": 0.7, "part_ue13": 0.1, "mediane_n_projets": 2,
         "mediane_n_priorites": 2, "part_montant_bien_placees": 0.42}
    assert nom_groupe(g, REF) == "PME primo-accédantes, peu de projets"
    g2 = {**g, "part_pme": 0.2, "part_nouveaux": 0.1, "part_ue13": 0.6, "mediane_n_projets": 9,
          "mediane_n_priorites": 8, "part_montant_bien_placees": 0.6}
    assert nom_groupe(g2, REF) == ("Entreprises hors PME habituées, surtout UE-13, nombreux projets, "
                                   "nombreuses priorités, montant surtout dans les priorités bien placées par C")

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
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -k "nom_groupe or fusion or top5" -q` → FAIL (`ImportError`).

- [ ] **Step 3 : implémenter** `nom_groupe`, `group_table` dans `groupes.py` ; `group_table` calcule `ref` sur tout `F` et appelle `nom_groupe` pour chaque groupe publié (sauf `AUTRES`).

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → tout PASS.

- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "groupes : profils, noms par règles, fusion sous 10 entreprises (H-37)"`

---

### Task 6 : assemblage, CLI, CSV d'export, H-37 et exécution

**Files :** Create `eustrat/forecast/exploratoire.py` ; Modify `eustrat/cli.py`, `docs/HYPOTHESES.md` ; Test `tests/test_exploratoire.py`

**Interfaces :**
- Consumes : Tasks 1 à 5 ; `segments.habitues`, `coverage.POSITION_LABELS`.
- Produces :
  - `MENTION_EXPLORATOIRE`, `MENTION_CAUSALITE` (texte exact des Global Constraints) ; réexporte `MENTION_HORIZON2`, `HISTORIQUE_COURT`.
  - `protected(version: str) -> list[Path]` : `RESULTS/"forecast"/"backtest.json"`, `RESULTS/"forecast"/"VALIDATED"`, `RESULTS/"forecast"/version/"forecast.parquet"`, `.../"meta.json"`, calculés à l'appel à partir du `RESULTS` du module (les tests le remplacent).
  - `fingerprints(paths) -> dict[str, str]` (sha256 tronqué à 16 ; `"absent"` pour un fichier manquant).
  - `build(run, version: str, c_scores=None, inputs=None) -> dict` (n'utilise de `run` que `run.id`) : écrit dans `RESULTS/"forecast"/version` : `lissage.parquet`, `lissage.csv`, `lissage_fiabilite.csv`, `groupes_entreprises.parquet`, `groupes_entreprises.csv`, `lissage_meta.json` ; renvoie `{"lissage": df, "groupes": df, "fiabilite": df, "meta": dict}`. `inputs` (tests) : dict `{"P", "fc", "cp", "co", "old", "names"}` qui remplace la lecture disque.
  - `HEADERS_LISSAGE`, `HEADERS_GROUPES`, `HEADERS_FIABILITE` : `{colonne: en-tête français}` pour les CSV (ex. `"position": "Position (lissage de Holt)"`, `"position_C": "Position selon C"`, `"holt_2028_meur": "Holt 2028 (M€)"`, `"mention_exploratoire": "Mention"`).

Déroulé de `build` :
1. `fingerprints(protected(version))` avant ; refuser (`RuntimeError`) si `forecast.parquet` de la version manque.
2. Entrées : taxonomie `RESULTS/"taxonomy"/"v1"/"taxonomy.json"` (`name_fr`) ; `P = lissage.panel(index=ids de la taxonomie)` ; `fc` = `forecast.parquet` ; `cp`, `co` = `results/q2/v1/company_priorities.parquet`, `companies_summary.parquet` (colonnes `pic, country, sme, natural_person, n_projects, eu_contribution_eur`) ; `old = habitues()`.
3. Lissage : `params = tune(P.loc[eligible(P, 2026)].to_numpy())` ; `lissage_table(...)` ; `fiabilite(P, c_scores or c_scores_backtest)`.
4. Groupes : `bien_placees` = `fc[(fc.horizon == "2027-2028") & fc.tendance.isin(["forte hausse", "hausse"])].priority_id` ; `company_features` → `standardize` → `choose_k` → `group_table`.
5. Colonnes `mention_exploratoire` et `mention_causalite` ajoutées à `lissage` et `groupes` ; parquet + CSV (`HEADERS_*`, `utf-8-sig`) ; meta : paramètres, plis et plis omis, k retenu, silhouettes, effectif total, `entreprises_non_publiees`, mentions, `empreintes`, `run_id`, date. Aucun total de montant.
6. `fingerprints(protected(version))` après : `RuntimeError` si une empreinte diffère.

CLI : `def cmd_forecast_lissage(args)` (même forme que `cmd_forecast` : `with run("forecast-lissage") as r`, `version = args.version or results_version()`, affiche k retenu, effectifs, moyennes de fiabilité) ; `sub.add_parser("forecast-lissage", help="exploratoire : lissage SES/Holt et groupes d'entreprises (H-37)")` avec `--version`.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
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
```

  Note : dans `test_build_sorties_propres`, si une clé de colonne du meta contient « total » (ex. `effectif_total`), la renommer (`effectif_entreprises`) plutôt que d'affaiblir le test.

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_exploratoire.py -k "build or cli" -q` → FAIL (`ModuleNotFoundError: eustrat.forecast.exploratoire`).

- [ ] **Step 3 : implémenter** `exploratoire.py` et la commande CLI ; dans `cmd_forecast_lissage`, garder la sortie console tolérante à des tables vides (le test CLI les fournit vides).

- [ ] **Step 4 : vérifier** — `uv run pytest tests/test_exploratoire.py -q` → tout PASS ; `uv run pytest -q` → 204 + nouveaux, tous verts.

- [ ] **Step 5 : ajouter H-37** dans `docs/HYPOTHESES.md`, ligne de tableau juste après H-36, sur le modèle des lignes H-35/H-36 :

  `| H-37 | Module exploratoire lissage et groupes (s'ajoute à H-33 à H-36, sans les modifier ; C, backtest.json, VALIDATED et forecast.parquet inchangés). (1) Lissage : y = log1p(aides déclinées/1e6) par priorité, 2021-2026, 0 les années sans aide ; SES et Holt amorti (niveau initial y_2021, tendance initiale y_2022 − y_2021), paramètres communs réglés par grille (α, β de 0,1 à 0,9 ; φ ∈ {0,8 ; 0,9 ; 0,98}) sur la somme des erreurs à un pas ; prévision 2027 et 2028 (« horizon deux ans : plus incertain ») pour les priorités financées au moins 3 années, les autres « historique trop court » ; position = quartile de Holt 2027 − y_2026, libellés H-35, position de C à côté. Fiabilité indicative sur les plis de H-32/H-33 (mêmes mesures et références, paramètres réglés sur les années antérieures), plis à moins de 3 points omis : <cibles calculées et omises, recopiées du meta>. (2) Groupes : entreprises (personnes morales) ayant un lien « activité » en Q2 v1, 7 variables centrées-réduites, k-moyennes (k de 3 à 6, 20 départs, graine 20261213), k retenu par silhouette (échantillon de 3 000) : <k et silhouette du meta>, noms par règles écrites, groupes de moins de 10 entreprises fusionnés dans « autres ». Aucun total prévu, aucune entreprise nommée. Mentions : « exploratoire : non retenu par le test d'adoption » ; « un score n'établit pas de lien de cause à effet ; fiabilité non vérifiée par des humains ». | proposée le 13/12/2026, exécutée le <date du run> | Choix « Module exploratoire à part », « Annuel, Holt amorti » et « Groupes par profil d'activité » du 13/12/2026 ; spec docs/superpowers/specs/2026-12-13-lissage-holt-segmentation-design.md. |`

  Les `<…>` sont remplis à l'étape 6 avec les valeurs réelles du meta.

- [ ] **Step 6 : exécuter sur les données réelles et vérifier**

```bash
sha256sum results/forecast/backtest.json results/forecast/VALIDATED results/forecast/2026-12/forecast.parquet results/forecast/2026-12/meta.json > /tmp/avant.sha
uv run python -m eustrat forecast-lissage --version 2026-12
sha256sum -c /tmp/avant.sha
sha256sum results/forecast/backtest.json | cut -c1-16
uv run pytest -q
```

  Attendu : la commande affiche k retenu et effectifs ; `sha256sum -c` → 4 × `OK` ; empreinte `f7e401040caddb83` ; tous les tests verts. Contrôles manuels : `lissage.csv` a une ligne par priorité de la taxonomie, environ 75 « prévue » ; `groupes_entreprises.csv` n'a aucun effectif < 10 ; `grep -iE "hauss|baiss" results/forecast/2026-12/{lissage,groupes_entreprises}.csv` ne renvoie rien. Compléter les `<…>` de H-37.

- [ ] **Step 7 : Commit (orchestrateur)** — `git add eustrat/forecast/exploratoire.py eustrat/cli.py docs/HYPOTHESES.md tests/test_exploratoire.py results/forecast/2026-12/lissage* results/forecast/2026-12/groupes_entreprises.* && git commit -m "exploratoire : CLI forecast-lissage, sorties et H-37"`

---

## Questions et incohérences relevées dans la spec (non modifiée)

1. **Statut** : l'en-tête dit « proposée le 13/12/2026, en attente d'approbation » alors que la spec est donnée comme approuvée.
2. **Plis de la fiabilité** : « cibles 2023 à 2026 » et « plis à moins de 3 points d'historique (cible 2022) omis » se contredisent : à l'origine 2022 (cible 2023), l'historique n'a que 2 points (2021, 2022) et aucune priorité ne peut avoir 3 années financées. Le plan applique la règle des 3 points : cible 2023 omise et signalée, plis calculés 2024, 2025, 2026.
3. **Position « très bien placée »** : dans C, le quartile supérieur ne devient « très bien placée » que si la croissance prévue dépasse 25 % (en 2026-12, aucune priorité de C ne l'est). Le plan associe un libellé H-35 à chaque quartile de Holt, sans seuil ; les deux colonnes de position ne sont donc pas tout à fait comparables.
4. **Variables 1, 2 et 4** : « nombre de projets » et « montant reçu » ne précisent pas la source. Le plan prend `companies_summary.n_projects` (la somme des `n_projects` de `company_priorities` compte un projet plusieurs fois pour 89 % des entreprises) et `eu_contribution_eur`, et la part « bien placées » sur le montant des liens « activité ». 2 312 entreprises ont un lien « activité » à 0 € : leur part vaut 0.
5. **Seuil de 10 entreprises** : § 3 dit « groupes de moins de 10 entreprises non publiés », § 5 dit « fusionnés dans autres ». Le plan fusionne, puis ne publie pas « autres » s'il reste sous 10.
6. **Fiabilité publiée où ?** § 6 ne liste que `lissage` et `groupes_entreprises`. Le plan ajoute `lissage_fiabilite.csv` et `lissage_meta.json` pour que la plateforme montre la fiabilité à côté de C.
7. **Comparaison avec C** : C et les références sont recalculés sur la base de chaque pli (priorités financées en o ET prévisibles), et non repris de `backtest.json` (base complète), pour comparer sur les mêmes priorités. C est relu via `backtest._sig` (lecture seule, signaux recalculés).
8. Le chiffre « 56 à 80 priorités financées selon l'année » vaut 56 à 77 sur les données actuelles (2021 : 71, 2022 : 77, 2023 : 67, 2024 : 56, 2025 : 75, 2026 : 72).
9. Le plan n'ajoute pas les tables à `eustrat/export.py` (classeur Excel) : la spec parle de « CSV d'export » et l'orchestrateur publie la plateforme. À ajouter dans un lot ultérieur si le classeur doit les contenir.
