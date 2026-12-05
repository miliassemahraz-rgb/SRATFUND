"""Relais vers Claude Code : chaque requête est traitée par `claude -p` (mode non interactif) avec la connexion
Claude Code de l'utilisateur, donc sur sa propre consommation (abonnement), sans clé d'API.

Isolation de chaque appel, pour que la réponse dépende seulement du prompt envoyé :
- prompt système remplacé (`--system-prompt-file`) : le prompt de Claude Code n'est pas utilisé ;
- aucun outil (`--tools ""`), aucun serveur MCP (`--strict-mcp-config`), aucun réglage utilisateur ou projet
  (`--setting-sources ""`), aucune session enregistrée (`--no-session-persistence`) ;
- dossier de travail vide et temporaire : aucun CLAUDE.md de projet n'est lu ;
- ANTHROPIC_API_KEY retirée de l'environnement du sous-processus : la facturation à l'API est impossible,
  seule la connexion Claude Code (abonnement) est utilisée.
Sortie structurée : `--json-schema`, réponse lue dans le champ `structured_output`.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Iterable

# Variables retirées pour que l'appel passe par la connexion Claude Code et jamais par une clé d'API.
STRIPPED_ENV = ("ANTHROPIC_API_KEY", "EUSTRAT_ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
_LIMIT_RE = re.compile(r"rate.?limit|usage limit|limit reached|overloaded|\b429\b|\b529\b|too many requests", re.I)


class RelayError(RuntimeError):
    """Échec d'un appel (sortie illisible, erreur de Claude Code, délai dépassé)."""


class RelayRateLimited(RelayError):
    """Limite d'usage de l'abonnement atteinte et toujours active après la dernière attente."""


class RelayRefusal(RelayError):
    """Le modèle a refusé de répondre."""


@dataclass
class RelayResult:
    data: dict
    model: str
    usage: dict
    equivalent_cost_usd: float      # coût qu'aurait eu l'appel au tarif de l'API (indicatif, non facturé)
    duration_ms: int
    session_id: str | None = None
    raw: dict = field(default_factory=dict, repr=False)


@dataclass
class Request:
    id: str
    model: str
    system: str
    user: str
    schema: dict
    effort: str | None = None


