"""TAM : décrit le formulaire de recherche public (champs, pays) ; aucune soumission ici."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
B = "https://webgate.ec.europa.eu"
h = _net.get(B + "/competition/transparency/public?lang=en", timeout=30).text
f = re.search(r'<form[^>]*publicSearchForm.*?</form>', h, re.S).group(0)
print(re.search(r'<form[^>]*>', f).group(0))
names = {}
for m in re.finditer(r'<(input|select|textarea|button)([^>]*)>', f):
    a = m.group(2); n = re.search(r'name="([^"]*)"', a); ty = re.search(r'type="([^"]*)"', a); v = re.search(r'value="([^"]*)"', a)
    if n: names.setdefault(n.group(1), []).append((ty.group(1) if ty else m.group(1), v.group(1) if v else None))
for k, v in names.items(): print(k, len(v), v[:6])
i = f.find('FR'); print(f[max(0,i-300):i+200])
