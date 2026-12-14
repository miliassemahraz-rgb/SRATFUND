"""CIR/CII chez le MESR (recherche par where=search) ; R&D des entreprises (années) ; accès aides-territoires, Bpifrance, Légifrance, budget.gouv.fr."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net
H = "https://data.enseignementsup-recherche.gouv.fr/api/explore/v2.1/catalog/datasets"
for q in ["crédit d'impôt recherche", "CIR", "CII", "créance"]:
    r = _net.get(H, params={"where": f'search("{q}")', "limit": 10}, timeout=60)
    print("MESR", q, r.status_code, r.json().get("total_count") if r.status_code == 200 else r.text[:100])
    if r.status_code == 200:
        for d in r.json()["results"][:10]:
            m = d["metas"]["default"]; print("   ", d["dataset_id"], "|", (m.get("title") or "")[:90], "|", (m.get("modified") or "")[:10], "|", m.get("records_count"))
r = _net.get(H + "/fr-esr-rd-moyens-entreprises/records", params={"limit": 1, "order_by": "annee desc"}, timeout=60)
print("R&D entreprises:", r.status_code, r.text[:600])
print("\n--- accès")
for u in ["https://aides-territoires.beta.gouv.fr/api/aids/?page_size=1", "https://data.bpifrance.fr/", "https://www.legifrance.gouv.fr/", "https://www.budget.gouv.fr/documentation/documents-budgetaires", "https://www.budget.gouv.fr/budget-etat/open-data"]:
    try:
        r = _net.get(u, timeout=30); print(r.status_code, u, r.headers.get("content-type"), len(r.content), "|", r.text[:140].replace("\n", " "))
    except Exception as e: print("ERR", u, str(e)[:100])
