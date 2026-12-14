"""Registre public des aides de minimis (data.gouv 6970b7d98239ebec02a4c6df) et aides publiques IA (6b031c42fd4c963d7dba4b5e) : métadonnées et schéma."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd
for did in ["6970b7d98239ebec02a4c6df", "6b031c42fd4c963d7dba4b5e"]:
    d = _net.get(f"https://www.data.gouv.fr/api/1/datasets/{did}/", timeout=60).json()
    print("\n==", d["title"], "|", (d.get("organization") or {}).get("name"), "| licence", d.get("license"), "| maj", d["last_modified"], "| freq", d.get("frequency"), "| couverture", d.get("temporal_coverage"))
    print((d.get("description") or "")[:900].replace("\n", " "))
    for r in d["resources"]:
        print("  -", r["title"][:70], r["format"], r.get("filesize"), r["url"][:130], (r.get("last_modified") or "")[:10])
    for r in d["resources"]:
        if r["format"] == "csv" and (r.get("filesize") or 0) < 60e6 and "ressource_csv" not in globals():
            ressource_csv = r
    if "ressource_csv" in globals():
        r = ressource_csv; nm = f"{did}.csv"
        p = _net.download(r["url"], nm)
        df = pd.read_csv(p, dtype=str, sep=None, engine="python", nrows=200000)
        print("  lignes lues:", len(df), "colonnes:", list(df.columns)); print(df.head(2).T.to_string()[:1800])
        del ressource_csv
