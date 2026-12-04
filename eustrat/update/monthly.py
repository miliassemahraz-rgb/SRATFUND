"""Mise à jour mensuelle de bout en bout (J5, H-26).

Restauration de l'état → collecte → contrôle des sources → Q1, Q2, appels d'origine, personnes, synthèses →
textes en file → écarts → tampon PUBLISHED et publication (results/CURRENT) → exports → rapport → journal.
Un échec arrête tout : rien n'est publié, la version affichée ne change pas, une issue est ouverte. L'état acquis
(cache) est quand même instantané, pour qu'une relance ne repaie pas le travail fait.
La taxonomie n'est jamais touchée : les nouveaux textes de la Commission sont seulement mis en file.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import tempfile
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from ..config import CONFIG_DIR, PROCESSED, RESULTS, settings
from ..http import SourceError
from ..runlog import run
from ..versions import monthly_version, publish, results_version
from . import checks, journal, state

STAGE = PROCESSED / "stage"


# --- étapes (fonctions de module : remplacées par des simulations dans les tests)
def _restore(etat): return state.restore(etat)
def _snapshot(etat, day): return state.snapshot(etat, day)


def _collect(r):
    from ..cli import collect_stage
    return collect_stage(r, refresh=True, tolerate_missing=False)


def _build(r):
    from ..cli import build_from_stage
    return build_from_stage(r)


def _q1(r, v):
    from ..matching.q1 import run_q1
    return run_q1(r, version=v)


def _q2(r, v):
    from ..matching.q2 import run_q2
    return run_q2(r, version=v, q1_version=v)


def _origin(r, v):
    from ..matching.origin import run_origin
    return run_origin(r, version=v)


def _persons(r):
    from ..matching.persons import detect
    return detect(r)


def _resummarise(r, v):
    from ..matching.review_q2 import resummarise
    return resummarise(RESULTS / "q2" / v)


def _candidates():
    from ..corpus.candidates import list_candidates
    p = settings()["period"]
    return list_candidates(p["start"], p["end"])


def _diff(prev, new): return journal.diff(prev, new)


def _export(r):
    from ..export import build
    return build()


def _report(r, v):
    from ..report.write import build_report
    return build_report(r, version=v)


def _alert(title, body):
    from .alert import open_issue
    return open_issue(title, body)


def _sha(d: Path) -> dict:
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(Path(d).glob("*.parquet"))}


def _previous_volumes() -> dict | None:
    try:
        f = RESULTS / "updates" / results_version() / "journal.json"
    except RuntimeError:
        return None
    return json.loads(f.read_text(encoding="utf-8")).get("sources") if f.exists() else None


def _check(simulate: bool) -> tuple[list[str], dict]:
    if not simulate:
        return checks.check(STAGE, _previous_volumes()), checks.volumes(STAGE)
    # test de l'alerte : une copie du stage, colonne `description` retirée des appels (le stage réel est intact)
    with tempfile.TemporaryDirectory() as tmp:
        for f in STAGE.glob("*.parquet"):
            shutil.copy2(f, tmp)
        c = pd.read_parquet(Path(tmp) / "calls.parquet")
        c.drop(columns=["description"]).to_parquet(Path(tmp) / "calls.parquet", index=False)
        return checks.check(Path(tmp), _previous_volumes()), checks.volumes(Path(tmp))


def run_monthly(etat: Path, today: date, simulate_format_change: bool = False) -> dict:
    v = monthly_version(today)
    prev = results_version()
    data = {"version": v, "avant": prev, "date": today.isoformat(),
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "steps": [], "ok": False}
    steps = data["steps"]

    def step(name, fn, *, soft=(), ok_detail=None):
        try:
            res = fn()
        except soft as e:
            steps.append({"step": name, "status": "non faite", "detail": f"{type(e).__name__}: {e}"[:300]})
            return None
        except Exception as e:
            steps.append({"step": name, "status": "échec", "detail": f"{type(e).__name__}: {e}"[:500]})
            data["traceback"] = traceback.format_exc()[-4000:]
            raise _Abort from e
        steps.append({"step": name, "status": "fait", **({"detail": ok_detail(res)} if ok_detail else {})})
        return res

    try:
        with run("monthly") as r:
            data["run_id"] = r.id
            step("restauration de l'état", lambda: _restore(etat), ok_detail=lambda x: x)
            step("collecte", lambda: _collect(r))
            issues, vols = _check(simulate_format_change)
            data["sources"] = vols
            if issues:
                steps.append({"step": "contrôle des sources", "status": "échec",
                              "detail": "changement de format : " + " ; ".join(issues)})
                raise _Abort
            steps.append({"step": "contrôle des sources", "status": "fait"})
            step("tables analytiques", lambda: _build(r))
            step("Q1", lambda: _q1(r, v))
            step("Q2", lambda: _q2(r, v))
            step("appels d'origine", lambda: _origin(r, v))
            step("entrepreneurs individuels", lambda: _persons(r))
            step("synthèses Q2", lambda: _resummarise(r, v))
            cands = step("textes en file", _candidates, soft=(SourceError, OSError))
            if cands is not None:
                known = pd.read_csv(CONFIG_DIR / "corpus_candidates.csv") if (CONFIG_DIR / "corpus_candidates.csv"
                                                                              ).exists() else cands.iloc[:0]
                q = journal.queued_texts(cands, known)
                data["queued_texts"] = len(q)
                if len(q):
                    out = RESULTS / "updates" / v
                    out.mkdir(parents=True, exist_ok=True)
                    (out / "textes_en_file.md").write_text(
                        "# Textes de la Commission en file (taxonomie non modifiée)\n\n"
                        + "\n".join(f"- {getattr(t, 'date', '')} {t.celex} : {getattr(t, 'subject', '')}"
                                    for t in q.itertuples()) + "\n", encoding="utf-8")
            data["diff"] = step("écarts", lambda: _diff(prev, v))
            for q in ("q1", "q2"):
                d = RESULTS / q / v
                (d / "PUBLISHED").write_text(json.dumps(
                    {"run_id": r.id, "date": today.isoformat(), "sha256": _sha(d)}, indent=1), encoding="utf-8")
            publish(v)
            steps.append({"step": "publication", "status": "fait", "detail": v})
            step("exports", lambda: _export(r))
            step("rapport", lambda: _report(r, v))
            data["ok"] = True
    except _Abort:
        pass
    except Exception as e:  # erreur hors étape : tracée de la même façon
        steps.append({"step": "orchestration", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:500]})
        data["traceback"] = traceback.format_exc()[-4000:]
    if not data["ok"] and results_version() == v and prev != v:
        publish(prev)  # échec après publication (exports, rapport) : on revient à la version précédente
        steps.append({"step": "publication annulée", "status": "fait", "detail": f"retour à {prev}"})
    try:
        data["etat"] = _snapshot(etat, today.isoformat())
    except Exception as e:
        steps.append({"step": "instantané de l'état", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
    if not data["ok"]:
        bad = next((s for s in steps if s["status"] == "échec"), {"step": "?", "detail": ""})
        data["issue"] = _alert(f"Mise à jour mensuelle {v} en échec : {bad['step']}",
                               f"Étape : {bad['step']}\n\n{bad.get('detail', '')}\n\nVersion affichée inchangée : "
                               f"{results_version()}.\n\n```\n{data.get('traceback', '')[-2500:]}\n```")
        if data["issue"] is None:
            data["issue"] = "issue non ouverte (appel refusé)"
    data["ended_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out = RESULTS / "updates" / v
    journal.write(out, data)
    return {"version": v, "ok": data["ok"], "steps": steps, "journal": out / "journal.json"}


class _Abort(Exception):
    pass
