"""Candidats de classification des cellules, test glissant causal, choix et prévisions (Task 8b ; HF-28).

Candidats pour chaque cible binaire (`y_finance`, `y_hausse`) :
- `frequence` (référence naïve) : fréquence historique de la cellule (périodes depuis sa première aide), à défaut
  celle de la famille ;
- `logit` : régression logistique L2 (pénalité par défaut de scikit-learn), `C` choisi par validation croisée temporelle sur les périodes (grille
  [0,01 ; 0,1 ; 1 ; 10]), `class_weight="balanced"`, variables continues standardisées, probabilités calibrées ;
- `gbm_clf` : `HistGradientBoostingClassifier` (profondeur <= 3, >= 10 exemples par feuille, graine fixe), calibré.

Test passé : apprentissage sur les cibles <= 2024-S2, évaluation sur 2025-S1 et 2025-S2 (2026 est incomplète).
Choix : `selection.choisir(..., "brier")` : un modèle n'est publié que s'il bat la fréquence historique (règle D3).
Prévisions : semestre par semestre depuis la dernière période complète, variables retardées remplacées par leur
espérance sous la probabilité prédite ; probabilité annuelle = 1 − Π(1 − p_semestre) ; intervalle par bootstrap.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from frstrat.forecast import calibration, correlations, selection
from frstrat.forecast.backtest import auc, metriques_proba
from frstrat.forecast.cells import (VARIABLES_CONTINUES, _pente, colonnes_variables, idx_de_date, idx_depuis_texte,
                                    periodes_horizons, texte_periode)

# scikit-learn 1.10 annonce le remplacement de `C` par `alpha` = 1/C (1.14) ; `C` reste valable sur les versions antérieures.
warnings.filterwarnings("ignore", message=".*'C' was deprecated.*", category=FutureWarning)

CIBLES = ("y_finance", "y_hausse")
CLES = ["famille", "section_naf", "categorie"]
SIMPLICITE = ["frequence", "logit", "gbm_clf"]


def proba_annuelle(p_semestres) -> float:
    """Probabilité d'au moins un succès sur plusieurs semestres : 1 − Π(1 − p). 0,5 et 0,5 → 0,75."""
    p = np.clip(np.asarray(p_semestres, float), 0.0, 1.0)
    return float(1.0 - np.prod(1.0 - p))


# ---------------------------------------------------------------------------------------------------------------
# Modèles

class ModeleFrequence:
    """Fréquence historique de la cellule (lignes où la cellule est active), puis de la famille, puis globale."""
    nom = "frequence"
    variables: list[str] = []
    calibration = "aucune"

    def fit(self, df: pd.DataFrame, cible: str):
        d = df[df[cible].notna()]
        self.global_ = float(d[cible].mean()) if len(d) else 0.0
        self.famille_ = d.groupby("famille")[cible].mean()
        act = d[d["actif"].astype(bool)]
        self.cellule_ = act.groupby(CLES)[cible].mean()
        return self

    def predire(self, df: pd.DataFrame) -> np.ndarray:
        idx = pd.MultiIndex.from_frame(df[CLES])
        p = pd.Series(self.cellule_.reindex(idx).to_numpy(), index=df.index)
        fam = df["famille"].map(self.famille_)
        return p.fillna(fam).fillna(self.global_).to_numpy(float)


class ModeleConstant:
    """Cas dégénéré : une seule classe à l'apprentissage."""
    variables: list[str] = []
    calibration = "aucune"

    def __init__(self, p: float, nom: str):
        self.p, self.nom = p, nom

    def predire(self, df):
        return np.full(len(df), self.p)


class Modele:
    def __init__(self, nom, variables, estimateur, methode, C=None):
        self.nom, self.variables, self.estimateur, self.calibration, self.C = nom, list(variables), estimateur, methode, C

    def predire(self, df: pd.DataFrame) -> np.ndarray:
        p = self.estimateur.predict_proba(df[self.variables].astype(float))[:, 1]
        return np.clip(p, 0.0, 1.0)


