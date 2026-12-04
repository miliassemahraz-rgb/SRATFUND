# J6 : prévision des priorités, des aides et des entreprises à cibler — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**But :** un module `eustrat/forecast/` fait trois choses :

1. Il étend l'historique à 2021-2023 (appels et textes), classé avec la taxonomie figée v1.
2. Il calcule, pour chaque priorité, sept familles de signaux à une date de coupure donnée, sans fuite d'information.
3. Il entraîne et teste les modèles A (grille) et B (ridge) : réglage sur 2025, mesure sur 2026, avec l'information connue au 31/12/2023.

Il prévoit ensuite le court terme (2027-2028) et le moyen terme (2028-2034), calcule les segments d'entreprises et la matrice des opportunités, et publie une page, une note stratégique, des feuilles Excel et une étape mensuelle.

**Architecture :**

- Les collectes historiques réutilisent les fonctions existantes (`ft.collect_calls`, `corpus.collect`, `segment`, `extract`, la logique de `recover`), avec des chemins paramétrés pour ne jamais écrire dans les fichiers validés.
- Les signaux sont une fonction pure `signals(asof)` : toutes les sources sont filtrées par date avant le calcul.
- Les modèles et le test sur le passé ne lisent que `signals`.

**Pile :**

- Python 3.13 et pandas ;
- scikit-learn 1.9 (déjà dans .venv, à ajouter à requirements.txt) ;
- l'API Eurostat (JSON-stat) ;
- Streamlit et Altair ;
- la chaîne docx du rapport (H-25).

**Spec :** `docs/superpowers/specs/2026-12-04-j6-prevision-design.md`

## Contraintes globales

- La taxonomie v1 est figée. Aucune priorité n'est créée. Un engagement historique sans priorité est marqué « hors taxonomie ».
- `results/q1/v1`, `results/q2/v1`, `results/taxonomy/v1/taxonomy.json` et `config/corpus_candidates.csv` ne sont jamais réécrits.
- Pas de fuite : `signals(asof)` n'utilise aucun enregistrement daté après `asof`. Un test le vérifie.
- Réglage des poids de A et de l'alpha de B sur la cible 2025. Fiabilité publiée mesurée sur la cible 2026.
- La combinaison A+B n'est retenue que si elle bat A sur la cible 2026, à la fois en Spearman et en précision des 20 premières.
- Le moyen terme est marqué « non testé ».
- Libellé obligatoire sur la page et dans la note : « prévision indicative ; fiabilité mesurée sur 2026 : … ; un score n'établit pas de lien de cause à effet ; fiabilité non contrôlée par des experts humains ».
- Aucune donnée sur les personnes physiques : on utilise `persons.mask` sur toute sortie qui contient des noms. Aucun nom d'entreprise dans la note stratégique, seulement des segments.
- Tout chiffre de la note passe par un fait `{F:id}`, avec le contrôle de `report/write.check`.
- Respect des limites de débit (`http.fetch`). Aucun contournement d'un refus (429, 403).
- Une estimation du coût (`python -m eustrat estimate`) précède chaque exécution qui appelle le modèle sur plus de 200 éléments.

## Points de vigilance pour la revue

1. **Priorité sans aucun signal avant 2024** (44 priorités apparues en 2024-2025). Signaux à 0, prévision « faible », jamais de division par zéro ni de NaN dans les scores.
2. **Indicateur Eurostat manquant pour l'année de coupure** (publication tardive). On prend la dernière valeur disponible au plus tard à `asof`, et la date de la valeur figure dans le signal.
3. **Budget nul ou absent pour une priorité** (appels sans budget). La fourchette vaut [0, 0], la tendance « stable », et la confiance est « basse ».
4. **Segment vide pour une priorité** (aucune PME, par exemple). L'accessibilité est absente (non nulle) et la priorité est exclue de la matrice de ce segment.
5. **Mise à jour mensuelle avec un nouveau mois** : les prévisions sont recalculées dans `results/forecast/<version>` sans réécrire le test sur le passé, qui ne dépend que de données antérieures à 2024 et vient du cache.

---

### Task 1 : Historique des appels 2021-2022

**Fichiers :**
- Créer : `eustrat/forecast/__init__.py`, `eustrat/forecast/history.py`
- Modifier :
  - `eustrat/cli.py` : commande `history-calls` ;
  - `requirements.txt` : `scikit-learn>=1.5`.
- Test : `tests/test_forecast.py`

