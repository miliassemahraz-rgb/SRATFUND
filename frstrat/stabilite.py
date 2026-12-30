"""Stabilité du classement d'une semaine à l'autre et variante stabilisée (HF-110, approuvée le 30/12/2026).

Mesure, entre versions hebdomadaires consécutives de `results/fr/`, le chevauchement du top 10, le tau de Kendall des
rangs, les entrées et sorties, et attribue chaque variation de score PROMETHEE II aux critères : la contribution `k_Cx`
(flux net normalisé du critère × poids) somme au score φ, donc la somme des `Δk_Cx` égale la variation de φ.

La variante (C2 lissé + hystérésis, réglages dans `config/fr/stabilite.yaml`) est calculée et affichée seulement : elle ne
remplace pas le classement publié. Seule la stabilité est mesurée ; une variante plus stable n'est pas forcément plus juste.

Écrit `stabilite.json` et `stabilite_rangs.parquet` dans le dossier de la version ; ne modifie aucun autre fichier.
Usage : `python -m frstrat.stabilite [--version AAAA-Sss] [--resultats DOSSIER]`.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from frstrat.config import CONFIG, RESULTS
from frstrat.mcda import promethee, robustesse
from frstrat.strategie import contributions

CHEMIN = CONFIG / "stabilite.yaml"
CRITERES = tuple(f"C{i}" for i in range(1, 9))
MENTION_VARIANTE = "Variante proposée, non appliquée au classement publié."
RAPPEL = ("Seule la stabilité est mesurée : il n'existe pas de vérité terrain pour 2027, et une variante plus stable "
          "n'est pas forcément plus juste.")
NOTE_INTERVALLE = ("Intervalle de rang de 10 % à 90 % du Monte Carlo publié (rang multicritère, tous dispositifs classés) ; "
                   "les tirages ne sont pas conservés, l'intervalle 5-95 % n'est donc pas disponible.")


def charger_reglages(chemin: Path | None = None) -> dict:
    with open(Path(chemin or CHEMIN), encoding="utf-8") as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------------------------------------------
# Fonctions pures
def chevauchement(a, b, k: int = 10) -> float:
    """Nombre de dispositifs communs aux deux listes, rapporté à `k`."""
    return len(set(a) & set(b)) / k


def tau_communs(r1: pd.Series, r2: pd.Series) -> tuple[float | None, int]:
    """(tau de Kendall, effectif) sur les options présentes dans les deux classements (index = identifiant)."""
    ids = r1.index.intersection(r2.index)
    if len(ids) < 2:
        return None, len(ids)
    return robustesse.kendall(r1.loc[ids], r2.loc[ids]), len(ids)


def c2_lisse(historique: list[pd.Series], fenetre: int = 4) -> tuple[pd.Series, pd.Series]:
    """(C2 lissé, nombre de versions comptées) pour les options de la DERNIÈRE série de `historique` (ordre chronologique).

    Moyenne sur les `fenetre` dernières versions ; une option absente d'une version (ou sans valeur) n'y est pas comptée."""
    ids = historique[-1].index
    t = pd.concat([s.reindex(ids) for s in historique[-fenetre:]], axis=1)
    return t.mean(axis=1), t.notna().sum(axis=1)


def hysteresis(rangs: pd.Series, precedent, k: int = 10, entree: int = 10, maintien: int = 12) -> list:
    """Top `k` stabilisé, trié par rang. `rangs` : rang stabilisé (1 = premier) par option ; `precedent` : top publié de la
    version précédente (None ou vide : simple top k).

    Les sortants maintenus (rang <= `maintien`) gardent leur place ; les nouveaux (rang <= `entree`) prennent les places
    restantes par rang ; s'il en reste, elles sont complétées par rang stabilisé. Retirer au contraire les plus mal classés
    de l'ensemble annulerait toujours l'hystérésis."""
    ordre = list(rangs.sort_values(kind="stable").index)
    precedent = set(precedent or [])
    if not precedent:
        return ordre[:k]
    garde = [i for i in ordre if i in precedent and rangs[i] <= maintien][:k]
    garde += [i for i in ordre if i not in precedent and rangs[i] <= entree][:k - len(garde)]
    for i in ordre:                                   # complément par rang stabilisé
        if len(garde) >= k:
            break
        if i not in garde:
            garde.append(i)
    return sorted(garde, key=ordre.index)


def decomposition(avant: pd.DataFrame, apres: pd.DataFrame) -> pd.DataFrame:
    """Options communes : `delta_phi` et `delta_Cx` (colonnes `phi`, `k_Cx` ; un critère absent compte 0)."""
    ids = apres.index.intersection(avant.index)
    out = pd.DataFrame({"delta_phi": apres.loc[ids, "phi"] - avant.loc[ids, "phi"]}, index=ids)
    for c in CRITERES:
        col = f"k_{c}"
        a, b = (t[col].reindex(ids).fillna(0.0) if col in t.columns else 0.0 for t in (avant, apres))
        out[f"delta_{c}"] = b - a
    return out


def parts_criteres(decompositions: list[pd.DataFrame]) -> dict[str, float]:
    """Part de chaque critère dans la somme des valeurs absolues des variations de contribution (toutes paires réunies)."""
    tot = {c: float(sum(d[f"delta_{c}"].abs().sum() for d in decompositions)) for c in CRITERES}
    s = sum(tot.values())
    return {c: v / s for c, v in tot.items() if v > 0} if s > 0 else {}


def critere_principal(ligne: pd.Series) -> str | None:
    d = ligne[[f"delta_{c}" for c in CRITERES]].astype(float).abs()
    return None if not len(d) or d.max() <= 1e-12 else str(d.idxmax())[len("delta_"):]


def eligibles(d: pd.DataFrame) -> pd.Series:
    """Dispositifs pouvant être « priorité » : même règle « à éviter » que `strategie.feuille_de_route` (HF-62)."""
    alerte = (d["alerte_annee_en_cours"].fillna(False).astype(bool) if "alerte_annee_en_cours" in d.columns
              else pd.Series(False, index=d.index))
    return ~((d["tendance"] == "forte baisse") & d["teste"].astype(bool) & ~alerte)


# ---------------------------------------------------------------------------------------------------------------
# Lecture d'une version
def versions_disponibles(resultats: Path, jusqu_a: str | None = None) -> list[str]:
    v = sorted(p.name for p in Path(resultats).iterdir()
               if re.fullmatch(r"\d{4}-S\d{2}", p.name) and (p / "mcda.parquet").is_file()
               and (p / "feuille_de_route.parquet").is_file() and (p / "poids.json").is_file())
    return [x for x in v if jusqu_a is None or x <= jusqu_a]


def charger_version(dossier: Path, horizon: int) -> dict:
    """Dispositifs de l'horizon (index = identifiant), top publié (feuille de route), poids et robustesse."""
    m = pd.read_parquet(Path(dossier) / "mcda.parquet")
    d = m[(m["type"] == "dispositif") & (m["horizon"] == horizon)].copy()
    d.index = d["option_id"].astype(str)
    d.index.name = None
    f = pd.read_parquet(Path(dossier) / "feuille_de_route.parquet")
    top = f[(f["rubrique"] == "priorite") & (f["annee"] == horizon)].sort_values("rang")["element_id"].astype(str).tolist()
    ordre = d[eligibles(d)].sort_values("rang").index
    poids = json.loads((Path(dossier) / "poids.json").read_text(encoding="utf-8"))["par_classement"][f"dispositif|{horizon}"]
    rob = None
    chemin = Path(dossier) / "mcda_robustesse.parquet"
    if chemin.is_file():
        r = pd.read_parquet(chemin)
        r = r[(r["type"] == "dispositif") & (r["horizon"] == horizon)]
        rob = r.set_index(r["option_id"].astype(str))[["rang_p10", "rang_p90"]]
    return {"d": d, "top": top, "rangs": pd.Series(np.arange(1, len(ordre) + 1), index=ordre),
            "poids": poids, "rob": rob}


