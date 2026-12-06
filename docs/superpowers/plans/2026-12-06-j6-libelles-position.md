# J6 — Libellés de position : plan
**Spec:** `docs/superpowers/specs/2026-12-06-j6-libelles-position.md`. Tests : `uv run pytest -q` (194 verts au départ).

## Review Focus
- Aucun « hausse »/« baisse » restant comme étiquette de position dans page, tableau de bord, export, note
  (les noms de mesures « Top 20 des hausses », « tendance exacte » sont permis).
- `forecast.parquet` et `backtest.json` inchangés (empreinte de backtest.json identique : J6 reste validé).
- Mode tendances masquées inchangé.
- La note régénérée passe `check()` et ne parle pas de hausse/baisse de montant pour une priorité.

### Task 1 : source unique des libellés (`eustrat/forecast/coverage.py` ou nouveau module) + page Détail + tableau de bord
Tests RED→GREEN : `test_position_labels_map`, tests AppTest page et tableau de bord sur les nouveaux libellés.
### Task 2 : export et note (faits, consignes LLM, contrôle lexical)
Tests RED→GREEN : export, note (faux LLM) ; contrôle lexical rejette « en hausse » appliqué à une priorité.
### Task 3 : exécution
`forecast-note` (et `forecast` seulement si nécessaire, sans changer backtest.json), relire PDF, captures page.
