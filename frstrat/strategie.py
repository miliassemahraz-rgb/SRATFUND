"""Stratégie 2027-2029 : options multicritères, classement, feuille de route (D8, D9 ; Task 10b).

Entrées : les tables des étapes précédentes (prévisions par dispositif, par cellule, par appel à projets, scénarios) et
les indicateurs d'accessibilité calculés sur les aides. Aucune lecture de fichier ici : toutes les fonctions prennent des
`DataFrame` (`run_strategie` s'occupe des fichiers), ce qui les rend testables sur des données factices.

Trois familles d'options, classées chacune par horizon (2027, 2028, 2029) par PROMETHEE II (poids AHP), avec TOPSIS en
contrôle, les poids d'entropie en contre-vérification et la robustesse Monte Carlo :
- `dispositif` : dispositif × horizon (critères C1 à C7 ; C8 est sans objet : NA) ;
- `aap` : appel récurrent testé × année (critères C1 à C8) ;
- `profil` : section NAF × catégorie recommandables (C2 probabilité de hausse, C3 montant historique, C4 accessibilité,
  C9 part de primo-bénéficiaires ; le poids AHP de C4 est partagé à parts égales entre C4 et C9).

La feuille de route (`feuille_de_route`) est déterministe : chaque ligne s'appuie sur un chiffre du classement ou d'une
prévision, et renvoie à une fiche de justification (`fiche_id`).
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from frstrat import mcda, targeting
from frstrat.justification import fiabilite_aap, fiabilite_cellules, fiabilite_dispositifs, mention
from frstrat.mcda import ahp, entropie, promethee, robustesse, topsis

HORIZONS = (2027, 2028, 2029)
MOIS_PROXIMITE = 36          # C8 : proximité nulle à 36 mois ou plus de la date de référence
SEUIL_ECART_RANG = 10        # « à surveiller » : rang qui change de plus de 10 places dans un scénario
LIMITES = {"priorite": 10, "aap": 10, "activite": 10, "profil": 10, "surveiller": 15, "eviter": 10}
TENDANCES_BAISSE = ("baisse", "forte baisse")
CRITERE_PRIMO = {"id": "C9", "libelle": "Part de primo-bénéficiaires du profil", "sens": 1,
                 "unite": "part 0-1", "source": "frstrat.targeting.accessibilite, part_primo"}
ACTIONS = {"prioriser": "prioriser", "preparer": "préparer", "niche": "niche", "eviter": "éviter"}
NOMS_RUBRIQUES = {"priorite": "Priorités", "aap": "Appels à projets à préparer",
                  "activite": "Activités à prospecter", "profil": "Profils de clients à prospecter",
                  "surveiller": "À surveiller", "eviter": "À éviter"}


# ---------------------------------------------------------------------------------------------------------------
# Mises en forme
def eur(x) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/d"
    a = abs(x)
    if a >= 1e9:
        return f"{x / 1e9:.1f} Md€".replace(".", ",")
    if a >= 1e6:
        return f"{x / 1e6:.1f} M€".replace(".", ",")
    if a >= 1e3:
        return f"{x / 1e3:.0f} k€"
    return f"{x:.0f} €"


def pct(x, signe: bool = False) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/d"
    return (f"{100 * x:+.0f} %" if signe else f"{100 * x:.0f} %")


def _nan(x) -> bool:
    return x is None or (isinstance(x, float) and math.isnan(x)) or x is pd.NA


# ---------------------------------------------------------------------------------------------------------------
# Poids
def poids_ahp(cfg: dict) -> tuple[dict[str, float], ahp.ResultatAHP]:
    """Poids AHP par défaut (mcda.yaml) ; refus si le ratio de cohérence atteint 0,10 (ahp.poids)."""
    ids = cfg["ahp"]["ordre"]
    r = ahp.poids(ahp.matrice_depuis_jugements(ids, cfg["ahp"]["jugements"]))
    return dict(zip(ids, map(float, r.poids))), r


def criteres_profil(cfg: dict) -> tuple[list[dict], dict[str, float]]:
    """Critères et poids de départ des profils : C2, C3, C4 de mcda.yaml + C9 (primo) qui prend la moitié du poids de C4."""
    w, _ = poids_ahp(cfg)
    par_id = {c["id"]: c for c in cfg["criteres"]}
    crit = [par_id["C2"], par_id["C3"], par_id["C4"], CRITERE_PRIMO]
    poids = {"C2": w["C2"], "C3": w["C3"], "C4": w["C4"] / 2, "C9": w["C4"] / 2}
    return crit, poids


# ---------------------------------------------------------------------------------------------------------------
# Moteur : classement d'un jeu d'options
def contributions(X, poids, sens, q, p) -> np.ndarray:
    """Contribution de chaque critère au φ net PROMETHEE II (options × critères) ; la somme d'une ligne est son φ net.

    Même arithmétique que `promethee.preferences` (préférence linéaire, poids renormalisés par paire sur les critères
    présents), sans l'agréger sur les critères : φ_j(a) = moyenne_b [π_j(a, b) − π_j(b, a)] avec π_j = w_j P_j / Σ w."""
    X = np.asarray(X, dtype=float)
    w = np.asarray(poids, dtype=float)
    n = X.shape[0]
    d = (X[:, None, :] - X[None, :, :]) * np.asarray(sens, dtype=float)
    ok = ~np.isnan(d)
    d = np.where(ok, d, 0.0)
    q, p = np.asarray(q, float), np.asarray(p, float)
    larg = np.where(p > q, p - q, 1.0)
    P = np.where(d <= q, 0.0, np.where(d >= p, 1.0, (d - q) / larg))
    P = np.where(ok, P, 0.0)
    wp = (w * ok).sum(axis=2)
    with np.errstate(divide="ignore", invalid="ignore"):
        part = np.where(wp[:, :, None] > 0, P * w / wp[:, :, None], 0.0)
    idx = np.arange(n)
    part[idx, idx, :] = 0.0
    return (part.sum(axis=1) - part.sum(axis=0)) / max(n - 1, 1)


