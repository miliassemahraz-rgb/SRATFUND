"""Prévision des appels à projets (Task 8b ; avenant v2, décisions D3 à D7).

Unité = **appel récurrent** (série d'éditions d'un même appel). On prévoit, pour chaque série et chaque année
2027-2029, la probabilité d'une nouvelle édition, la fenêtre d'ouverture habituelle et l'enveloppe. Un appel
jamais vu n'est pas prévisible, et une série à une seule édition (ou à éditions d'une seule année) n'est pas testée.

Série (clé) :
- catalogues : (financeur, titre normalisé) ; `titre_normalise` retire accents, années, numéros d'édition, « appel à
  projets », « édition », « vague » et la ponctuation ;
- Union européenne : (financeur, préfixe stable du `topic_id` sans l'année ni les nombres : programme et destination) ;
- éditions déduites (`origine = deduite`) : le dispositif.

Apprentissage : pour chaque série et chaque année Y (de la 2e année d'existence à la dernière année complète de sa
source), cible = au moins une édition en Y ; variables **datées du 31/12/(Y-1)** (aucune édition d'année >= Y n'y
entre) : nombre d'éditions, d'années avec édition, années depuis la dernière, régularité (part des années avec
édition depuis la 1re), écart-type de l'intervalle, origine, financeur (regroupé), famille.

Candidats (D3, D4) : `frequence` (référence : régularité historique de la série) et `logit` (régression logistique L2,
`class_weight=balanced`, calibration sigmoïde par validation temporelle). Test glissant causal : cibles 2024, 2025 et
2026 (2026 seulement pour les séries dont la source est complète en 2026) ; chaque origine n'apprend que sur les
années antérieures à la cible. Sélection : `selection.choisir(..., "brier")`, la référence est publiée si le modèle ne
la bat pas.

Propagation : pour l'année h+1, on enchaîne les années inconnues selon leur probabilité ; l'espérance est exacte
(énumération de toutes les trajectoires présence/absence des années intermédiaires, 2^k avec k <= 3). Une édition déjà
annoncée dans le catalogue pour une année prévue a une probabilité 1.
Fenêtre : mois médian et intervalle interquartile des dates d'ouverture des éditions passées (NA sans date).
Enveloppe : dernier budget connu (dernière année complète) × (1 + croissance prévue du dispositif) si la série est
rattachée à un dispositif prévu (Task 8a), sinon dernier budget ; intervalle conforme en échelle log des écarts entre
éditions successives de la même série (persistance), au moins 5 résidus.
"""
from __future__ import annotations

import argparse
import itertools
import math
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from frstrat.forecast import backtest, conformal, load_reglages, selection

FAMILLES = ("innovation", "industrie_decarbonation", "energie", "numerique", "recherche", "territoires", "export",
            "emploi_formation", "autre")
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
        "décembre")
CAP_DEPUIS = 4          # au-delà de 4 ans sans édition, l'ancienneté de l'arrêt n'ajoute plus d'information (pas d'extrapolation)
VARIABLES_NUM = ["n_editions", "n_annees", "annees_depuis", "regularite", "ecart_type"]
DEFAUT = {
    "annees_cible": [2024, 2025, 2026], "horizons": [2027, 2028, 2029],
    "ecart_vague_jours": 60, "min_exemples": 30, "min_par_classe": 5, "financeurs_regroupes": 8, "borne_p": [0.01, 0.99],
    "logit": {"C": 1.0, "max_iter": 1000}, "calibration": {"annees": 2},
    "conforme": {"alpha": 0.2, "min_residus": 5},
    "intervalle": {"tirages": 200, "graine": 20261215, "percentiles": [10, 90]},
}


def charger_reglages(surcharge: dict | None = None) -> dict:
    """DEFAUT, puis le bloc `aap` de config/fr/forecast.yaml, puis la surcharge."""
    r = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAUT.items()}
    for src in (load_reglages().get("aap") or {}, surcharge or {}):
        for k, v in src.items():
            r[k] = {**r[k], **v} if isinstance(r.get(k), dict) and isinstance(v, dict) else v
    return r


# ---------------------------------------------------------------------------------------------------------------
# Titres et clés de séries

def _ascii(t) -> str:
    s = str(t).replace("’", "'").replace("‘", "'").replace("°", "°")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


_ORD = r"(?:er|ere|re|e|eme|ieme|nd|nde)?"
_RE_NUM_PREF = re.compile(r"\bn\s*°\s*\d+")
_RE_ANNEES = re.compile(r"\b(?:19|20)\d{2}\s*[-/]\s*(?:(?:19|20)\d{2}|\d{2})\b|\b(?:19|20)\d{2}\b")
_RE_ED_AVANT = re.compile(r"\b\d+\s*" + _ORD + r"\s+(?:edition|vague|session)s?\b")
_RE_ED_APRES = re.compile(r"\b(?:edition|vague|session)s?\s*(?:n\s*)?(?:\d+|[ivx]{1,4})\b")
_RE_MOTS = re.compile(r"\b(?:appels?\s+a\s+projets?|aap|editions?|vagues?)\b")


