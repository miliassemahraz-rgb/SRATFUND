# fr-collecte : outil de collecte hebdomadaire Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Outil de collecte autonome qui, chaque semaine, récupère les données des sources validées en J0, les
normalise, contrôle leur qualité, publie un instantané versionné et un journal des nouveautés, et que la plateforme
fr-strat lit par une seule fonction `frstrat.collecte.load(table)`.

**Architecture:** Sous-paquet `frstrat/collecte/` (demande du commanditaire, 14/12/2026). Il remplace les Tasks 3
et 4 et la partie « sources » de la Task 6 du plan `2026-12-14-fr-strat.md`, et réutilise sa Task 2 (schéma).
Chaque source est un module `parse` (pur) + `collect` (réseau via `eustrat.http`). Un exécutant hebdomadaire
enchaîne les sources, écrit `data/fr/collecte/<AAAA-Sss>/` (Parquet + `manifest.json`), compare à la semaine
précédente, et publie l'instantané sur la branche git `donnees-fr` (un seul commit remplacé chaque semaine) et le
journal sur la branche de travail. Lancement par une tâche planifiée Claude Code hebdomadaire dans l'environnement
cloud `sratfund-fr`, comme `scripts/monthly.sh` d'eu-strat.

**Tech Stack:** Python 3.13, requests (via `eustrat.http`), pandas, pyarrow, pyyaml, pytest ; bash + git + gh.

**Spec:** `docs/superpowers/specs/2026-12-13-fr-strat-design.md` (et `frstrat/docs/SOURCES.md`, décisions J0)

## Global Constraints

- Plan parent : `docs/superpowers/plans/2026-12-14-fr-strat.md`, ses Global Constraints s'appliquent (français,
  traçabilité `source_url`/`source_sha256`, masquage des personnes physiques, aucun contournement, tests sans réseau
  dans `tests/fr/`).
- **Décisions J0 appliquées par défaut** (recommandations de `frstrat/docs/SOURCES.md`, révisables) : sources
  actives `ademe`, `fonds_vert`, `minimis`, `cordis_fr`, `eurostat`, `insee_climat`, `budget_plf`, `sirene` ;
  `tam` présent mais désactivé (`enabled: false`) tant qu'aucun export n'est fourni ; il lit alors un fichier déposé
  dans `data/fr/depot/tam/*.csv|xlsx`. Le minimis sert au contexte et au ciblage seulement.
- « Scraping » = API ouvertes et fichiers publiés seulement. Pas d'analyse de pages HTML protégées, pas de
  navigateur automatisé, 1 requête/s/hôte, User-Agent honnête (`fr-strat-collecte/0.1 (open data reuse)`).
- Semaine ISO : version `AAAA-Sss` (ex. `2026-S51`), calculée sur la date UTC du lancement.
- Une source en échec n'arrête pas les autres : la semaine est publiée en « partielle » avec la dernière version
  valide de la source en échec (recopiée, marquée `reprise_de: <version>` dans le manifeste).
- Alerte (issue GitHub, `eustrat.update.alert.open_issue`) si : une source échoue, perd plus de 20 % de lignes par
  rapport à la semaine précédente, ou change de colonnes.
- Sirene : incrémental, cache par SIREN (`data/fr/cache/sirene/<siren>.json`), au plus `sirene.max_par_semaine`
  (défaut 20 000) nouveaux SIREN par semaine ; les SIREN déjà en cache depuis moins de 90 jours ne sont pas
  redemandés.

## Review Focus

1. **Source en échec en milieu de semaine** : publication partielle avec reprise, jamais une table vide qui ferait
   croire à une chute du marché. → `test_failed_source_reuses_previous` (Task C4).
2. **Fichier source qui change de colonnes** : arrêt de la source avec alerte, pas de ligne mal lue. →
   `test_schema_change_alerts` (Task C4).
3. **Relance la même semaine** : idempotente, même version, pas de doublon. → `test_rerun_same_week_idempotent`.
4. **Entrepreneur individuel** dans minimis ou ADEME : masqué avant publication. → `test_published_tables_masked`.
5. **Première exécution sans semaine précédente** : pas d'alerte de volume, journal « première collecte ». →
   `test_first_run_no_previous`.

---

### Task C1: Schéma canonique (= Task 2 du plan parent)

Exécuter la Task 2 du plan parent telle qu'écrite, avec deux ajouts au schéma `aides` : colonnes `beneficiaire_type`
str ∈ {`entreprise`, `collectivite`, `association`, `public`, `personne_physique`, `autre`, NA} et `dispositif_source`
str (libellé du dispositif tel que la source le donne). `config/fr/settings.yaml` reçoit la section `collecte`
(sources, `enabled`, URL, `sirene.max_par_semaine`).

