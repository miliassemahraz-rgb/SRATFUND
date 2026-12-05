# SDD ledger — plan: docs/superpowers/plans/2026-12-04-j6-prevision.md
Setup: Ruling: branche locale j6 (data/ local et ignoré : pas de worktree séparé) — comme J5 — fusion à refaire si faux.
Pre-flight: T2 assign → T4 mff_signals (même fonction) : cohérent.
Pre-flight: T1 HIST, T2 historique, T3 context.parquet, T4 programmation/mff → T5 signals._load : cohérent ; T5 utilise la date d'adoption des programmes de travail (clé programmes_de_travail de forecast_indicators.yaml, Task 3) — Ruling: la clé est ajoutée en Task 3.
Pre-flight: T5 signals/normalise, FAMILIES → T6 ; T6 backtest.json → T7 ; T7 sorties → T8 : cohérent.
Task 1: Ruling: exécution longue lancée en arrière-plan ; la tâche est notée complète quand l'exécution aboutit (code commité 1er).
Task 2: Ruling: text_dir non paramétré (identifiants de documents uniques, même dossier de textes) ; identifiants d'engagements historiques préfixés « H » (sinon collision avec C000001… de la v1) ; documents déjà dans le corpus v1 écartés ; modèle de assign = classification (comme recover).
Task 2: Ruling: liste de 210 communications 2021-2023 figée telle que produite par la règle D2 ; validation demandée avec le jalon J6.
Task 2: Ruling: history-texts lancé après history-calls (pas d'écritures concurrentes dans llm.sqlite).
Task 3: complete (commits 38407a5..1e0f066, tests: uv run pytest -q → 45 passed in 4.43s)
Task 3: Ruling: sens contracyclique pour pib, production industrielle et R&D (-1), procyclique ailleurs (+1) ; hypothèses H-28 à valider avec le jalon — si faux : signal de contexte inversé sur 3 indicateurs.
Task 3: Ruling: production industrielle en PCH_SM (variation annuelle ; PCH_PRE n'existe pas dans sts_inpr_a) ; séries semestrielles moyennées par année.
Task 4: Ruling: CFP retenu = 52025DC0570, PC0571 (règlement CFP), PC0555 (FEC, absorbe LIFE/DIGITAL/EDF/EU4Health), PC0543 (Horizon Europe), PC0565 (plans nationaux et régionaux), PC0551 (Europe dans le monde) ; CEF, Erasmus+, AgoraEU écartés (peu d'aides aux entreprises) — si faux : signal mff incomplet pour transport/éducation.
Task 4: Ruling: enveloppes extraites seulement des unités qui citent un montant (28 k car. sur 1,28 M) ; coût estimé ≈ 1-2 $ (haiku) — si faux : enveloppe manquée, notée absente plutôt qu'inventée.
Task 4: Ruling: exécution de forecast-sources mise en file après history-calls et history-texts (chain.sh) pour éviter les écritures concurrentes du cache ; sorties vérifiées avant la tâche 7 — si faux : la tâche 7 attend.
Task 4: complete (commits 1e0f066..e2a14e2, tests: uv run pytest -q → 47 passed, 1 warning in 4.47s)
Task 5: Ruling: contexte limité aux années ≤ année(asof) − 1 (plus strict que le plan : une valeur annuelle est publiée l'année suivante) — si faux : signal de contexte en retard d'un an.
Task 5: Ruling: appels ouverts après asof gardés seulement s'ils étaient connus à asof (programme de travail adopté ≤ asof couvrant l'année, ou topic observé sur le portail à la date de l'exécution forecast-sources) ; horizon de programmation 24 mois — si faux : prog_budget sous-estimé dans le test sur le passé.
Task 5: Ruling: aide_croissance = log1p(b1/1e6) − log1p(b0/1e6) (évite la division par zéro) ; aide_ecart en rangs centiles où une valeur nulle vaut 0 — si faux : ordre des priorités légèrement différent, sans effet sur les signes.
Task 5: Ruling: liens dédoublonnés par (topic, priorité) dans l'ordre publiée > v1 > historique > programmation.
Task 5: complete (commits e2a14e2..cf74a92, tests: uv run pytest -q → 50 passed in 4.46s)
Task 6: Ruling: les modèles classent ; le montant prévu vient du rang appliqué à la distribution des budgets de la dernière année connue (to_budget), fourchette = quantiles 10/90 % de l'erreur en log sur 2025 — si faux : montants à lire comme ordres de grandeur.
Task 6: Ruling: tendance = classes par quartiles de log1p(budget) − log1p(budget 2023), prévue vs réelle.
Task 6: Ruling: B appris à un an (panel 2022-2023) puis appliqué aux signaux 2023 pour 2025 et 2026 — si faux : B défavorisé, ce qui ne change que le choix A vs A+B.
Task 6: Run préliminaire (sans historique 2021-2023) : A 2026 Spearman 0,637, top20 0,55 ; A+B non retenue. À relancer après history-calls/history-texts.
Task 6: complete (commits cf74a92..8c44e9a, tests: uv run pytest -q → 54 passed in 4.60s)
Task 7: Ruling: budget central = budget actuel × croissance observée de même rang (priorités au-dessus de la médiane, bornée 10-90 %), ramenée vers la médiane en proportion du Spearman de réglage ; remplace « rang → distribution des budgets » (Task 6), qui donnait 185 Md€/an — si faux : montants trop prudents pour les priorités en tête.
Task 7: Ruling: fourchette = budget central × (1 + quantiles 10/90 % de l'erreur relative 2025) ; la borne basse vaut 0 car 10 % des priorités perdent tout financement d'une année à l'autre — rapporté tel quel.
Task 7: Ruling: une priorité sans aide en cours ni programmée est « stable » quel que soit son rang (test du plan) ; confiance « moyenne » = au moins 3 familles du même côté de la médiane que la tendance.
Task 7: Ruling: segments construits sur le signal « activité » de Q2 (version publiée), personnes physiques exclues ; part_concordant = part des entreprises aussi liées par l'appel ; segments pays = 27 pays présents.
Task 7: Constat : tendance_exacte 2026 = 0,15 (sous le hasard, 0,25) ; Spearman A 0,64 ; couverture des fourchettes 0,87. Rapporté tel quel.
Task 7: complete (commits 8c44e9a..8d400f5, tests: uv run pytest -q → 58 passed, 18 warnings in 4.98s)
Task 8: Ruling: étape « prévision » placée après les synthèses Q2 et « note stratégique » après le rapport (spec) ; le test vérifie cet ordre, pas « après la publication » (formulation du plan contradictoire avec la spec).
Task 8: Ruling: la prévision mensuelle relit la version en cours (raw_sources(version)), pas results/CURRENT, qui n'est publié qu'ensuite ; contexte Eurostat copié dans results/forecast/context.parquet pour les sessions neuves.
Task 8: Ruling: H-26 (J5) manquait au registre des hypothèses ; ajoutée « à valider avec J5 ».
Task 8: Ruling: CSV d'export nommés sans « : » (prev_priorites.csv, q2_activity_links.csv) — si faux : noms de fichiers CSV Q2 changés pour qui les scriptait.
Task 8: Ruling: tableaux de la note et de la page en « central » et « haut de fourchette » ; la borne basse (toujours 0) est expliquée en légende.
Task 8: Note TDD : test_export_forecast_sheets et test_monthly_runs_forecast écrits après le code (passés au premier lancement) ; les deux autres ont échoué d'abord.
Task 8: complete (commits 8d400f5..cb13904, tests: uv run pytest -q → 62 passed, 18 warnings in 4.92s)
Final: fixed history-calls/programmed_calls sans colonnes has_text/opening_year/window (AttributeError en exécution réelle) — test_history_calls_scope, test_programmed_calls_window RED→GREEN, suite 62/62
Final: fixed Critical 1 (backtest ran without history/context) — test_backtest_requires_history RED→GREEN; check_inputs() refuses empty inputs and records rows+sha256 in backtest.json "entrees"; suite 66/66
Final: fixed Important 1 (A vs A+B chosen on 2026) — test_model_chosen_on_2025 RED→GREEN (verified failing on old code); suite 66/66
Final: Ruling: model choice moved from 2026 to 2025 metrics — deviation from plan Task 6 (which chose on 2026) because choosing on the measurement year leaks it into the reported score — cost if wrong: A+B may be kept/dropped on a noisier year
Final: fixed Important 2 (growth not measured separately) — test_growth_metrics_and_upper_bound RED→GREEN; spearman_croissance, precision_top20_hausse, n_base; note and page relabelled; suite 66/66
Final: fixed Important 3 (coverage mislabelled) — same test + test_forecast_page_renders RED→GREEN; « sous le haut de fourchette » with base count; suite 66/66
Final: fixed Important 4 (programmed-only priority shown as [0,0]) — test_programmed_without_current_budget RED→GREEN; central = programmed budget / 2 (window of two years), tendance hausse, confiance basse, flag base_programmee; suite 66/66
Final: Ruling: programmed-only central = prog_budget/2 — the 2027-2028 window spans two years and budgets are per year — cost if wrong: an unbalanced WP (most calls in one year) halves or doubles that year
Final: minor (deferred): run.py .map(calls).fillna("") dtype warning
Final: minor (deferred): work-programme amendments after asof may leak into known programmed calls
Final: minor (deferred): context source date is per family, not per indicator
Final: minor (deferred): unparsable dates crash instead of being skipped
Final: minor (deferred): target() reads only v1 + historique links, not later versions
Final: minor (deferred): trend classes differ between backtest (growth quartiles) and forecast (score quartiles)
Final: minor (deferred): single-company country segments (suggest n >= 5)
Final: fixed history-texts crash (doc_id listed twice: yaml + retained candidates) — dedup in corpus/collect.py, yaml first; new test in tests/test_forecast.py RED→GREEN (checked by orchestrator), suite 67/67 (agent correctif-historique)
J5: Ruling: C-14 recorded as « constatée » with cause « probable, non prouvée » (usage limit; relay waits silently) — 2 h kill, 70 min silence and git 403 are established by events, the cause is only a correlation — cost if wrong: another blocker (embeddings, hung claude process) would remain; option A would still turn it into a reported failure (agent j5-diagnostic)
J5: Ruling: no follow-up message sent to the fired session — its final report already contains the run1 facts and it cannot reply — cost if wrong: rest of run1.log lost (agent j5-diagnostic)
Final: forecast-sources run 20261205T105935Z-23d5af — 197 programmed calls (all 2027, HORIZON only), 188 « décliné » links covering 61/113 priorities, 0 failures; MFF: 6/6 docs, 2070 commitments (1477 assigned), 11 quoted envelopes / 37 unquoted (agent sources-prevision)
Ruling: envelopes.parquet not used as is — the 37 « non chiffrées » come from bracketed unit_id returned by the LLM, not missing quotes; fix dispatched (agent correctif-enveloppes) — cost if wrong: instrument budgets (Horizon Europe, Global Europe, InvestEU) missing from the forecast
Ruling: the 2027-2028 horizon is only covered by 2027 calls (only WP 2026-2027 published); deliverables must say so — cost if wrong: short-term programmation signal understates 2028
J5: fixed option A (timeout 100 min + expiry alert, relay max wait 20 min logged) — 12 tests RED→GREEN (agent j5-correctif; orchestrator re-checked: 7 test_update failures with script+relay reverted), suite 82/82, relay 5/5
J5: Ruling: relay max wait counted from first rate limit, shared across requests, reset on success — per-request wait would be unbounded with 6 parallel requests — cost if wrong: other uses fail after 5 h total instead of per request
J5: Ruling: RelayRateLimited fails the step instead of counting items as failed — otherwise Q1/Q2 published with gaps — cost if wrong: non-monthly runs (taxonomy) stop instead of continuing partially; rerun resumes from cache
J5: Ruling: expiry issue opened by Python (monthly-expired) with shell alert as fallback — URL recorded in journal — cost if wrong: none
J5: Ruling: single exit code 5 for timeout and signals — one rule for the scheduled task — cost if wrong: an OOM kill (137) is retried once
J5: Ruling: step file fixed at data/runs/monthly_step.json — trap reads it without Python, data/ never pushed — cost if wrong: none
J5: Ruling: trap only covers the Python step — nothing acquired before — cost if wrong: an interrupt during setup stays silent as before
Final: fixed bracketed unit_id rejected in extract_envelopes and extract_commitments — test_envelope_accepts_bracketed_unit_id, test_commitment_accepts_bracketed_unit_id RED→GREEN (orchestrator re-checked), suite 82/82; envelopes 48/48 quoted from cache; measured losses: v1 894 commitments (+5.8 %), MFF 135, historique 1014 (agent correctif-enveloppes)
Ruling: programmation rerun 20261205T113309Z-d3442b kept — identical links (2955, 188 décliné), only run_id differs — cost if wrong: none
User decision (2026-12-05): re-extract everything now (v1 + historique + MFF) with the bracket fix; envelopes shown deduplicated, no total, annual ceilings and conditional amounts flagged
Ruling: historique run 20261205T105935Z-f5c0fe (old code, 16393 commitments) not committed — superseded by the re-extraction the user chose — cost if wrong: none (cache kept)
Final: dedup_envelopes added (eustrat/forecast/envelopes.py, 9 tests RED→GREEN incl. test_multiannual_is_not_an_annual_ceiling), 48 → 38 lines, no total; not wired yet (agent enveloppes-dedup)
Ruling: rounded communication amounts merge with precise proposal amounts within half the last significant unit and ≤ 0.5 % — that is what « EUR 865 billion » means — cost if wrong: two distinct close amounts merged (no case in data)
Ruling: instrument names compared as equal sets of significant words, single exception communication → proposal title instrument — « Budgetary guarantee » vs « … for Ukraine » must not merge — cost if wrong: a renamed duplicate stays
Ruling: 409 Md€ (ECF incl. Horizon Europe) kept from the communication — no proposal states 409 — cost if wrong: readers add 409 + 234.3 + 175; page legend must say « Horizon Europe compris »
Ruling: nature read from quote and instrument name, conditional beats annual — the 54.6 Md€ quote lacks « if » — cost if wrong: wrong nature if the model mislabels; quote shown alongside
Ruling: merge requires same nature — period envelope ≠ annual cap — cost if wrong: none
To review by a human: Social Climate Plans 0.65 Md€ (quote « EUR 65 000 0000 », period 2026-2032, malformed number)
Final: re-extraction done (agent reextraction-v1) — v1 15296→16190 (+894, 769 assigned), historique 16393→17407 (+1014), MFF 2070→2205 (+135); old ids/rows identical (orchestrator re-checked), taxonomy.json unchanged, 9 tests RED→GREEN (re-checked: 9 fail with code reverted), suite 100/100
Ruling: old ids kept, new ones numbered after, column added_reextraction — references stay valid, column marks what humans must review — cost if wrong: one column to drop
Ruling: --reuse-texts / --mff-commitments-only re-extract from already segmented texts — only way to replay cached prompts exactly — cost if wrong: a text changed online since 5/12 not taken into account until next full collection
Ruling: taxonomy.json untouched (evidence and counters of the validated version) — changing evidence would change Q1/Q2 prompts — cost if wrong: app/report counters understate v1 commitments by 894 until decided
Known gap: chunk 52022DC0600|29 not extracted (« Prompt is too long », HTTP 400) — not a rate limit, nothing bypassed
To review by a human: 894 v1 commitments added (added_reextraction), then 1014 historique and 135 MFF
Final: wired envelopes dedup (page, note), « appels programmés connus : 2027 seulement », 8 tests RED→GREEN (re-checked: 5 fail with page/note/run reverted), suite 108/108; chain forecast-sources → backtest → forecast 2026-12 → forecast-note all exit 0 (agent finalisation-j6)
Ruling: note cites the 8 largest period envelopes excluding sub-envelopes; ceilings/conditionals as counts; the page lists all 38 — cost if wrong: an expected instrument (InvestEU 70, guarantee 95) only on the page
Ruling: programmed-calls coverage read from calls.parquet, not hard-coded — cost if wrong: none
Ruling: page remark shortened to « Horizon Europe compris » — cost if wrong: none
Backtest (A retained, chosen on 2025): 2026 spearman 0.566, top20 0.50, spearman_croissance -0.177, top20_hausse 0.20, tendance 0.194, sous_haut 0.866, n_base 67; B on 2026: spearman 0.759, top20 0.65
Final: minor (deferred): page reliability box prints decimals with a point (0.57) instead of a comma
Final: minor (deferred): base_programmee (2027 calls) also flags 12 priorities on the 2028-2034 horizon
Final: minor (deferred): LLM text cites P112 with a malformed zero-amount fact « 0 € (fourchette 0 € à 0 €) »
Final: minor (deferred): note cites both the Fund (865.08) and NRP Plans (782.88) included in it — overlap stated, no total
User decision (2026-12-05): J6 NOT validated — rework the growth model: naive baselines (persistence, mean reversion), growth target, rolling validation 2022-2025, trend labels shown only if the model beats both baselines on 2026 (rule fixed before reading 2026)
User decision (2026-12-05): update v1 counters now
Final: taxonomy-recount (eustrat/taxonomy/recount.py) — only counters + recount block changed in taxonomy.json (orchestrator diff), no Q1/Q2 prompt reads them (ask.py only), Méthode page mention, C-15; tests RED→GREEN re-checked by orchestrator, suite 115/115 (agent compteurs-v1, report lost in container restart)
