"""Phase 0 : couverture des clés de jointure FTS par programme (Project ID direct ou extrait du libellé)."""
import sys, pandas as pd
KEEP = {"1.0.11 - Horizon Europe":"HORIZON","1.0.23 - Digital Europe Programme":"DIGITAL",
        "3.2.21 - Programme for Environment and Climate Action (LIFE)":"LIFE","O.0.1 - Innovation Fund (IF)":"INNOVFUND",
        "5.0.211 - European Defence Fund (Research)":"EDF","5.0.212 - European Defence Fund (Non Research)":"EDF",
        "5.0.24 - Defence Industrial Reinforcement Instrument":"EDIP/DIRI","5.0.23 - Short-term Defence instrument on common procurement":"EDIRPA"}
for path in sys.argv[1:]:
    df = pd.read_excel(path, dtype=str, engine="openpyxl")
    df = df[df["Programme name"].isin(KEEP)].copy(); df["prog"] = df["Programme name"].map(KEEP)
    na = lambda s: s.isna() | s.str.startswith("N/A", na=False)
    df["pid_direct"] = ~na(df["Project ID"])
    df["pid_subject"] = df["Subject of grant or contract"].str.extract(r"^\s*(1\d{8})\b")[0]
    df["company"] = (df["Beneficiary type"]=="Private Companies") & (df["Not-for-profit organisation (NFPO)"]=="No")
    print("=====", path)
    g = df.groupby("prog").agg(rows=("prog","size"), pid_direct=("pid_direct","mean"),
        pid_any=("pid_subject", lambda s: 0), callid=("Call ID", lambda s: (~na(s)).mean()),
        companies=("company","sum"))
    g["pid_any"] = df.assign(a=df.pid_direct | df.pid_subject.notna()).groupby("prog").a.mean()
    print(g.round(3).to_string())
    print("Expense type:", df["Expense type"].value_counts().to_dict())
    print("Type of contract:", df["Type of contract*"].value_counts().head(8).to_dict())
    print("subject samples:", df[~df.pid_direct]["Subject of grant or contract"].sample(8, random_state=1).tolist())
