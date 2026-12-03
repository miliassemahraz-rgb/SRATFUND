"""Validation et gel de la taxonomie. Toute évolution ultérieure passe par une nouvelle version mise en file."""
from __future__ import annotations

import hashlib
import json
from datetime import date

from ..config import RESULTS


def _content_hash(tax: dict) -> str:
    core = [{k: p[k] for k in ("priority_id", "domain_id", "name_en", "description_en", "group_ids")}
            for p in tax["priorities"]]
    return hashlib.sha256(json.dumps(core, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate(version: str) -> dict:
    path = RESULTS / "taxonomy" / version / "taxonomy.json"
    tax = json.loads(path.read_text(encoding="utf-8"))
    tax["status"] = "validée"
    tax["validated"] = date.today().isoformat()
    tax["sha256"] = _content_hash(tax)
    path.write_text(json.dumps(tax, indent=1, ensure_ascii=False), encoding="utf-8")
    (RESULTS / "taxonomy" / "CURRENT").write_text(version + "\n", encoding="utf-8")
    return tax


def current(allow_draft: bool = False) -> dict:
    """Taxonomie utilisée par les étapes Q1/Q2. Refuse une taxonomie non validée, sauf test explicite."""
    cur = RESULTS / "taxonomy" / "CURRENT"
    if not cur.exists():
        if not allow_draft:
            raise RuntimeError("aucune taxonomie validée : lancer taxonomy-validate après revue")
        version = sorted(p.name for p in (RESULTS / "taxonomy").iterdir() if p.is_dir())[-1]
    else:
        version = cur.read_text().strip()
    tax = json.loads((RESULTS / "taxonomy" / version / "taxonomy.json").read_text(encoding="utf-8"))
    if tax["status"] == "validée" and tax["sha256"] != _content_hash(tax):
        raise RuntimeError(f"taxonomie {version} modifiée après validation : revalider")
    if tax["status"] != "validée" and not allow_draft:
        raise RuntimeError(f"taxonomie {version} non validée")
    return tax