def _logit(C: float, variables: list[str]) -> Pipeline:
    cont = [v for v in variables if v in VARIABLES_CONTINUES]
    pre = ColumnTransformer([("c", Pipeline([("imp", SimpleImputer(strategy="median", keep_empty_features=True)),
                                             ("sc", StandardScaler())]), cont)],
                            remainder="passthrough", verbose_feature_names_out=False)
    try:  # scikit-learn >= 1.10 : `alpha = 1/C` (même modèle, sans l'avertissement d'obsolescence)
        lr = LogisticRegression(alpha=1.0 / C, class_weight="balanced", max_iter=2000)
    except TypeError:
        lr = LogisticRegression(C=C, class_weight="balanced", max_iter=2000)
    return Pipeline([("pre", pre), ("lr", lr)])


def _gbm(variables: list[str], par: dict) -> HistGradientBoostingClassifier:
    g = par["gbm"]
    return HistGradientBoostingClassifier(max_depth=min(int(g["max_depth"]), 3),
                                          min_samples_leaf=max(int(g["min_samples_leaf"]), 10),
                                          max_iter=int(g["max_iter"]), learning_rate=float(g["learning_rate"]),
                                          random_state=int(g["random_state"]))


def regler_C(X: pd.DataFrame, y, periodes, variables: list[str], par: dict) -> tuple[float, list[dict]]:
    """`C` par validation croisée temporelle sur les périodes (AUC moyenne des plis, égalité → C le plus petit)."""
    y = np.asarray(y)
    plis = calibration.splits_par_periode(periodes, par["logit"]["n_splits"])
    table = []
    for C in par["logit"]["C_grille"]:
        sc = []
        for tr, te in plis:
            if len(np.unique(y[tr])) < 2 or len(np.unique(y[te])) < 2:
                continue
            m = _logit(C, variables).fit(X.iloc[tr], y[tr])
            sc.append(auc(y[te], m.predict_proba(X.iloc[te])[:, 1]))
        table.append({"C": C, "auc_cv": float(np.mean(sc)) if sc else float("nan"), "plis": len(sc)})
    ok = [t for t in table if not np.isnan(t["auc_cv"])]
    if not ok:
        return 1.0, table
    return min(ok, key=lambda t: (-round(t["auc_cv"], 12), t["C"]))["C"], table


def _estimateur(nom: str, variables: list[str], par: dict, C: float | None):
    if nom == "logit":
        return _logit(C, variables)
    if nom == "gbm_clf":
        return _gbm(variables, par)
    raise ValueError(f"candidat inconnu : {nom}")


def _ajuster_estimateur(est, X, y, per, calibrer: bool, par: dict):
    if calibrer:
        return calibration.calibrer(est, X, y, per, n_splits=par["calibration"]["n_splits"],
                                    seuil_isotone=par["calibration"]["seuil_isotone"])
    return est.fit(X, y), "aucune"


def choisir_calibration(est, X, y, per, par: dict) -> dict:
    """Version brute ou calibrée au meilleur Brier sur la **dernière période de l'apprentissage** (validation interne,
    jamais le test) : les deux versions sont ajustées sur les périodes antérieures. Égalité ou validation impossible
    (une seule classe) : version calibrée, par défaut."""
    y, per = np.asarray(y), np.asarray(per)
    val = per == per.max()
    app = ~val
    if app.sum() == 0 or len(np.unique(y[app])) < 2 or len(np.unique(y[val])) < 2:
        return {"choix": "calibre", "brier_brut": None, "brier_calibre": None,
                "raison": "validation interne impossible (une seule classe) : version calibrée par défaut"}
    brut = clone(est).fit(X.iloc[np.flatnonzero(app)], y[app])
    cal, meth = calibration.calibrer(est, X.iloc[np.flatnonzero(app)], y[app], per[app], n_splits=par["calibration"]["n_splits"],
                                     seuil_isotone=par["calibration"]["seuil_isotone"])
    b_brut = float(np.mean((brut.predict_proba(X.iloc[np.flatnonzero(val)])[:, 1] - y[val]) ** 2))
    b_cal = float(np.mean((cal.predict_proba(X.iloc[np.flatnonzero(val)])[:, 1] - y[val]) ** 2))
    if meth == "aucune" or not b_cal < b_brut:
        choix = "brut"
        raison = (f"Brier de validation interne (dernière période d'apprentissage) : brut {b_brut:.3f} <= calibré "
                  f"{b_cal:.3f}" if meth != "aucune" else "calibrage impossible sur l'apprentissage interne")
    else:
        choix = "calibre"
        raison = f"Brier de validation interne : calibré {b_cal:.3f} < brut {b_brut:.3f} ({meth})"
    return {"choix": choix, "brier_brut": b_brut, "brier_calibre": b_cal, "raison": raison}


