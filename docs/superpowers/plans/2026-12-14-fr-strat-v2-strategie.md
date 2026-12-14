# fr-strat v2 : stratégie 2027-2029, appels à projets, ML et aide multicritère — avenant au plan

> **Pour les agents :** cet avenant **remplace les Tasks 7 à 13** de `2026-12-14-fr-strat.md` (les Tasks 1 à 6
> sont faites). Les « Global Constraints » et « Review Focus » du plan d'origine restent en vigueur. Steps en
> cases à cocher (`- [ ]`). Planifié par le contrôleur, implémenté par des sous-agents.

**Demande du commanditaire (14/12/2026).** La plateforme Strat-Fr doit :
1. être reliée à la plateforme de collecte ;
2. donner une vision globale de la stratégie à adopter pour les 3 prochaines années ;
3. prévoir les **appels à projets (AAP)** et les **activités** (secteurs) qui seront financés, par des méthodes
   de **machine learning** et d'**aide à la décision multicritère** adaptées, pour la meilleure précision ;
4. tout justifier ;
5. présenter les résultats sous forme de **tableau de bord**.

## Décisions de conception (contrôleur), avec leur justification

| # | Décision | Pourquoi |
|---|---|---|
| D1 | Tableau de bord **HTML autonome** généré (même chaîne que `frstrat/collecte/tableau.py`), publié en artefact privé, relié dans les deux sens au tableau de collecte. Remplace Streamlit (ancienne Task 11). | Consultable sans serveur, au même endroit que la collecte, même identité visuelle ; Streamlit exigerait un serveur qui tourne. |
| D2 | **Lien avec la collecte** : la stratégie ne lit les données que par `frstrat.collecte.lecture` ; chaque résultat porte la **version de collecte** (AAAA-Sss) dont il vient ; la chaîne stratégie s'exécute **chaque semaine juste après la collecte** (`scripts/hebdo_fr.sh`). Si la collecte a échoué, la stratégie garde sa version précédente. | « Toujours à l'écoute du marché » : une prévision recalculée chaque semaine ; traçabilité de chaque chiffre jusqu'au fichier brut. Volume petit : le recalcul complet prend quelques minutes. |
| D3 | **Pas de modèle publié s'il ne bat pas une référence naïve** au test sur le passé (persistance et croissance moyenne). Sinon on affiche la référence et on le dit. | « Max de précision » se mesure : un modèle complexe sur 5 ans de données peut faire pire qu'une règle simple. |
| D4 | **Sélection de modèle par test glissant dans le temps** (*rolling origin*) : candidats = références naïves, grille A, ridge, gradient boosting peu profond (`HistGradientBoostingRegressor/Classifier`, profondeur ≤ 3, contraintes monotones quand le sens est connu), régression logistique ; empilement (*stacking*) seulement s'il bat le meilleur modèle seul. | Peu d'années → validation temporelle obligatoire (pas de validation aléatoire, qui fuirait le futur) ; modèles régularisés et peu profonds contre le sur-apprentissage. |
| D5 | **Incertitude par prédiction conforme** (*split conformal*, résidus du test glissant) pour les montants ; probabilités **calibrées** (Platt ou isotone selon la taille, par validation temporelle). | Intervalle à couverture vérifiable, sans hypothèse de loi ; une probabilité de 70 % doit se réaliser ~70 % du temps. |
| D6 | **Explications** : rapports de cotes (logistique), importance par permutation et dépendance partielle (gradient boosting), contributions des critères (multicritère). | « Tout doit être justifié » : chaque suggestion montre ce qui la porte. |
| D7 | **AAP** : table `aap` (une ligne par édition d'appel). Sources dans l'ordre : catalogues officiels avec dates (appels UE d'eu-strat `calls_summary`, catalogues régionaux sur data.gouv, ANR…), puis **éditions déduites** des vagues de dates d'octroi d'un dispositif (marquées `deduite`). Prévision = **récurrence** d'un appel connu (probabilité d'une nouvelle édition par année, fenêtre d'ouverture probable, enveloppe). Un appel jamais vu n'est pas prévisible, et c'est écrit. | Un AAP se répète le plus souvent (vagues annuelles, programmes pluriannuels) ; prévoir un appel inédit relèverait de l'invention. |
| D8 | **Aide multicritère** : poids par **AHP** (comparaisons par paires dans `config/fr/mcda.yaml`, ratio de cohérence < 0,10 exigé), contrôlés par les **poids d'entropie** (objectifs) ; classement principal par **PROMETHEE II**, contrôle par **TOPSIS** ; **robustesse** par Monte Carlo (poids tirés autour des poids AHP + critères tirés dans leurs intervalles) → probabilité d'être dans le top 10 (« robuste » si ≥ 0,7). | AHP rend explicites et vérifiables les préférences du cabinet ; PROMETHEE II gère des critères d'unités différentes et limite la compensation (une forte croissance ne rachète pas une fiabilité nulle) ; TOPSIS et l'entropie sont des contre-vérifications ; Monte Carlo montre si le classement tient quand les hypothèses bougent. |
| D9 | **Feuille de route 2027-2029** produite de façon déterministe à partir des prévisions et du classement multicritère ; un texte rédigé par modèle de langage reste optionnel et ne cite que des faits vérifiés (ancienne Task 12). | Une stratégie reproductible et vérifiable ; pas de phrase qui ne s'appuie sur un chiffre. |
| D10 | **Fiche justification** pour tout élément affiché : sources et version de collecte, modèle retenu et pourquoi, fiabilité mesurée, variables qui pèsent, critères qui pèsent, hypothèses HF concernées. | Exigence « tout justifié », réutilisée par le tableau de bord et les exports. |

**Limites assumées (à afficher dans « Méthode ») :** 5 années d'historique (2022-2026, 2026 incomplète) ;
signaux budget (84 % NA) et réglementation (100 % NA) peu renseignés à ce jour ; cible `aides` sans les
personnes physiques ; les AAP régionaux couvrent seulement les régions qui publient leur catalogue.

## Organisation des résultats

`results/fr/<version>/` avec `version = AAAA-Sss` (semaine de la collecte utilisée), `results/fr/CURRENT`,
`meta.json` (version de collecte, sha des entrées, date, modèles retenus). Les tables : `backtest.json`,
`modeles.json`, `forecast_dispositifs.parquet`, `forecast_cellules.parquet`, `forecast_aap.parquet`,
`correlations.parquet`, `scenarios.parquet`, `accessibilite.parquet`, `mcda.parquet`, `mcda_robustesse.parquet`,
`feuille_de_route.parquet`, `justifications.json`.

---

### Task 7 : Banc de test temporel, références naïves et modèle A

**Files:** Create `frstrat/forecast/__init__.py`, `frstrat/forecast/backtest.py`, `frstrat/forecast/baselines.py`,
`frstrat/forecast/grid.py`, `config/fr/forecast.yaml` ; Test `tests/fr/test_forecast.py`.

- `backtest.origins(panel_builder, annees_cible)` : test glissant ; pour chaque année cible T (2024, 2025, et 2026
  seulement si complète), panel construit à `as_of = 31/12/(T−1)`, apprentissage sur les années ≤ T−1, mesure
  sur T. Aucune information datée après `as_of` (réutilise `panel.build(..., as_of)`).
- `baselines` : `persistance` (montant T = montant T−1), `croissance_moyenne` (moyenne géométrique des taux des
  années complètes), `zero` pour les probabilités = fréquence historique.
- `grid` : interfaces de l'ancienne Task 7 (score pondéré, `a`, fourchette, `tendance`, `confiance`, `teste`),
  avec poids et `a` réglés sur les origines du test glissant (et non sur une seule année).
- Métriques communes (`backtest.metriques`) : erreur relative médiane (MdAPE) et MASE sur les montants, Spearman
  sur la croissance, précision du top 10 en hausse, exactitude de la tendance, couverture d'intervalle ; AUC,
  Brier, calibration pour les probabilités.
- [ ] Tests : `test_origins_respect_as_of`, `test_backtest_skips_incomplete_target`, `test_baselines`,
  `test_score_redistributes_na_weight`, `test_tendance_thresholds`, `test_forecast_new_dispositif_untested`,
  `test_backtest_recovers_known_weights`, `test_mase_definition`.
- [ ] FAIL → implémenter → PASS ; exécution réelle (résumé des métriques A contre références) ; commit.

### Task 8 : Modèles ML, sélection et incertitude (dispositifs et cellules domaine × profil)

**Files:** Create `frstrat/forecast/features.py`, `frstrat/forecast/cells.py`, `frstrat/forecast/correlations.py`,
`frstrat/forecast/models.py`, `frstrat/forecast/selection.py`, `frstrat/forecast/conformal.py`,
`frstrat/forecast/explain.py`, `frstrat/forecast/run.py` ; Test `tests/fr/test_models.py`, `tests/fr/test_logit.py`.

- **Dispositifs (montant annuel, régression)** : candidats `persistance`, `croissance_moyenne`, `grille_A`,
  `ridge` (log1p montant, variables = retards, pente, signaux du panel), `gbm` (`HistGradientBoostingRegressor`,
  `max_depth ≤ 3`, `min_samples_leaf ≥ 5`, contraintes monotones : +1 sur `s_budget` et `s_tendance`).
- **Cellules famille × section NAF × catégorie (semestre, classification)** : tout l'ancien Task 8 (cibles
  `y_finance`, `y_hausse`, corrélations point-bisériale / AUC univariée / Spearman / VIF, rapports de cotes,
  probabilités annuelles = 1 − Π(1 − p_semestre), suggestions « Forte probabilité » / « Probable ») + candidat
  `gbm_clf` (`HistGradientBoostingClassifier`, même bornes) ; calibration (`CalibratedClassifierCV`, Platt si
  < 1000 exemples, sinon isotone, découpage temporel).
- **Activités** : agrégat des cellules par section NAF (et division NAF quand ≥ 30 aides), probabilité et montant
  prévus par activité, pour répondre à « quelles activités seront financées ».
- `selection.choisir(resultats_backtest)` : modèle retenu par cible = meilleur MASE (montants) ou meilleur Brier
  (probabilités) **à condition de battre la référence naïve** (D3) ; empilement par moyenne pondérée inverse de
  l'erreur seulement s'il gagne ; écrit `modeles.json` avec, pour chaque cible, le tableau des candidats, les
  métriques et la raison du choix.
- `conformal.intervalle(residus, alpha=0.2, h)` : quantile conforme des résidus relatifs, élargi par √h.
- `explain` : rapports de cotes (avec intervalle bootstrap), importance par permutation (`sklearn.inspection`),
  3 variables principales par prédiction.
- `run.forecast_all(version)` écrit `forecast_dispositifs.parquet`, `forecast_cellules.parquet`,
  `correlations.parquet`, `backtest.json`, `modeles.json`.
- [ ] Tests : ceux de l'ancien Task 8 + `test_selection_requires_beating_baseline`,
  `test_stacking_only_if_better`, `test_conformal_coverage_synthetic` (couverture ≈ 80 % ± 5 sur données
  simulées), `test_gbm_monotone_budget`, `test_calibration_improves_brier_synthetic`.
- [ ] FAIL → implémenter → PASS ; exécution réelle, tableau des métriques par candidat ; commit.

### Task C7 : Collecte des appels à projets (plateforme de collecte)

**Files:** Create `frstrat/collecte/sources/aap_*.py` (un module par source retenue), Modify `config/fr/settings.yaml`
(sources), `frstrat/schema.py` (table `aap`), `frstrat/collecte/run.py`, SOURCES.md ; Test `tests/fr/test_collecte_aap.py`.

- Schéma `aap` : `aap_id, titre, financeur, programme, famille, dispositif_id (si rattachable), date_ouverture,
  date_cloture, budget_eur, beneficiaires_cibles, secteurs, region_code, url, statut (ouvert/clos/a_venir),
  origine (catalogue|deduite), source, source_url, source_sha256`.
- Sonder et retenir ce qui est officiel et ouvert (skills `collecte-web-scraping`, `open-data-fr`) : appels UE
  (`results/q1/<version>/calls_summary.parquet` d'eu-strat, sans nouvelle requête), catalogues « aides et appels
  à projets » des régions sur data.gouv (Île-de-France, Occitanie, autres trouvés), ANR (« appels à projets —
  projets retenus »), ADEME / Bpifrance / France 2030 si un jeu officiel existe ; Aides-territoires exige un jeton
  (401) → non collecté sans jeton du commanditaire. Écarter avec raison écrite tout ce qui n'est pas un accès
  officiel.
- Éditions déduites (`frstrat/aap_deduites.py`, côté stratégie) : pour chaque dispositif, regroupement des dates
  d'octroi en vagues (écart > 60 jours = nouvelle vague) → `origine = deduite`, dates approximatives.
- [ ] Tests (fixtures), exécution réelle, actualités « nouvel appel » dans le tableau de collecte ; commit.

### Task 8b : Prévision des appels à projets

**Files:** Create `frstrat/forecast/aap.py` ; Test `tests/fr/test_forecast_aap.py`.

- Unité = appel récurrent (série d'éditions d'un même appel : même financeur + titre normalisé ou même
  dispositif). Variables : nombre d'éditions passées, régularité (écart-type de l'intervalle entre éditions),
  mois depuis la dernière, signaux de la famille, croissance prévue du dispositif (Task 8).
- Sorties par appel × année 2027-2029 : `p_nouvelle_edition` (logistique calibrée contre référence « fréquence
  historique »), `fenetre_ouverture` (mois médian et intervalle interquartile des éditions passées),
  `enveloppe_prevue` (dernier budget × croissance du dispositif, intervalle conforme), `teste`, `justification`.
- Appel à une seule édition → `teste = False`, pas de probabilité chiffrée (« récurrence inconnue »).
- [ ] Tests `test_single_edition_untested`, `test_window_from_history`, `test_aap_as_of`,
  `test_aap_probability_vs_baseline` ; commit.

### Task 9 : Scénarios

Interfaces de l'ancienne Task 9 (`config/fr/scenarios.yaml`, `central`, `rigueur_budgetaire`, `reforme_cir`,
`ralentissement`, `acceleration_transition`), appliqués aux **modèles retenus** de Task 8 (pas seulement A) et à
la prévision AAP. Tests de l'ancienne Task 9.

