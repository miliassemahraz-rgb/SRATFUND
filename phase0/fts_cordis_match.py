"""Phase 0 : taux d'appariement bénéficiaires FTS (Horizon Europe) -> organisations CORDIS, par (projet, TVA) puis (projet, nom normalisé)."""
import sys, re, unicodedata, pandas as pd
sys.path.insert(0, sys.argv[1]); from cordis_profile_lib import read_cordis
def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii","ignore").decode().upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s); return re.sub(r"\s+", " ", s).strip()
def vat(s): return re.sub(r"[^A-Z0-9]", "", str(s).upper()) if isinstance(s, str) else None
o, _ = read_cordis(sys.argv[2] + "/organization.csv")
o["v"] = o.vatNumber.map(vat); o["n"] = o.name.map(norm)
kv = set(zip(o.projectID, o.v)); kn = set(zip(o.projectID, o.n))
for path in sys.argv[3:]:
    df = pd.read_excel(path, dtype=str, engine="openpyxl")
    df = df[(df["Programme name"]=="1.0.11 - Horizon Europe") & (df["Type of contract*"]=="Action Grant")].copy()
    df["pid"] = df["Project ID"].where(~df["Project ID"].str.startswith("N/A", na=True)).fillna(
        df["Subject of grant or contract"].str.extract(r"^\s*(1\d{8})\b")[0])
    df = df[df.pid.notna()]
    df["v"] = df["VAT number of beneficiary"].map(vat); df["n"] = df["Name of beneficiary"].map(norm)
    in_c = df.pid.isin(set(o.projectID))
    mv = [(p, v) in kv for p, v in zip(df.pid, df.v)]; mn = [(p, n) in kn for p, n in zip(df.pid, df.n)]
    df["m"] = pd.Series(mv, index=df.index) | pd.Series(mn, index=df.index)
    print(path, "HE grant rows", len(df), "| project in CORDIS", round(in_c.mean(),3),
          "| beneficiary matched (VAT or name) among those", round(df[in_c].m.mean(),3))
    co = df[(df["Beneficiary type"]=="Private Companies") & (df["Not-for-profit organisation (NFPO)"]=="No") & in_c]
    print("   companies (FTS def.) rows", len(co), "matched", round(co.m.mean(),3))

# Accord des définitions « entreprise » (FTS vs CORDIS PRC), sur le dernier fichier
key = o.drop_duplicates(["projectID","v"]).set_index(["projectID","v"]).activityType
df["act"] = [key.get((p, v)) for p, v in zip(df.pid, df.v)]
df["fts_co"] = (df["Beneficiary type"]=="Private Companies") & (df["Not-for-profit organisation (NFPO)"]=="No")
print(pd.crosstab(df.fts_co, df.act.fillna("non apparié")).to_string())
