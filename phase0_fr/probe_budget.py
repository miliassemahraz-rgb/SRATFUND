"""Budget de l'État : jeux 2022-2026 sur data.economie.gouv.fr (Opendatasoft), data.gouv.fr (API) ; années disponibles."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
A = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets"
seen = {}
for q in ["lfi", "plf", "loi de finances", "budget vert", "plan de relance", "france 2030", "crédits programme", "projet annuel de performances"]:
    off = 0
    while off < 400:
        r = _net.get(A, params={"q": q, "limit": 100, "offset": off}, timeout=60)
        if r.status_code != 200: print(q, off, r.status_code); break
        res = r.json().get("results", [])
        for d in res:
            m = (d.get("metas") or {}).get("default", {}); seen[d["dataset_id"]] = (m.get("title"), (m.get("modified") or "")[:10], m.get("records_count"))
        if len(res) < 100: break
        off += 100
print(len(seen), "jeux uniques")
for k in sorted(seen):
    t = seen[k][0] or ""
    if re.search(r"202[2-7]|relance|2030|vert|france", k + t, re.I): print(k, "|", seen[k][0][:90], "|", seen[k][1], "|", seen[k][2])
