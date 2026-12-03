# Cahier des charges : outil de corrélation Stratégie UE / Appels à projets / Entreprises financées

Version 0.1, 3 décembre 2026. Destinataire : Claude Code.
Statut : issu d'une phase de cadrage avec le commanditaire. Chaque point marqué **[À VALIDER]** est une hypothèse non tranchée.

## Règles de travail pour Claude Code

1. Ne prends aucune décision structurante (choix de stack, schéma de données, seuils, périmètre) sans validation explicite du commanditaire. Soumets des options avec leurs compromis.
2. Ne formule aucune hypothèse silencieuse. Toute hypothèse est listée dans `docs/HYPOTHESES.md` avec son statut.
3. Chaque verdict produit par l'outil doit être traçable jusqu'aux passages sources (citation, URL, date, identifiant).
4. Ne reproduis pas de textes protégés au-delà de courts extraits de citation. Stocke les sources par référence (URL, hash) et les extraits nécessaires aux preuves.
5. Commence par la phase 0 (vérification des sources de données) avant d'écrire du code de pipeline.

## 1. Contexte et objectif

Le commanditaire veut savoir, avec précision, si ce que la Commission européenne déclare comme stratégie est réellement décliné en appels à projets (AAP), puis si les entreprises financées relèvent de cette stratégie.

Deux questions centrales :

- **Q1 : stratégie vers appels.** Chaque priorité déclarée se retrouve-t-elle dans les appels publiés, et avec quelle intensité ? Quels appels ne relèvent d'aucune priorité déclarée ?
- **Q2 : stratégie vers entreprises financées.** Les entreprises bénéficiaires de financements s'inscrivent-elles dans les priorités déclarées ?

Usage : veille et aide à la décision, par un seul utilisateur. Pas de publication prévue à ce stade.

## 2. Périmètre (validé)

