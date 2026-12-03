# Product

<!-- impeccable:product-schema 1 -->

Rédigé le 3 décembre 2026 à partir du cahier des charges (docs/CAHIER_DES_CHARGES.md) et des décisions validées
(docs/DECISIONS.md, docs/HYPOTHESES.md). Aucun entretien supplémentaire : chaque point ci-dessous y est écrit ;
les points encore ouverts sont signalés comme tels.

## Platform

web

## Users

Un seul utilisateur, le commanditaire, en veille et en aide à la décision sur les financements européens. Il
cherche à savoir si ce que la Commission européenne déclare comme stratégie est réellement décliné en appels à
propositions, puis si les entreprises financées relèvent de cette stratégie. Pas de publication prévue à ce stade.

## Product Purpose

Relier trois mondes qui ne se citent pas entre eux : les textes politiques de la Commission (2024-2026), les appels
de cinq programmes (Horizon Europe, Europe numérique, LIFE, Fonds pour l'innovation, FED / EDIP) et les entreprises
de l'UE-27 financées. Deux questions : Q1, chaque priorité déclarée se retrouve-t-elle dans les appels, avec quelle
intensité, et quels appels ne relèvent d'aucune priorité ; Q2, les entreprises financées s'inscrivent-elles dans les
priorités. Réussir, c'est répondre à ces questions avec des chiffres que l'utilisateur peut remonter jusqu'aux
passages sources.

## Positioning

Chaque lien est une paire de citations exactes (Commission d'un côté, appel de l'autre), avec score, catégorie,
confiance et identifiants. La taxonomie des priorités est extraite des textes, pas imposée. Un score élevé indique
qu'un appel reprend une priorité, pas qu'elle l'a causé.

## Operating Context

Tableau de bord Streamlit lancé en local ; données mises à jour chaque mois par une tâche planifiée. Sorties :
tableau de bord, rapport écrit, exports Excel/CSV, interrogation en langage naturel. Chaque jalon (J0 à J5) est
validé par le commanditaire avant le suivant.

## Capabilities and Constraints

- Vues par priorité, appel, entreprise, pays, année ; filtres ; accès aux preuves.
- Couverture déclarée : part analysée et part exclue, avec raisons.
- Pas de données sur des personnes physiques ; citations courtes seulement ; licences et limites de débit respectées.
- Interface et rapports en français ; sources en anglais.
- Validation automatique des liens (pas d'échantillon manuel) : la fiabilité réelle n'est pas mesurée, et
  l'interface le rappelle.
- Ouvert : tolérance de variabilité entre exécutions.

## Evidence on Hand

Données réelles du pipeline (data/processed, results/). Aucun témoignage, client ou chiffre extérieur : rien de tel
ne doit être inventé.

## Product Principles

1. Tout chiffre affiché renvoie à sa source.
2. Un résultat absent ou provisoire est dit tel, avec ce qui le débloquera.
3. Corrélation, jamais causalité.
4. Les écarts (priorités sans appels, appels sans priorité) sont l'information, pas un défaut à masquer.
