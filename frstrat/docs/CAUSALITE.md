# Étude de causalité : contexte, priorités budgétaires, appels et aides (HF-109, approuvée le 30/12/2026)

Étiquette obligatoire sur chaque résultat : « Prévision indicative ; fiabilité mesurée : … ; un score n'établit pas de lien
de cause à effet ; non contrôlée par des experts humains. »

Commande : `.venv/bin/python -m frstrat.causalite`. Sorties : `results/fr/<version>/causalite.json` et
`causalite_tests.parquet`. Réglages : `config/fr/causalite.yaml`, fixés avant toute mesure. L'étude est affichée seulement :
elle n'alimente aucune prévision ni le classement. Bibliothèque nécessaire : `statsmodels` (`requirements.txt`). La chaîne `python -m frstrat strategie` la relance à chaque
fois, après la publication ; un échec donne une alerte et n’empêche rien.

## La question

A. Un indicateur économique mensuel aide-t-il à prévoir, quelques mois plus tard, le nombre d'appels ouverts, en plus de ce
que le passé des appels dit déjà ?

B. Une hausse des crédits proposés par le gouvernement (PLF de l'année Y contre LFI de Y-1) va-t-elle avec plus d'appels et
plus d'aides versées en Y dans la famille concernée ?

On mesure une **antériorité prédictive**. Ce n'est pas une preuve de cause : un troisième facteur, le calendrier de
publication des données ou le hasard peuvent produire le même résultat.

## Étude A : contexte et ouverture d'appels

- **Cible** : nombre d'appels ouverts par mois (nationaux, régionaux, européens ; puis par famille pour les nationaux et
  régionaux réunis, si au moins 24 mois ont un appel). Mois révolus seulement.
- **Indicateurs** : les séries mensuelles de `contexte_long`, en variation sur 12 mois (en logarithme si la série est
  toujours positive). Chaque valeur n'est utilisée qu'après son délai de publication (au moins un mois).
- **Modèle** : compte de Poisson, ou binomiale négative si le modèle sans indicateur est surdispersé (déviance/ddl > 1,5),
  avec les comptes passés (1 et 12 mois), le mois de l'année et une tendance. On ajoute l'indicateur décalé de 1, 3, 6 ou
  12 mois (en plus du délai de publication) et on compare les deux modèles (test du rapport de vraisemblance).
- **Effet** : rapport de taux pour un écart-type de plus, avec intervalle à 95 %.
- **Tests multiples** : Benjamini-Hochberg, 10 % de fausses découvertes, sur tous les tests testables.
- **Placebo** : le même modèle avec la valeur de l'indicateur L mois dans le futur ; significatif (p < 0,05) = résultat
  invalidé.
- **Contrôle négatif** : les appels européens ne devraient pas dépendre de la conjoncture française ; tout signal est signalé
  comme artefact possible.
- **Hors échantillon** : à partir de chaque mois de janvier, prévision **directe** des 12 mois suivants, avec un modèle par
  horizon h qui n'utilise que l'information connue à l'origine (au moins 3 origines). Au-delà du décalage L, l'indicateur
  n'est pas connu : il est neutre. Si l'erreur moyenne dépasse le plus grand compte mensuel observé, le gain est « non
  exploitable » et le verdict ne peut pas être « antériorité prédictive détectée » (au mieux « signal fragile »).
- **Dates imputées** : si plus de la moitié des dates d'ouverture d'une source sont des 1er janvier, les appels datés de ce
  jour sont retirés de l'étude A ; l'étude B (annuelle) les garde. Règle appliquée à toute source, sans choix au cas par cas.
- **Verdict** : « antériorité prédictive détectée » (significatif après correction, placebo non significatif, gain hors
  échantillon positif) ; « signal fragile » (significatif mais un contrôle échoue) ; « pas d'antériorité détectée » ; « non
  testable » (moins de 24 mois communs, ou aucune série).

## Étude B : priorités budgétaires

- **Signal** : variation des crédits de paiement des programmes rattachés aux dispositifs d'une famille (chaque programme
  compté une fois par famille, pondéré par les crédits de la LFI de Y-1). Rattachements approuvés et proposés.
- **Cibles** : (B1) nombre d'appels nationaux et régionaux ouverts en Y, années complètes ; (B2) variation logarithmique des
  montants versés, Y contre Y-1, sur les dispositifs complets les deux années.
- **Modèle** : effets fixes par famille et par année. p par 1 000 permutations du signal entre années dans chaque famille ;
  intervalle par rééchantillonnage des familles.
- **Contrôles** : placebo (signal de Y+1) ; causalité inverse (montants de Y-1 expliquant le signal de Y, signalée mais hors
  grille) ; signe identique sur les deux moitiés de la période. Minimum 4 familles et 6 années.

## Limites

- Données observées, sans expérience : aucune conclusion causale.
- Les appels datés ne couvrent qu'environ 7 ans (depuis mi-2019), 4 ans pour l'Europe. Ceux de l'ANR (investissements
  d'avenir) et de l'Occitanie n'ont pas de date d'ouverture : la série « nationale » ne contient que `aap_tee`, la série
  « régionale » que `aap_idf`.
- Les catalogues sont des instantanés : des appels anciens retirés des sites manquent. `aap_tee` date la plupart de ses
  appels d'un 1er janvier : ils sont retirés de l'étude mensuelle, dont la série « nationale » devient très courte.
- Sur les séries creuses, les prévisions hors échantillon divergent même en prévision directe : gain non exploitable.
- Les séries de contexte sont les valeurs révisées d'aujourd'hui, pas celles publiées à l'époque.
- Peu de familles, et des programmes partagés entre elles : le signal budgétaire diffère peu d'une famille à l'autre, et les
  effets fixes par année en absorbent l'essentiel. La puissance de l'étude B est très faible.
- « Pas d'antériorité détectée » ne veut pas dire qu'il n'y a pas d'effet : les données sont trop courtes pour le voir.

## Corrections apportées après la première mesure

La première mesure utilisait une prévision récursive, qui divergeait, et gardait les dates imputées. Les deux corrections
ci-dessus ont été décidées sur le principe avant la nouvelle mesure ; aucun réglage n'a été ajusté ensuite.