def ajuster(nom: str, train: pd.DataFrame, cible: str, variables: list[str], par: dict, *, C: float | None = None,
            calibrer: bool | str = "auto"):
    """Ajuste un candidat sur `train` (lignes à cible connue). `calibrer` : True, False ou « auto » (choix brut ou
    calibré par validation interne, voir `choisir_calibration`)."""
    d = train[train[cible].notna()]
    y = d[cible].to_numpy(int)
    if nom == "frequence":
        return ModeleFrequence().fit(d, cible)
    if len(np.unique(y)) < 2:
        return ModeleConstant(float(y.mean()) if len(y) else 0.0, nom)
    X, per = d[variables].astype(float), d["cible_idx"].to_numpy()
    if nom == "logit" and C is None:
        C, _ = regler_C(X, y, per, variables, par)
    est = _estimateur(nom, variables, par, C)
    choix = None
    if calibrer == "auto":
        choix = choisir_calibration(est, X, y, per, par)
        calibrer = choix["choix"] == "calibre"
    m, meth = _ajuster_estimateur(est, X, y, per, bool(calibrer), par)
    mod = Modele(nom, variables, m, meth, C)
    mod.choix_calibration = choix or {"choix": "calibre" if calibrer else "brut", "raison": "imposé"}
    return mod


# ---------------------------------------------------------------------------------------------------------------
# Métriques, explications

def _precision_top(y, p, k=20) -> float:
    if len(y) < k:
        return float("nan")
    return float(np.mean(np.asarray(y)[np.argsort(-np.asarray(p), kind="stable")[:k]]))


def _mesures(y, p) -> dict:
    m = metriques_proba(y, p)
    return {**m, "n": int(len(y)), "taux_positifs": float(np.mean(y)), "precision_top20": _precision_top(y, p)}


def rapports_de_cotes(train: pd.DataFrame, cible: str, variables: list[str], C: float, par: dict) -> pd.DataFrame:
    """Rapport de cotes par variable (par écart-type pour les continues, présence pour les indicatrices) et
    intervalle à 95 % par bootstrap des lignes (tirages de `bootstrap.n`)."""
    d = train[train[cible].notna()]
    y = d[cible].to_numpy(int)
    X = d[variables].astype(float)

    def coefs(idx):
        m = _logit(C, variables).fit(X.iloc[idx], y[idx])
        return m.named_steps["pre"].get_feature_names_out(), m.named_steps["lr"].coef_[0]
    noms, c0 = coefs(np.arange(len(d)))
    rng = np.random.default_rng(par["bootstrap"]["graine"])
    tirages = []
    for _ in range(par["bootstrap"]["n"]):
        idx = rng.integers(0, len(d), len(d))
        if len(np.unique(y[idx])) < 2:
            continue
        n2, c = coefs(idx)
        tirages.append(pd.Series(c, index=n2).reindex(noms).to_numpy())
    T = np.exp(np.array(tirages)) if tirages else np.full((1, len(noms)), np.nan)
    return pd.DataFrame({"variable": noms, "rapport_cotes": np.exp(c0), "ic_bas": np.nanpercentile(T, 2.5, axis=0),
                         "ic_haut": np.nanpercentile(T, 97.5, axis=0)}).sort_values(
        "rapport_cotes", key=lambda s: -np.abs(np.log(s)), kind="stable").reset_index(drop=True)


