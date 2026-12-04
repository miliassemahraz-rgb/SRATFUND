"""État conservé sur la branche `etat` entre deux mises à jour mensuelles (J5).

Seul ce qui coûte cher à recalculer y va : les réponses du modèle (cache, sans les invites) et le journal de leurs
coûts, en fichiers JSONL datés qui ne portent que les entrées nouvelles, plus les embeddings (vecteurs). Jamais de
données brutes ni traitées : elles contiennent des noms de personnes et sont recollectées chaque mois.
"""
from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
from pathlib import Path

from ..config import CACHE

FORBIDDEN = ("raw", "processed", "hf")
CALL_COLS = ["ts", "run_id", "purpose", "model", "input_tokens", "output_tokens", "cache_read", "cache_write",
             "cost_usd", "batch", "request_id", "backend", "equivalent_usd"]


def _ensure(c: sqlite3.Connection) -> None:
    """Même schéma que le registre de eustrat/llm.py."""
    c.execute("""CREATE TABLE IF NOT EXISTS calls (ts TEXT, run_id TEXT, purpose TEXT, model TEXT,
                 input_tokens INT, output_tokens INT, cache_read INT, cache_write INT, cost_usd REAL,
                 batch INT, request_id TEXT, backend TEXT DEFAULT 'api', equivalent_usd REAL)""")
    c.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, response TEXT, ts TEXT)")


def _call_key(r: dict) -> tuple:
    return (r.get("ts"), r.get("run_id"), r.get("request_id"))


def _lines(etat: Path):
    for f in sorted((etat / "llm").glob("*.jsonl.gz")) if (etat / "llm").exists() else []:
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            for line in fh:
                yield json.loads(line)


def restore(etat: Path, cache: Path = CACHE) -> dict:
    etat, cache = Path(etat), Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(cache / "llm.sqlite")
    _ensure(c)
    seen = {_call_key(dict(zip(CALL_COLS, r))) for r in c.execute(f"SELECT {', '.join(CALL_COLS)} FROM calls")}
    n = 0
    for r in _lines(etat):
        if r["t"] == "cache":
            n += c.execute("INSERT OR IGNORE INTO cache VALUES (?, ?, ?)", (r["key"], r["response"], r["ts"])).rowcount
        elif _call_key(r) not in seen:
            c.execute(f"INSERT INTO calls ({', '.join(CALL_COLS)}) VALUES ({', '.join('?' * len(CALL_COLS))})",
                      [r.get(k) for k in CALL_COLS])
            seen.add(_call_key(r))
            n += 1
    c.commit()
    c.close()
    m = 0
    if (etat / "emb").exists():
        for f in (etat / "emb").rglob("*.npy"):
            dst = cache / "emb" / f.relative_to(etat / "emb")
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                m += 1
    return {"llm": n, "emb": m}


def snapshot(etat: Path, day: str, cache: Path = CACHE) -> dict:
    etat, cache = Path(etat), Path(cache)
    bad = [p for p in etat.rglob("*") if set(p.relative_to(etat).parts) & set(FORBIDDEN)] if etat.exists() else []
    if bad:
        raise ValueError(f"la branche etat ne doit contenir ni {', '.join(FORBIDDEN)} : {bad[0]}")
    keys, calls = set(), set()
    for r in _lines(etat):
        (keys.add(r["key"]) if r["t"] == "cache" else calls.add(_call_key(r)))
    new = []
    if (cache / "llm.sqlite").exists():
        c = sqlite3.connect(cache / "llm.sqlite")
        _ensure(c)
        new += [{"t": "cache", "key": k, "response": v, "ts": ts}
                for k, v, ts in c.execute("SELECT key, response, ts FROM cache ORDER BY key") if k not in keys]
        for row in c.execute(f"SELECT {', '.join(CALL_COLS)} FROM calls ORDER BY ts"):
            r = dict(zip(CALL_COLS, row))
            if _call_key(r) not in calls:
                new.append({"t": "calls", **r})
                calls.add(_call_key(r))
        c.close()
    if new:
        f = etat / "llm" / f"{day}.jsonl.gz"
        f.parent.mkdir(parents=True, exist_ok=True)
        mode = "at" if f.exists() else "wt"  # relance le même jour : on complète le fichier du jour
        with gzip.open(f, mode, encoding="utf-8") as fh:
            for r in new:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    m = 0
    if (cache / "emb").exists():
        for f in (cache / "emb").rglob("*.npy"):
            dst = etat / "emb" / f.relative_to(cache / "emb")
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)
                m += 1
    return {"llm": len(new), "emb": m}
