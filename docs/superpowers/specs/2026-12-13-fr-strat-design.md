# fr-strat : stratégie et prévisions du marché français des aides (note de conception)

Version 1, 13 décembre 2026. Validée par le commanditaire le 13/12/2026 (« Oui ça me convient »), sur la
proposition faite en conversation. Les points marqués « choix du constructeur » sont mes choix, à relire.

## Intention

Le commanditaire est manager « aides et subventions » dans un cabinet de conseil. Il veut une plateforme, sur le
modèle d'eu-strat, centrée sur le marché français, pour :

1. définir la stratégie du cabinet (quels dispositifs, quels secteurs, quelles régions travailler) ;
2. prévoir l'évolution des aides sur 3 ans (2027, 2028, 2029) à partir des 5 dernières années (2022-2026) ;
3. savoir quels profils de clients cibler en priorité.

Les prévisions doivent être aussi précises que l'historique le permet, sensibles au contexte économique,
réglementaire et budgétaire, et recalculées à chaque mise à jour (« à l'écoute du marché »).

## Objectifs

- **Marché des aides 2022-2026** : budgets engagés, nombre de lauréats et montant moyen par dispositif
  (France 2030, Bpifrance, ADEME, CIR/CII, FEDER régional, aides régionales), par secteur (NAF), taille
  d'entreprise et région.
- **Contexte** : indicateurs économiques (INSEE, Banque de France, Eurostat), budgétaires (lois de finances,
  crédits des missions et programmes) et réglementaires (textes qui créent, modifient ou suppriment un dispositif),
  chacun relié aux dispositifs qu'il influence par une table versionnée.
- **Prévisions 2027-2029** par dispositif : tendance (forte hausse, hausse, stable, baisse, forte baisse),
  budget probable en fourchette, confiance, signaux explicatifs, fiabilité mesurée par un test sur le passé.
- **Scénarios** : l'utilisateur modifie une hypothèse de contexte (ex. loi de finances restrictive, réforme du CIR,
  croissance plus faible) et les prévisions sont recalculées, à côté du scénario central.