**Interfaces :**
- Produit :
  - `HIST = RESULTS / "q1" / "historique"`.
  - `history_calls(run, since: str = "2021-01-01", until: str = "2022-12-31") -> pd.DataFrame` :
    - appelle `ft.collect_calls(since, run)` et garde `opening_date <= until` ;
    - classe les appels avec `run_q1(run, calls=…, out_dir=HIST, tag="q1-historique")` ;
    - écrit `PROCESSED / "calls_2021_2022.parquet"` ;
    - renvoie les appels.
  - Le stage `data/processed/stage/calls.parquet` n'est pas touché.

- [ ] **Étape 1 : écrire le test qui échoue** `test_history_calls_scope`. Monkeypatcher `ft.collect_calls`, qui renvoie 3 appels ouverts le 2021-03-01, le 2022-12-31 et le 2023-02-01, et monkeypatcher `run_q1` pour enregistrer ses arguments. Vérifier :
  - seuls 2 appels sont transmis ;
  - `out_dir == HIST` ;
  - `HIST` n'est ni `results/q1/v1` ni la version publiée.
- [ ] **Étape 2 : lancer** `uv run pytest tests/test_forecast.py -q`. Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
- [ ] **Étape 4 : lancer le test.** Attendu : PASS.
- [ ] **Étape 5 : estimer le coût, puis exécuter** `python -m eustrat history-calls` en arrière-plan (relancer s'il est coupé à 2 h). Attendu : `results/q1/historique/links.parquet` existe, et `meta.json` donne les appels analysés et les échecs.
- [ ] **Étape 6 : commit** `J6 : appels 2021-2022 classés avec la taxonomie v1`.

### Task 2 : Historique des textes 2021-2023

**Fichiers :**
- Modifier :
  - `eustrat/corpus/collect.py` : `collect(start, end, run, candidates_csv=…, manifest_path=…, text_dir=…)`, avec les valeurs par défaut actuelles ;
  - `eustrat/corpus/segment.py` : `segment_all(manifest_path=…, units_path=…)` ;
  - `eustrat/taxonomy/extract.py` : `extract_commitments(run, …, units_path=…, manifest_path=…, out_path=…)` ;
  - `eustrat/cli.py` : `history-texts-candidates` et `history-texts`.
- Créer :
  - `eustrat/forecast/assign.py` ;
  - `config/corpus_candidates_2021_2023.csv`, produit par la commande, puis figé.
- Test : `tests/test_forecast.py`

**Interfaces :**
- Produit :
  - `assign(commitments: pd.DataFrame, tax: dict, run, llm=None) -> pd.DataFrame` :
    - même méthode que `recover` (présélection des K=5 priorités par embeddings, puis LLM, avec la réponse « none » possible) ;
    - renvoie les colonnes de `commitments_assigned` : `priority_id` (ou `None`) et `exclusion_reason="hors taxonomie"` ;
    - n'écrit jamais dans `results/taxonomy/v1/` hors du sous-dossier `historique/`.
  - Sorties :
    - `results/taxonomy/v1/historique/commitments_assigned.parquet` ;
    - `data/processed/historique/{corpus_manifest,corpus_units,commitments}.parquet`.
  - Liste des textes :
    - `list_candidates("2021-01-01", "2023-12-31")` ;
    - plus `config/corpus_fixed_2021_2023.yaml`, qui contient : État de l'Union 2021, 2022 et 2023 (discours) ; programmes de travail de la Commission 2022 et 2023 (COM(2021) 645 et COM(2022) 548) ;
    - la liste est figée après relecture, et sa validation est demandée au commanditaire avec la validation du jalon.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_assign_never_creates_priority` : avec un LLM simulé qui renvoie `P99` (absent des candidats) pour un engagement et `none` pour un autre, les deux engagements reçoivent `priority_id=None` et le motif « hors taxonomie ».
  - `test_history_paths_isolated` : les valeurs par défaut des chemins de `collect`, `segment_all` et `extract_commitments` sont inchangées, et les chemins historiques sont tous sous `historique/`.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** Réutiliser `recover.SYSTEM`, `USER` et `SCHEMA` (même invite, donc même méthode) ; seule la source des engagements change.
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS.
- [ ] **Étape 5 : exécuter** `history-texts-candidates`, relire la liste (même règle d'inclusion que H-0x : communications d'orientation, non routinières), puis `history-texts` en arrière-plan après l'estimation du coût. Attendu : environ 40 à 80 documents, des engagements datés de 2021 à 2023 et la part « hors taxonomie » consignée dans `meta.json`.
- [ ] **Étape 6 : commit** `J6 : textes de la Commission 2021-2023 rattachés aux priorités v1`.

### Task 3 : Contexte Eurostat

**Fichiers :**
- Créer : `eustrat/sources/eurostat.py`, `config/forecast_indicators.yaml`
- Test : `tests/test_forecast.py`

**Interfaces :**
- `config/forecast_indicators.yaml` : une entrée par indicateur, avec `id`, `famille` (économique, social ou géopolitique), `dataset`, `filters` (dict), `sens` (+1 si une hausse soutient les priorités du domaine, -1 sinon) et `domaines` (liste des `domain_fr` de la taxonomie). Indicateurs :

  | id | Jeu de données | Filtres |
  |---|---|---|
  | `pib` | `nama_10_gdp` | `unit=CLV_PCH_PRE`, `na_item=B1GQ` |
  | `production_industrielle` | `sts_inpr_a` | `unit=PCH_PRE`, `nace_r2=B-D`, `s_adj=CA` |
  | `prix_electricite_industrie` | `nrg_pc_205` | `nrg_cons=MWH2000-19999`, `tax=X_TAX`, `currency=EUR` |
  | `rd_pib` | `rd_e_gerdtot` | `sectperf=TOTAL`, `unit=PC_GDP` |
  | `chomage` | `une_rt_a` | `age=Y15-74`, `unit=PC_ACT`, `sex=T` |
  | `chomage_jeunes` | `une_rt_a` | `age=Y15-24`, `unit=PC_ACT`, `sex=T` |
  | `defense_pib` | `gov_10a_exp` | `cofog99=GF02`, `na_item=TE`, `sector=S13`, `unit=PC_GDP` |
  | `dependance_energetique` | `nrg_ind_id` | `siec=TOTAL`, `unit=PC` |

  Le géographique est `geo=EU27_2020`. Le rattachement aux domaines est proposé dans le fichier et validé avec le jalon.
- `fetch_indicators(run) -> pd.DataFrame` : colonnes `indicator, year, value, dataset, url, fetched_at`. Elle écrit `PROCESSED / "context.parquet"`. Une erreur sur un indicateur lève `SourceError` (strict, comme J5).
- `parse_jsonstat(payload: dict) -> pd.DataFrame` : convertit une réponse JSON-stat 2.0 avec une seule série en couples `year, value`.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_parse_jsonstat` : avec un JSON-stat minimal, dimension `time` {"2021": 0, "2022": 1}, `value` {"0": 1.5, "1": 2.0}, le résultat est `[(2021, 1.5), (2022, 2.0)]`. Une valeur manquante (index absent) donne une ligne omise.
  - `test_indicator_config` : chaque domaine cité existe dans la taxonomie v1, chaque `sens` vaut ±1, et les 8 identifiants sont présents.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** L'URL est `https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?geo=EU27_2020&{filters}`, appelée via `http.fetch` (débit limité, sha256, date).
- [ ] **Étape 4 : lancer les tests,** puis `python -c "…fetch_indicators…"`. Attendu : PASS, et 8 indicateurs avec des années jusqu'en 2024 ou 2025.
- [ ] **Étape 5 : commit** `J6 : indicateurs de contexte Eurostat`.

### Task 4 : Programmation 2027-2028 et budget 2028-2034

**Fichiers :**
- Créer : `eustrat/forecast/programme.py`, `config/mff_2028_2034.yaml`
- Modifier : `eustrat/cli.py`, commande `forecast-sources`
- Test : `tests/test_forecast.py`

**Interfaces :**
- `programmed_calls(run) -> pd.DataFrame` :
  - prend les topics du stage F&T dont l'ouverture est postérieure au 31/12/2026 ;
  - les classe avec `run_q1(run, calls=…, out_dir=RESULTS/"forecast"/"programmation", tag="q1-programmation")` ;
  - renvoie `topic_id, programme, opening_date, budget_eur`.
- `config/mff_2028_2034.yaml` : la liste des CELEX, dont `52025DC0570` et les propositions de règlement liées publiées sur EUR-Lex en 2025 (Fonds européen pour la compétitivité, Horizon Europe 2028-2034, plans de partenariat nationaux et régionaux, Europe dans le monde). Les CELEX exacts sont relevés sur EUR-Lex à l'exécution et écrits dans le fichier avec leur titre.
- `mff_signals(run) -> pd.DataFrame` :
  - collecte les textes (cellar), les segmente, extrait les engagements, puis `assign` (Task 2) ;
  - extrait les enveloppes par instrument avec le LLM, en exigeant une citation vérifiée (`quote_ok`), sinon « non chiffrée » ;
  - écrit `results/forecast/mff/{commitments_assigned,envelopes}.parquet`.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_programmed_calls_window` : sur 4 topics ouverts le 2026-06-01, le 2027-01-15, le 2028-02-01 et le 2029-01-01, seuls ceux de 2027 et 2028 sont gardés.
  - `test_envelope_requires_quote` : si la citation renvoyée par le LLM simulé est absente du texte, `amount_eur` vaut None et `statut` vaut « non chiffrée ».
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS. Puis exécuter `forecast-sources` après l'estimation du coût.
- [ ] **Étape 5 : commit** `J6 : appels programmés 2027-2028 et proposition de budget 2028-2034`.

### Task 5 : Signaux par priorité à une date de coupure

**Fichiers :**
- Créer : `eustrat/forecast/signals.py`
- Test : `tests/test_forecast.py`

**Interfaces :**
- `signals(asof: str, horizon: str = "court") -> pd.DataFrame`. Une ligne par `priority_id` de la v1, avec les colonnes :
  - **politique**
    - `pol_n`, `pol_docs` : engagements et documents sur les 24 mois précédant `asof` ;
    - `pol_pente` : pente du nombre d'engagements par semestre sur les 4 derniers semestres ;
    - `pol_poids` : somme pondérée par type de texte, avec programme_de_travail = 3, orientations_politiques = 3, communication = 2, discours = 1 ;
  - **aides**
    - `aide_budget` : budget pondéré des appels « déclinés » ouverts dans les 12 mois précédant `asof` ;
    - `aide_croissance` : croissance de ce budget par rapport aux 12 mois d'avant ;
    - `aide_ecart` : `pol_n` normalisé moins `aide_budget` normalisé (annonce peu financée) ;
  - **programmation**
    - `prog_budget` : budget des topics programmés après `asof`, connus à `asof` ;
    - `mff_poids` : moyen terme seulement, à 0 en court terme et dans le test sur le passé ;
  - **contexte** : `eco`, `soc`, `geo`, soit la moyenne de `sens × variation (dernière valeur ≤ asof − moyenne des 3 années précédentes) / écart-type` des indicateurs de la famille rattachés au domaine de la priorité, et 0 si la priorité n'a aucun indicateur ;
  - **suivi des dates** : une colonne `sources` (dict signal → date maximale utilisée).
- Sources, filtrées par date ≤ `asof` :
  - engagements v1 et historiques (champ `date`) ;
  - liens Q1 v1, publiée et historique (`opening_date` de l'appel) ;
  - topics programmés (pour `asof` = 2023-12-31 : les topics ouverts en 2024 dont l'appel appartient à un programme de travail adopté avant `asof`, repérés par `call_id` et la date d'adoption indiquée dans `config/forecast_indicators.yaml`, clé `programmes_de_travail`) ;
  - contexte (`year ≤ année(asof)`).
- `normalise(df) -> df` : transformation en rangs centiles sur l'ensemble des priorités, avec 0 pour une colonne constante.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_signals_no_leakage` : construire des engagements et des liens dont certains sont datés après `asof`, puis vérifier que `signals(asof)` est identique quand on retire toutes les lignes postérieures, et que toutes les dates de `sources` sont ≤ `asof`.
  - `test_signals_empty_priority` : une priorité sans aucune donnée donne tous les signaux à 0, sans NaN.
  - `test_context_missing_year` : sans valeur pour l'année d'`asof`, la dernière valeur antérieure est utilisée et sa date est consignée.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** Toutes les sources passent par un unique `_load(asof)`, qui filtre avant tout calcul.
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS.
- [ ] **Étape 5 : commit** `J6 : signaux par priorité sans fuite d'information`.

### Task 6 : Modèles A et B, test sur le passé

**Fichiers :**
- Créer : `eustrat/forecast/models.py`, `eustrat/forecast/backtest.py`
- Test : `tests/test_forecast.py`

**Interfaces :**
- `target(year: int) -> pd.Series` (index `priority_id`) : budget pondéré des appels « déclinés » ouverts dans l'année, lu dans les liens Q1 (v1, plus l'historique pour 2021-2022).
- `FAMILIES = {"politique": [...], "aides": [...], "programmation": [...], "contexte": ["eco", "soc", "geo"]}`.
- `score_a(sig: pd.DataFrame, weights: dict[str, float]) -> pd.Series` : somme pondérée des moyennes de famille, sur des signaux normalisés.
- `tune_a(sig, y) -> dict` :
  - recherche sur une grille de poids (pas de 0,1, somme 1, chaque poids ≥ 0,05) ;
  - maximise le Spearman sur `y` ;
  - avec un poids de programmation au moins égal à celui de la politique en court terme (contrainte de la spec).
