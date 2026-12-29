#!/usr/bin/env bash
# Collecte hebdomadaire fr-strat. Lancé par la tâche planifiée Claude Code, ou à la main.
#   bash scripts/hebdo_fr.sh [options de python -m frstrat.collecte]
# Variables : FR_SIRENE_MAX (plafond de nouveaux SIREN, défaut : réglage du projet).
# Aucun secret ici : git et gh utilisent l'authentification de la session.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
BRANCHE_DONNEES=donnees-fr
COLLECTE=data/fr/collecte
CACHE=data/fr/cache/sirene
STOCK=data/fr/cache/sirene_stock      # extrait mensuel du fichier Sirene en masse (HF-94), publié avec le cache
JOURNAL=results/fr/collecte/journal
TABLEAU=results/fr/collecte/tableau.html
WORK=$(git rev-parse --abbrev-ref HEAD)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

push() {  # 4 tentatives, attente croissante
  for i in 1 2 3 4; do git "$@" && return 0; sleep $((2 ** i)); done
  echo "échec du push : git $*" >&2; return 1
}

alert() {  # issue GitHub ; ne fait jamais échouer le script
  local repo
  repo=$(git remote get-url origin | sed -nE 's#.*github\.com[/:]([^/]+/[^/.]+)(\.git)?$#\1#p')
  if [ -n "$repo" ] && gh api "repos/$repo/issues" -f title="Collecte hebdomadaire en échec : $1" \
      -f body="Arrêt de scripts/hebdo_fr.sh : $1." >/dev/null 2>&1; then :; else echo "issue non ouverte : $1" >&2; fi
}

# Quelle part de la stratégie recalculer après la collecte, selon les options données à la collecte :
#   complet : toute la chaîne (prévisions comprises) ;
#   mcda    : pertinence + classement multicritère + robustesse seulement (réutilise les prévisions déjà entraînées).
# Quand seule Sirene est rafraîchie, aucun montant ne change mais les SIREN résolus changent le type des bénéficiaires,
# donc la pertinence et le classement : on recalcule ces étapes-là, sans relancer les prévisions (trop longues).
plan_strategie() {
  if [[ " $* " == *" --sources sirene "* && " $* " != *" --sources sirene "[a-z]* ]]; then echo mcda; else echo complet; fi
}

# Sourcé (tests) : on s'arrête ici, rien n'est exécuté.
(return 0 2>/dev/null) && return 0

# identité git d'une session neuve
git config user.email >/dev/null || git config user.email "fr-strat@users.noreply.github.com"
git config user.name >/dev/null || git config user.name "fr-strat (collecte hebdomadaire)"

# 1. Environnement Python
if [ ! -x "$PY" ]; then
  uv venv -q .venv && uv pip install -q -r requirements.txt --python "$PY" \
    || { alert "installation de l'environnement Python"; exit 2; }
fi

# 2. Restauration de la dernière publication (comparaisons, cache Sirene)
git ls-remote --exit-code origin "refs/heads/$BRANCHE_DONNEES" >"$TMP/ls" 2>/dev/null
lr=$?
OLD=""
if [ "$lr" -eq 0 ]; then
  OLD=$(cut -f1 "$TMP/ls")
  "$PY" -c "from frstrat.collecte import lecture; lecture.sync()" \
    || { alert "restauration de la branche $BRANCHE_DONNEES"; exit 2; }
elif [ "$lr" -ne 2 ]; then
  alert "accès au dépôt (ls-remote)"; exit 2
fi

# 3. Collecte
ARGS=("$@")
[ -n "${FR_SIRENE_MAX:-}" ] && ARGS+=(--sirene-max "$FR_SIRENE_MAX")
"$PY" -m frstrat.collecte "${ARGS[@]}"
rc=$?
[ "$rc" -ne 0 ] && { alert "collecte (code $rc)"; exit "$rc"; }
V=$(cat "$COLLECTE/LATEST")

# 3 bis. Tableau de bord : un échec n'empêche pas la publication des données (alerte seulement)
TABLEAU_OK=1
"$PY" -m frstrat.collecte.tableau --out "$TABLEAU" || { alert "génération du tableau de bord"; TABLEAU_OK=0; }

