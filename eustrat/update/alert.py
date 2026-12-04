"""Alerte d'échec de la mise à jour mensuelle : issue GitHub sur le dépôt (API REST, via gh)."""
from __future__ import annotations

import json
import re
import subprocess

from ..config import ROOT


def repo() -> str | None:
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True).stdout
    m = re.search(r"github\.com[/:]([^/]+/[^/.\s]+)", url)
    return m.group(1) if m else None


def open_issue(title: str, body: str) -> str | None:
    """URL de l'issue, ou None si l'appel est refusé (le journal le note)."""
    r = repo()
    if not r:
        return None
    p = subprocess.run(["gh", "api", f"repos/{r}/issues", "-f", f"title={title}", "-f", f"body={body}"],
                       capture_output=True, text=True, timeout=60)
    if p.returncode:
        return None
    return json.loads(p.stdout).get("html_url")
