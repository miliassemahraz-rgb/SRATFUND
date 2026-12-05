# J6 — Variable « appels programmés de l'an prochain » : plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline), TDD à chaque étape.

**Goal:** ajouter FED 2026, puis tester B+ et C, avec la même règle sur 2026 et une condition hors pli en plus.
**Spec:** `docs/superpowers/specs/2026-12-05-j6-variable-programmation-design.md` (approuvée le 5/12/2026).
**Tech Stack:** Python, pandas, scikit-learn, pytest (`uv run pytest -q`, 138 verts au départ).

## Global Constraints
- Seuils, références et règle de H-32 inchangés. La condition hors pli s'ajoute à la règle (ET logique), elle ne
  la remplace pas.
- La mention « test exploratoire : 2026 était déjà connu quand la variable a été proposée » figure dans
  `backtest.json`, sur la page et dans la note dès que B+ ou C est retenu, que les tendances soient affichées
  ou non.
- `results/forecast/VALIDATED` (validation de J6) n'est pas modifié. L'ancien `backtest.json` est archivé en
  `results/forecast/backtest_h32.json`.
- Aucun chiffre écrit en dur dans la note ; mention de causalité conservée ; aucune donnée de personne
  physique.

## Review Focus
- `prog_suivante` à l'origine o ne compte que les appels ouvrant en o+1 et connus au 31/12/o (programme de
  travail adopté ≤ asof ou appel observé). Les appels de o+2 en sont exclus.
- Aides de o nulles → la variable reste définie (log1p(0) = 0), sans infini.
- C est sans réglage : aucun paramètre n'est appris sur un pli, quel qu'il soit.
- Condition hors pli : le modèle retenu bat strictement chaque référence sur chaque mesure, en moyenne des plis
  communs.

### Task 1 : données FED 2026
- Ajouter dans `config/forecast_indicators.yaml` l'entrée du programme de travail FED 2026 : date d'adoption,
  `source` et `verifiee`. Le test `test_work_programme_dates_cite_a_source` couvre déjà le format.
- Test `test_edf_2026_work_programme_listed`, RED puis GREEN.

### Task 2 : variable `prog_suivante` (signals.py)
- Calculée dans `signals(asof)` : `log1p(prog_next/1e6) − log1p(aide_budget/1e6)`, où `prog_next` est le
  budget pondéré des appels programmés connus qui ouvrent l'année suivant l'asof. La variable s'ajoute aux
  colonnes existantes, qui ne sont pas modifiées.
- Tests `test_prog_suivante_next_year_only`, `test_prog_suivante_zero_aid`, RED puis GREEN.

### Task 3 : candidats B+ et C, et condition hors pli (models.py, backtest.py)
- B+ : `fit_b_growth` avec en plus la variable.
- C : score égal à `prog_suivante`.
- Les deux entrent dans le choix hors pli, dans la mesure 2026 et dans la production.
- `regle_affichage` gagne la condition hors pli et la mention exploratoire, toujours écrites avant la lecture
  de 2026.
- Tests :
  - `test_c_has_no_fitted_parameters` ;
  - `test_display_requires_out_of_fold_win` ;
  - `test_exploratory_mention_when_new_candidate_retained`.
- Archivage dans `backtest_h32.json`.

### Task 4 : prévision, page, note, export
- `run.py` prend en charge B+ et C.
- La page, la note et l'export affichent B+ et C dans le tableau face aux références, ainsi que la mention
  exploratoire.
- Tests : la page et la note montrent la mention quand B+ ou C est retenu.

### Task 5 : documentation et exécution
- `docs/HYPOTHESES.md` : H-33 (variable, candidats, condition hors pli, mention, limite 31 % à 84 %).
- Chaîne : `forecast-backtest`, `forecast` (results/CURRENT), `forecast-note`. Rapporter les chiffres tels
  quels.
