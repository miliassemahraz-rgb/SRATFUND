"""Groupes d'entreprises par profil d'activité (exploratoire, H-37).

Variables par entreprise, k-moyennes et silhouette en numpy pur. Aucune
entreprise nommée : le PIC sert d'index interne et n'est jamais publié.
"""
import numpy as np
import pandas as pd

from .segments import UE13

SEED = 20261213
VARIABLES = ["log_projets", "log_montant", "n_priorites", "part_bien_placees", "pme", "ue13", "nouveau"]


def company_features(cp: pd.DataFrame, co: pd.DataFrame, old: set[str], bien_placees: set[str]) -> pd.DataFrame:
    """Variables par entreprise (index `pic`, usage interne)."""
    act = cp[cp["signal"] == "activité"]
    c = co.drop_duplicates("pic").set_index("pic")
    pics = sorted(set(act["pic"]) & set(c.index))
    c = c.loc[pics]
    c = c[~c["natural_person"].fillna(False).astype(bool)]
    act = act[act["pic"].isin(c.index)]
    g = act.groupby("pic")
    F = pd.DataFrame(index=c.index)
    F.index.name = "pic"
    F["n_projets"] = c["n_projects"].astype(float)
    F["montant_eur"] = c["eu_contribution_eur"].astype(float)
    F["n_priorites"] = g["priority_id"].nunique().reindex(F.index).astype(int)
    F["montant_aligne_eur"] = g["eur"].sum().reindex(F.index).astype(float)
    bp = act[act["priority_id"].isin(bien_placees)].groupby("pic")["eur"].sum()
    F["montant_bien_place_eur"] = bp.reindex(F.index).fillna(0.0).astype(float)
    tot = F["montant_aligne_eur"]
    F["log_projets"] = np.log1p(F["n_projets"])
    F["log_montant"] = np.log1p(F["montant_eur"])
    F["part_bien_placees"] = np.where(tot > 0, F["montant_bien_place_eur"] / tot.where(tot > 0, 1.0), 0.0)
    F["pme"] = c["sme"].fillna(False).astype(bool).astype(int)
    F["ue13"] = c["country"].isin(UE13).astype(int)
    F["nouveau"] = (~F.index.isin(old)).astype(int)
    cols = ["n_projets", "montant_eur", "montant_aligne_eur", "montant_bien_place_eur"] + VARIABLES  # n_priorites est dans VARIABLES
    return F[cols]


def standardize(F: pd.DataFrame) -> np.ndarray:
    """(x - moyenne) / écart-type (ddof=0) ; colonne constante -> 0."""
    X = F[VARIABLES].to_numpy(dtype=float)
    mu = X.mean(axis=0)
    sd = X.std(axis=0, ddof=0)
    out = np.zeros_like(X)
    ok = sd > 0
    out[:, ok] = (X[:, ok] - mu[ok]) / sd[ok]
    return out


def _d2(X: np.ndarray, C: np.ndarray) -> np.ndarray:
    return ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)


