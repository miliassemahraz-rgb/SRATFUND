"""Appels au LLM : sortie JSON validée par schéma, cache des réponses, compteur de coûts et plafond.

- Cache : une même requête (modèle, prompts, schéma, effort, version de prompt) n'est jamais payée deux fois et
  donne toujours la même réponse (reproductibilité ; la température n'est pas réglable sur les modèles utilisés).
- Plafond : avant chaque appel, le coût cumulé + une estimation majorée de l'appel doit rester sous le plafond.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import jsonschema

from .config import CACHE, settings

log = logging.getLogger("eustrat")


class BudgetExceeded(RuntimeError):
    pass


class LLMRefusal(RuntimeError):
    pass


def _price(model: str) -> dict:
    return settings()["llm"]["pricing_usd_per_mtok"][model]


def cost_usd(model: str, usage: dict, batch: bool = False) -> float:
    p = _price(model)
    c = (usage.get("input_tokens", 0) * p["input"] + usage.get("output_tokens", 0) * p["output"]
         + usage.get("cache_read_input_tokens", 0) * p["cache_read"]
         + usage.get("cache_creation_input_tokens", 0) * p["cache_write"]) / 1e6
    return c * (0.5 if batch else 1.0)


class CostLedger:
    """Registre persistant de tous les appels facturés (SQLite)."""

    def __init__(self, path=None):
        CACHE.mkdir(parents=True, exist_ok=True)
        self.path = path or CACHE / "llm.sqlite"
        self._lock = threading.Lock()
        with self._conn() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS calls (ts TEXT, run_id TEXT, purpose TEXT, model TEXT,
                         input_tokens INT, output_tokens INT, cache_read INT, cache_write INT, cost_usd REAL,
                         batch INT, request_id TEXT)""")
            c.execute("CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, response TEXT, ts TEXT)")
            cols = {r[1] for r in c.execute("PRAGMA table_info(calls)")}
            if "backend" not in cols:     # registres antérieurs au relais Claude Code
                c.execute("ALTER TABLE calls ADD COLUMN backend TEXT DEFAULT 'api'")
                c.execute("ALTER TABLE calls ADD COLUMN equivalent_usd REAL")

    def _conn(self):
        return sqlite3.connect(self.path, timeout=60)

    def spent_usd(self) -> float:
        """Dépense facturée à l'API (les appels via Claude Code ne sont pas facturés à l'API)."""
        with self._conn() as c:
            return c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM calls").fetchone()[0]

    def equivalent_usd(self) -> float:
        with self._conn() as c:
            return c.execute("SELECT COALESCE(SUM(equivalent_usd), 0) FROM calls WHERE backend = 'claude-code'"
                             ).fetchone()[0]

    def cap_usd(self) -> float:
        cfg = settings()["llm"]
        return cfg["budget_cap_eur"] * cfg["eur_to_usd"]

    def check(self, estimate_usd: float):
        spent = self.spent_usd()
        if spent + estimate_usd > self.cap_usd():
            raise BudgetExceeded(f"plafond atteint : dépensé {spent:.2f} USD + estimation {estimate_usd:.2f} USD "
                                 f"> plafond {self.cap_usd():.2f} USD ({settings()['llm']['budget_cap_eur']} EUR)")

    def record(self, run_id, purpose, model, usage: dict, batch=False, request_id=None, backend="api",
               equivalent_usd=None):
        billed = cost_usd(model, usage, batch) if backend == "api" else 0.0
        with self._lock, self._conn() as c:
            c.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                datetime.now(timezone.utc).isoformat(timespec="seconds"), run_id, purpose, model,
                usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                usage.get("cache_read_input_tokens", 0), usage.get("cache_creation_input_tokens", 0),
                billed, int(batch), request_id, backend,
                equivalent_usd if equivalent_usd is not None else cost_usd(model, usage, batch)))

    def cache_get(self, key):
        with self._conn() as c:
            row = c.execute("SELECT response FROM cache WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def cache_put(self, key, response):
        with self._lock, self._conn() as c:
            c.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)", (key, json.dumps(response, ensure_ascii=False),
                                                                      datetime.now(timezone.utc).isoformat()))

    def summary(self) -> str:
        with self._conn() as c:
            rows = c.execute("""SELECT purpose, model, backend, COUNT(*), SUM(input_tokens), SUM(output_tokens),
                                SUM(cost_usd), SUM(equivalent_usd) FROM calls GROUP BY purpose, model, backend""").fetchall()
        lines = [f"{p:<22} {m:<18} {b:<11} appels={n:<6} entrée={i:<10} sortie={o:<9} facturé {c:.2f} USD"
                 f"  (équivalent API {e or 0:.2f})" for p, m, b, n, i, o, c, e in rows]
        lines.append(f"TOTAL facturé à l'API {self.spent_usd():.2f} USD / plafond {self.cap_usd():.2f} USD")
        lines.append(f"Via Claude Code (abonnement, non facturé à l'API) : équivalent {self.equivalent_usd():.2f} USD")
        return "\n".join(lines)


