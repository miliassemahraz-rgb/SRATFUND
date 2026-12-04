# J5 : mise à jour mensuelle — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**But :** une tâche planifiée Claude Code exécute chaque mois une mise à jour de bout en bout. Le pipeline :

1. restaure l'état (cache du modèle et embeddings) depuis la branche `etat` ;
2. recollecte et contrôle les sources ;
3. recalcule Q1 et Q2 avec la taxonomie figée ;
4. publie une version `AAAA-MM` ;
5. journalise, puis pousse sur `main` et sur `etat`.

En cas d'échec, il ouvre une issue.

**Architecture :**

- Un nouveau paquet `eustrat/update/` regroupe :
  - l'état (`state.py`) ;
  - les contrôles de sources (`checks.py`) ;
  - le journal (`journal.py`) ;
  - l'alerte (`alert.py`) ;
  - l'orchestration (`monthly.py`).
- Un module `eustrat/versions.py` centralise la version de résultats affichée (`results/CURRENT`). Il remplace les lectures codées en dur sur `tax["version"]`.
- Le script `scripts/monthly.sh` porte les opérations git (worktree `etat`, commits, push) que la session planifiée lance.

**Pile :** Python 3.13, pandas, DuckDB, sqlite3, git, l'API REST GitHub via `gh api`, et la tâche planifiée Claude Code (`create_trigger`).

**Spec :** `docs/superpowers/specs/2026-12-04-j5-design.md`

## Contraintes globales

- La taxonomie n'est jamais modifiée par la mise à jour. Les nouveaux textes vont dans `results/updates/AAAA-MM/textes_en_file.md`.
- `results/q1/v1` et `results/q2/v1` (VALIDATED) ne sont jamais réécrits.
- La branche `etat` ne contient aucune donnée nominative. Elle ne reçoit que `llm/*.jsonl.gz` et `emb/**.npy`, jamais `data/raw`, `data/processed` ou `data/cache/hf`.
- Aucun contournement d'un accès refusé (429, 403) : l'étape est notée « non faite » et l'exécution continue.
- Seuil de changement de format : une colonne attendue absente, ou un volume inférieur à 0,80 fois celui du mois précédent.
- Aucun secret dans le code, les scripts ou les variables d'environnement.
- Les rapports et le tableau de bord d'une version mensuelle doivent dire : « publiée automatiquement, non revue par le commanditaire ».
- Les messages de commit se terminent par les lignes d'attribution de la session.

## Points de vigilance pour la revue

1. **Exécution relancée le même mois.** Elle réécrit la version `AAAA-MM` sans la dupliquer. L'instantané d'état n'ajoute que les entrées nouvelles : relancer ne double pas le cache.
2. **Échec au milieu du pipeline.** `results/CURRENT` ne bouge pas, rien n'est poussé sur `main`, une issue est ouverte. Le cache déjà acquis est quand même poussé sur `etat`, pour qu'une relance ne repaie pas le travail fait.
3. **Branche `etat` absente (première exécution).** La branche est créée orpheline et la restauration est vide, sans erreur.
4. **Source indisponible.** Si le portail F&T renvoie une erreur et que `ft.collect_projects` lève `SourceError`, c'est traité comme un échec, pas comme un succès partiel publié. C'est un changement par rapport au comportement de `cmd_ingest`, qui continuait.
5. **Mois sans nouveauté.** La version est publiée quand même, le journal indique 0 nouveaux éléments, et les écarts sont nuls.

---

### Task 1 : Version de résultats affichée (`versions.py`)

**Fichiers :**
- Créer : `eustrat/versions.py`
- Modifier :
  - `eustrat/app/data.py:76-113` (`q1_dir`, `q2_dir`, états de `VALIDATED`) ;
  - `eustrat/export.py:67-70` (`_version`) ;
  - `eustrat/ask.py:101` (`tables` : la valeur par défaut `version=None` résout via `results_version()`) ;
  - `eustrat/report/facts.py:58-70` (`build`) ;
  - `eustrat/report/write.py` (`build_report`, `charts`) ;
  - `eustrat/app/pages.py:695`.
- Test : `tests/test_update.py`

**Interfaces :**
- Produit :
  - `results_version() -> str` : le contenu de `RESULTS/"CURRENT"` sans espaces, sinon `current()["version"]`.
  - `publish(version: str) -> None` : écrit `CURRENT`.
  - `stamp(d: Path) -> dict | None` : renvoie le JSON de `VALIDATED` avec `"kind": "validée"`, sinon celui de `PUBLISHED` avec `"kind": "publiée automatiquement"`, sinon `None`.
  - `monthly_version(d: date) -> str` : `"AAAA-MM"`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
