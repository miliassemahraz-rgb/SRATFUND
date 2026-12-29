# Module causalité (effet d'une annonce phare sur le budget des appels) : plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** compléter l'historique figé avec les programmes de travail 2020 et 2021, estimer par vague (Callaway et Sant'Anna) l'effet de l'entrée d'une priorité dans un document phare sur le budget de ses appels, trancher « démontré / non démontré » selon le seuil § 6 écrit sur disque avant tout calcul, et, seulement si l'effet est démontré, tester la variante « modèle retenu + Δθ » sur le passé et ne l'adopter que si elle bat le modèle retenu ; publier le résultat (JSON, CSV, note, tableau de bord, export, données de l'onglet du site).

**Architecture :** l'ajout au corpus est un chemin à part, en ajout seul, dans `eustrat/forecast/history.py` (vérification CELEX et collecte unitaire dans `eustrat/corpus/`), avec la méthode, le modèle et la version de consigne de l'historique. Le calcul causal est fait de fonctions pures numpy/pandas : `eustrat/forecast/causalite.py` (années d'entrée, panneau, ATT(g, t), agrégation, intervalles, contrôle à effets fixes, placebos, seuil et décision) et `eustrat/forecast/causalite_variante.py` (Δθ, réestimation par pli sans fuite, test sur le passé réutilisant les plis de `backtest.py`, règle d'adoption, application). `eustrat/forecast/causalite_run.py` écrit d'abord la règle, puis calcule et écrit `causalite.json`, `causalite_delais.csv` et `causalite_site.csv` ; `backtest.json` n'est réécrit que si la variante est adoptée. `run.forecast`, la note, le tableau de bord et l'export lisent ces sorties.

**Tech Stack :** Python 3.13, numpy, pandas, pytest (`uv run pytest -q`), Streamlit/Altair (tableau de bord). Aucune nouvelle dépendance ; ni statsmodels ni sklearn dans les modules causalité.

**Spec :** `docs/superpowers/specs/2026-12-29-causalite-design.md` (approuvée le 29/12/2026 ; elle fait autorité).

**Exécution :** développeurs sonnet (effort moyen), TDD strict : chaque test est vu en échec avant d'écrire le code. Seul l'orchestrateur commit (étapes « Commit (orchestrateur) »). Les exécutions réelles (Task 3 : téléchargement et extraction ; Task 14 : estimation) sont lancées par l'orchestrateur. La publication web de l'onglet « Causalité » est faite par l'orchestrateur, hors plan, à partir de `causalite_delais.csv` et `causalite_site.csv`. Au départ : `uv run pytest -q` → 299 passed.

## Global Constraints