### Task C2: Collecteurs des aides

**Files:**
- Create: `frstrat/collecte/__init__.py`, `frstrat/collecte/sources/{ademe,fonds_vert,minimis,cordis_fr,tam}.py`,
  `frstrat/collecte/dedup.py`
- Test: `tests/fr/test_collecte_sources.py`, fixtures `tests/fr/fixtures/<source>.csv` (5 à 10 lignes au vrai format,
  relevé par `phase0_fr/probe_<source>*.py` ; aucun vrai nom de personne physique dans les fixtures)

**Interfaces:**
- Chaque module : `NAME: str`, `parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame` (conforme à
  `AIDES_COLUMNS`, validé), `collect(run: Run, raw_dir: Path) -> pd.DataFrame`.
- URL et identifiants : ceux de `frstrat/docs/SOURCES.md` § 1 (ADEME : export CSV data-fair ; Fonds Vert : un CSV
  par année via les ressources du jeu data.gouv `66a215a463a9da4fb801b8cf` ; minimis : export CSV data.economie
  `aides_minimis` ; CORDIS : zip HORIZON, `country == "FR"` et `activityType == "PRC"`, SIREN depuis le n° de TVA
  `FRxx<siren>`).
- `tam.collect` lit `data/fr/depot/tam/` ; dossier vide → DataFrame vide et avertissement, pas d'erreur.
- `dedup.cross_source(df) -> pd.DataFrame` : règle du plan parent (même SIREN, même année, montants à ± 1 %,
  sources différentes ; ordre `ademe` > `fonds_vert` > `cordis_fr` > `tam` > `minimis` ; colonne `doublons`).
- [ ] **Step 1: Tests** `test_parse_<source>_fixture` pour chacune des 5 sources (nombre de lignes, `annee`,
  `montant_eur` > 0, `siren` 9 chiffres ou NA), `test_cordis_siren_from_vat` (`FR12383474814` → `383474814`),
  `test_dedup_cross_source`, `test_dedup_keeps_distinct_amounts`, `test_tam_empty_depot_warns`.
- [ ] **Step 2-4: FAIL, implémenter, PASS. Step 5: Commit.**

### Task C3: Sirene incrémental et masquage

**Files:**
- Create: `frstrat/collecte/sources/sirene.py`, `frstrat/collecte/masque.py`
- Test: `tests/fr/test_collecte_sirene.py`

**Interfaces:**
- `sirene.parse_result(js: dict) -> dict` (ligne `ENTREPRISES_COLUMNS`, `personne_physique =
  nature_juridique.startswith("1")`, `section_naf` = lettre de section NAF).
- `sirene.update(run, sirens: set[str], cache_dir: Path, max_new: int, today: date) -> pd.DataFrame` : interroge
  seulement les SIREN absents du cache ou plus vieux que 90 jours, au plus `max_new` ; renvoie la table complète
  depuis le cache ; compte `sirene_restants` dans le journal.
- `masque.apply(aides, entreprises) -> pd.DataFrame` : complète `naf`, `categorie`, `region_code`,
  `beneficiaire_type` ; personnes physiques → `siren = "masque"`, aucune colonne de nom ; renvoie aussi
  `entreprises` sans les personnes physiques.
- [ ] **Step 1: Tests** `test_parse_result_fields` (SIREN `383474814`, NAF `70.10Z`, section `M`),
  `test_update_respects_cache_and_cap` (cache récent pour 2 SIREN, `max_new=1` sur 3 inconnus → 1 seul appel
  réseau simulé), `test_published_tables_masked`.
- [ ] **Step 2-4: FAIL, implémenter, PASS. Step 5: Commit.**

### Task C4: Contexte, exécutant hebdomadaire, contrôles et interface de lecture

**Files:**
- Create: `frstrat/collecte/sources/{eurostat,insee,budget_plf}.py`, `frstrat/collecte/run.py`,
  `frstrat/collecte/controles.py`, `frstrat/collecte/journal.py`, `frstrat/collecte/lecture.py`,
  `frstrat/collecte/__main__.py`
- Test: `tests/fr/test_collecte_run.py`

