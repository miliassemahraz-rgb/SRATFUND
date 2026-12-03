"""Phase 0 : profil des fichiers annuels FTS."""
import sys, pandas as pd
PROG_PAT = r"Horizon Europe|HORIZON|Digital Europe|DIGITAL|LIFE|Innovation Fund|Defence|EDF|EDIP"
for path in sys.argv[1:]:
    df = pd.read_excel(path, dtype=str, engine="openpyxl")
    print("=====", path, df.shape)
    print("Programme name top:", df["Programme name"].value_counts().head(40).to_string())
    sel = df[df["Programme name"].str.contains(PROG_PAT, case=False, na=False)]
    print("\n-- in-scope programmes:", sel["Programme name"].value_counts().to_dict())
    print("rows", len(sel))
    for c in ["Call ID","Project ID","Main registration number of beneficiary","VAT number of beneficiary","Beneficiary type"]:
        s = sel[c]; na = s.isna() | s.str.startswith("N/A", na=False)
        print(f"  {c}: missing/NA {na.mean():.3f}  distinct {s.nunique()}")
    print("  Beneficiary type:", sel["Beneficiary type"].value_counts().to_dict())
    print("  NFPO x type:", pd.crosstab(sel["Beneficiary type"], sel["Not-for-profit organisation (NFPO)"]).to_string())
    pc = sel[sel["Beneficiary type"].str.contains("Private Compan", na=False)]
    print("  private companies rows", len(pc), "NFPO=Yes share", round((pc["Not-for-profit organisation (NFPO)"]=="Yes").mean(),3))
    amt = pd.to_numeric(pc["Beneficiary’s contracted amount (EUR)"], errors="coerce")
    print("  private companies contracted EUR bn", round(amt.sum()/1e9,2), "missing amt", round(amt.isna().mean(),3))
    print("  sample Call/Project IDs by programme:")
    for prog, g in sel.groupby("Programme name"):
        print("   ", prog, "|", g["Call ID"].dropna().head(3).tolist(), "|", g["Project ID"].dropna().head(3).tolist())
    print("  Source of amount:", sel["Source of (estimated) detailed amount"].str[:80].value_counts().to_dict())
    print("  countries top:", sel["Beneficiary country"].value_counts().head(8).to_dict())
    dup = sel.duplicated(subset=["Reference (Budget)","Name of beneficiary"]).sum(); print("  dup (ref,name):", dup)
