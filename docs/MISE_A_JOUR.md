# Mise à jour mensuelle (J5)

Une tâche planifiée Claude Code lance chaque mois une session cloud neuve sur ce dépôt. La session exécute `bash scripts/monthly.sh`. La conception est décrite dans `docs/superpowers/specs/2026-12-04-j5-design.md`, et les hypothèses en H-26 de `docs/HYPOTHESES.md`.

## Ce que fait une exécution

1. **Restauration.** La session récupère la branche `etat` dans `data/etat` et reconstruit le cache du modèle (`data/cache/llm.sqlite`) et les embeddings.
2. **Collecte.**
   - Elle recollecte les appels du portail F&T, les projets CORDIS et F&T, et FTS.
   - Si une source est indisponible, l'exécution échoue. Aucun résultat partiel n'est publié.
3. **Contrôle des sources.**
   - Les colonnes attendues sont vérifiées, et le volume doit atteindre au moins 80 % de celui du mois précédent.
   - Un écart est traité comme un changement de format, et l'exécution s'arrête.
4. **Calculs.**
   - Q1, Q2, appels d'origine, entrepreneurs individuels et synthèses sont recalculés avec la taxonomie figée (v1) et les mêmes seuils.
   - Les éléments déjà classés viennent du cache. Seuls les appels et projets nouveaux ou modifiés appellent le modèle.
   - **Prévision (J6).** Les indicateurs Eurostat sont recollectés (sinon la dernière copie, `results/forecast/context.parquet`), puis les prévisions, segments et opportunités sont recalculés dans `results/forecast/AAAA-MM`, avec les poids figés du test sur le passé (`results/forecast/backtest.json`, hypothèses H-27 à H-30).
5. **Textes en file.** Les nouvelles communications de la Commission sont listées dans `results/updates/AAAA-MM/textes_en_file.md`. La taxonomie n'est pas modifiée.
   - Si un site refuse l'accès, l'étape est notée « non faite ».
6. **Publication.**
   - Les résultats sont écrits dans `results/q1/AAAA-MM` et `results/q2/AAAA-MM`, avec un fichier `PUBLISHED`.
   - `results/CURRENT` désigne la version publiée, que lisent le tableau de bord, les exports, les questions et le rapport.
   - `v1` reste la version validée de référence, et n'est jamais réécrite.
7. **Journal.** Il est écrit dans `results/updates/AAAA-MM/journal.md` et `journal.json`. Il contient :
   - les étapes ;
   - les volumes des sources ;
   - les nouveaux appels et projets ;
   - les écarts de parts par statut ;
   - les priorités qui changent de catégorie.
8. **Push.**
   - Le cache ajouté est poussé sur `etat`, que l'exécution réussisse ou échoue.
   - En cas de succès, les résultats, le journal, le rapport et la note stratégique (`results/forecast/AAAA-MM/note_strategique.pdf`, étape « note stratégique » après le rapport) sont poussés sur `main`.

## Alertes

- Une notification push est envoyée à la fin de chaque exécution.
- En cas d'échec, la session ouvre une issue GitHub qui indique l'étape fautive, et la version affichée ne change pas.

## Branche `etat`

Elle contient seulement :

- `llm/AAAA-MM-JJ.jsonl.gz` : les réponses du modèle et le journal des coûts ajoutés ce jour-là. Les invites n'y sont pas.
- `emb/` : les embeddings, sous forme de vecteurs.

Les données brutes et traitées n'y sont jamais, car elles contiennent des noms de personnes. Le code refuse d'écrire un dossier `raw`, `processed` ou `hf` sur cette branche.

## Relancer à la main

```bash
bash scripts/monthly.sh
```

Pour tester l'alerte sans rien publier :

```bash
bash scripts/monthly.sh --simulate-format-change
```

Une relance dans le même mois réécrit la même version `AAAA-MM`.