def importance_permutation(modele, test: pd.DataFrame, cible: str, n_rep: int = 20, graine: int = 0) -> pd.DataFrame:
    """Baisse d'AUC quand on permute une variable sur le jeu de test (modèle ajusté sur l'apprentissage)."""
    y = test[cible].to_numpy(int)
    base = auc(y, modele.predire(test))
    rng = np.random.default_rng(graine)
    lignes = []
    for v in modele.variables:
        baisses = []
        for _ in range(n_rep):
            t = test.copy()
            t[v] = rng.permutation(t[v].to_numpy())
            baisses.append(base - auc(y, modele.predire(t)))
        lignes.append({"variable": v, "baisse_auc": float(np.mean(baisses)), "ecart_type": float(np.std(baisses))})
    return pd.DataFrame(lignes).sort_values("baisse_auc", ascending=False).reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------------------
# Test passé

def evaluer(cells: pd.DataFrame, cible: str, par: dict) -> dict:
    """Test glissant causal d'une cible : apprentissage sur les cibles <= `fin_apprentissage_test`, évaluation sur
    `periodes_test`. Renvoie candidats (métriques), choix, variables, explications et modèles ajustés."""
    fin_app = idx_depuis_texte(par["fin_apprentissage_test"])
    cibles_test = [idx_depuis_texte(p) for p in par["periodes_test"]]
    d = cells[cells[cible].notna()]
    train = d[d["cible_idx"] <= fin_app]
    test = d[d["cible_idx"].isin(cibles_test)]
    out = {"cible": cible, "n_apprentissage": int(len(train)), "n_test": int(len(test)),
           "periodes_apprentissage": int(train["cible_idx"].nunique()), "periodes_test": sorted(set(test["periode_cible"])),
           "taux_positifs_apprentissage": float(train[cible].mean()) if len(train) else None}
    if len(train) == 0 or len(test) == 0 or test[cible].nunique() < 2:
        out["erreur"] = "apprentissage ou test vide, ou une seule classe au test"
        return out
    variables, tab = correlations.select(train, cible, par["selection"])
    out["variables_retenues"], out["tableau_correlations"] = variables, tab
    y = test[cible].to_numpy(int)
    modeles = {"frequence": ajuster("frequence", train, cible, variables, par)}
    X, per, yt = train[variables].astype(float), train["cible_idx"].to_numpy(), train[cible].to_numpy(int)
    C, table_C = regler_C(X, yt, per, variables, par)
    out["reglage_C"] = {"C": C, "grille": table_C}
    modeles["logit"] = ajuster("logit", train, cible, variables, par, C=C)
    modeles["gbm_clf"] = ajuster("gbm_clf", train, cible, variables, par)
    out["calibration_choix"] = {n: modeles[n].choix_calibration for n in ("logit", "gbm_clf")}
    brut = {"logit_brut": ajuster("logit", train, cible, variables, par, C=C, calibrer=False),
            "gbm_clf_brut": ajuster("gbm_clf", train, cible, variables, par, calibrer=False),
            "logit_calibre": ajuster("logit", train, cible, variables, par, C=C, calibrer=True),
            "gbm_clf_calibre": ajuster("gbm_clf", train, cible, variables, par, calibrer=True)}
    cand = {}
    for nom, m in {**modeles, **brut}.items():
        p = m.predire(test)
        fam = "reference" if nom == "frequence" else ("modele" if nom in modeles else "diagnostic")
        cand[nom] = {"famille": fam, "metriques": _mesures(y, p), "calibration_methode": m.calibration,
                     "version": getattr(m, "choix_calibration", {}).get("choix") if nom in modeles else nom.split("_")[-1]}
    out["candidats"] = cand
    out["choix"] = selection.choisir(cand, "brier", SIMPLICITE)
    out["modeles"] = modeles
    out["odds_ratios"] = rapports_de_cotes(train, cible, variables, C, par)
    out["permutation_gbm"] = importance_permutation(modeles["gbm_clf"], test, cible)
    # AUC par période cible (stabilité)
    out["par_periode"] = {p: {nom: _mesures(g[cible].to_numpy(int), m.predire(g))["auc"]
                              for nom, m in modeles.items()} for p, g in test.groupby("periode_cible")
                          if g[cible].nunique() == 2}
    return out