- **Aucune estimation causale sur les données réelles avant la Task 14.** Les Tasks 4 à 13 ne testent que sur des données synthétiques (fixtures, `monkeypatch`, `tmp_path`), sans réseau ni modèle de langue. Ne lancer ni `forecast-causalite`, ni `forecast`, ni `forecast-note`, ni `export` avant la Task 14.
- Règle écrite avant tout calcul (spec § 6 et § 7) : la règle du seuil et la règle d'adoption de la variante sont écrites dans `causalite.json` (clé `regle`, horodatage `ecrite_le`) avant le premier calcul d'ATT ; elles ne se changent pas après lecture des résultats (tout écart = hypothèse nouvelle à faire valider).
- Valeurs fixées par la spec, sans réglage : `SEED = 20261229` ; `N_TIRAGES = 999` (rééchantillonnage et placebos) ; `MIN_TEMOINS = 5` ; vagues traitées `VAGUES = (2022, 2023, 2024, 2025)` ; années du résultat `ANNEES = 2021…2026` (2027 exclu) ; délais publiés `DELAIS = (-3, -2, -1, 0, 1, 2)` ; avant `(-3, -2)` ; après `(0, 1, 2)` ; intervalle à 95 % par percentiles 2,5 et 97,5 ; document phare = `doc_type` ∈ {`programme_de_travail`, `orientations_politiques`}.
- Résultat : y_it = `log1p(B_it / 1e6)`, B_it = `models.target(t)` (appels « déclinés » ouverts l'année t, mêmes liens et pondération que C), 0 les années sans appel ; non pondéré par le budget (chaque priorité compte pour un).
- Seuil § 6 (comparaisons strictes) : (1) aucun intervalle des délais −3, −2 n'exclut 0, et |moyenne des délais −3, −2| < 0,5 × |effet moyen après| ; (2) l'intervalle de l'effet moyen après exclut 0 (bas > 0 ou haut < 0) ; (3) part des placebos où |effet placebo| ≥ |effet observé| < 0,05. Sinon « effet non démontré » avec la condition qui échoue ; sans aucune case après estimable : « effet non démontré (données insuffisantes) ».
- Variante (§ 7) : ĝ_i = score du modèle retenu + Δθ_e, e = (T+1) − E_i, Δθ_e = θ_e − θ_{e−1}, θ_{−1} = 0 ; Δθ = 0 hors e ∈ {0, 1, 2}, pour E_i < 2022 (vagues 2019, 2020, 2021) et pour les priorités jamais entrées ; horizon 2027-2028 seulement, 2028-2034 inchangé. Adoption : effet démontré ET bat le modèle retenu en moyenne sur les plis estimables ET recul de la corrélation de rang 2026 ≤ 0,02 (tolérance `1e-9` : exactement 0,02 passe).
- Le modèle de base est toujours lu par `causalite_variante.modele_applique(bt)` (= « R » si `adoption_R.applique`, sinon `modele_retenu`) ; nom de la variante : base + `SUFFIXE = "+causal"`. `backtest.json` n'est réécrit que si la variante est adoptée ; `VALIDATED` n'est jamais réécrit par le code : il devient invalide par son empreinte (`app.data.forecast_validated()` faux) jusqu'à la revalidation du commanditaire.
- Mentions, texte exact (spec § 9) :
  `MENTION_CAUSALE = "estimation causale sous hypothèses (tendances parallèles, pas d'autre changement simultané propre aux priorités entrées) ; fiabilité non vérifiée par des humains"` (à côté de chaque résultat : JSON, CSV, note, tableau de bord, export, site) ;
  `MENTION_CONTROLE = "contrôle : peut être biaisé avec des entrées échelonnées"` (à côté du contrôle à effets fixes) ;
  la mention existante « un score n'établit pas de lien de cause à effet » reste sur les scores ; si la variante est retenue, elle devient `MENTION_SCORE_VARIANTE = "Le score de position n'établit pas de lien de cause à effet ; seul l'effet des annonces phares (onglet Causalité) est estimé de façon causale, sous hypothèses."`.
- Jamais « hausse » / « baisse » (ni `hauss*` / `baiss*`) pour une priorité dans une valeur, un nom de colonne ou un texte publié, sauf les noms de mesures (« Top 20 des hausses », `precision_top20_hausse`). Libellés de position : uniquement H-35 (`coverage.POSITION_LABELS`). Un effet s'écrit « écart » (signé, échelle log), jamais « hausse ».
- Aucun total de montants prévus. Aucune entreprise nommée (ni `pic` ni `name`). Aucune donnée de personne physique. Effets publiés : moyens par vague et par délai seulement, jamais par priorité (les années d'entrée par priorité, elles, sont publiées avec leur source).
- Traçabilité : chaque année d'entrée cite `doc_id`, date, URL du premier document phare ; `causalite.json` porte `run_id`, empreintes (sha256[:16]) des entrées, graine et nombre de tirages ; les chiffres de la note sont des faits tracés (`F.add` / `F.pct` / `F.txt` avec source).
- Étape de données : même méthode (`taxonomy.extract.extract_commitments`, `forecast.assign.assign`), même modèle, même effort et même version de consigne que l'historique (référence : exécution `20261205T122831Z-8bde28` — extraction `claude-haiku-5-5`, `low`, `e5ff0721a2ed` ; rattachement `historique-assign` `claude-haiku-5-5`, `low`, `fae1c6355796`), par le relais `claude -p` déjà configuré (`settings.yaml`, limites de débit du relais) ; téléchargements par `eustrat.http.fetch` (limites et reprises existantes). Ajout seul : les lignes existantes de `commitments_assigned.parquet`, du manifeste, des unités et de `commitments.parquet` restent identiques, aucune colonne ajoutée ; la trace est dans `meta.json` (`ajouts`). Une référence CELEX introuvable ou non conforme est signalée, jamais remplacée. Un refus d'accès (403, 429 persistant, erreur de source) arrête l'ajout sans rien écrire : aucun contournement.
- CSV : `index=False, encoding="utf-8-sig"`, en-têtes français (convention de `eustrat/export.py`). JSON : aucun `NaN` (valeurs absentes en `null`).
- Aucun secret dans le code, les tests ou les variables d'environnement.

## Review Focus

1. **Dates et doublons des engagements** : programme de travail de l'année N publié en octobre N−1 (compte en N−1, la date du texte fait foi), même `commitment_id` présent dans la v1 et l'historique, deux documents phares à la même date, ligne `exclusion_reason` renseignée : l'année et le document cités restent uniques et stables (date la plus ancienne, puis `doc_id` le plus petit), les exclues ne comptent jamais. → `test_entry_years_egalites_et_doublons` (Task 4).
2. **Case à la frontière du minimum de témoins (4 contre 5) et effet après sans case estimable** : 4 témoins = « non estimable », 5 = estimable ; délai sans case publié « non estimable » ; décision « effet non démontré (données insuffisantes) » ; JSON valide (`null`, jamais `NaN`). → `test_min_temoins_quatre_cinq` (Task 5), `test_build_donnees_insuffisantes_json_valide` (Task 10).
3. **`backtest.json` qui ne correspond plus aux entrées actuelles** (l'ajout 2020-2021 change les signaux politiques de A et B ; une ancienne version de backtest) : le test de la variante s'arrête avec une erreur explicite au lieu de comparer à des métriques périmées. → `test_variante_refuse_backtest_perime` (Task 9).
4. **Relance de `forecast-causalite`** : règle identique → `ecrite_le` d'origine conservé ; règle changée → ancienne gardée dans `regles_precedentes` ; adoption jamais appliquée deux fois (pas de « C+causal+causal ») ; sans adoption, `backtest.json` identique à l'octet. → `test_regle_horodatage_conserve` (Task 10), `test_apply_adoption_idempotente_et_neutre` (Task 9).
5. **Prévision avec `causalite.json` absent, « non démontré », ou horizon 2028-2034** : score identique au modèle de base, colonnes de la variante présentes et vides, jamais de Δθ sur 2028-2034. → `test_forecast_sans_causalite_inchange` (Task 11).

---

## Fichiers

- Modify : `eustrat/corpus/candidates.py` (`verify_celex`), `eustrat/corpus/collect.py` (`collect_one`, utilisé par `collect`)
- Modify : `eustrat/forecast/history.py` (`add_flagship_documents`, contrôle de méthode) ; Create : `config/corpus_ajout_2020_2021.yaml`
- Create : `eustrat/forecast/causalite.py` (données, estimateur, inférence, contrôle, seuil, décision)
- Create : `eustrat/forecast/causalite_variante.py` (Δθ, réestimation par pli, test sur le passé, adoption)
- Create : `eustrat/forecast/causalite_run.py` (règle d'abord, assemblage, JSON et CSV, textes du site)
- Modify : `eustrat/cli.py` (`history-add-flagship`, `forecast-causalite`)
- Modify : `eustrat/forecast/run.py` (variante dans `forecast`, colonnes, meta)
- Modify : `eustrat/forecast/note.py` (section « Effet des annonces phares »)
- Modify : `eustrat/app/data.py`, `eustrat/app/dashboard_forecast.py`, `eustrat/app/pages_forecast.py`, `eustrat/export.py`
- Modify : `docs/HYPOTHESES.md` (H-38)
- Test : `tests/test_causalite.py` (nouveau ; docstring `"""Tests H-38 (module causalité) : aucun appel réseau ni modèle."""`, puis `import json`, `import re`, `from types import SimpleNamespace`, `import numpy as np`, `import pandas as pd`, `import pytest`), `tests/test_forecast.py`, `tests/test_dashboard_forecast.py`, `tests/test_app.py` (conventions existantes : imports dans les tests, `monkeypatch`, `tmp_path`).

Fixture commune (dans `tests/test_causalite.py`, réutilisée par les Tasks 5 à 11) :
`_panel(effects={0: .5, 1: 1.0, 2: 1.5}, sizes={2022: 3, 2023: 3, 2024: 3, 2025: 3}, never=6, noise=0.0, seed=1) -> tuple[pd.DataFrame, pd.Series]` : priorités `P001…`, colonnes 2021…2026, y_it = i/10 + 0,1·(t − 2021) + δ_{min(t−E_i, 2)} pour t ≥ E_i (+ bruit normal × `noise`) ; E en `Int64`, `<NA>` pour les jamais entrées. Aussi : `_run()` = `SimpleNamespace(id="t", warnings=[], warn=<ajoute à warnings>, record={"models": {}, "prompts": {}}, count=lambda *a: None, output=lambda *a, **k: None)` ; `_com_from(E)` = une ligne `programme_de_travail` (datée du 1er mars de l'année d'entrée, `doc_id` et `url` dérivés de la priorité) par priorité entrée.

---

### Task 1 : vérification CELEX et collecte d'un document

**Files :** Modify `eustrat/corpus/candidates.py`, `eustrat/corpus/collect.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Produces :
  - `candidates.verify_celex(celex: str, title_pattern: str, date: str) -> dict` → `{"celex", "statut", "titre", "date"}`, `statut` ∈ {`"vérifiée"`, `"introuvable"`, `"non conforme"`}. Requête SPARQL sur `SPARQL` (titre anglais et `cdm:work_date_document` du CELEX exact, appel par `fetch_json` du module). « vérifiée » = date identique ET `re.search(title_pattern, titre, re.I)`. Aucune recherche de remplacement.
  - `collect.collect_one(d: dict, items: dict) -> tuple[str, dict]` : texte et ligne de manifeste `ok` (colonnes `doc_id, type, title, date, url, format, sha256, n_chars, status, fetched_at`, mêmes valeurs que `collect`), texte écrit dans `TEXT_DIR / f"{doc_id}.txt"` ; lève `SourceError` sans l'attraper. `collect` l'appelle dans sa boucle (comportement inchangé).

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def test_verify_celex_statuts(monkeypatch):
    from eustrat.corpus import candidates as Cd
    rep = {"52020DC0037": [("2020-01-29", "Commission Work Programme 2020 A Union that strives for more")],
           "52020DC0690": [("2020-10-19", "Report on competition policy")]}
    def fake(url, params=None, headers=None):
        c = re.search(r'"(\d{5}DC\d{4})"', params["query"]).group(1)
        return {"results": {"bindings": [{"date": {"value": d}, "title": {"value": t}} for d, t in rep.get(c, [])]}}
    monkeypatch.setattr(Cd, "fetch_json", fake)
    ok = Cd.verify_celex("52020DC0037", r"work programme 2020", "2020-01-29")
    assert ok["statut"] == "vérifiée" and ok["date"] == "2020-01-29" and ok["titre"].startswith("Commission")
    assert Cd.verify_celex("52020DC0690", r"work programme 2021", "2020-10-19")["statut"] == "non conforme"
    assert Cd.verify_celex("52020DC9999", r"work programme", "2020-01-01")["statut"] == "introuvable"

def test_collect_one_ligne_de_manifeste(monkeypatch, tmp_path):
    from eustrat.corpus import collect as Co
    meta = {"format": "xhtml", "url": "https://publications.europa.eu/resource/celex/52020DC0037",
            "files": [{"sha256": "ab" * 32, "fetched_at": "2026-12-29T00:00:00+00:00"}]}
    monkeypatch.setattr(Co, "TEXT_DIR", tmp_path)
    monkeypatch.setattr(Co, "fetch_cellar", lambda celex, items: ("texte du programme", meta))
    d = {"doc_id": "52020DC0037", "type": "programme_de_travail", "title": "WP 2020", "date": "2020-01-29",
         "source": "cellar", "celex": "52020DC0037"}
    text, row = Co.collect_one(d, {})
    assert list(row) == ["doc_id", "type", "title", "date", "url", "format", "sha256", "n_chars", "status", "fetched_at"]
    assert row["status"] == "ok" and row["sha256"] == "ab" * 8 and row["url"] == meta["url"]
    assert (tmp_path / "52020DC0037.txt").read_text(encoding="utf-8") == text
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -q` → FAIL (`AttributeError: verify_celex`, `collect_one`).
- [ ] **Step 3 : implémenter** `verify_celex` (requête `CELEX_QUERY`, même préfixe que `QUERY`, filtre `?celex = "<celex>"^^xsd:string`) et `collect_one` (extraire le corps du `try` de `collect`).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 301 passed (dont `test_collect_dedupes_doc_listed_in_yaml_and_csv` inchangé).
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(corpus): vérification CELEX et collecte d'un document (H-38)"`

---

### Task 2 : ajout des programmes de travail 2020 et 2021 à l'historique figé (ajout seul)

**Files :** Modify `eustrat/forecast/history.py`, `eustrat/cli.py` ; Create `config/corpus_ajout_2020_2021.yaml` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : `verify_celex`, `collect_one` (Task 1) ; `corpus.collect.cellar_items`, `corpus.segment.segment_text`, `taxonomy.extract.extract_commitments`, `forecast.assign.assign`, `taxonomy.freeze.current` (existants).
- Produces :
  - `config/corpus_ajout_2020_2021.yaml` : deux documents `programme_de_travail`, source `cellar` : `52020DC0037` (« Commission Work Programme 2020 », date `"2020-01-29"`, `verifier_titre: "work programme 2020"`) et `52020DC0690` (« Commission Work Programme 2021 », date `"2020-10-19"`, `verifier_titre: "work programme 2021"`) ; en tête : `# H-38 : CELEX à vérifier à l'exécution ; une référence introuvable est signalée, jamais remplacée`.
  - `history.AJOUT_YAML`, `history.METHODE_REFERENCE = {"run_id": "20261205T122831Z-8bde28", "extraction": {"model": "claude-haiku-5-5", "effort": "low", "prompt_version": "e5ff0721a2ed"}, "rattachement": {"model": "claude-haiku-5-5", "effort": "low", "prompt_version": "fae1c6355796"}}`.
  - `history.check_method() -> None` : compare `settings()["llm"]` (modèles et efforts `extraction` / `classification`), `taxonomy.extract.PROMPT_VERSION` et `taxonomy.recover.PROMPT_VERSION` à `METHODE_REFERENCE` ; lève `RuntimeError("méthode différente de l'historique : …")` en nommant l'écart.
  - `history.add_flagship_documents(run, yaml_path=AJOUT_YAML, llm=None) -> dict` → `{"ajoutes": list[str], "deja_presents": list[str], "introuvables": list[dict], "engagements": int, "rattaches": int, "ids": [premier, dernier] | []}`. Ordre : `check_method()` (avant tout accès réseau) ; `verify_celex` par document (non « vérifiée » → `run.warn`, listé, ignoré) ; documents déjà au manifeste ignorés ; collecte de tous les nouveaux par `collect_one` — une `SourceError` lève `RuntimeError(f"… {celex} : {e} ; ajout interrompu, rien n'est écrit")` avant toute écriture ; segmentation (`segment_text`, `is_pdf = format == "pdf"`) ; extraction sur fichiers temporaires `A.HIST_PROCESSED / f"ajout_{run.id}"` ; identifiants `HC` + 6 chiffres numérotés après le plus grand existant ; `date`, `doc_type`, `url` tirés du manifeste ; `assign(…, purpose="historique-assign")` ; `added_reextraction = False`. Écriture seulement après le contrôle `new.iloc[:len(old)]` égal à `old` (`pd.testing.assert_frame_equal`) : `commitments_assigned.parquet`, manifeste, unités et `commitments.parquet` de l'historique complétés en fin de fichier, colonnes inchangées ; `meta.json` : clés existantes inchangées, liste `ajouts` complétée par `{"run_id", "objet": "programmes de travail 2020 et 2021 (H-38)", "documents", "celex_verifies", "introuvables", "engagements", "rattaches", "ids", "methode": METHODE_REFERENCE}`.
  - CLI `history-add-flagship` : imprime documents ajoutés, introuvables, engagements et rattachés.

- [ ] **Step 1 : écrire les tests qui échouent** — fixture `_hist(tmp_path, monkeypatch)` : `A.HIST_PROCESSED`, `A.HIST_RESULTS` et `collect.TEXT_DIR` dans `tmp_path`, un historique de 3 engagements `HC000001…HC000003` (colonnes de l'historique réel), manifeste et unités d'un document, `meta.json` `{"run_id": "ancien", "engagements": 3}` ; faux `verify_celex`, `cellar_items`, `collect_one` (texte de deux paragraphes de plus de 60 caractères), `extract_commitments` (écrit et renvoie 2 engagements `C000001`, `C000002` du document `52020DC0037`), `assign` (rattache le premier à `P01`, le second hors taxonomie), `current` ; `_yaml(tmp_path, celexes)` écrit un YAML au format de `corpus_ajout_2020_2021.yaml` limité à ces CELEX et renvoie son chemin.

```python
def test_ajout_programmes_lignes_existantes_inchangees(monkeypatch, tmp_path):
    from eustrat.forecast import history as H, assign as A
    old, run = _hist(tmp_path, monkeypatch), _run()
    res = H.add_flagship_documents(run, yaml_path=_yaml(tmp_path, ["52020DC0037"]))
    new = pd.read_parquet(A.HIST_RESULTS / "commitments_assigned.parquet")
    pd.testing.assert_frame_equal(new.iloc[:3].reset_index(drop=True), old)
    assert list(new.columns) == list(old.columns)
    assert new.commitment_id.iloc[3:].tolist() == ["HC000004", "HC000005"] and res["ids"] == ["HC000004", "HC000005"]
    add = new.iloc[3:]
    assert set(add.doc_type) == {"programme_de_travail"} and set(add.date) == {"2020-01-29"}
    assert add.priority_id.tolist()[0] == "P01" and add.exclusion_reason.tolist()[1] == "hors taxonomie"
    meta = json.loads((A.HIST_RESULTS / "meta.json").read_text())
    assert meta["run_id"] == "ancien" and meta["engagements"] == 3 and meta["ajouts"][0]["run_id"] == run.id

def test_ajout_refus_acces_rien_ecrit(monkeypatch, tmp_path):
    from eustrat.forecast import history as H, assign as A
    from eustrat.http import SourceError
    _hist(tmp_path, monkeypatch)
    before = {p.name: p.read_bytes() for d in (A.HIST_PROCESSED, A.HIST_RESULTS) for p in d.glob("*.*")}
    monkeypatch.setattr(H, "collect_one", lambda d, items: (_ for _ in ()).throw(SourceError("HTTP 403")))
    with pytest.raises(RuntimeError, match="interrompu"):
        H.add_flagship_documents(_run(), yaml_path=_yaml(tmp_path, ["52020DC0037"]))
    assert {p.name: p.read_bytes() for d in (A.HIST_PROCESSED, A.HIST_RESULTS) for p in d.glob("*.*")} == before
```

  `test_ajout_reference_introuvable_signalee` : `verify_celex` renvoie « introuvable » pour `52020DC0690` → absent du manifeste, présent dans `res["introuvables"]` avec son statut, un avertissement dans `run.warnings`, aucun autre CELEX essayé à sa place. `test_ajout_methode_differente_refusee` : `settings()` avec `classification: claude-sonnet-5-5` → `RuntimeError` « méthode différente », et ni `verify_celex` ni `collect_one` appelés (espions). `test_ajout_idempotent` : deuxième appel → `deja_presents == ["52020DC0037"]`, `extract_commitments` non appelé, fichiers identiques. `test_cli_history_add_flagship` : comme `test_cli_reextraction_commands`, la commande appelle `add_flagship_documents`.

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "ajout or flagship" -v` → FAIL (`AttributeError: add_flagship_documents`).
- [ ] **Step 3 : implémenter** `METHODE_REFERENCE`, `check_method`, `add_flagship_documents`, le YAML et la commande CLI (`cmd_history_add_flagship`, aide « H-38 : programmes de travail 2020 et 2021 ajoutés à l'historique (ajout seul) »). `history.py` importe `collect_one`, `cellar_items`, `verify_celex` au niveau du module (les tests les remplacent par attribut).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 307 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(historique): ajout seul des programmes de travail 2020 et 2021, même méthode, CELEX vérifiés (H-38)"`

---

### Task 3 : exécution réelle de l'ajout (orchestrateur)

**Files :** sorties `results/taxonomy/v1/historique/commitments_assigned.parquet`, `meta.json`, `data/processed/historique/*`, `data/processed/corpus_text/52020DC*.txt`

- [ ] **Step 1 : état de départ** — `uv run pytest -q` → 307 passed ; copier `results/taxonomy/v1/historique/commitments_assigned.parquet` dans le dossier scratch ; noter son sha256 et ses 17 407 lignes.
- [ ] **Step 2 : ajout** — `uv run python -m eustrat history-add-flagship`. Si un CELEX est « introuvable » ou « non conforme » : **arrêter** et le signaler à l'utilisateur (aucune référence de remplacement). Si l'ajout est interrompu par un refus d'accès de publications.europa.eu : **arrêter** et le signaler, sans relance par un autre chemin.
- [ ] **Step 3 : contrôles** — script en lecture seule : les 17 407 premières lignes égales à la copie (`assert_frame_equal`) ; nouvelles lignes `doc_id` ∈ {`52020DC0037`, `52020DC0690`}, `model == "claude-haiku-5-5"`, `prompt_version == "e5ff0721a2ed"` ; `meta.json["ajouts"][-1]` présent ; nombre d'engagements et de rattachés par document imprimé. `backtest.json` n'est pas relancé (les signaux politiques de A et B changent, pas C : voir Review Focus 3).
- [ ] **Step 4 : Commit (orchestrateur)** — `git add results/taxonomy/v1/historique data/processed/historique && git commit -m "données : programmes de travail 2020 et 2021 ajoutés à l'historique (H-38)"` (le texte complet reste local si `data/processed/corpus_text` n'est pas suivi, comme pour l'historique).

---

### Task 4 : années d'entrée par priorité et panneau du résultat

**Files :** Create `eustrat/forecast/causalite.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Produces (dans `causalite.py`, docstring : spec, méthode, « estimation causale sous hypothèses ») :
  - Constantes des Global Constraints : `SEED, N_TIRAGES, MIN_TEMOINS, VAGUES, ANNEES, DELAIS, DELAIS_AVANT, DELAIS_APRES, PHARE`, `MENTION_CAUSALE`, `MENTION_CONTROLE`, `MENTION_SCORE_VARIANTE`, `NON_ESTIMABLE = "non estimable"`, `DEMONTRE = "effet démontré"`, `NON_DEMONTRE = "effet non démontré"`, `INSUFFISANT = "effet non démontré (données insuffisantes)"`.
  - `COMMITMENT_PATHS = (RESULTS / "taxonomy" / "v1" / "commitments_assigned.parquet", assign.HIST_RESULTS / "commitments_assigned.parquet")`.
  - `load_commitments(paths=COMMITMENT_PATHS) -> pd.DataFrame` : colonnes `commitment_id, priority_id, doc_id, date, doc_type, url, exclusion_reason` ; lignes `priority_id` non nul et `exclusion_reason` nul ; dédoublonnées par `commitment_id` (première occurrence).
  - `entry_years(com: pd.DataFrame, priorities: list[str], asof: str | None = None) -> pd.DataFrame` : index `priority_id` (toutes les priorités données, triées), colonnes `annee` (`Int64`, `<NA>` si jamais), `doc_id`, `date`, `url`, `doc_type` du premier document phare (date la plus ancienne, puis `doc_id` croissant) ; `asof` : seuls les engagements datés ≤ `asof`.
  - `outcome_panel(index, last: int = 2026) -> pd.DataFrame` : `lissage.panel_from({t: M.target(t) for t in range(2021, last + 1)}, years=tuple(range(2021, last + 1)), index=index)` (colonnes entières, 0 si absent ; `M.target` appelé par l'attribut du module, jamais pour une année > `last`).
  - `echantillon(E: pd.Series) -> pd.Index` : priorités dont E ∈ `VAGUES`, E > 2025 ou jamais (E < 2022 exclues : pas d'année avant dans la série).

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def _com(rows):
    cols = ["commitment_id", "priority_id", "doc_id", "date", "doc_type", "url", "exclusion_reason"]
    return pd.DataFrame(rows, columns=cols)

def test_entry_years_document_phare():
    from eustrat.forecast.causalite import entry_years
    com = _com([("C1", "P1", "COM-A", "2019-03-01", "communication", "u0", None),
                ("C2", "P1", "WP22", "2021-10-19", "programme_de_travail", "u1", None),
                ("C3", "P2", "PG19", "2019-07-16", "orientations_politiques", "u2", None),
                ("C4", "P3", "WP23", "2022-10-18", "programme_de_travail", "u3", None),
                ("C5", "P4", "COM-B", "2023-05-01", "communication", "u4", None)])
    e = entry_years(com, ["P1", "P2", "P3", "P4"])
    assert e.annee.to_dict() == {"P1": 2021, "P2": 2019, "P3": 2022, "P4": pd.NA}
    assert e.loc["P1", "doc_id"] == "WP22" and e.loc["P1", "url"] == "u1" and e.loc["P1", "date"] == "2021-10-19"
    assert pd.isna(entry_years(com, ["P3"], asof="2021-12-31").annee["P3"])         # pas encore connue

def test_outcome_panel_zeros_et_sans_annee_future(monkeypatch):
    from eustrat.forecast import models as M
    from eustrat.forecast.causalite import outcome_panel
    seen = []
    monkeypatch.setattr(M, "target", lambda t: seen.append(t) or (pd.Series({"P1": 1e6}) if t != 2022 else pd.Series(dtype=float)))
    Y = outcome_panel(["P1", "P2"], last=2023)
    assert list(Y.columns) == [2021, 2022, 2023] and max(seen) == 2023
    assert Y.loc["P1", 2021] == pytest.approx(np.log1p(1.0)) and Y.loc["P1", 2022] == 0 and (Y.loc["P2"] == 0).all()

def test_echantillon_exclut_vagues_sans_annee_avant():
    from eustrat.forecast.causalite import echantillon
    E = pd.Series({"A": 2019, "B": 2020, "C": 2021, "D": 2022, "E": 2025, "F": 2026, "G": pd.NA}, dtype="Int64")
    assert list(echantillon(E)) == ["D", "E", "F", "G"]
```

  Review Focus 1 — `test_entry_years_egalites_et_doublons` : `load_commitments` sur deux fichiers parquet `tmp_path` (v1 et historique) où `C9` figure dans les deux, une ligne phare `exclusion_reason = "hors taxonomie"` plus ancienne que la vraie entrée, et deux documents phares à la même date (`PG-2024-2029` et `52024DC0100`) → une seule ligne `C9`, l'exclue ignorée, `doc_id == "52024DC0100"` (plus petit), `annee == 2024`.
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "entry or panel or echantillon" -v` → FAIL (`ModuleNotFoundError: eustrat.forecast.causalite`).
- [ ] **Step 3 : implémenter** les constantes, `load_commitments`, `entry_years`, `outcome_panel`, `echantillon`.
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 311 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): années d'entrée dans un document phare et panneau du budget des appels (H-38)"`

---

### Task 5 : effets vague-année ATT(g, t), minimum de témoins, agrégation par délai

**Files :** Modify `eustrat/forecast/causalite.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : `ANNEES`, `VAGUES`, `MIN_TEMOINS` (Task 4).
- Produces :
  - `att_cells(Y: pd.DataFrame, E: pd.Series, waves=VAGUES, min_controls: int = MIN_TEMOINS) -> pd.DataFrame` : une ligne par (g, t) avec g−1 et t dans les colonnes de `Y`, t ≠ g−1, au moins un traité ; colonnes `g, t, e, att, n_traites, n_temoins, estimable` ; traités : E == g ; témoins : E > max(t, g−1) (jamais = +∞) ; ATT = moyenne traités (y_t − y_{g−1}) − moyenne témoins (y_t − y_{g−1}) ; `n_temoins < min_controls` → `estimable` faux, `att` NaN. Calcul sur tableaux numpy (`E` converti en float, `<NA>` → `np.inf`) : appelé 2 × 999 fois par le rééchantillonnage et les placebos.
  - `aggregate(cells: pd.DataFrame) -> dict` → `{"delais": {e: {"effet": float | None, "n_traites": int, "cases": int, "estimable": bool}} pour e ∈ DELAIS, "apres": {"effet": float | None, "n_traites": int, "cases": int}}` ; délai e = moyenne des ATT estimables de délai e pondérée par `n_traites` ; e = −1 : `effet` 0,0, `estimable` vrai (par construction) ; effet moyen après = moyenne pondérée par `n_traites` de toutes les cases estimables de délai 0, 1, 2 ; `None` si aucune case.
  - `estimate(Y, E) -> dict` = `{**aggregate(cells), "cases": cells}`.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def test_att_valeurs_exactes():
    from eustrat.forecast.causalite import estimate
    Y, E = _panel()
    est = estimate(Y, E)
    d = est["delais"]
    assert d[0]["effet"] == pytest.approx(.5) and d[1]["effet"] == pytest.approx(1.0) and d[2]["effet"] == pytest.approx(1.5)
    assert d[-3]["effet"] == pytest.approx(0) and d[-2]["effet"] == pytest.approx(0) and d[-1]["effet"] == 0.0
    assert (d[0]["n_traites"], d[1]["n_traites"], d[2]["n_traites"]) == (12, 12, 9)
    assert est["apres"]["effet"] == pytest.approx(31.5 / 33)
    c = est["cases"].set_index(["g", "t"])
    assert c.loc[(2025, 2022), "e"] == -3 and c.loc[(2024, 2026), "n_temoins"] == 6
    assert (2022, 2021) not in c.index                                   # t = g − 1 : base, pas de case

def test_min_temoins_quatre_cinq():
    from eustrat.forecast.causalite import att_cells, aggregate
    for never, ok in ((4, False), (5, True)):
        Y, E = _panel(never=never)
        c = att_cells(Y, E).set_index(["g", "t"])
        assert bool(c.loc[(2025, 2025), "estimable"]) is ok and (np.isnan(c.loc[(2025, 2025), "att"]) is not ok)
    Y, E = _panel(never=4)
    agg = aggregate(att_cells(Y, E))
    assert agg["delais"][2]["n_traites"] == 3 and agg["delais"][2]["effet"] == pytest.approx(1.5)   # vague 2022 seule

def test_apres_sans_case_estimable():
    from eustrat.forecast.causalite import estimate
    Y, E = _panel(sizes={2025: 3}, never=0)
    est = estimate(Y, E)
    assert est["apres"]["effet"] is None and est["delais"][0]["effet"] is None and est["delais"][0]["estimable"] is False
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "att or temoins or apres" -v` → FAIL (`ImportError: estimate`).
- [ ] **Step 3 : implémenter** `att_cells`, `aggregate`, `estimate` ; ajouter la fixture `_panel` au fichier de tests.
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 314 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): ATT par vague et par année, minimum de 5 témoins, effets par délai (H-38)"`

---

### Task 6 : intervalles, contrôle à effets fixes, placebos

**Files :** Modify `eustrat/forecast/causalite.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : `att_cells`, `aggregate`, `echantillon`, `SEED`, `N_TIRAGES` (Tasks 4-5).
- Produces :
  - `bootstrap(Y, E, n: int = N_TIRAGES, seed: int = SEED) -> dict` → `{"delais": {e: {"bas", "haut"}}, "apres": {"bas", "haut"}, "tirages_valides": {e: int, "apres": int}}`. Rééchantillonnage des priorités de `echantillon(E)` avec remise, **par strate d'année d'entrée** (chaque priorité garde sa vague ; effectif de chaque strate conservé). Ordre imposé : `rng = np.random.default_rng(seed)` ; à chaque tirage, strates par E croissant (jamais en dernier), priorités de la strate triées par identifiant, `rng.integers(0, n_s, size=n_s)`. Intervalle = `np.percentile(valeurs non nulles, [2.5, 97.5])` ; e = −1 : `bas = haut = 0.0` ; aucune valeur : `None`.
  - `twfe(Y, E) -> dict` → `{"coefficients": {e: float} pour e ∈ (-3, -2, 0, 1, 2), "mention": MENTION_CONTROLE}` : moindres carrés (`np.linalg.lstsq`) sur les priorités de `echantillon(E)`, indicatrices priorité, année (2021 en référence) et délai e = t − E pour e ∈ {−4, …, 4} \ {−1}, seulement pour les priorités des `VAGUES`.
  - `placebo(Y, E, observed: float | None, n: int = N_TIRAGES, seed: int = SEED) -> dict` → `{"p": float | None, "n": int, "resume": {"min", "q05", "mediane", "q95", "max"}}` : `rng = np.random.default_rng(seed)` ; priorités des `VAGUES` triées par identifiant ; à chaque tirage `rng.permutation` de leurs années d'entrée (effectifs par vague conservés, témoins inchangés) puis effet moyen après ; `p` = part (sur les tirages à effet calculable) des |placebo| ≥ |observé| ; `observed is None` → `p` None.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def test_bootstrap_sans_bruit_intervalle_ponctuel_et_reproductible():
    from eustrat.forecast.causalite import bootstrap
    Y, E = _panel()
    a, b = bootstrap(Y, E, n=50), bootstrap(Y, E, n=50)
    assert a == b
    assert a["delais"][1]["bas"] == pytest.approx(1.0) and a["delais"][1]["haut"] == pytest.approx(1.0)
    assert a["delais"][-1] == {"bas": 0.0, "haut": 0.0} and a["tirages_valides"]["apres"] == 50

def test_bootstrap_bruit_encadre_l_estimation():
    from eustrat.forecast.causalite import bootstrap, estimate
    Y, E = _panel(noise=.3, seed=7)
    ci, est = bootstrap(Y, E, n=200), estimate(Y, E)
    assert ci["apres"]["bas"] < est["apres"]["effet"] < ci["apres"]["haut"]

def test_twfe_effet_homogene():
    from eustrat.forecast.causalite import twfe, MENTION_CONTROLE
    Y, E = _panel(effects={0: 1.0, 1: 1.0, 2: 1.0})
    t = twfe(Y, E)
    assert t["mention"] == MENTION_CONTROLE and set(t["coefficients"]) == {-3, -2, 0, 1, 2}
    assert [t["coefficients"][e] for e in (0, 1, 2)] == pytest.approx([1.0, 1.0, 1.0], abs=1e-9)
    assert [t["coefficients"][e] for e in (-3, -2)] == pytest.approx([0.0, 0.0], abs=1e-9)

def test_placebo_une_seule_vague():
    from eustrat.forecast.causalite import placebo, estimate
    Y, E = _panel(sizes={2023: 6})
    obs = estimate(Y, E)["apres"]["effet"]
    p = placebo(Y, E, obs, n=30)
    assert p["p"] == 1.0 and p["n"] == 30 and set(p["resume"]) == {"min", "q05", "mediane", "q95", "max"}
    assert placebo(Y, E, None, n=30)["p"] is None
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "bootstrap or twfe or placebo" -v` → FAIL (`ImportError`).
- [ ] **Step 3 : implémenter** `bootstrap`, `twfe`, `placebo`.
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 318 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): intervalles par rééchantillonnage, contrôle à effets fixes, placebos (H-38)"`

---

### Task 7 : seuil « effet démontré » et décision

**Files :** Modify `eustrat/forecast/causalite.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Produces :
  - `decision_rule() -> dict` : `{"texte", "conditions": [str, str, str], "delais_avant": [-3, -2], "delais_apres": [0, 1, 2], "rapport_avant_apres": 0.5, "seuil_placebo": 0.05, "n_tirages": 999, "graine": 20261229, "min_temoins": 5, "comparaisons": "strictes", "si_echec": str}` ; les trois `conditions` reprennent mot pour mot les points 1 à 3 de la spec § 6 (avec la précision « le délai −1 vaut 0 par construction et n'entre pas dans cette moyenne »).
  - `decide(rule: dict, est: dict, ci: dict, plac: dict) -> dict` → `{"decision": DEMONTRE | NON_DEMONTRE | INSUFFISANT, "conditions": {"tendances_avant": bool, "effet_apres": bool, "placebos": bool}, "condition_echouee": list[str], "texte": str}`. Effet après `None` → `INSUFFISANT`. Tendances avant : délais avant estimables seulement ; aucun estimable → condition fausse (le test est impossible) ; moyenne simple des délais avant estimables. `texte` = décision, puis « : » et les libellés `ECHECS = {"tendances_avant": "tendances avant l'entrée non parallèles", "effet_apres": "intervalle de l'effet après contenant 0", "placebos": "effet non distinguable des placebos (part de 5 % ou plus)"}` joints par « ; ».

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def _est(avant=(.02, -.04), apres=.4):
    return {"delais": {-3: {"effet": avant[0], "estimable": True}, -2: {"effet": avant[1], "estimable": True},
                       -1: {"effet": 0.0, "estimable": True}}, "apres": {"effet": apres}}
CI = {"delais": {-3: {"bas": -.1, "haut": .12}, -2: {"bas": -.15, "haut": .07}}, "apres": {"bas": .1, "haut": .7}}

def test_decide_trois_conditions():
    from eustrat.forecast.causalite import decide, decision_rule, DEMONTRE, NON_DEMONTRE
    r = decision_rule()
    ok = decide(r, _est(), CI, {"p": .01})
    assert ok["decision"] == DEMONTRE and ok["condition_echouee"] == []
    assert decide(r, _est(), CI, {"p": .05})["condition_echouee"] == ["placebos"]              # 5 % : pas < 5 %
    assert decide(r, _est(), {**CI, "apres": {"bas": -.01, "haut": .7}}, {"p": .01})["condition_echouee"] == ["effet_apres"]
    pre = {**CI, "delais": {**CI["delais"], -2: {"bas": .01, "haut": .2}}}
    assert decide(r, _est(), pre, {"p": .01})["condition_echouee"] == ["tendances_avant"]
    big = decide(r, _est(avant=(.2, .2)), CI, {"p": .01})                                      # 0,2 = moitié de 0,4 : pas <
    assert big["decision"] == NON_DEMONTRE and big["texte"].startswith(NON_DEMONTRE + " : tendances avant")

def test_decide_insuffisant_et_avant_non_estimable():
    from eustrat.forecast.causalite import decide, decision_rule, INSUFFISANT
    assert decide(decision_rule(), _est(apres=None), CI, {"p": None})["decision"] == INSUFFISANT
    est = _est()
    est["delais"][-3] = est["delais"][-2] = {"effet": None, "estimable": False}
    assert decide(decision_rule(), est, CI, {"p": .01})["conditions"]["tendances_avant"] is False

def test_decision_rule_valeurs_fixees():
    from eustrat.forecast.causalite import decision_rule
    r = decision_rule()
    assert (r["n_tirages"], r["graine"], r["min_temoins"], r["seuil_placebo"], r["rapport_avant_apres"]) == (999, 20261229, 5, .05, .5)
    assert len(r["conditions"]) == 3 and not re.search(r"hauss|baiss", json.dumps(r, ensure_ascii=False))
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "decide or decision_rule" -v` → FAIL (`ImportError`).
- [ ] **Step 3 : implémenter** `decision_rule`, `ECHECS`, `decide` (tolérance aucune : comparaisons strictes de la spec).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 321 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): seuil effet démontré fixé avant calcul et décision (H-38)"`. Ce commit précède tout calcul réel (Task 14).

---

### Task 8 : Δθ et réestimation de θ par pli, sans fuite

**Files :** Create `eustrat/forecast/causalite_variante.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : `entry_years`, `outcome_panel`, `estimate` (Tasks 4-5).
- Produces :
  - `SUFFIXE = "+causal"`, `HORIZON_VARIANTE = "2027-2028"`, `SEUIL_RECUL_2026 = 0.02`, `_TOL = 1e-9`.
  - `delta_theta(theta: dict[int, float | None], e: int) -> float` : e ∈ {0, 1, 2} → θ_e − θ_{e−1} (θ_{−1} = 0) ; θ_e ou θ_{e−1} `None` → 0,0 ; sinon 0,0.
  - `delta_for(E: pd.Series, target_year: int, theta: dict) -> pd.Series` : Δθ par priorité, e = `target_year − E_i` ; 0,0 pour E `<NA>` ou E < 2022.
  - `fold_theta(com: pd.DataFrame, o: int, index) -> dict` → `{"theta": {0, 1, 2: float | None}, "estimable": bool, "annees_entree": pd.Series}` : entrées `entry_years(com, index, asof=f"{o}-12-31")` (datées avant la cible Y = o+1), budgets `outcome_panel(index, last=o)` ; `estimable` = au moins une case estimable de délai ≥ 0 ; θ = effets des délais 0, 1, 2 de `estimate` (point seulement : ni rééchantillonnage ni placebos par pli ; le minimum de 5 témoins s'applique).

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def test_delta_theta_increments():
    from eustrat.forecast.causalite_variante import delta_theta
    th = {0: .3, 1: .5, 2: .6}
    assert delta_theta(th, 0) == pytest.approx(.3) and delta_theta(th, 1) == pytest.approx(.2)
    assert delta_theta(th, 2) == pytest.approx(.1) and delta_theta(th, 3) == 0.0 == delta_theta(th, -1)
    gap = {0: .3, 1: None, 2: .6}
    assert delta_theta(gap, 1) == 0.0 == delta_theta(gap, 2)

def test_delta_for_vagues_exclues():
    from eustrat.forecast.causalite_variante import delta_for
    E = pd.Series({"P1": 2019, "P2": 2021, "P3": 2025, "P4": 2026, "P5": pd.NA, "P6": 2020, "P7": 2024}, dtype="Int64")
    d = delta_for(E, 2027, {0: .3, 1: .5, 2: .6})
    assert d.to_dict() == pytest.approx({"P1": 0, "P2": 0, "P3": .1, "P4": .2, "P5": 0, "P6": 0, "P7": 0})

def test_fold_theta_sans_fuite(monkeypatch):
    from eustrat.forecast import models as M
    from eustrat.forecast.causalite_variante import fold_theta
    Y, E = _panel()
    seen = []
    monkeypatch.setattr(M, "target", lambda t: seen.append(t) or pd.Series(np.expm1(Y[t]) * 1e6))
    com = _com_from(E)                     # une ligne phare par priorité entrée, datée du 1er mars de son année
    f22 = fold_theta(com, 2022, list(Y.index))
    assert max(seen) == 2022 and f22["estimable"] is True and f22["theta"][1] is None
    assert f22["annees_entree"].isna().sum() == 6 + 9                 # entrées 2023-2025 inconnues fin 2022
    assert fold_theta(com, 2021, list(Y.index))["estimable"] is False
```

- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "delta or fold_theta" -v` → FAIL (`ModuleNotFoundError: eustrat.forecast.causalite_variante`).
- [ ] **Step 3 : implémenter** les constantes, `delta_theta`, `delta_for`, `fold_theta` (docstring : « choix de Claude » de la spec § 7, incrément de l'année seulement).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 324 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): incrément Δθ et réestimation par pli sans fuite (H-38)"`

---

### Task 9 : variante sur le passé, règle d'adoption, application

**Files :** Modify `eustrat/forecast/causalite_variante.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : `fold_theta`, `delta_for` (Task 8) ; `backtest._origin, _with_outcome, _fit, _preds, _priorities, TUNE_ORIGINS, FINAL_ORIGIN, MEASURES, display_rule, final_flag, OUT` ; `models.growth_metrics, baselines, relative_errors` ; `causalite.DEMONTRE`.
- Produces :
  - `modele_applique(bt: dict) -> str` (« R » si `adoption_R.applique`, sinon `modele_retenu`) ; `base_model(m: str) -> str` = `m.removesuffix(SUFFIXE)`.
  - `variant_rule() -> dict` : `{"texte", "candidat": "modèle retenu" + SUFFIXE, "contre": "modèle retenu (modele_applique)", "plis_moyenne": [2021, 2022, 2023, 2024], "mesures": list(MEASURES), "seuil_recul_2026": 0.02, "horizon": "2027-2028", "conditions": [str, str, str], "si_adoption": str, "si_echec": str}` ; conditions : (1) effet démontré selon § 6 ; (2) en moyenne des plis estimables, corrélation de rang de la variante strictement supérieure à celle du modèle retenu et au moins égale sur `precision_top20_hausse` et `tendance_exacte` ; (3) corrélation de rang 2026 de la variante inférieure de 0,02 au plus à celle du modèle retenu. `si_adoption` : « la variante devient modele_retenu ; VALIDATED n'est plus valide : rien n'est publié comme validé avant la revalidation du commanditaire ».
  - `variant_backtest(base: str, com: pd.DataFrame, bt: dict) -> dict` → `{"base", "variante", "plis": {str(o): {"estimable", "theta", "modeles": {base: m, variante: m}}}, "mesure_2026": {"estimable", "theta", "modeles": {...}}, "moyennes_plis_estimables": {base: {...}, variante: {...}} | None, "fourchettes_relatives": {variante: [q10, q90]}, "retrait_vers_mediane": {variante: float}, "regle_affichage": {"ok": bool, "detail": dict}}`. Plis = ceux de `run_backtest` : `_with_outcome(_origin(o, dom))`, prévisions de base `_preds(f, _fit(antérieurs, dom) if antérieurs else None)[base]` ; 2026 : `_preds(_with_outcome(_origin(FINAL_ORIGIN, dom)), _fit(plis, dom))[base]`. Variante = base + `delta_for(fold_theta(com, o, idx)["annees_entree"], o + 1, θ)` réindexé sur la base du pli (pli non estimable : variante = base). **Contrôle de cohérence** : les métriques de base recalculées doivent égaler `bt["plis"][o]["modeles"][base]` et `bt["mesure_2026"]["modeles"][base]` (tolérance `1e-9`), sinon `RuntimeError("backtest.json ne correspond plus aux entrées actuelles : …")`. Retrait et fourchette : même calcul que `run_backtest` (plis `bt["choix_du_modele"]["plis"]`, `relative_errors`). Règle d'affichage : `final_flag(display_rule(), m26[variante], références 2026 de bt, moyenne hors pli de la variante, bt["choix_du_modele"]["references"])`.
  - `adoption_verdict_causal(rule: dict, decision: str, vb: dict | None) -> tuple[bool, dict]` → `(ok, {"effet_demontre", "plis_estimables": list[str], "moyenne": {mesure: bool}, "recul_2026": float | None, "recul_2026_ok": bool, "raison": str | None, "ok"})` ; aucun pli estimable → `raison = "aucun pli estimable"`, non adoptée ; `vb is None` → `raison = "effet non démontré : variante non calculée"`.
  - `apply_adoption(bt_path: Path, vb: dict, verdict: dict) -> bool` : si `verdict["ok"]` : réécrit `backtest.json` avec `modele_retenu = vb["variante"]`, `modele_retenu_avant_causal = vb["base"]`, métriques de la variante ajoutées dans `plis[o]["modeles"]` et `mesure_2026["modeles"]`, `fourchettes_relatives`, `retrait_vers_mediane`, `tendances_affichees` et `regle_verdict` tirés de `vb["regle_affichage"]`, `adoption_causale = verdict`, `mention_causale = MENTION_CAUSALE` ; renvoie vrai. Sinon : aucune écriture, renvoie faux. Idempotent (base relue par `base_model`).

- [ ] **Step 1 : écrire les tests qui échouent** — fixture `_synthetic_variant(monkeypatch, tmp_path)` : `from tests.test_forecast import _synthetic_backtest` (pas de copie ; ses `monkeypatch` de `B` et `M` restent actifs pendant le test), `bt` = son second résultat, puis `com` avec P00-P07 entrées en 2022, P08-P15 en 2023, P16-P23 en 2024, P24-P31 en 2025 (programme de travail daté du 1er mars), P32-P39 jamais.

```python
def test_variant_backtest_plis_et_coherence(monkeypatch, tmp_path):
    from eustrat.forecast.causalite_variante import variant_backtest
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    vb = variant_backtest("C", com, bt)
    p = vb["plis"]
    assert p["2021"]["estimable"] is False and p["2022"]["estimable"] is True
    for o in ("2021", "2022"):                         # Δθ_1 inconnu fin 2022 : la variante vaut C
        assert p[o]["modeles"]["C+causal"] == p[o]["modeles"]["C"]
    assert p["2023"]["theta"][1] is not None and set(vb["fourchettes_relatives"]) == {"C+causal"}

def test_variante_refuse_backtest_perime(monkeypatch, tmp_path):
    from eustrat.forecast.causalite_variante import variant_backtest
    bt, com = _synthetic_variant(monkeypatch, tmp_path)
    bt["plis"]["2023"]["modeles"]["C"]["spearman_croissance"] += .01
    with pytest.raises(RuntimeError, match="ne correspond plus"):
        variant_backtest("C", com, bt)

def test_verdict_causal_bornes():
    from eustrat.forecast.causalite_variante import adoption_verdict_causal, variant_rule
    from eustrat.forecast.causalite import DEMONTRE, NON_DEMONTRE
    m = lambda s, p, t: {"spearman_croissance": s, "precision_top20_hausse": p, "tendance_exacte": t}
    C = m(.6, .5, .4)
    vb = {"plis": {"2021": {"estimable": False, "modeles": {"C": C, "C+causal": C}},
                   **{str(o): {"estimable": True, "modeles": {"C": C, "C+causal": m(.62, .5, .4)}} for o in (2022, 2023, 2024)}},
          "mesure_2026": {"modeles": {"C": m(.932, .85, .88), "C+causal": m(.912, .80, .70)}}, "base": "C", "variante": "C+causal"}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, vb)[0] is True          # recul exactement 0,02 : passe
    assert adoption_verdict_causal(variant_rule(), NON_DEMONTRE, vb)[0] is False
    eq = {**vb, "plis": {o: {**v, "modeles": {"C": C, "C+causal": C}} for o, v in vb["plis"].items()}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, eq)[0] is False         # égalité : ne bat pas
    low = {**vb, "mesure_2026": {"modeles": {"C": m(.932, .85, .88), "C+causal": m(.911, .85, .88)}}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, low)[0] is False
    none = {**vb, "plis": {o: {**v, "estimable": False} for o, v in vb["plis"].items()}}
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, none)[1]["raison"] == "aucun pli estimable"
    assert adoption_verdict_causal(variant_rule(), DEMONTRE, None)[0] is False
