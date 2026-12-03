# eustrat-relay

Fait traiter les appels LLM d'eu-strat par **Claude Code**, avec votre connexion Claude Code
(abonnement) : pas de clé d'API, la consommation est celle de votre compte.

## Installation (uv)

```bash
uv tool install ./relay              # commande eustrat-relay
uv pip install -e ./relay --python .venv/bin/python   # bibliothèque utilisée par le pipeline
```

Prérequis : Claude Code installé et connecté (`claude auth login`). Pour une exécution sans écran
(GitHub Actions), fournir `CLAUDE_CODE_OAUTH_TOKEN` obtenu avec `claude setup-token`.

## Utilisation

```bash
eustrat-relay check        # version, connexion, appel test
```

Dans `config/settings.yaml` : `llm.backend: claude-code` (valeur par défaut). Le pipeline appelle
alors `claude -p` pour chaque requête.

## Isolation de chaque appel

- prompt système de Claude Code remplacé par celui du pipeline ;
- aucun outil, aucun serveur MCP, aucun réglage utilisateur ou projet, aucune session enregistrée ;
- dossier de travail temporaire vide ;
- `ANTHROPIC_API_KEY` retirée de l'environnement du sous-processus : aucune facturation à l'API possible.

## Limites d'usage

Les appels comptent dans les limites de votre abonnement. Quand une limite est atteinte, le relais
attend (par paliers de 5 minutes, jusqu'à 5 heures) puis reprend. Chaque réponse est mise en cache
par le pipeline dès réception : une exécution interrompue reprend là où elle s'est arrêtée.
