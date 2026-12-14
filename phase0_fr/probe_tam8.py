"""TAM : page de résultats (France) et mécanisme d'export, après la recherche par formulaire."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
B = "https://webgate.ec.europa.eu/competition/transparency/public"
r = _net.get(B + "?lang=en", timeout=30)
lb = [c.split(";")[0] for c in r.raw.headers.getlist("Set-Cookie") if c.startswith("LB_TRANSPARENCY")]
n, v = lb[0].split("=", 1); _net._s.cookies.set(n, v, domain="webgate.ec.europa.eu", path="/competition/transparency")
tok = re.search(r'name="CSRFTOKEN"[^>]*value="([^"]+)"', r.text).group(1)
_net.post(B + "/search?lang=en", data={"CSRFTOKEN": tok, "countries": "CountryFRA", "_countries": "on"}, timeout=60)
r = _net.get(B + "/search/results?lang=en", timeout=60); t = r.text
open(_net.RAW / "tam_fr_results.html", "w").write(t)
txt = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t)); i = txt.find("Aid Award"); print(txt[i:i+1800])
for m in sorted(set(re.findall(r'(?:href|action|data-url|data-href)="([^"#]+)"', t))):
    if "transparency" in m and "assets" not in m and "lang=" not in m: print("  ", m)
for k in ("export", "Export", "csv", "xls", "pageSize", "maxResults", "captcha"):
    print(k, [t[max(0,i.start()-100):i.start()+150].replace("\n"," ") for i in re.finditer(k, t)][:2])
