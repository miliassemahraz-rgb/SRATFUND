"""TAM : lit les scripts publics de la page de résultats pour repérer les routes JSON/export (lecture seule, pas d'exécution JS)."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
B = "https://webgate.ec.europa.eu"
t = open(_net.RAW / "tam_fr_results.html").read()
srcs = [s for s in re.findall(r'src="([^"]+\.js)"', t) if "transparency/assets" in s and "jquery" not in s.lower()]
print(srcs)
r = _net.get(B + "/competition/transparency/public?lang=en", timeout=30)
lb = [c.split(";")[0] for c in r.raw.headers.getlist("Set-Cookie") if c.startswith("LB_TRANSPARENCY")]
for s in srcs:
    js = _net.get(B + s, timeout=60).text
    print("==", s, len(js))
    for m in sorted(set(re.findall(r"""["'](/competition/transparency/[^"'\s]+|[a-zA-Z/]*(?:export|Export|search|results|data)[a-zA-Z/?=&]*)["']""", js)))[:40]: print("   ", m)
    for k in ("xport", "captcha", "recaptcha", "ajax"):
        print("  ", k, [js[max(0,i.start()-120):i.start()+200].replace("\n"," ") for i in re.finditer(k, js)][:2])