# ---------------------------------------------------------------------------------------------------------------
# Propagation vers les horizons

def esperances(train: pd.DataFrame) -> pd.DataFrame:
    """Par cellule (ordre de `cellules`) : espérance de log1p(n) et log1p(montant) de la période suivante, selon que
    la cellule est financée (y_finance = 1) ou non ; repli sur la famille puis sur l'ensemble."""
    d = train[train["y_finance"].notna()].copy()
    d["ln"], d["lm"] = np.log1p(d["n_cible"]), np.log1p(d["montant_cible"])
    d["y"] = d["y_finance"].astype(int)
    glob = d.groupby("y")[["ln", "lm"]].mean()
    fam = d.groupby(["famille", "y"])[["ln", "lm"]].mean()
    cel = d.groupby(CLES + ["y"])[["ln", "lm"]].mean()
    return cel, fam, glob


def _esp_pour(base: pd.DataFrame, esp) -> pd.DataFrame:
    cel, fam, glob = esp
    out = {}
    for y, suf in ((1, "pos"), (0, "neg")):
        for col, nom in (("ln", "n"), ("lm", "m")):
            idx = pd.MultiIndex.from_frame(base[CLES].assign(y=y))
            v = pd.Series(cel[col].reindex(idx).to_numpy(), index=base.index)
            f = base["famille"].map(lambda x: fam[col].get((x, y), np.nan))
            g = glob[col].get(y, 0.0)
            out[f"mu_{suf}_{nom}"] = v.fillna(f).fillna(g).to_numpy(float)
    return pd.DataFrame(out, index=base.index)


def propager(modeles: dict, base: pd.DataFrame, esp, fin: int, derniere_cible: int) -> dict:
    """Probabilités par semestre cible de `fin+1` à `derniere_cible`. `modeles` = {"y_finance": m, "y_hausse": m}.
    Renvoie {"y_finance": (n_pas, n_cellules), "y_hausse": (n_pas, n_cellules)}."""
    E = _esp_pour(base, esp)
    nl = np.column_stack([base["n_l0"], base["n_l1"], base["n_l2"], base["n_l3"]]).astype(float)
    ml = np.column_stack([base["m_l0"], base["m_l1"]]).astype(float)
    cur = base.copy()
    res = {c: [] for c in CIBLES}
    for q in range(fin + 1, derniere_cible + 1):
        cur["n_l0"], cur["n_l1"], cur["n_l2"], cur["n_l3"] = nl.T
        cur["m_l0"], cur["m_l1"] = ml.T
        cur["pente_n"] = [_pente(np.array([r[3], r[2], r[1], r[0]])) for r in nl]
        cur["cible_S2"] = float(q % 2 == 1)
        p = {c: np.asarray(modeles[c].predire(cur), float) for c in CIBLES}
        for c in CIBLES:
            res[c].append(p[c])
        pf = p["y_finance"]
        n_next = pf * E["mu_pos_n"].to_numpy() + (1 - pf) * E["mu_neg_n"].to_numpy()
        m_next = pf * E["mu_pos_m"].to_numpy() + (1 - pf) * E["mu_neg_m"].to_numpy()
        nl = np.column_stack([n_next, nl[:, :3]])
        ml = np.column_stack([m_next, ml[:, :1]])
    return {c: np.array(v) for c, v in res.items()}


def par_horizon(pas: np.ndarray, fin: int, horizons: dict) -> np.ndarray:
    """(n_pas, n_cellules) → (n_cellules, n_horizons) : 1 − Π(1 − p) sur les semestres de chaque horizon."""
    cols = []
    for idxs in horizons.values():
        sel = np.array([pas[i - fin - 1] for i in idxs])
        cols.append(1.0 - np.prod(1.0 - sel, axis=0))
    return np.column_stack(cols)


