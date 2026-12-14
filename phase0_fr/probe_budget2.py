"""Budget : jeux LFI/PLF/PAP/RAP 2022-2027 sur data.economie.gouv.fr par recherche ciblée (where=search) ; programmes suivis."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
A = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets"
found = {}
for q in ["PLF 2022", "PLF 2023", "PLF 2024", "PLF 2025", "PLF 2026", "PLF 2027", "LFI 2022", "LFI 2024", "LFI 2025", "LFI 2026", "PAP 2025", "PAP 2026", "RAP 2022", "RAP 2023", "RAP 2024", "RAP 2025", "France 2030", "plan d'investissement"]:
    r = _net.get(A, params={"where": f'search("{q}")', "limit": 40}, timeout=60)
    if r.status_code != 200: print(q, r.status_code); continue
    for d in r.json().get("results", []):
        m = d["metas"]["default"]; t = m.get("title") or ""
        if re.search(r"\b(PLF|LFI|PAP|RAP|PLR|loi de finances|2030|performance)\b", t, re.I) and re.search(r"202[2-7]|2030", t + d["dataset_id"]):
            found[d["dataset_id"]] = (t[:95], (m.get("modified") or "")[:10], m.get("records_count"))
for k in sorted(found): print(k[:70], "|", *found[k], sep=" | ")
print(len(found))
