# J6 — Tableau de bord : plan

**Goal:** onglet « Tableau de bord » (7 éléments) sur la page Prévisions.
**Spec:** `docs/superpowers/specs/2026-12-05-j6-tableau-de-bord-design.md` (approuvée le 5/12/2026).
**Tech Stack:** Python, pandas, Altair, Streamlit AppTest, pytest (`uv run pytest -q`, 163 verts au départ).

## Global Constraints
- Aucune somme de montants prévus ; comptes de priorités seulement pour les chiffres clés.
- Mode tendances masquées : aucune tendance ni montant prévu dans le tableau de bord.
- Chaque graphe est construit par une fonction pure (données → `alt.Chart`), testée via `chart.to_dict()`.
- Couleurs : jetons `ui.t` / palettes validées par le script du skill dataviz (clair et sombre).

## Review Focus
- meta sans `couverture_annee_suivante` ou sans `plis` (anciennes versions) → graphe 2 remplacé par un message, pas d'exception.
- Opportunités vides ou aucun quadrant « priorité d'action » → graphe 7 remplacé par un message.
- Domaine inconnu (taxonomie absente) → libellé « Autre », pas de NaN dans l'axe.
- Priorité sans budget_central (nouvelle priorité) exclue du graphe 5.
- Les pays (segments à 2 lettres) n'apparaissent pas dans le graphe 7.

### Task 1 : module `eustrat/app/dashboard_forecast.py` (fonctions de données et de graphes)
- Fonctions : `key_counts(fc)`, `coverage_frame(meta)`, `model_vs_refs_frame(meta)`, `trends_by_domain(fc, domains)`,
  `top_priorities(fc, names, n=15)`, `programme_frame(meta)`, `targets_by_type(opp)` + un `*_chart` pour chacun.
- Tests (RED puis GREEN) : un test par fonction de données, avec valeurs exactes sur petits jeux ; tests des
  cas de la Review Focus ; `test_dashboard_never_sums_predicted_amounts` ; `test_dashboard_hidden_mode_no_trends`.

### Task 2 : onglets sur la page
- `pages_forecast.forecast()` : `st.tabs(["Tableau de bord", "Détail"])` ; Détail = `view(...)` inchangé.
- Tests AppTest : l'onglet existe, les 7 titres apparaissent, l'avertissement de couverture et la mention de
  causalité sont visibles ; mode masqué sans « hausse ».

### Task 3 : vérification visuelle
- Capture de la page (clair et sombre), relecture contre `references/anti-patterns.md` du skill dataviz.