def classer(options: pd.DataFrame, criteres: list[dict], poids_depart: dict[str, float], cfg: dict) -> dict:
    """PROMETHEE II + TOPSIS + entropie + Monte Carlo sur `options` (index = identifiant unique de l'option).

    Les critères entièrement manquants sont retirés et les poids renormalisés sur les critères retenus ; une valeur
    manquante isolée neutralise le critère pour l'option (poids redistribué, voir mcda.promethee)."""
    ids = [c["id"] for c in criteres if c["id"] in options.columns and options[c["id"]].notna().any()]
    if not ids:
        raise ValueError("Aucun critère renseigné pour ces options.")
    crit = [c for c in criteres if c["id"] in ids]
    X, sens, bas, haut = targeting.table_criteres(options, crit)
    w = np.array([poids_depart[i] for i in ids], dtype=float)
    w = w / w.sum()
    w_ent = entropie.poids(X.to_numpy(), sens)
    Xn = X.to_numpy()
    q, p = promethee.seuils_defaut(Xn)
    prom = promethee.classer(Xn, w, sens, q, p)
    prom_e = promethee.classer(Xn, w_ent, sens, q, p)
    top = topsis.classer(Xn, w, sens)
    n = len(X)
    tau_pt = robustesse.kendall(prom["rang"], top["rang"]) if n > 1 else float("nan")
    tau_ae = robustesse.kendall(prom["rang"], prom_e["rang"]) if n > 1 else float("nan")
    rc = cfg["robustesse"]
    rob = robustesse.monte_carlo(bas, haut, w, sens, n=rc["tirages"], concentration=rc["concentration"],
                                 top_k=rc["top_k"], graine=rc["graine"], seuil=rc["seuil_robuste"],
                                 paliers=(rc.get("paliers") or {}).get("niveaux"),
                                 seuil_palier=(rc.get("paliers") or {}).get("seuil", rc["seuil_robuste"]))
    k = contributions(Xn, w, sens, q, p)
    table = pd.DataFrame({"phi": prom["phi"], "rang": prom["rang"], "topsis_c": top["c"], "rang_topsis": top["rang"],
                          "criteres_manquants": prom["criteres_manquants"]}, index=X.index)
    for j, cid in enumerate(ids):
        table[f"k_{cid}"] = k[:, j]
    return {"table": table, "robustesse": rob, "ids": ids, "sens": sens, "q": q, "p": p, "X": X,
            "poids_ahp": dict(zip(ids, map(float, w))), "poids_entropie": dict(zip(ids, map(float, w_ent))),
            "tau_promethee_topsis": tau_pt, "tau_ahp_entropie": tau_ae, "n_options": n}


def quadrants(croissance: pd.Series, accessibilite: pd.Series) -> pd.DataFrame:
    """Quadrant de chaque option (médianes de la croissance et de l'accessibilité) et action associée.

    Croissance et accessibilité hautes : prioriser ; croissance haute, accessibilité basse : préparer (construire
    l'accès) ; croissance basse, accessibilité haute : niche ; deux basses : éviter. NA si l'une des deux manque."""
    ok = croissance.notna() & accessibilite.notna()
    out = pd.DataFrame({"quadrant": pd.Series(pd.NA, index=croissance.index, dtype="string"),
                        "action": pd.Series(pd.NA, index=croissance.index, dtype="string")})
    if ok.sum() == 0:
        return out
    mc, ma = croissance[ok].median(), accessibilite[ok].median()
    for i in croissance.index[ok]:
        g, a = croissance[i] >= mc, accessibilite[i] >= ma
        cle, nom = {(True, True): ("prioriser", "croissance haute, accessibilité haute"),
                    (True, False): ("preparer", "croissance haute, accessibilité basse"),
                    (False, True): ("niche", "croissance basse, accessibilité haute"),
                    (False, False): ("eviter", "croissance basse, accessibilité basse")}[(bool(g), bool(a))]
        out.loc[i, "quadrant"], out.loc[i, "action"] = nom, ACTIONS[cle]
    return out


# ---------------------------------------------------------------------------------------------------------------
# Options
def _bornes(valeur, bas, haut):
    """Bornes cohérentes (bas <= valeur <= haut) ; NA si la valeur manque."""
    b = bas.where(bas.notna(), valeur)
    h = haut.where(haut.notna(), valeur)
    return np.minimum(np.minimum(b, valeur), h), np.maximum(np.maximum(h, valeur), b)


def p_hausse_famille(fc: pd.DataFrame) -> pd.DataFrame:
    """Probabilité de hausse moyenne par (famille, horizon) sur les cellules à section et catégorie connues."""
    c = fc[(fc["section_naf"] != "inconnue") & (fc["categorie"] != "inconnue")].copy()
    c["horizon"] = c["horizon"].astype(str)
    return c.groupby(["famille", "horizon"], as_index=False)[["p_hausse", "p_hausse_bas", "p_hausse_haut"]].mean()


def options_dispositifs(fd: pd.DataFrame, fc: pd.DataFrame, acc: pd.DataFrame, refs: list[dict],
                        fiab: dict, horizons=HORIZONS) -> pd.DataFrame:
    """Dispositif × horizon, testés seulement, hors `autre:<source>` (catch-all non comparable).

    `acc` : index `dispositif_id`, colonnes `indice`, `concentration_top10`, `ticket`. C2 = probabilité de hausse
    moyenne de la famille du dispositif (cellules) ; C6 = indice de fiabilité du modèle publié (identique pour tous) ;
    C8 sans objet. Bornes de C1 et C3 : fourchette conforme (C1 rapporté au même montant de base)."""
    d = fd[fd["teste"].astype(bool) & ~fd["dispositif_id"].astype(str).str.startswith("autre:")
           & fd["horizon"].isin(list(horizons)) & fd["montant_central"].notna()].copy()
    nom = {r["id"]: r["nom"] for r in refs}
    fam = {r["id"]: r["famille"] for r in refs}
    d["famille"] = d["dispositif_id"].map(fam)
    d["libelle"] = d["dispositif_id"].map(nom).fillna(d["dispositif_id"])
    base = d["montant_central"] / (1.0 + d["croissance"])
    d["C1"] = d["croissance"]
    d["C1_bas"], d["C1_haut"] = _bornes(d["C1"], d["montant_bas"] / base - 1.0, d["montant_haut"] / base - 1.0)
    d["C3"] = d["montant_central"]
    d["C3_bas"], d["C3_haut"] = _bornes(d["C3"], d["montant_bas"], d["montant_haut"])
    ph = p_hausse_famille(fc).rename(columns={"p_hausse": "C2", "p_hausse_bas": "C2_bas", "p_hausse_haut": "C2_haut"})
    ph = ph[ph["horizon"].isin([str(h) for h in horizons])].copy()
    ph["horizon"] = ph["horizon"].astype(int)
    d = d.merge(ph, on=["famille", "horizon"], how="left")
    d["C2_bas"], d["C2_haut"] = _bornes(d["C2"], d["C2_bas"], d["C2_haut"])
    a = acc.reindex(d["dispositif_id"])
    d["C4"], d["C5"], d["C7"] = a["indice"].to_numpy(), a["concentration_top10"].to_numpy(), a["ticket"].to_numpy()
    d["C6"] = fiab.get("indice_c6")
    d["C8"] = np.nan
    d["type"], d["option_id"] = "dispositif", d["dispositif_id"]
    cols = ["type", "horizon", "option_id", "libelle", "famille", "tendance", "modele", "teste"]
    cols += [x for x in ("croissance_reference", "confiance", "alerte_annee_en_cours", "montant_partiel_annee_en_cours")
             if x in d.columns]
    c = [f"C{i}{s}" for i in range(1, 9) for s in ("", "_bas", "_haut") if f"C{i}{s}" in d.columns]
    return d[cols + c].reset_index(drop=True)