**Interfaces:**
- Contexte : `collect(run, raw_dir) -> pd.DataFrame` au schéma `CONTEXTE_COLUMNS` (Eurostat `nama_10_gdp`,
  `sts_inpr_a`, `irt_lt_mcby_a`, `rd_e_gerdtot`, geo=FR, valeurs annuelles depuis 2018 ; INSEE climat des affaires
  par l'idbank relevé en J0) ; budget : `BUDGET_COLUMNS` (PLF 2023-2025 par programme, jeux relevés en J0).
- `run.hebdo(today: date, base: Path = DATA/"collecte", sources: list[str] | None = None) -> dict` :
  version = semaine ISO ; pour chaque source active : `collect` → `parse` → contrôles → Parquet
  `<version>/<table>/<source>.parquet` ; puis `dedup`, Sirene, `masque` → tables publiées `aides.parquet`,
  `entreprises.parquet`, `contexte.parquet`, `budget.parquet` ; `manifest.json` = `{version, date, statut:
  "complete"|"partielle", sources: {nom: {statut, lignes, colonnes_sha, sha256_brut, reprise_de}}}` ; écrit
  `LATEST` (texte : version).
- `controles.compare(prev_manifest: dict | None, src: str, df) -> list[str]` : alertes (perte > 20 % de lignes,
  colonnes changées) ; `None` → aucune alerte.
- `journal.semaine(prev_aides, aides) -> dict` : nouvelles aides de la semaine (clé `aide_id`), totaux par
  `famille` si présente sinon `source`, par `section_naf`, `categorie`, `region_code`, et les 20 plus grosses
  nouvelles aides (personnes physiques exclues) ; écrit `results/fr/collecte/journal/<version>.md` et `.json`.
- `lecture.load(table: str, version: str | None = None) -> pd.DataFrame` (dernière version par défaut, via
  `LATEST`), `lecture.versions() -> list[str]`, `lecture.manifest(version=None) -> dict`. **C'est la seule entrée
  de la plateforme** : les Tasks 5 à 13 du plan parent lisent leurs données par `frstrat.collecte.lecture.load`.
- CLI : `python -m frstrat.collecte [--sources a,b] [--date AAAA-MM-JJ]`.
- [ ] **Step 1: Tests** (sources simulées par des fonctions qui renvoient des DataFrames de test)
  `test_failed_source_reuses_previous`, `test_schema_change_alerts`, `test_rerun_same_week_idempotent`,
  `test_first_run_no_previous`, `test_journal_counts_new_aids`, `test_load_latest`.
- [ ] **Step 2-4: FAIL, implémenter, PASS.**
- [ ] **Step 5: Exécution réelle** `python -m frstrat.collecte` (Sirene limité par `--sirene-max 2000` pour ce
  premier passage) ; noter volumes et durée dans le rapport. **Commit** (code et journal, pas les données).

### Task C5: Publication et planification hebdomadaire

**Files:**
- Create: `scripts/hebdo_fr.sh`, `frstrat/collecte/README.md`
- Modify: `README.md` (section « Collecte hebdomadaire fr-strat »)

**Interfaces:**
- `scripts/hebdo_fr.sh` (sur le modèle de `scripts/monthly.sh`) : identité git, venv si absent, `git fetch` de
  `donnees-fr` et restauration de la dernière version dans `data/fr/collecte/` (pour les comparaisons et le cache
  Sirene, stocké aussi sur cette branche en Parquet `cache_sirene.parquet`), `python -m frstrat.collecte`, puis :
  - branche `donnees-fr` : un commit orphelin unique contenant `collecte/<version>/`, `LATEST`, `cache_sirene.parquet`,
    poussé en `--force-with-lease` (l'historique des données n'est pas conservé dans git ; le journal l'est) ;
  - branche de travail : commit du journal `results/fr/collecte/journal/<version>.*`, push (4 tentatives) ;
  - échec du script → issue GitHub « Collecte hebdomadaire en échec : <étape> ».
- `frstrat.collecte.lecture` sait aussi charger depuis la branche : `sync() -> Path` fait `git fetch origin
  donnees-fr` et extrait l'arbre dans `data/fr/collecte/` (utilisé par le tableau de bord au démarrage s'il n'y a
  pas de données locales).
- La tâche planifiée Claude Code (créée par le contrôleur après validation, pas par l'implémenteur) : chaque lundi,
  environnement `sratfund-fr`, consigne « lancer `bash scripts/hebdo_fr.sh` dans SRATFUND, branche claude/fr-strat,
  et résumer le journal ».
- [ ] **Step 1: Test** `test_sync_extracts_tree` (dépôt git temporaire avec une branche `donnees-fr` factice).
- [ ] **Step 2-4: FAIL, implémenter, PASS.**
- [ ] **Step 5: Exécution réelle de `bash scripts/hebdo_fr.sh`** : la branche `donnees-fr` existe sur le dépôt
  distant, le journal de la semaine est commité. **Commit.**