- **Clients à cibler** : matrice croissance prévue du dispositif × accessibilité pour un profil d'entreprise
  (secteur NAF, tranche d'effectif, région, primo-bénéficiaire ou habitué), tirée des données de lauréats et de
  Sirene. Une liste de profils recommandés par horizon.
- **Note stratégique mensuelle** (Word/PDF) : priorités du trimestre, signaux d'alerte, rédigée par le modèle de
  langue uniquement à partir de faits calculés `{F:id}`, comme le rapport eu-strat (H-25).
- **Mise à jour mensuelle** automatique avec journal, versions et alertes, comme eu-strat J5.

## Non-objectifs

- Prévoir le chiffre d'affaires du cabinet ou le succès d'un dossier précis (aucune donnée interne fournie ;
  le commanditaire n'a pas répondu sur son historique interne : choix du constructeur, hors périmètre v1).
- Évaluer une entreprise nommée.
- Prédire un appel précis au-delà de ce qui est publié.

## Anti-objectifs (échec même si tout tourne)

- Afficher des chiffres plus précis que ce que 5 ans d'historique permettent.
- Présenter une corrélation comme une cause.
- Produire une recommandation sans signal traçable.
- Collecter ou profiler des personnes physiques (dirigeants, entrepreneurs individuels nommés).
- Contourner un accès refusé ou des conditions d'usage.

## Contraintes

- Règles d'eu-strat reprises : chaque chiffre renvoie à sa source (URL, date, identifiant, empreinte) ; hypothèses
  listées dans `frstrat/docs/HYPOTHESES.md` ; licences et limites de débit respectées.
- Interface, rapports et code commentés en français.
- **Historique court** : 5 ans. Le test sur le passé prévoit 2025-2026 avec l'information datée au plus tard du
  31/12/2024 ; réglage des poids sur 2025, fiabilité publiée sur 2026. Une prévision non testable est marquée
  « non testée ». Les fourchettes viennent des erreurs observées.
- **Réseau** : les sources françaises ne sont pas joignables depuis l'environnement actuel ; leurs hôtes doivent
  être autorisés. Une source qui exige un compte (Légifrance/PISTE, API INSEE, Banque de France) est demandée au
  commanditaire ou remplacée par un accès ouvert équivalent.
- **Phase 0 d'abord** : vérifier accès, format, couverture 2022-2026, clés de jointure (SIREN) et licence de
  chaque source avant d'écrire le pipeline, comme eu-strat J0. Une source indisponible réduit le périmètre ;
  elle n'est jamais simulée.

## Approches

- **A. Paquet `frstrat` dans le dépôt SRATFUND, qui réutilise les briques d'eu-strat (retenue, choix du
  constructeur).** Accès HTTP limité, relais Claude Code, versions, journal, mise à jour mensuelle, rapport
  Word/PDF, style du tableau de bord. Moins de code nouveau, mêmes garanties.
- B. Nouveau dépôt indépendant : plus propre à terme, mais recopie des briques et un dépôt à créer par le
  commanditaire. Possible plus tard (extraction du paquet).
- C. Page web unique (artifact) avec données figées : rapide, mais pas de mise à jour automatique ni de modèle
  testé. Écartée.

**Ajout du 14/12/2026 (demande du commanditaire)** : le modèle B est une **régression logistique** qui donne la
probabilité qu'un domaine (famille) et un type d'entreprise (section NAF × catégorie PME/ETI/GE) soient financés
dans les 6 prochains mois et en 2027, 2028, 2029. Corrélations retenues : point-bisériale et AUC univariée pour
choisir les variables face à une cible binaire, Spearman pour la redondance entre variables et pour juger le
classement des prévisions. Détail dans le plan, Task 8.

Modèle de prévision : celui conçu pour eu-strat J6, appliqué aux dispositifs français. Grille de signaux pondérés
(modèle A, principal, lisible), modèle B (régression logistique par domaine × profil, voir ci-dessus), combinaison publiée seulement si
elle bat A sur le test passé. Le modèle de langue ne fait que commenter des faits calculés.

## Conception

### Unité d'analyse

Le **dispositif** (ex. « i-Nov », « Aide pour projet d'innovation Bpifrance », « CIR », « Fonds Chaleur »,
« FEDER Occitanie axe 1 »), regroupé en **familles** (innovation, industrie/décarbonation, énergie, numérique,
recherche, territoires, export, emploi/formation). Le référentiel des dispositifs est extrait des sources,
puis figé et versionné ; une évolution passe par une file de validation.

### Signaux par dispositif (normalisés 0-1, chacun sourcé)

| Famille | Exemples |
|---|---|
| Historique | budget et lauréats par an, pente 2022-2026, montant moyen |
| Budgétaire | crédits LFI/PLF des programmes qui financent le dispositif, écart PLF/LFI, annulations de crédits |
| Réglementaire | création, prolongation, modification, extinction programmée (dates de fin de régime, ex. RGEC) |
| Programmation | appels ouverts ou annoncés, enveloppes publiées (France 2030, Bpifrance, ADEME, régions) |
| Économique | PIB, investissement des entreprises, climat des affaires, défaillances, taux, prix de l'énergie |
| Européen | priorités et enveloppes UE pertinentes (réutilise eu-strat Q1 quand disponible) |

### Ciblage des clients

Profils = NAF (section, puis division), tranche d'effectif, région, catégorie (PME/ETI/GE), primo ou habitué.
Accessibilité d'un dispositif pour un profil = part du profil parmi les lauréats, faible concentration, part des
primo-bénéficiaires. Les lauréats sont des personnes morales identifiées par SIREN ; aucun nom de personne
physique n'est conservé (entrepreneurs individuels masqués).

### Sorties

- Tableau de bord Streamlit, six pages : Marché, Contexte, Prévisions 2027-2029, Scénarios, Clients à cibler,
  Méthode et sources.
- Note stratégique mensuelle Word/PDF ; exports Excel/CSV.
- Résultats versionnés dans `results/fr/<version>/`.

## Laissé au constructeur

Normalisation, grille de recherche des poids, implémentation de B, mise en page des graphiques (skill dataviz,
palette d'eu-strat), noms internes, découpage en tâches.

## Organisation du travail (demande du commanditaire)

Conception et plan par Opus 5.5 ; développement par des agents Sonnet 5.5, effort moyen ; relecture à chaque
tâche ; jalons validés par le commanditaire (J0 sources, J1 données, J2 prévisions, J3 interface et note).
