# Assistant des tableaux de bord

Widget « Assistant » en bas à droite des deux pages statiques (stratégie Strat-Fr et collecte) : il répond aux questions sur
les deux plateformes et explique ce que l'on sélectionne dans la page.

## Fichiers

| Fichier | Rôle |
|---|---|
| `assistant.js` | le widget : panneau, sélection, mode Pointer, moteur local, moteur IA |
| `assistant.css` | son style (reprend les variables de thème de la page : `--fond`, `--panneau`, `--ok`...) |
| `connaissances.yaml` | la base : glossaire, guide de chaque section, questions fréquentes |
| `__init__.py` | `injecter(page)` : remplace les trois marqueurs et refuse un gabarit qui n'en a pas exactement un de chaque |
| `verif_playwright.js` | vérification dans Chromium (voir plus bas) |

Chaque gabarit (`frstrat/tableau_strat_gabarit.html`, `frstrat/collecte/tableau_gabarit.html`) contient :

- `<style>/*ASSISTANT_CSS*/</style>`
- `<script type="application/json" id="assistant-base">/*ASSISTANT_BASE*/null</script>` (la base, convertie en JSON)
- `<script>/*ASSISTANT_JS*/</script>`
- en fin de script : `window.AssistantFr.init({plateforme, donnees, aller, route, sections, version, date})`, dans un `try` :
  l'assistant est facultatif et ne doit jamais empêcher le tableau de s'afficher.

Les générateurs (`tableau_strat.ecrire`, `collecte/tableau.ecrire`) appellent `assistant.injecter`. Aucune ressource externe
n'est ajoutée : tout est en ligne dans la page. Les pages régénérées : `python -m frstrat.tableau_strat` et
`python -m frstrat.collecte.tableau`.

## Utilisation

- **Poser une question** : bouton « Assistant », champ de question, suggestions selon la section courante.
- **Sélectionner pour comprendre** : sélectionner un texte hors du widget fait apparaître une pastille « Expliquer » ; un
  clic ouvre le panneau avec l'explication.
- **Pointer** (bouton du panneau, utile sur mobile) : le prochain clic ou toucher sur un élément de la page (carte, ligne,
  titre, badge, cellule) en demande l'explication, sans déclencher son action. Échap ou « Annuler » quitte le mode.
- Échap ferme le panneau (quand le focus est dans le widget) ; l'état ouvert ou fermé est gardé dans `sessionStorage`
  (protégé par `try/catch` : cadre sandboxé).

Le contexte d'une sélection ou d'un élément = son texte + le titre de sa section + les libellés voisins (en-tête de colonne
et première cellule de la ligne pour une cellule de tableau, libellé `dt` pour une carte, titre le plus proche).

## Deux moteurs, choisis à l'exécution

Le widget s'affiche tout de suite en **mode intégré** ; il bascule en **mode IA** si la capacité `sample` est disponible.

### Mode IA (version claude.ai)

`const sample = window.claude && await window.claude.use("sample")` : seul `use` est lu. `use()` peut renvoyer `null`, même
après longtemps : la page n'attend jamais.

- Un appel part uniquement d'une action de l'utilisateur (question, pastille, Pointer), avec `cache: false`, `modelTier:
  'quick'`, un `AbortController` par appel (bouton « Arrêter ») et le streaming `onText` (`text` est la réponse entière).
- Prompt sans mémoire, en français : règles (répondre d'après le contexte seulement, « je ne sais pas » sinon, aucun chiffre
  inventé, libellé obligatoire des prévisions, aucun nom de personne), puis contexte (glossaire pertinent, guide et texte
  visible de la section tronqué à 6 000 caractères, élément sélectionné et ses libellés, données de la page sur l'élément,
  version et date) et question. Les 6 derniers échanges sont renvoyés en messages.
- Outils côté page (si `sample.limits().tools` existe) : `chercher_glossaire`, `lire_section`, `lire_fiche` (dispositif, appel,
  activité, profil, source ou actualité présents dans la page, avec sa fiche de justification), `lister_priorites`. Ils
  lisent l'objet de données déjà présent et renvoient de petites données.
- Erreurs : `not_granted` (et `sampling_disabled`, `not_declared`, `capability_*`) : retour au mode intégré sans relancer ;
  `rate_limited` : message, aucune relance ; autre erreur : message et réponse locale.
