#!/usr/bin/env bash
# Mise à jour mensuelle eu-strat (J5). Lancé par la tâche planifiée Claude Code, ou à la main.
#   bash scripts/monthly.sh [--simulate-format-change]
# Aucun secret ici : git et gh utilisent l'authentification de la session.
# Codes de sortie (docs/MISE_A_JOUR.md) : 0 publiée ; 1 échec d'une étape Python ; 2 préparation (environnement,
# branche etat) ; 3 publiée mais état non sauvegardé ; 4 push des résultats refusé ;
# 5 expiration (délai de l'étape Python dépassé, ou signal TERM/INT) : relancer.
set -uo pipefail
cd "$(dirname "$0")/.."
ETAT=data/etat
MAIN=${EUSTRAT_MAIN_BRANCH:-main}
STAMP=$(date -u +%Y-%m-%d)
STEP_FILE=data/runs/monthly_step.json   # étape en cours, tenue à jour par l'étape Python
# Délai de l'étape Python (H-31) : config/settings.yaml, monthly.timeout_minutes ; EUSTRAT_MONTHLY_TIMEOUT
# (durée au format de timeout, ex. 2s) le remplace pour les tests.
MINUTES=$(awk '/^monthly:/{m=1; next} /^[^[:space:]#]/{m=0} m && $1 == "timeout_minutes:" {print $2; exit}' \
  config/settings.yaml 2>/dev/null)
LIMIT=${EUSTRAT_MONTHLY_TIMEOUT:-${MINUTES:-100}m}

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

push_etat() {  # état acquis (cache du modèle en JSONL sans invites, embeddings, journal) : jamais raw ni processed
  if [ -n "$(git -C "$ETAT" status --porcelain)" ]; then
    git -C "$ETAT" add -A
    git -C "$ETAT" commit -q -m "État du $STAMP${1:+ ($1)}"
    push -C "$ETAT" push -q -u origin etat || { alert "push de la branche etat"; etat_failed=1; }
  fi
}

expired() {  # $1 : cause. Journal partiel, état acquis poussé, issue, code 5. Rien n'est publié sur $MAIN.
  [ -n "${expiring:-}" ] && return
  expiring=1
  trap '' TERM INT
  [ -n "${py:-}" ] && kill -TERM "$py" 2>/dev/null && wait "$py" 2>/dev/null
  echo "mise à jour interrompue : $1" >&2
  local out step
  if out=$(.venv/bin/python -m eustrat monthly-expired --etat "$ETAT" --step-file "$STEP_FILE" --reason "$1"); then
    printf '%s\n' "$out"
    step=$(printf '%s\n' "$out" | tail -n 1)
    echo "expiration à l'étape $step : journal partiel écrit, issue demandée" >&2
  else  # l'étape Python de secours a échoué : l'étape est lue dans le fichier, l'issue ouverte ici
    step=$(sed -nE 's/.*"step": *"([^"]*)".*/\1/p' "$STEP_FILE" 2>/dev/null)
    alert "expiration à l'étape ${step:-inconnue} ($1)"
  fi
  push_etat "expiration"
  exit 5
}

# 3. Mise à jour, sous délai. En arrière-plan pour que TERM/INT soient traités aussitôt (wait est interruptible).
echo "délai de l'étape Python : $LIMIT"
mkdir -p "$(dirname "$STEP_FILE")"
printf '{"step": "démarrage"}\n' > "$STEP_FILE"   # aucune étape d'un passage précédent n'est reprise
trap 'expired "signal TERM"' TERM
trap 'expired "signal INT"' INT
timeout -k 30s "$LIMIT" .venv/bin/python -m eustrat monthly --etat "$ETAT" --step-file "$STEP_FILE" "$@" &
py=$!
wait "$py"
rc=$?
py=
case "$rc" in
  124) expired "délai de $LIMIT dépassé" ;;
  137) expired "délai de $LIMIT dépassé, processus tué" ;;
esac
trap - TERM INT

# 4. État : poussé dans tous les cas (une relance ne repaie pas le travail acquis)
push_etat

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