def statut_financement(p_bas: float, par: dict) -> str:
    """« Financement récurrent quasi certain » si la borne basse de y_finance atteint 0,95 (information, pas une
    suggestion : à ce niveau y_finance ne discrimine plus les cellules)."""
    return "Financement récurrent quasi certain" if p_bas >= par["suggestion"].get("quasi_certain_p_bas", 0.95) else ""


def raison_non_recommandable(section: str, categorie: str) -> str:
    r = [x for x, v in (("section NAF inconnue", section), ("catégorie inconnue", categorie)) if v == "inconnue"]
    return " ; ".join(r)


def suggestion(p: float, p_bas: float, par: dict) -> str:
    """Suggestion fondée sur la probabilité de **hausse** (y_hausse) : « Forte probabilité » si p_bas >= 0,7,
    « Probable » si p >= 0,5, sinon vide."""
    s = par["suggestion"]
    if p_bas >= s["forte_p_bas"]:
        return "Forte probabilité"
    if p >= s["probable_p"]:
        return "Probable"
    return ""


# ---------------------------------------------------------------------------------------------------------------
# Exécution complète

def _finals(cells: pd.DataFrame, evals: dict, par: dict):
    """Réajuste, sur toutes les cibles connues, le candidat choisi par le test passé, pour chaque cible."""
    train = cells[cells["y_finance"].notna()]
    out = {}
    for c in CIBLES:
        retenu = evals[c]["choix"]["retenu"] if "choix" in evals[c] else "frequence"
        variables, tab = correlations.select(train, c, par["selection"])
        C = None
        if retenu == "logit":
            X, y = train[variables].astype(float), train[c].to_numpy(int)
            C, _ = regler_C(X, y, train["cible_idx"].to_numpy(), variables, par)
        mod = ajuster(retenu, train, c, variables, par, C=C)
        out[c] = {"retenu": retenu, "variables": variables, "tableau": tab, "C": C, "modele": mod,
                  "calibrer": getattr(mod, "calibration", "aucune") != "aucune",
                  "calibration_choix": getattr(mod, "choix_calibration", None)}
    return train, out