def test_results_version_and_stamp(tmp_path, monkeypatch):
    from eustrat import versions
    monkeypatch.setattr(versions, "RESULTS", tmp_path)
    monkeypatch.setattr(versions, "current", lambda: {"version": "v1"})
    assert versions.results_version() == "v1"
    versions.publish("2027-01")
    assert versions.results_version() == "2027-01"
    d = tmp_path / "q1" / "2027-01"; d.mkdir(parents=True)
    assert versions.stamp(d) is None
    (d / "PUBLISHED").write_text('{"run_id": "r1"}')
    assert versions.stamp(d) == {"run_id": "r1", "kind": "publiée automatiquement"}
    (d / "VALIDATED").write_text('{"run_id": "r0"}')
    assert versions.stamp(d)["kind"] == "validée"
    from datetime import date
    assert versions.monthly_version(date(2027, 1, 2)) == "2027-01"
```

- [ ] **Étape 2 : lancer** `uv run pytest tests/test_update.py -q`. Attendu : ÉCHEC, car `eustrat.versions` n'existe pas encore.
- [ ] **Étape 3 : implémenter `versions.py`.** Puis remplacer :
  - chaque lecture de résultats `RESULTS/"q*"/tax["version"]` des modules d'affichage (app, export, ask, report) par `results_version()` ;
  - chaque test `(… / "VALIDATED").exists()` par `stamp(…) is not None`.

  Dans `facts.py`, `v1`/`v2` viennent de `stamp()`. Ajouter un fait `version_statut` (`stamp["kind"]`) et le citer sur la page de titre du rapport (`write.py`, ligne « Version du … »). Les modules de calcul (`q1.py`, `q2.py`, `origin.py`) ne changent pas ici.
- [ ] **Étape 4 : lancer** `uv run pytest -q`. Attendu : tous les tests passent. Puis `uv run python -m eustrat report` : il produit le même PDF, car `CURRENT` est absent et la version reste `v1`.
- [ ] **Étape 5 : commit** `J5 : version de résultats affichée (results/CURRENT, VALIDATED ou PUBLISHED)`.

### Task 2 : Calculs écrits dans une version choisie

**Fichiers :**
- Modifier :
  - `eustrat/matching/q1.py:123,202` ;
  - `eustrat/matching/q2.py:127-135,185-187,209-215` ;
  - `eustrat/matching/origin.py:31,140-160` ;
  - `eustrat/matching/review_q2.py:19,63`.
- Test : `tests/test_update.py`

**Interfaces :**
- Consomme : `stamp` (Task 1).
- Produit :
  - `run_q1(run, …, version: str | None = None)` : écrit dans `RESULTS/"q1"/(version or tax["version"])` quand `out_dir` est absent.
  - `run_q2(run, …, version: str | None = None, q1_version: str | None = None)` : lit Q1 dans `q1_version or version or tax["version"]`. Le contrôle devient `stamp(q1_dir) is not None or q1_version == version`. Q1 du même mois, pas encore tamponné, est donc accepté. Écrit dans `RESULTS/"q2"/(version or tax["version"])`.
  - `run_origin(run, version: str | None = None)`.
  - `call_signal(version)` : inchangé (déjà paramétré).
  - `resummarise(d)` : inchangé.

- [ ] **Étape 1 : écrire le test qui échoue** `test_q2_accepts_same_month_q1`. Simuler `tmp_path/q1/2027-01` sans tampon. Vérifier que `run_q2(..., version="2027-01", q1_version="2027-01", limit=0)` ne lève pas l'erreur « Q1 doit être validé ». Vérifier que `q1_version="2026-12"`, sans tampon, la lève. Monkeypatcher `RESULTS`, `current` et `scope` pour ne charger que des DataFrame vides.
- [ ] **Étape 2 : lancer le test.** Attendu : ÉCHEC, paramètre `version` inconnu.
- [ ] **Étape 3 : implémenter** les paramètres ci-dessus. Sans argument, le comportement ne change pas.
- [ ] **Étape 4 : lancer** `uv run pytest -q`. Attendu : PASS.
- [ ] **Étape 5 : commit** `J5 : Q1, Q2 et appels d'origine écrits dans une version choisie`.

### Task 3 : État sur la branche `etat` (`update/state.py`)

