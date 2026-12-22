"""Modèles de croissance annuelle d'un dispositif : ridge, ridge contraint et gradient boosting peu profond (Task 8a).

Interface commune : `fit(X, y)` et `predict(X)` ; `X` est un tableau avec les colonnes de `features.COLONNES`, `y`
la croissance en log. Prétraitement : valeurs manquantes imputées par la médiane de l'apprentissage (0 si la colonne
est entièrement manquante : elle est alors constante, donc sans effet) plus une indicatrice de manque pour chaque
colonne qui en a eu à l'apprentissage ; variables standardisées. Le montant prévu est
`montant_prevu(dernier, g, h)` : (dernier + 1) × exp(g × Σ amortissement^(k-1)) − 1, avec un amortissement de 50 %
par année au-delà de la première.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.ensemble import HistGradientBoostingRegressor
from scipy.optimize import minimize
from sklearn.linear_model import RidgeCV
from threadpoolctl import threadpool_limits

from frstrat.forecast import load_reglages
from frstrat.forecast.features import COLONNES, COLONNES_PROPRE
from frstrat.panel import SIGNAUX

NOMS = ("ridge", "ridge_contraint", "gbm", "ridge_contraint_pool", "gbm_pool", "ridge_contraint_relatif", "gbm_relatif")
# `ridge_contraint` et `gbm` : formulation relative au niveau propre (cible = log(montant_{t+1} / moyenne propre_t)) ;
# les variantes `*_pool` et `ridge` (libre) gardent l'ancienne formulation poolée sur le niveau absolu.


def formulation(nom: str) -> str:
    return "propre" if nom in ("ridge_contraint", "gbm", "ridge_contraint_relatif", "gbm_relatif",
                               "ridge_contraint_relatif_nowcast", "ridge_contraint_relatif_credits",
                               "ridge_contraint_relatif_contexte") else "pool"


def est_relatif(nom: str) -> bool:
    """Candidats `*_relatif` : la prévision est recentrée sur la médiane des dispositifs de l'origine (composante commune nulle)."""
    return nom.endswith("_relatif")


def reglages_modeles(reglages: dict | None = None) -> dict:
    return (reglages or load_reglages())["modeles_dispositifs"]


def facteur_amortissement(h: int, amortissement: float) -> float:
    """Σ_{k=1..h} amortissement^(k-1) : multiplicateur de la croissance de la première année."""
    return float(sum(amortissement ** (k - 1) for k in range(1, h + 1)))


def montant_prevu(dernier, g, h: int, amortissement: float | None = None):
    """Montant de l'année base + h, depuis le dernier montant complet et la croissance en log de la 1re année."""
    a = load_reglages()["amortissement"] if amortissement is None else amortissement
    dernier, g = np.asarray(dernier, float), np.asarray(g, float)
    return np.maximum(0.0, (dernier + 1.0) * np.exp(g * facteur_amortissement(h, a)) - 1.0)


class Pretraitement:
    """Imputation médiane + indicatrices de manque + standardisation, ajustés sur l'apprentissage."""

    def __init__(self, colonnes=COLONNES):
        self.colonnes = list(colonnes)

    def _brut(self, X) -> np.ndarray:
        return X[self.colonnes].to_numpy(float)

    def fit(self, X):
        x = self._brut(X)
        self.mediane_ = np.array([np.nanmedian(c) if (~np.isnan(c)).any() else 0.0 for c in x.T])
        self.avec_manque_ = [j for j in range(x.shape[1]) if np.isnan(x[:, j]).any()]
        z = self._imputer(x)
        self.moyenne_ = z.mean(axis=0)
        sd = z.std(axis=0)
        self.ecart_ = np.where(sd < 1e-12, 1.0, sd)
        self.noms_ = self.colonnes + [f"{self.colonnes[j]}_manquant" for j in self.avec_manque_]
        return self

    def _imputer(self, x: np.ndarray) -> np.ndarray:
        ind = np.isnan(x[:, self.avec_manque_]).astype(float)
        return np.hstack([np.where(np.isnan(x), self.mediane_, x), ind])

    def transform(self, X) -> np.ndarray:
        return (self._imputer(self._brut(X)) - self.moyenne_) / self.ecart_