def executer(cells: pd.DataFrame, as_of, par: dict) -> dict:
    """Test passé, choix, réajustement, prévisions par horizon avec intervalles bootstrap. Renvoie un dict :
    `previsions` (DataFrame), `correlations` (DataFrame), `meta` (dict JSON), `draws`, `cles`, `horizons`."""
    fin = cells.attrs["fin"]
    horizons = periodes_horizons(as_of, fin, par["horizons"])
    derniere = max(i for v in horizons.values() for i in v)
    evals = {c: evaluer(cells, c, par) for c in CIBLES}
    train, finals = _finals(cells, evals, par)
    base = cells[cells["periode_idx"] == fin].reset_index(drop=True)
    esp = esperances(train)
    modeles = {c: finals[c]["modele"] for c in CIBLES}
    point = propager(modeles, base, esp, fin, derniere)
    P = {c: par_horizon(point[c], fin, horizons) for c in CIBLES}

    # bootstrap des lignes d'apprentissage : réajustement complet (mêmes variables et même C), même propagation
    B = par["bootstrap"]["n"]
    rng = np.random.default_rng(par["bootstrap"]["graine"])
    draws = {c: np.full((B, len(base), len(horizons)), np.nan) for c in CIBLES}
    for b in range(B):
        idx = rng.integers(0, len(train), len(train))
        bs = train.iloc[idx].reset_index(drop=True)
        ms = {c: ajuster(finals[c]["retenu"], bs, c, finals[c]["variables"], par, C=finals[c]["C"],
                      calibrer=finals[c]["calibrer"]) for c in CIBLES}
        pb = propager(ms, base, esp, fin, derniere)
        for c in CIBLES:
            draws[c][b] = par_horizon(pb[c], fin, horizons)
    q = par["bootstrap"]["quantiles"]
    bornes = {c: (np.minimum(np.nanpercentile(draws[c], 100 * q[0], axis=0), P[c]),
                  np.maximum(np.nanpercentile(draws[c], 100 * q[1], axis=0), P[c])) for c in CIBLES}

    # fiabilité et effectifs par cellule
    act = train.groupby(CLES)["actif"].sum().rename("n_periodes_actives")
    base = base.join(act, on=CLES)
    hist = _historique(base, cells)
    lignes = []
    for h_i, h in enumerate(horizons):
        for k in range(len(base)):
            r = base.iloc[k]
            pf, pfb, pfh = P["y_finance"][k, h_i], bornes["y_finance"][0][k, h_i], bornes["y_finance"][1][k, h_i]
            ph, phb, phh = P["y_hausse"][k, h_i], bornes["y_hausse"][0][k, h_i], bornes["y_hausse"][1][k, h_i]
            lignes.append({"famille": r["famille"], "section_naf": r["section_naf"], "categorie": r["categorie"],
                           "horizon": str(h), "p_finance": pf, "p_bas": pfb, "p_haut": pfh,
                           "p_hausse": ph, "p_hausse_bas": phb, "p_hausse_haut": phh,
                           "statut_financement": statut_financement(pfb, par),
                           "suggestion": suggestion(ph, phb, par),
                           "recommandable": not raison_non_recommandable(r["section_naf"], r["categorie"]),
                           "raison_non_recommandable": raison_non_recommandable(r["section_naf"], r["categorie"]),
                           "n_pas_propagation": int(min(horizons[h]) - fin),
                           "horizon_valide": bool(min(horizons[h]) - fin == 1),
                           "modele_finance": finals["y_finance"]["retenu"], "modele_hausse": finals["y_hausse"]["retenu"],
                           "auc_test_finance": _auc_test(evals["y_finance"]), "brier_test_finance": _brier_test(evals["y_finance"]),
                           "teste": bool(r["n_periodes_actives"] >= 4), "n_periodes_actives": int(r["n_periodes_actives"]),
                           "n_aides_historique": int(hist.loc[k, "n_aides"]),
                           "montant_derniere_annee_eur": float(hist.loc[k, "montant_an"])})
    prev = pd.DataFrame(lignes)
    corr = pd.concat([_marquer(evals[c].get("tableau_correlations"), "apprentissage_test") for c in CIBLES] +
                     [_marquer(finals[c]["tableau"], "final") for c in CIBLES], ignore_index=True)
    meta = _meta(cells, evals, finals, par, fin, horizons)
    return {"previsions": prev, "correlations": corr, "meta": meta, "draws": draws, "cles": base[CLES].copy(),
            "horizons": list(horizons), "point": P, "fin": fin, "base": base}


def _marquer(t, jeu):
    return t.assign(jeu=jeu) if t is not None else pd.DataFrame()


def _auc_test(ev):
    ch = ev.get("choix")
    return ev["candidats"][ch["retenu"]]["metriques"]["auc"] if ch else None


def _brier_test(ev):
    ch = ev.get("choix")
    return ev["candidats"][ch["retenu"]]["metriques"]["brier"] if ch else None


def _historique(base: pd.DataFrame, cells: pd.DataFrame) -> pd.DataFrame:
    """Nombre d'aides cumulé et montant de la dernière année complète, par cellule de `base` (via les cibles)."""
    d = cells[cells["n_cible"].notna()]
    tot = d.groupby(CLES)["n_cible"].sum()
    an = d[d["cible_idx"] >= d["cible_idx"].max() - 1].groupby(CLES)["montant_cible"].sum()
    idx = pd.MultiIndex.from_frame(base[CLES])
    return pd.DataFrame({"n_aides": tot.reindex(idx).fillna(0).to_numpy(), "montant_an": an.reindex(idx).fillna(0).to_numpy()})