def reclasser(d: pd.DataFrame, c2: pd.Series, poids: dict) -> pd.DataFrame:
    """PROMETHEE II avec C2 remplacé : mêmes critères, poids et règle de seuils que le classement publié. Colonnes `phi`, `k_Cx`."""
    ids = poids["criteres_utilises"]
    X = d[ids].astype(float).copy()
    if "C2" in ids:
        X["C2"] = c2.reindex(d.index).astype(float)
    sens = np.array([-1 if c == "C5" else 1 for c in ids])
    w = np.array([poids["ahp"][c] for c in ids], dtype=float)
    Xn = X.to_numpy()
    q, p = promethee.seuils_defaut(Xn)
    k = contributions(Xn, w, sens, q, p)
    out = pd.DataFrame({"phi": promethee.classer(Xn, w, sens, q, p)["phi"]}, index=d.index)
    for j, c in enumerate(ids):
        out[f"k_{c}"] = k[:, j]
    return out


# ---------------------------------------------------------------------------------------------------------------
def analyser(resultats: Path, version: str, reg: dict) -> tuple[dict, pd.DataFrame]:
    """Étude pour `version` et les versions antérieures disponibles. Renvoie (contenu de stabilite.json, table des rangs)."""
    h, k = int(reg["horizon"]), int(reg["top_k"])
    versions = versions_disponibles(resultats, version)
    if version not in versions:
        raise FileNotFoundError(f"Version {version} sans classement lisible dans {resultats}.")
    V = {v: charger_version(Path(resultats) / v, h) for v in versions}
    c2: list[pd.Series] = []
    for i, v in enumerate(versions):
        x = V[v]
        c2.append(x["d"]["C2"].astype(float))
        x["c2_lisse"], x["n_c2"] = c2_lisse(c2, int(reg["lissage_versions"]))
        # contrôle : sans lissage, le recalcul doit redonner le score publié
        temoin = reclasser(x["d"], x["d"]["C2"], x["poids"])
        x["ecart_recalcul"] = float((temoin["phi"] - x["d"]["phi"]).abs().max())
        x["stab"] = reclasser(x["d"], x["c2_lisse"], x["poids"])
        ordre = x["stab"].loc[x["rangs"].index, "phi"].sort_values(ascending=False, kind="stable").index
        x["rangs_stab"] = pd.Series(np.arange(1, len(ordre) + 1), index=ordre)
        x["top_stab"] = hysteresis(x["rangs_stab"], V[versions[i - 1]]["top"] if i else None, k,
                                   int(reg["rang_entree"]), int(reg["rang_maintien"]))

    libelles: dict[str, str] = {}
    for v in versions:
        libelles.update(V[v]["d"]["libelle"].astype(str).to_dict())
    nommes = lambda ids: [{"id": i, "libelle": libelles.get(i, i)} for i in ids]      # noqa: E731

    paires, dec = [], {"publie": [], "variante": []}
    derniere_dec = None
    for a, b in zip(versions, versions[1:]):
        A, B = V[a], V[b]
        paire = {"de": a, "a": b}
        for nom, top, rangs, table in (("publie", "top", "rangs", "d"), ("variante", "top_stab", "rangs_stab", "stab")):
            d = decomposition(A[table], B[table])
            dec[nom].append(d)
            tau, n = tau_communs(A[rangs], B[rangs])
            entrees = [i for i in B[top] if i not in A[top]]
            sorties = [i for i in A[top] if i not in B[top]]
            paire[nom] = {"chevauchement": chevauchement(A[top], B[top], k), "tau": tau, "n_communs": n,
                          "n_entrees": len(entrees), "n_sorties": len(sorties),
                          "entrees": nommes(entrees), "sorties": nommes(sorties),
                          "entrees_absentes_avant": [i for i in entrees if i not in A["d"].index],
                          "parts_criteres": parts_criteres([d]),
                          "parts_criteres_entrees_sorties": parts_criteres([d[d.index.isin(entrees + sorties)]])}
            if nom == "publie":
                derniere_dec = d
        paires.append(paire)

    cur = V[version]
    prec = V[versions[-2]] if len(versions) > 1 else None
    lignes = []
    union = list(dict.fromkeys(cur["top"] + cur["top_stab"] + (prec["top"] if prec else [])))
    for i in union:
        dans = i in cur["d"].index
        ligne = {"id": i, "libelle": libelles.get(i, i),
                 "rang_publie": _rang(cur["rangs"], i), "rang_stabilise": _rang(cur["rangs_stab"], i),
                 "rang_multicritere": int(cur["d"].loc[i, "rang"]) if dans else None,
                 "top_publie": i in cur["top"], "top_variante": i in cur["top_stab"],
                 "rang_p10": None, "rang_p90": None, "rang_publie_avant": _rang(prec["rangs"], i) if prec else None,
                 "delta_score": None, "critere_principal": None}
        if cur["rob"] is not None and i in cur["rob"].index:
            ligne["rang_p10"], ligne["rang_p90"] = (float(cur["rob"].loc[i, c]) for c in ("rang_p10", "rang_p90"))
        if derniere_dec is not None and i in derniere_dec.index:
            ligne["delta_score"] = float(derniere_dec.loc[i, "delta_phi"])
            ligne["critere_principal"] = critere_principal(derniere_dec.loc[i])
        lignes.append(ligne)
    lignes.sort(key=lambda z: (not z["top_publie"], z["rang_publie"] or 10**6, z["rang_stabilise"] or 10**6))

    synthese = {"n_paires": len(paires)}
    for nom in ("publie", "variante"):
        if paires:
            synthese[nom] = {"chevauchement_moyen": float(np.mean([p[nom]["chevauchement"] for p in paires])),
                             "tau_moyen": float(np.mean([p[nom]["tau"] for p in paires if p[nom]["tau"] is not None])),
                             "parts_criteres": parts_criteres(dec[nom])}
    meta = json.loads((Path(resultats) / version / "meta.json").read_text(encoding="utf-8"))
    res = {"regle": reg["regle"], "statut": reg["statut"], "version": version, "versions": versions, "horizon": h, "top_k": k,
           "reglages": {c: reg[c] for c in ("lissage_versions", "rang_entree", "rang_maintien")},
           "phrase": phrase(synthese, k), "synthese": synthese, "paires": paires, "courant": lignes,
           "top_publie": nommes(cur["top"]), "top_variante": nommes(cur["top_stab"]),
           "n_versions_c2": int(min(len(versions), int(reg["lissage_versions"]))),
           "ecart_recalcul_max": max(V[v]["ecart_recalcul"] for v in versions),
           "mention_variante": MENTION_VARIANTE, "rappel": RAPPEL, "note_intervalle": NOTE_INTERVALLE,
           "mention": (meta.get("mentions") or {}).get("dispositif")}

    table = []
    for v in versions:
        x = V[v]
        t = pd.DataFrame(index=x["d"].index)
        t["version"], t["option_id"], t["libelle"] = v, x["d"].index, x["d"]["libelle"]
        t["eligible"] = eligibles(x["d"])
        t["rang_multicritere"] = x["d"]["rang"]
        t["rang_publie"] = x["rangs"].reindex(t.index).astype("Int64")
        t["rang_stabilise"] = x["rangs_stab"].reindex(t.index).astype("Int64")
        t["top_publie"], t["top_variante"] = t.index.isin(x["top"]), t.index.isin(x["top_stab"])
        t["phi"], t["phi_stabilise"] = x["d"]["phi"], x["stab"]["phi"]
        t["C2"], t["C2_lisse"], t["n_versions_C2"] = x["d"]["C2"], x["c2_lisse"], x["n_c2"]
        table.append(t.reset_index(drop=True))
    return res, pd.concat(table, ignore_index=True)


