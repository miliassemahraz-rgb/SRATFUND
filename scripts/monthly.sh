#!/usr/bin/env bash
# Mise à jour mensuelle eu-strat (J5). Lancé par la tâche planifiée Claude Code, ou à la main.
#   bash scripts/monthly.sh [--simulate-format-change]
# Aucun secret ici : git et gh utilisent l'authentification de la session.
set -uo pipefail
cd "$(dirname "$0")/.."
ETAT=data/etat
MAIN=${EUSTRAT_MAIN_BRANCH:-main}
STAMP=$(date -u +%Y-%m-%d)

push() {  # 4 tentatives, attente croissante
  for i in 1 2 3 4; do git "$@" && return 0; sleep $((2 ** i)); done
  echo "échec du push : git $*" >&2; return 1
}

# 1. Environnement Python (une session neuve n'a pas de .venv)
if [ ! -x .venv/bin/python ]; then
  uv venv -q .venv && uv pip install -q -r requirements.txt --python .venv/bin/python || exit 2
fi

# 2. Branche d'état (cache du modèle et embeddings, sans donnée nominative)
git fetch -q origin etat 2>/dev/null
if [ ! -e "$ETAT/.git" ]; then
  if git rev-parse -q --verify origin/etat >/dev/null; then
    git worktree add -q -B etat "$ETAT" origin/etat || exit 2
  else
    git worktree add -q --orphan -b etat "$ETAT" || exit 2
  fi
else
  git -C "$ETAT" pull -q --ff-only origin etat 2>/dev/null || true
fi

# 3. Mise à jour
.venv/bin/python -m eustrat monthly --etat "$ETAT" "$@"
rc=$?

# 4. État : poussé dans tous les cas (une relance ne repaie pas le travail acquis)
if [ -n "$(git -C "$ETAT" status --porcelain)" ]; then
  git -C "$ETAT" add -A
  git -C "$ETAT" commit -q -m "État du $STAMP"
  push -C "$ETAT" push -q -u origin etat
fi

# 5. Résultats : publiés seulement si la mise à jour a réussi
if [ "$rc" -eq 0 ]; then
  V=$(cat results/CURRENT)
  git add results docs
  git commit -q -m "Mise à jour mensuelle $V" && push push -q origin "HEAD:$MAIN"
fi
exit "$rc"
