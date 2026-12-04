"""Journal d'une mise à jour mensuelle et écarts avec la version précédente (J5)."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ..config import RESULTS


def _category(r) -> str:
    return "décliné" if r.n_calls_declined > 0 else ("partiel" if r.n_calls_partial > 0 else "aucun")


def diff(prev: str, new: str) -> dict:
    def ids(q, v, f, col):
        p = RESULTS / q / v / f"{f}.parquet"
        return set(pd.read_parquet(p, columns=[col])[col]) if p.exists() else set()

    out = {"avant": prev, "après": new,
           "new_calls": sorted(ids("q1", new, "calls_summary", "topic_id") - ids("q1", prev, "calls_summary", "topic_id")),
           "new_projects": sorted(ids("q2", new, "projects_summary", "project_id")
                                  - ids("q2", prev, "projects_summary", "project_id"))}
    shares = {}
    for v, key in ((prev, "avant"), (new, "après")):
        p = RESULTS / "q2" / v / "projects_summary.parquet"
        s = pd.read_parquet(p, columns=["status"]).status.value_counts(normalize=True) if p.exists() else pd.Series()
        for st, x in s.items():
            shares.setdefault(st, {"avant": 0.0, "après": 0.0})[key] = float(x)
    for st in shares.values():
        st["écart"] = st["après"] - st["avant"]
    out["status_shares"] = shares
    cats = {}
    for v in (prev, new):
        p = RESULTS / "q1" / v / "priorities_summary.parquet"
        cats[v] = ({r.priority_id: _category(r) for r in pd.read_parquet(p).itertuples()} if p.exists() else {})
    out["priority_changes"] = [{"priority_id": k, "avant": cats[prev][k], "après": cats[new][k]}
                               for k in sorted(set(cats[prev]) & set(cats[new])) if cats[prev][k] != cats[new][k]]
    return out


def _pct(x: float) -> str:
    return f"{100 * x:+.1f} pts".replace(".", ",")


def write(out: Path, data: dict) -> None:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "journal.json").write_text(json.dumps(data, indent=1, ensure_ascii=False, default=str), encoding="utf-8")
    d = data.get("diff") or {}
    L = [f"# Mise à jour {data.get('version')}", "",
         f"Résultat : {'publiée' if data.get('ok') else 'non publiée'}.", ""]
    if data.get("issue"):
        L += [f"Alerte : {data['issue']}", ""]
    L += ["## Étapes", ""] + [f"- {s['step']} : {s['status']}" + (f" ({s['detail']})" if s.get("detail") else "")
                              for s in data.get("steps", [])]
    if d:
        L += ["", f"## Écarts avec la version {d.get('avant')}", "",
              f"- Nouveaux appels : {len(d.get('new_calls', []))}",
              f"- Nouveaux projets : {len(d.get('new_projects', []))}"]
        L += [f"- Part des projets « {k} » : {_pct(v['écart'])}" for k, v in d.get("status_shares", {}).items()]
        L += [f"- {c['priority_id']} : {c['avant']} → {c['après']}" for c in d.get("priority_changes", [])]
    if data.get("sources"):
        L += ["", "## Sources (lignes collectées)", ""] + [f"- {k} : {v}" for k, v in data["sources"].items()]
    if data.get("queued_texts") is not None:
        L += ["", f"## Textes de la Commission en file : {data['queued_texts']}", ""]
    (out / "journal.md").write_text("\n".join(L) + "\n", encoding="utf-8")


def queued_texts(cands: pd.DataFrame, known: pd.DataFrame) -> pd.DataFrame:
    """Candidats au corpus absents de la liste figée (config/corpus_candidates.csv) : en file, taxonomie intacte."""
    return cands[~cands.celex.isin(set(known.celex))].reset_index(drop=True)
