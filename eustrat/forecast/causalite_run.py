"""Assemblage de l'étude H-38 : la règle d'abord, puis le calcul, puis `causalite.json` et les deux CSV.

Spec : docs/superpowers/specs/2026-12-29-causalite-design.md. Estimation causale sous hypothèses
(tendances parallèles, pas d'autre changement simultané propre aux priorités entrées). Les effets ne sont
publiés qu'en moyenne, par vague et par délai. `backtest.json` n'est réécrit que si la variante est adoptée.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import RESULTS, ROOT
from ..report.facts import fnum
from . import backtest as B
from . import causalite as C
from . import causalite_variante as V
from .exploratoire import fingerprints
from .history import HIST

OUT_JSON = "causalite.json"
OUT_DELAIS = "causalite_delais.csv"
OUT_SITE = "causalite_site.csv"
HEADERS_DELAIS = {"delai": "Délai (années)", "effet": "Effet (écart de log)", "bas": "Bas (95 %)",
                  "haut": "Haut (95 %)", "n_traites": "Priorités traitées", "statut": "Statut", "mention": "Mention"}
ESTIME = "estimé"
PAR_CONSTRUCTION = "0 par construction"
MENTION_SCORE = "Un score n'établit pas de lien de cause à effet."
# Textes fixes : aucun effectif de priorités codé en dur (l'effectif réel est publié sous la clé `vagues`)
LIMITES = (
    "Double compte possible avec les appels programmés que le modèle C contient déjà : c'est le test sur le passé "
    "qui tranche.",
    "Pour 2027, seules les priorités entrées en 2025 (délai 2) ou 2026 (délai 1) reçoivent le signal ; seules les "
    "priorités de la vague 2025 sont concernées (aucune entrée nouvelle en 2026 au 29/12/2026).",
    "Effets moyens seulement, par vague et par délai, jamais par priorité.",
    "Intervalles larges : peu de priorités traitées et 6 années de budgets.",
    "Le contrôle à effets fixes peut être biaisé avec des entrées échelonnées.",
    "Les vagues 2019, 2020 et 2021 n'ont pas d'année avant l'entrée dans la série : elles ne sont ni traitées ni "
    "témoins.",
)
_ENTREE = ["priority_id", "annee", "doc_id", "date", "url", "doc_type"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(x):
    """Valeur JSON : clés en texte, types numpy/pandas convertis, valeurs absentes (NaN, NA) en None."""
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, pd.Series):
        return _clean(x.to_dict())
    if x is None or x is pd.NA:
        return None
    if isinstance(x, (bool, np.bool_)):
        return bool(x)
    if isinstance(x, (int, np.integer)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        return float(x) if np.isfinite(x) else None
    return x


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False), encoding="utf-8")


def _write_rule_first(path: Path, run) -> dict:
    """Écrit la règle (seuil § 6 et adoption § 7) avant tout calcul ; renvoie ce qui est écrit.

    Règle identique à celle du fichier : horodatage d'origine conservé. Règle changée : nouvel horodatage et
    ancienne règle gardée dans `regles_precedentes`.
    """
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            old = {}
    rule = _clean({"seuil": C.decision_rule(), "variante": V.variant_rule()})
    stamp, previous = _now(), old.get("regles_precedentes", [])
    if old.get("regle") and old.get("ecrite_le"):
        if old["regle"] == rule:
            stamp = old["ecrite_le"]
        else:
            previous = [*previous, {k: old.get(k) for k in ("regle", "ecrite_le", "run_id")}]
    head = {"regle": rule, "ecrite_le": stamp, "run_id": run.id, "etat": "règle écrite ; rien n'est calculé"}
    if previous:
        head["regles_precedentes"] = previous
    _write_json(path, head)
    return head


def _signe(x: float | None) -> str:
    if x is None:
        return C.NON_ESTIMABLE
    return ("+" if x > 0 else "") + fnum(x, 2)


def _delai(e: int) -> str:
    return f"+{e}" if e > 0 else str(e)


def site_texts(res: dict) -> list[dict]:
    """Textes de l'onglet « Causalité » : constat, décision, contrôle, limites, mentions."""
    after = res["effet_apres"]
    if res["decision"]["decision"] == C.DEMONTRE:
        constat = ("Après l'entrée d'une priorité dans un document phare, le budget de ses appels s'écarte en "
                   f"moyenne de {_signe(after['effet'])} (écart de log, intervalle à 95 % : {_signe(after['bas'])} "
                   f"à {_signe(after['haut'])}) de celui des priorités pas encore entrées.")
    else:
        constat = ("Pas d'effet démontrable de l'entrée d'une priorité dans un document phare sur le budget de ses "
                   "appels.")
    coef = res["controle_effets_fixes"]["coefficients"]
    controle = ("Contrôle par régression à effets fixes (écart de log par délai en années) : "
                + " ; ".join(f"{_delai(e)} : {_signe(coef.get(str(e)))}" for e in C.DELAIS if e != -1)
                + f" ({C.MENTION_CONTROLE}).")
    scores = C.MENTION_SCORE_VARIANTE if res["variante"]["adoptee"] else MENTION_SCORE
    rows = [("constat", constat), ("decision", res["decision"]["texte"]), ("controle", controle),
            *(("limite", t) for t in LIMITES), ("mention", C.MENTION_CAUSALE), ("mention_scores", scores)]
    return [{"bloc": b, "texte": t} for b, t in rows]