def titre_normalise(t) -> str:
    """Titre sans accents ni majuscules, sans années, numéros d'édition, « appel à projets », « édition », « vague »
    ni ponctuation (clé de regroupement des éditions d'un même appel)."""
    if t is None or (not isinstance(t, str) and pd.isna(t)):
        return ""
    s = str(t).replace("’", "'").replace("‘", "'")
    s = _RE_NUM_PREF.sub(" ", s.lower())          # « n°12 » avant le retrait des accents
    s = _ascii(s)
    s = _RE_ANNEES.sub(" ", s)
    s = _RE_ED_AVANT.sub(" ", s)
    s = _RE_ED_APRES.sub(" ", s)
    s = _RE_MOTS.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split())


_RE_JETON_ANNEE = re.compile(r"^(?:19|20)\d{2}$")
_RE_JETON_MUET = re.compile(r"^(?:\d+|two|single|stage|stages)$", re.I)


def cle_ue(topic_id: str) -> str:
    """Préfixe stable d'un `topic_id` de la Commission : jetons sans l'année, les nombres et les marqueurs `two-stage`
    (HORIZON-MSCA-2024-PF-01-01 -> HORIZON-MSCA-PF ; HORIZON-CL5-2025-02-D3-06 -> HORIZON-CL5-D3, la destination).
    La numérotation d'un sujet à l'autre change à chaque programme de travail : seule la destination est stable."""
    t = str(topic_id).split(":", 1)[-1] if str(topic_id).startswith("aap_eu:") else str(topic_id)
    jetons = [j for j in t.split("-") if j and not _RE_JETON_ANNEE.match(j) and not _RE_JETON_MUET.match(j)]
    return "-".join(jetons) or t


def preparer(editions: pd.DataFrame) -> pd.DataFrame:
    """Copie de la table `aap` avec `annee` (à défaut, année d'ouverture) et `serie` ; colonnes absentes -> NA."""
    d = editions.copy()
    for c in ("titre", "financeur", "famille", "dispositif_id", "date_ouverture", "date_cloture", "budget_eur",
              "origine", "source", "aap_id"):
        if c not in d.columns:
            d[c] = pd.NA
    d["date_ouverture"] = pd.to_datetime(d["date_ouverture"], errors="coerce")
    d["date_cloture"] = pd.to_datetime(d["date_cloture"], errors="coerce")
    an = pd.to_numeric(d["annee"], errors="coerce") if "annee" in d.columns else pd.Series(np.nan, index=d.index)
    d["annee"] = an.fillna(d["date_ouverture"].dt.year).astype("Int64")
    d = d[d["annee"].notna()].copy()
    d["financeur"] = d["financeur"].astype("string").fillna("inconnu")
    d["famille"] = d["famille"].astype("string").fillna("autre")
    d["origine"] = d["origine"].astype("string").fillna("catalogue")
    d["source"] = d["source"].astype("string").fillna("inconnue")
    series = []
    for _, r in d.iterrows():
        if r["origine"] == "deduite" and pd.notna(r["dispositif_id"]):
            series.append(f"deduite|{r['dispositif_id']}")
        elif r["source"] == "aap_eu":
            series.append(f"{r['financeur']}|{cle_ue(r['aap_id'])}")
        else:
            cle = titre_normalise(r["titre"]) or str(r["aap_id"])
            series.append(f"{r['financeur']}|{cle}")
    d["serie"] = series
    return d.reset_index(drop=True)


# ---------------------------------------------------------------------------------------------------------------
# Complétude des sources, variables, exemples

def derniere_annee_complete(editions: pd.DataFrame, annee_courante: int) -> dict[str, int]:
    """Dernière année complète de chaque source : l'année courante si au moins la moitié des éditions sont datées et
    que les dates atteignent le 1er décembre de l'année courante (catalogue en avance sur les ouvertures) ;
    sinon l'année précédente (HF-37)."""
    out = {}
    seuil = pd.Timestamp(year=annee_courante, month=12, day=1)
    for src, g in editions.groupby("source"):
        o = pd.to_datetime(g["date_ouverture"], errors="coerce")
        c = pd.to_datetime(g["date_cloture"], errors="coerce")
        datees = (o.notna() | c.notna()).mean()
        fin = max(o.max(), c.max()) if datees else pd.NaT
        out[str(src)] = annee_courante if (datees >= 0.5 and pd.notna(fin) and fin >= seuil) else annee_courante - 1
    return out


def variables(comptes: dict[int, int], annee: int) -> dict | None:
    """Variables d'une série pour l'année cible `annee`, avec les seules éditions d'années < `annee`
    (`comptes` : année -> nombre d'éditions). None s'il n'y en a aucune."""
    passes = {int(a): int(n) for a, n in comptes.items() if int(a) < annee and n > 0}
    if not passes:
        return None
    ans = sorted(passes)
    ecarts = np.diff(ans)
    return {"n_editions": float(sum(passes.values())), "n_annees": float(len(ans)),
            "annees_depuis": float(annee - ans[-1]), "regularite": len(ans) / (annee - ans[0]),
            "ecart_type": float(np.std(ecarts)) if len(ecarts) >= 2 else 0.0}


