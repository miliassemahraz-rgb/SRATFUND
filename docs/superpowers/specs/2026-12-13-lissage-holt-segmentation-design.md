# Lissage exponentiel, Holt amorti et groupes d'entreprises : module exploratoire

Statut : proposée et approuvée le 13/12/2026 (« planification opus niveau moyen, développement Sonnet »).

## 1. Intention

Le cabinet veut deux choses :
- un second éclairage sur les priorités que l'UE financera, par des méthodes classiques de séries temporelles (lissage
  exponentiel simple et méthode de Holt) ;
- une segmentation des entreprises à cibler.

Ce module est **exploratoire** : il ne remplace pas le modèle C et ne passe pas la règle d'adoption de J7. Il est
publié à côté, avec sa fiabilité mesurée sur le passé, pour que le lecteur juge.

## 2. Décisions de l'utilisateur (13/12/2026)

- Place : « Module exploratoire à part ».
- Pas de temps : « Annuel, Holt amorti ».
- Segmentation : « Groupes par profil d'activité » (regroupement automatique, segments nommés après coup).

## 3. Contraintes

- Série disponible : aides déclinées par priorité et par année d'ouverture des appels, 2021 à 2026 (`models.target`),
  soit 6 points au plus. 56 à 77 priorités financées selon l'année.
- C, `backtest.json`, `VALIDATED` et `forecast.parquet` ne changent pas (empreinte f7e401040caddb83).
- Aucun total des montants prévus. Jamais « hausse » ou « baisse » pour une priorité ; libellés de position H-35.
- Aucune entreprise nommée, aucun PIC dans les sorties ; personnes physiques exclues ; groupes de moins de 10
  entreprises non publiés.
- Mentions obligatoires : « exploratoire : non retenu par le test d'adoption » et « un score n'établit pas de lien
  de cause à effet ; fiabilité non vérifiée par des humains ».
- Pas de nouvelle dépendance : lissage, Holt et k-moyennes écrits en numpy (mon choix).

## 4. Prévisions par lissage

**Série.** y_t = log1p(aides_t / 1e6), t = 2021 à 2026, 0 les années sans aide.

**Méthodes.**
- Lissage exponentiel simple (SES), paramètre α.
- Holt amorti : niveau, tendance, amortissement φ ; paramètres α, β, φ.
- Initialisation : niveau = y_2021, tendance = y_2022 − y_2021 (mon choix).

**Réglage des paramètres.** Grille α, β ∈ {0,1 ; 0,2 ; … ; 0,9}, φ ∈ {0,8 ; 0,9 ; 0,98}. Critère : somme des
erreurs au carré des prévisions à un pas, toutes priorités confondues, sur les seules années connues à l'origine.
Paramètres communs à toutes les priorités (6 points ne suffisent pas à régler une priorité seule).

**Priorités prévues.** Au moins 3 années financées entre 2021 et 2026. Les autres : « historique trop court », sans
prévision.

**Horizon.** 2027 (h = 1). 2028 (h = 2) publié avec la mention « horizon deux ans : plus incertain ».

**Sorties par priorité.** Niveau lissé, prévision SES et Holt 2027, Holt 2028, position (quartile du score
Holt 2027 − y_2026 parmi les priorités prévues, libellés H-35), et la position C à côté pour comparaison.

**Fiabilité indicative.** Même plis et mêmes mesures que H-32/H-33 (corrélation de rang de la croissance, top 20 des
hausses, tendance exacte), cibles 2023 à 2026, paramètres réglés à chaque pli sur les années antérieures seulement.
Les plis à moins de 3 points d'historique (cible 2022) sont omis. Résultats publiés à côté de ceux de C et des
références, sans décision.

## 5. Groupes d'entreprises par profil d'activité

**Unité.** Entreprise (personne morale) ayant au moins un lien « activité » dans `results/q2/v1/company_priorities`.

**Variables** (centrées-réduites) :
1. log1p(nombre de projets) ;
2. log1p(montant reçu) ;
3. nombre de priorités couvertes ;
4. part du montant reçu dans des priorités « très bien placées » ou « mieux placées » selon C ;
5. PME (0/1) ;
6. UE-13 (0/1) ;
7. nouvel entrant (0/1, règle `segments.habitues`).

**Méthode.** k-moyennes, k de 3 à 6, 20 départs, graine fixe ; k retenu par la meilleure silhouette (calculée sur
un échantillon fixe de 3 000 entreprises si besoin).

**Nom des groupes.** Règles écrites d'après les moyennes du groupe (par exemple « PME primo-accédantes, peu de
projets »), pas de modèle de langage (mon choix).

**Sorties par groupe.** Effectif, médianes des variables, parts PME/UE-13/nouveaux, 5 priorités où le groupe
pèse le plus, et la part de son montant dans les priorités bien placées. Un groupe de moins de 10 entreprises est
fusionné dans « autres ».

## 6. Où c'est publié

- `results/forecast/2026-12/lissage.parquet` et `groupes_entreprises.parquet`, plus leurs CSV d'export.
- Plateforme web : un onglet « Lissage et groupes » (jeux `lissage` et `groupes`), avec les mentions.
- La note stratégique n'est pas modifiée dans ce lot (mon choix).
- Nouvelle entrée H-37 dans docs/HYPOTHESES.md.

## 7. Non-objectifs

- Pas d'adoption du lissage à la place de C.
- Pas de Holt-Winters ni de pas trimestriel.
- Pas de données nouvelles (secteur, effectif).

## 8. Ordre avec J7

Ce module ne dépend pas de J7 et peut être fait avant. La spec J7 reste en attente d'approbation.

## 9. Précisions apportées par le plan (13/12/2026, choix de l'orchestrateur)

- Fiabilité : la règle des 3 points l'emporte ; la cible 2023 est omise et signalée, plis calculés 2024, 2025, 2026.
  C et les références sont recalculés sur la même base que chaque pli (lecture seule de C).
- Positions Holt : un libellé H-35 par quartile, sans le seuil de 25 % propre à C ; colonnes Holt et C côte à côte,
  avec la mention qu'elles ne sont pas strictement comparables.
- Variables d'entreprise : projets = `companies_summary.n_projects` (sans doublons), montant = `eu_contribution_eur`,
  part bien placée sur le montant des liens « activité » (0 si montant nul).
- Groupes < 10 : fusionnés dans « autres » ; « autres » non publié s'il reste < 10, effectif non publié dans le meta.
- Fiabilité publiée dans `lissage_fiabilite.csv` et `lissage_meta.json`.
- Classeur Excel (`export.py`) non modifié dans ce lot.
