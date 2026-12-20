"""Ciblage par profil de client : quels dispositifs sont accessibles à un type d'entreprise (HF-89, proposée).

Un profil est défini par les dimensions réellement présentes dans les aides : catégorie d'entreprise (PME, ETI, GE),
section NAF et région. Pour chaque dispositif retenu, on agrège sur la fenêtre de pertinence (2021-2025) le montant et le
nombre de bénéficiaires distincts par catégorie (`c`), par section (`s`), par région (`r`) et par case section × catégorie
(`k`) ; la clé `*` donne le total de la dimension (lignes où la dimension est renseignée). Le navigateur combine ces
agrégats pour un profil choisi ; `evaluer` est la version de référence de ce calcul (testée contre le JavaScript).

Règle d'accessibilité (config `ciblage_profil` de mcda.yaml, statut proposé) : un dispositif est « accessible » au profil
si, pour chaque composante du profil (case section × catégorie quand les deux sont choisies, sinon la dimension seule ;
et la région si elle est choisie), la part de ses montants versée à cette composante atteint `part_min` et si au moins
`min_observations` bénéficiaires distincts l'ont reçue. La part d'un profil est le produit des parts de ses composantes
(région supposée indépendante de la case section × catégorie : le croisement des trois dimensions laisserait trop peu
d'observations). Un profil observé sur moins de `min_observations_profil` entreprises distinctes n'a pas de chiffres.

Aucune ligne individuelle : agrégats seulement ; une case de moins de `plancher` bénéficiaires n'est jamais publiée ;
les lignes masquées (personnes physiques, SIREN « masque ») comptent dans les montants, jamais dans les bénéficiaires.
"""
from __future__ import annotations

import re
import unicodedata

import pandas as pd

from frstrat import mcda, targeting

CATEGORIES = ("PME", "ETI", "GE")
DIMS = ("c", "s", "r", "k")
NOMS_DIM = {"c": "catégorie d'entreprise", "s": "secteur (section NAF)", "r": "région", "k": "section × catégorie"}
COLONNES = ["dispositif_id", "dim", "cle", "montant_eur", "n_beneficiaires"]


def charger_reglages(chemin=None) -> dict:
    """Règles de ciblage par profil (mcda.yaml, `ciblage_profil`)."""
    r = dict(mcda.charger_config(chemin).get("ciblage_profil") or {})
    r["part_min"] = dict(r.get("part_min") or {})
    if set(r["part_min"]) != set(DIMS):
        raise ValueError(f"ciblage_profil.part_min doit donner un seuil pour {', '.join(DIMS)}.")
    if int(r.get("min_observations", 0)) < 3:
        raise ValueError("ciblage_profil.min_observations ne peut pas descendre sous 3 (plancher approuvé, HF-79).")
    return r


def _preparer(aides: pd.DataFrame, ids, annees) -> pd.DataFrame:
    a = aides[aides["dispositif_id"].isin(list(ids)) & aides["annee"].isin(list(annees))].copy()
    a["montant_eur"] = pd.to_numeric(a["montant_eur"], errors="coerce").fillna(0.0)
    siren = a["siren"].astype("string")
    a["_reel"] = siren.notna() & (siren != "masque")
    a["c"] = a["categorie"].astype("string").where(a["categorie"].isin(CATEGORIES))
    sec = a["section_naf"] if "section_naf" in a.columns else a["naf"].map(targeting.section_naf)
    a["s"] = pd.Series(sec, index=a.index).astype("string")
    a["r"] = a["region_code"].astype("string")
    a["k"] = (a["s"] + "|" + a["c"]).astype("string")
    return a


def _par_dim(a: pd.DataFrame, groupe: list[str]) -> pd.DataFrame:
    """Montant et bénéficiaires distincts (SIREN réels) par dimension, plus la ligne de total `*` (dimension connue)."""
    lignes = []
    for dim in DIMS:
        d = a[a[dim].notna()]
        if d.empty:
            continue
        for cle_groupe, g in d.groupby(groupe + [dim], sort=True):
            lignes.append((*cle_groupe[:-1], dim, str(cle_groupe[-1]), float(g["montant_eur"].sum()),
                           int(g.loc[g["_reel"], "siren"].nunique())))
        for cle_groupe, g in (d.groupby(groupe, sort=True) if groupe else [((), d)]):
            cle_groupe = cle_groupe if isinstance(cle_groupe, tuple) else (cle_groupe,)
            lignes.append((*cle_groupe, dim, "*", float(g["montant_eur"].sum()), int(g.loc[g["_reel"], "siren"].nunique())))
    return pd.DataFrame(lignes, columns=groupe + ["dim", "cle", "montant_eur", "n_beneficiaires"])


def agregats(aides: pd.DataFrame, ids, annees, plancher: int = 0) -> pd.DataFrame:
    """Table longue `dispositif_id, dim, cle, montant_eur, n_beneficiaires` pour les dispositifs `ids` sur `annees`.

    `plancher` : une case (hors total `*`) de moins de `plancher` bénéficiaires distincts n'est pas conservée."""
    a = _preparer(aides, ids, annees)
    t = _par_dim(a, ["dispositif_id"])
    if len(t):
        t = t[(t["cle"] == "*") | (t["n_beneficiaires"] >= plancher)]
    return t.reset_index(drop=True)[COLONNES]