**Fichiers :**
- Créer : `eustrat/update/__init__.py`, `eustrat/update/state.py`
- Test : `tests/test_update.py`

**Interfaces :**
- Produit :
  - `restore(etat: Path, cache: Path = CACHE) -> dict` :
    - importe dans `cache/"llm.sqlite"` tous les `etat/"llm"/*.jsonl.gz`, par `INSERT OR IGNORE` sur `cache` et sur `calls` ;
    - copie `etat/"emb"/**` vers `cache/"emb"`, sans écraser ;
    - renvoie `{"llm": n_lignes_importées, "emb": n_fichiers}` ;
    - avec un dossier `etat` absent ou vide, renvoie des zéros.
  - `snapshot(etat: Path, day: str, cache: Path = CACHE) -> dict` :
    - écrit dans `etat/"llm"/f"{day}.jsonl.gz"` les seules entrées de `cache` absentes de tous les jsonl existants ;
    - une ligne par entrée : `{"t": "cache", "key", "response", "ts"}` ou `{"t": "calls", ...colonnes}` ;
    - pour `calls`, la clé de dédoublonnage est `(ts, run_id, request_id)` ;
    - copie les nouveaux `.npy` de `cache/"emb"` ;
    - n'écrit pas le fichier s'il n'y a aucune entrée ;
    - renvoie `{"llm": n, "emb": m}`.
  - `FORBIDDEN = ("raw", "processed", "hf")` : `snapshot` lève `ValueError` si `etat` contient un chemin dont une partie est dans `FORBIDDEN`.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_snapshot_restore_roundtrip` :
    - créer un `llm.sqlite` avec 2 entrées `cache`, 1 ligne `calls` et 1 `.npy` ;
    - `snapshot` donne `{"llm": 3, "emb": 1}` ;
    - un second `snapshot` le même jour donne `{"llm": 0, "emb": 0}` ;
    - `restore` vers un cache vide donne `{"llm": 3, "emb": 1}`, et les réponses sont identiques.
  - `test_restore_missing_branch` : `restore(tmp_path/"absent")` donne `{"llm": 0, "emb": 0}`.
  - `test_snapshot_refuses_raw` : la présence de `etat/"raw"/x` lève `ValueError`.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC, car le module est absent.
- [ ] **Étape 3 : implémenter** avec `sqlite3`, `gzip` et `json`. Créer les tables `cache` et `calls` si elles sont absentes, avec le schéma de `eustrat/llm.py` (`Ledger`).
- [ ] **Étape 4 : lancer** `uv run pytest tests/test_update.py -q`. Attendu : PASS.
- [ ] **Étape 5 : commit** `J5 : instantané et restauration du cache (branche etat)`.

### Task 4 : Contrôle des sources (`update/checks.py`)

**Fichiers :**
- Créer : `eustrat/update/checks.py`
- Test : `tests/test_update.py`

**Interfaces :**
- Produit :
  - `EXPECTED: dict[str, list[str]]` : pour chaque fichier de `data/processed/stage` (`calls`, `ft_projects`, `ft_participants`, `cordis_projects`, `cordis_participants`, `fts`), les colonnes qu'utilise `dataset.build`. Les relever dans `eustrat/dataset.py`.
  - `volumes(stage: Path) -> dict[str, int]`.
  - `check(stage: Path, previous: dict[str, int] | None) -> list[str]` : renvoie un message par écart :
    - « {nom} : colonne absente {col} » ;
    - « {nom} : fichier absent » ;
    - « {nom} : {n} lignes contre {p} le mois précédent (seuil 80 %) ».

- [ ] **Étape 1 : écrire le test qui échoue** `test_check_sources`. Écrire des parquet conformes pour les 6 noms : `check` renvoie `[]`. Retirer une colonne attendue : un message contient « colonne absente ». Comparer un volume de 79 à `previous` de 100 : un message contient « seuil 80 % ». Avec 80 contre 100 : aucun message.
- [ ] **Étape 2 : lancer le test.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter** en lisant le schéma seul (`pyarrow.parquet.read_schema`) et le nombre de lignes (`ParquetFile(...).metadata.num_rows`).
- [ ] **Étape 4 : lancer le test.** Attendu : PASS.
- [ ] **Étape 5 : commit** `J5 : contrôle du format et du volume des sources`.

### Task 5 : Journal et écarts (`update/journal.py`)

**Fichiers :**
- Créer : `eustrat/update/journal.py`
- Test : `tests/test_update.py`

**Interfaces :**
- Produit :
  - `diff(prev: str, new: str) -> dict` (versions) :
    - `new_calls` et `new_projects` : identifiants présents dans la nouvelle version, absents de l'ancienne ;
    - `status_shares` : la part des projets par statut dans chaque version, et leur écart ;
    - `priority_changes` : les priorités dont la catégorie Q1 change, lues dans `priorities_summary`.
  - `write(out: Path, data: dict) -> None` : écrit `journal.json` et `journal.md`, en français, avec des titres et des listes, et sans chiffre absent de `data`.
  - `queued_texts(cands: pd.DataFrame, known: pd.DataFrame) -> pd.DataFrame` : les candidats dont l'`url` est absente de `config/corpus_candidates.csv`.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_diff` : deux versions factices sous `tmp_path`, avec `calls_summary`, `projects_summary` et `priorities_summary`.
    - Attendus : `new_calls == ["T3"]`, `new_projects == ["P3"]`.
    - L'écart de « concordant » vaut `-0.1` à 1e-9 près.
    - `priority_changes == [{"priority_id": "P01", "avant": "décliné", "après": "partiel"}]`.
  - `test_queued_texts` : une URL nouvelle sur trois.
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** Relever les noms exacts des colonnes de statut et de catégorie dans les parquet de `results/q1/v1` et `results/q2/v1`.
- [ ] **Étape 4 : lancer les tests.** Attendu : PASS.
- [ ] **Étape 5 : commit** `J5 : journal de mise à jour et écarts entre versions`.