def proximite(annee: int, mois, ref: date) -> float:
    """C8 : 1 si l'ouverture tombe dans le mois de référence, 0 à `MOIS_PROXIMITE` mois ou plus ; NA sans mois."""
    if _nan(mois):
        return float("nan")
    ecart = (int(annee) - ref.year) * 12 + (float(mois) - ref.month)
    return float(min(1.0, max(0.0, 1.0 - max(ecart, 0.0) / MOIS_PROXIMITE)))


def options_aap(faap: pd.DataFrame, acc: pd.DataFrame, modeles_aap: dict | None, ref: date,
                horizons=HORIZONS) -> pd.DataFrame:
    """Appel récurrent testé × année. C2 = `p_nouvelle_edition`, C3 = enveloppe prévue (fourchette conforme),
    C1 = croissance du dispositif rattaché, C4/C5/C7 = accessibilité et ticket du dispositif rattaché (NA sinon),
    C6 = indice de fiabilité du modèle publié pour l'origine de l'appel, C8 = proximité de la fenêtre d'ouverture."""
    d = faap[faap["teste"].astype(bool) & faap["p_nouvelle_edition"].notna() & faap["annee"].isin(list(horizons))].copy()
    if not len(d):
        return d.assign(type=[], horizon=[], option_id=[], libelle=[])
    d["horizon"] = d["annee"].astype(int)
    d["C1"] = pd.to_numeric(d["croissance_dispositif"], errors="coerce")
    d["C2"] = d["p_nouvelle_edition"]
    d["C3"] = d["enveloppe_prevue"]
    d["C3_bas"], d["C3_haut"] = _bornes(d["C3"], d["enveloppe_bas"], d["enveloppe_haut"])
    ids = d["dispositif_id"].astype("object").where(d["dispositif_id"].notna(), None)
    a = acc.reindex(ids.fillna("__aucun__"))
    d["C4"], d["C5"], d["C7"] = a["indice"].to_numpy(), a["concentration_top10"].to_numpy(), a["ticket"].to_numpy()
    indice_origine = {o: fiabilite_aap(modeles_aap, o).get("indice_c6") for o in d["origine"].dropna().unique()}
    d["C6"] = d["origine"].map(indice_origine)
    d["C8"] = [proximite(h, m, ref) for h, m in zip(d["horizon"], d["ouverture_mois_median"])]
    q1 = [proximite(h, m, ref) for h, m in zip(d["horizon"], d["ouverture_mois_q1"])]
    q3 = [proximite(h, m, ref) for h, m in zip(d["horizon"], d["ouverture_mois_q3"])]
    d["C8_bas"], d["C8_haut"] = _bornes(d["C8"], pd.Series(np.minimum(q1, q3), index=d.index),
                                        pd.Series(np.maximum(q1, q3), index=d.index))
    d["type"], d["option_id"] = "aap", d["serie"]
    d["libelle"] = d["financeur"].astype(str) + " — " + d["titre"].astype(str)
    d["tendance"] = pd.NA
    cols = ["type", "horizon", "option_id", "libelle", "famille", "origine", "modele", "teste", "financeur", "titre",
            "fenetre_ouverture", "enveloppe_prevue", "p_nouvelle_edition", "n_editions"]
    c = [f"C{i}{s}" for i in range(1, 9) for s in ("", "_bas", "_haut") if f"C{i}{s}" in d.columns]
    return d[[x for x in cols if x in d.columns] + c].reset_index(drop=True)


def options_profils(fc: pd.DataFrame, prof_acc: pd.DataFrame, horizons=HORIZONS) -> pd.DataFrame:
    """Profils (section NAF × catégorie) recommandables, par horizon. Les modalités « inconnue » sont exclues.

    C2 = probabilité de hausse moyenne des cellules du profil (pondérée par le nombre d'aides historiques), C3 = somme
    des montants de la dernière année complète, C4 et C9 = accessibilité et part de primo-bénéficiaires du profil
    (`prof_acc` : index (section_naf, categorie), colonnes `indice`, `part_primo`)."""
    c = fc[fc["recommandable"].astype(bool) & (fc["section_naf"] != "inconnue") & (fc["categorie"] != "inconnue")].copy()
    c["horizon"] = c["horizon"].astype(str)
    c = c[c["horizon"].isin([str(h) for h in horizons])]
    lignes = []
    for (s, k, h), g in c.groupby(["section_naf", "categorie", "horizon"]):
        w = g["n_aides_historique"].clip(lower=1).astype(float)
        moy = lambda col: float(np.average(g[col], weights=w))
        lignes.append({"type": "profil", "horizon": int(h), "option_id": f"{s}|{k}", "section_naf": s,
                       "categorie": k, "n_cellules": len(g),
                       "C2": moy("p_hausse"), "C2_bas": moy("p_hausse_bas"), "C2_haut": moy("p_hausse_haut"),
                       "C3": float(g["montant_derniere_annee_eur"].sum())})
    if not lignes:
        return pd.DataFrame(columns=["type", "horizon", "option_id", "libelle"])
    d = pd.DataFrame(lignes)
    d["C2_bas"], d["C2_haut"] = _bornes(d["C2"], d["C2_bas"], d["C2_haut"])
    pa = prof_acc.reindex(pd.MultiIndex.from_frame(d[["section_naf", "categorie"]]))
    d["C4"], d["C9"] = pa["indice"].to_numpy(), pa["part_primo"].to_numpy()
    d["libelle"] = d["section_naf"] + " × " + d["categorie"]
    return d


