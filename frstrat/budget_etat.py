"""Crédits budgétaires de l'État par programme et rattachement aux dispositifs (HF-87, HF-88, statut proposé).

Entrée : table `budget_etat` (collecte, source `budget_etat`) ; correspondances : `config/fr/budget_programmes.yaml`.

Variation d'une année Y = crédits du PLF de Y rapportés aux crédits de la LFI de Y-1, AU SEIN D'UN MÊME PÉRIMÈTRE (on ne
compare jamais deux périmètres : `credits_programme` = crédits par programme et action ; `budget_vert` = crédits de
paiement « Crédits budgétaires » seulement ; `subventions_operateurs` = subventions de l'État aux opérateurs). Priorité des
périmètres pour une même année : crédits par programme, puis budget vert, puis subventions aux opérateurs.
Aucun jeu ouvert ne publie les crédits par programme du PLF 2027 : la variation PLF 2027 / LFI 2026 repose sur les seules
subventions aux opérateurs (proxy, à valider) ; un programme sans opérateur subventionné n'a pas de variation (manquante,
jamais zéro) ; un programme absent de la base de comparaison est « nouveau » (variation non définie).
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from frstrat.config import CONFIG

FICHIER = CONFIG / "budget_programmes.yaml"
PRIORITE = ("credits_programme", "budget_vert", "subventions_operateurs")
LIBELLE_PERIMETRE = {"credits_programme": "crédits par programme (AE et CP)",
                     "budget_vert": "budget vert (CP « Crédits budgétaires »)",
                     "subventions_operateurs": "subventions aux opérateurs (proxy)"}
_NOUVEAU = "nouveau programme : absent de la base de comparaison (ou crédits nuls), variation non définie"
COLONNES = ["programme_code", "annee", "perimetre", "etape_base", "etape_cible", "jeu", "cp_base", "cp_cible", "var_cp",
            "ae_base", "ae_cible", "var_ae", "remarque"]


def charger_correspondances(chemin: Path | None = None) -> dict[str, dict]:
    """dispositif_id -> {programmes, justification, statut} (fichier de configuration)."""
    raw = yaml.safe_load(Path(chemin or FICHIER).read_text(encoding="utf-8")) or {}
    return {k: {"programmes": [str(p) for p in (v.get("programmes") or [])], "justification": v.get("justification", ""),
                "statut": v.get("statut", "proposé")} for k, v in (raw.get("dispositifs") or {}).items()}


def _rel(base, cible) -> float:
    if base is None or cible is None or not (math.isfinite(base) and math.isfinite(cible)) or base <= 0:
        return float("nan")
    return cible / base - 1.0


def variations_programmes(b: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par (programme, année Y) : crédits de la LFI Y-1 (base) et du PLF Y (cible), mêmes périmètre et, si possible,
    même jeu ; `var_cp`, `var_ae` (NaN si non définies), `remarque` (« nouveau programme » : absent de la base)."""
    if b is None or b.empty:
        return pd.DataFrame(columns=COLONNES)
    x = b.copy()
    x["programme_code"] = x["programme_code"].astype(str)
    x["annee"] = pd.to_numeric(x["annee"], errors="coerce")
    for c in ("cp", "ae"):
        x[c] = pd.to_numeric(x[c], errors="coerce")
    agg = x.groupby(["perimetre", "jeu", "etape", "annee", "programme_code"], as_index=False)[["cp", "ae"]].sum(min_count=1)
    lignes, vus = [], set()
    for per in PRIORITE:
        a = agg[agg["perimetre"] == per]
        for y in sorted(a.loc[a["etape"] == "plf", "annee"].dropna().unique()):
            cibles = a[(a["etape"] == "plf") & (a["annee"] == y)]
            for jeu in cibles["jeu"].unique():
                base = a[(a["etape"] == "lfi") & (a["annee"] == y - 1) & (a["jeu"] == jeu)]
                if base.empty:                      # même périmètre, autre jeu (jamais un autre périmètre)
                    autres = a[(a["etape"] == "lfi") & (a["annee"] == y - 1)]
                    if autres.empty:
                        continue
                    base = autres[autres["jeu"] == autres.groupby("jeu").size().idxmax()]
                bi = base.set_index("programme_code")
                for _, r in cibles[cibles["jeu"] == jeu].iterrows():
                    p = r["programme_code"]
                    if (p, int(y)) in vus:
                        continue
                    if p in bi.index:
                        cpb, aeb = bi.at[p, "cp"], bi.at[p, "ae"]
                        rem = "" if (cpb or 0) > 0 or not (r["cp"] or 0) > 0 else _NOUVEAU
                    else:
                        cpb = aeb = float("nan")
                        rem = _NOUVEAU
                    vus.add((p, int(y)))
                    lignes.append({"programme_code": p, "annee": int(y), "perimetre": per, "etape_base": "lfi",
                                   "etape_cible": "plf", "jeu": jeu, "cp_base": cpb, "cp_cible": r["cp"],
                                   "var_cp": _rel(cpb, r["cp"]), "ae_base": aeb, "ae_cible": r["ae"],
                                   "var_ae": _rel(aeb, r["ae"] if (r["ae"] or 0) > 0 or not (r["cp"] or 0) > 0 else float("nan")), "remarque": rem})
    return pd.DataFrame(lignes, columns=COLONNES).sort_values(["programme_code", "annee"]).reset_index(drop=True)