- `fit_b(panel: pd.DataFrame) -> (model, alpha)` :
  - `RidgeCV`, alphas `[0.1, 1, 10, 100]`, avec un `GroupKFold` par domaine ;
  - panel : lignes (priorité, année n) pour n ∈ {2022, 2023}, signaux à `asof = 31/12/(n−1)`, cible `log1p(target(n))`.
- `metrics(pred, y) -> dict` :
  - `spearman` ;
  - `precision_top20` (part des 20 premières prévues parmi les 20 premières réelles) ;
  - `tendance_exacte` (classes par quartiles de la croissance) ;
  - `couverture` (part de y dans la fourchette).
- `run_backtest(run) -> dict` :
  - `asof = 2023-12-31` ;
  - réglage de A et de B sur `target(2025)`, mesure sur `target(2026)` ;
  - combinaison = moyenne des rangs de A et de B, `retenue` seulement si elle bat A sur les deux métriques en 2026 ;
  - quantiles 10 % et 90 % des erreurs relatives, en 2025, pour les fourchettes ;
  - écrit `results/forecast/backtest.json` (poids, alpha, métriques 2025 et 2026, choix du modèle, date).

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_metrics_known` : une prévision parfaite donne `spearman == 1` et `precision_top20 == 1`, une prévision inversée donne `spearman == -1`.
  - `test_tune_respects_constraints` : les poids somment à 1 (±1e-9), chacun vaut au moins 0,05, et la programmation pèse au moins autant que la politique.
  - `test_combination_rule` : quand la combinaison est moins bonne que A en 2026 sur une seule des deux métriques, `retenue` est faux.
  - `test_tuning_never_sees_2026` : monkeypatcher `target(2026)` pour qu'il lève une exception pendant le réglage, et vérifier que `run_backtest` ne l'appelle qu'après avoir figé les poids (ordre des appels enregistré).
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS. Puis exécuter `python -m eustrat forecast-backtest`. Attendu : `backtest.json` donne les métriques 2026, qui sont rapportées telles quelles, même si elles sont mauvaises.
- [ ] **Étape 5 : commit** `J6 : modèles A et B, test sur le passé (réglage 2025, mesure 2026)`.

### Task 7 : Prévisions, segments et opportunités

**Fichiers :**
- Créer : `eustrat/forecast/run.py`, `eustrat/forecast/segments.py`
- Modifier : `eustrat/cli.py`, commande `forecast`
- Test : `tests/test_forecast.py`

**Interfaces :**
- `forecast(run, version: str) -> dict`. Elle écrit `results/forecast/<version>/{signals,forecast_a,forecast_b,forecast,segments,opportunities}.parquet` et `meta.json`.
  - **Court terme.** `asof` = date du jour, avec les poids et l'alpha figés de `backtest.json`, et `horizon = "2027-2028"`.
  - **Moyen terme.** Les poids sont ceux du court terme, mais la part de programmation est transférée à `mff_poids`. `horizon = "2028-2034"`, `teste = False`.
  - **Colonnes de `forecast`** : `priority_id, horizon, score, rang, tendance, budget_bas, budget_central, budget_haut, confiance, modele, teste, signaux_principaux`, où `signaux_principaux` donne les 3 contributions les plus fortes avec leur source.
  - **Tendance** : quartiles du score, avec « forte hausse » pour le Q4 et une croissance prévue de plus de 25 %, « hausse » pour le Q4 ou le Q3, « stable » pour le Q2, « baisse » pour le Q1.
  - **Budget central** : `aide_budget × (1 + croissance prévue)`. La fourchette applique les quantiles d'erreur du test sur le passé.
  - **Confiance** : « haute » si `prog_budget > 0` et que la tendance va dans le même sens que `aide_croissance` ; « moyenne » si au moins 3 familles sur 4 vont dans le même sens ; « basse » sinon.
- `segments(version: str) -> pd.DataFrame` : par `priority_id × segment`, avec :
  - les segments `pme`, `non_pme`, `ue15`, `ue13`, chaque pays ISO, `nouvel_entrant` et `habitue` ;
  - `habitue` signifie un PIC présent dans un projet signé avant 2024 (`data/processed/stage/{cordis,ft}_participants` joint aux projets) ;
  - les colonnes `part_contribution, part_projets, n_entreprises, concentration_top10, part_nouveaux, part_concordant`.
- `opportunities(fc, seg) -> pd.DataFrame` :
  - `accessibilite = moyenne(rang(part_segment), 1 − rang(concentration_top10), rang(part_nouveaux))`, absente pour un segment vide ;
  - quadrant : « priorité d'action » si la croissance et l'accessibilité sont toutes deux au-dessus de la médiane, « à surveiller » si seule la croissance l'est, « niche accessible » si seule l'accessibilité l'est, « secondaire » sinon ;
  - les appels programmés 2027-2028 de la priorité sont joints.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_trend_and_range` : avec un budget nul, la fourchette vaut [0, 0], la tendance « stable » et la confiance « basse ».
  - `test_segment_empty_excluded` : une priorité sans PME n'a pas d'accessibilité pour `pme` et n'apparaît pas dans la matrice `pme`.
  - `test_no_names_in_outputs` : les parquet `segments` et `opportunities` n'ont aucune colonne `name`.
  - `test_medium_term_untested` : `teste` vaut faux pour `2028-2034`.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS. Puis exécuter `python -m eustrat forecast`.
