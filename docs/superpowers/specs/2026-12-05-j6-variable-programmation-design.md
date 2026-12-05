# J6 — Test d'une variable « appels programmés de l'an prochain » (design court)

Date : 5/12/2026. Statut : approuvé par l’utilisateur le 5/12/2026.

## Pourquoi
J6 est validé : la règle d'affichage masque les tendances, parce que le modèle A+B n'est qu'à égalité avec
« retour vers la moyenne » sur le top 20 des hausses en 2026. Le relecteur a fait remarquer que la
programmation n'entre dans les modèles que par le rang de son niveau. Or les appels déjà programmés pour
l'année suivante, rapportés aux aides de l'année en cours, sont presque la cible. L'utilisateur a choisi :
« Valider + tester la variable », et « Ajouter FED 2026 ».

## Objectifs
- Ajouter le programme de travail du Fonds européen de la défense 2026 (adopté le 17/12/2025, avec sa source)
  à `config/forecast_indicators.yaml`.
- Tester la variable `prog_suivante` = log1p(appels programmés connus à l'origine qui ouvrent en o+1, en M€)
  − log1p(aides de o, en M€). Le test passe par la même règle, les mêmes références et la même validation hors
  pli que H-32.

## Non-objectifs
Aucun autre signal, aucun changement des seuils ni des références.

## Anti-objectif
Présenter ce test comme aussi neutre que le premier : 2026 est déjà connu.

## Design
- **Candidats ajoutés**, à côté de A, B et A+B :
  - **B+** : B avec `prog_suivante` en plus ;
  - **C** : `prog_suivante` seule, sans aucun réglage. C'est une prévision transparente : « la croissance suit
    les appels déjà programmés ».
- **Choix du modèle** : inchangé, sur les prévisions hors pli des plis communs (cibles 2024 et 2025).
- **Règle d'affichage** : inchangée. Elle est appliquée au modèle retenu, sur 2026.
- **Neutralité** : `backtest.json` et la page portent la mention « test exploratoire : 2026 était déjà connu
  quand la variable a été proposée ».
  - Si le modèle retenu passe la règle sur 2026, les tendances s'affichent avec cette mention.
  - Elles ne s'affichent que si le modèle bat aussi les références sur la moyenne hors pli des cibles 2024 et
    2025. C'est une condition ajoutée, plus stricte, qui compense le fait que 2026 était connu.
- **Limite connue, à documenter (H-33)** : la part de l'année suivante déjà programmée varie beaucoup selon le
  calendrier d'adoption des programmes de travail : 31 % pour 2025, 84 % pour 2026. La variable est donc plus
  faible certaines années.
- **Traçabilité** :
  - nouvelle hypothèse H-33 ;
  - les métriques de B+ et C sont ajoutées à `backtest.json` ;
  - l'ancien `backtest.json` (H-32) est archivé en `backtest_h32.json`.

## Laissé au constructeur
- Le nommage.
- La façon de calculer « appels programmés ouvrant en o+1 » à partir de `_known_programmed`, en filtrant
  l'année d'ouverture.
