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

from ..config import CACHE, CONFIG_DIR, PROCESSED, RESULTS, settings
from ..http import SourceError
from ..runlog import run
from ..versions import current, monthly_version, publish, results_version, stamp
from . import checks, journal, state

STAGE = PROCESSED / "stage"
DETAIL_FAILURE_MAX = 0.02   # part maximale de fiches d'appel indisponibles avant de déclarer la source défaillante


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


def _forecast(r, v):
    """Prévision J6 : indicateurs Eurostat recollectés (sinon la dernière copie), puis prévisions de la version."""
    import shutil
    from ..config import PROCESSED
    from ..forecast.run import forecast
    from ..sources.eurostat import fetch_indicators
    keep = RESULTS / "forecast" / "context.parquet"
    try:
        fetch_indicators(r)
        keep.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(PROCESSED / "context.parquet", keep)
    except (SourceError, OSError) as e:
        r.warn(f"Eurostat indisponible, dernière copie du contexte utilisée : {e}")
    return forecast(r, v)["meta"]["asof"]


def _note(r, v):
    from ..forecast.note import build_note
    return build_note(r, v)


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


def _collect_checked(r):
    """Collecte stricte : une source absente lève SourceError ; des fiches d'appel manquantes au-delà de 2 % aussi
    (collect_calls les saute une à une sans lever)."""
    frames = _collect(r)
    n = len(frames["calls"]) if frames and "calls" in frames else 0
    bad = sum(1 for w in r.record["warnings"] if w.startswith("topic ") and "fiche indisponible" in w)
    if n and bad > DETAIL_FAILURE_MAX * n:
        raise SourceError(f"{bad} fiches d'appel indisponibles sur {n} (seuil 2 %)")
    return frames


def _previous(v: str) -> str:
    """Version de comparaison : la version affichée, sauf relance du même mois (on reprend alors sa référence)."""
    cur = results_version()
    if cur != v:
        return cur
    f = RESULTS / "updates" / v / "journal.json"
    avant = json.loads(f.read_text(encoding="utf-8")).get("avant") if f.exists() else None
    return avant if avant and avant != v else current()["version"]


def _prepare(v: str) -> None:
    """Relance du même mois : on repart de dossiers vides (aucun reste du passage précédent). Jamais une version
    validée par le commanditaire."""
    for q in ("q1", "q2"):
        d = RESULTS / q / v
        s = stamp(d) if d.exists() else None
        if s and s["kind"] == "validée" or v == current()["version"]:
            raise RuntimeError(f"{d} est une version validée : la mise à jour mensuelle ne la réécrit pas")
    for d in (RESULTS / "q1" / v, RESULTS / "q2" / v, RESULTS / "updates" / v):
        if d.exists():
            shutil.rmtree(d)


def _model_calls(run_id: str) -> int | None:
    import sqlite3
    f = CACHE / "llm.sqlite"
    if not f.exists():
        return None
    with sqlite3.connect(f) as c:
        return c.execute("SELECT COUNT(*) FROM calls WHERE run_id = ?", (run_id,)).fetchone()[0]


def _persons_checked(r):
    d = _persons(r)
    n = int((~d.checked.astype(bool)).sum())
    if n:
        raise RuntimeError(f"{n} noms d'entreprises non vérifiés : publication refusée (noms de personnes possibles)")
    return d


def _etat_journal(etat: Path, data: dict) -> None:
    """Trace d'exécution sur la branche etat (sans nom ni trace d'appel) : subsiste même si rien n'est publié."""
    keep = {k: data.get(k) for k in ("version", "avant", "date", "ok", "steps", "sources", "issue", "started_at",
                                     "ended_at", "appels_modele")}
    f = Path(etat) / "journal" / f"{data['version']}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(keep, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


def _write_step(step_file: Path | None, data: dict, shown: str, name: str) -> None:
    """Étape en cours, lue par scripts/monthly.sh si l'exécution expire ou est tuée (journal partiel, issue)."""
    if step_file is None:
        return
    f = Path(step_file)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": data["version"], "shown": shown, "avant": data.get("avant"),
                               "run_id": data.get("run_id"), "started_at": data["started_at"], "step": name,
                               "step_started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                               "done": [s["step"] for s in data["steps"]]}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(f)