```

  `test_apply_adoption_invalide_validated` : `backtest.json` et `VALIDATED` (empreinte exacte) dans `tmp_path`, `monkeypatch.setattr(eustrat.app.data, "RESULTS", tmp_path / "results")` ; `forecast_validated()` vrai avant ; après `apply_adoption(…, ok)` : `modele_retenu == "C+causal"`, `modele_retenu_avant_causal == "C"`, `fourchettes_relatives["C+causal"]` présent, `VALIDATED` inchangé à l'octet et `forecast_validated()` faux. Review Focus 4 — `test_apply_adoption_idempotente_et_neutre` : verdict faux → `backtest.json` identique à l'octet ; deux applications de suite → `modele_retenu == "C+causal"`. `test_modele_applique` : `{"modele_retenu": "C", "adoption_R": {"applique": True}}` → « R » ; `{"modele_retenu": "C+causal"}` → « C+causal », `base_model` → « C ».
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "variant or verdict or adoption or applique" -v` → FAIL (`ImportError`).
- [ ] **Step 3 : implémenter** `modele_applique`, `base_model`, `variant_rule`, `variant_backtest`, `adoption_verdict_causal`, `apply_adoption`. `causalite_variante.py` importe `from . import backtest as B` et appelle les fonctions par attribut (`B._preds`, …) pour que les tests les remplacent.
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 330 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): variante modèle retenu + Δθ sur les plis J7, règle doit battre le modèle retenu, application (H-38)"`