def _comptes(d: pd.DataFrame) -> dict[int, int]:
    return {int(a): int(n) for a, n in d.groupby("annee").size().items()}


def _meta(d: pd.DataFrame) -> dict:
    """Description d'une série : dernière édition (par année puis date d'ouverture)."""
    g = d.sort_values(["annee", "date_ouverture"], kind="stable")
    dern = g.iloc[-1]
    return {"financeur": str(dern["financeur"]), "famille": str(dern["famille"]), "origine": str(dern["origine"]),
            "source": str(dern["source"]), "titre": dern["titre"],
            "dispositif_id": dern["dispositif_id"] if "dispositif_id" in g.columns else pd.NA,
            "dispositif": next((x for x in g["dispositif_id"][::-1] if pd.notna(x)), pd.NA)}


def categories(editions: pd.DataFrame, k: int) -> dict:
    """Financeurs regroupés : les `k` plus fréquents (en nombre de séries), le reste = « autre »."""
    f = editions.drop_duplicates("serie")["financeur"].value_counts()
    return {"financeur": list(f.index[:k]), "famille": list(FAMILLES)}


def exemples(editions: pd.DataFrame, annee_courante: int | None = None, cats: dict | None = None,
             k_financeurs: int = 8) -> pd.DataFrame:
    """Exemples (série × année Y) : cible `y`, variables datées d'avant Y, métadonnées de série."""
    d = editions if "serie" in editions.columns else preparer(editions)
    annee_courante = annee_courante or date.today().year
    complet = derniere_annee_complete(d, annee_courante)
    cats = cats or categories(d, k_financeurs)
    lignes = []
    for serie, g in d.groupby("serie", sort=True):
        m = _meta(g)
        comptes = _comptes(g)
        fin = complet.get(m["source"], annee_courante - 1)
        for an in range(min(comptes) + 1, fin + 1):
            v = variables(comptes, an)
            if v is None:
                continue
            lignes.append({"serie": serie, "annee": an, "y": int(comptes.get(an, 0) > 0), **v,
                           "origine": m["origine"], "financeur_cat": m["financeur"] if m["financeur"] in cats["financeur"]
                           else "autre", "famille": m["famille"], "source": m["source"]})
    cols = ["serie", "annee", "y", *VARIABLES_NUM, "origine", "financeur_cat", "famille", "source"]
    return pd.DataFrame(lignes, columns=cols)


def matrice(ex: pd.DataFrame, cats: dict) -> pd.DataFrame:
    """Variables explicatives numériques (logarithme des effectifs, indicatrices origine / financeur / famille)."""
    X = pd.DataFrame(index=ex.index)
    X["log_n_editions"] = np.log1p(ex["n_editions"].astype(float))
    X["log_n_annees"] = np.log1p(ex["n_annees"].astype(float))
    X["annees_depuis"] = np.minimum(ex["annees_depuis"].astype(float), cats.get("cap_depuis", CAP_DEPUIS))
    X["dormante"] = (ex["annees_depuis"].astype(float) >= 3).astype(float)
    X["regularite"] = ex["regularite"].astype(float)
    X["ecart_type"] = ex["ecart_type"].astype(float)
    X["origine_deduite"] = (ex["origine"] == "deduite").astype(float)
    for f in cats["financeur"] + ["autre"]:
        X[f"fin_{f}"] = (ex["financeur_cat"] == f).astype(float)
    for f in cats["famille"]:
        X[f"fam_{f}"] = (ex["famille"] == f).astype(float)
    return X


# ---------------------------------------------------------------------------------------------------------------
# Modèles

class Frequence:
    """Référence : probabilité = régularité historique de la série, bornée."""
    nom = "frequence"

    def __init__(self, borne):
        self.borne = tuple(borne)

    def proba(self, ex: pd.DataFrame) -> np.ndarray:
        return np.clip(ex["regularite"].to_numpy(float), *self.borne)


def _alpha_ok() -> bool:
    try:
        LogisticRegression(alpha=1.0)
        return True
    except TypeError:
        return False


def _regression(C: float, max_iter: int):
    """Régression logistique L2 de coefficient C (scikit-learn >= 1.10 : `alpha = 1/C`)."""
    try:
        return LogisticRegression(alpha=1.0 / C, class_weight="balanced", max_iter=max_iter)
    except TypeError:
        return LogisticRegression(C=C, class_weight="balanced", max_iter=max_iter)


