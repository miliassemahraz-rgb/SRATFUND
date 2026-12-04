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

alert() {  # issue GitHub pour un arrêt du script lui-même (avant ou après la mise à jour Python)
  local repo
  repo=$(git remote get-url origin | sed -nE 's#.*github\.com[/:]([^/]+/[^/.]+)(\.git)?$#\1#p')
  [ -n "$repo" ] && gh api "repos/$repo/issues" -f title="Mise à jour mensuelle en échec : $1" \
    -f body="Arrêt de scripts/monthly.sh : $1. Version affichée inchangée." >/dev/null 2>&1 \
    || echo "issue non ouverte : $1" >&2
}

# identité git d'une session neuve (sinon les commits échouent sans bruit)
git config user.email >/dev/null || git config user.email "eu-strat@users.noreply.github.com"
git config user.name >/dev/null || git config user.name "eu-strat (mise à jour mensuelle)"

# 1. Environnement Python (une session neuve n'a pas de .venv)
if [ ! -x .venv/bin/python ]; then
  uv venv -q .venv && uv pip install -q -r requirements.txt --python .venv/bin/python \
    || { alert "installation de l'environnement Python"; exit 2; }
fi

# 2. Branche d'état (cache du modèle et embeddings, sans donnée nominative)
# refspec explicite : un clone superficiel (une seule branche suivie) ne voit pas origin/etat autrement.
# ls-remote distingue « absente » (code 2 : première exécution) d'un échec réseau ou d'accès (arrêt).
git ls-remote --exit-code origin refs/heads/etat >/dev/null
lr=$?
if [ "$lr" -eq 0 ]; then
  git fetch -q origin +refs/heads/etat:refs/remotes/origin/etat || { alert "lecture de la branche etat"; exit 2; }
  if [ -e "$ETAT/.git" ]; then
    git -C "$ETAT" merge -q --ff-only origin/etat || { alert "mise à jour du worktree etat"; exit 2; }
  else
    git worktree add -q -B etat "$ETAT" origin/etat || { alert "worktree etat"; exit 2; }
  fi
elif [ "$lr" -eq 2 ]; then
  [ -e "$ETAT/.git" ] || git worktree add -q --orphan -b etat "$ETAT" || { alert "création de la branche etat"; exit 2; }
else
  alert "accès au dépôt (ls-remote)"; exit 2
fi

# 3. Mise à jour
.venv/bin/python -m eustrat monthly --etat "$ETAT" "$@"
rc=$?

# 4. État : poussé dans tous les cas (une relance ne repaie pas le travail acquis)
if [ -n "$(git -C "$ETAT" status --porcelain)" ]; then
  git -C "$ETAT" add -A
  git -C "$ETAT" commit -q -m "État du $STAMP"
  push -C "$ETAT" push -q -u origin etat || { alert "push de la branche etat"; etat_failed=1; }
fi

# 5. Résultats : publiés seulement si la mise à jour a réussi
if [ "$rc" -eq 0 ]; then
  V=$(cat results/CURRENT)
  for p in results docs; do [ -e "$p" ] && git add -A "$p"; done
  if git diff --cached --quiet; then
    echo "aucun changement de résultats à publier"
  elif git commit -q -m "Mise à jour mensuelle $V"; then
    push push -q origin "HEAD:$MAIN" || { alert "push des résultats sur $MAIN"; rc=4; }
  else
    alert "commit des résultats"; rc=4
  fi
fi
[ "$rc" -eq 0 ] && [ -n "${etat_failed:-}" ] && rc=3   # résultats publiés, mais cache non sauvegardé
exit "$rc"