def _load_inputs() -> dict:
    com = C.load_commitments()
    priorities = list(B._priorities().priority_id)
    return {"com": com, "priorities": priorities, "Y": C.outcome_panel(priorities),
            "bt": json.loads(B.OUT.read_text(encoding="utf-8"))}


def _fingerprints() -> dict[str, str]:
    """Empreintes des entrées et de `backtest.json`, chemins relatifs au projet."""
    paths = [*C.COMMITMENT_PATHS, RESULTS / "taxonomy" / "v1" / "taxonomy.json",
             RESULTS / "q1" / "v1" / "links.parquet", HIST / "links.parquet", B.OUT]
    return {str(Path(p).relative_to(ROOT)) if Path(p).is_relative_to(ROOT) else str(p): h
            for p, h in fingerprints(paths).items()}


def _delay_rows(est: dict, ci: dict) -> list[dict]:
    rows = []
    for e in C.DELAIS:
        d = est["delais"][e]
        known = d["effet"] is not None
        interval = ci["delais"][e] if known else {"bas": None, "haut": None}
        statut = PAR_CONSTRUCTION if e == -1 else ESTIME if known else C.NON_ESTIMABLE
        rows.append({"delai": e, "effet": d["effet"], **interval, "n_traites": d["n_traites"], "cases": d["cases"],
                     "statut": statut})
    return rows


def _write_csv(res: dict, out: Path) -> None:
    rows = [{**{k: C.NON_ESTIMABLE if d[k] is None else d[k] for k in HEADERS_DELAIS if k != "mention"},
             "mention": C.MENTION_CAUSALE} for d in res["delais"]]
    pd.DataFrame(rows, columns=list(HEADERS_DELAIS)).rename(columns=HEADERS_DELAIS).to_csv(
        out / OUT_DELAIS, index=False, encoding="utf-8-sig")
    pd.DataFrame(site_texts(res), columns=["bloc", "texte"]).to_csv(out / OUT_SITE, index=False, encoding="utf-8-sig")


def build(run, version: str, inputs: dict | None = None, n_tirages: int = C.N_TIRAGES) -> dict:
    """Étude complète d'une version. `inputs` (com, priorities, Y, bt) et `n_tirages` servent aux tests."""
    out = RESULTS / "forecast" / version
    head = _write_rule_first(out / OUT_JSON, run)                          # avant tout calcul
    inputs = inputs or _load_inputs()
    com, bt, Y = inputs["com"], inputs["bt"], inputs["Y"]
    prints = _fingerprints()
    entries = C.entry_years(com, inputs["priorities"])
    E = entries.annee

    est = C.estimate(Y, E)
    ci = C.bootstrap(Y, E, n=n_tirages)
    control = C.twfe(Y, E)
    plac = C.placebo(Y, E, est["apres"]["effet"], n=n_tirages)
    decision = C.decide(head["regle"]["seuil"], est, ci, plac)

    base, vb, adopted = V.base_model(V.modele_applique(bt)), None, False
    if decision["decision"] == C.DEMONTRE:
        vb = V.variant_backtest(base, com, bt)
    _, verdict = V.adoption_verdict_causal(head["regle"]["variante"], decision["decision"], vb)
    if vb is not None:
        adopted = V.apply_adoption(B.OUT, vb, verdict)

    counts = E.dropna().astype(int).value_counts().to_dict()
    first = min(C.VAGUES)
    early = sorted({*range(first - 3, first), *(g for g in counts if g < first)})
    after = est["apres"]
    res = {**head,
           "etat": "calculé",
           "calcule_le": _now(),
           "version": version,
           "annees_entree": entries.reset_index()[_ENTREE].to_dict("records"),
           "vagues": {g: counts.get(g, 0) for g in C.VAGUES},
           "exclues_sans_annee_avant": {g: counts.get(g, 0) for g in early},
           "att": est["cases"].to_dict("records"),
           "delais": _delay_rows(est, ci),
           "effet_apres": {"effet": after["effet"], **ci["apres"], "n_traites": after["n_traites"]},
           "tests": decision["conditions"],
           "decision": decision,
           "controle_effets_fixes": control,
           "placebos": plac,
           "variante": {"calculee": vb is not None, "base": base, "plis": vb and vb["plis"],
                        "mesure_2026": vb and vb["mesure_2026"], "verdict": verdict, "adoptee": adopted,
                        "theta_production": {e: est["delais"][e]["effet"] for e in C.DELAIS_APRES}},
           "mentions": {"causale": C.MENTION_CAUSALE, "controle": C.MENTION_CONTROLE,
                        "score": C.MENTION_SCORE_VARIANTE if adopted else MENTION_SCORE},
           "limites": list(LIMITES),
           "empreintes": prints,
           "graine": C.SEED,
           "n_tirages": n_tirages}
    res = _clean(res)
    _write_json(out / OUT_JSON, res)
    _write_csv(res, out)
    run.output("causalite", path=str(out / OUT_JSON), decision=decision["decision"])
    return res
