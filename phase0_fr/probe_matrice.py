"""Matrice dispositif x année : ADEME (dispositifAide), minimis (régime, autorité), CORDIS (programme/ legalBasis). Lit data/fr/raw/. Une requête INSEE pour compter les observations."""
import sys; sys.path.insert(0, __file__.rsplit("/", 1)[0]); sys.path.insert(0, __file__.rsplit("/", 2)[0])
import _net, re, zipfile, pandas as pd
df = pd.read_csv(_net.RAW / "ademe_aides.csv", dtype=str, low_memory=False)
df["m"] = pd.to_numeric(df["montant"], errors="coerce"); df["an"] = df["dateConvention"].str[:4]
df = df[df["an"].between("2022", "2026")].copy()
df["disp"] = df["dispositifAide"].fillna("(sans dispositif)")
vc = df["disp"].value_counts(); gros = set(vc[vc >= 50].index)
df["disp"] = df["disp"].where(df["disp"].isin(gros), "autres (< 50 lignes)")
n = df.pivot_table(index="disp", columns="an", values="m", aggfunc="size", fill_value=0)
e = df.pivot_table(index="disp", columns="an", values="m", aggfunc="sum", fill_value=0).div(1e6).round(1)
out = n.astype(str) + " / " + e.astype(str)
out["total"] = n.sum(axis=1)
pd.set_option("display.width", 300); pd.set_option("display.max_colwidth", 70)
print("ADEME : dispositifs avec >= 50 lignes sur 2022-2026 :", len(gros), "; cellule = nombre / M€")
print("| Dispositif | " + " | ".join(n.columns) + " |"); print("|---|" + "---|" * len(n.columns))
lines = ["| Dispositif (ADEME `dispositifAide`) | " + " | ".join(n.columns) + " |", "|---|" + "---|" * len(n.columns)]
for d, r in out.sort_values("total", ascending=False).iterrows():
    lines.append("| " + d.replace("|", "/") + " | " + " | ".join(r[c] for c in n.columns) + " |")
DOC = __file__.rsplit("/", 2)[0] + "/frstrat/docs/matrice_ademe_dispositifs.md"
open(DOC, "w").write("# Matrice ADEME : dispositif x année d'octroi (nombre d'aides / M€)\n\nGénérée par `phase0_fr/probe_matrice.py` le 14/12/2026 depuis `data/fr/raw/ademe_aides.csv`. Dispositifs avec au moins 50 lignes sur 2022-2026, le reste groupé en « autres ». 2026 incomplète.\n\n" + "\n".join(lines) + "\n")
print("\n".join(lines[:3 + 22])); print("fichier écrit :", DOC)
mm = pd.read_csv(_net.RAW / "6970b7d98239ebec02a4c6df.csv", dtype=str, sep=None, engine="python", encoding="utf-8-sig")
mm["m"] = pd.to_numeric(mm["montant_esb"], errors="coerce")
print("\nMinimis par régime (2026) :", mm.groupby("regime")["m"].agg(["size", lambda s: round(s.sum()/1e6, 1)]).to_dict("index"), "| colonne base juridique :", [c for c in mm.columns if "jurid" in c.lower() or "base" in c.lower()])
z = zipfile.ZipFile(_net.RAW / "cordis_horizon.zip")
from eustrat.sources.cordis import read_cordis_csv
pr, _ = read_cordis_csv(z.read("project.csv").decode("utf-8")); org, _ = read_cordis_csv(z.read("organization.csv").decode("utf-8"))
pr["an"] = pr["ecSignatureDate"].str[:4]
print("\nCORDIS colonnes projet pertinentes :", [c for c in pr.columns if c in ("fundingScheme", "frameworkProgramme", "legalBasis", "masterCall")])
o = org[(org["country"] == "FR") & (org["activityType"] == "PRC")].merge(pr[["id", "an", "fundingScheme"]], left_on="projectID", right_on="id")
o["ec"] = pd.to_numeric(o["ecContribution"], errors="coerce")
print("CORDIS PRC FR par fundingScheme x année (nombre / M€) :")
t = o[o["an"].between("2022", "2026")]
for fs, g in t.groupby("fundingScheme"):
    if len(g) >= 50: print("|", fs, "|", " | ".join(f"{(g['an']==y).sum()} / {g.loc[g['an']==y,'ec'].sum()/1e6:.1f}" for y in "2022 2023 2024 2025 2026".split()), "|")
print("autres schémas (<50) :", int(t.groupby("fundingScheme").size().loc[lambda s: s < 50].sum()))
r = _net.get("https://api.insee.fr/series/BDM/V1/data/SERIES_BDM/001565530?startPeriod=2022-01&endPeriod=2026-12", timeout=40)
obs = re.findall(r"<Obs\b[^>]*TIME_PERIOD=\"([^\"]+)\"", r.text)
print("\nINSEE 001565530 : éléments Obs =", len(obs), "de", obs[0] if obs else None, "à", obs[-1] if obs else None)