def _plusplus(X: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    n = len(X)
    C = [X[rng.integers(n)]]
    for _ in range(1, k):
        d = _d2(X, np.array(C)).min(axis=1)
        s = d.sum()
        p = d / s if s > 0 else np.full(n, 1.0 / n)
        C.append(X[rng.choice(n, p=p)])
    return np.array(C)


def _remplir_vides(X: np.ndarray, C: np.ndarray, lab: np.ndarray, dist: np.ndarray) -> None:
    """Chaque groupe vide reprend un point distinct : le plus éloigné de son centre, hors singletons."""
    k = len(C)
    sizes = np.bincount(lab, minlength=k)
    dist = dist.astype(float).copy()
    for j in range(k):
        if sizes[j] > 0:
            continue
        ok = sizes[lab] > 1
        if not ok.any():
            continue
        far = int(np.where(ok, dist, -1.0).argmax())
        sizes[lab[far]] -= 1
        C[j] = X[far]
        lab[far] = j
        sizes[j] = 1
        dist = np.minimum(dist, ((X - X[far]) ** 2).sum(axis=1))  # écarte aussi les doublons du point repris
        dist[far] = -1.0


def _lloyd(X: np.ndarray, C: np.ndarray, max_iter: int = 100) -> tuple[np.ndarray, float]:
    k = len(C)
    n = len(X)
    lab = None
    converged = False
    for _ in range(max_iter):
        D = _d2(X, C)
        new = D.argmin(axis=1)
        if lab is not None and (new == lab).all():
            converged = True
            break
        lab = new
        for j in range(k):
            m = lab == j
            if m.any():
                C[j] = X[m].mean(axis=0)
        _remplir_vides(X, C, lab, D[np.arange(n), lab])
    if not converged:
        D = _d2(X, C)
        lab = D.argmin(axis=1)
        _remplir_vides(X, C, lab, D[np.arange(n), lab])
    return lab, float(((X - C[lab]) ** 2).sum())


def kmeans(X: np.ndarray, k: int, n_init: int = 20, seed: int = SEED) -> tuple[np.ndarray, float]:
    """K-moyennes (k-means++, Lloyd) ; meilleur départ = plus petite inertie."""
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(n_init):
        lab, inertia = _lloyd(X, _plusplus(X, k, rng))
        if best is None or inertia < best[1]:
            best = (lab, inertia)
    lab, inertia = best
    ids = np.unique(lab)
    order = sorted(ids, key=lambda j: (-(lab == j).sum(), int(np.flatnonzero(lab == j)[0])))
    remap = {int(old): new for new, old in enumerate(order)}
    return np.array([remap[int(v)] for v in lab]), inertia


def silhouette(X: np.ndarray, labels: np.ndarray, sample: int = 3000, seed: int = SEED) -> float:
    """Silhouette moyenne (sur un échantillon si n > sample)."""
    n = len(X)
    if n > sample:
        idx = np.random.default_rng(seed).choice(n, sample, replace=False)
        X, labels = X[idx], labels[idx]
    D = np.vstack([np.sqrt(_d2(X[i:i + 256], X)) for i in range(0, len(X), 256)])  # par blocs : pas de tenseur n x n x d
    groups = np.unique(labels)
    s = np.zeros(len(X))
    for i in range(len(X)):
        own = labels == labels[i]
        if own.sum() <= 1:
            continue
        a = D[i, own].sum() / (own.sum() - 1)
        others = [D[i, labels == g].mean() for g in groups if g != labels[i]]
        if not others:
            continue
        b = min(others)
        m = max(a, b)
        s[i] = (b - a) / m if m > 0 else 0.0
    return float(s.mean())


def choose_k(X: np.ndarray, ks=(3, 4, 5, 6)) -> tuple[int, np.ndarray, dict[int, float]]:
    """k de meilleure silhouette (égalité -> plus petit k)."""
    sil, labs = {}, {}
    for k in ks:
        labs[k], _ = kmeans(X, k)
        sil[k] = silhouette(X, labs[k])
    best = min(ks, key=lambda k: (-sil[k], k))
    return best, labs[best], sil


MIN_GROUPE = 10
SANS_OBJET = "sans objet (aucun montant reçu)"
AUTRES = "autres"


def nom_groupe(g: dict, ref: dict) -> str:
    """Nom par règles (aucun mot de tendance) ; `ref` = statistiques de l'ensemble des entreprises."""
    pme = g["part_pme"]
    if pme >= 0.75:
        base = "PME"
    elif pme <= 0.25:
        base = "Entreprises hors PME"
    else:
        base = f"PME et hors PME ({round(100 * pme)} % de PME)"
    if g["part_nouveaux"] >= 0.75:
        base += " primo-accédantes"
    elif g["part_nouveaux"] <= 0.25:
        base += " habituées"
    parts = [base]
    if g["part_ue13"] >= 0.5:
        parts.append("surtout UE-13")
    if g["mediane_n_projets"] < ref["mediane_n_projets"]:
        parts.append("peu de projets")
    elif g["mediane_n_projets"] > ref["p75_n_projets"]:
        parts.append("nombreux projets")
    if g["mediane_n_priorites"] > ref["p75_n_priorites"]:
        parts.append("nombreuses priorités")
    if g["part_montant_bien_placees"] >= ref["part_montant_bien_placees"] + 0.10:
        parts.append("montant surtout dans les priorités bien placées par C")
    if g["mediane_montant_eur"] == 0:
        parts.append("montant reçu médian nul")
    return ", ".join(parts)


def _part_bien_placees(act: pd.DataFrame, bien_placees: set[str]) -> float:
    tot = float(act["eur"].sum())
    if tot <= 0:
        return 0.0
    return float(act.loc[act["priority_id"].isin(bien_placees), "eur"].sum()) / tot


def group_table(F: pd.DataFrame, labels: np.ndarray, cp_act: pd.DataFrame, bien_placees: set[str],
                names: dict[str, str]) -> tuple[pd.DataFrame, dict]:
    """Profil par groupe ; groupes < MIN_GROUPE fusionnés dans « autres » (non publié s'il reste < MIN_GROUPE)."""
    labels = np.asarray(labels)
    cp_act = cp_act[cp_act["pic"].isin(F.index)]
    tot_prio = cp_act.groupby("priority_id")["eur"].sum()
    tot_prio = tot_prio[tot_prio > 0]
    ref = {
        "mediane_n_projets": float(F["n_projets"].median()),
        "p75_n_projets": float(F["n_projets"].quantile(0.75)),
        "p75_n_priorites": float(F["n_priorites"].quantile(0.75)),
        "part_montant_bien_placees": _part_bien_placees(cp_act, bien_placees),
    }
    ids, counts = np.unique(labels, return_counts=True)
    gros = [int(j) for j, c in zip(ids, counts) if c >= MIN_GROUPE]
    gros.sort(key=lambda j: (-int((labels == j).sum()), j))
    petits = [int(j) for j, c in zip(ids, counts) if c < MIN_GROUPE]
    membres = {str(j): F.index[labels == j] for j in gros}
    reste = F.index[np.isin(labels, petits)] if petits else F.index[:0]
    publier_autres = len(reste) >= MIN_GROUPE
    if publier_autres:
        membres[AUTRES] = reste
    info = {"entreprises_non_publiees": 0 if publier_autres else int(len(reste)),
            "groupes_fusionnes": len(petits)}

    rows = []
    for nom, pics in membres.items():
        Fg = F.loc[pics]
        act = cp_act[cp_act["pic"].isin(pics)]
        g = {
            "effectif": int(len(Fg)),
            "mediane_n_projets": float(Fg["n_projets"].median()),
            "mediane_montant_eur": float(Fg["montant_eur"].median()),
            "mediane_n_priorites": float(Fg["n_priorites"].median()),
            "mediane_part_bien_placees": float(Fg["part_bien_placees"].median()),
            "part_pme": float(Fg["pme"].mean()),
            "part_ue13": float(Fg["ue13"].mean()),
            "part_nouveaux": float(Fg["nouveau"].mean()),
        }
        eur_g = act.groupby("priority_id")["eur"].sum().reindex(tot_prio.index).fillna(0.0)
        cls = pd.DataFrame({"pid": tot_prio.index, "part": (eur_g / tot_prio).to_numpy(), "eur": eur_g.to_numpy()})
        cls = cls[cls["eur"] > 0].sort_values(["part", "eur", "pid"], ascending=[False, False, True]).head(5)
        g["priorites_principales"] = (" ; ".join(f"{p} {names.get(p, '')}".strip() for p in cls["pid"])
                                      or SANS_OBJET)
        if float(act["eur"].sum()) > 0:
            g["part_montant_bien_placees"] = _part_bien_placees(act, bien_placees)
        else:                                       # aucun montant aligné : parts non définies, pas 0
            g["part_montant_bien_placees"] = g["mediane_part_bien_placees"] = float("nan")
        g["groupe"] = AUTRES if nom == AUTRES else nom_groupe(g, ref)
        rows.append(g)

    vus: dict[str, int] = {}
    for g in rows:
        if g["groupe"] == AUTRES:
            continue
        vus[g["groupe"]] = vus.get(g["groupe"], 0) + 1
        if vus[g["groupe"]] > 1:
            g["groupe"] = f"{g['groupe']} (groupe {vus[g['groupe']]})"
    cols = ["groupe", "effectif", "mediane_n_projets", "mediane_montant_eur", "mediane_n_priorites",
            "mediane_part_bien_placees", "part_pme", "part_ue13", "part_nouveaux", "priorites_principales",
            "part_montant_bien_placees"]
    return pd.DataFrame(rows, columns=cols), info
