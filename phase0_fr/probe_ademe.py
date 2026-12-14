"""Sonde ADEME aides financières (data.gouv 640afdff7a07961cdc232d19) et Fonds Vert (66a215a463a9da4fb801b8cf)."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd, json
for did in ["640afdff7a07961cdc232d19", "66a215a463a9da4fb801b8cf"]:
    d = _net.get(f"https://www.data.gouv.fr/api/1/datasets/{did}/").json()
    print("\n==", d["title"], "| licence:", d.get("license"), "| maj:", d.get("last_modified"), "| freq:", d.get("frequency"))
    print("  couverture temporelle:", d.get("temporal_coverage"))
    for r in d["resources"]:
        print("  -", r["title"], r["format"], r.get("filesize"), r["url"], r.get("last_modified"))

print("\n--- téléchargement CSV ADEME")
p = _net.download("https://data.ademe.fr/data-fair/api/v1/datasets/les-aides-financieres-de-l'ademe/convert", "ademe_aides.csv")
df = pd.read_csv(p, dtype=str, low_memory=False)
print("lignes:", len(df)); print("colonnes:", list(df.columns))
print(df.head(2).T.to_string()[:3000])