### Task 10 : Accessibilité et aide multicritère

**Files:** Create `frstrat/targeting.py`, `frstrat/mcda/__init__.py`, `frstrat/mcda/ahp.py`,
`frstrat/mcda/entropie.py`, `frstrat/mcda/promethee.py`, `frstrat/mcda/topsis.py`, `frstrat/mcda/robustesse.py`,
`config/fr/mcda.yaml` ; Test `tests/fr/test_targeting.py`, `tests/fr/test_mcda.py`.

- `targeting.accessibilite` : ancienne Task 10 (part du profil, concentration top 10, part de primo-bénéficiaires,
  `n_beneficiaires`, NA si < 10).
- **Options classées** : (1) dispositifs/AAP × horizon ; (2) profils de clients (section NAF × catégorie × région).
- **Critères** (sens, unité, source) : C1 croissance prévue (+), C2 probabilité de financement / d'ouverture (+),
  C3 montant prévu (+), C4 accessibilité (+), C5 concentration (−), C6 fiabilité du modèle (+, métrique du test),
  C7 ticket moyen par lauréat (+, intérêt pour le cabinet), C8 proximité de la fenêtre d'ouverture (+).
- `ahp.poids(matrice)` : vecteur propre principal, `IC`, `RC` (indices aléatoires de Saaty) ; refus si RC ≥ 0,10.
  `mcda.yaml` contient une matrice par défaut **proposée et justifiée ligne par ligne** (à valider au jalon J3).