- [ ] **Étape 5 : commit** `J6 : prévisions court et moyen terme, segments et matrice des opportunités`.

### Task 8 : Page, note stratégique, exports, mise à jour mensuelle

**Fichiers :**
- Créer :
  - `eustrat/app/pages_forecast.py` ;
  - `eustrat/forecast/note.py` (faits et commentaire, en réutilisant `report.write.check`, `fill` et le script `build_docx.js`).
- Modifier :
  - `eustrat/app/main.py` : page « Prévisions et stratégie », `url_path="previsions"` ;
  - `eustrat/export.py` : feuilles `prev:priorites`, `prev:segments`, `prev:opportunites`, `prev:fiabilite` ;
  - `eustrat/update/monthly.py` : étape `prévision` après « synthèses Q2 », étape `note stratégique` après « rapport » ;
  - `docs/HYPOTHESES.md` : H-27 (historique 2021-2023), H-28 (signaux et indicateurs), H-29 (modèles et test sur le passé), H-30 (segments et accessibilité) ;
  - `docs/MISE_A_JOUR.md`.
- Test : `tests/test_forecast.py`, `tests/test_app.py`

**Interfaces :**
- La page comporte :
  1. un encart de fiabilité (métriques 2026, modèle retenu, libellé obligatoire) ;
  2. un sélecteur d'horizon et de segment ;
  3. un classement des priorités, avec signaux dépliables et citations ;
  4. A et B côte à côte ;
  5. la matrice des opportunités (graphique Altair à points, palette existante, skill dataviz) ;
  6. les appels programmés 2027-2028 des priorités « priorité d'action ».
