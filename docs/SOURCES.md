# Phase 0 : note de faisabilité des sources (jalon J0)

Version 0.1, 3 décembre 2026. Vérifications faites le 3 décembre 2026 par requêtes réelles. Les scripts qui produisent chaque chiffre sont dans `phase0/`.

## Synthèse

La chaîne **appel → projet → bénéficiaire → entreprise** est faisable avec des données ouvertes, avec des taux de jointure élevés (93 à 99 %). Trois points demandent une décision du commanditaire avant d'écrire le pipeline :

1. **FTS ne couvre pas 2026.** Les fichiers FTS sont annuels et publiés à l'automne de l'année suivante (fichiers 2024 et 2025 mis à jour fin septembre 2026). Les financements 2026 n'apparaîtront dans FTS qu'en 2027. Pour 2026, seuls CORDIS et le portail Funding & Tenders (F&T) donnent les montants par participant. Proposition : montants par participant issus de CORDIS / F&T pour tout le périmètre, FTS utilisé pour 2024-2025 en contrôle de cohérence et pour les engagements. Voir `DECISIONS.md`, D1.
2. **Le corpus politique est en partie inaccessible en collecte automatique.** Les pages HTML de commission.europa.eu renvoient 429, EUR-Lex renvoie une page de vérification JavaScript, et les sites du Conseil et du Parlement européen renvoient 403. Les PDF de la Commission et l'API de la salle de presse (discours) fonctionnent. Proposition : liste de documents établie et figée à la main (URL de PDF), plus ajout de l'hôte `publications.europa.eu` (CELLAR, accès officiel aux textes EUR-Lex). Voir D2.
3. **Le champ « entreprise » de FTS n'est pas fiable seul.** 35 % (2024) à 44 % (2025) des bénéficiaires classés « Private Companies » sont marqués « organisation à but non lucratif ». Le type d'activité `PRC` (privé à but lucratif) de CORDIS / F&T est plus précis, et les deux définitions concordent à 95 % une fois les organismes à but non lucratif exclus. Voir D3.

Aucun blocage technique n'empêche de démarrer le jalon J1 après validation.

## 1. Sources examinées

| Source | Accès | Format | Volume utile | Mise à jour | Licence |
|---|---|---|---|---|---|
| CORDIS Horizon Europe | `cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip`, sans clé | ZIP de CSV (`;`), 38 Mo | 24 419 projets, 151 382 lignes participants | Mensuelle (fichier du 10/11/2026) | Réutilisation Commission (décision 2011/833/UE), attribution requise |
| F&T, appels (topics) | API `api.tech.ec.europa.eu/search-api/prod/rest/search`, clé publique `SEDIA`, POST multipart | JSON | voir § 3 | Continue | Réutilisation Commission |
| F&T, projets hors Horizon | même API, clé publique `SEDIA_NONH2020_PROD` | JSON | DIGITAL 902, LIFE2027 1 141, INNOVFUND 338, EDF 308 projets | Continue | Réutilisation Commission |
| FTS | `ec.europa.eu/budget/financial-transparency-system/download/{année}_FTS_dataset_en.xlsx` | XLSX, 15 à 19 Mo/an | 2024 : 106 337 lignes ; 2025 : 82 465 lignes | Annuelle, publiée à N+1 (catalogue : « trimestrielle », non constaté) | CC BY 4.0 / réutilisation Commission |
| Discours (salle de presse) | `ec.europa.eu/commission/presscorner/api/documents?reference=…` | JSON (HTML intégré) | ex. SOTEU 2025 : 44 776 caractères | Continue | Réutilisation Commission |
| Documents Commission (PDF) | `commission.europa.eu/document/download/…` | PDF | ex. Orientations politiques 2024-2029 : 832 Ko | Ponctuelle | Réutilisation Commission |
| Pages HTML commission.europa.eu | bloquées (HTTP 429 persistant) | – | – | – | – |
| EUR-Lex (communications, programmes de travail) | bloqué (HTTP 202 + vérification JavaScript) ; service SOAP sur inscription | – | – | – | – |
| Conseil, Parlement européen | bloqués (HTTP 403) | – | – | – | – |

