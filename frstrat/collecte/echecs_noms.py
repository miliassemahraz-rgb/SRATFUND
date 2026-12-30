"""Cache des échecs d'identification par le nom, sous forme d'empreintes à clé (HF-111, approuvée le 30/12/2026).

Sans lui, chaque nom non identifié est redemandé à l'API à chaque exécution. Aucun nom n'est écrit : seulement
HMAC-SHA256(clé, nom normalisé + "|" + départements attendus) -> date du dernier échec et motif. Une empreinte sans clé ne
suffirait pas (les noms se devinent). Les départements attendus (tirés du code postal ou de la commune de la liste) sont la seule
donnée de lieu qui intervient dans l'identification : la requête à l'API ne porte que le nom.

Fichiers, locaux (dossier git-ignoré, jamais publiés : `garde_publication` les bloque) :
- `<cache_dir>/cle_empreinte` : 32 octets aléatoires créés au premier usage, droits 0600, jamais affichés ni journalisés ;
- `<cache_dir>/echecs/empreintes_echecs.json` : {empreinte hex: [date du dernier échec, motif]}.
Clé absente ou de mauvaise longueur : nouvelle clé, ancien cache des échecs supprimé. Une entrée vaut `jours` jours ; les erreurs
réseau, 429, 5xx et les requêtes refusées n'y entrent jamais (l'appelant ne les enregistre pas).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from datetime import date, timedelta
from pathlib import Path

FICHIER_CLE = "cle_empreinte"
SOUS_DOSSIER = "echecs"
FICHIER = "empreintes_echecs.json"
TAILLE_CLE = 32
AUCUN, AMBIGU, PHYSIQUE = "aucun résultat", "ambigu", "personne physique présumée"
MOTIFS = (AUCUN, AMBIGU, PHYSIQUE)


class CacheEchecs:
    def __init__(self, cache_dir: Path, today: date, jours: int):
        self.chemin = Path(cache_dir) / SOUS_DOSSIER / FICHIER
        self.today = today
        self.limite = today - timedelta(days=jours)
        self._cle = self._charger_cle(Path(cache_dir) / FICHIER_CLE)
        self._entrees = self._lire()
        self._nouveaux = 0

    def _charger_cle(self, p: Path) -> bytes:
        try:
            cle = p.read_bytes()
        except FileNotFoundError:
            cle = b""
        if len(cle) == TAILLE_CLE:
            os.chmod(p, 0o600)
            return cle
        p.unlink(missing_ok=True)
        self.chemin.unlink(missing_ok=True)          # empreintes d'une clé perdue : inutilisables
        cle = secrets.token_bytes(TAILLE_CLE)
        p.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(cle)
        return cle

    def _lire(self) -> dict:
        """Entrées encore valides ; fichier absent ou illisible : cache vide."""
        try:
            brut = json.loads(self.chemin.read_text(encoding="utf-8"))
            return {k: v for k, v in brut.items() if v[1] in MOTIFS and date.fromisoformat(v[0]) >= self.limite}
        except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return {}

    def empreinte(self, nom_normalise: str, depts: frozenset) -> str:
        message = nom_normalise + "|" + ",".join(sorted(depts))
        return hmac.new(self._cle, message.encode("utf-8"), hashlib.sha256).hexdigest()

    def connu(self, nom_normalise: str, depts: frozenset) -> bool:
        return self.empreinte(nom_normalise, depts) in self._entrees

    def noter(self, nom_normalise: str, depts: frozenset, motif: str) -> None:
        """Enregistre l'échec ; écrit sur disque tous les 50 pour qu'une coupure ne perde pas tout."""
        self._entrees[self.empreinte(nom_normalise, depts)] = [self.today.isoformat(), motif]
        self._nouveaux += 1
        if self._nouveaux % 50 == 0:
            self.ecrire()

    def ecrire(self) -> None:
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.chemin.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._entrees, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        tmp.replace(self.chemin)
