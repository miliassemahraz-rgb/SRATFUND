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

import numpy as np
import pandas as pd

from frstrat import mcda, targeting

CATEGORIES = ("PME", "ETI", "GE")
DIMS = ("c", "s", "r", "k")
NOMS_DIM = {"c": "catégorie d'entreprise", "s": "secteur (section NAF)", "r": "région", "k": "section × catégorie"}
COLONNES = ["dispositif_id", "dim", "cle", "montant_eur", "n_beneficiaires"]
COLONNES_ECARTES = ["option_id", "section_naf", "categorie", "motif_code", "motif", "n_entreprises", "n_dispositifs"]
MOTIFS = {"section_exclue": "Section NAF exclue", "observations_insuffisantes": "Observations insuffisantes",
          "aucun_dispositif": "Aucun dispositif accessible"}


def charger_reglages(chemin=None) -> dict:
    """Règles de ciblage par profil (mcda.yaml, `ciblage_profil`)."""
    r = dict(mcda.charger_config(chemin).get("ciblage_profil") or {})
    r["part_min"] = dict(r.get("part_min") or {})
    if set(r["part_min"]) != set(DIMS):
        raise ValueError(f"ciblage_profil.part_min doit donner un seuil pour {', '.join(DIMS)}.")
    if int(r.get("min_observations", 0)) < 3:
        raise ValueError("ciblage_profil.min_observations ne peut pas descendre sous 3 (plancher approuvé, HF-79).")
    sections_exclues(r)                      # validation
    return r


def sections_exclues(regles: dict) -> dict[str, str]:
    """Sections NAF retirées des profils clients (HF-90) : `{lettre: justification factuelle}`. Refuse une entrée sans
    lettre de section (A à U) ou sans justification."""
    out = {}
    for e in regles.get("sections_exclues") or []:
        sec, just = str(e.get("section") or "").strip().upper(), str(e.get("justification") or "").strip()
        if len(sec) != 1 or not sec.isalpha():
            raise ValueError(f"ciblage_profil.sections_exclues : section NAF invalide ({e.get('section')!r}).")
        if not just:
            raise ValueError(f"ciblage_profil.sections_exclues : la section {sec} n'a pas de justification factuelle.")
        out[sec] = just
    return out


def sections_retirees_activites(regles: dict) -> dict[str, str]:
    """Sections NAF aussi retirées de la liste « Activités à prospecter » (décision utilisateur du 21/12/2026) : par défaut
    toute section de `sections_exclues` (même raison : pas un client entreprise), sauf `retirer_des_activites: false`.
    Renvoie `{lettre: note visible}` (`note_activites` de l'entrée, sinon une note générique). P, Q, R, S, non exclues,
    n'y figurent pas."""
    out = {}
    for e in regles.get("sections_exclues") or []:
        sec = str(e.get("section") or "").strip().upper()
        if sec and e.get("retirer_des_activites", True) is not False:
            out[sec] = str(e.get("note_activites") or f"Section {sec} retirée de la liste (section NAF exclue, HF-90)").strip()
    return out


def retirer_activites(act: pd.DataFrame | None, regles: dict) -> pd.DataFrame | None:
    """Table `activites` sans les sections retirées : la section (et ses divisions) devient non recommandable, avec la note
    comme raison, puis les rangs recommandés sont renumérotés sans trou par niveau et horizon (l'ordre est conservé)."""
    retirees = sections_retirees_activites(regles)
    if act is None or not len(act) or not retirees:
        return act
    from frstrat.forecast import cells as C
    a = act.copy()
    sec = a["code"].astype(str).where(a["niveau"] == "section", a["code"].astype(str).map(C.section_naf))
    masque = sec.isin(list(retirees)) & a["niveau"].isin(["section", "division"])
    a["recommandable"] = a["recommandable"].astype(bool) & ~masque
    a.loc[masque, "raison_non_recommandable"] = sec[masque].map(retirees)
    a.loc[masque, "rang_recommande"] = np.nan
    for _, g in a[a["recommandable"] & a["rang_recommande"].notna()].groupby(["niveau", "horizon"]):
        a.loc[g.sort_values("rang_recommande", kind="stable").index, "rang_recommande"] = np.arange(1, len(g) + 1, dtype=float)
    return a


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