def _meta(cells, evals, finals, par, fin, horizons) -> dict:
    cibles = {}
    for c in CIBLES:
        ev = evals[c]
        e = {k: v for k, v in ev.items() if k in ("n_apprentissage", "n_test", "periodes_apprentissage", "periodes_test",
                                                  "taux_positifs_apprentissage", "reglage_C", "variables_retenues",
                                                  "par_periode", "erreur")}
        if "candidats" in ev:
            e["candidats"] = ev["candidats"]
            ch = ev["choix"]
            e["choix"] = {k: ch[k] for k in ("retenu", "metrique", "valeur", "reference", "valeur_reference",
                                             "bat_reference", "raison", "classement")}
            e["calibration_choix_test"] = ev["calibration_choix"]
            e["variables_retirees"] = ev["tableau_correlations"].query("statut == 'retirée'")[
                ["variable", "r_pb", "auc", "rho_max", "rho_avec", "vif", "raison"]].to_dict("records")
            e["variables_retenues_detail"] = ev["tableau_correlations"].query("statut == 'retenue' and type == 'continue'")[
                ["variable", "r_pb", "auc", "rho_max", "rho_avec", "vif"]].to_dict("records")
            e["rapports_de_cotes"] = ev["odds_ratios"].head(15).to_dict("records")
            e["importance_permutation_gbm"] = ev["permutation_gbm"].head(15).to_dict("records")
        f = finals[c]
        e["final"] = {"modele": f["retenu"], "variables": f["variables"], "C": f["C"],
                      "calibration": f["modele"].calibration, "calibration_choix": f["calibration_choix"],
                      "variables_retirees": f["tableau"].query("statut == 'retirée'")["variable"].tolist()}
        cibles[c] = e
    return {"periodes": {"derniere_complete": texte_periode(fin), "premiere": cells["periode"].min(),
                         "n_periodes": int(cells["periode"].nunique())},
            "n_cellules": int(cells.attrs.get("n_cellules", 0)), "n_lignes": int(len(cells)),
            "n_aides_modelisees": int(cells.attrs.get("n_aides", 0)),
            "non_modelisees": cells.attrs.get("non_modelisees"),
            "horizons": {str(h): {"periodes": [texte_periode(i) for i in v], "n_pas_propagation": int(min(v) - fin),
                                  "horizon_valide": bool(min(v) - fin == 1)} for h, v in horizons.items()},
            "note_horizon_valide": "True seulement pour un horizon à une période de la dernière période complète (la "
                                   "seule précision mesurée au test passé) ; False : propagation non testée.",
            "bootstrap": par["bootstrap"]["n"], "cibles": cibles,
            "libelle": "Prévision indicative ; fiabilité mesurée : voir auc_test_finance ; un score n'établit pas de "
                       "lien de cause à effet ; non contrôlée par des experts humains."}


def resume(meta: dict, prev: pd.DataFrame, act: pd.DataFrame) -> str:
    f = lambda v: "  n/d" if v is None else f"{v:5.3f}"
    L = ["", f"Cellules : {meta['n_cellules']} ; lignes cellule × période : {meta['n_lignes']} ; périodes "
         f"{meta['periodes']['premiere']} → {meta['periodes']['derniere_complete']} (dernière période complète)"]
    for c, e in meta["cibles"].items():
        L += ["", f"== {c} : apprentissage {e.get('n_apprentissage')} lignes / {e.get('periodes_apprentissage')} périodes ; "
              f"test {e.get('n_test')} lignes ({e.get('periodes_test')}) ; taux positifs apprentissage "
              f"{f(e.get('taux_positifs_apprentissage'))}"]
        for nom, cd in e.get("candidats", {}).items():
            m = cd["metriques"]
            L.append(f"  {nom:14}{cd['famille']:11} AUC {f(m['auc'])}  Brier {f(m['brier'])}  ECE {f(m['ece'])}  "
                     f"top20 {f(m['precision_top20'])}  taux {f(m['taux_positifs'])}")
        if "choix" in e:
            L.append(f"  Choix : {e['choix']['retenu']} — {e['choix']['raison']}")
            L.append(f"  Variables retirées : {', '.join(v['variable'] for v in e['variables_retirees'])}")
    return "\n".join(L)
