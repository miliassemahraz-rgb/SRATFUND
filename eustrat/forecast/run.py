"""Prévisions J6 : priorités et aides à court terme (2027-2028, testé sur le passé) et à moyen terme
(2028-2034, non testé), segments d'entreprises et matrice des opportunités pour un cabinet de conseil.

Un score dit qu'une priorité ressemble, sur les signaux mesurés, à celles qui ont reçu plus d'aides l'année
suivante. Il n'établit pas de causalité et sa fiabilité n'a pas été vérifiée par des humains.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from ..config import RESULTS
from .models import FAMILIES, FEATURES, growth_ref, predict_budget, target
from .programme import PROG_DIR
from .signals import normalise, raw_sources, signals

UP = {"forte hausse": 1, "hausse": 1, "stable": 0, "baisse": -1}
FAMILY_SOURCE = {"politique": "politique", "aides": "aides", "programmation": "programmation", "contexte": "contexte"}


def _families(horizon: str) -> dict:
    """Moyen terme : la part de la programmation passe sur la proposition de budget 2028-2034 (mff_poids)."""
    f = {k: list(v) for k, v in FAMILIES.items()}
    f["programmation"] = ["mff_poids"] if horizon == "2028-2034" else ["prog_budget"]
    return f


def _contributions(norm_row: pd.Series, weights: dict, fams: dict, sources: dict) -> str:
    c = []
    for fam, cols in fams.items():
        for col in cols:
            c.append({"signal": col, "famille": fam, "contribution": round(weights[fam] / len(cols) * float(norm_row[col]), 4),
                      "source": sources.get(FAMILY_SOURCE[fam]) if col != "mff_poids" else sources.get("mff")})
    return json.dumps(sorted(c, key=lambda x: -x["contribution"])[:3], ensure_ascii=False)


def assemble(raw: pd.DataFrame, norm: pd.DataFrame, score: pd.Series, ref: pd.Series, band: tuple,
             weights: dict, horizon: str, modele: str, teste: bool, shrink: float = 1.0) -> pd.DataFrame:
    """raw : signaux bruts (index priority_id, avec `sources`) ; norm : signaux normalisés ; score : score du
    modèle ; ref : croissances observées (growth_ref) ; band : quantiles (q10, q90) de l'erreur relative."""
    fams = _families(horizon)
    q = pd.qcut(score.rank(method="first"), 4, labels=False)
    cur = raw.aide_budget.astype(float).reindex(score.index)
    pb = predict_budget(score, cur, ref, shrink)
    g = pd.Series(np.where(cur > 0, pb / cur.where(cur > 0, 1) - 1, 0.0), index=score.index)
    prog = raw.prog_budget.astype(float).reindex(score.index).fillna(0.0)
    only_prog = (cur <= 0) & (prog > 0)
    # aucune aide en cours mais des appels déjà programmés : budget annuel des appels programmés (2 ans)
    central = (cur * (1 + g)).where(~only_prog, prog / 2)
    lo = (central * (1 + min(band[0], 0))).clip(lower=0).to_numpy()
    hi = (central * (1 + max(band[1], 0))).to_numpy()
    fm = pd.DataFrame({f: norm[cols].mean(axis=1) for f, cols in fams.items()})
    rows = []
    for p in score.index:
        if cur[p] <= 0 and prog[p] <= 0:
            t = "stable"                              # aucune aide en cours ni programmée : rien à faire croître
        elif only_prog[p]:
            t = "hausse"                              # partira de zéro : seuls les appels programmés comptent
        elif q[p] == 3:
            t = "forte hausse" if g[p] > 0.25 else "hausse"
        elif q[p] == 2:
            t = "hausse"
        elif q[p] == 1:
            t = "stable"
        else:
            t = "baisse"
        d = UP[t]
        same = int(sum(np.sign(fm.loc[p, f] - 0.5) == d for f in fams)) if d else 0
        ac = np.sign(raw.aide_croissance[p])
        if only_prog[p]:
            conf = "basse"
        elif d and prog[p] > 0 and ac == d:
            conf = "haute"
        elif d and same >= 3:
            conf = "moyenne"
        else:
            conf = "basse"
        rows.append({"priority_id": p, "horizon": horizon, "score": float(score[p]), "tendance": t,
                     "croissance": float(g[p]), "budget_bas": float(min(lo[score.index.get_loc(p)], central[p])),
                     "budget_central": float(central[p]),
                     "budget_haut": float(max(hi[score.index.get_loc(p)], central[p])), "confiance": conf, "base_programmee": bool(only_prog[p]),
                     "modele": modele, "teste": teste,
                     "signaux_principaux": _contributions(norm.loc[p], weights, fams, raw.sources[p])})
    out = pd.DataFrame(rows)
    out.insert(3, "rang", out.score.rank(ascending=False, method="min").astype(int))
    return out.sort_values("rang").reset_index(drop=True)


