"""Sélection du modèle publié pour une cible (avenant v2, décisions D3 et D4).

Règle : parmi les candidats mesurés au test glissant **causal** (chaque origine réglée seulement sur les précédentes),
on retient celui qui a la meilleure métrique principale, **à condition qu'il batte strictement la meilleure
référence naïve** ; sinon la meilleure référence est publiée et la raison le dit. Un empilement (*stacking*) n'est
retenu que s'il bat aussi le meilleur modèle seul. Les égalités vont au modèle le plus simple (ordre de `simplicite`).

Entrée : `candidats = {nom: {"metriques": {metrique: valeur, ...}, "famille": "reference" | "modele" | "empilement"}}`.
Une métrique NaN ou absente exclut le candidat.
"""
from __future__ import annotations

import math

# Métriques dont la plus petite valeur est la meilleure.
PLUS_PETIT_MEILLEUR = {"mase": True, "mdape": True, "brier": True, "ece": True, "auc": False, "spearman": False,
                       "precision_top10": False}


def _valeur(c: dict, metrique: str) -> float | None:
    v = (c.get("metriques") or {}).get(metrique)
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _meilleur(noms: list[str], candidats: dict, metrique: str, simplicite: list[str]) -> str | None:
    petit = PLUS_PETIT_MEILLEUR.get(metrique, True)
    ok = [(n, _valeur(candidats[n], metrique)) for n in noms]
    ok = [(n, v) for n, v in ok if v is not None]
    if not ok:
        return None
    rang = {n: i for i, n in enumerate(simplicite)}
    ok.sort(key=lambda nv: ((nv[1] if petit else -nv[1]), rang.get(nv[0], len(rang))))
    return ok[0][0]


def _bat(a: float, b: float, metrique: str) -> bool:
    return a < b if PLUS_PETIT_MEILLEUR.get(metrique, True) else a > b


def choisir(candidats: dict, metrique: str, simplicite: list[str] | None = None) -> dict:
    """Choisit le modèle publié. Renvoie {"retenu", "metrique", "valeur", "reference", "valeur_reference",
    "bat_reference", "raison", "classement": [(nom, valeur), ...]}."""
    simplicite = list(simplicite or [])
    refs = [n for n, c in candidats.items() if c.get("famille") == "reference"]
    modeles = [n for n, c in candidats.items() if c.get("famille") == "modele"]
    empil = [n for n, c in candidats.items() if c.get("famille") == "empilement"]
    ref = _meilleur(refs, candidats, metrique, simplicite)
    if ref is None:
        raise ValueError("aucune référence naïve mesurée : impossible d'appliquer la règle D3")
    v_ref = _valeur(candidats[ref], metrique)
    seul = _meilleur(modeles, candidats, metrique, simplicite)
    retenu, raison = ref, None
    if seul is not None and _bat(_valeur(candidats[seul], metrique), v_ref, metrique):
        retenu = seul
        raison = (f"{seul} bat la meilleure référence naïve ({ref}) sur {metrique} : "
                  f"{_valeur(candidats[seul], metrique):.3f} contre {v_ref:.3f}")
        emp = _meilleur(empil, candidats, metrique, simplicite)
        if emp is not None and _bat(_valeur(candidats[emp], metrique), _valeur(candidats[seul], metrique), metrique):
            retenu = emp
            raison = (f"l'empilement {emp} bat le meilleur modèle seul ({seul}) et la référence ({ref}) sur "
                      f"{metrique} : {_valeur(candidats[emp], metrique):.3f}")
    else:
        meilleur_txt = (f"le meilleur modèle ({seul} : {_valeur(candidats[seul], metrique):.3f})" if seul
                        else "aucun modèle mesuré")
        raison = (f"{meilleur_txt} ne bat pas la référence naïve {ref} ({v_ref:.3f}) sur {metrique} : "
                  f"la référence est publiée (règle D3)")
    petit = PLUS_PETIT_MEILLEUR.get(metrique, True)
    classement = sorted(((n, _valeur(c, metrique)) for n, c in candidats.items() if _valeur(c, metrique) is not None),
                        key=lambda nv: nv[1] if petit else -nv[1])
    return {"retenu": retenu, "metrique": metrique, "valeur": _valeur(candidats[retenu], metrique),
            "reference": ref, "valeur_reference": v_ref, "bat_reference": retenu != ref, "raison": raison,
            "classement": classement}