def cache_key(**parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# Réglages du relais imposés pour un traitement (mise à jour mensuelle : attente maximale réduite, H-31).
_RELAY_OVERRIDES: dict = {}


@contextmanager
def relay_overrides(**kw):
    """Les relais créés dans ce bloc prennent ces réglages (ex. rate_limit_max_wait_seconds) au lieu de settings.yaml."""
    old = dict(_RELAY_OVERRIDES)
    _RELAY_OVERRIDES.update(kw)
    try:
        yield
    finally:
        _RELAY_OVERRIDES.clear()
        _RELAY_OVERRIDES.update(old)


class LLM:
    """Client unique du pipeline. `client` est injectable (tests sans appel réseau)."""

    def __init__(self, run=None, ledger: CostLedger | None = None, client=None, backend: str | None = None,
                 relay=None):
        self.run = run
        self.ledger = ledger or CostLedger()
        self._client = client
        self.backend = backend or ("api" if client is not None else settings()["llm"].get("backend", "api"))
        self._relay = relay
        if run is not None and hasattr(run, "record"):
            run.record.setdefault("models", {})["backend"] = self.backend

    @property
    def relay(self):
        """Relais Claude Code (paquet eustrat-relay) : appels sur la connexion Claude Code de l'utilisateur."""
        if self._relay is None:
            try:
                from eustrat_relay import ClaudeCodeRelay
            except ImportError as e:
                raise RuntimeError("Relais absent : uv pip install -e ./relay --python .venv/bin/python") from e
            rc = {**settings()["llm"].get("relay", {}), **_RELAY_OVERRIDES}
            run = self.run
            self._relay = ClaudeCodeRelay(timeout_seconds=rc.get("timeout_seconds", 600),
                                          rate_limit_wait_seconds=rc.get("rate_limit_wait_seconds", 300),
                                          rate_limit_max_wait_seconds=rc.get("rate_limit_max_wait_seconds", 18000),
                                          on_wait=run.warn if hasattr(run, "warn") else log.warning)
        return self._relay

    def _relay_call(self, purpose, model, system, user, schema, effort) -> dict:
        from eustrat_relay import RelayRefusal
        try:
            res = self.relay.complete(model, system, user, schema, effort)
        except RelayRefusal as e:
            raise LLMRefusal(f"{purpose} : refus du modèle ({e})") from e
        self.ledger.record(getattr(self.run, "id", None), purpose, res.model, res.usage, backend="claude-code",
                           equivalent_usd=res.equivalent_cost_usd, request_id=res.session_id)
        return res.data

    @property
    def client(self):
        if self._client is None:
            import anthropic
            key = os.environ.get("EUSTRAT_ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
            if not key:
                raise RuntimeError("Clé d'API absente : définir ANTHROPIC_API_KEY (ou EUSTRAT_ANTHROPIC_API_KEY).")
            # base_url explicite : le pipeline ne passe jamais par un proxy défini ailleurs dans l'environnement
            self._client = anthropic.Anthropic(api_key=key, base_url="https://api.anthropic.com", max_retries=4)
        return self._client

    def json(self, *, purpose: str, model: str, system: str, user: str, schema: dict, effort: str,
             prompt_version: str, max_tokens: int = 8000) -> dict:
        key = cache_key(model=model, system=system, user=user, schema=schema, effort=effort,
                        prompt_version=prompt_version)
        hit = self.ledger.cache_get(key)
        if hit is not None:
            return hit
        if self.backend == "claude-code":
            data = self._relay_call(purpose, model, system, user, schema, effort)
            jsonschema.validate(data, schema)
            self.ledger.cache_put(key, data)
            return data
        # estimation majorée : ~4 caractères par jeton en entrée, sortie au maximum autorisé
        p = _price(model)
        est = ((len(system) + len(user)) / 3.5 * p["input"] + max_tokens * p["output"]) / 1e6
        self.ledger.check(est)
        # streaming : évite les délais d'attente HTTP sur les réponses longues
        with self.client.messages.stream(
            model=model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        ) as stream:
            resp = stream.get_final_message()
        usage = resp.usage.to_dict() if hasattr(resp.usage, "to_dict") else dict(resp.usage)
        self.ledger.record(getattr(self.run, "id", None), purpose, model, usage,
                           request_id=getattr(resp, "_request_id", None))
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"{purpose} : refus du modèle ({getattr(resp, 'stop_details', None)})")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError(f"{purpose} : réponse tronquée (max_tokens={max_tokens})")
        text = next(b.text for b in resp.content if b.type == "text")
        data = json.loads(text)
        jsonschema.validate(data, schema)
        self.ledger.cache_put(key, data)
        return data


def _parse(msg, schema) -> dict:
    if msg.stop_reason == "refusal":
        raise LLMRefusal(f"refus du modèle ({getattr(msg, 'stop_details', None)})")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("réponse tronquée (max_tokens)")
    data = json.loads(next(b.text for b in msg.content if b.type == "text"))
    jsonschema.validate(data, schema)
    return data


def json_batch(llm: "LLM", *, purpose: str, model: str, effort: str, prompt_version: str, schema: dict,
               items: list[tuple[str, str, str]], max_tokens: int = 4000, poll_seconds: int = 60) -> dict:
    """Traitement par lots (Batch API, -50 %). items : (custom_id, system, user).
    Renvoie {custom_id: dict | Exception}. Les réponses déjà en cache ne sont pas renvoyées à l'API.
    L'identifiant du lot est conservé : une exécution interrompue reprend le même lot au lieu d'en payer un autre."""
    import time

    results, todo = {}, []
    for cid, system, user in items:
        key = cache_key(model=model, system=system, user=user, schema=schema, effort=effort,
                        prompt_version=prompt_version)
        hit = llm.ledger.cache_get(key)
        if hit is not None:
            results[cid] = hit
        else:
            todo.append((cid, system, user, key))
    if not todo:
        return results
    if llm.backend == "claude-code":
        return _relay_batch(llm, purpose, model, effort, schema, todo, results)
    p = _price(model)
    est = sum(((len(s) + len(u)) / 3.5 * p["input"] + max_tokens * 0.5 * p["output"]) / 1e6 for _, s, u, _ in todo) * 0.5
    llm.ledger.check(est)

    pending_file = CACHE / "pending_batches.json"
    pending = json.loads(pending_file.read_text()) if pending_file.exists() else {}
    sig = cache_key(purpose=purpose, keys=sorted(k for *_, k in todo))
    batch_ids = pending.get(sig)
    by_cid = {cid: (key, len(s) + len(u)) for cid, s, u, key in todo}
    if not batch_ids:
        batch_ids = []
        for i in range(0, len(todo), 10000):     # lots de 10 000 requêtes au plus
            reqs = [{"custom_id": cid, "params": {
                "model": model, "max_tokens": max_tokens, "system": system,
                "messages": [{"role": "user", "content": user}],
                "output_config": {"effort": effort, "format": {"type": "json_schema", "schema": schema}}}}
                for cid, system, user, _ in todo[i:i + 10000]]
            batch_ids.append(llm.client.messages.batches.create(requests=reqs).id)
        pending[sig] = batch_ids
        pending_file.write_text(json.dumps(pending))
    for bid in batch_ids:
        while llm.client.messages.batches.retrieve(bid).processing_status != "ended":
            time.sleep(poll_seconds)
        for r in llm.client.messages.batches.results(bid):
            cid = r.custom_id
            if r.result.type != "succeeded":
                results[cid] = RuntimeError(f"lot {bid} : {r.result.type}")
                continue
            msg = r.result.message
            usage = msg.usage.to_dict() if hasattr(msg.usage, "to_dict") else dict(msg.usage)
            llm.ledger.record(getattr(llm.run, "id", None), purpose, model, usage, batch=True)
            try:
                data = _parse(msg, schema)
                llm.ledger.cache_put(by_cid[cid][0], data)
                results[cid] = data
            except Exception as e:      # refus, troncature ou schéma invalide : l'élément est exclu et compté
                results[cid] = e
    pending.pop(sig, None)
    pending_file.write_text(json.dumps(pending))
    return results


def _relay_batch(llm, purpose, model, effort, schema, todo, results) -> dict:
    """Équivalent de la Batch API via Claude Code : requêtes en parallèle, chaque réponse mise en cache dès
    réception (une interruption ne perd que les requêtes en cours)."""
    from eustrat_relay import RelayRateLimited, Request

    keys = {cid: key for cid, _, _, key in todo}
    conc = settings()["llm"].get("relay", {}).get("concurrency", 4)

    def done(req, res):
        if isinstance(res, Exception):
            results[req.id] = res
            return
        llm.ledger.record(getattr(llm.run, "id", None), purpose, res.model, res.usage, backend="claude-code",
                          equivalent_usd=res.equivalent_cost_usd, request_id=res.session_id)
        try:
            jsonschema.validate(res.data, schema)
            llm.ledger.cache_put(keys[req.id], res.data)
            results[req.id] = res.data
        except jsonschema.ValidationError as e:
            results[req.id] = e

    llm.relay.map([Request(cid, model, s, u, schema, effort) for cid, s, u, _ in todo], concurrency=conc,
                  on_result=done)
    # limite d'usage au-delà de l'attente maximale : l'étape échoue (les réponses reçues sont déjà en cache)
    limited = next((r for r in results.values() if isinstance(r, RelayRateLimited)), None)
    if limited is not None:
        raise limited
    return results