L'ancienne page de téléchargement FTS (`download.html`) renvoie « page non trouvée » ; les fichiers restent accessibles par leur URL directe, référencée dans data.europa.eu (jeu `fts`). C'est un point de fragilité à surveiller par l'alerte « changement de format source ».

Hôtes ajoutés à l'environnement cloud pour cette phase : cordis.europa.eu, ec.europa.eu, api.tech.ec.europa.eu, data.europa.eu, commission.europa.eu, eur-lex.europa.eu, op.europa.eu, www.consilium.europa.eu, www.europarl.europa.eu.

## 2. Clés de jointure

```
Appel (topic)  --identifier / callIdentifier-->  Projet  --projectID-->  Participant (PIC, TVA)  -->  Entreprise
                                                   ^
FTS  --Project ID (2025) ou n° en tête de « Subject of grant » (2024)--+--(projet, TVA) ou (projet, nom normalisé)--> Participant
```

| Jointure | Clé | Couverture mesurée |
|---|---|---|
| Projet Horizon → appel | `project.topics`, `masterCall`, `subCall` (CORDIS) | 100 % renseigné |
| Projet hors Horizon → appel | `callIdentifier`, `topicAbbreviation` (F&T projets) | renseigné sur les 4 projets testés ; à mesurer sur l'ensemble en J2 |
| FTS → projet | `Project ID` (vide en 2024, rempli en 2025) ou numéro en tête de « Subject of grant » | subventions (« Action Grant ») : 97,7 à 100 % selon programme et année |
| FTS → projet CORDIS (Horizon) | numéro de projet | 99,9 % des projets FTS existent dans CORDIS |
| FTS → participant CORDIS | (projet, TVA) puis (projet, nom normalisé) | tous bénéficiaires : 92,7 % (2024), 98,4 % (2025) ; entreprises : 97,8 % et 99,1 % |
| Participant → entreprise | PIC (`organisationID` CORDIS, `pic` F&T) | PIC présent à 100 % ; 1 seul nom par PIC dans CORDIS |

FTS ne contient pas le PIC : le passage par CORDIS / F&T est nécessaire pour identifier l'entreprise de façon stable.

Les lignes FTS sans numéro de projet sont surtout des marchés publics (maintenance informatique, études, conseil). Elles sortent du périmètre « financements d'entreprises par appel » et seront comptées comme exclues, avec leur motif.

## 3. Volumétrie des appels (topics F&T, types 1 et 8)

| Programme | Total | Ouverts 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| Horizon Europe | 6 425 | 1 211 | 556 | 847 | 650 |
| Digital Europe | 560 | 67 | 76 | 157 | 131 |
| LIFE | 305 | 62 | 35 | 29 | 33 |
| Innovation Fund | 43 | 8 | 8 | 11 | 0 |
| EDF (dont EDIP) | 320 | 71 | 35 | 31 | 43 |

Ordre de grandeur pour Q1 : environ 2 500 appels ouverts en 2024-2026, environ 4 000 si l'on ajoute 2023 (nécessaire pour les financements 2024-2026, voir § 5). Chaque topic contient titre, description, résultats attendus (« Expected Outcome »), budget, dates, code d'appel, mots-clés et étiquettes.

EDIP : les appels existent (12 topics, ouverture 2026) sous le code programme de l'EDF avec le préfixe `EDF-EDIP-`. EDIRPA (préfixe `EDF-EDIRPA-`) apparaît aussi ; son inclusion est à trancher (H-07).

## 4. Filtre « entreprise »

| Source | Champ | Constat |
|---|---|---|
| CORDIS | `activityType` (PRC, HES, REC, PUB, OTH), `SME` (vrai/faux) | 44 146 lignes PRC, 20 964 PIC distincts ; SME manquant pour 122 lignes sur 151 382 |
| F&T projets | `participants[].type` (PRC…), `sme` | mêmes codes que CORDIS |
| FTS | `Beneficiary type`, `Not-for-profit organisation (NFPO)` | « Private Companies » inclut 35 à 44 % de non lucratifs (ex. Caritas, EIT Food) |

Concordance sur les bénéficiaires Horizon Europe FTS 2025 appariés à CORDIS : parmi les « Private Companies » non lucratives = Non, 4 346 sont PRC dans CORDIS, 229 ont un autre type (HES, OTH, PUB, REC). Parmi les autres bénéficiaires FTS, 108 sont PRC dans CORDIS.

