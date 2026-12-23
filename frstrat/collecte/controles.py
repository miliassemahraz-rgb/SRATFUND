"""Contrôles de qualité d'une source par rapport à la semaine précédente."""
from __future__ import annotations

import hashlib

SEUIL_PERTE = 0.20
COLONNES = "colonnes changées"
PERTE = "perte de lignes"


def colonnes_sha(colonnes) -> str:
    """Empreinte de l'ensemble (non ordonné) des colonnes BRUTES de la source."""
    return hashlib.sha256("\n".join(sorted(map(str, colonnes))).encode("utf-8")).hexdigest()[:16]


ACCEPTEES = "colonnes changées, changement déclaré"


def compare(prev_manifest: dict | None, src: str, df, colonnes=None, acceptees=None) -> list[str]:
    """Alertes pour `src` : perte de plus de 20 % de lignes, colonnes changées.

    `colonnes` = colonnes BRUTES de la source (en-tête du fichier, relevé avant `schema.validate`, qui écarte
    sans bruit les colonnes inconnues) ; à défaut, les colonnes de `df`. `prev_manifest` None (première collecte)
    ou source absente de la semaine précédente : aucune alerte.
    `acceptees` : empreintes (`colonnes_sha`) de nouveaux jeux de colonnes déclarés dans `settings.yaml`
    (`collecte.colonnes_acceptees.<source>`) quand un changement est voulu (nouveaux jeux ajoutés à une source) : le changement
    est alors signalé (« changement déclaré ») sans arrêter la source ; tout autre changement l'arrête.
    """
    prev = ((prev_manifest or {}).get("sources") or {}).get(src)
    if not prev:
        return []
    alertes = []
    cols = list(df.columns) if colonnes is None else list(colonnes)
    if prev.get("colonnes_sha") and prev["colonnes_sha"] != colonnes_sha(cols):
        avant = set(prev.get("colonnes") or [])
        diff = ""
        if avant:
            diff = f" (disparues : {sorted(avant - set(cols))[:5]} ; apparues : {sorted(set(cols) - avant)[:5]})"
        if colonnes_sha(cols) in set(acceptees or []):
            alertes.append(f"{src} : {ACCEPTEES}{diff}.")
        else:
            alertes.append(f"{src} : {COLONNES}{diff}.")
    n0, n = prev.get("lignes") or 0, len(df)
    if n0 > 0 and n < n0 * (1 - SEUIL_PERTE):
        alertes.append(f"{src} : {PERTE} ({n0} -> {n}, {100 * (n0 - n) / n0:.0f} %).")
    return alertes
