"""Budget : schémas de PLF 2025 (dépenses par destination), RAP 2025, PLF 2026 budget vert, PAP opérateurs PLF 2027 ; présence des programmes suivis."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, re
A = "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
def meta(ds):
    r = _net.get(A + ds, timeout=60); j = r.json()
    print("\n==", ds, "|", [f["name"] for f in j["fields"]][:22]); return [f["name"] for f in j["fields"]]
for ds in ["plf25-depenses-2025-selon-destination", "performance-de-la-depense-rap-2025", "plf-2026-budget-vert", "plf-2027-pap-operateurs-subventions-lfi-n-1-et-plf-n", "plf-2023-credits_destination_nature"]:
    f = meta(ds)
    pf = next((c for c in f if c.lower() in ("programme", "code_programme", "numero_programme", "num_programme")), None)
    ex = _net.get(A + ds + "/records", params={"limit": 2}, timeout=60).json().get("results", [])
    if ex: print("  exemple:", {k: v for k, v in list(ex[0].items())[:14]})
    if pf:
        r = _net.get(A + ds + "/records", params={"limit": 100, "group_by": pf}, timeout=60)
        ps = sorted(str(x.get(pf)) for x in r.json().get("results", [])) if r.status_code == 200 else r.status_code
        suivis = {"192", "172", "424", "425", "134", "181", "174", "345", "362", "363", "364"}
        print("  programmes présents (extrait):", ps[:6], "...", len(ps), "| suivis présents:", sorted(suivis & set(map(str, ps))) if isinstance(ps, list) else ps)