- `entropie.poids(X)` ; `promethee.classer(X, poids, fonctions)` : fonction de préférence linéaire avec seuils
  q (indifférence) et p (préférence) par critère, fixés aux quantiles 10 % et 90 % des écarts ; flux φ+, φ−, φ net ;
  `topsis.classer(X, poids)`.
- `robustesse.monte_carlo(X_bas, X_haut, poids, n=2000, concentration=50)` : poids tirés par Dirichlet centrée
  sur les poids AHP, critères tirés dans leurs intervalles → probabilité top 10 et rang médian ; Kendall τ
  PROMETHEE/TOPSIS et AHP/entropie publiés.
- Valeur manquante d'un critère → critère neutralisé pour l'option (poids redistribué), signalé.
- [ ] Tests : `test_ahp_consistent_matrix` (matrice cohérente → RC ≈ 0), `test_ahp_rejects_inconsistent`,
  `test_entropy_weights_sum_one`, `test_promethee_dominance` (une option qui domine partout est première),
  `test_topsis_known_example` (exemple de manuel), `test_monte_carlo_stable_when_dominant`,
  `test_missing_criterion_redistributes`, + tests de l'ancienne Task 10.
- [ ] Exécution réelle, commit.

### Task 10b : Feuille de route 2027-2029 et fiches justification