class Logit:
    """Régression logistique L2 (`class_weight=balanced`), calibration sigmoïde par validation temporelle."""
    nom = "logit"

    def __init__(self, cats: dict, regl: dict):
        self.cats, self.regl, self.modele, self.calibre = cats, regl, None, False

    def ajuster(self, ex: pd.DataFrame) -> "Logit":
        """Ajuste le modèle sur tous les exemples ; la calibration sigmoïde (Platt) est apprise HORS TEMPS : un modèle
        ajusté sur les années anciennes note les `calibration.annees` dernières années, et la sigmoïde est ajustée sur
        ces notes (D5). Faute d'exemples des deux classes dans ces années, la sortie reste non calibrée."""
        ex = ex.sort_values("annee", kind="stable")
        X, y = matrice(ex, self.cats), ex["y"].to_numpy(int)
        mk = lambda: make_pipeline(StandardScaler(), _regression(self.regl["logit"]["C"], self.regl["logit"]["max_iter"]))
        self.platt = None
        self.bas, self.haut = X.min(), X.max()            # pas d'extrapolation hors du domaine d'apprentissage
        with threadpool_limits(1):
            derniere = sorted(ex["annee"].unique())[-int(self.regl["calibration"]["annees"]):]
            tard = ex["annee"].isin(derniere).to_numpy()
            if _apprenable(ex[~tard], self.regl) and (ex[tard]["y"].value_counts().reindex([0, 1]).fillna(0)
                                                      >= self.regl["min_par_classe"]).all():
                tot = mk().fit(X[~tard], y[~tard])
                s = tot.decision_function(X[tard]).reshape(-1, 1)
                self.platt = LogisticRegression(alpha=1.0, max_iter=500).fit(s, y[tard]) if _alpha_ok() else \
                    LogisticRegression(C=1.0, max_iter=500).fit(s, y[tard])
            self.modele = mk().fit(X, y)
        self.calibre = self.platt is not None
        return self

    def proba(self, ex: pd.DataFrame) -> np.ndarray:
        with threadpool_limits(1):
            s = self.modele.decision_function(matrice(ex, self.cats).clip(self.bas, self.haut, axis=1))
            if self.platt is not None:
                return self.platt.predict_proba(s.reshape(-1, 1))[:, 1]
            return 1.0 / (1.0 + np.exp(-s))


def _apprenable(ex: pd.DataFrame, regl: dict) -> bool:
    c = ex["y"].value_counts()
    return len(ex) >= regl["min_exemples"] and c.get(0, 0) >= regl["min_par_classe"] and c.get(1, 0) >= regl["min_par_classe"]


def evaluer(ex: pd.DataFrame, cats: dict, regl: dict | None = None, annees_cible=None) -> dict:
    """Test glissant causal : pour chaque année cible Y, apprentissage sur les exemples d'années < Y, mesure sur Y.
    Renvoie {"candidats": {...}, "choix": selection.choisir(..., "brier"), "plis": [...]}."""
    regl = regl or charger_reglages()
    annees = list(annees_cible if annees_cible is not None else regl["annees_cible"])
    freq = Frequence(regl["borne_p"])
    plis, y_f, p_f, mesures_l = [], [], [], []
    for Y in annees:
        test, appr = ex[ex["annee"] == Y], ex[ex["annee"] < Y]
        if test.empty:
            plis.append({"annee": Y, "n_test": 0, "logit": False})
            continue
        y_f += list(test["y"]); p_f += list(freq.proba(test))
        ok = _apprenable(appr, regl)
        if ok:
            mesures_l.append(test.assign(p_logit=Logit(cats, regl).ajuster(appr).proba(test),
                                         p_freq=freq.proba(test)))
        plis.append({"annee": Y, "n_test": int(len(test)), "n_apprentissage": int(len(appr)), "logit": bool(ok),
                     "taux_positifs_test": float(test["y"].mean())})

    def mesures(y, p):
        if not len(y):
            return {"auc": float("nan"), "brier": float("nan"), "ece": float("nan"), "n": 0}
        m = backtest.metriques_proba(y, p)
        return {"auc": m["auc"], "brier": m["brier"], "ece": m["ece"], "n": int(len(y))}
    par_origine = {}
    if mesures_l:                      # même ensemble de lignes pour les deux candidats : les plis où le logit est mesurable
        t = pd.concat(mesures_l, ignore_index=True)
        m_f, m_l = mesures(t["y"].to_numpy(), t["p_freq"].to_numpy()), mesures(t["y"].to_numpy(), t["p_logit"].to_numpy())
        for o, g in t.groupby("origine"):
            if len(g) >= 20:
                par_origine[o] = {"frequence": mesures(g["y"].to_numpy(), g["p_freq"].to_numpy()),
                                  "logit": mesures(g["y"].to_numpy(), g["p_logit"].to_numpy())}
    else:
        m_f, m_l = mesures(np.array(y_f), np.array(p_f)), mesures(np.array([]), np.array([]))
    cands = {"frequence": {"metriques": m_f, "famille": "reference"}, "logit": {"metriques": m_l, "famille": "modele"}}
    choix_o = {o: selection.choisir({"frequence": {"metriques": m["frequence"], "famille": "reference"},
                                     "logit": {"metriques": m["logit"], "famille": "modele"}}, "brier",
                                    ["frequence", "logit"]) for o, m in par_origine.items()}
    choix = selection.choisir(cands, "brier", ["frequence", "logit"])
    return {"candidats": cands, "choix": choix, "plis": plis, "par_origine": par_origine,
            "choix_par_origine": choix_o}


# ---------------------------------------------------------------------------------------------------------------
# Fenêtre, justification, enveloppe