class _Modele(RegressorMixin, BaseEstimator):
    """Base : prétraitement commun, repli sur une constante quand l'apprentissage est trop petit."""

    nom = ""
    min_exemples = 3

    def __init__(self, reglages: dict | None = None, colonnes=COLONNES):
        self.reglages = reglages
        self.colonnes = colonnes
        self.par = reglages_modeles(reglages)
        self.pre = Pretraitement(colonnes)
        self.constante_ = 0.0
        self.regresseur_ = None

    def fit(self, X, y):
        y = np.asarray(y, float)
        ok = ~np.isnan(y)
        X, y = X.loc[ok] if hasattr(X, "loc") else X[ok], y[ok]
        if len(y) == 0:            # aucune paire d'apprentissage : croissance nulle (retour au niveau de référence)
            self.constante_, self.regresseur_ = 0.0, None
            return self
        self.pre.fit(X)
        self.annees_ = X["annee"].to_numpy(float) if "annee" in getattr(X, "columns", []) else None
        self.fond_ = self.pre.transform(X)
        self.constante_ = float(y.mean()) if len(y) else 0.0
        self.regresseur_ = self._ajuster(self.fond_, y) if len(y) >= self.min_exemples else None
        return self

    def predict(self, X) -> np.ndarray:
        if self.regresseur_ is None:
            return np.full(len(X), self.constante_)
        with threadpool_limits(limits=1):
            return self.regresseur_.predict(self.pre.transform(X))

    def contributions(self, X) -> pd.DataFrame:     # pragma: no cover - surchargé
        raise NotImplementedError

    def _regrouper(self, c: np.ndarray) -> pd.DataFrame:
        """Additionne chaque indicatrice de manque à sa variable d'origine."""
        out = pd.DataFrame(c[:, :len(self.pre.colonnes)].copy(), columns=self.pre.colonnes)
        for k, j in enumerate(self.pre.avec_manque_):
            out.iloc[:, j] += c[:, len(self.pre.colonnes) + k]
        return out


class Ridge(_Modele):
    """Régression ridge (RidgeCV, alphas de la config), variables standardisées."""

    nom = "ridge"

    def _ajuster(self, Z, y):
        return RidgeCV(alphas=list(self.par["alphas_ridge"])).fit(Z, y)

    @property
    def coefficients_standardises(self) -> pd.Series:
        if self.regresseur_ is None:
            return pd.Series(0.0, index=getattr(self.pre, "noms_", self.pre.colonnes))
        return pd.Series(self.regresseur_.coef_, index=self.pre.noms_)

    def contributions(self, X) -> pd.DataFrame:
        """Contribution de chaque variable (coefficient × valeur standardisée), en points de log-croissance."""
        z = self.pre.transform(X)
        coef = self.coefficients_standardises.to_numpy()
        c = self._regrouper(z * coef)
        c.index = getattr(X, "index", None)
        return c


class _Lineaire:
    """Régresseur linéaire minimal (coef_, intercept_, predict) pour le ridge contraint."""

    def __init__(self, coef, intercept, alpha):
        self.coef_, self.intercept_, self.alpha_ = np.asarray(coef, float), float(intercept), float(alpha)

    def predict(self, Z):
        return Z @ self.coef_ + self.intercept_


def _moindres_carres_bornes(Z, yc, alpha, bornes) -> np.ndarray:
    """min ‖yc − Z b‖² + alpha ‖b‖² sous bornes, par L-BFGS-B (Z centré, ordonnée à l'origine non pénalisée)."""
    def f(b):
        r = yc - Z @ b
        return float(r @ r + alpha * b @ b), -2.0 * Z.T @ r + 2.0 * alpha * b
    return minimize(f, np.zeros(Z.shape[1]), jac=True, method="L-BFGS-B", bounds=bornes,
                    options={"maxiter": 500, "ftol": 1e-12, "gtol": 1e-9}).x