**Files:** Create `frstrat/strategie.py`, `frstrat/justification.py` ; Test `tests/fr/test_strategie.py`.

- Par année 2027, 2028, 2029 : **priorités** (top 10 PROMETHEE robustes), **AAP à préparer** (édition probable,
  fenêtre, enveloppe, profils éligibles), **activités et profils de clients à prospecter**, **à surveiller**
  (scénarios où le classement change), **à éviter** (baisse prévue fiable).
- Quadrants opportunité (ancienne Task 10) et actions par quadrant (`prioriser`, `préparer`, `niche`, `éviter`).
- `justification.fiche(element)` : D10 ; aucune fiche sans version de collecte et métrique de fiabilité.
- [ ] Tests `test_every_item_has_justification`, `test_roadmap_years`, `test_label_present` ; commit.

### Task 11 : Tableau de bord Strat-Fr (HTML, relié à la collecte)

**Files:** Create `frstrat/tableau_strat.py`, `frstrat/tableau_strat_gabarit.html` ; Modify
`frstrat/collecte/tableau_gabarit.html` (lien vers Strat-Fr) ; Test `tests/fr/test_tableau_strat.py`.

- Sections (routes par ancre, comme la collecte) : **Vue d'ensemble** (stratégie 2027-2029 en une page, KPI,
  état de la collecte et lien), **Feuille de route** (par année), **Appels à projets** (calendrier prévu,
  probabilités, enveloppes), **Activités et clients** (probabilités par activité, profils recommandés, carte des
  quadrants), **Prévisions par dispositif** (fourchettes, modèle retenu, signaux), **Multicritère** (poids AHP et
  entropie, classement PROMETHEE/TOPSIS, robustesse), **Scénarios**, **Méthode et fiabilité** (test glissant,
  tableau des candidats et raison du choix, calibration, limites, hypothèses HF), panneau latéral **Pourquoi ?**
  sur chaque élément (fiche justification).