def variations_dispositifs(v: pd.DataFrame, corr: dict[str, dict]) -> pd.DataFrame:
    """Variation par (dispositif, année) : moyenne des variations des programmes rattachés pondérée par les crédits de base
    (CP ; AE pour `var_ae`), sur les programmes dont la variation est définie ; périmètre du ou des programmes. Un dispositif sans
    programme n'a aucune ligne."""
    cols = ["dispositif_id", "annee", "programmes", "perimetre", "cp_base", "cp_cible", "var_cp", "ae_base", "ae_cible", "var_ae",
            "programmes_sans_variation"]
    out = []
    for did, e in corr.items():
        progs = [str(p) for p in e.get("programmes") or []]
        if not progs:
            continue
        sel = v[v["programme_code"].isin(progs)]
        for y, g in sel.groupby("annee"):
            ok = g[g["var_cp"].notna()]
            sans = sorted(set(progs) - set(ok["programme_code"]))
            if ok.empty and g["cp_cible"].isna().all():
                continue
            ok_ae = g[g["var_ae"].notna()]
            out.append({"dispositif_id": did, "annee": int(y), "programmes": sorted(set(g["programme_code"])),
                        "perimetre": ", ".join(sorted(set(ok["perimetre"] if len(ok) else g["perimetre"]))),
                        "cp_base": float(ok["cp_base"].sum()) if len(ok) else float("nan"),
                        "cp_cible": float(ok["cp_cible"].sum()) if len(ok) else float("nan"),
                        "var_cp": (float(ok["cp_cible"].sum() / ok["cp_base"].sum() - 1.0) if len(ok) and ok["cp_base"].sum() > 0
                                   else float("nan")),
                        "ae_base": float(ok_ae["ae_base"].sum()) if len(ok_ae) else float("nan"),
                        "ae_cible": float(ok_ae["ae_cible"].sum()) if len(ok_ae) else float("nan"),
                        "var_ae": (float(ok_ae["ae_cible"].sum() / ok_ae["ae_base"].sum() - 1.0)
                                   if len(ok_ae) and ok_ae["ae_base"].sum() > 0 else float("nan")),
                        "programmes_sans_variation": sans})
    return pd.DataFrame(out, columns=cols)


def resume(t: pd.DataFrame, corr: dict[str, dict], annee: int) -> dict[str, dict]:
    """Par dispositif rattaché : variation de l'année `annee` (CP et AE, base et cible) et historique des variations annuelles
    de CP (année -> variation). Les dispositifs sans donnée pour l'année ont des valeurs manquantes (None)."""
    res = {}
    for did, e in corr.items():
        if not e.get("programmes"):
            continue
        g = t[t["dispositif_id"] == did].set_index("annee") if len(t) else pd.DataFrame()
        cur = g.loc[annee] if len(g) and annee in g.index else None
        f = lambda c: (None if cur is None or not np.isfinite(cur[c]) else float(cur[c]))      # noqa: E731
        res[did] = {"programmes": list(e["programmes"]), "statut": e.get("statut", "proposé"),
                    "justification": e.get("justification", ""),
                    "var_cp": f("var_cp"), "var_ae": f("var_ae"), "cp_base": f("cp_base"), "cp_cible": f("cp_cible"),
                    "ae_base": f("ae_base"), "ae_cible": f("ae_cible"),
                    "perimetre": (None if cur is None else cur["perimetre"]),
                    "sans_variation": [] if cur is None else list(cur["programmes_sans_variation"]),
                    "historique": ({int(y): float(r["var_cp"]) for y, r in g.iterrows() if y < annee and np.isfinite(r["var_cp"])}
                                   if len(g) else {})}
    return res


def variation_par_annee(t: pd.DataFrame) -> pd.Series:
    """Série (dispositif_id, annee) -> variation des CP, pour les variables de modèle (`forecast.credits`)."""
    if t is None or t.empty:
        return pd.Series(dtype="float64", index=pd.MultiIndex.from_arrays([[], []], names=["dispositif_id", "annee"]))
    return t.set_index(["dispositif_id", "annee"])["var_cp"].astype(float)