def fenetre(d: pd.DataFrame) -> dict:
    """Mois médian et quartiles des mois d'ouverture datés des éditions passées ; NA sans date."""
    m = pd.to_datetime(d["date_ouverture"], errors="coerce").dropna().dt.month.to_numpy(float)
    if not len(m):
        return {"ouverture_mois_median": np.nan, "ouverture_mois_q1": np.nan, "ouverture_mois_q3": np.nan,
                "fenetre_ouverture": pd.NA, "n_datees": 0}
    med, q1, q3 = float(np.median(m)), float(np.quantile(m, 0.25)), float(np.quantile(m, 0.75))
    nom = lambda x: MOIS[int(math.floor(x + 0.5)) - 1]
    txt = nom(med) if round(q1) == round(q3) == math.floor(med + 0.5) else f"{nom(med)} (de {nom(q1)} à {nom(q3)})"
    return {"ouverture_mois_median": med, "ouverture_mois_q1": q1, "ouverture_mois_q3": q3, "fenetre_ouverture": txt,
            "n_datees": int(len(m))}


def justification(comptes: dict[int, int], base: int, fen: dict, annonce: bool = False) -> str:
    ans = sorted(a for a, n in comptes.items() if n > 0 and a <= base)
    if not ans:
        return "récurrence inconnue : aucune édition passée"
    n = sum(comptes[a] for a in ans)
    if len(ans) == ans[-1] - ans[0] + 1 and n == len(ans) and len(ans) >= 2:
        t = f"{n} éditions annuelles consécutives {ans[0]}-{ans[-1]}"
    else:
        t = f"{n} édition{'s' if n > 1 else ''} sur {len(ans)} année{'s' if len(ans) > 1 else ''} ({ans[0]}-{ans[-1]})"
    if ans[-1] < base:
        t += f", aucune édition depuis {ans[-1]} ({base - ans[-1]} an{'s' if base - ans[-1] > 1 else ''})"
    if fen["fenetre_ouverture"] is not pd.NA and isinstance(fen["fenetre_ouverture"], str):
        t += f", ouverture habituelle en {fen['fenetre_ouverture']}"
    if annonce:
        t += " ; édition déjà annoncée au catalogue"
    return t


def _dernier_budget(d: pd.DataFrame, base: int):
    g = d[(d["annee"] <= base) & d["budget_eur"].notna()].sort_values(["annee", "date_ouverture"], kind="stable")
    if g.empty:
        return np.nan, None
    return float(g.iloc[-1]["budget_eur"]), int(g.iloc[-1]["annee"])


def residus_budget(d: pd.DataFrame) -> pd.DataFrame:
    """Résidus log de persistance : log1p(budget) - log1p(budget de l'édition budgétée précédente), par série."""
    L = []
    for serie, g in d[d["budget_eur"].notna()].groupby("serie"):
        b = g.sort_values(["annee", "date_ouverture"], kind="stable")["budget_eur"].to_numpy(float)
        fin = g["financeur"].iloc[0]
        for prec, cour in zip(b[:-1], b[1:]):
            L.append({"serie": serie, "financeur": fin, "r": float(np.log1p(cour) - np.log1p(prec))})
    return pd.DataFrame(L, columns=["serie", "financeur", "r"])


def _croissance(fd: pd.DataFrame | None, dispositif, annee: int):
    if fd is None or pd.isna(dispositif):
        return np.nan
    x = fd[(fd["dispositif_id"] == dispositif) & (fd["horizon"] == annee)]
    if x.empty or ("teste" in x.columns and not bool(x["teste"].iloc[0])):
        return np.nan
    return float(x["croissance"].iloc[0])


# ---------------------------------------------------------------------------------------------------------------
# Prévision

class Mixte:
    """Modèle publié : pour chaque origine (catalogue, deduite), le candidat retenu par la règle D3 sur cette origine
    (`frequence` quand l'origine n'a pas assez de lignes de test pour être mesurée)."""

    def __init__(self, retenu_par_origine: dict, frequence: Frequence, logit: Logit | None):
        self.retenu, self.frequence, self.logit = retenu_par_origine, frequence, logit

    def nom(self, origine: str) -> str:
        return self.retenu.get(origine, "frequence") if self.logit is not None else "frequence"

    def proba(self, ex: pd.DataFrame) -> np.ndarray:
        p = self.frequence.proba(ex)
        if self.logit is not None:
            utilise = ex["origine"].map(lambda o: self.nom(o) == "logit").to_numpy(bool)
            if utilise.any():
                p = p.copy()
                p[utilise] = self.logit.proba(ex[utilise])
        return p


def _entrainer(retenu_par_origine: dict, ex: pd.DataFrame, cats: dict, regl: dict) -> Mixte:
    logit = None
    if "logit" in retenu_par_origine.values() and _apprenable(ex, regl):
        logit = Logit(cats, regl).ajuster(ex)
    return Mixte(retenu_par_origine, Frequence(regl["borne_p"]), logit)