- Skills `frontend-design` et `dataviz` ; même univers visuel que la collecte ; aucun chiffre sans libellé
  obligatoire ni fiabilité ; page lisible à 400 px ; aucun nom de personne ni SIREN masqué.
- [ ] Tests (rendu sans résultats → messages d'attente ; libellé présent ; pas de 9 chiffres de SIREN masqué),
  captures Playwright 1280/400 px ; commit.

### Task 12 : Exports

`frstrat/export.py` : Excel (feuilles par table + `justifications` + `lisez_moi`) ; note Word/PDF optionnelle
(ancienne Task 12, faits vérifiés seulement). Tests `test_export_sheets`, `test_note_rejects_unknown_fact`.

### Task 13 : Chaînage hebdomadaire, commande et documentation

- `python -m frstrat strategie` (panel → prévisions → AAP → scénarios → multicritère → feuille de route → tableau),
  chaque étape dans `eustrat.runlog.run` ; échec → `results/fr/CURRENT` inchangé + alerte.
- `scripts/hebdo_fr.sh` : appelle la stratégie après une collecte réussie, commite `results/fr/CURRENT` et le
  tableau ; la tâche planifiée republie les deux artefacts.
- `frstrat/README.md`, liens croisés dans les deux tableaux. Tests `test_strategy_failure_keeps_previous`.

## Jalons

- **J3** (après Tasks 8, 8b, 10) : le commanditaire valide la matrice AHP, les critères et les seuils des
  suggestions, et voit le tableau des modèles candidats avec la raison du choix.
- **J4** (après Task 11) : tableau de bord publié, revue de bout en bout.