def _rang(s: pd.Series, i) -> int | None:
    return int(s[i]) if i in s.index else None


def _dec(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".").replace(".", ",")


def phrase(synthese: dict, k: int = 10) -> str:
    """Synthèse en une phrase (moyenne sur les paires de versions consécutives)."""
    s = synthese.get("publie")
    if not s:
        return "Une seule version hebdomadaire disponible : la stabilité ne peut pas encore être mesurée."
    parts = s["parts_criteres"]
    t = f"En moyenne, {_dec(k * s['chevauchement_moyen'])} dispositifs sur {k} restent dans le top {k} d'une semaine à l'autre"
    t += f" ; le critère C2 (probabilité de financement) explique {100 * parts.get('C2', 0):.0f} % des variations de score"
    if parts:
        premier = max(parts, key=parts.get)
        if premier != "C2":
            t += f", derrière le critère {premier} ({100 * parts[premier]:.0f} %)"
    return t + "."


def executer(dossier: Path, reglages: dict | None = None) -> Path:
    """Calcule l'étude pour le dossier de version `dossier` et y écrit `stabilite.json` et `stabilite_rangs.parquet`."""
    dossier = Path(dossier)
    res, table = analyser(dossier.parent, dossier.name, reglages or charger_reglages())
    table.to_parquet(dossier / "stabilite_rangs.parquet", index=False)
    sortie = dossier / "stabilite.json"
    sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    return sortie


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.stabilite", description="Stabilité du classement (HF-110).")
    ap.add_argument("--version", help="version des résultats (défaut : CURRENT)")
    ap.add_argument("--resultats", default=str(RESULTS))
    a = ap.parse_args(argv)
    base = Path(a.resultats)
    version = a.version or (base / "CURRENT").read_text(encoding="utf-8").strip()
    s = executer(base / version)
    res = json.loads(s.read_text(encoding="utf-8"))
    print(res["phrase"])
    for p in res["paires"]:
        for nom in ("publie", "variante"):
            x = p[nom]
            print(f"{p['de']} -> {p['a']} {nom:<8} chevauchement {x['chevauchement']:.1f} ; tau {x['tau']:.3f} "
                  f"({x['n_communs']} communs) ; entrées {x['n_entrees']} ; sorties {x['n_sorties']}")
    print(s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