def calculer(aides: pd.DataFrame, ids, annees, regles: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Agrégats et observations (tables de `ecrire`), sans les écrire : permet d'écarter les profils avant le classement."""
    regles = regles or charger_reglages()
    ids = sorted(set(ids))
    return (agregats(aides, ids, list(annees), plancher=int(regles["min_observations"])),
            observations(aides, ids, list(annees)))


def profils_ecartes(profils, agr: pd.DataFrame, obs: pd.DataFrame, regles: dict) -> pd.DataFrame:
    """Profils (section, catégorie) à retirer du classement, avec le motif (HF-90) : section NAF exclue par la config ;
    profil observé sur trop peu d'entreprises (aucun chiffre) ; profil sans aucun dispositif accessible (règle HF-89).
    Le premier motif applicable est retenu, dans cet ordre. Région : toutes."""
    exclues = sections_exclues(regles)
    lignes = []
    for s, k in sorted(set((str(a), str(b)) for a, b in profils)):
        e = evaluer(agr, obs, {"section_naf": s, "categorie": k, "region_code": "*"}, regles)
        n_obs, n_disp, code, motif = int(e["n_profil"]), len(e["dispositifs"]), None, None     # informatifs pour tous les motifs
        if s in exclues:
            code, motif = "section_exclue", f"Section NAF {s} exclue des profils clients ({_approbation(regles, s)}) : {exclues[s]}"
        elif not e["suffisant"]:
            code = "observations_insuffisantes"
            motif = (f"Profil observé sur {n_obs} entreprise{'s' if n_obs > 1 else ''} distincte{'s' if n_obs > 1 else ''} "
                     f"seulement (seuil {int(regles['min_observations_profil'])}) : aucun chiffre ne peut être avancé, "
                     "donc le profil ne peut pas être une priorité.")
        elif not n_disp:
            code = "aucun_dispositif"
            motif = ("Aucun dispositif cible n'est accessible à ce profil selon la règle d'accessibilité (HF-89) : "
                     "sans dispositif à proposer, le profil ne peut pas être une priorité.")
        if code:
            lignes.append({"option_id": f"{s}|{k}", "section_naf": s, "categorie": k, "motif_code": code, "motif": motif,
                           "n_entreprises": n_obs, "n_dispositifs": n_disp})
    return pd.DataFrame(lignes, columns=COLONNES_ECARTES)


def _approbation(regles: dict, section: str) -> str:
    for e in regles.get("sections_exclues") or []:
        if str(e.get("section")).strip().upper() == section and e.get("approbation"):
            return str(e["approbation"])
    return "statut proposé"


def ecrire(aides: pd.DataFrame, ids, annees, dossier, regles: dict | None = None, tables: tuple | None = None) -> dict:
    """Écrit `ciblage_profils.parquet` et `ciblage_observations.parquet` dans `dossier` ; renvoie le résumé pour meta.json.
    `tables` : `(agregats, observations)` déjà calculés par `calculer` (évite de refaire le calcul)."""
    from pathlib import Path
    regles = regles or charger_reglages()
    annees = list(annees)
    ids = sorted(set(ids))
    agr, obs = tables if tables is not None else calculer(aides, ids, annees, regles)
    d = Path(dossier)
    agr.to_parquet(d / "ciblage_profils.parquet", index=False)
    obs.to_parquet(d / "ciblage_observations.parquet", index=False)
    return {"statut": regles.get("statut"), "fenetre": [int(annees[0]), int(annees[-1])], "n_dispositifs": len(ids),
            "part_min": regles["part_min"], "min_observations": int(regles["min_observations"]),
            "min_observations_profil": int(regles["min_observations_profil"]), "liste_courte": int(regles.get("liste_courte", 8)),
            "sections_exclues": sections_exclues(regles)}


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
