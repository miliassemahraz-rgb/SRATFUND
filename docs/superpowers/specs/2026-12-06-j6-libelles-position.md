# J6 — Libellés de tendance renommés en position relative (design court)

Date : 6/12/2026. Statut : approuvé par l'utilisateur (« Renommer les libellés (Recommandé) »).

## Pourquoi
La « tendance » J6 est un quartile du score de croissance prévue (position relative parmi les priorités
financées), pas le sens du montant : sur la version 2026-12, 24 des 36 priorités « en hausse » ont des aides
prévues inférieures à leurs aides actuelles, et 60 sur 72 un montant prévu en baisse. Les mots hausse/baisse
induisent en erreur.

## Objectif
Afficher partout (page Détail, tableau de bord, note, export) :
| valeur stockée | libellé affiché |
|---|---|
| forte hausse | très bien placée |
| hausse | mieux placée |
| stable | dans la moyenne |
| baisse | moins bien placée |
| baisse + appels de l'an prochain non publiés | moins bien placée (appels de l'an prochain non publiés) |
Titres et phrases adaptés en conséquence (ex. « Priorités financées mieux placées », colonne « Position »).

## Non-objectifs
Aucun changement des valeurs stockées (forecast.parquet, colonne `tendance`), du modèle, du backtest, des
métriques et de leurs noms (« Top 20 des hausses », « tendance exacte » restent : ce sont des mesures de
croissance réelle). `backtest.json` inchangé.

## Contraintes
- Un seul dictionnaire de libellés (source unique) réutilisé par page, tableau de bord, note, export.
- Note : les consignes au modèle de langue et le contrôle lexical sont adaptés — en mode tendances affichées,
  la note emploie les nouveaux libellés et ne présente pas la position comme une hausse ou une baisse de
  montant ; régénérer la note (forecast-note) et relire le PDF.
- Couleurs du graphe 4 inchangées (palette divergente validée), seule la légende change.