---

### Task 10 : assemblage, sorties et commande `forecast-causalite`

**Files :** Create `eustrat/forecast/causalite_run.py` ; Modify `eustrat/cli.py` ; Test `tests/test_causalite.py`

**Interfaces :**
- Consumes : Tasks 4 à 9 ; `exploratoire.fingerprints`.
- Produces :
  - `OUT_JSON = "causalite.json"`, `OUT_DELAIS = "causalite_delais.csv"`, `OUT_SITE = "causalite_site.csv"` ; `HEADERS_DELAIS = {"delai": "Délai (années)", "effet": "Effet (écart de log)", "bas": "Bas (95 %)", "haut": "Haut (95 %)", "n_traites": "Priorités traitées", "statut": "Statut", "mention": "Mention"}` (statut : `"estimé"`, `NON_ESTIMABLE` ou `"0 par construction"` pour −1).
  - `LIMITES` (copie fixe, sans « hausse »/« baisse ») : double compte possible avec les appels programmés de C, tranché par le test sur le passé ; pour 2027, seules les priorités entrées en 2025 (délai 2) ou 2026 (délai 1) reçoivent le signal, au plus 5 priorités au 29/12/2026 ; effets moyens seulement, jamais par priorité ; intervalles larges (peu de priorités traitées, 6 années) ; contrôle à effets fixes biaisé avec des entrées échelonnées ; vagues 2019, 2020 et 2021 sans année avant, ni traitées ni témoins.
  - `_write_rule_first(path: Path, run) -> dict` : écrit `{"regle": {"seuil": decision_rule(), "variante": variant_rule()}, "ecrite_le": iso UTC, "run_id", "etat": "règle écrite ; rien n'est calculé"}` ; règle identique à celle du fichier existant → `ecrite_le` d'origine conservé ; règle changée → nouvel horodatage et ancienne règle ajoutée à `regles_precedentes` (même logique que `backtest._write_rule_first`).
  - `site_texts(res: dict) -> list[dict]` → lignes `{"bloc", "texte"}`, blocs dans l'ordre `constat`, `decision`, `controle`, `limite` (une ligne par limite), `mention`, `mention_scores`. Constat si démontré : « Après l'entrée d'une priorité dans un document phare, le budget de ses appels s'écarte en moyenne de {effet} (écart de log, intervalle à 95 % : {bas} à {haut}) de celui des priorités pas encore entrées. » ; sinon : « Pas d'effet démontrable de l'entrée d'une priorité dans un document phare sur le budget de ses appels. » (nombres par `fnum` signé, 2 décimales, virgule). `mention_scores` = `MENTION_SCORE_VARIANTE` si la variante est adoptée, sinon « Un score n'établit pas de lien de cause à effet. ».
  - `build(run, version: str, inputs: dict | None = None, n_tirages: int = N_TIRAGES) -> dict` : (1) `_write_rule_first(RESULTS / "forecast" / version / OUT_JSON, run)` avant tout calcul (fixture de test `_out(tmp_path)` = ce chemin) ; (2) `com = load_commitments()`, priorités de `taxonomy.json`, `E = entry_years(...)["annee"]`, `Y = outcome_panel(...)` (ou `inputs = {"com", "priorities", "Y", "bt"}` en test) ; (3) `estimate`, `bootstrap`, `twfe`, `placebo`, `decide` ; (4) si `DEMONTRE` : `variant_backtest(base_model(modele_applique(bt)), com, bt)`, verdict, `apply_adoption(B.OUT, vb, verdict)` ; sinon verdict sans calcul ; (5) écrit le JSON complet (clés : `regle`, `ecrite_le`, `calcule_le`, `run_id`, `version`, `annees_entree` [`priority_id, annee, doc_id, date, url, doc_type`], `vagues` {g: effectif}, `exclues_sans_annee_avant`, `att`, `delais` (liste de `{"delai", "effet", "bas", "haut", "n_traites", "cases", "statut"}` dans l'ordre de `DELAIS`), `effet_apres` {`effet`, `bas`, `haut`, `n_traites`}, `tests`, `decision`, `controle_effets_fixes`, `placebos`, `variante` {`calculee`, `base`, `plis`, `mesure_2026`, `verdict`, `adoptee`, `theta_production` = effets des délais 0, 1, 2}, `mentions`, `limites`, `empreintes` des entrées et de `backtest.json` avant calcul, `graine`, `n_tirages`), le CSV des délais et le CSV du site. `n_tirages` sert aux tests seulement (la CLI ne l'expose pas).
  - CLI `forecast-causalite --version` (défaut `results_version()`) : imprime la décision, l'effet moyen après et son intervalle, la part des placebos, « variante adoptée : True/False » et `MENTION_CAUSALE`.

- [ ] **Step 1 : écrire les tests qui échouent** — fixture `_build(monkeypatch, tmp_path, **panel)` : `RESULTS` de `causalite_run` dans `tmp_path`, `inputs` synthétiques (`_panel`, `_com_from`, un `bt` minimal `{"modele_retenu": "C"}` écrit dans `B.OUT` remplacé), `n_tirages=50`.

```python
def test_build_regle_ecrite_avant_calcul(monkeypatch, tmp_path):
    from eustrat.forecast import causalite as K, causalite_run as CR
    seen = []
    real = K.att_cells
    def spy(*a, **k):
        disk = json.loads(_out(tmp_path).read_text())
        assert "regle" in disk and disk["ecrite_le"], "ATT calculé avant l'écriture de la règle"
        seen.append(disk["ecrite_le"])
        return real(*a, **k)
    monkeypatch.setattr(K, "att_cells", spy)
    res = _build(monkeypatch, tmp_path)
    assert seen and res["ecrite_le"] == seen[0] <= res["calcule_le"]

def test_build_sorties(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import MENTION_CAUSALE
    from eustrat.forecast.causalite_run import HEADERS_DELAIS
    res = _build(monkeypatch, tmp_path)
    d = pd.read_csv(tmp_path / "results" / "forecast" / "vX" / "causalite_delais.csv", encoding="utf-8-sig")
    assert list(d.columns) == list(HEADERS_DELAIS.values()) and d["Délai (années)"].tolist() == [-3, -2, -1, 0, 1, 2]
    assert (d["Mention"] == MENTION_CAUSALE).all()
    s = pd.read_csv(tmp_path / "results" / "forecast" / "vX" / "causalite_site.csv", encoding="utf-8-sig")
    assert s.bloc.tolist()[:3] == ["constat", "decision", "controle"] and MENTION_CAUSALE in s.texte.tolist()
    blob = json.dumps(res, ensure_ascii=False) + " ".join(s.texte)
    assert not re.search(r"hauss|baiss", blob) and '"pic"' not in blob and '"name"' not in blob and "NaN" not in blob
    assert {r["priority_id"]: r["doc_id"] for r in res["annees_entree"] if r["annee"]}       # source citée
```

  `test_build_non_demontre_backtest_intact` : panneau sans effet (`effects={0: 0, 1: 0, 2: 0}`, bruit) → décision ≠ `DEMONTRE`, `variante.calculee` faux, `backtest.json` identique à l'octet, `variant_backtest` jamais appelé (espion). Review Focus 2 — `test_build_donnees_insuffisantes_json_valide` : `_panel(sizes={2025: 3}, never=0)` → `decision.decision == INSUFFISANT`, délais 0 à 2 « non estimable » dans le CSV, `json.loads` du fichier sans `NaN` (lecture `parse_constant` qui échoue sur `NaN`). Review Focus 4 — `test_regle_horodatage_conserve` : deux `build` de suite → même `ecrite_le` ; troisième avec `decision_rule` modifiée (monkeypatch) → nouvel `ecrite_le` et `regles_precedentes` de longueur 1. `test_cli_forecast_causalite` : `cli.main(["forecast-causalite", "--version", "vX"])` avec `build` remplacé → sortie contient la décision et `MENTION_CAUSALE`.
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_causalite.py -k "build or regle or cli_forecast" -v` → FAIL (`ModuleNotFoundError: causalite_run`).
- [ ] **Step 3 : implémenter** `causalite_run.py` et la commande CLI (`cmd_forecast_causalite`, aide « H-38 : effet des annonces phares sur le budget des appels (étude causale) »). Conversion JSON : `NaN` → `None`, clés entières des délais en texte.
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 336 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(causalite): règle écrite d'abord, causalite.json, causalite_delais.csv, données du site, commande forecast-causalite (H-38)"`

---

### Task 11 : variante dans la prévision

**Files :** Modify `eustrat/forecast/run.py` ; Test `tests/test_forecast.py`

**Interfaces :**
- Consumes : `SUFFIXE`, `HORIZON_VARIANTE`, `base_model`, `delta_for` (Tasks 8-9) ; `causalite.json` de la version (`annees_entree`, `decision`, `variante.theta_production`, `variante.adoptee`).
- Produces (dans `forecast`) :
  - `modele = bt["modele_retenu"]`, `base = base_model(modele)` ; tous les scores calculés comme aujourd'hui sous le nom `base`. Horizon 2027-2028 : si `modele` se termine par `SUFFIXE`, score = `scores[base] + Δθ` (Δθ = `delta_for(E, ref_year + 1, θ)`), bande et retrait `bt[...][modele]`, colonne `modele` = `modele`. Horizon 2028-2034 : toujours `scores[base]`, bande et retrait de `base`, colonne `modele` = `base`.
  - Colonnes ajoutées à `forecast.parquet` (toujours présentes) : `annee_entree_phare` (`Int64`), `effet_annonce` (Δθ ; NaN sur 2028-2034, ou si `causalite.json` absent ou décision ≠ `DEMONTRE`), `score_variante_causale` (`scores[base] + Δθ` sur 2027-2028 si démontré, sinon NaN).
  - `meta["causalite"] = {"fichier": "causalite.json", "sha256": <hex complet>, "decision": str, "adoptee": bool, "mention": MENTION_CAUSALE}` si le fichier existe, sinon `None`.
  - Lecture : `theta_production` a des clés texte dans le JSON (« 0 », « 1 », « 2 ») converties en entiers ; `annee` nulle = jamais entrée.

- [ ] **Step 1 : écrire les tests qui échouent** — étendre `_run_forecast` d'un paramètre `causal: dict | None = None` écrit dans `res / "forecast" / "vX" / "causalite.json"` avant l'appel.

```python
def test_forecast_variante_causale_appliquee(monkeypatch, tmp_path):
    from eustrat.forecast.causalite import DEMONTRE
    m = {"spearman_croissance": .1, "precision_top20_hausse": .3, "tendance_exacte": .3, "n_base": 5}
    causal = {"decision": {"decision": DEMONTRE}, "variante": {"adoptee": True, "theta_production": {"0": .3, "1": .5, "2": .6}},
              "annees_entree": [{"priority_id": "P3", "annee": 2025}, {"priority_id": "P5", "annee": 2026},
                                {"priority_id": "P2", "annee": 2019}]}
    out, meta = _run_forecast(monkeypatch, tmp_path, shown=True, modele="C+causal", causal=causal, extra={
        "fourchettes_relatives": {"C+causal": [-0.5, 0.5], "C": [-0.4, 0.4]},
        "retrait_vers_mediane": {"C+causal": 0.5, "C": 0.5},
        "mesure_2026": {"modeles": {"C+causal": m, "C": m}, "references": {"stabilite": m}}})
    fc = out["forecast"].set_index(["horizon", "priority_id"])
    c = {"P1": .5, "P2": -2.0, "P3": 1.5, "P4": -.3, "P5": .9}
    assert fc.loc[("2027-2028", "P3"), "score"] == pytest.approx(1.5 + .1)
    assert fc.loc[("2027-2028", "P5"), "score"] == pytest.approx(.9 + .2)
    assert fc.loc[("2027-2028", "P2"), "score"] == pytest.approx(-2.0)
    long = fc.xs("2028-2034")
    assert long.score.to_dict() == pytest.approx(c) and set(long.modele) == {"C"} and long.effet_annonce.isna().all()
    assert set(fc.xs("2027-2028").modele) == {"C+causal"} and fc.loc[("2027-2028", "P3"), "annee_entree_phare"] == 2025
    assert meta["causalite"]["adoptee"] is True and len(meta["causalite"]["sha256"]) == 64
```

  Review Focus 5 — `test_forecast_sans_causalite_inchange` : modèle « C », (a) sans `causalite.json` : colonnes `annee_entree_phare`, `effet_annonce`, `score_variante_causale` présentes et vides, scores égaux à `prog_suivante`, `meta["causalite"] is None` ; (b) avec un fichier « effet non démontré » : `effet_annonce` et `score_variante_causale` vides, scores inchangés, `annee_entree_phare` renseignée.
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_forecast.py -k "causal" -v` → FAIL (`KeyError: 'C+causal'` puis colonnes absentes).
- [ ] **Step 3 : implémenter** dans `forecast` (lecture de `causalite.json`, Δθ, colonnes ajoutées après `assemble`, `meta["causalite"]`). `assemble` est inchangé. Une assertion existante sur la liste exacte des colonnes de `forecast.parquet`, s'il y en a, est complétée des trois colonnes (rien d'autre).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 338 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(prevision): variante modèle retenu + effet des annonces sur 2027-2028 seulement, colonnes de la variante (H-38)"`

---

### Task 12 : note — section « Effet des annonces phares »

**Files :** Modify `eustrat/forecast/note.py` ; Test `tests/test_forecast.py`

**Interfaces :**
- Consumes : `causalite.json` de la version ; `MENTION_CAUSALE`, `MENTION_CONTROLE`, `MENTION_SCORE_VARIANTE`, `base_model`, `LIMITES`.
- Produces :
  - `causal_facts(F: Facts, c: dict, src: str) -> None` (source `results/forecast/<version>/causalite.json`) : `caus_decision` (texte de la décision), `caus_apres`, `caus_apres_bas`, `caus_apres_haut` (`fnum` signé, 2 décimales), `caus_e_{k}` / `caus_e_{k}_bas` / `caus_e_{k}_haut` pour k ∈ {`m3`, `m2`, `0`, `1`, `2`} (texte « non estimable » si le délai l'est), `caus_n_traites` (priorités des vagues traitées), `caus_p_placebo` (`F.pct`), `caus_fe_{k}` (contrôle), `caus_mention` (`MENTION_CAUSALE`), `caus_mention_controle`, `caus_variante` (« adoptée », « non adoptée : modèle retenu inchangé » ou « non calculée : effet non démontré »), `hyp_h38` = « H-38 ».
  - `causal_section(F: Facts, c: dict) -> list[dict]` : `h1` « Effet des annonces phares », puis `p` constat (comme `site_texts`, en faits), `p` décision et tests (tendances avant, intervalle après, placebos), `p` contrôle à effets fixes avec `{F:caus_mention_controle}`, `puces` des `LIMITES`, `p` « Mention obligatoire ({F:hyp_h38}) : {F:caus_mention}. ». Tout passe par `_traced` (aucun chiffre en dur).
  - `build_note` : section insérée après la section « Fiabilité » quand `causalite.json` existe ; `spec["mention"]` remplace « Un score n'établit pas de lien de cause à effet » par `MENTION_SCORE_VARIANTE` si `modele` se termine par `SUFFIXE` ; le choix du texte `how` se fait sur `base_model(modele)` (et ajoute « plus l'effet des annonces phares ({F:hyp_h38}) » pour la variante) ; puces de « Méthode et limites » : « Hypothèses H-27 à H-38 ».

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def test_note_section_annonces_phares(monkeypatch, tmp_path):
    from eustrat.forecast.note import position_words, trend_words, volume_words
    from eustrat.forecast.causalite import MENTION_CAUSALE, MENTION_CONTROLE
    spec, faits, _ = _build_note_c(monkeypatch, tmp_path, edit=_with_causal(decision="effet non démontré"))
    sec = _section(spec, "Effet des annonces phares")
    text = " ".join(b.get("texte", "") + " ".join(b.get("items", [])) for b in sec)
    assert MENTION_CAUSALE in text and MENTION_CONTROLE in text and "{F:" not in text
    assert not position_words(text) and not trend_words(text) and not volume_words(text)
    assert not re.search(r"hauss|baiss", text, re.I)
    assert faits["caus_variante"]["texte"] == "non calculée : effet non démontré" and faits["hyp_h38"]["texte"] == "H-38"
```

  (`_with_causal(decision, adoptee=False)` : fixture qui écrit un `causalite.json` minimal dans la version de `_c_results`.) `test_note_variante_retenue_mention` : `backtest.json` avec `modele_retenu = "C+causal"` (métriques de la variante présentes) et `causalite.json` démontré, adopté → `MENTION_SCORE_VARIANTE` dans `spec["mention"]`, paragraphe de fiabilité avec « sans réglage » (branche de C) et « effet des annonces phares ».
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_forecast.py -k "annonces_phares or variante_retenue" -v` → FAIL (section absente).
- [ ] **Step 3 : implémenter.** `PROMPT_VERSION` de la note ne change pas (la section est hors invite).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 340 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(note): section Effet des annonces phares en faits tracés, mention causale (H-38)"`

---

### Task 13 : tableau de bord, page et export — bloc « Causalité »

**Files :** Modify `eustrat/app/data.py`, `eustrat/app/dashboard_forecast.py`, `eustrat/app/pages_forecast.py`, `eustrat/export.py` ; Test `tests/test_dashboard_forecast.py`, `tests/test_app.py`, `tests/test_forecast.py`

**Interfaces :**
- Consumes : `causalite.json` (forme de la Task 10), constantes de mention, `site_texts`, `base_model`, `SUFFIXE`.
- Produces :
  - `data.causalite() -> dict` : `causalite.json` de `forecast_dir()`, `{}` s'il manque.
  - `dashboard_forecast.TITLES[8] = "Causalité : effet des annonces phares"` ; `causal_frame(c: dict) -> pd.DataFrame | None` (colonnes `delai, libelle, effet, bas, haut, n_traites, statut`, `libelle` « −3 » … « +2 », `None` si `c` vide) ; `causal_chart(f, mode)` (points et barres d'intervalle Altair, ligne 0, infobulles délai / effet / bas / haut / priorités traitées, palette du mode) ; `causal_lines(c) -> list[str]` (textes de `site_texts` dans l'ordre, sans le bloc `mention_scores`) ; `render` ajoute la section 8 après la section 7 (graphique, lignes, tableau, `MENTION_CAUSALE` en légende), ou `ui.waiting("Étude causale non lancée", …)` sans fichier.
  - `pages_forecast.cause_text(meta) -> str` : `MENTION_SCORE_VARIANTE` si le modèle (`model_used`) se termine par `SUFFIXE`, sinon `CAUSE` ; `render` du tableau de bord et les usages de `CAUSE` passent par elle ; `folds_text(bt, model)` traite `base_model(model)` et ajoute « , plus l'effet des annonces phares » pour la variante.
  - Export : `SHEETS` ajoute `("Causalité", "prev:causalite", None)` après « Prévisions avertissements » ; `_forecast("causalite")` → une ligne par délai (en-têtes de `HEADERS_DELAIS`) puis lignes « Effet moyen après », « Décision », « Part des placebos », « Contrôle à effets fixes » (avec `MENTION_CONTROLE`), « Variante » ; colonne « Mention » = `MENTION_CAUSALE` sur chaque ligne ; vide si le fichier manque.

- [ ] **Step 1 : écrire les tests qui échouent**

```python
def _causal():
    d = lambda e, v, b, h, n, s="estimé": {"delai": e, "effet": v, "bas": b, "haut": h, "n_traites": n, "statut": s}
    return {"delais": [d(-3, .01, -.2, .2, 15), d(-2, -.02, -.2, .1, 25), d(-1, 0.0, 0.0, 0.0, 34, "0 par construction"),
                       d(0, .1, -.1, .3, 34), d(1, .2, -.05, .5, 29), d(2, None, None, None, 0, "non estimable")],
            "effet_apres": {"effet": .14, "bas": -.02, "haut": .33, "n_traites": 34},
            "decision": {"decision": "effet non démontré", "texte": "effet non démontré : intervalle de l'effet après contenant 0"},
            "placebos": {"p": .21}, "controle_effets_fixes": {"coefficients": {"0": .12}},
            "variante": {"calculee": False, "adoptee": False}}

def test_causal_frame_et_non_estimable():
    f = db.causal_frame(_causal())
    assert f.libelle.tolist() == ["−3", "−2", "−1", "0", "+1", "+2"] and f.statut.iloc[-1] == "non estimable"
    assert db.causal_frame({}) is None

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_causal_chart_infobulles(mode):
    spec = _spec(db.causal_chart(db.causal_frame(_causal()), mode))
    assert "tooltip" in spec and "Priorités traitées" in spec

def test_causal_lines_mention_sans_hausse():
    from eustrat.forecast.causalite import MENTION_CAUSALE
    lines = db.causal_lines(_causal())
    assert MENTION_CAUSALE in lines and not any(re.search(r"hauss|baiss", l, re.I) for l in lines)
```

  `test_cause_text_variante` (`tests/test_app.py`) : `meta` avec `backtest.modele_retenu = "C+causal"` → `cause_text` = `MENTION_SCORE_VARIANTE` et `folds_text` contient « sans aucun réglage » et « effet des annonces phares » ; « C » → `CAUSE`. `test_export_feuille_causalite` (`tests/test_forecast.py`, montage de `test_export_forecast_sheets`) : feuille « Causalité » présente, six lignes de délai puis la ligne « Décision », `MENTION_CAUSALE` sur chaque ligne, aucune colonne `pic`/`name`, feuille absente du classeur (et listée manquante dans « Lisez-moi ») sans `causalite.json`.
- [ ] **Step 2 : vérifier l'échec** — `uv run pytest tests/test_dashboard_forecast.py tests/test_app.py tests/test_forecast.py -k "causal or cause_text" -v` → FAIL.
- [ ] **Step 3 : implémenter.** Les assertions existantes qui listent les feuilles du classeur ou les lignes de « Lisez-moi » sont complétées de « Causalité » (rien d'autre).
- [ ] **Step 4 : vérifier** — `uv run pytest -q` → 346 passed.
- [ ] **Step 5 : Commit (orchestrateur)** — `git commit -m "feat(app,export): bloc Causalité au tableau de bord, mention de la variante, feuille Causalité (H-38)"`

---

### Task 14 : exécution réelle — étude causale, puis prévision, note, export (orchestrateur)

**Files :** sorties `results/forecast/2026-12/causalite.json`, `causalite_delais.csv`, `causalite_site.csv` ; si démontré : `forecast.parquet`, `meta.json`, note, export ; si adopté : `results/forecast/backtest.json`

Premier calcul sur les données réelles. Rien n'est réglé après lecture des résultats : la décision est publiée telle quelle, « pas d'effet démontrable » compris.

- [ ] **Step 1 : état de départ** — `uv run pytest -q` → 346 passed ; Task 3 faite ; sha256 de `backtest.json` = `VALIDATED.sha256_backtest` (`6275a8fb…`).
- [ ] **Step 2 : étude** — `uv run python -m eustrat forecast-causalite --version 2026-12`. Contrôles par script : `ecrite_le` ≤ `calcule_le` ; vagues recalculées après l'ajout (effectifs 2019, 2020, 2021, 2022 à 2025, jamais) imprimées ; chaque année d'entrée a `doc_id`, date, URL ; `graine == 20261229`, `n_tirages == 999`. Si la variante s'arrête sur « backtest.json ne correspond plus » : **arrêter** et le signaler, sans relancer `forecast-backtest` ni toucher à la règle.
- [ ] **Step 3 : selon la décision** — non démontré : `backtest.json` identique à l'octet, `forecast_validated()` vrai ; relancer seulement `uv run python -m eustrat export`. Démontré : relancer `forecast --version 2026-12`, `forecast-note --version 2026-12`, `export` ; contrôles : colonnes de la variante présentes, Δθ nul sur 2028-2034, au plus 5 priorités avec `effet_annonce` ≠ 0 en 2027, contrôle lexical de la note passé, aucun total. Adopté : `modele_retenu` se termine par « +causal », `forecast_validated()` faux (le tableau de bord affiche J6 « à valider »).
- [ ] **Step 4 : relevé chiffré** (lecture seule, valeurs copiées telles quelles) pour la Task 15 : vagues, ATT par délai et intervalles, effet moyen après, tests § 6, placebos, contrôle à effets fixes, décision ; si calculée, métriques par pli et 2026 de la base et de la variante, verdict.
- [ ] **Step 5 : Commit (orchestrateur)** — `git add results/forecast/2026-12 results/exports results/forecast/backtest.json && git commit -m "résultats H-38 : étude causale des annonces phares (règle écrite avant calcul)"`. La publication de l'onglet « Causalité » du site (à partir de `causalite_delais.csv` et `causalite_site.csv`) est faite ensuite par l'orchestrateur, hors plan.

---

### Task 15 : H-38 au registre des hypothèses

**Files :** Modify `docs/HYPOTHESES.md`

- [ ] **Step 1 : ajouter la ligne H-38** après H-37 (sans toucher aux autres), statut « proposée le 29/12/2026, exécutée le JJ/MM/2026 », origine : décisions du 29/12/2026 (spec § 2) et chemin de la spec. Contenu, avec les chiffres du relevé de la Task 14 : (1) ajout des programmes de travail 2020 et 2021 (CELEX vérifiés ou signalés, run_id, engagements et rattachés, méthode de référence) ; (2) définitions : résultat, annonce, document phare, année d'entrée ; (3) méthode par vague (témoins, minimum de 5, délais, agrégation, 999 tirages, graine), contrôle à effets fixes et sa mention ; (4) seuil § 6 et horodatages (`ecrite_le`, `calcule_le`) ; (5) résultats et décision ; (6) variante (définition, horizon, règle « doit battre le modèle retenu », résultat ou « non calculée ») ; (7) limites (`LIMITES`) ; (8) mention exacte `MENTION_CAUSALE`. Aucun « hausse »/« baisse » hors noms de mesures.
- [ ] **Step 2 : vérifier** — `grep -n "H-38" docs/HYPOTHESES.md` → une ligne ; `uv run pytest -q` → 346 passed.
- [ ] **Step 3 : Commit (orchestrateur)** — `git add docs/HYPOTHESES.md && git commit -m "docs: H-38 étude causale des annonces phares (proposée)"`. Si la variante est adoptée, la revalidation (`VALIDATED`) reste une décision du commanditaire, hors plan.
