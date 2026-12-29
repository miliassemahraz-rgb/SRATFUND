"""Prévisions J6 : priorités et aides à court terme (2027-2028, testé sur le passé) et à moyen terme
(2028-2034, non testé), segments d'entreprises et matrice des opportunités pour un cabinet de conseil.

Un score dit qu'une priorité ressemble, sur les signaux mesurés, à celles qui ont reçu plus d'aides l'année
suivante. Il n'établit pas de causalité et sa fiabilité n'a pas été vérifiée par des humains.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone

import numpy as np
import pandas as pd

from ..config import RESULTS
from . import causalite as C
from . import models as M
from .causalite_variante import HORIZON_VARIANTE, SUFFIXE, base_model, delta_for
from .models import FAMILIES, FEATURES, FEATURES_B_GROWTH, FEATURES_BPLUS, growth_ref, predict_budget
from .programme import PROG_DIR
from .coverage import GROUP_NEW, HORS_PREVISION, MEDIUM_COPY, coverage_meta
from .signals import next_year_coverage, normalise, r_inputs, raw_sources, signals

UP = {"forte hausse": 1, "hausse": 1, "stable": 0, "baisse": -1}
HIDDEN = "non affichée"
MATRIX_SCORE = {True: "score du modèle retenu (croissance prévue)",
                False: "rang des aides des 12 derniers mois plus les appels programmés connus par an (budget "
                       "des appels sur deux ans divisé par deux), tendances non affichées"}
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


GROUPS = ("financée", GROUP_NEW, "sans aide ni appel programmé")


def assemble(raw: pd.DataFrame, norm: pd.DataFrame, score: pd.Series, ref: pd.Series, band: tuple,
             weights: dict, horizon: str, modele: str, teste: bool, shrink: float = 1.0,
             shown: bool = True, couverture: pd.Series | None = None, naive: pd.Series | None = None,
             unranked: pd.Series | None = None) -> pd.DataFrame:
    """raw : signaux bruts (index priority_id, avec `sources`) ; norm : signaux normalisés ; score : score du
    modèle ; ref : croissances observées (growth_ref) ; band : quantiles (q10, q90) de l'erreur relative ;
    shown : drapeau `tendances_affichees` du test sur le passé (faux : tendances et montants prévus masqués) ;
    couverture, naive : κ_i et part de référence naïve par priorité (NaN si non financée) ; unranked : priorités
    à sortir du classement (rang vide, `non_classee` vrai) ; None en production depuis l'amendement du 13/12/2026
    (aucune priorité « non classée »), paramètre conservé pour la compatibilité.

    Comme dans le test sur le passé (cible mesurée sur les priorités financées en o), classement, tendances et
    montants prévus ne portent que sur les priorités financées (aides des 12 derniers mois > 0). Une priorité sans
    aide mais avec des appels programmés est présentée à part (« nouvelle priorité programmée » : montant = budget
    annuel des appels programmés, sans tendance ni fourchette) ; une priorité sans aide ni appel n'a ni rang ni
    tendance."""
    fams = _families(horizon)
    cur = raw.aide_budget.astype(float).reindex(score.index).fillna(0.0)
    prog = raw.prog_budget.astype(float).reindex(score.index).fillna(0.0)
    funded = cur > 0
    only_prog = ~funded & (prog > 0)
    group = pd.Series(np.select([funded, only_prog], GROUPS[:2], GROUPS[2]), index=score.index)
    sf = score[funded]
    q = (pd.qcut(sf.rank(method="first"), min(4, len(sf)), labels=False) * (4 / min(4, len(sf))) if len(sf)
         else pd.Series(dtype=float)).reindex(score.index)
    pb = predict_budget(sf, cur[funded], ref, shrink).reindex(score.index) if len(sf) else cur * 0
    g = pd.Series(np.where(funded, pb / cur.where(funded, 1) - 1, 0.0), index=score.index)
    # sans aide en cours mais avec des appels programmés : budget annuel des appels programmés (2 ans)
    central = (cur * (1 + g)).where(~only_prog, prog / 2)
    lo = (central * (1 + min(band[0], 0))).clip(lower=0).where(~only_prog)
    hi = (central * (1 + max(band[1], 0))).where(~only_prog)
    pub = (raw["prog_suivante_eur"].astype(float).reindex(score.index).fillna(0.0) > 0
           if "prog_suivante_eur" in raw else pd.Series(None, index=score.index, dtype=object))
    fm = pd.DataFrame({f: norm[cols].mean(axis=1) for f, cols in fams.items()})
    rows = []
    for p in score.index:
        t = conf = None
        if funded[p]:
            if q[p] >= 3:
                t = "forte hausse" if g[p] > 0.25 else "hausse"
            elif q[p] >= 2:
                t = "hausse"
            elif q[p] >= 1:
                t = "stable"
            else:
                t = "baisse"
            d = UP[t]
            same = int(sum(np.sign(fm.loc[p, f] - 0.5) == d for f in fams)) if d else 0
            ac = np.sign(raw.aide_croissance[p])
            if d and prog[p] > 0 and ac == d:
                conf = "haute"
            elif d and same >= 3:
                conf = "moyenne"
            else:
                conf = "basse"
        rows.append({"priority_id": p, "horizon": horizon, "score": float(score[p]), "tendance": t,
                     "croissance": float(g[p]) if funded[p] else np.nan,
                     "budget_bas": float(min(lo[p], central[p])) if not only_prog[p] else np.nan,
                     "budget_central": float(central[p]),
                     "budget_haut": float(max(hi[p], central[p])) if not only_prog[p] else np.nan,
                     "confiance": conf, "base_programmee": bool(only_prog[p]), "groupe": group[p],
                     "appels_annee_suivante_publies": pub[p], "modele": modele, "teste": teste,
                     "signaux_principaux": _contributions(norm.loc[p], weights, fams, raw.sources[p])})
    out = pd.DataFrame(rows)
    out["budget_actuel"] = cur.to_numpy()
    nan = pd.Series(np.nan, index=score.index)
    out["couverture_priorite"] = (couverture.reindex(score.index) if couverture is not None else nan).to_numpy(float)
    out["part_reference_naive"] = (naive.reindex(score.index) if naive is not None else nan).to_numpy(float)
    unr = (unranked.reindex(score.index).fillna(False).astype(bool) if unranked is not None
           else pd.Series(False, index=score.index))
    out["non_classee"] = (unr & funded).to_numpy()
    if not shown:
        out = hide_trends(out, prog.to_numpy())
        rank = out.budget_actuel.where(~out.non_classee).rank(ascending=False, method="min").astype("Int64")
    else:
        rank = out.score.where((out.groupe == GROUPS[0]) & ~out.non_classee).rank(
            ascending=False, method="min").astype("Int64")
    out.insert(3, "rang", rank)
    return out.sort_values(["rang", "budget_central"], ascending=[True, False], na_position="last"
                           ).reset_index(drop=True)


def hide_trends(out: pd.DataFrame, prog) -> pd.DataFrame:
    """Le modèle n'a pas battu les références naïves sur 2026 : ni tendance, ni montant prévu. Le score (axe de
    la matrice) devient le rang des aides des 12 derniers mois plus le budget annuel des appels programmés connus
    (prog_budget couvre 24 mois : divisé par 2, comme pour le montant central d'une priorité sans aide en cours)."""
    out = out.copy()
    out[["tendance", "confiance"]] = HIDDEN
    out[["croissance", "budget_bas", "budget_central", "budget_haut"]] = np.nan
    out["score"] = (out.budget_actuel + np.asarray(prog, float) / 2).rank(pct=True)
    return out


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
        # D4 : hors prévision = sans aide ni appel programmé ; exclu des médianes, jamais « priorité d'action »
        hp = (s.priority_id.map(fc.groupe) == GROUPS[2]) if "groupe" in fc.columns else pd.Series(False, index=s.index)
        s["quadrant"] = HORS_PREVISION
        if (~hp).any():
            k = s[~hp]
            hi_g, hi_a = k.score > k.score.median(), k.accessibilite > k.accessibilite.median()
            s.loc[~hp, "quadrant"] = np.select([hi_g & hi_a, hi_g, hi_a],
                                               ["priorité d'action", "à surveiller", "niche accessible"], "secondaire")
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


def _causality(path, target_year: int) -> tuple[pd.Series, pd.Series | None, dict | None]:
    """Lit `causalite.json` (H-38) : années d'entrée, Δθ de l'année `target_year` (None si l'effet n'est pas
    démontré) et bloc `meta["causalite"]`. Fichier absent : aucune année, pas de Δθ, pas de bloc."""
    if not path.exists():
        return pd.Series(dtype="Int64"), None, None
    raw = path.read_bytes()
    res = json.loads(raw.decode("utf-8"))
    decision = (res.get("decision") or {}).get("decision")
    variant = res.get("variante") or {}
    E = pd.Series({r["priority_id"]: r["annee"] for r in res.get("annees_entree", [])}, dtype="Int64")
    delta = None
    if decision == C.DEMONTRE:
        theta = {e: variant["theta_production"].get(str(e)) for e in C.DELAIS_APRES}      # null : Δθ = 0
        delta = delta_for(E, target_year, theta)
    meta = {"fichier": path.name, "sha256": hashlib.sha256(raw).hexdigest(), "decision": decision,
            "adoptee": bool(variant.get("adoptee", False)), "mention": C.MENTION_CAUSALE}
    return E, delta, meta


def forecast(run, version: str, asof: str | None = None) -> dict:
    from .segments import segments
    asof = asof or date.today().isoformat()
    bt = json.loads((RESULTS / "forecast" / "backtest.json").read_text(encoding="utf-8"))
    w, modele = bt["poids_A"], bt["modele_retenu"]
    base = base_model(modele)          # H-38 : « + causal » ne s'applique qu'à l'horizon court
    shown = bool(bt.get("tendances_affichees", False))
    out = RESULTS / "forecast" / version
    out.mkdir(parents=True, exist_ok=True)
    ref_year = int(asof[:4]) - 1 if asof[5:] < "12-01" else int(asof[:4])   # dernière année (presque) complète
    entry_year, delta, causal = _causality(out / "causalite.json", ref_year + 1)
    if modele.endswith(SUFFIXE) and (delta is None or not causal["adoptee"]):
        raise RuntimeError("backtest.json retient la variante causale mais causalite.json de la version ne la "
                           "justifie pas : lancer forecast-causalite")
    ref = growth_ref(M.target(ref_year - 1), M.target(ref_year))       # croissances observées sur un an
    pg = M.past_growth(ref_year)                                        # croissance passée, variable de B
    coef = pd.Series(bt["coefficients_B"])[FEATURES_B_GROWTH]
    frames, sig_all, fa, fb, prosp = [], [], [], [], None
    sources = raw_sources(version)
    for horizon, kind, teste in (("2027-2028", "court", True), ("2028-2034", "moyen", False)):
        raw = signals(asof, kind, raw=sources).set_index("priority_id")
        norm = normalise(raw.reset_index()).set_index("priority_id")
        fams = _families(horizon)
        a = sum(pd.DataFrame({f: norm[c].mean(axis=1) for f, c in fams.items()})[f] * v for f, v in w.items())
        X = norm[FEATURES].copy()
        if horizon == "2028-2034":
            X["prog_budget"] = X["mff_poids"]
        if pg is None and base != "A":
            raise RuntimeError(f"croissance passée {ref_year - 1}-{ref_year} indisponible : modèle B impossible")
        X["croissance_passee"] = pg.reindex(X.index).fillna(0.0) if pg is not None else 0.0
        b = X[FEATURES_B_GROWTH].astype(float) @ coef + float(bt["intercept_B"])
        scores = {"A": a, "B": b, "A+B": (a.rank(pct=True) + b.rank(pct=True)) / 2,
                  "C": raw["prog_suivante"].astype(float)}          # H-33 : C sans réglage
        rin = r_inputs(asof, raw=sources)                            # J7 : R, κ_i, prévision prospective
        rr = M.score_r(rin["connus"], rin["aides_ip"], rin["kappa_p"], -pg if pg is not None else None)
        scores["R"] = rr.score.reindex(a.index)
        couverture = rr.couverture_priorite.reindex(a.index)
        funded = raw.aide_budget.astype(float).reindex(a.index).fillna(0.0) > 0
        naive = (rr.part_reference_naive.reindex(a.index) if base == "R"
                 else pd.Series(0.0, index=a.index).where(funded))
        unranked = None      # amendement du 13/12 : plus de priorité « non classée » (colonne conservée, False)
        if base == "B+":
            X["prog_suivante"] = norm["prog_suivante"]
            coef_p = pd.Series(bt["coefficients_B+"])[FEATURES_BPLUS]
            scores["B+"] = X[FEATURES_BPLUS].astype(float) @ coef_p + float(bt["intercept_B+"])
        score = scores[base]
        court = horizon == HORIZON_VARIANTE
        effet = variante = pd.Series(np.nan, index=score.index)
        if court and delta is not None:
            effet = delta.reindex(score.index).fillna(0.0)
            variante = score + effet
        nom = modele if court else base
        if court and modele.endswith(SUFFIXE):
            score = variante
        band = bt["fourchettes_relatives"][nom]
        frame = assemble(raw, norm, score, ref, band, w, horizon, nom, teste, bt["retrait_vers_mediane"][nom],
                         shown=shown, couverture=couverture, naive=naive, unranked=unranked)
        frame["annee_entree_phare"] = entry_year.reindex(frame.priority_id).array
        frame["effet_annonce"] = effet.reindex(frame.priority_id).to_numpy(float)
        frame["score_variante_causale"] = variante.reindex(frame.priority_id).to_numpy(float)
        frames.append(frame)
        if horizon == "2027-2028":
            rk = lambda x: x.where(funded).rank(ascending=False, method="min").astype("Int64")
            prosp = pd.DataFrame({"priority_id": a.index, "score_C": scores["C"].to_numpy(float),
                                  "score_R": scores["R"].to_numpy(float),
                                  "couverture_priorite": couverture.to_numpy(float),
                                  "rang_C": rk(scores["C"]).to_numpy(), "rang_R": rk(scores["R"]).to_numpy()})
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
    prosp.to_parquet(out / "prospective_c_r.parquet", index=False)      # figée : comparée à la cible 2027
    sha = hashlib.sha256((out / "prospective_c_r.parquet").read_bytes()).hexdigest()
    m26 = bt["mesure_2026"]
    meta = {"version": version, "asof": asof, "run_id": run.id, "modele": modele, "poids_A": w,
            "alpha_B": bt.get("alpha_B"), "croissances_reference": f"{ref_year - 1}-{ref_year}",
            "horizons": {"2027-2028": "testé sur le passé (plis glissants 2021-2024, mesure 2026, un an d'avance)",
                         "2028-2034": "non testé : proposition de budget en négociation"},
            "unite_budget": "euros par an, budget pondéré des appels déclinés",
            "appels_programmes": programmed_coverage(),
            "tendances_affichees": shown, "regle_affichage": bt.get("regle_affichage"),
            "regle_verdict": bt.get("regle_verdict"), "mention_exploratoire": bt.get("mention_exploratoire"),
            "candidats_2026": m26["modeles"],
            "score_matrice": MATRIX_SCORE[shown],
            "backtest_2026": m26["modeles"][modele], "references_2026": m26["references"],
            "couverture_annee_suivante": coverage_meta(next_year_coverage(asof, raw=sources), bt),
            "mention_moyen_terme": MEDIUM_COPY if base in ("C", "R") else None,
            "mention_J7": bt.get("mention_J7"), "adoption_R": bt.get("adoption_R"),
            "prospective": {"fichier": "prospective_c_r.parquet", "sha256": sha, "cible": 2027,
                            "comparaison": "aides 2027, lisibles vers janvier 2028"},
            "causalite": causal,
            "avertissement": "Un score n'établit pas de causalité ; fiabilité non vérifiée par des humains.",
            "date": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("forecast", {"priorites": int(fc.priority_id.nunique()), "segments": int(seg.segment.nunique()),
                           "opportunites": len(opp)})
    return {"forecast": fc, "segments": seg, "opportunities": opp, "meta": meta}
