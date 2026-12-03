"""Accès HTTP respectueux des sources : limitation de débit par hôte, reprises, empreinte des fichiers bruts.

Aucun contournement de protection : une réponse 403/429 persistante est remontée comme erreur, jamais forcée.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

from .config import settings


class SourceError(RuntimeError):
    """Source inaccessible ou format inattendu : déclenche une alerte dans le journal d'exécution."""


@dataclass
class Fetched:
    url: str
    final_url: str
    status: int
    content_type: str
    sha256: str
    path: Path | None
    fetched_at: str
    content: bytes

    def meta(self) -> dict:
        return {k: (str(v) if isinstance(v, Path) else v) for k, v in self.__dict__.items() if k != "content"}


_last_call: dict[str, float] = {}
_lock = threading.Lock()
_session: requests.Session | None = None


def session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = settings()["http"]["user_agent"]
    return _session


def _throttle(host: str) -> None:
    gap = settings()["http"]["min_interval_seconds"]
    with _lock:
        wait = _last_call.get(host, 0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()


def fetch(url: str, *, method: str = "GET", save_to: Path | None = None, headers: dict | None = None,
          params: dict | None = None, files: dict | None = None, allow_status: tuple = (200,)) -> Fetched:
    cfg = settings()["http"]
    host = urlparse(url).netloc
    last_exc: Exception | None = None
    for attempt in range(cfg["retries"] + 1):
        _throttle(host)
        try:
            r = session().request(method, url, headers=headers, params=params, files=files,
                                  timeout=cfg["timeout_seconds"])
        except requests.RequestException as e:   # réseau : on réessaie
            last_exc = e
            time.sleep(2 ** attempt)
            continue
        if r.status_code in allow_status:
            body = r.content
            digest = hashlib.sha256(body).hexdigest()
            if save_to is not None:
                save_to.parent.mkdir(parents=True, exist_ok=True)
                save_to.write_bytes(body)
            return Fetched(url, r.url, r.status_code, r.headers.get("content-type", ""), digest, save_to,
                           datetime.now(timezone.utc).isoformat(timespec="seconds"), body)
        if r.status_code in (429, 500, 502, 503, 504) and attempt < cfg["retries"]:
            retry_after = r.headers.get("retry-after")
            time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else 5 * 2 ** attempt)
            continue
        raise SourceError(f"{url} -> HTTP {r.status_code}")
    raise SourceError(f"{url} -> échec réseau : {last_exc}")


def fetch_json(url: str, **kw) -> dict:
    f = fetch(url, **kw)
    try:
        return json.loads(f.content)
    except json.JSONDecodeError as e:
        raise SourceError(f"{url} : réponse non JSON ({f.content_type})") from e