def propager(series: dict, modele, cats: dict, annees: list[int]) -> dict:
    """Probabilité marginale d'une édition de chaque série pour chaque année de `annees`, en enchaînant les années
    inconnues entre la dernière année complète (`base`) et l'année visée : trajectoires présence / absence énumérées.
    `series[s]` = {"comptes", "base", "origine", "financeur", "famille"} ; une année déjà présente au catalogue
    après `base` a la probabilité 1."""
    etats = {s: [(1.0, dict(i["comptes"]))] for s, i in series.items()}
    res = {s: {} for s in series}
    for Y in range(min(i["base"] for i in series.values()) + 1, max(annees) + 1):
        lignes, cles = [], []
        for s, i in series.items():
            if Y <= i["base"] or i["comptes"].get(Y, 0) > 0:
                continue
            for k, (w, c) in enumerate(etats[s]):
                v = variables(c, Y)
                lignes.append({"serie": s, "annee": Y, **v, "origine": i["origine"],
                               "financeur_cat": i["financeur"] if i["financeur"] in cats["financeur"] else "autre",
                               "famille": i["famille"]})
                cles.append((s, k))
        p = modele.proba(pd.DataFrame(lignes)) if lignes else np.array([])
        pos = {c: float(x) for c, x in zip(cles, p)}
        for s, i in series.items():
            if Y <= i["base"]:
                continue
            if i["comptes"].get(Y, 0) > 0:
                res[s][Y] = 1.0
                continue
            res[s][Y] = float(sum(w * pos[(s, k)] for k, (w, c) in enumerate(etats[s])))
            nouv = []
            for k, (w, c) in enumerate(etats[s]):
                q = pos[(s, k)]
                nouv.append((w * q, {**c, Y: c.get(Y, 0) + 1}))
                nouv.append((w * (1 - q), c))
            etats[s] = nouv
    return res


def _jeffreys(k: float, n: float, pct) -> tuple[float, float]:
    """Intervalle bêta de Jeffreys, Beta(k + 1/2, n - k + 1/2), aux percentiles `pct`."""
    from scipy.stats import beta
    k = min(max(float(k), 0.0), float(n))
    return tuple(float(beta.ppf(q / 100.0, k + 0.5, n - k + 0.5)) for q in pct)


def intervalles(series: dict, modele, ex: pd.DataFrame, cats: dict, regl: dict, cent: dict, annees: list[int]) -> dict:
    """Intervalle {série: {année: (p_bas, p_haut)}} de la probabilité de nouvelle édition (HF-61).
    Séries dont le modèle publié est la fréquence : Jeffreys sur (années avec édition, années observées). Séries
    dont le modèle publié est le logit : bootstrap des séries d'apprentissage (rééchantillonnage des séries avec
    remise, réajustement du logit calibré, propagation), percentiles de la distribution. Graine fixe. L'intervalle
    est élargi si besoin pour contenir la probabilité publiée."""
    pct = regl["intervalle"]["percentiles"]
    out = {s: {} for s in series}
    boot = [s for s, i in series.items() if modele.logit is not None and modele.nom(i["origine"]) == "logit"]
    for s, i in series.items():
        if s in boot:
            continue
        ans = sorted(a for a, n in i["comptes"].items() if n > 0 and a <= i["base"])
        k, n = len(ans), i["base"] - ans[0] + 1
        lo, hi = _jeffreys(k, n, pct)
        for Y in annees:
            p = cent[s][Y]
            out[s][Y] = (min(lo, p), max(hi, p))
    if boot:
        rng = np.random.default_rng(regl["intervalle"]["graine"])
        groupes = {k: g for k, g in ex.groupby("serie", sort=True)}
        cles = list(groupes)
        sous = {s: series[s] for s in boot}
        tirages = {s: {Y: [] for Y in annees} for s in boot}
        for _ in range(int(regl["intervalle"]["tirages"])):
            idx = rng.integers(0, len(cles), len(cles))
            exb = pd.concat([groupes[cles[j]] for j in idx], ignore_index=True)
            if not _apprenable(exb, regl):
                continue
            mb = Mixte(modele.retenu, modele.frequence, Logit(cats, regl).ajuster(exb))
            pr = propager(sous, mb, cats, annees)
            for s in boot:
                for Y in annees:
                    tirages[s][Y].append(pr[s][Y])
        for s in boot:
            for Y in annees:
                p = cent[s][Y]
                v = tirages[s][Y]
                lo, hi = (np.percentile(v, pct) if v else (p, p))
                out[s][Y] = (float(min(lo, p)), float(max(hi, p)))
    return out