def observations(aides: pd.DataFrame, ids, annees) -> pd.DataFrame:
    """Entreprises distinctes (SIREN réels) par dimension et clé, tous dispositifs retenus confondus : table
    `dim, cle, n_entreprises`. Un SIREN vu dans deux dispositifs n'est compté qu'une fois."""
    a = _preparer(aides, ids, annees)
    t = _par_dim(a.assign(_g="tous"), ["_g"]).drop(columns=["_g", "montant_eur"])
    return t.rename(columns={"n_beneficiaires": "n_entreprises"}).reset_index(drop=True)


def composantes(profil: dict) -> list[tuple[str, str]]:
    """Composantes testées d'un profil : [(dimension, clé)]. Refuse un profil sans aucune dimension choisie."""
    s, k, r = (profil.get(x, "*") or "*" for x in ("section_naf", "categorie", "region_code"))
    out = []
    if s != "*" and k != "*":
        out.append(("k", f"{s}|{k}"))
    elif s != "*":
        out.append(("s", s))
    elif k != "*":
        out.append(("c", k))
    if r != "*":
        out.append(("r", r))
    if not out:
        raise ValueError("Profil sans dimension : choisir au moins une catégorie, un secteur ou une région.")
    return out


def evaluer(agr: pd.DataFrame, obs: pd.DataFrame, profil: dict, regles: dict) -> dict:
    """Référence du calcul de la page : `suffisant` (assez d'entreprises observées), `n_profil` (entreprises distinctes
    observées sur la composante la moins fournie) et `dispositifs` accessibles `{id, part, n}` (tri par part décroissante)."""
    comps = composantes(profil)
    o = obs.set_index(["dim", "cle"])["n_entreprises"]
    n_profil = min((int(o.get(c, 0)) for c in comps), default=0)
    res = {"composantes": comps, "n_profil": n_profil, "suffisant": n_profil >= int(regles["min_observations_profil"]),
           "dispositifs": []}
    if not res["suffisant"]:
        return res
    idx = agr.set_index(["dispositif_id", "dim", "cle"])
    lignes = []
    for did in sorted(agr["dispositif_id"].unique()):
        part, n_min, ok = 1.0, None, True
        for dim, cle in comps:
            if (did, dim, cle) not in idx.index or (did, dim, "*") not in idx.index:
                ok = False
                break
            x, tot = idx.loc[(did, dim, cle)], idx.loc[(did, dim, "*")]
            p = float(x["montant_eur"]) / float(tot["montant_eur"]) if float(tot["montant_eur"]) > 0 else 0.0
            n = int(x["n_beneficiaires"])
            if p < float(regles["part_min"][dim]) or n < int(regles["min_observations"]):
                ok = False
                break
            part *= p
            n_min = n if n_min is None else min(n_min, n)
        if ok:
            lignes.append({"id": did, "part": part, "n": n_min})
    res["dispositifs"] = sorted(lignes, key=lambda z: (-z["part"], z["id"]))
    return res


def ecrire(aides: pd.DataFrame, ids, annees, dossier, regles: dict | None = None) -> dict:
    """Écrit `ciblage_profils.parquet` et `ciblage_observations.parquet` dans `dossier` ; renvoie le résumé pour meta.json."""
    from pathlib import Path
    regles = regles or charger_reglages()
    annees = list(annees)
    ids = sorted(set(ids))
    agr = agregats(aides, ids, annees, plancher=int(regles["min_observations"]))
    obs = observations(aides, ids, annees)
    d = Path(dossier)
    agr.to_parquet(d / "ciblage_profils.parquet", index=False)
    obs.to_parquet(d / "ciblage_observations.parquet", index=False)
    return {"statut": regles.get("statut"), "fenetre": [int(annees[0]), int(annees[-1])], "n_dispositifs": len(ids),
            "part_min": regles["part_min"], "min_observations": int(regles["min_observations"]),
            "min_observations_profil": int(regles["min_observations_profil"]), "liste_courte": int(regles.get("liste_courte", 8))}


# ---------------------------------------------------------------------------------------------------------------
# Tailles d'entreprise visées par un appel (texte `beneficiaires_cibles` de la source)
def _norm(t) -> str:
    t = unicodedata.normalize("NFD", str(t).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


MOTS_TAILLE = {"PME": (r"\bpme\b", r"\btpe\b", r"\bmicro", r"start-?up", r"jeune entreprise", r"createur d'entreprise"),
               "ETI": (r"\beti\b", r"taille intermediaire"),
               "GE": (r"grandes? entreprises?", r"grands? groupes?", r"\bge\b")}


def tailles_visees(texte) -> list[str]:
    """Catégories d'entreprise citées par `beneficiaires_cibles` (PME, ETI, GE) ; liste vide si aucune taille n'est
    précisée (l'appel est alors compatible avec toutes les tailles, sans que la source le garantisse)."""
    if texte is None or (not isinstance(texte, str) and pd.isna(texte)) or not str(texte).strip():
        return []
    t = _norm(texte)
    return [k for k in CATEGORIES if any(re.search(m, t) for m in MOTS_TAILLE[k])]
