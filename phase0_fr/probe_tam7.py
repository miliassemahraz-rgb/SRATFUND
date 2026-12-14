"""TAM : même recherche « France » en conservant à la main le cookie d'équilibrage de charge mal formé (domain=;) que requests écarte."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
B = "https://webgate.ec.europa.eu/competition/transparency/public"
r = _net.get(B + "?lang=en", timeout=30)
sc = r.raw.headers.get_all("Set-Cookie") if hasattr(r.raw.headers, "get_all") else r.raw.headers.getlist("Set-Cookie")
lb = [c.split(";")[0] for c in sc if c.startswith("LB_TRANSPARENCY")]
print("cookie LB:", bool(lb))
if lb:
    n, v = lb[0].split("=", 1); _net._s.cookies.set(n, v, domain="webgate.ec.europa.eu", path="/competition/transparency")
tok = re.search(r'name="CSRFTOKEN"[^>]*value="([^"]+)"', r.text).group(1)
r = _net.post(B + "/search?lang=en", data={"CSRFTOKEN": tok, "countries": "CountryFRA", "_countries": "on"}, timeout=60)
t = r.text; open(_net.RAW / "tam_fr_page1.html", "w").write(t)
print(r.status_code, r.url, len(t), re.findall(r"<title>(.*?)</title>", t, re.S)[:1])
txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)); print(txt[300:1500])
for m in sorted(set(re.findall(r'(?:href|action)="([^"#]+)"', t))):
    if "transparency" in m and "assets" not in m and "lang=" not in m: print("  ", m)

print("--- suite : routes de résultats éventuelles")
for u in ["/search/results", "/search/result", "/search/list", "/search/export"]:
    r2 = _net.get(B + u + "?lang=en", timeout=30)
    t2 = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r2.text))
    print(u, r2.status_code, r2.url, len(r2.text), "|", t2[1400:1500] if "State Aid Transparency Public Search" in r2.text else t2[:150])