def prevoir_aap(editions: pd.DataFrame, reglages: dict | None = None, annee_courante: int | None = None,
                forecast_dispositifs: pd.DataFrame | None = None, version_collecte: str | None = None) -> dict:
    """Prévision complète : {"previsions": DataFrame série × année, "modeles": dict JSON-able}."""
    regl = charger_reglages(reglages)
    annee_courante = annee_courante or date.today().year
    d = preparer(editions)
    cats = categories(d, regl["financeurs_regroupes"])
    ex = exemples(d, annee_courante, cats)
    ev = evaluer(ex, cats, regl)
    retenu_o = {o: c["retenu"] for o, c in ev["choix_par_origine"].items()}
    modele = _entrainer(retenu_o, ex, cats, regl)
    complet = derniere_annee_complete(d, annee_courante)
    horizons = list(regl["horizons"])
    res_b = residus_budget(d)
    groupes = {}
    series, infos, fens = {}, {}, {}
    for s, g in d.groupby("serie", sort=True):
        m = _meta(g)
        comptes = _comptes(g)
        base = complet.get(m["source"], annee_courante - 1)
        infos[s] = (m, g, comptes, base)
        fens[s] = fenetre(g[g["annee"] <= base])
        if len([a for a, n in comptes.items() if n > 0 and a <= base]) >= 2:
            series[s] = {"comptes": comptes, "base": base, "origine": m["origine"], "financeur": m["financeur"],
                         "famille": m["famille"]}
    probas = propager(series, modele, cats, horizons) if series else {}
    alpha = regl["conforme"]["alpha"]
    iv = intervalles(series, modele, ex, cats, regl, probas, horizons) if series else {}
    lignes = []
    for s, (m, g, comptes, base) in infos.items():
        teste = s in series
        fen = fens[s]
        dern = g.sort_values(["annee", "date_ouverture"], kind="stable").iloc[-1]
        budget, an_budget = _dernier_budget(g, base)
        n_ed = int(len(g))
        passes = {a: n for a, n in comptes.items() if a <= base}
        for Y in horizons:
            annonce = comptes.get(Y, 0) > 0
            row = {"serie": s, "financeur": m["financeur"], "titre": dern["titre"], "famille": m["famille"],
                   "origine": m["origine"], "source": m["source"], "dispositif_id": m["dispositif"], "annee": Y,
                   "p_nouvelle_edition": np.nan, "p_bas": np.nan, "p_haut": np.nan,
                   "horizon_valide": Y == base + 1, "horizon_teste": "1 an", "fenetre_ouverture": pd.NA, "ouverture_mois_median": np.nan,
                   "ouverture_mois_q1": np.nan, "ouverture_mois_q3": np.nan, "enveloppe_prevue": np.nan,
                   "enveloppe_bas": np.nan, "enveloppe_haut": np.nan, "croissance_dispositif": np.nan,
                   "teste": teste, "modele": modele.nom(m["origine"]) if teste else pd.NA, "n_editions": n_ed,
                   "annee_derniere_edition": int(max(comptes)), "justification": ""}
            if not teste:
                uniq = sorted(a for a in comptes if comptes[a] > 0)
                row["justification"] = ("récurrence inconnue : une seule édition observée" if n_ed == 1
                                        else "récurrence inconnue : éditions d'une seule année")
                row["justification"] += f" ({uniq[0]})"
                lignes.append(row)
                continue
            row["p_nouvelle_edition"] = probas[s][Y]
            row["p_bas"], row["p_haut"] = iv[s][Y]
            row.update({k: fen[k] for k in ("fenetre_ouverture", "ouverture_mois_median", "ouverture_mois_q1",
                                            "ouverture_mois_q3")})
            if not math.isnan(budget):
                g_disp = _croissance(forecast_dispositifs, m["dispositif"], Y)
                facteur = 1.0 if math.isnan(g_disp) else max(0.0, 1.0 + g_disp)
                c = budget * facteur
                row["croissance_dispositif"] = g_disp
                row["enveloppe_prevue"] = c
                r = res_b[res_b["financeur"] == m["financeur"]]["r"].to_numpy()
                if len(r) < regl["conforme"]["min_residus"]:
                    r = res_b["r"].to_numpy()
                lo, hi = conformal.intervalle(r, alpha, max(Y - an_budget, 1), regl["conforme"]["min_residus"])
                if not math.isnan(lo):
                    row["enveloppe_bas"], row["enveloppe_haut"] = c * math.exp(lo), c * math.exp(hi)
            row["justification"] = justification(passes, base, fen, annonce)
            lignes.append(row)
    cols = ["serie", "financeur", "titre", "famille", "origine", "source", "dispositif_id", "annee",
            "p_nouvelle_edition", "p_bas", "p_haut", "horizon_valide", "horizon_teste", "fenetre_ouverture",
            "ouverture_mois_median", "ouverture_mois_q1", "ouverture_mois_q3",
            "enveloppe_prevue", "enveloppe_bas", "enveloppe_haut", "croissance_dispositif", "teste", "modele",
            "n_editions", "annee_derniere_edition", "justification"]
    prev = pd.DataFrame(lignes, columns=cols)
    prev["version_collecte"] = version_collecte
    prev["fenetre_ouverture"] = prev["fenetre_ouverture"].astype("string")
    prev["dispositif_id"] = prev["dispositif_id"].astype("string")
    prev["modele"] = prev["modele"].astype("string")
    modeles = {"schema": "frstrat.forecast.aap/1", "candidats": ev["candidats"], "choix": ev["choix"], "choix_par_origine": ev["choix_par_origine"],
               "modele_publie_par_origine": {o: modele.nom(o) for o in sorted({i[0]["origine"] for i in infos.values()})},
               "plis": ev["plis"],
               "par_origine": ev["par_origine"], "reglages": regl, "version_collecte": version_collecte, "annee_courante": annee_courante,
               "derniere_annee_complete_par_source": complet,
               "effectifs": {"series": int(len(infos)), "series_testees": int(len(series)),
                             "exemples": int(len(ex)), "taux_positifs": float(ex["y"].mean()) if len(ex) else None,
                             "series_par_origine": _compter({s: i[0]["origine"] for s, i in infos.items()}),
                             "series_par_financeur": _compter({s: i[0]["financeur"] for s, i in infos.items()}),
                             "series_testees_par_origine": _compter({s: infos[s][0]["origine"] for s in series})},
               "notes": ["Probabilité d'une édition par année ; propagation exacte sur les années intermédiaires.",
                         "La croissance prévue du dispositif ne sert qu'à l'enveloppe : la seule disponible est la "
                         "prévision actuelle, non datée (HF-39)."]}
    return {"previsions": prev, "modeles": modeles, "exemples": ex}


