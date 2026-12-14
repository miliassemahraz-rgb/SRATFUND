"""CORDIS Horizon Europe : participants français par année de signature (réutilise eustrat.sources.cordis.read_cordis_csv)."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0]); sys.path.insert(0, __file__.rsplit("/", 2)[0])
import _net, zipfile, pandas as pd
from eustrat.sources.cordis import read_cordis_csv
p = _net.RAW / "cordis_horizon.zip"
if not p.exists(): _net.download("https://cordis.europa.eu/data/cordis-HORIZONprojects-csv.zip", "cordis_horizon.zip")
z = zipfile.ZipFile(p)
pr, bp = read_cordis_csv(z.read("project.csv").decode("utf-8")); org, bo = read_cordis_csv(z.read("organization.csv").decode("utf-8"))
print("projets:", len(pr), "lignes illisibles", bp, "| organisations:", len(org), "illisibles", bo)
pr["an"] = pr["ecSignatureDate"].str[:4]
print("projets par année de signature:", pr["an"].value_counts().sort_index().to_dict())
print("signature max:", pr["ecSignatureDate"].max())
o = org.merge(pr[["id", "an"]], left_on="projectID", right_on="id", how="left")
fr = o[o["country"] == "FR"].copy()
fr["ec"] = pd.to_numeric(fr["ecContribution"], errors="coerce")
print("lignes FR:", len(fr), "| activityType FR:", fr["activityType"].value_counts().to_dict())
prc = fr[fr["activityType"] == "PRC"]
print("PRC FR par année de signature (participants / projets / M€ UE) :")
print(prc.groupby("an").agg(participants=("ec", "size"), projets=("projectID", "nunique"), eur_M=("ec", lambda s: round(s.sum()/1e6, 1))).to_string())
print("tous types FR (M€) par année:", fr.groupby("an")["ec"].sum().div(1e6).round(1).to_dict())
print("PRC FR : vatNumber renseigné", prc["vatNumber"].notna().mean().round(3))
v = prc["vatNumber"].dropna().astype(str)
print("exemples vat:", v.head(5).tolist(), "| format FR+11 chiffres:", v.str.fullmatch(r"FR\w{2}\d{9}").mean().round(3))
print("PRC FR PME renseigné:", prc["SME"].notna().mean().round(3))
