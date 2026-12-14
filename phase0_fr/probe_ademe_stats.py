"""Statistiques ADEME aides financières : couverture par année, clés, montants. Lit data/fr/raw/ademe_aides.csv."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd
df = pd.read_csv(_net.RAW / "ademe_aides.csv", dtype=str, low_memory=False)
df["montant"] = pd.to_numeric(df["montant"], errors="coerce")
df["an"] = df["dateConvention"].str[:4]
g = df.groupby("an").agg(n=("montant", "size"), montant_M=("montant", lambda s: round(s.sum()/1e6, 1)))
print(g.to_string())
print("date max convention:", df["dateConvention"].max(), "| date min:", df["dateConvention"].min())
idb = df["idBeneficiaire"].fillna("")
print("idBeneficiaire: manquant", (idb == "").mean().round(3), "| 14 chiffres (SIRET)", idb.str.fullmatch(r"\d{14}").mean().round(3), "| 9 chiffres", idb.str.fullmatch(r"\d{9}").mean().round(3))
print("dispositifAide renseigné:", df["dispositifAide"].notna().mean().round(3)); print(df["dispositifAide"].value_counts().head(12).to_string())
print(df["nature"].value_counts().to_string()); print("notificationUE:", df["notificationUE"].value_counts().to_dict())
sub = df[df["an"].between("2022", "2026")]
print("2022-2026: lignes", len(sub), "montant total M€", round(sub["montant"].sum()/1e6,1), "| montants <=0 ou nuls:", (sub["montant"].fillna(0) <= 0).sum())
print("référence de décision commence par:", df["referenceDecision"].str[:2].value_counts().head(8).to_dict())