def _compter(m: dict) -> dict:
    return dict(pd.Series(list(m.values())).value_counts().astype(int))


# ---------------------------------------------------------------------------------------------------------------
# Commande

def tableau_resume(res: dict, top: int = 15, annee: int = 2027) -> str:
    m = res["modeles"]
    f = lambda x: "  n/d " if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:6.3f}"
    L = ["Prévision des appels à projets", "",
         f"{'candidat':10s} {'AUC':>7s} {'Brier':>7s} {'ECE':>7s} {'n':>6s}"]
    for nom, c in m["candidats"].items():
        k = c["metriques"]
        L.append(f"{nom:10s} {f(k['auc'])} {f(k['brier'])} {f(k['ece'])} {k['n']:6d}")
    L += ["", f"Modèle retenu (toutes origines) : {m['choix']['retenu']} - {m['choix']['raison']}"]
    for o, c in m["choix_par_origine"].items():
        L.append(f"  origine {o} : {c['retenu']} - {c['raison']}")
    L.append("")
    p = res["previsions"]
    p = p[(p["annee"] == annee) & p["teste"]].sort_values(["p_nouvelle_edition", "n_editions"], ascending=False).head(top)
    for _, r in p.iterrows():
        env = "" if pd.isna(r["enveloppe_prevue"]) else f", enveloppe {r['enveloppe_prevue'] / 1e6:.1f} M€"
        fen = "" if pd.isna(r["fenetre_ouverture"]) else f", fenêtre {r['fenetre_ouverture']}"
        L.append(f"{r['p_nouvelle_edition']:.2f}  {r['financeur'][:28]:28s} {str(r['titre'])[:60]}{fen}{env}")
    return "\n".join(L)


def main(argv: list[str] | None = None) -> Path:
    from frstrat import aap_deduites, dispositifs
    from frstrat.collecte import lecture
    from frstrat.config import PROCESSED
    ap = argparse.ArgumentParser(prog="python -m frstrat.forecast.aap",
                                 description="Prévision des appels à projets : récurrence, fenêtre, enveloppe.")
    ap.add_argument("--out", default=None, help="dossier de sortie (data/fr/processed par défaut)")
    ap.add_argument("--collecte", default=None, help="dossier des collectes publiées (data/fr/collecte par défaut)")
    ap.add_argument("--catalogue", default=None, help="fichier Parquet au schéma `aap` à la place de la table publiée")
    ap.add_argument("--sans-deduites", action="store_true", help="n'ajoute pas les éditions déduites des aides")
    args = ap.parse_args(argv)
    sortie = Path(args.out) if args.out else PROCESSED
    base = Path(args.collecte) if args.collecte else None
    try:
        cat = pd.read_parquet(args.catalogue) if args.catalogue else lecture.load("aap", base=base)
    except FileNotFoundError as e:
        print(f"Table « aap » non publiée : {e}\nLa collecte réelle des appels à projets doit d'abord avoir lieu "
              f"(python -m frstrat.collecte) ; rien n'est écrit.", file=sys.stderr)
        raise SystemExit(2)
    version = None
    try:
        version = lecture.manifest(base=base).get("version")
    except Exception:
        pass
    parts = [cat]
    if not args.sans_deduites:
        try:
            refs = dispositifs.load()
            aides = dispositifs.assign(lecture.load_aides_series(base=base), refs)
            refs = dispositifs.etendre(refs, aides)
            ded = aap_deduites.vagues(aides, refs, ecart_jours=charger_reglages()["ecart_vague_jours"])
            deja = set(cat["dispositif_id"].dropna()) if "dispositif_id" in cat.columns else set()
            ded = ded[~ded["dispositif_id"].isin(deja)]       # le catalogue officiel prime sur la déduction
            parts.append(ded)
        except FileNotFoundError:
            print("Table « aides » absente : éditions déduites ignorées.", file=sys.stderr)
    editions = pd.concat([p for p in parts if len(p)], ignore_index=True)
    fd = None
    pfd = sortie / "forecast_dispositifs.parquet"
    if pfd.is_file():
        fd = pd.read_parquet(pfd)
    res = prevoir_aap(editions, forecast_dispositifs=fd, version_collecte=version)
    sortie.mkdir(parents=True, exist_ok=True)
    out = sortie / "forecast_aap.parquet"
    res["previsions"].to_parquet(out, index=False)
    backtest.ecrire(res["modeles"], sortie / "modeles_aap.json")
    print(tableau_resume(res))
    print(f"\nÉcrit : {out} et {sortie / 'modeles_aap.json'}")
    return out


if __name__ == "__main__":
    main()
