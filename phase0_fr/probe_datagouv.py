"""Recherches data.gouv.fr : budget LFI/PLF, Bpifrance, CIR, Fonds Vert, France 2030, aides régionales (inventaire, pas de téléchargement)."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net
def srch(q, n=6):
    r = _net.get("https://www.data.gouv.fr/api/1/datasets/", params={"q": q, "page_size": n}, timeout=60)
    print(f"\n## {q}  (HTTP {r.status_code})")
    if r.status_code != 200: return
    for d in r.json()["data"]:
        print(" ", d["id"], "|", d["title"][:85], "|", (d.get("organization") or {}).get("name", "-")[:30], "| maj", d["last_modified"][:10], "|", d.get("license"))
for q in ["loi de finances crédits programme", "PLF crédits mission programme", "Bpifrance", "Bpifrance aides innovation lauréats", "crédit d'impôt recherche",
          "France 2030 lauréats", "plan de relance lauréats", "aides aux entreprises région", "aides de minimis", "subventions entreprises attribuées", "Fonds Vert", "FEDER bénéficiaires"]:
    srch(q)
