"""AHP (Saaty) : poids par vecteur propre principal, indice et ratio de cohérence.

Une matrice de comparaisons par paires `A` est réciproque (`a_ji = 1 / a_ij`), de diagonale 1, à valeurs dans
[1/9, 9]. Le poids est le vecteur propre principal normalisé à somme 1 ; `IC = (λmax − n) / (n − 1)` ;
`RC = IC / IA(n)` avec les indices aléatoires de Saaty. Une matrice au `RC ≥ 0,10` est refusée.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Indices aléatoires de Saaty (n = 1 à 10).
IA = {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}
SEUIL_RC = 0.10


class AHPIncoherent(ValueError):
    """Matrice de comparaisons trop incohérente (ratio de cohérence ≥ seuil)."""


@dataclass(frozen=True)
class ResultatAHP:
    poids: np.ndarray
    lambda_max: float
    ic: float
    rc: float


def valider(m) -> np.ndarray:
    a = np.asarray(m, dtype=float)
    if a.ndim != 2 or a.shape[0] != a.shape[1]:
        raise ValueError(f"La matrice AHP doit être carrée (forme reçue : {a.shape}).")
    if a.shape[0] > max(IA):
        raise ValueError(f"Au plus {max(IA)} critères (indices aléatoires de Saaty connus jusqu'à n = {max(IA)}).")
    if not np.isfinite(a).all():
        raise ValueError("La matrice AHP contient une valeur non finie.")
    if not np.allclose(np.diag(a), 1.0):
        raise ValueError("La diagonale de la matrice AHP doit valoir 1.")
    if not np.allclose(a * a.T, 1.0, atol=1e-6):
        raise ValueError("La matrice AHP doit être réciproque (a_ji = 1 / a_ij).")
    if (a < 1 / 9 - 1e-9).any() or (a > 9 + 1e-9).any():
        raise ValueError("Les valeurs de la matrice AHP doivent être comprises entre 1/9 et 9.")
    return a


def analyser(m) -> ResultatAHP:
    """Poids et cohérence, sans refuser une matrice incohérente."""
    a = valider(m)
    n = a.shape[0]
    val, vec = np.linalg.eig(a)
    k = int(np.argmax(val.real))
    lam = float(val[k].real)
    w = np.abs(vec[:, k].real)
    w = w / w.sum()
    ic = (lam - n) / (n - 1) if n > 1 else 0.0
    ia = IA[n]
    rc = ic / ia if ia > 0 else 0.0
    return ResultatAHP(poids=w, lambda_max=lam, ic=ic, rc=rc)


def poids(m, seuil: float = SEUIL_RC) -> ResultatAHP:
    """Comme `analyser`, mais lève `AHPIncoherent` si RC ≥ `seuil`."""
    r = analyser(m)
    if r.rc >= seuil:
        raise AHPIncoherent(f"Matrice AHP incohérente : ratio de cohérence {r.rc:.3f} ≥ {seuil:.2f} "
                            f"(λmax = {r.lambda_max:.3f}, IC = {r.ic:.3f}). Revoir les jugements.")
    return r


def matrice_depuis_jugements(ordre: list[str], jugements: list[dict]) -> np.ndarray:
    """Construit la matrice réciproque. Un jugement : `a`, `b`, `plus_important` (`a`, `b` ou `egal`), `intensite`."""
    n = len(ordre)
    pos = {c: i for i, c in enumerate(ordre)}
    m = np.full((n, n), np.nan)
    np.fill_diagonal(m, 1.0)
    for j in jugements:
        i, k = pos[j["a"]], pos[j["b"]]
        v = float(j["intensite"])
        pi = j["plus_important"]
        if pi == "egal":
            v = 1.0
        elif pi == j["b"]:
            v = 1.0 / v
        elif pi != j["a"]:
            raise ValueError(f"Jugement {j['a']}/{j['b']} : « plus_important » doit être a, b ou egal.")
        m[i, k], m[k, i] = v, 1.0 / v
    if np.isnan(m).any():
        manque = [(ordre[i], ordre[k]) for i in range(n) for k in range(i + 1, n) if np.isnan(m[i, k])]
        raise ValueError(f"Jugement(s) manquant(s) dans la matrice AHP : {manque}.")
    return m
