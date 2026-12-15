# Assistant IA en widget sur les deux tableaux de bord

Date : 15 décembre 2026. Branche : `claude/fr-strat`.

## Demande

« Un assistant IA sous forme de widget en bas à droite des deux plateformes, qui répond aux questions relatives aux deux
plateformes pour bien comprendre les éléments, ou un mécanisme pour sélectionner l'information qu'on veut comprendre et il
répond. »

Deux lieux de service :

- copie privée sur claude.ai, dans un cadre sandboxé : la page peut interroger Claude par la capacité `sample` ;
- ArtifactDeploy public, via une page de chargement qui fait `document.write` du HTML lu sur GitHub raw : ni serveur, ni IA, et
  aucune clé d'API dans une page.

## Conception arrêtée

1. **Module partagé** `frstrat/assistant/` : `assistant.js`, `assistant.css`, `connaissances.yaml`. Les deux générateurs
   l'injectent en ligne par des marqueurs dédiés (un seul de chaque dans chaque gabarit, vérifié). Aucune ressource externe.
2. **Widget** : bouton flottant en bas à droite, accessible au clavier (`aria-*`, Échap, focus géré), panneau de conversation
   (historique, champ, suggestions par section), plein écran bas sur mobile (≤ 900 px), thème de chaque tableau,
   `prefers-reduced-motion`.
3. **Sélectionner pour comprendre** : pastille « Expliquer » près d'une sélection de texte ; mode « Pointer » (clic ou toucher
   sur un élément sans déclencher son action, Échap annule). Contexte = texte de l'élément + titre de section + libellés
   voisins.
4. **Deux moteurs choisis à l'exécution** :
   - IA : `window.claude && await window.claude.use("sample")` (seul `use` est lu), affichage immédiat en mode intégré puis
     bascule ; appel sur action de l'utilisateur, `cache:false`, streaming `onText`, prompt sans mémoire en français,
     contexte borné (glossaire pertinent, section ≈ 6 000 caractères, sélection, version et date), outils côté page
     (glossaire, section, fiche de justification, priorités), 6 derniers échanges, gestion de `not_granted` et
     `rate_limited`, rendu texte et Markdown simple sans HTML injecté, mention « Réponse générée par IA, à vérifier » ;
   - intégré : recherche locale (normalisation, synonymes, score par mots-clés) dans une base d'au moins 60 termes, des
     guides par section et une FAQ d'une vingtaine de questions ; résumé de fiche construit depuis les données de la page ;
     réponses honnêtes avec lien « Aller à la section » ; bandeau « Mode explication intégré (sans IA)... ».
5. **Vie privée et sécurité** : jamais neuf chiffres consécutifs ni nom de personne ; le contexte IA ne contient que du texte
   déjà affiché ; ni `eval`, ni `innerHTML`, aucune requête réseau ; seul `sessionStorage` (état ouvert), sous `try/catch`.
6. **Tests** : `tests/fr/test_assistant.py` (marqueurs, injection, base, couverture des termes des gabarits, règles de sécurité,
   absence de nouvelle URL externe) ; vérification Playwright (`frstrat/assistant/verif_playwright.js`) en direct, iframe
   sandbox et mobile, avec `window.claude` simulé ; suite `tests/fr` complète.
7. **Hors périmètre** : `scripts/hebdo_fr.sh`, collecteurs, artefacts, ArtifactDeploy, environnement.
8. **Documentation** : `frstrat/assistant/README.md`.
9. **Livraison** : commits atomiques en français, `git pull --rebase origin claude/fr-strat`, `git push`.

## Étapes

1. Base de connaissances (glossaire, sections, FAQ) vérifiée contre `frstrat/forecast`, `frstrat/mcda`, `config/fr`,
   `HYPOTHESES.md`.
2. `assistant.css`, `assistant.js` (moteur local, moteur IA, sélection, Pointer).
3. Marqueurs dans les gabarits, `assistant.injecter`, appels dans les deux générateurs, `init` en fin de script.
4. Tests pytest et script Playwright ; adaptation des gabarits réduits des tests de la collecte.
5. Régénération des deux pages, suite complète, README, commits, poussée.

## Limites assumées

- En mode intégré, la recherche est lexicale : une question reformulée loin des mots de la base n'est pas comprise ; l'assistant
  le dit.
- Le mode IA n'est vérifié qu'avec un `sample` simulé : le comportement réel de la capacité dépend du visualiseur claude.ai (la
  page publiée doit déclarer `capabilities: {sample: {}}`).
- Les prévisions restent « indicatives » : l'assistant ne les valide pas.