def ecarter_profils(options: dict, ecartes: pd.DataFrame | None) -> tuple[dict, pd.DataFrame]:
    """Retire du classement les profils écartés (section NAF exclue, profil non actionnable : HF-90), AVANT le classement
    multicritère et la robustesse, comme `appliquer_pertinence` pour les dispositifs hors cible. Renvoie (options filtrées,
    liste « Profils écartés » : `type`, `option_id`, `libelle`, `section_naf`, `categorie`, `motif_code`, `motif`,
    `n_entreprises`, `n_dispositifs`). L'entrée n'est pas modifiée."""
    colonnes = ["type", "option_id", "libelle", "section_naf", "categorie", "motif_code", "motif", "n_entreprises", "n_dispositifs"]
    vide = pd.DataFrame(columns=colonnes)
    o = options.get("profil")
    if o is None or not len(o) or ecartes is None or not len(ecartes):
        return dict(options), vide
    ids = set(ecartes["option_id"])
    out = dict(options)
    out["profil"] = o[~o["option_id"].isin(ids)].reset_index(drop=True)
    lib = o.drop_duplicates("option_id").set_index("option_id")["libelle"]
    liste = ecartes.copy()
    liste.insert(0, "type", "profil")
    liste["libelle"] = [lib.get(i, f"{s} × {k}") for i, s, k in zip(liste["option_id"], liste["section_naf"], liste["categorie"])]
    return out, liste[colonnes].sort_values("option_id", ignore_index=True)


# ---------------------------------------------------------------------------------------------------------------
# Classement par type et horizon
def classer_groupes(options: pd.DataFrame, criteres: list[dict], poids_depart: dict, cfg: dict) -> dict:
    """Classe chaque horizon séparément. Renvoie `{"mcda", "robustesse", "poids", "quadrants"}`.

    `mcda` : options + valeurs des critères + φ net, rang, TOPSIS, contributions `k_Cx` ; `robustesse` : P(top k),
    rangs médian et p10/p90, libellé ; `poids` : poids AHP et entropie, tau de Kendall par (type, horizon)."""
    tables, robs, poids = [], [], {}
    if not len(options):
        return {"mcda": pd.DataFrame(), "robustesse": pd.DataFrame(), "poids": poids, "details": {}}
    details = {}
    for (type_, h), g in options.groupby(["type", "horizon"], sort=True):
        g = g.set_index("option_id", drop=False)
        g.index.name = None
        r = classer(g, criteres, poids_depart, cfg)
        t = g.join(r["table"])
        t["type"] = type_
        tables.append(t.reset_index(drop=True))
        rob = r["robustesse"].copy()
        rob.insert(0, "option_id", g.index)
        rob.insert(0, "horizon", h)
        rob.insert(0, "type", type_)
        robs.append(rob.reset_index(drop=True))
        poids[f"{type_}|{int(h)}"] = {"ahp": r["poids_ahp"], "entropie": r["poids_entropie"],
                                       "tau_promethee_topsis": r["tau_promethee_topsis"],
                                       "tau_ahp_entropie": r["tau_ahp_entropie"], "n_options": r["n_options"],
                                       "criteres_utilises": r["ids"]}
        details[(type_, int(h))] = r
    return {"mcda": pd.concat(tables, ignore_index=True), "robustesse": pd.concat(robs, ignore_index=True),
            "poids": poids, "details": details}


def ajouter_quadrants(m: pd.DataFrame) -> pd.DataFrame:
    """Quadrants croissance × accessibilité pour les dispositifs (médianes par horizon)."""
    m = m.copy()
    m["quadrant"], m["action"] = pd.Series(pd.NA, index=m.index, dtype="string"), pd.Series(pd.NA, index=m.index, dtype="string")
    for h, g in m[m["type"] == "dispositif"].groupby("horizon"):
        q = quadrants(g["C1"], g["C4"])
        m.loc[g.index, "quadrant"], m.loc[g.index, "action"] = q["quadrant"], q["action"]
    return m


SCENARIO_PLF = "plf_2027"      # traité à part (HF-88) : ne compte pas dans l'écart de rang maximal des scénarios de conjoncture