### Task 6 : Orchestration (`update/monthly.py`, `update/alert.py`, CLI)

**Fichiers :**
- Créer : `eustrat/update/monthly.py`, `eustrat/update/alert.py`
- Modifier : `eustrat/cli.py`. Remplacer `cmd_update` par `cmd_monthly` et ajouter la commande `monthly` avec les options `--etat PATH` (par défaut `data/etat`) et `--simulate-format-change`.
- Test : `tests/test_update.py`

**Interfaces :**
- Consomme : Tasks 1 à 5.
- Produit :
  - `run_monthly(etat: Path, today: date, simulate_format_change: bool = False) -> dict`. Étapes, chacune notée dans `steps: list[{"step", "status": "fait"|"non faite"|"échec", "detail"}]` :
    1. `restore` ;
    2. ingest avec `refresh=True`, où un `SourceError` est un échec ;
    3. `checks.check(stage, previous)`, où `previous` vient de `journal.json` de la version courante (s'il existe) et où une liste non vide est un échec (`--simulate-format-change` retire une colonne de `calls` après l'ingest) ;
    4. `run_q1(version=V)` ;
    5. `run_q2(version=V, q1_version=V)` ;
    6. `run_origin(version=V)` ;
    7. `resummarise` sur `q2/V` ;
    8. `persons.detect` ;
    9. corpus candidates, où un `SourceError` ou une erreur HTTP 403/429 vaut « non faite » ;
    10. `diff(results_version(), V)` ;
    11. écrire `PUBLISHED` (`run_id`, `date`, `sha256` des parquet) dans `q1/V` et `q2/V` ;
    12. `publish(V)` ;
    13. `export.build()` ;
    14. `build_report()` ;
    15. `journal.write(results/"updates"/V, …)`.

    En cas d'échec, rien n'est publié (`CURRENT` reste inchangé), le journal est écrit avec l'étape fautive, et `snapshot` est quand même appelé. Renvoie `{"version", "ok": bool, "steps", "journal": path}`.
  - `alert.open_issue(title: str, body: str) -> str | None` : `gh api repos/{owner}/{repo}/issues -f title -f body`, avec le dépôt tiré de `git remote get-url origin`. Renvoie l'URL, ou `None` si l'appel est refusé, et le journal le note.
  - `cmd_monthly` : appelle `run_monthly`, puis `open_issue` si `ok` est faux. Le code de sortie vaut 1 en cas d'échec.

- [ ] **Étape 1 : écrire les tests qui échouent**
  - `test_monthly_failure_keeps_current` :
    - monkeypatcher l'ingest pour écrire des stage conformes, et les étapes Q1 à rapport par des fonctions qui notent leur appel ;
    - avec `simulate_format_change=True` : `ok` est faux, `CURRENT` est inchangé, `run_q1` n'est pas appelé, `snapshot` est appelé, et le journal existe avec une étape `"échec"` dont le `detail` contient « colonne absente ».
  - `test_monthly_success_publishes` : avec les mêmes simulations sans altération, `CURRENT == "2027-01"` et `q1/2027-01/PUBLISHED` existe.
  - `test_corpus_blocked_is_not_failure` : la liste des candidats lève `SourceError("429")` ; `ok` est vrai et l'étape vaut « non faite ».
  - `test_source_error_is_failure` : l'ingest lève `SourceError("F&T 503")` ; `ok` est faux, `CURRENT` est inchangé, et l'étape « ingest » vaut « échec ».