class ClaudeCodeRelay:
    def __init__(self, claude_bin: str | None = None, timeout_seconds: int = 600, max_retries: int = 4,
                 rate_limit_wait_seconds: int = 300, rate_limit_max_wait_seconds: int = 5 * 3600,
                 runner: Callable | None = None, on_wait: Callable[[str], None] | None = None,
                 clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None):
        """`runner` est injectable (tests sans Claude Code) : runner(argv, stdin, env, cwd, timeout) -> (code, stdout, stderr).
        Limite d'usage : pauses de `rate_limit_wait_seconds`, chacune annoncée par `on_wait` (stderr par défaut),
        dans la limite de `rate_limit_max_wait_seconds` comptées depuis la première limite rencontrée, pour toutes
        les requêtes du relais ensemble (une réponse réussie remet le compteur à zéro). Au-delà : RelayRateLimited."""
        self.claude_bin = claude_bin or os.environ.get("EUSTRAT_CLAUDE_BIN") or shutil.which("claude") or "claude"
        self.timeout = timeout_seconds
        self.max_retries = max_retries
        self.rl_wait = rate_limit_wait_seconds
        self.rl_max_wait = rate_limit_max_wait_seconds
        self._runner = runner or _subprocess_runner
        self._on_wait = on_wait or (lambda m: print(m, file=sys.stderr, flush=True))
        self._clock = clock or (lambda: time.monotonic())
        self._sleep = sleep or (lambda s: time.sleep(s))   # résolus à l'appel (tests : time.sleep remplacé)
        self._limited_since: float | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ appel unitaire
    def argv(self, model: str, schema: dict, effort: str | None, system_file: str) -> list[str]:
        a = [self.claude_bin, "-p", "--output-format", "json", "--model", model,
             "--system-prompt-file", system_file, "--json-schema", json.dumps(schema, ensure_ascii=False),
             "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--no-session-persistence"]
        if effort:
            a += ["--effort", effort]
        return a

    def _env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in STRIPPED_ENV}
        env.setdefault("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "1")
        return env

    def complete(self, model: str, system: str, user: str, schema: dict, effort: str | None = None) -> RelayResult:
        attempt = 0
        while True:
            self._check_rate_limit_budget()
            try:
                res = self._once(model, system, user, schema, effort)
                self._limited_since = None
                return res
            except RelayRateLimited as e:
                # limite de l'abonnement : on attend la réouverture de la fenêtre, dans la limite de l'attente maximale
                with self._lock:
                    if self._limited_since is None:
                        self._limited_since = self._clock()
                    waited = self._clock() - self._limited_since
                if waited >= self.rl_max_wait:
                    self._raise_exhausted(e)
                pause = min(self.rl_wait, self.rl_max_wait - waited)
                at = (datetime.now(timezone.utc) + timedelta(seconds=pause)).strftime("%H:%M")
                self._on_wait(f"limite d'usage, nouvel essai à {at} UTC (attente {int(waited + pause)} s "
                              f"sur {self.rl_max_wait} s au plus)")
                self._sleep(pause)
            except RelayRefusal:
                raise
            except RelayError:
                attempt += 1
                if attempt > self.max_retries:
                    raise
                self._sleep(min(60, 2 ** attempt) + random.random())

    def _check_rate_limit_budget(self) -> None:
        since = self._limited_since
        if since is not None and self._clock() - since >= self.rl_max_wait:
            self._raise_exhausted(None)

    def _raise_exhausted(self, last: Exception | None):
        raise RelayRateLimited(f"limite d'usage toujours active après {self.rl_max_wait} s d'attente "
                               f"(attente maximale atteinte)" + (f" : {last}" if last else "")) from last

    def _once(self, model, system, user, schema, effort) -> RelayResult:
        with tempfile.TemporaryDirectory(prefix="eustrat-relay-") as cwd:
            sp = os.path.join(cwd, ".system_prompt.txt")
            with open(sp, "w", encoding="utf-8") as f:
                f.write(system)
            try:
                code, out, err = self._runner(self.argv(model, schema, effort, sp), user, self._env(), cwd,
                                              self.timeout)
            except subprocess.TimeoutExpired as e:
                raise RelayError(f"délai dépassé ({self.timeout} s)") from e
            except FileNotFoundError as e:
                raise RelayError(f"Claude Code introuvable ({self.claude_bin}) : installer Claude Code "
                                 "ou définir EUSTRAT_CLAUDE_BIN") from e
        return parse_output(code, out, err, model)

    # ------------------------------------------------------------------ appels en parallèle
    def map(self, requests: Iterable[Request], concurrency: int = 4,
            on_result: Callable[[Request, RelayResult | Exception], None] | None = None) -> dict:
        """Traite les requêtes avec `concurrency` processus Claude Code simultanés.
        `on_result` est appelé dès qu'une réponse arrive (mise en cache immédiate : une interruption ne perd rien).
        Renvoie {id: RelayResult | Exception}."""
        out = {}
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as ex:
            futs = {ex.submit(self.complete, r.model, r.system, r.user, r.schema, r.effort): r for r in requests}
            for fut in as_completed(futs):
                r = futs[fut]
                try:
                    res = fut.result()
                except Exception as e:      # l'élément est compté en échec ; les autres continuent
                    res = e
                out[r.id] = res
                if on_result:
                    on_result(r, res)
        return out

    # ------------------------------------------------------------------ diagnostic
    def status(self) -> dict:
        code, out, err = self._runner([self.claude_bin, "auth", "status", "--json"], "", self._env(), None, 60)
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return {"loggedIn": False, "error": (err or out).strip()[:500]}

    def version(self) -> str:
        code, out, err = self._runner([self.claude_bin, "--version"], "", self._env(), None, 60)
        return out.strip()


def parse_output(code: int, out: str, err: str, model: str) -> RelayResult:
    try:
        d = json.loads(out.strip().splitlines()[-1]) if out.strip() else None
    except (json.JSONDecodeError, IndexError):
        d = None
    text = f"{out}\n{err}"
    if d is None:
        if _LIMIT_RE.search(text):
            raise RelayRateLimited(text.strip()[:500])
        raise RelayError(f"sortie de Claude Code illisible (code {code}) : {text.strip()[:500]}")
    if d.get("is_error") or d.get("subtype") != "success":
        msg = str(d.get("result") or d.get("subtype") or "")
        if d.get("api_error_status") in (429, 529) or _LIMIT_RE.search(msg):
            raise RelayRateLimited(msg[:500])
        raise RelayError(f"erreur Claude Code ({d.get('subtype')}, {d.get('api_error_status')}) : {msg[:500]}")
    if d.get("stop_reason") == "refusal":
        raise RelayRefusal(str(d.get("result"))[:500])
    data = d.get("structured_output")
    if data is None:
        try:
            data = json.loads(d.get("result") or "")
        except json.JSONDecodeError as e:
            raise RelayError(f"réponse sans sortie structurée : {str(d.get('result'))[:300]}") from e
    usage = d.get("usage") or {}
    used_models = list((d.get("modelUsage") or {}).keys())
    return RelayResult(data=data, model=used_models[0] if len(used_models) == 1 else model,
                       usage={k: usage.get(k, 0) for k in ("input_tokens", "output_tokens",
                                                           "cache_read_input_tokens", "cache_creation_input_tokens")},
                       equivalent_cost_usd=float(d.get("total_cost_usd") or 0.0),
                       duration_ms=int(d.get("duration_ms") or 0), session_id=d.get("session_id"), raw=d)


def _subprocess_runner(argv, stdin, env, cwd, timeout):
    p = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, cwd=cwd, timeout=timeout)
    return p.returncode, p.stdout, p.stderr
