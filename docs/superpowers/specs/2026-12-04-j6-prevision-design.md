# J6 : prévision des priorités, des aides et des entreprises à cibler (note de conception)

## Intention

Un cabinet de conseil en aides et subventions utilise l'outil pour décider où porter son effort. Il accompagne des entreprises de toute l'UE. Le module de prévision répond à trois questions :

1. **Priorités.** Quelles priorités de la Commission vont gagner ou perdre du poids ?
2. **Aides futures.** Quels appels et quels budgets sont probables, par priorité et par programme ?
3. **Entreprises à cibler.** Pour les priorités en hausse, quels profils d'entreprises ont les meilleures chances, et où se trouvent les opportunités les plus accessibles ?

Le résultat attendu est une stratégie lisible pour le cabinet : où aller, avec quels clients, et à quel horizon. Chaque prévision indique ses signaux, ses sources et sa fiabilité mesurée.

## Choix du commanditaire (4/12/2026)

| Sujet | Choix |
|---|---|
| Clients du cabinet | Entreprises de toute l'UE : analyse européenne, comparaison entre pays, ciblage par profil d'entreprise |
| Horizons | Deux volets : court terme (appels 2026-2027) et moyen terme (budget 2028-2034), avec une fiabilité affichée pour chacun |
| Approche | A, B et commentaire. A (grille de signaux) est le modèle principal. B (modèle appris) est entraîné et testé de la même façon et affiché à côté. Le commentaire stratégique ne cite que des faits calculés. |
| Historique | Étendu à 2021-2023, pour que tous les signaux et le modèle B soient testables. Collecte des appels 2021-2022 des cinq programmes et des textes de la Commission 2021-2023 (État de l'Union 2021-2023, programmes de travail de la Commission 2022-2023, grandes communications). Classement avec la taxonomie figée v1, sans création de priorité. |

## Objectifs, non-objectifs, anti-objectifs

**Objectifs**

- Une prévision par priorité et par horizon. Elle comprend :
  - une tendance (forte hausse, hausse, stable, baisse) ;
  - un budget probable en fourchette ;
  - un niveau de confiance ;
  - les signaux qui l'expliquent.
- Une mesure honnête de la fiabilité : on prévoit 2025-2026 avec la seule information disponible au 31/12/2023, puis on compare avec ce qui s'est passé.
- **Horizon court terme.** Les appels 2027-2028. L'année 2026 est déjà observée au 4/12/2026.
- Un ciblage des entreprises par profil (taille, PME, pays, expérience), avec une matrice des opportunités qui croise croissance prévue et accessibilité.
- Le tout est recalculé à chaque mise à jour mensuelle (J5).

**Non-objectifs**

- Prévoir le succès d'une entreprise nommée.
- Évaluer un projet particulier.
- Prédire un appel précis au-delà de ce que publient les programmes de travail.

**Anti-objectifs.** Le module est un échec, même s'il tourne, s'il :

- affiche des chiffres plus précis que ce que l'historique permet ;
- présente une corrélation comme une cause ;
- produit une recommandation sans signal traçable ;
- cible ou profile des personnes physiques.

## Contraintes

Toutes les règles du projet s'appliquent :

- chaque chiffre est traçable (citation, URL, date, identifiant) ;
- aucune donnée sur les personnes physiques ;
- licences et limites de débit respectées, aucun contournement d'un accès refusé ;
- hypothèses notées dans `docs/HYPOTHESES.md` ;
- validation explicite du jalon.

S'y ajoutent des contraintes propres au module :

- **Historique court.** Il couvre 117 priorités, des appels de 2023 à 2026 et des déclarations de 2023 à 2026. Les fourchettes doivent refléter cette incertitude. Une prévision dont la fiabilité n'a pas été mesurée est marquée « non testée ».
- **Pas de fuite d'information dans le test passé.** Le test n'utilise aucune donnée datée après le 31/12/2023 : textes, programmes de travail, indicateurs, appels.
- **Libellés.** Le rapport et la page doivent dire : « prévision indicative ; la fiabilité mesurée sur 2025-2026 est de … ; un score n'établit pas de lien de cause à effet ; fiabilité non contrôlée par des experts humains ».

## Extension de l'historique (2021-2023)

- **Appels.** Les topics ouverts en 2021-2022 sont collectés sur le portail F&T (`collect_calls(since="2021-01-01")`), puis classés avec la méthode Q1 et la taxonomie v1. Les résultats vont dans `results/q1/historique`. Les résultats Q1 validés ne sont pas touchés.
- **Textes.** Les textes 2021-2023 sont sélectionnés de la même façon que le corpus (`corpus candidates`, liste figée à valider). Ils sont segmentés, puis leurs engagements sont extraits et rattachés aux priorités v1 existantes. Un engagement sans priorité correspondante est noté « hors taxonomie » et ne crée rien. Les sorties vont dans `results/taxonomy/v1/historique/`, et `taxonomy.json` reste intact.
- **Biais connu, à écrire dans la note.** La taxonomie a été définie à partir des textes 2024-2026. Le test sur le passé l'utilise donc avec une connaissance postérieure à la date de coupure. Il mesure la capacité à prévoir l'intensité des priorités, pas leur apparition.
- **Coût.** L'estimation est faite avant le lancement (`python -m eustrat estimate`). Les exécutions longues reprennent depuis le cache si elles sont interrompues.

## Approches considérées

- **A. Grille de signaux pondérés, testée sur le passé.** Retenue comme modèle principal. Elle est transparente et chaque contribution se lit.
- **B. Modèle appris** (régression régularisée, avec un panel priorité × année). Retenu au choix du commanditaire comme second modèle. Il est entraîné et évalué exactement comme A. Avec si peu de données, il risque d'apprendre du bruit : il ne remplace A, ou ne s'y combine, que s'il fait mieux sur le test passé.
- **C. Scénarios rédigés par le modèle de langue.** Il est réduit à une couche de commentaire contrainte, comme le rapport (H-25) : le modèle ne cite que des faits `{F:id}`. Un récit libre serait invérifiable.

## Conception

### 1. Signaux par priorité

L'unité est la priorité de la taxonomie figée (v1). Chaque signal est normalisé de 0 à 1 et rattaché à sa source.

| Famille | Signal | Source |
|---|---|---|
| Politique | Nombre d'engagements et de documents par semestre, tendance récente (pente sur 4 semestres), poids du type de texte (programme de travail de la Commission, État de l'Union, orientations > communication > discours) | `results/taxonomy/v1/commitments_assigned.parquet`, champs `date` et `doc_type` |
| Historique des aides | Appels « déclinés » et budget pondéré par année, croissance, écart entre annonce et financement (forte annonce, peu d'appels) | Résultats Q1 (version publiée) |
| Programmation, court terme | Rattachement aux priorités des topics des programmes de travail 2026-2027 (Horizon Europe, Europe numérique, LIFE, Fonds européen de la défense, Fonds pour l'innovation), avec la méthode Q1 et ses citations | Programmes de travail publiés sur le portail F&T |
| Programmation, moyen terme | Présence et poids de la priorité dans la proposition de cadre financier 2028-2034 (règlements proposés, dont le Fonds européen pour la compétitivité). Classement par la méthode Q1, plus les enveloppes par instrument lorsqu'elles sont chiffrées dans le texte. | Textes de la proposition (EUR-Lex et site de la Commission) |
| Économique | Croissance du PIB, production industrielle, prix de l'énergie, dépense intérieure de R&D (UE-27, séries annuelles) | API Eurostat |
| Social | Taux de chômage, chômage des jeunes, emploi dans l'industrie | API Eurostat |
| Géopolitique | Dépenses publiques de défense (COFOG GF02), dépendance énergétique aux importations, part des importations de matières premières critiques. Ce sont des indicateurs mesurés : aucun codage subjectif d'événements. | API Eurostat |

Les indicateurs de contexte sont des séries européennes. Ils sont reliés aux domaines de la taxonomie par une table de correspondance versionnée (`config/forecast_indicators.yaml`, à valider avec le jalon). Exemples : défense vers « Sécurité, défense et justice », prix de l'énergie vers « Énergie » et « Climat ». Un indicateur ne module que les priorités de ses domaines.

### 2. Modèle A, la grille

- **Score par priorité et par horizon** : la somme pondérée des familles.
  - Le court terme donne un poids fort à la programmation 2026-2027.
  - Le moyen terme donne un poids fort à la proposition 2028-2034, aux annonces et au contexte.
- **Réglage des poids.** Les poids de départ sont fixés à la main, documentés, puis réglés par une recherche simple sur le test passé, avec une contrainte de monotonie. Les poids finaux sont publiés.
- **Tendance.** Elle vient des quantiles du score.
- **Budget probable.** C'est le budget récent de la priorité multiplié par un facteur de tendance. La fourchette vient des erreurs observées sur le test passé (quantiles 10 % et 90 % des erreurs relatives).
- **Confiance.** Elle est haute si la programmation confirme la tendance, moyenne si les signaux convergent sans programmation, basse s'ils divergent.

### 3. Modèle B, appris

- **Données d'entraînement.** Un panel priorité × année (2023-2026), avec des variables retardées : signaux de l'année n-1 et cible de l'année n.
- **Modèle.** Une régression ridge ou un petit modèle de boosting aux hyperparamètres fixés. Validation croisée en laissant un domaine de côté à chaque fois.
- **Évaluation.** Mêmes métriques et même test passé que A.
- **Affichage.** Côte à côte avec A, avec l'importance des variables.
- **Combinaison.** Une moyenne A+B n'est publiée que si elle bat A sur le test passé (corrélation de rang et précision des 20 premières), sinon B reste « modèle de contrôle ».

### 4. Test passé (fiabilité mesurée)

- **Information.** Uniquement ce qui est daté au plus tard le 31/12/2023 : engagements datés (textes 2021-2023), appels ouverts de 2021 à 2023, programmes de travail adoptés avant 2024, indicateurs jusqu'en 2023.
- **Cible.** Pour chaque priorité, le budget pondéré et le nombre d'appels « déclinés » en 2025-2026, et leur évolution par rapport à la moyenne 2021-2023.
- **Réglage et mesure séparés.** Les poids de A et les hyperparamètres de B sont réglés sur la cible 2025. La fiabilité publiée est mesurée sur la cible 2026, qui n'a servi à aucun réglage.
- **Modèle B.** Il est entraîné sur le panel 2021-2023 (signaux n-1, cible n), puis évalué sur la même cible 2026.
- **Périmètre.** Les 117 priorités. Une priorité sans aucun signal avant 2024 est conservée, et le test mesure si elle est correctement prévue « faible ».
- **Métriques.**
  - corrélation de rang de Spearman ;
  - précision des 20 priorités les plus en hausse ;
  - exactitude de la tendance par classe ;
  - couverture des fourchettes.
- **Publication.** Les résultats vont dans `backtest.json` et sont cités dans la note et sur la page.
- **Limite.** Le moyen terme ne peut pas être testé (aucun budget pluriannuel passé dans les données). Il est affiché « non testé ».

### 5. Entreprises à cibler

Une entreprise est « habituée » si elle a participé à un projet signé avant 2024 (Horizon Europe 2021-2023 et autres programmes, données déjà collectées par CORDIS et F&T). Sinon, elle est « nouvel entrant ».

Pour chaque priorité, on calcule, à partir de Q2 (entreprises UE-27 de la version publiée, noms des personnes masqués) :

- les parts de contribution et de projets par segment :
  - PME ou non PME ;
  - groupe de pays (UE-15 ou UE-13, puis chaque pays) ;
  - nouvel entrant ou habitué (un seul projet ou plusieurs dans la période) ;
- la concentration (part des 10 premières entreprises) ;
- la part de projets « concordants ».

L'**accessibilité** d'une priorité pour un segment est un indice publié. Il combine :

- la part du segment ;
- la faible concentration ;
- la part de nouveaux entrants.

La **matrice des opportunités** place chaque priorité selon la croissance prévue (A, ou la combinaison si elle est retenue) et l'accessibilité pour le segment choisi. On en tire, par segment, une liste de priorités recommandées, avec leurs programmes et leurs appels 2026-2027 programmés.

### 6. Sorties

- `results/forecast/<version>/`, où la version est celle des résultats publiés (v1 ou AAAA-MM) :
  - `signals.parquet` ;
  - `forecast_a.parquet` ;
  - `forecast_b.parquet` ;
  - `forecast.parquet` (retenue) ;
  - `segments.parquet` ;
  - `opportunities.parquet` ;
  - `backtest.json` ;
  - `meta.json`.
- **Page « Prévisions et stratégie »** du tableau de bord :
  - un sélecteur d'horizon et un sélecteur de segment client ;
  - le classement des priorités (tendance, fourchette, confiance, signaux dépliables avec leurs citations) ;
  - A et B côte à côte ;
  - la matrice des opportunités ;
  - un encart « fiabilité mesurée ».
- **Note stratégique** Word et PDF : une recommandation par segment et par horizon. Le commentaire est rédigé par Opus et ne cite que des faits `{F:id}`, comme le rapport (H-25).
- **Excel** : de nouvelles feuilles `prev:*`.
- **Mise à jour mensuelle** : l'étape « prévision » est ajoutée après les synthèses Q2, et l'étape « note stratégique » après le rapport.

## Décisions laissées au constructeur

Le constructeur décide :

- la forme exacte de la normalisation ;
- la grille de recherche des poids ;
- l'implémentation de B (scikit-learn) ;
- la présentation des graphiques, avec le skill dataviz et la palette existante ;
- les noms internes.

## Mes choix, à vérifier

- **Textes 2028-2034.** La communication COM(2025) 570 et les règlements proposés qu'elle annonce (Fonds européen pour la compétitivité, Horizon Europe 2028-2034, plans de partenariat nationaux et régionaux, Europe dans le monde) sont collectés sur EUR-Lex. Les enveloppes ne sont reprises que si elles sont écrites dans le texte, l'annexe ou la fiche financière ; sinon, elles sont notées « non chiffrées ».
- **Mise à jour mensuelle.** Les indicateurs Eurostat (licence CC BY 4.0) sont recollectés chaque mois. Les textes et topics déjà classés viennent du cache : seuls les nouveaux coûtent un appel au modèle.

- **Indicateurs géopolitiques.** Ce sont des indicateurs mesurés seulement (défense, dépendances), sans codage d'événements.
- **Fenêtre de test.** On prévoit 2025-2026 avec l'information disponible fin 2023. 2024 est exclu de la cible, car déjà programmé en 2023.
- **Segments.** PME ou non, groupe de pays puis pays, nouvel entrant ou habitué. Le secteur n'est pas disponible dans CORDIS : pas de segment sectoriel, sauf à le déduire des priorités elles-mêmes.
- **Combinaison A+B.** Elle n'est retenue que si elle bat A sur le test passé.