def record_expiry(etat: Path, step_file: Path, reason: str, today: date) -> str:
    """Exécution expirée ou tuée (scripts/monthly.sh, C-14) : journal partiel avec l'étape atteinte, version affichée
    rétablie, instantané de l'état acquis, issue « expiration à l'étape X ». Renvoie le nom de l'étape."""
    try:
        cur = json.loads(Path(step_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cur = {}
    v = cur.get("version") or monthly_version(today)
    at = cur.get("step") or "démarrage"
    steps = [{"step": n, "status": "fait"} for n in cur.get("done", [])]
    steps.append({"step": at, "status": "échec (expiration)",
                  "detail": f"{reason} ; étape commencée à {cur.get('step_started_at', '?')}"})
    data = {"version": v, "avant": cur.get("avant"), "date": today.isoformat(), "ok": False, "expired": True,
            "run_id": cur.get("run_id"), "started_at": cur.get("started_at"), "steps": steps}
    shown = cur.get("shown")
    try:
        if shown and results_version() != shown:
            publish(shown)
            steps.append({"step": "publication annulée", "status": "fait", "detail": f"retour à {shown}"})
    except Exception as e:
        steps.append({"step": "publication annulée", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
    try:
        data["etat"] = _snapshot(etat, today.isoformat())
    except Exception as e:
        steps.append({"step": "instantané de l'état", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
    try:
        data["issue"] = _alert(f"Mise à jour mensuelle {v} en échec : expiration à l'étape {at}",
                               f"Expiration à l'étape : {at}\n\n{reason}\n\nVersion affichée inchangée : "
                               f"{results_version()}. Journal partiel : branche etat, journal/{v}.json. "
                               "Relancer la mise à jour (le travail acquis est dans le cache).")
    except Exception as e:
        data["issue"] = None
        steps.append({"step": "alerte", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
    if data["issue"] is None:
        data["issue"] = "issue non ouverte (appel refusé)"
    data["ended_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        journal.write(RESULTS / "updates" / v, data)
    except Exception:
        pass
    _etat_journal(etat, data)
    return at


def run_monthly(etat: Path, today: date, simulate_format_change: bool = False,
                step_file: Path | None = None) -> dict:
    """`step_file` : fichier tenu à jour avec l'étape en cours (lu par scripts/monthly.sh en cas d'expiration)."""
    from ..llm import relay_overrides
    with relay_overrides(rate_limit_max_wait_seconds=settings()["monthly"]["rate_limit_max_wait_seconds"]):
        return _run_monthly(etat, today, simulate_format_change, step_file)


def _run_monthly(etat: Path, today: date, simulate_format_change: bool, step_file: Path | None) -> dict:
    v = monthly_version(today)
    shown = results_version()   # version affichée au départ : c'est elle qu'un échec doit laisser en place
    prev = _previous(v)         # version de comparaison du journal (diffère de `shown` en relance du même mois)
    data = {"version": v, "avant": prev, "date": today.isoformat(),
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "steps": [], "ok": False}
    steps = data["steps"]
    _inputs = {}

    def mark(name):
        try:
            _write_step(step_file, data, shown, name)
        except OSError:
            pass

    def step(name, fn, *, soft=(), ok_detail=None):
        mark(name)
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
            mark("démarrage")
            _inputs["inputs"] = r.record["inputs"]
            step("restauration de l'état", lambda: _restore(etat), ok_detail=lambda x: x)
            step("collecte", lambda: _collect_checked(r))
            mark("contrôle des sources")
            issues, vols = _check(simulate_format_change)
            data["sources"] = vols
            if issues:
                steps.append({"step": "contrôle des sources", "status": "échec",
                              "detail": "changement de format : " + " ; ".join(issues)})
                raise _Abort
            steps.append({"step": "contrôle des sources", "status": "fait"})
            step("préparation de la version", lambda: _prepare(v))
            step("tables analytiques", lambda: _build(r))
            step("Q1", lambda: _q1(r, v))
            step("Q2", lambda: _q2(r, v))
            step("appels d'origine", lambda: _origin(r, v))
            step("entrepreneurs individuels", lambda: _persons_checked(r))
            step("synthèses Q2", lambda: _resummarise(r, v))
            step("prévision", lambda: _forecast(r, v))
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
            mark("publication")
            publish(v)
            steps.append({"step": "publication", "status": "fait", "detail": v})
            step("exports", lambda: _export(r))
            step("rapport", lambda: _report(r, v))
            step("note stratégique", lambda: _note(r, v))
            data["ok"] = True
    except _Abort:
        pass
    except Exception as e:  # erreur hors étape : tracée de la même façon
        steps.append({"step": "orchestration", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:500]})
        data["traceback"] = traceback.format_exc()[-4000:]
    data["appels_modele"] = _model_calls(data["run_id"]) if data.get("run_id") else None
    data["sources_dates"] = _inputs.get("inputs", {})
    if not data["ok"] and results_version() != shown:
        publish(shown)  # échec après publication (exports, rapport) : on rétablit la version affichée au départ
        steps.append({"step": "publication annulée", "status": "fait", "detail": f"retour à {shown}"})
    mark("instantané de l'état")
    try:
        data["etat"] = _snapshot(etat, today.isoformat())
    except Exception as e:
        steps.append({"step": "instantané de l'état", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
    if not data["ok"]:
        mark("alerte")
        bad = next((s for s in steps if s["status"] == "échec"), {"step": "?", "detail": ""})
        try:  # pas de trace d'appel dans l'issue (elle peut citer des données) : elle reste dans le journal local
            data["issue"] = _alert(f"Mise à jour mensuelle {v} en échec : {bad['step']}",
                                   f"Étape : {bad['step']}\n\n{bad.get('detail', '')}\n\nVersion affichée inchangée : "
                                   f"{results_version()}. Journal : branche etat, journal/{v}.json.")
        except Exception as e:
            data["issue"] = None
            steps.append({"step": "alerte", "status": "échec", "detail": f"{type(e).__name__}: {e}"[:300]})
        if data["issue"] is None:
            data["issue"] = "issue non ouverte (appel refusé)"
    data["ended_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    mark("journal")
    out = RESULTS / "updates" / v
    journal.write(out, data)
    try:
        _etat_journal(etat, data)
    except Exception:
        pass
    return {"version": v, "ok": data["ok"], "steps": steps, "journal": out / "journal.json"}


class _Abort(Exception):
    pass
