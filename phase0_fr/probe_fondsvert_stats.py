"""Fonds Vert : montants, part des bénéficiaires par forme juridique, remplissage SIREN/SIRET. Lit data/fr/raw/fondsvert_*.csv."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0])
import _net, pandas as pd
for y in ("2023", "2024", "2025"):
    df = pd.read_csv(_net.RAW / f"fondsvert_{y}.csv", dtype=str, sep=None, engine="python")
    df["m"] = pd.to_numeric(df["montant_engage"], errors="coerce")
    key = "siren" if "siren" in df.columns else "siret_beneficiaire"
    k = df[key].fillna("")
    fj = next((c for c in df.columns if "forme" in c.lower()), None)
    print(y, "| lignes", len(df), "| montant M€", round(df["m"].sum()/1e6, 1), "| clé", key, "renseignée", (k != "").mean().round(3), "| colonnes date:", [c for c in df.columns if "date" in c.lower() or "annee" in c.lower()])
    if fj:
        s = df[fj].fillna("n.c.").str[:45].value_counts().head(6); print("   formes juridiques:", s.to_dict())
