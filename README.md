# Corrélation stratégie UE / appels à projets / entreprises financées

État : **J0 validé, J1 en cours** (corpus collecté ; extraction des engagements en attente de la clé d'API).

## Documentation
- `docs/CAHIER_DES_CHARGES.md` : cahier des charges
- `docs/SOURCES.md` : note de faisabilité des sources (J0)
- `docs/DECISIONS.md` : décisions validées et options examinées
- `docs/HYPOTHESES.md` : registre des hypothèses et constats

## Installation
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## Chaîne J1 (corpus et taxonomie)
```bash
python -m eustrat corpus-candidates      # liste des communications candidates (figée dans config/)
python -m eustrat corpus-collect         # textes : CELLAR, PDF Commission, salle de presse
python -m eustrat corpus-segment         # découpage en unités traçables
python -m eustrat taxonomy-extract       # engagements (LLM, citations vérifiées) ; --limit N pour tester
python -m eustrat taxonomy-build         # taxonomie proposée : results/taxonomy/v1/REVUE.md
python -m eustrat taxonomy-validate      # après revue : gel de la taxonomie
python -m eustrat costs                  # compteur de coûts et plafond
```
Les étapes LLM lisent la clé dans `ANTHROPIC_API_KEY`. Chaque commande écrit un journal dans `data/runs/`.

## Tests
```bash
python -m pytest -q tests
```

## Moteur LLM : Claude Code (relais)

Les appels LLM passent par Claude Code, sur votre connexion (abonnement), sans clé d'API (H-18).

```bash
uv pip install -e ./relay --python .venv/bin/python
.venv/bin/eustrat-relay check
```

Détails : `relay/README.md`. Pour revenir à l'API directe : `llm.backend: api` dans `config/settings.yaml`.
`python -m eustrat costs` affiche la dépense facturée à l'API et l'équivalent consommé via Claude Code.

## Tableau de bord (maquette J4)

```bash
.venv/bin/streamlit run eustrat/app/main.py
```

Pages : vue d'ensemble, priorités, appels (fiche d'un appel : `?appel=ID`), entreprises, méthode et sources.
Les zones qui dépendent de J2 et J3 sont affichées « en attente » : aucun lien n'est inventé.
Thème : `.streamlit/config.toml` (clair et sombre).

## Collecte hebdomadaire fr-strat

Outil autonome `frstrat.collecte` : chaque semaine (tâche planifiée Claude Code, lundi), `bash scripts/hebdo_fr.sh`
collecte les sources ouvertes, publie l'instantané sur la branche git `donnees-fr` (un seul commit orphelin remplacé
chaque semaine) et le journal des nouveautés sur la branche de travail (`results/fr/collecte/journal/`). La
plateforme lit les données par `frstrat.collecte.load("aides")` ; `lecture.sync()` récupère la branche `donnees-fr`.
Plafond Sirene ponctuel : `FR_SIRENE_MAX=3000 bash scripts/hebdo_fr.sh`. Collecte `--sources sirene` seule : le script recalcule
ensuite la pertinence et le classement (`python -m frstrat strategie --etapes mcda`) et les deux tableaux, sans relancer les prévisions. Détails : `frstrat/collecte/README.md`.