| Dimension | Décision |
|---|---|
| Stratégie | Ensemble des priorités de la Commission européenne |
| Période | 2024-2026 |
| Corpus politique | Orientations politiques et lettres de mission, discours (dont État de l'Union), programmes de travail annuels et communications officielles. Aucun document fourni par le commanditaire. |
| Appels (AAP) | Horizon Europe, Digital Europe, LIFE, Innovation Fund, EDF / EDIP |
| Base de financement | Financial Transparency System (FTS) |
| Sources externes admises | Descriptions CORDIS et portail Funding & Tenders |
| Bénéficiaires | Toute l'UE, entreprises uniquement |
| Généralité | L'outil reste général : aucun thème imposé. La taxonomie des priorités est extraite des textes. |
| Langues | **[À VALIDER]** Sources en anglais d'abord, langue de l'interface et des rapports en français. |

Fonds partagés (FEDER, FSE+) : hors périmètre.
Bases d'entreprises payantes et sites web des entreprises : hors périmètre (non autorisés).

## 3. Chaîne logique

```
Textes politiques  ->  Priorités  ->  Appels (AAP)  ->  Projets financés (FTS/CORDIS)  ->  Entreprises
      (Q1: priorité-appel)                      (héritage via l'appel)
                                  (Q2: priorité-entreprise: via l'appel d'origine ET via l'activité de l'entreprise)
```

Le lien stratégie-entreprise s'appuie sur deux signaux, calculés séparément puis comparés :
1. **Signal « appel d'origine »** : le rattachement stratégique de l'appel sous lequel le financement a été obtenu.
2. **Signal « activité de l'entreprise »** : ce que l'entreprise fait, d'après les descriptions CORDIS / portail Funding & Tenders uniquement.

Le désaccord entre les deux signaux est une information à exposer (financement détourné de la priorité de l'appel, ou entreprise hors cible).

## 4. Phase 0 : vérification des sources (avant tout code)

Claude Code vérifie et documente dans `docs/SOURCES.md` :

- Accès, format, volumétrie, fréquence de mise à jour et licence pour : FTS, CORDIS (open data), portail Funding & Tenders (appels, y compris API de recherche si disponible), sources du corpus politique (site de la Commission, Conseil, Parlement européen).
- Clés de jointure disponibles entre appel, projet, bénéficiaire et entreprise (identifiant de projet, code d'appel, PIC, etc.).
- Disponibilité d'un filtre « entreprise » (type d'entité, statut PME, type d'activité) dans FTS et CORDIS.
- Qualité des données : champs manquants, doublons, noms d'entreprises non normalisés, devises.
- Décalage temporel entre annonce de la priorité, publication de l'appel et attribution du financement (fenêtre 2024-2026 : une partie des financements 2024-2026 relève d'appels antérieurs à 2024).

Livrable de phase 0 : note de faisabilité avec points de blocage. Aucun développement de pipeline avant validation du commanditaire.

## 5. Méthode de matching (hybride, validée)

Étapes proposées **[À VALIDER]** dans le détail :

1. **Extraction des priorités.** Segmentation des textes politiques en unités (objectif, mesure, engagement). Regroupement en une taxonomie de priorités hiérarchique, extraite automatiquement puis figée et versionnée. Chaque priorité garde ses passages sources.
2. **Représentation.** Embeddings multilingues des priorités, des appels (titre, description, résultats attendus) et des projets.
3. **Présélection.** Pour chaque appel, recherche des k priorités les plus proches. Pour limiter les coûts, seuls les couples présélectionnés passent à l'étape suivante.
4. **Classification par LLM.** Pour chaque couple présélectionné : verdict, score, justification courte et citation des passages des deux côtés. Sortie structurée (JSON validé par schéma).
5. **Propagation vers les entreprises.** Signal « appel d'origine » hérité du rattachement de l'appel. Signal « activité » calculé sur les descriptions CORDIS / Funding & Tenders. Agrégation par entreprise (plusieurs projets possibles).
6. **Indicateur de confiance.** Chaque lien porte un indice de confiance (accord entre embeddings et LLM, stabilité sur répétitions, qualité des données d'entrée).

### Verdicts (validés : catégories et score continu)

Chaque lien porte :
- un **score continu** entre 0 et 1 ;
- une **catégorie** : `décliné`, `partiellement décliné`, `non décliné`, `orphelin` (appel ou entreprise sans priorité associée) ; les **seuils** entre catégories sont **[À VALIDER]**.

Agrégats par priorité : taux de couverture, nombre d'appels, budget des appels, montants financés (pondération par montants et par comptage de projets, les deux présentées **[À VALIDER]**).

### Validation et fiabilité

- Validation entièrement automatique, avec indicateur de confiance affiché (choix du commanditaire).
- Le commanditaire a refusé l'échantillon de contrôle manuel. **Risque** : la fiabilité réelle de l'outil ne sera pas mesurée. Claude Code prévoit un mécanisme optionnel, désactivé par défaut, pour annoter des liens plus tard, et des contrôles automatiques de cohérence (tests de stabilité sur répétitions, tests sur cas évidents construits par l'outil, comparaison entre signaux). Rappeler ce risque dans les rapports.
- Un score élevé n'établit pas une causalité : le rapport doit le dire explicitement.

## 6. Sorties (toutes validées)

1. **Tableau de bord interactif** : vues par priorité, appel, entreprise, pays, année ; filtres ; accès aux preuves (citations et liens source).
2. **Rapport de synthèse écrit** : conclusions sur Q1 et Q2, écarts discours/réalité, méthode, limites. Généré à partir des résultats, avec chiffres traçables.
3. **Exports Excel/CSV** : liens appariés avec scores, catégories, confiance, citations, identifiants.
4. **Interrogation en langage naturel** : questions posées sur la base des résultats, réponses chiffrées et sourcées, sans données inventées.

Format technique des sorties **[À VALIDER]**.

## 7. Automatisation

- Mises à jour **périodiques automatiques incluses dans le prototype** (choix du commanditaire).
- Fréquence **[À VALIDER]** (proposition : mensuelle, avec collecte incrémentale des nouveaux appels et financements).
- Comportement attendu : collecte incrémentale, recalcul des seuls éléments modifiés, versionnage des jeux de données et des résultats, journal d'exécution, alerte en cas d'échec ou de changement de format source.
- Les nouvelles priorités ne modifient pas silencieusement la taxonomie : toute évolution de taxonomie est mise en file pour validation.

## 8. Exigences techniques et contraintes

| Sujet | Exigence |
|---|---|
| Utilisateur | Un seul (pas de gestion de comptes) |
| IA | Modèles hébergés externes autorisés, sans restriction (données publiques) |
| Hébergement | **[À VALIDER]** : l'emplacement d'exécution (cloud ou machine locale) n'a pas été tranché |
| Langage et stack | **[À VALIDER]** : proposer 2 options argumentées |
| Reproductibilité | Versions des données sources, prompts, modèles et paramètres enregistrées pour chaque exécution |
| Coût | Budget de calcul **[À VALIDER]** ; compteur de coûts d'API et plafond configurable |
| Données personnelles | Données d'entreprises uniquement ; ne pas collecter de données sur des personnes physiques |
| Conformité des sources | Respect des licences et conditions d'usage ; limitation de débit des requêtes |

## 9. Délai et phasage

- Le commanditaire demande un **prototype rapide (quelques jours)** couvrant **tout le périmètre dès le prototype** et incluant les mises à jour automatiques.
- Le phasage « pilote thématique » a été écarté, l'outil devant rester général.
- **Tension signalée** : périmètre complet, mises à jour automatiques et délai court pèsent sur le coût et le calendrier. Parade proposée **[À VALIDER]** : travail par jalons internes (phase 0, puis Q1, puis Q2, puis sorties, puis automatisation), avec présélection par embeddings pour limiter les appels au LLM, et premier jalon de démonstration sur un sous-ensemble technique de données **uniquement pour tester la chaîne**, sans réduire le périmètre final.

Jalons proposés :
1. J0 : note de faisabilité des sources (phase 0).
2. J1 : corpus politique et taxonomie de priorités.
3. J2 : matching stratégie-appels (Q1) avec premiers résultats.
4. J3 : matching stratégie-entreprises (Q2).
5. J4 : tableau de bord, exports, rapport, interrogation en langage naturel.
6. J5 : automatisation des mises à jour et journalisation.

Le commanditaire valide chaque jalon avant le suivant.

## 10. Critères d'acceptation

- Pour chaque lien affiché : score, catégorie, confiance, citations des deux côtés et identifiants sources.
- Aucun chiffre du rapport ou des réponses en langage naturel sans trace vers les données.
- Exécution reproductible : relancer sur les mêmes versions de données donne les mêmes agrégats (écart toléré à définir **[À VALIDER]** pour la part LLM).
- Couverture déclarée : part des appels, projets et entreprises effectivement analysés, et part exclue avec raisons.
- Mise à jour automatique testée de bout en bout, avec alerte en cas d'échec.

## 11. Risques

| Risque | Mitigation proposée |
|---|---|
| Fiabilité non mesurée (pas de contrôle humain) | Contrôles automatiques de cohérence, indicateur de confiance, rappel dans les rapports, mécanisme d'annotation optionnel |
| Décalage entre annonce, appel et financement | Analyse par fenêtre glissante, mention explicite dans les rapports |
| Données FTS/CORDIS lacunaires ou non jointes | Phase 0, taux de couverture affiché |
| Entreprises mal identifiées (noms, groupes, filiales) | Normalisation sur identifiants (PIC, etc.), règles de rapprochement documentées |
| Vocabulaire politique éloigné du jargon des appels | Représentation sémantique, justification par citations |
| Coût d'API sur périmètre complet | Présélection par embeddings, mise en cache, plafond de coût |
| Biais de la taxonomie extraite automatiquement | Taxonomie figée, versionnée et validée par le commanditaire |
| Phase de mise à jour automatique trop lourde pour le délai | Jalon J5 isolé, reportable si le délai l'exige, avec accord du commanditaire |

## 12. Questions encore ouvertes

1. Langue des sources et des rapports.
2. Hébergement (cloud ou local) et stack technique.
3. Seuils des catégories de verdict et pondération par montants.
4. Fréquence des mises à jour.
5. Budget de calcul.
6. Format du tableau de bord (page web, application, autre).
7. Tolérance de variabilité entre exécutions.
