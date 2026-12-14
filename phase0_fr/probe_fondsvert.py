"""Fonds Vert : fichiers 2023, 2024, 2025 (data.gouv 66a215a463a9da4fb801b8cf) ; schéma, années, identifiant."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd
U = {"2023": "https://static.data.gouv.fr/resources/fonds-vert-liste-des-projets-subventionnes-en-2023/20240731-110636/fonds-vert-2023-export.csv",
     "2024": "https://static.data.gouv.fr/resources/fonds-vert-liste-des-projets-subventionnes/20250731-095516/fonds-vert-2024-export.csv",
     "2025": "https://static.data.gouv.fr/resources/fonds-vert-liste-des-projets-subventionnes/20260622-085623/fonds-vert-2025-export.csv"}
for y, u in U.items():
    p = _net.download(u, f"fondsvert_{y}.csv")
    df = pd.read_csv(p, dtype=str, sep=None, engine="python")
    print(y, len(df), list(df.columns)[:30])
    if y == "2025": print(df.head(2).T.to_string()[:2500])
