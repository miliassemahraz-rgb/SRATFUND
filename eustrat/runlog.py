"""Journal d'exécution : chaque commande enregistre versions des données, prompts, modèles et paramètres (reproductibilité)."""
from __future__ import annotations

import json
import logging
import platform
import subprocess
import traceback
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from . import __version__
from .config import RUNS, ensure_dirs, settings_hash

log = logging.getLogger("eustrat")


def _git_rev() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return None


class Run:
    def __init__(self, step: str):
        self.id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
        self.record = {
            "run_id": self.id, "step": step, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "code_version": __version__, "git": _git_rev(), "settings_hash": settings_hash(),
            "python": platform.python_version(), "inputs": {}, "outputs": {}, "models": {}, "prompts": {},
            "counts": {}, "warnings": [], "status": "running",
        }

    def input(self, name: str, **meta):
        self.record["inputs"][name] = meta

    def output(self, name: str, **meta):
        self.record["outputs"][name] = meta

    def count(self, name: str, value):
        self.record["counts"][name] = value

    def warn(self, msg: str):
        log.warning(msg)
        self.record["warnings"].append(msg)

    def save(self):
        ensure_dirs()
        (RUNS / f"{self.id}.json").write_text(json.dumps(self.record, indent=1, ensure_ascii=False, default=str),
                                             encoding="utf-8")


@contextmanager
def run(step: str):
    r = Run(step)
    log.info("exécution %s (%s)", r.id, step)
    try:
        yield r
        r.record["status"] = "ok"
    except Exception as e:
        r.record["status"] = "failed"
        r.record["error"] = f"{type(e).__name__}: {e}"
        r.record["traceback"] = traceback.format_exc()
        raise
    finally:
        r.record["ended_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        r.save()
