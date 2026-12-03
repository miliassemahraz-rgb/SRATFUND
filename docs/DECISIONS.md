# Décisions

**Validées le 3 décembre 2026** par le commanditaire : D1 option A, D2 option A, D3 recommandation, D4 option A,
D5 option 1, D6 plafond de 100 €, D7 propositions. Les sections ci-dessous gardent les options examinées.

## D1. Source des montants financés (bloquant)

| Option | Avantages | Inconvénients |
|---|---|---|
| **A. CORDIS / F&T pour les montants, FTS en contrôle (recommandée)** | Couvre 2024, 2025 et 2026 ; montant par participant issu de la convention de subvention ; PIC disponible | S'écarte de « base de financement : FTS » du cahier des charges |
| B. FTS seul | Conforme à la lettre du cahier des charges | Pas de 2026 avant fin 2027 ; montants parfois estimés ou portés par le seul coordinateur ; pas de PIC |
| C. FTS pour 2024-2025, CORDIS / F&T pour 2026 | Reste proche du cahier des charges | Deux définitions de montant dans une même série : ruptures difficiles à expliquer |

## D2. Constitution du corpus politique

| Option | Avantages | Inconvénients |
|---|---|---|
| **A. Liste figée d'URL de PDF + API salle de presse + CELLAR (ajouter l'hôte `publications.europa.eu`) (recommandée)** | Accès officiels et stables ; textes complets ; reproductible (empreintes) | La liste initiale est à valider ; les nouvelles communications passent par la file de validation |
| B. Liste figée + PDF seulement | Aucun hôte supplémentaire | Communications et programmes de travail à retrouver un par un en PDF |
| C. Inscription au service web EUR-Lex (SOAP) | Recherche complète | Compte à créer, conditions propres, plus lent à mettre en place |

Liste initiale proposée (à valider) : orientations politiques 2024-2029 ; 26 lettres de mission ; discours sur l'état de l'Union 2025 et 2026 ; programmes de travail de la Commission 2024, 2025, 2026 ; Boussole pour la compétitivité ; Pacte pour une industrie propre ; autres communications stratégiques de 2024-2026 à arrêter ensemble.

## D3. Définition d'« entreprise »

**Recommandée** : type d'activité `PRC` (CORDIS / F&T), PIC comme identifiant, statut PME conservé comme attribut. Alternative : définition FTS (« Private Companies » et non lucratif = Non), qui ne couvre pas 2026 (D1).

## D4. Hébergement

Le conteneur cloud de cette session est éphémère : il ne peut pas exécuter de mises à jour mensuelles ni servir le tableau de bord durablement.

| Option | Avantages | Inconvénients |
|---|---|---|
| **A. Dépôt GitHub + tâche planifiée GitHub Actions mensuelle ; tableau de bord lancé en local (recommandée)** | Journal d'exécution et alertes intégrés ; versionnage du code et des résultats ; rien à administrer | Volume de données limité (stockage en Parquet compressé, quelques centaines de Mo) ; clé d'API à stocker en secret GitHub |
| B. Machine locale du commanditaire + tâche cron | Simple ; données sur place | Dépend de la machine allumée ; alertes à construire |
| C. Petit serveur cloud (VM) | Tableau de bord accessible partout | Coût et administration |

## D5. Stack technique (2 options demandées par le cahier des charges)

| | **Option 1 (recommandée) : Python, DuckDB, Streamlit** | Option 2 : Python, PostgreSQL + pgvector, FastAPI, interface React |
|---|---|---|
| Pipeline | Python, fichiers Parquet versionnés, DuckDB pour les requêtes | Python, base PostgreSQL |
| Embeddings | modèle multilingue local (ex. BGE-M3) : gratuit et reproductible | idem, stockés dans pgvector |
| LLM | API Claude, sortie JSON validée par schéma, cache local des réponses | idem |
| Tableau de bord | Streamlit (filtres, vues, preuves, exports) | React sur mesure |
| Langage naturel | requêtes générées par le LLM sur DuckDB, en lecture seule, chaque chiffre renvoyé avec sa requête | idem via l'API |
| Délai | compatible avec « quelques jours » | plutôt 2 à 3 semaines |
| Limites | interface moins personnalisable | plus de code et une base à administrer |

## D6. Modèles et budget de calcul

Ordre de grandeur des appels LLM, avant présélection fine :
- Q1 : environ 4 000 appels × k priorités présélectionnées (k = 5 à 10) soit 20 000 à 40 000 classifications.
- Q2, signal « activité » : environ 13 700 projets Horizon signés en 2024-2026 et environ 2 700 projets hors Horizon, × k, sans compter les répétitions pour le test de stabilité.

Le coût en euros dépend du modèle retenu et sera calculé avec les tarifs en vigueur au démarrage de J1. Décisions demandées : plafond de coût, modèle principal, nombre de répétitions pour le test de stabilité (proposition : 3 répétitions sur un échantillon aléatoire de 5 % des couples). Une clé d'API Anthropic sera nécessaire ; elle sera saisie dans un formulaire sécurisé, jamais dans la conversation.

## D7. Autres points ouverts du cahier des charges (§ 12)

| Point | Proposition |
|---|---|
| Seuils des catégories | décliné ≥ 0,70 ; partiellement décliné 0,40-0,70 ; non décliné < 0,40 ; orphelin : aucun couple ≥ 0,40. Seuils paramétrables, ajustés après lecture des premiers résultats J2 |
| Pondération | les deux affichées côte à côte : par montant et par nombre de projets |
| Fréquence de mise à jour | mensuelle (rythme de CORDIS) ; FTS vérifié chaque mois, intégré à sa parution annuelle |
| Tolérance de variabilité | agrégats par priorité stables à ± 2 points de taux de couverture entre deux exécutions sur les mêmes données (température 0 + cache) |