- `build_note(run, version) -> dict` :
  - produit `results/forecast/<version>/note_strategique.{docx,pdf}`, le `faits.json` de la note et `note.json` ;
  - le commentaire est rédigé par Opus, avec un seul fait par chiffre, sur le modèle de `commentary` ;
  - une recommandation par segment (PME, grandes entreprises, UE-13, nouveaux entrants) et par horizon ;
  - aucun nom d'entreprise.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_forecast_page_renders` (AppTest, données factices) : la page affiche « fiabilité mesurée sur 2026 » et « n'établit pas de lien de cause à effet ».
  - `test_note_rejects_digits` : un commentaire simulé qui contient « 42 % » en dur est rejeté par `check`.
  - `test_monthly_runs_forecast` : dans le `monthly_env` de `tests/test_update.py`, `_forecast` et `_note` sont appelés après la publication.
  - `test_export_forecast_sheets` : les quatre feuilles `prev:*` sont présentes quand `results/forecast/<version>` existe.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.**
- [ ] **Étape 4 : lancer** `uv run pytest -q`. Attendu : tous les tests passent. Puis lancer la page en local (streamlit et capture Playwright), relire la note PDF page par page, et la page du tableau de bord.
- [ ] **Étape 5 : commit** `J6 : page Prévisions et stratégie, note stratégique, exports, étape mensuelle`.
