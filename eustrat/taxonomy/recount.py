"""Recomptage des compteurs d'une taxonomie figée à partir de commitments_assigned.parquet (constat C-15).

La réextraction (forecast/assign.py, reextract_v1) a ajouté au corpus v1 des engagements perdus par le bogue des
identifiants de passage entre crochets, et les a rattachés aux priorités existantes. taxonomy.json gardait les compteurs
de la version validée. Ce module ne recalcule que les compteurs ; priorités, noms, descriptions, groupes, preuves
(evidence), date de première mention et bloc de récupération restent tels qu'ils ont été validés. L'empreinte de
validation (freeze._content_hash) ne porte pas sur les compteurs : elle reste valide.
"""
from __future__ import annotations

import copy
import json
from datetime import date

import pandas as pd

from ..config import RESULTS

PRIORITY_COUNTERS = ("n_commitments", "n_documents", "doc_types", "n_recovered")


def TAX_DIR(version: str):
    return RESULTS / "taxonomy" / version


def _flat(tax: dict) -> dict:
    out = {f"corpus.{k}": tax["corpus"][k] for k in ("commitments", "commitments_in_priorities")}
    out |= {f"excluded_groups.{g['group_id']}.size": g["size"] for g in tax.get("excluded_groups", [])}
    for p in tax["priorities"]:
        out |= {f"priorities.{p['priority_id']}.{k}": p[k] for k in PRIORITY_COUNTERS if k in p}
    return out


def recount(tax: dict, c: pd.DataFrame, run_id: str, today: str | None = None) -> dict:
    """Renvoie une copie de tax avec les compteurs recalculés sur c et un bloc de traçabilité « recount »."""
    new = copy.deepcopy(tax)
    prev = tax.get("recount", {})
    current = _flat(tax)
    validated = {**current, **prev.get("avant", {})}   # avant = valeurs validées, même après un second passage
    new["corpus"]["commitments"] = len(c)
    new["corpus"]["commitments_in_priorities"] = int(c.priority_id.notna().sum())
    for g in new.get("excluded_groups", []):
        g["size"] = int((c.group_id == g["group_id"]).sum())
    later = {}
    for p in new["priorities"]:
        ev = c[c.priority_id == p["priority_id"]]
        p["n_commitments"] = len(ev)
        p["n_documents"] = int(ev.doc_id.nunique())
        p["doc_types"] = {str(k): int(v) for k, v in ev.doc_type.value_counts().items()}
        if "n_recovered" in p:
            p["n_recovered"] = int(ev.recovered.sum())
        first = str(ev.date.min()) if len(ev) else None
        if first and first != p.get("first_declared"):
            later[p["priority_id"]] = {"validee": p.get("first_declared"), "avec_ajouts": first}
    after = _flat(new)
    changed = sorted(k for k in after if after[k] != validated.get(k))
    added = c[c.added_reextraction.fillna(False).astype(bool)] if "added_reextraction" in c else c.iloc[:0]
    n_added, n_linked = len(added), int(added.priority_id.notna().sum())
    new["recount"] = {
        "date": today or date.today().isoformat(),
        "run_id": run_id,
        "source": f"results/taxonomy/{tax['version']}/commitments_assigned.parquet",
        "decision": "mise à jour des compteurs décidée par l'utilisateur le 5/12/2026 (constat C-15)",
        "engagements_ajoutes": n_added,
        "ajoutes_rattaches": n_linked,
        "a_relire": (f"{n_added} engagements récupérés après validation (bogue des identifiants entre crochets, "
                     f"réextraction), dont {n_linked} rattachés automatiquement à une priorité existante : "
                     "à relire par un humain"),
        "non_modifies": "priorités, noms, descriptions, groupes, preuves (evidence), first_declared, recovery, "
                        "status, validated, sha256",
        "avant": {k: validated.get(k) for k in changed},
        "apres": {k: after[k] for k in changed},
        "first_declared_non_modifie": later,
    }
    return new


def apply(run, version: str = "v1") -> dict:
    d = TAX_DIR(version)
    path = d / "taxonomy.json"
    tax = json.loads(path.read_text(encoding="utf-8"))
    c = pd.read_parquet(d / "commitments_assigned.parquet")
    new = recount(tax, c, run_id=run.id)
    path.write_text(json.dumps(new, indent=1, ensure_ascii=False), encoding="utf-8")
    rc = new["recount"]
    run.output("taxonomy", version=version, champs_modifies=len(rc["avant"]))
    run.count("taxonomy_recount", {k: rc[k] for k in ("engagements_ajoutes", "ajoutes_rattaches")})
    return rc