- Les réponses sont affichées en texte. Un rendu Markdown maison (gras, listes, paragraphes, `code`) construit des nœuds DOM ;
  `[[section:id]]` devient un bouton si l'id existe. Mention sous chaque réponse : « Réponse générée par IA, à vérifier ».

Sur claude.ai, la page doit **déclarer** la capacité (`capabilities: {sample: {}}`) : sans déclaration, `use("sample")` renvoie
`null` et le widget reste en mode intégré.

### Mode intégré (sans IA : ArtifactDeploy, IA indisponible)

Aucun serveur, aucune requête. Le moteur local normalise le texte (casse, accents, pluriels), cherche des phrases et des
mots-clés dans le glossaire (nom + synonymes), les guides de section et la FAQ, et répond avec honnêteté : sous un seuil, il
dit qu'il ne sait pas. Pour une sélection : définitions des termes reconnus, plus, si le texte correspond à un dispositif, un
appel, une activité, un profil, une source ou une actualité de la page, un résumé construit à partir des données (montants,
probabilités, fiabilité mesurée, rang et robustesse, fiche de justification). Un lien « Aller à la section » appelle `aller()`
(ou ouvre l'autre plateforme si la section est ailleurs).

## Règles de sécurité et de vie privée

- Aucune clé d'API, aucune requête réseau depuis le widget, aucun `eval`, aucun `innerHTML` : tout est construit en nœuds
  texte. Le contexte envoyé à l'IA ne contient que du texte déjà affiché dans la page.
- Jamais de suite de neuf chiffres ni de nom de personne dans la base ni dans le code.
- Rien n'est stocké hors de la page, sauf l'état ouvert ou fermé (`sessionStorage`, dans un `try/catch`).

## Enrichir la base (`connaissances.yaml`)

1. **Glossaire** : ajouter `{id, terme, synonymes, d, sec, voir}`. `synonymes` = les formes que l'on cherche ou que l'on
   sélectionne (le moteur compare sans accents, sans casse, au pluriel près). `d` : une à trois phrases, exactes par rapport au
   code. `sec` : `strat:<section>` ou `collecte:<section>`. `voir` : ids liés. Éviter un synonyme égal à un mot vide.
2. **Guide de section** : `sections.<plateforme>.<id>` avec `titre`, `role`, `lecture`, `decisions` et `questions` (les
   suggestions du panneau).
3. **FAQ** : `{q, mots, r, sec}` ; `mots` = mots-clés de la question.
4. Vérifier la définition dans `frstrat/forecast/*`, `frstrat/mcda/*`, `config/fr/*.yaml` et `frstrat/docs/HYPOTHESES.md`. Les
   chiffres cités sont contrôlés contre les réglages par `tests/fr/test_assistant.py::test_definitions_conformes_a_la_configuration`.
5. Nouveau libellé ou titre dans un gabarit : l'ajouter à `TERMES_STRAT` ou `TERMES_COLLECTE` du test, qui exige qu'un terme
   du glossaire le couvre.
6. Une nouvelle section dans un gabarit exige son guide (les tests comparent les identifiants).
7. Régénérer les pages et relancer `pytest tests/fr/test_assistant.py` puis la vérification Playwright.

Le texte ne doit contenir ni `{{`, ni URL, ni suite de neuf chiffres, ni le mot entre guillemets « siren » en tant que valeur
isolée (les tests de vie privée des pages le refusent).

## Vérification

```bash
.venv/bin/python -m frstrat.tableau_strat && .venv/bin/python -m frstrat.collecte.tableau
NODE_PATH=$(npm root -g) node frstrat/assistant/verif_playwright.js [dossier des captures]
.venv/bin/python -m pytest tests/fr/test_assistant.py
```

Le script Playwright (Chromium préinstallé, rien à installer) ouvre chaque page en direct, dans un iframe
`srcdoc` `sandbox="allow-scripts"` et en mobile (iPhone 13) ; il ouvre le widget, pose une question, sélectionne un texte,
essaie le mode Pointer (sans déclencher l'action), simule `window.claude = {use: async n => n === 'sample' ? fake : null}`
(streaming, outils, historique, un seul membre lu, refus `not_granted`), vérifie l'absence d'erreur console et de requête
réseau, et écrit des captures 1280 × 800 et mobile.