# 3 ter. Stratégie Strat-Fr recalculée sur la collecte de la semaine (avenant v2, D2). Un échec garde la version
# publiée précédente (results/fr/CURRENT inchangé) et ne bloque pas la publication des données (alerte seulement).
# Collecte Sirene seule : recalcul de la pertinence et du classement uniquement (`--etapes mcda`), puis les deux tableaux.
STRAT_OK=0
if [ "$(plan_strategie "${ARGS[@]}")" = "mcda" ]; then CMD_STRAT=("$PY" -m frstrat strategie --etapes mcda)
else CMD_STRAT=("$PY" -m frstrat strategie); fi
if "${CMD_STRAT[@]}" && "$PY" -m frstrat.tableau_strat; then STRAT_OK=1
else alert "chaîne stratégique Strat-Fr"; fi

# 4. Branche des données : un commit orphelin unique, sans toucher à la branche de travail
STAGE="$TMP/stage"
mkdir -p "$STAGE/collecte"
mapfile -t VERS < <(ls -1 "$COLLECTE" | grep -E '^[0-9]{4}-S[0-9]{2}$' | sort | tail -n 2)
for v in "${VERS[@]}"; do cp -r "$COLLECTE/$v" "$STAGE/collecte/$v"; done
cp "$COLLECTE/LATEST" "$STAGE/collecte/LATEST"
cp "$COLLECTE/LATEST" "$STAGE/LATEST"
# Licence de la base dérivée (ODbL depuis 2026-S53, liste FEDER des Pays de la Loire) et attributions
cp frstrat/collecte/LICENCE_DONNEES.md "$STAGE/LICENCE.md"
# Cache Sirene et extrait du stock réduits aux SIREN vérifiés « pas une personne physique », puis contrôle bloquant de tout
# le dossier préparé : le dépôt est public, aucune donnée sur une personne physique ne doit y être publiée.
"$PY" -m frstrat.collecte.garde_publication "$STAGE" --cache "$CACHE" --stock "$STOCK" \
  || { alert "contrôle avant publication (SIREN non vérifiés)"; exit 3; }
GITDIR=$(git rev-parse --absolute-git-dir)
export GIT_INDEX_FILE="$TMP/index"
(cd "$STAGE" && GIT_DIR="$GITDIR" GIT_WORK_TREE="$STAGE" git add -A -f .) \
  || { alert "indexation de $BRANCHE_DONNEES"; exit 3; }
TREE=$(git write-tree) || { alert "arbre de $BRANCHE_DONNEES"; exit 3; }
unset GIT_INDEX_FILE
COMMIT=$(git commit-tree "$TREE" -m "Données fr-strat $V" -m "Instantané unique remplacé chaque semaine (historique non conservé).") \
  || { alert "commit de $BRANCHE_DONNEES"; exit 3; }
push push -q "--force-with-lease=refs/heads/$BRANCHE_DONNEES:$OLD" origin "$COMMIT:refs/heads/$BRANCHE_DONNEES" \
  || { alert "push de la branche $BRANCHE_DONNEES"; exit 3; }
echo "branche $BRANCHE_DONNEES : $COMMIT"

# 5. Journal (et tableau de bord, s'il a été régénéré) sur la branche de travail
PUB=("$JOURNAL")
[ "$TABLEAU_OK" -eq 1 ] && [ -e "$TABLEAU" ] && PUB+=("$TABLEAU")
[ "$STRAT_OK" -eq 1 ] && PUB+=(results/fr)
for f in "${PUB[@]}"; do [ -e "$f" ] && git add -A "$f"; done
if git diff --cached --quiet -- "${PUB[@]}"; then
  echo "aucun changement de journal à publier"
elif git commit -q -m "Journal de collecte $V" -- "${PUB[@]}"; then
  push push -q origin "HEAD:$WORK" || { alert "push du journal sur $WORK"; exit 4; }
else
  alert "commit du journal"; exit 4
fi
