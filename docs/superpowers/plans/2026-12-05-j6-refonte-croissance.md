# J6 — Refonte du modèle de croissance : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline) — chaque étape en TDD
> (superpowers:test-driven-development). Steps use checkbox (`- [ ]`) syntax.

**Goal:** prévoir la croissance à un an par priorité, la comparer à trois références naïves sur des plis
glissants, et n'afficher tendances et montants prévus que si le modèle retenu bat les références sur 2026.

**Architecture:** `models.py` gagne la cible de croissance, les références et les métriques de croissance ;
`backtest.py` passe à des plis glissants et écrit une règle d'affichage avant de lire 2026 ; `run.py`, la page,
la note et l'export lisent le drapeau `tendances_affichees`.

**Tech Stack:** Python, pandas, scikit-learn, Streamlit, pytest (`uv run pytest -q`, 115 tests verts au départ).

**Spec:** `docs/superpowers/specs/2026-12-05-j6-refonte-croissance-design.md` (approuvée).

## Global Constraints
- Données de 2026 lues uniquement après l'écriture de `regle_affichage` dans le résultat du backtest.
- `check_inputs()` (entrées historiques non vides, empreintes) reste appelé en premier.
- Aucun chiffre écrit en dur dans la note (faits `{F:id}`, `check()`).
- Mention obligatoire : un score n'établit pas de lien de cause à effet ; fiabilité non vérifiée par des humains.
- Aucune donnée sur des personnes physiques ; aucune entreprise nommée.
- Ancien `results/forecast/backtest.json` (asof 2023) archivé en `results/forecast/backtest_2023.json`.

## Review Focus
- Pli sans croissance passée disponible (o = 2021 : pas de cible 2020) → pli exclu des références (b) et (c),
  ou pli entier exclu ; jamais une croissance passée inventée à 0.
- Priorités sans financement en o → hors des mesures de croissance (comptées dans `n_base`).
- Égalités de rang (références « stabilité ») → corrélation 0, précision top 20 au niveau du hasard
  attendu, sans erreur.
- Drapeau `tendances_affichees` faux → aucun montant prévu ni étiquette de tendance dans page, note, export.
- Ordre de lecture : un espion sur `target` prouve que 2026 est lu après `regle_affichage`.

---

### Task 1 : cible, références et métriques de croissance (`eustrat/forecast/models.py`)
**Interfaces produites :**
- `growth(o: int) -> pd.Series` : `log1p(target(o+1)/1e6) − log1p(target(o)/1e6)` sur les priorités avec
  `target(o) > 0`.
- `past_growth(o: int) -> pd.Series | None` : croissance de o−1 à o ; `None` si `target(o-1)` est vide
  (aucune donnée cette année-là).
- `baselines(o: int, index) -> dict[str, pd.Series]` : `stabilite` (zéros), `prolongement` (past_growth),
  `retour_moyenne` (−past_growth) ; les deux dernières absentes si `past_growth` est `None`.
- `growth_metrics(pred: pd.Series, real: pd.Series) -> dict` : `spearman_croissance`,
  `precision_top20_hausse` (k = min(20, n)), `tendance_exacte` (quartiles de rang de pred et real, égalités
  par ordre stable), `n_base`.
- [ ] Tests `test_growth_target_one_year`, `test_past_growth_none_without_data`, `test_baselines_keys`,
  `test_growth_metrics_ties_no_error` (pred constant → spearman 0, pas d'exception). RED puis code puis GREEN.

### Task 2 : modèles réglés sur la croissance
- A : `tune_a` réglé pour maximiser la moyenne de `spearman_croissance` sur les plis (signature
  `tune_a_growth(folds: list[tuple[pd.DataFrame, pd.Series]]) -> dict`).
- B : `fit_b_growth(panel) -> (model, alpha)`, Ridge sur `FEATURES + ["croissance_passee"]`, alpha par
  GroupKFold par domaine (comme `fit_b`) ; les lignes sans croissance passée sont exclues de B.
- A+B : moyenne des rangs.
- [ ] Tests `test_tune_a_growth_uses_all_folds`, `test_fit_b_growth_uses_past_growth`. RED → GREEN.

### Task 3 : backtest glissant (`eustrat/forecast/backtest.py`)
- Plis de réglage o ∈ {2021, 2022, 2023, 2024}, signaux `_sig(f"{o}-12-31")`, cible `growth(o)` ; mesure
  o = 2025.
- Pour chaque modèle et chaque référence, métriques par pli et moyenne ; choix du modèle : meilleure moyenne de
  `spearman_croissance`, puis `precision_top20_hausse`.
- Écrire `regle_affichage` (texte et seuils) AVANT de lire `target(2026)`. Le modèle retenu doit battre
  chacune des trois références sur chacune des trois mesures, et `tendance_exacte > 0.25`.
- Résultat :
  - `tendances_affichees: bool`, `plis`, `references`, `mesure_2026` (modèles et références),
    `modele_retenu`, `choix_du_modele` ;
  - `entrees` (check_inputs), `poids_A`, `alpha_B`, `coefficients_B`.
  - Les fourchettes relatives et le retrait vers la médiane sont recalculés sur les plis de réglage.
- Archiver l'ancien fichier en `backtest_2023.json` s'il est au format asof 2023.
- [ ] Tests :
  - `test_rule_written_before_2026` : espion sur `target`, qui doit lever si 2026 est lu avant que la règle
    existe ;
  - `test_display_flag_requires_beating_all_baselines` ;
  - `test_fold_without_past_growth_skips_naive_baselines`.
  - RED → GREEN. Adapter les tests existants du backtest asof 2023, et ledger chaque test retiré ou réécrit.

### Task 4 : prévision (`eustrat/forecast/run.py`)
- Le modèle retenu prédit la croissance à partir de l'asof réel, et `croissance_passee` = croissance de l'année
  N−1 à N.
- Si `tendances_affichees` est faux :
  - `tendance` = "non affichée", `croissance`, `budget_central`, `budget_bas` et `budget_haut` = NaN ;
  - `budget_actuel` = aides des 12 derniers mois ;
  - le score de la matrice est le rang de (aides actuelles + appels programmés connus), libellé dans meta.
- `meta.json` : `tendances_affichees`, `regle_affichage`, références 2026.
- [ ] Tests `test_forecast_hides_trends_when_flag_false`, `test_forecast_shows_trends_when_flag_true`.
  RED → GREEN.

### Task 5 : page, note, export
- Page :
  - l'encadré « Lire avant d'utiliser » montre un petit tableau modèle et références sur 2026 (3 mesures) ;
  - si le drapeau est faux, les colonnes Tendance et Montants prévus sont absentes, et un message dit que la
    tendance n'est pas affichée parce qu'elle ne bat pas les prévisions naïves ;
  - l'axe de la matrice est libellé « Aides actuelles et programmées ».
- Note : section Fiabilité avec le modèle et les références (faits tracés) ; si le drapeau est faux, aucune
  tendance ni montant prévu, et le classement est présenté par aides actuelles.
- Export : mêmes colonnes masquées.
- [ ] Tests `test_page_hides_trend_columns_when_flag_false`, `test_note_no_trend_when_flag_false`,
  `test_export_hides_predicted_amounts`. RED → GREEN.

### Task 6 : documentation et exécution
- `docs/HYPOTHESES.md` : H-32 (plis, références, règle d'affichage, mesure à un an).
- Chaîne : `forecast-backtest`, `forecast` (version de results/CURRENT), `forecast-note`. Rapporter tous les
  chiffres de `backtest.json` tels quels, même mauvais.
- Suite complète verte.
