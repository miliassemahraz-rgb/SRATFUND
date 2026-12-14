"""Registre de minimis : couverture temporelle, identifiant, montants. Lit data/fr/raw/6970b7d98239ebec02a4c6df.csv."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd
df = pd.read_csv(_net.RAW / "6970b7d98239ebec02a4c6df.csv", dtype=str, sep=None, engine="python", encoding="utf-8-sig")
print(len(df), list(df.columns))
df["m"] = pd.to_numeric(df["montant_esb"], errors="coerce")
print("date_octroi min/max:", df["date_octroi"].min(), df["date_octroi"].max(), "| publication max:", df["date_publication"].max())
print("octroi par mois:", df["date_octroi"].str[:7].value_counts().sort_index().tail(14).to_dict())
print("délai octroi->publication (jours, médiane):", (pd.to_datetime(df["date_publication"], errors="coerce") - pd.to_datetime(df["date_octroi"], errors="coerce")).dt.days.median())
idb = df["identifiant_beneficiaire"].fillna("")
print("identifiant: 9 chiffres", idb.str.fullmatch(r"\d{9}").mean().round(3), "| 14 chiffres", idb.str.fullmatch(r"\d{14}").mean().round(3), "| vide", (idb == "").mean().round(3))
print("montant total M€:", round(df["m"].sum()/1e6, 1), "| médiane €:", df["m"].median(), "| p95:", df["m"].quantile(.95))
print(df["instrument_aide"].value_counts().head(8).to_dict()); print(df["regime"].value_counts().to_dict()); print(df["autorite"].value_counts().head(8).to_dict())
print("secteur NACE renseigné:", df["secteur_aide"].notna().mean().round(3), df["secteur_aide"].head(3).tolist())