- [ ] **Étape 2 : lancer les tests.** Attendu : ÉCHEC.
- [ ] **Étape 3 : implémenter.** L'ingest est extrait de `cmd_ingest` dans une fonction `ingest(run, refresh: bool, tolerate_missing: bool)` de `cli.py`. `cmd_ingest` l'appelle avec `tolerate_missing=True`, et `run_monthly` avec `False`.
- [ ] **Étape 4 : lancer** `uv run pytest -q`. Attendu : PASS.
- [ ] **Étape 5 : commit** `J5 : orchestration mensuelle, alerte par issue GitHub`.

### Task 7 : Script de session, tâche planifiée, test de bout en bout

**Fichiers :**
- Créer :
  - `scripts/monthly.sh` ;
  - `docs/MISE_A_JOUR.md`, qui décrit le fonctionnement, ce que contient la branche `etat`, comment relancer et comment lire le journal.
- Modifier :
  - `docs/HYPOTHESES.md` : H-26 (conception J5) et C-14 (test de bout en bout) ;
  - `eustrat/app/pages.py` : un bandeau « publiée automatiquement, non revue » quand `stamp` vaut `kind == "publiée automatiquement"`.

**Interfaces :**
- `scripts/monthly.sh [--simulate-format-change]` :
  1. `git fetch origin etat`. Si la branche existe, `git worktree add data/etat origin/etat` ; sinon, créer un worktree orphelin `etat`.
  2. Installer les dépendances (`uv sync` ou `uv pip install -r requirements.txt`).
  3. `uv run python -m eustrat monthly --etat data/etat`.
  4. Dans tous les cas, commit et push de `data/etat` sur `etat` s'il y a des changements.
  5. Si le code de sortie vaut 0, `git add results docs` sur `main`, commit `Mise à jour mensuelle AAAA-MM`, puis push.
  6. Pousser avec 4 tentatives et une attente croissante.

  Le script ne contient aucun secret : l'authentification passe par la session.

- [ ] **Étape 1 : lancer `scripts/monthly.sh` dans cette session.**
  - C'est la première exécution, qui crée la branche `etat` (environ 150 Mo).
  - Lancer en arrière-plan, et relancer si la tâche est coupée à 2 h.
  - Attendu : sortie 0, `results/CURRENT` contient `2026-12`, le journal est écrit, et la branche `etat` est poussée.
- [ ] **Étape 2 : relancer.** Attendu : le journal montre un nombre d'appels au modèle proche de 0 (tout vient du cache) et la même version est réécrite.
- [ ] **Étape 3 : lancer `scripts/monthly.sh --simulate-format-change`.** Attendu : sortie 1, une issue ouverte (URL dans le journal, ou « refusé » noté), `CURRENT` inchangé, rien de poussé sur `main`. Fermer l'issue de test par `gh api -X PATCH …/issues/N -f state=closed`.
- [ ] **Étape 4 : vérifier qu'aucun nom de personne n'est sur la branche.** Pour chaque nom masqué de `natural_persons` × `company_participations`, chercher dans `zcat data/etat/llm/*.jsonl.gz`. Attendu : 0 occurrence.
- [ ] **Étape 5 : créer la tâche planifiée.**
  - `create_trigger` avec `create_new_session_on_fire=true`, `cron_expression="CRON_TZ=Europe/Paris 17 3 2 * *"`, `notifications={"push": true}`, `initiation="human_request"`.
  - Prompt autonome : « Dans le dépôt eu-strat, lancer `bash scripts/monthly.sh` en arrière-plan (relancer s'il est interrompu, le cache reprend le travail), puis résumer le journal results/updates/<version>/journal.md : version, nouveaux appels et projets, écarts, étapes non faites ou en échec, URL de l'issue s'il y en a une. Ne rien contourner si un site refuse l'accès. »
- [ ] **Étape 6 : déclencher la tâche une fois avec `fire_trigger`.** Suivre la session avec `list_events`. Attendu : la session termine et le journal est poussé.
- [ ] **Étape 7 : commit et push.** Message : `J5 : script mensuel, tâche planifiée, test de bout en bout (C-14)`.