def opportunities(fc: pd.DataFrame, seg: pd.DataFrame, programmed: pd.DataFrame) -> pd.DataFrame:
    """Croissance prévue × accessibilité, par segment. Un segment sans entreprise sur une priorité n'y figure pas."""
    rows = []
    fc = fc.set_index("priority_id")
    calls = programmed.groupby("priority_id").topic_id.apply(lambda s: ", ".join(sorted(set(s))))
    for name, s in seg[seg.n_entreprises > 0].groupby("segment"):
        s = s[s.priority_id.isin(fc.index)].copy()
        if s.empty:
            continue
        r = lambda x: x.rank(pct=True) if x.nunique() > 1 else x * 0 + 0.5
        s["accessibilite"] = (r(s.part_contribution) + (1 - r(s.concentration_top10)) + r(s.part_nouveaux)) / 3
        s["croissance"] = s.priority_id.map(fc.croissance)
        s["score"] = s.priority_id.map(fc.score)
        hi_g, hi_a = s.score > s.score.median(), s.accessibilite > s.accessibilite.median()
        s["quadrant"] = np.select([hi_g & hi_a, hi_g, hi_a], ["priorité d'action", "à surveiller", "niche accessible"],
                                  "secondaire")
        s["appels_programmes"] = s.priority_id.map(calls).fillna("")
        rows.append(s)
    cols = list(seg.columns) + ["accessibilite", "croissance", "score", "quadrant", "appels_programmes"]
    return pd.concat(rows, ignore_index=True)[cols] if rows else pd.DataFrame(columns=cols)


def _programmed() -> pd.DataFrame:
    p = PROG_DIR / "links.parquet"
    if not p.exists():
        return pd.DataFrame(columns=["priority_id", "topic_id"])
    l = pd.read_parquet(p, columns=["priority_id", "topic_id", "category"])
    return l[l.category == "décliné"][["priority_id", "topic_id"]]


def programmed_coverage() -> dict:
    """Appels programmés connus (portail) : nombre et années d'ouverture. Les programmes de travail publiés peuvent
    ne couvrir qu'une partie de l'horizon court terme (fin 2026 : 2027 seulement)."""
    p = PROG_DIR / "calls.parquet"
    if not p.exists():
        return {"n": 0, "annees": []}
    c = pd.read_parquet(p, columns=["topic_id", "opening_date"])
    years = pd.to_datetime(c.opening_date, errors="coerce").dt.year.dropna().astype(int)
    return {"n": int(c.topic_id.nunique()), "annees": sorted(set(years.tolist()))}


def forecast(run, version: str, asof: str | None = None) -> dict:
    from sklearn.linear_model import Ridge
    from .backtest import panel
    from .segments import segments
    asof = asof or date.today().isoformat()
    bt = json.loads((RESULTS / "forecast" / "backtest.json").read_text(encoding="utf-8"))
    w, alpha, modele = bt["poids_A"], bt["alpha_B"], bt["modele_retenu"]
    out = RESULTS / "forecast" / version
    out.mkdir(parents=True, exist_ok=True)
    ref_year = int(asof[:4]) - 1 if asof[5:] < "12-01" else int(asof[:4])   # dernière année (presque) complète
    ref = growth_ref(target(ref_year - 2), target(ref_year))          # croissances observées sur deux ans
    pan = panel()
    model = Ridge(alpha=alpha).fit(pan[FEATURES].to_numpy(float), pan.y.to_numpy(float))
    frames, sig_all, fa, fb = [], [], [], []
    sources = raw_sources(version)
    for horizon, kind, teste in (("2027-2028", "court", True), ("2028-2034", "moyen", False)):
        raw = signals(asof, kind, raw=sources).set_index("priority_id")
        norm = normalise(raw.reset_index()).set_index("priority_id")
        fams = _families(horizon)
        a = sum(pd.DataFrame({f: norm[c].mean(axis=1) for f, c in fams.items()})[f] * v for f, v in w.items())
        X = norm[FEATURES].copy()
        if horizon == "2028-2034":
            X["prog_budget"] = X["mff_poids"]
        b = pd.Series(model.predict(X.to_numpy(float)), index=norm.index)
        score = (a.rank(pct=True) + b.rank(pct=True)) / 2 if modele == "A+B" else a
        band = bt["fourchettes_relatives"][modele]
        frames.append(assemble(raw, norm, score, ref, band, w, horizon, modele, teste,
                               bt["retrait_vers_mediane"][modele]))
        sig_all.append(raw.reset_index().assign(horizon=horizon, sources=lambda d: d.sources.map(json.dumps)))
        fa.append(pd.DataFrame({"priority_id": a.index, "horizon": horizon, "score": a.values}))
        fb.append(pd.DataFrame({"priority_id": b.index, "horizon": horizon, "score": b.values}))
    fc = pd.concat(frames, ignore_index=True)
    seg = segments(version)
    prog = _programmed()
    opp = pd.concat([opportunities(fc[fc.horizon == h], seg, prog).assign(horizon=h) for h in fc.horizon.unique()],
                    ignore_index=True)
    for name, df in (("signals", pd.concat(sig_all)), ("forecast_a", pd.concat(fa)), ("forecast_b", pd.concat(fb)),
                     ("forecast", fc), ("segments", seg), ("opportunities", opp)):
        df.to_parquet(out / f"{name}.parquet", index=False)
    meta = {"version": version, "asof": asof, "run_id": run.id, "modele": modele, "poids_A": w, "alpha_B": alpha,
            "croissances_reference": f"{ref_year - 2}-{ref_year}",
            "horizons": {"2027-2028": "testé sur le passé (réglage 2025, mesure 2026)",
                         "2028-2034": "non testé : proposition de budget en négociation"},
            "unite_budget": "euros par an, budget pondéré des appels déclinés",
            "appels_programmes": programmed_coverage(),
            "backtest_2026": bt["mesure_2026"][modele],
            "avertissement": "Un score n'établit pas de causalité ; fiabilité non vérifiée par des humains.",
            "date": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("forecast", {"priorites": int(fc.priority_id.nunique()), "segments": int(seg.segment.nunique()),
                           "opportunites": len(opp)})
    return {"forecast": fc, "segments": seg, "opportunities": opp, "meta": meta}