class RidgeContraint(Ridge):
    """Ridge à coefficients de signaux bornés ≥ 0 (signaux orientés « plus haut = plus favorable ») ; retards de
    montant, pente, nombre d'années et indicatrices de manque libres. Même pénalité L2 ; alpha choisi parmi
    `alphas_ridge` par validation temporelle interne (pour chaque année v > première : apprentissage sur les années
    < v, mesure sur v), sinon (une seule année) par RidgeCV non contraint."""

    nom = "ridge_contraint"

    def _bornes(self):
        return [(0.0, None) if n in SIGNAUX else (None, None) for n in self.pre.noms_]

    def _ajuster(self, Z, y):
        bornes = self._bornes()
        yc = y - y.mean()
        alphas = list(self.par["alphas_ridge"])
        erreurs = {}
        if self.annees_ is not None:
            ans = np.unique(self.annees_)
            for v in ans[1:]:
                tr, va = self.annees_ < v, self.annees_ == v
                if tr.sum() < 3 or va.sum() < 1:
                    continue
                zt = Z[tr] - Z[tr].mean(axis=0)
                for a in alphas:
                    b = _moindres_carres_bornes(zt, y[tr] - y[tr].mean(), a, bornes)
                    pred = (Z[va] - Z[tr].mean(axis=0)) @ b + y[tr].mean()
                    erreurs.setdefault(a, []).append(float(np.mean((y[va] - pred) ** 2)))
        if erreurs:
            alpha = min(alphas, key=lambda a: (np.mean(erreurs[a]), -a))
        else:
            alpha = float(RidgeCV(alphas=alphas).fit(Z, y).alpha_)
        b = _moindres_carres_bornes(Z, yc, alpha, bornes)
        return _Lineaire(b, y.mean(), alpha)


class Gbm(_Modele):
    """Gradient boosting peu profond ; monotone croissant en s_budget et s_tendance."""

    nom = "gbm"
    min_exemples = 5

    def _ajuster(self, Z, y):
        p = self.par["gbm"]
        mono = np.zeros(Z.shape[1], dtype=int)
        for s in self.par["monotones_positifs"]:
            mono[self.pre.colonnes.index(s)] = 1
        with threadpool_limits(limits=1):      # petits jeux : un seul fil évite la sur-souscription d'OpenMP
            return HistGradientBoostingRegressor(
                max_depth=p["max_depth"], min_samples_leaf=p["min_samples_leaf"], max_iter=p["max_iter"],
                learning_rate=p["learning_rate"], l2_regularization=p["l2_regularization"], monotonic_cst=mono,
                early_stopping=False, random_state=p["random_state"]).fit(Z, y)

    def contributions(self, X, fond: int = 60) -> pd.DataFrame:
        """Dépendance partielle signée : f(x) − moyenne de f(x avec la variable j remplacée par celle de l'apprentissage)."""
        z = self.pre.transform(X)
        base = self.predict(X)
        bg = self.fond_
        if len(bg) > fond:
            bg = bg[np.random.default_rng(self.par["gbm"]["random_state"]).choice(len(bg), fond, replace=False)]
        ncol = len(self.pre.colonnes)
        out = np.zeros((len(z), ncol))
        for j in range(ncol):
            cols = [j] + [ncol + k for k, jj in enumerate(self.pre.avec_manque_) if jj == j]
            if self.regresseur_ is None:
                continue
            moy = np.zeros(len(z))
            for b in bg:
                zz = z.copy()
                zz[:, cols] = b[cols]
                with threadpool_limits(limits=1):
                    moy += self.regresseur_.predict(zz)
            out[:, j] = base - moy / len(bg)
        return pd.DataFrame(out, columns=self.pre.colonnes, index=getattr(X, "index", None))


def creer(nom: str, reglages: dict | None = None):
    """Instancie un candidat par son nom (voir NOMS)."""
    if nom not in NOMS:
        raise ValueError(f"modèle inconnu : {nom} (attendu : {', '.join(NOMS)})")
    cls = {"ridge": Ridge, "ridge_contraint": RidgeContraint, "gbm": Gbm}[nom.removesuffix("_pool").removesuffix("_relatif")]
    return cls(reglages, COLONNES_PROPRE if formulation(nom) == "propre" else COLONNES)
