"""Sonde TAM (registre des aides d'État). Cherche les points d'accès et d'export, sans automatiser de navigateur."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
B = "https://webgate.ec.europa.eu/competition/transparency/public"
for u in [B, B + "/search", B + "/search?lang=en", B + "/search/export", B + "/api", B + "/robots.txt",
          "https://webgate.ec.europa.eu/competition/transparency/robots.txt"]:
    try:
        r = _net.get(u, allow_redirects=True, timeout=30)
        print(u, r.status_code, r.headers.get("content-type"), len(r.content))
        t = r.text
        if "html" in (r.headers.get("content-type") or ""):
            print("   title:", re.findall(r"<title>(.*?)</title>", t, re.S)[:1])
            for m in sorted(set(re.findall(r'(?:src|href|action)="([^"]+)"', t)))[:40]: print("   ", m)
            for k in ("captcha", "recaptcha", "Enable JavaScript", "noscript"): 
                if k.lower() in t.lower(): print("   contient:", k)
        else: print(t[:400])
    except Exception as e: print(u, "ERR", e)
