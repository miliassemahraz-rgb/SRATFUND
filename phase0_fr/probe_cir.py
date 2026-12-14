"""CIR/CII (MESR open data, Opendatasoft) et France Relance (data.economie) : jeux disponibles, années couvertes."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
H = "https://data.enseignementsup-recherche.gouv.fr/api/explore/v2.1/catalog/datasets"
r = _net.get(H, params={"q": "crédit d'impôt recherche", "limit": 30}, timeout=60); print("MESR", r.status_code)
for d in r.json().get("results", []):
    m = d["metas"]["default"]; print("  ", d["dataset_id"], "|", (m.get("title") or "")[:90], "|", (m.get("modified") or "")[:10], "|", m.get("records_count"), "|", m.get("license"))
for q in ["CIR", "créances cir cii", "dépense fiscale recherche"]:
    r = _net.get(H, params={"q": q, "limit": 8}, timeout=60)
    for d in r.json().get("results", []):
        m = d["metas"]["default"]; print("  [%s]" % q, d["dataset_id"], "|", (m.get("title") or "")[:80], "|", (m.get("modified") or "")[:10], "|", m.get("records_count"))
E = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
for ds in ["france-relance-donnees-agregees", "plan-de-relance-tableau-de-bord"]:
    r = _net.get(E + ds, timeout=60); j = r.json(); m = j["metas"]["default"]
    print(ds, r.status_code, "| maj", m.get("modified"), "| enregistrements", m.get("records_count"), "| licence", m.get("license"), "| champs:", [f["name"] for f in j["fields"]][:14])