def _rangs_scenario(r: dict, g: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """(rang central, rang du scénario) des options d'un groupe (type, horizon) : C1 et C3 remplacés par ceux du scénario."""
    X, ids = r["X"], r["ids"]
    w = np.array([r["poids_ahp"][i] for i in ids])
    rang_c = pd.Series(rankdata(-promethee.flux(X.to_numpy(), w, r["sens"], r["q"], r["p"]), method="min"), index=X.index)
    g = g.drop_duplicates("dispositif_id").set_index("dispositif_id").reindex(X.index)
    Xs = X.copy()
    if "C1" in ids:
        Xs["C1"] = g["croissance"].where(g["croissance"].notna(), X["C1"])
    if "C3" in ids:
        Xs["C3"] = g["montant_central"].where(g["montant_central"].notna(), X["C3"])
    rs = pd.Series(rankdata(-promethee.flux(Xs.to_numpy(), w, r["sens"], r["q"], r["p"]), method="min"), index=X.index)
    return rang_c, rs


def effet_scenario_plf(details: dict, scen: pd.DataFrame | None, m: pd.DataFrame, rob: pd.DataFrame | None, cfg: dict) -> dict | None:
    """Effet du scénario « PLF 2027 » sur le classement des dispositifs (HF-88), par horizon : rangs central et scénario de
    chaque dispositif dont le rang change, entrées et sorties du top 10, effet sur le noyau stable (palier A). Le classement
    est recalculé comme pour les autres scénarios (poids du central, C1 et C3 du scénario). None sans scénario PLF."""
    if scen is None or not len(scen) or SCENARIO_PLF not in set(scen["scenario_id"]):
        return None
    top_k = int((cfg.get("robustesse") or {}).get("top_k", 10))
    out = {}
    for (t, h), r in sorted(details.items()):
        if t != "dispositif":
            continue
        g = scen[(scen["horizon"] == h) & (scen["scenario_id"] == SCENARIO_PLF)]
        rc, rs = _rangs_scenario(r, g)
        lib = m[(m["type"] == "dispositif") & (m["horizon"] == h)].set_index("option_id")["libelle"]
        chg = [{"id": str(i), "libelle": str(lib.get(i, i)), "rang_central": int(rc[i]), "rang_plf": int(rs[i]),
                "ecart": int(rc[i] - rs[i])} for i in rc.index if rc[i] != rs[i]]
        chg.sort(key=lambda z: (-abs(z["ecart"]), z["id"]))
        t_c, t_s = set(rc.index[rc <= top_k]), set(rs.index[rs <= top_k])
        e = {"top_k": top_k, "n_options": int(len(rc)), "n_rangs_changes": len(chg), "changements": chg[:15],
             "entrees_top": sorted(str(i) for i in t_s - t_c), "sorties_top": sorted(str(i) for i in t_c - t_s),
             "top_central": [{"id": str(i), "libelle": str(lib.get(i, i)), "rang_central": int(rc[i]), "rang_plf": int(rs[i])}
                             for i in sorted(t_c | t_s, key=lambda i: (rs[i], rc[i]))]}
        if rob is not None and "palier" in rob.columns:
            niv = ((cfg.get("robustesse") or {}).get("paliers") or {}).get("niveaux") or {"A": 20}
            kA = int(niv.get("A", 20))
            a = rob[(rob["type"] == "dispositif") & (rob["horizon"] == h) & (rob["palier"] == "A")]["option_id"].astype(str)
            noy = [{"id": i, "libelle": str(lib.get(i, i)), "rang_central": int(rc[i]), "rang_plf": int(rs[i])} for i in a if i in rc.index]
            e["noyau_stable"] = {"rang_max": kA, "n": len(noy), "sortent": [x for x in noy if x["rang_plf"] > kA],
                                 "rang_change": [x for x in noy if x["rang_plf"] != x["rang_central"]]}
        out[str(int(h))] = e
    return out


def ecarts_scenarios(m: pd.DataFrame, details: dict, scen: pd.DataFrame | None) -> pd.DataFrame:
    """Pour chaque dispositif et horizon : plus grand écart de rang (en valeur absolue) dans un scénario et le scénario.

    Le classement est recalculé avec les poids et les seuils du central, C1 (croissance) et C3 (montant) étant remplacés
    par ceux du scénario ; les autres critères ne changent pas."""
    m = m.copy()
    m["ecart_rang_max"], m["scenario_ecart_max"] = np.nan, pd.Series(pd.NA, index=m.index, dtype="string")
    if scen is None or not len(scen):
        return m
    for (t, h), r in details.items():
        if t != "dispositif":
            continue
        idx = m.index[(m["type"] == "dispositif") & (m["horizon"] == h)]
        X, ids = r["X"], r["ids"]
        w = np.array([r["poids_ahp"][i] for i in ids])
        rang_c = pd.Series(rankdata(-promethee.flux(X.to_numpy(), w, r["sens"], r["q"], r["p"]), method="min"), index=X.index)
        meilleur = pd.Series(0.0, index=X.index)
        quel = pd.Series("", index=X.index, dtype=object)
        for sid, g in scen[(scen["horizon"] == h) & ~scen["scenario_id"].isin(["central", SCENARIO_PLF])].groupby("scenario_id"):
            g = g.drop_duplicates("dispositif_id").set_index("dispositif_id").reindex(X.index)
            Xs = X.copy()
            if "C1" in ids:
                Xs["C1"] = g["croissance"].where(g["croissance"].notna(), X["C1"])
            if "C3" in ids:
                Xs["C3"] = g["montant_central"].where(g["montant_central"].notna(), X["C3"])
            rs = pd.Series(rankdata(-promethee.flux(Xs.to_numpy(), w, r["sens"], r["q"], r["p"]), method="min"), index=X.index)
            ecart = (rs - rang_c).abs()
            plus = ecart > meilleur
            meilleur[plus], quel[plus] = ecart[plus], sid
        sous = m.loc[idx]
        m.loc[idx, "ecart_rang_max"] = meilleur.reindex(sous["option_id"]).to_numpy()
        m.loc[idx, "scenario_ecart_max"] = quel.reindex(sous["option_id"]).replace("", pd.NA).to_numpy()
    return m


# ---------------------------------------------------------------------------------------------------------------
# Pertinence pour les entreprises (HF-72 à HF-75)
def _entier_fr(n) -> str:
    return f"{int(n):,}".replace(",", "\u202f")


def phrase_pertinence(x, fenetre: str = "les cinq dernières années") -> str | None:
    """Phrase claire sur la part des montants versés à des entreprises (ligne de `pertinence.statuts`), None sans mesure."""
    if x is None or (hasattr(x, "empty") and x.empty):
        return None
    g = (lambda k: x.get(k)) if hasattr(x, "get") else (lambda k: x[k])
    statut, part, couv = g("statut"), g("part_entreprises"), g("couverture_type")
    motif = str(g("motif") or "")
    forcee = motif.startswith(("exclu par réglage", "inclus par réglage"))
    types = g("types_dominants")
    suite = f" Types observés : {types}." if not _nan(types) and types else ""
    if _nan(couv):
        return "Aucun montant ne permet de connaître le type de bénéficiaire : pertinence pour les entreprises non établie."
    nb_ = g("n_beneficiaires_connus")
    benef = f", {_entier_fr(nb_)} bénéficiaires identifiés" if not _nan(nb_) and nb_ else ""
    if statut == "inconnue":
        t = (f"Le type de bénéficiaire n'est connu que pour {pct(couv)} des montants de {fenetre} : pertinence pour les "
             f"entreprises non établie.{suite}")
    else:
        t = (f"Sur {fenetre}, {pct(part)} des montants à type de bénéficiaire connu vont à des entreprises "
             f"(type connu pour {pct(couv)} des montants{benef}).{suite}")
    return t + (f" Règle appliquée : {motif}." if forcee else "")


def _suffixe_pertinence(x) -> str:
    """Fragment ajouté au détail d'une ligne de la feuille de route : part d'entreprises ou avertissement."""
    st = x["statut_pertinence"] if "statut_pertinence" in x.index else None
    if _nan(st):
        return ""
    if st == "inconnue":
        c = x["couverture_type"] if "couverture_type" in x.index else None
        cv = "inconnu" if _nan(c) else f"connu pour {pct(c)} des montants seulement"
        return f" ; attention : type de bénéficiaire {cv}, pertinence pour les entreprises non établie"
    p = x["part_entreprises"] if "part_entreprises" in x.index else None
    return "" if _nan(p) else f" ; entreprises : {pct(p)} des montants à type connu"


def appliquer_pertinence(options: dict, pert: pd.DataFrame | None, pert_aap: pd.DataFrame | None
                         ) -> tuple[dict, pd.DataFrame]:
    """Retire les options « hors cible » du classement et renvoie (options filtrées, liste « Hors cible entreprises »).

    `pert` : sortie de `pertinence.statuts` (une ligne par dispositif) ; `pert_aap` : colonnes `serie`, `statut`, `motif`
    (série d'appels). Une option sans mesure reste classée, statut « inconnue ». Les options filtrées portent
    `part_entreprises`, `couverture_type`, `statut_pertinence` ; l'entrée n'est pas modifiée."""
    out, hors = dict(options), []
    cols = ["part_entreprises", "couverture_type", "n_beneficiaires_connus", "types_dominants", "statut", "motif"]
    spec = {"dispositif": pert.set_index("dispositif_id") if pert is not None and len(pert) else None,
            "aap": pert_aap.set_index("serie") if pert_aap is not None and len(pert_aap) else None}
    for t, mesures in spec.items():
        o = options.get(t)
        if o is None or not len(o):
            continue
        o = o.copy()
        m = mesures.reindex(o["option_id"]) if mesures is not None else pd.DataFrame(index=o["option_id"])
        m.index = o.index
        for c in cols:
            if c not in m.columns:
                m[c] = np.nan if c in ("part_entreprises", "couverture_type", "n_beneficiaires_connus") else pd.NA
        o["statut_pertinence"] = m["statut"].astype(object).where(m["statut"].notna(), "inconnue").to_numpy()
        for c in ("part_entreprises", "couverture_type"):
            o[c] = m[c].astype(float).to_numpy()
        h = o["statut_pertinence"] == "hors cible"
        if h.any():
            x = o[h].drop_duplicates("option_id")
            mm = m.loc[x.index]
            hors.append(pd.DataFrame({
                "type": t, "option_id": x["option_id"].to_numpy(), "libelle": x["libelle"].to_numpy(),
                "famille": x["famille"].to_numpy() if "famille" in x.columns else None,
                "statut": "hors cible", "part_entreprises": mm["part_entreprises"].astype(float).to_numpy(),
                "couverture_type": mm["couverture_type"].astype(float).to_numpy(),
                "n_beneficiaires_connus": mm["n_beneficiaires_connus"].to_numpy(),
                "types_dominants": mm["types_dominants"].to_numpy(), "motif": mm["motif"].to_numpy()}))
        out[t] = o[~h].reset_index(drop=True)
    colonnes = ["type", "option_id", "libelle", "famille", "statut", "part_entreprises", "couverture_type",
                "n_beneficiaires_connus", "types_dominants", "motif"]
    liste = pd.concat(hors, ignore_index=True) if hors else pd.DataFrame(columns=colonnes)
    return out, liste.sort_values(["type", "option_id"], ignore_index=True)[colonnes] if len(liste) else liste


# ---------------------------------------------------------------------------------------------------------------
# Feuille de route
def mention_dispositif(base: str, x, annee_base: int) -> str:
    """Mention du dispositif ; ajoute l'alerte « année en cours » (HF-27) quand la prévision est très inférieure au
    montant déjà observé de l'année en cours."""
    try:
        alerte = bool(x["alerte_annee_en_cours"]) if not _nan(x["alerte_annee_en_cours"]) else False
    except (KeyError, TypeError):
        alerte = False
    if not alerte:
        return base
    from frstrat.forecast.dispositifs import texte_alerte
    return base + " " + texte_alerte(annee_base + 1, int(x["horizon"]), float(x["C3"]), float(x["montant_partiel_annee_en_cours"]))


def _pert_val(row, col):
    if row is None or col not in row.index or _nan(row[col]):
        return None
    return float(row[col]) if col == "part_entreprises" else str(row[col])


def _ligne(annee, rubrique, rang, type_, eid, libelle, action, detail, mention_txt, row=None, rob=None, fiche=True) -> dict:
    return {"annee": int(annee), "rubrique": rubrique, "rang": int(rang), "element_type": type_, "element_id": eid,
            "libelle": libelle, "action": action, "detail": detail,
            "phi": None if row is None else float(row["phi"]),
            "rang_mcda": None if row is None else int(row["rang"]),
            "p_top_k": None if rob is None else float(rob["p_top_k"]),
            "robustesse": None if rob is None else str(rob["label"]),
            "part_entreprises": _pert_val(row, "part_entreprises"), "statut_pertinence": _pert_val(row, "statut_pertinence"),
            "fiche_id": f"{type_}|{eid}|{int(annee)}" if fiche else None, "mention": mention_txt}


def feuille_de_route(m: pd.DataFrame, rob: pd.DataFrame, act: pd.DataFrame | None, aap_present: bool,
                     mentions: dict[str, str], base_annee: int, editions_eligibles: dict | None = None,
                     horizons=HORIZONS) -> pd.DataFrame:
    """Priorités, appels à préparer, activités et profils à prospecter, éléments à surveiller et à éviter, par année.

    - priorités : les 10 dispositifs de meilleur φ net, hors tendance « baisse » avec prévision testée (ceux-là vont
      dans « à éviter »), chacun avec son label de robustesse (« robuste » si P(top 10) >= 0,7) ; une priorité
      non robuste figure aussi dans « à surveiller » ;
    - à surveiller : priorités non robustes, ou dispositifs dont le rang change de plus de 10 places dans un scénario ;
    - à éviter : forte baisse (tendance de l'horizon concerné, par rapport au niveau de référence du dispositif) d'un
      dispositif testé sans alerte, par perte de montant décroissante ;
    - appels à préparer : meilleurs φ net parmi les appels testés ; sans table `aap` publiée, une ligne
      « en attente de collecte » par année."""
    lignes = []
    if not len(m):
        m = pd.DataFrame({c: pd.Series(dtype=object) for c in ("type", "horizon", "rang", "option_id")})
    if not len(rob):
        rob = pd.DataFrame({c: pd.Series(dtype=object) for c in ("type", "horizon", "option_id", "p_top_k", "label")})
    r = rob.set_index(["type", "horizon", "option_id"])
    eligibles = editions_eligibles or {}
    for h in horizons:
        d = m[(m["type"] == "dispositif") & (m["horizon"] == h)].sort_values("rang")
        eviter_ids = set()
        if len(d):
            # « À éviter » : forte baisse seulement (une baisse modérée reste dans l'incertitude du modèle, MdAPE ~ 50 %),
            # testée, et sans alerte « année en cours » (montant déjà observé en 2026 contredisant la baisse) - HF-62.
            alerte = (d["alerte_annee_en_cours"].fillna(False).astype(bool) if "alerte_annee_en_cours" in d
                      else pd.Series(False, index=d.index))
            ev = d[(d["tendance"] == "forte baisse") & d["teste"].astype(bool) & ~alerte].copy()
            ev["perte"] = ev["C3"] / (1.0 + ev["C1"]) - ev["C3"]
            ev = ev.sort_values("perte", ascending=False)
            eviter_ids = set(ev["option_id"])
            pr = [(x, r.loc[("dispositif", h, x["option_id"])]) for _, x in d.iterrows() if x["option_id"] not in eviter_ids]
            pr = pr[:LIMITES["priorite"]]
            ids_priorites = {x["option_id"] for x, _ in pr}
            for i, (x, ro) in enumerate(pr, 1):
                acc = "n/d" if _nan(x["C4"]) else f"{x['C4']:.2f}"
                detail = (f"croissance prévue {pct(x['C1'], True)} par rapport à {base_annee}, montant prévu {eur(x['C3'])} "
                          f"[{eur(x['C3_bas'])} ; {eur(x['C3_haut'])}], accessibilité {acc}, "
                          f"probabilité d'être dans le top 10 : {ro['p_top_k']:.2f} ({ro['label']})") + _suffixe_pertinence(x)
                lignes.append(_ligne(h, "priorite", i, "dispositif", x["option_id"], x["libelle"],
                                     x["action"] if not _nan(x["action"]) else "à qualifier", detail,
                                     mention_dispositif(mentions["dispositif"], x, base_annee), x, ro))
            sur = []
            for _, x in d.iterrows():
                if x["option_id"] in eviter_ids:
                    continue
                ro = r.loc[("dispositif", h, x["option_id"])]
                raisons = []
                if x["option_id"] in ids_priorites and ro["label"] != "robuste":
                    raisons.append(f"priorité de rang {int(x['rang'])} non robuste (probabilité du top 10 : {ro['p_top_k']:.2f})")
                if not _nan(x["ecart_rang_max"]) and x["ecart_rang_max"] > SEUIL_ECART_RANG:
                    raisons.append(f"le rang change de {int(x['ecart_rang_max'])} places dans le scénario "
                                   f"« {x['scenario_ecart_max']} »")
                if raisons:
                    sur.append((x, ro, raisons))
            sur.sort(key=lambda t: (-(0 if _nan(t[0]["ecart_rang_max"]) else t[0]["ecart_rang_max"]), t[0]["rang"]))
            for i, (x, ro, raisons) in enumerate(sur[:LIMITES["surveiller"]], 1):
                lignes.append(_ligne(h, "surveiller", i, "dispositif", x["option_id"], x["libelle"], "surveiller",
                                     " ; ".join(raisons), mention_dispositif(mentions["dispositif"], x, base_annee), x, ro))
            for i, (_, x) in enumerate(ev.head(LIMITES["eviter"]).iterrows(), 1):
                # la tendance est le libellé de la croissance par rapport au niveau de référence du dispositif (HF-71) :
                # c'est ce pourcentage, et non C1 (par rapport à l'année de base), qui l'accompagne
                gr = x["croissance_reference"] if "croissance_reference" in x.index else float("nan")
                ref = (f" ({pct(gr, True)} par rapport au niveau de référence du dispositif)" if not _nan(gr) else "")
                detail = (f"tendance « {x['tendance']} »{ref}, "
                          f"perte prévue {eur(x['perte'])} sur {eur(x['C3'] - x['perte'])}") + _suffixe_pertinence(x)
                lignes.append(_ligne(h, "eviter", i, "dispositif", x["option_id"], x["libelle"], "éviter", detail,
                                     mention_dispositif(mentions["dispositif"], x, base_annee), x, r.loc[("dispositif", h, x["option_id"])]))
        # appels à projets
        a = m[(m["type"] == "aap") & (m["horizon"] == h)].sort_values("rang")
        if not aap_present:
            lignes.append(_ligne(h, "aap", 1, "aap", "en_attente", "Appels à projets : en attente de collecte",
                                 "attendre", "en attente de collecte : la table `aap` n'est pas encore publiée par la "
                                 "collecte ; aucune prévision d'appel n'est affichée",
                                 "Aucune prévision d'appel à projets affichée : la table `aap` n'est pas encore publiée "
                                 "par la collecte.", fiche=False))
        else:
            for i, (_, x) in enumerate(a.head(LIMITES["aap"]).iterrows(), 1):
                ro = r.loc[("aap", h, x["option_id"])]
                fen = x.get("fenetre_ouverture")
                elig = eligibles.get(x["option_id"])
                detail = (f"probabilité d'une nouvelle édition {pct(x['p_nouvelle_edition'])}, fenêtre "
                          f"{'n/d' if _nan(fen) else fen}, enveloppe prévue {eur(x['enveloppe_prevue'])} "
                          f"({int(x['n_editions'])} éditions observées) ; profils éligibles : "
                          f"{elig if elig else 'non renseignés par la source'}") + _suffixe_pertinence(x)
                lignes.append(_ligne(h, "aap", i, "aap", x["option_id"], x["libelle"], "préparer", detail,
                                     mentions["aap"], x, ro))
        # activités
        if act is not None and len(act):
            c = act[(act["horizon"].astype(str) == str(h)) & (act["niveau"] == "section") & act["recommandable"].astype(bool)]
            c = c.sort_values(["rang_recommande", "p_hausse"], ascending=[True, False], na_position="last")
            for i, (_, x) in enumerate(c.head(LIMITES["activite"]).iterrows(), 1):
                detail = (f"probabilité de hausse {pct(x['p_hausse'])} [{pct(x['p_hausse_bas'])} ; {pct(x['p_hausse_haut'])}], "
                          f"suggestion « {x['suggestion'] or 'aucune'} », montant {base_annee} {eur(x['montant_derniere_annee_eur'])} ; "
                          f"horizon non validé (propagation non testée)")
                lignes.append(_ligne(h, "activite", i, "activite", x["code"], x["libelle"], "prospecter", detail,
                                     mentions["activite"]))
        # profils
        p = m[(m["type"] == "profil") & (m["horizon"] == h)].sort_values("rang")
        for i, (_, x) in enumerate(p.head(LIMITES["profil"]).iterrows(), 1):
            ro = r.loc[("profil", h, x["option_id"])]
            acc = "n/d" if _nan(x["C4"]) else f"{x['C4']:.2f}"
            detail = (f"probabilité de hausse {pct(x['C2'])}, montant historique {eur(x['C3'])}, accessibilité {acc}, "
                      f"probabilité d'être dans le top 10 : {ro['p_top_k']:.2f} ; horizon non validé")
            lignes.append(_ligne(h, "profil", i, "profil", x["option_id"], x["libelle"], "prospecter", detail,
                                 mentions["profil"], x, ro))
    cols = ["annee", "rubrique", "rang", "element_type", "element_id", "libelle", "action", "detail", "phi", "rang_mcda",
            "p_top_k", "robustesse", "part_entreprises", "statut_pertinence", "fiche_id", "mention"]
    return pd.DataFrame(lignes, columns=cols)


def historique_dispositifs(aides: pd.DataFrame, annees) -> pd.DataFrame:
    """Montant total et nombre d'aides par dispositif et par année (fiche détaillée d'un dispositif) : agrégats seulement."""
    a = aides[aides["dispositif_id"].notna() & aides["annee"].isin(list(annees))]
    g = a.assign(m=pd.to_numeric(a["montant_eur"], errors="coerce")).groupby(["dispositif_id", "annee"])
    out = g.agg(montant_eur=("m", "sum"), n_aides=("m", "size")).reset_index()
    out["annee"] = out["annee"].astype(int)
    return out


RAPPEL_PALIERS = ("Les paliers complètent la règle « robuste » (probabilité d'être dans le top 10 ≥ 0,7), qui reste inchangée : "
                  "le noyau stable (palier A) n'est pas la liste des priorités robustes.")


def synthese_paliers(rob: pd.DataFrame, m: pd.DataFrame, cfg: dict) -> dict | None:
    """Paliers de priorité (HF-82) des dispositifs classés (non « hors cible »), par horizon : liste du palier A (noyau
    stable), du palier B, nombre en C. None si la table de robustesse n'a pas de colonne `palier`."""
    if rob is None or "palier" not in rob.columns:
        return None
    pal = (cfg.get("robustesse") or {}).get("paliers") or {}
    d = rob[(rob["type"] == "dispositif") & rob["palier"].notna()]
    lib = m[m["type"] == "dispositif"].set_index(["horizon", "option_id"]) if len(m) else None
    out = {}
    for h, g in d.groupby("horizon", sort=True):
        e = {"n_options": int(len(g)), "C": int((g["palier"] == "C").sum())}
        for nom in ("A", "B"):
            lignes = []
            for _, x in g[g["palier"] == nom].iterrows():
                r = lib.loc[(h, x["option_id"])] if lib is not None and (h, x["option_id"]) in lib.index else None
                lignes.append({"id": str(x["option_id"]), "libelle": None if r is None else str(r["libelle"]),
                               "rang": None if r is None else int(r["rang"]),
                               "p_top_k": float(x["p_top_k"]), **{c: float(x[c]) for c in g.columns if c.startswith("p_top_") and c != "p_top_k"}})
            e[nom] = sorted(lignes, key=lambda z: (z["rang"] is None, z["rang"] or 0))
        out[str(int(h))] = e
    return {"statut": pal.get("statut"), "seuil": pal.get("seuil"), "niveaux": pal.get("niveaux"),
            "top_k": (cfg.get("robustesse") or {}).get("top_k"), "rappel": RAPPEL_PALIERS, "par_horizon": out}


def mentions(modeles_dispositifs: dict | None, modeles_cellules: dict | None, modeles_aap: dict | None) -> dict[str, str]:
    """Libellé obligatoire par type d'élément, avec la fiabilité mesurée du modèle publié correspondant."""
    out = {}
    fd = fiabilite_dispositifs(modeles_dispositifs)
    if fd:
        out["dispositif"] = mention(fd)
    fc = fiabilite_cellules(modeles_cellules)
    if fc:
        out["profil"] = out["activite"] = mention(fc)
    fa = fiabilite_aap(modeles_aap, "catalogue")
    if fa:
        out["aap"] = mention(fa)
    return out


def mcda_complet(options: dict[str, pd.DataFrame], criteres: list[dict], poids_ahp_: dict, criteres_p: list[dict],
                 poids_p: dict, cfg: dict, scen: pd.DataFrame | None = None) -> dict:
    """Classe dispositifs et appels (critères C1-C8, poids AHP) et profils (C2, C3, C4, C9), ajoute quadrants et écarts de
    scénarios. Renvoie `{"mcda", "robustesse", "poids", "details"}`."""
    morceaux = []
    for k in ("dispositif", "aap"):
        if options.get(k) is not None and len(options[k]):
            morceaux.append(classer_groupes(options[k], criteres, poids_ahp_, cfg))
    if options.get("profil") is not None and len(options["profil"]):
        morceaux.append(classer_groupes(options["profil"], criteres_p, poids_p, cfg))
    if not morceaux:
        return {"mcda": pd.DataFrame(), "robustesse": pd.DataFrame(), "poids": {}, "details": {}}
    m = pd.concat([x["mcda"] for x in morceaux], ignore_index=True)
    rob = pd.concat([x["robustesse"] for x in morceaux], ignore_index=True)
    poids, details = {}, {}
    for x in morceaux:
        poids.update(x["poids"])
        details.update(x["details"])
    m = ajouter_quadrants(m)
    m = ecarts_scenarios(m, details, scen)
    return {"mcda": m, "robustesse": rob, "poids": poids, "details": details}


# ---------------------------------------------------------------------------------------------------------------
# Contexte et fiches de justification
def contexte(version_collecte: str | None, manifest: dict | None, modeles: dict, res: dict, fd: pd.DataFrame,
             criteres: list[dict], base_annee: int, pertinence: pd.DataFrame | None = None) -> dict:
    """Contexte commun aux fiches : version, manifeste, modèles retenus, classement et poids (voir `justification`)."""
    return {"version_collecte": version_collecte, "manifest": manifest or {},
            "modeles_dispositifs": modeles.get("dispositifs"), "modeles_cellules": modeles.get("cellules"),
            "modeles_aap": modeles.get("aap"), "mcda": res["mcda"], "robustesse": res["robustesse"],
            "poids": res["poids"], "fd": fd, "criteres": criteres, "base_annee": base_annee,
            "pertinence": pertinence}


def justifier(ctx: dict, act: pd.DataFrame | None, horizons=HORIZONS) -> dict[str, dict]:
    """Une fiche par option classée (dispositif, appel, profil) et par activité (section et division) 2027-2029.

    Clé = `<type>|<identifiant>|<horizon>`, la même que `fiche_id` dans la feuille de route."""
    from frstrat.justification import fiche
    out = {}
    m = ctx["mcda"]
    for _, x in m.iterrows():
        e = {"type": x["type"], "id": x["option_id"], "horizon": int(x["horizon"]), "libelle": x["libelle"]}
        out[f"{e['type']}|{e['id']}|{e['horizon']}"] = fiche(e, ctx)
    if act is not None and len(act):
        for _, x in act[act["horizon"].astype(str).isin([str(h) for h in horizons])].iterrows():
            e = {"type": "activite", "id": x["code"], "horizon": int(x["horizon"]), "libelle": x["libelle"]}
            out[f"activite|{e['id']}|{e['horizon']}"] = fiche(e, ctx)
    return out
