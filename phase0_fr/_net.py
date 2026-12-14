"""Aide réseau pour les sondes J0 : reprises, 1 requête/s/hôte, empreinte, jamais de contournement."""
import hashlib, time
from pathlib import Path
from urllib.parse import urlparse
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

RAW = Path(__file__).resolve().parent.parent / "data" / "fr" / "raw"
RAW.mkdir(parents=True, exist_ok=True)
_s = requests.Session()
_s.headers["User-Agent"] = "frstrat-j0-probe/0.1 (recherche, 1 req/s)"
_s.mount("https://", HTTPAdapter(max_retries=Retry(total=4, backoff_factor=2, status_forcelist=[500, 502, 503, 504], allowed_methods=None)))
_last = {}

def get(url, **kw):
    h = urlparse(url).netloc
    w = _last.get(h, 0) + 1.05 - time.monotonic()
    if w > 0: time.sleep(w)
    _last[h] = time.monotonic()
    kw.setdefault("timeout", 90)
    for i in range(2):
        try:
            r = _s.get(url, **kw); _last[h] = time.monotonic(); return r
        except requests.exceptions.RequestException as e:
            print(f"  [reprise {i+1}] {type(e).__name__}"); time.sleep(2 * (i + 1))
    raise RuntimeError("échec réseau " + url)

def post(url, **kw):
    h = urlparse(url).netloc
    w = _last.get(h, 0) + 1.05 - time.monotonic()
    if w > 0: time.sleep(w)
    _last[h] = time.monotonic()
    kw.setdefault("timeout", 90)
    return _s.post(url, **kw)

def download(url, name):
    p = RAW / name
    r = get(url, stream=True)
    r.raise_for_status()
    h = hashlib.sha256()
    with open(p, "wb") as f:
        for c in r.iter_content(1 << 20):
            f.write(c); h.update(c)
    print(f"  téléchargé {name} : {p.stat().st_size/1e6:.1f} Mo sha256={h.hexdigest()[:16]}")
    return p