## 5. Qualité des données

- **CORDIS, guillemets non échappés.** Le fichier `project.csv` contient des guillemets non échappés dans les résumés : une lecture CSV standard perd environ 200 projets. Lecture correcte par découpage sur `";"` (tous les champs sont entre guillemets) : 24 419 projets, 0 rejet (`phase0/cordis_profile.py`).
- **CORDIS, champs manquants.** Mots-clés absents pour 9,2 % des projets ; `ecContribution` absent pour 17 % des lignes PRC.
- **CORDIS, pays hors UE.** Les participants incluent des pays associés et tiers (Royaume-Uni : 1 855 lignes PRC). Le périmètre « toute l'UE » impose un filtre UE-27 (H-04).
- **FTS, montants estimés.** En 2024, 6 162 lignes du périmètre portent le montant total de l'engagement sur un seul bénéficiaire (souvent le coordinateur), et 5 803 n'ont pas de répartition. En 2025, la répartition vient du système de gestion des subventions pour 29 458 lignes sur 33 327.
- **FTS, année d'engagement.** L'année FTS est celle de l'engagement budgétaire, pas celle de la signature : un projet engagé par tranches peut apparaître sur plusieurs années. Additionner les années sans dédoublonnage par projet double-compte.
- **FTS, libellés de programme.** « European Development Fund (EDF) » (aide au développement) se confond avec le sigle du Fonds européen de la défense. Le filtrage se fera sur les libellés exacts (`5.0.211`, `5.0.212`, `5.0.24`…), pas sur le sigle.
- **FTS, doublons.** 161 doublons (référence budgétaire, nom) en 2024, 3 en 2025.
- **Noms d'entreprises.** Le PIC rend la normalisation des noms inutile côté CORDIS / F&T. Le regroupement par groupe ou maison mère n'est pas possible avec les sources autorisées (pas de base d'entreprises) : l'unité d'analyse sera l'entité juridique (PIC). TVA disponible à 95,6 % pour les PRC.
- **Devises.** Montants en euros dans les trois sources ; pas de conversion nécessaire.

## 6. Décalage temporel

Sur les 13 717 projets Horizon Europe signés en 2024-2026, 3 293 (24 %) viennent d'appels de 2022-2023, donc antérieurs à la période politique étudiée. Répartition par année de l'appel : 2022 : 14, 2023 : 3 279, 2024 : 4 756, 2025 : 4 900, 2026 : 768.

Conséquences :
- Pour Q1, il faut analyser les appels de 2023 aussi, au moins comme groupe témoin (appels préparés avant les orientations de juillet 2024).
- Pour Q2, chaque financement portera la date de l'appel d'origine, et les agrégats seront présentés par fenêtre (appel antérieur ou postérieur à la priorité).
- Les programmes de travail Horizon Europe 2025 et 2026-2027 sont les premiers à pouvoir refléter la Commission 2024-2029.

## 7. Atout pour les contrôles automatiques

La Commission étiquette déjà une partie des projets et des appels : `policyPriorities.csv` dans CORDIS (IA, biodiversité, air pur, climat, agenda numérique), `crossCuttingPriorities`, `destination` et `mission` dans F&T. Ces étiquettes ne remplacent pas la taxonomie extraite des textes, mais elles fournissent un signal indépendant pour vérifier la cohérence des verdicts (ex. un appel étiqueté « climat » par la Commission doit être rattaché à une priorité climat de la taxonomie). C'est le seul contrôle externe disponible en l'absence d'échantillon annoté (voir cahier des charges § 5).

## 8. Points de blocage et décisions demandées

| # | Point | Gravité | Décision demandée |
|---|---|---|---|
| B1 | FTS sans données 2026 avant fin 2027 | Haute | D1 : source des montants |
| B2 | EUR-Lex, Conseil, Parlement, pages HTML de la Commission inaccessibles en automatique | Moyenne | D2 : mode de constitution du corpus politique |
| B3 | Définition d'« entreprise » | Moyenne | D3 : définition retenue |
| B4 | Hébergement : le conteneur cloud actuel est éphémère et ne peut pas porter les mises à jour périodiques | Haute pour J5 | D4 : hébergement |
| B5 | Clé d'API LLM et embeddings | Bloquant pour J1 | D5 : modèles et budget |
