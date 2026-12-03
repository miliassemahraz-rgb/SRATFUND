"""Phase 0 : profil des fichiers CORDIS (Horizon Europe). Lecture robuste : champs tous entre guillemets, séparés par ";"."""
import sys, re, io, pandas as pd
from pathlib import Path

def read_cordis(path):
    raw = Path(path).read_text(encoding="utf-8")
    lines = raw.split("\n")
    header = lines[0].strip().strip('"').split('";"')
    recs, buf = [], ""
    start = re.compile(r'^"[^"]*";"')
    for ln in lines[1:]:
        if start.match(ln) and buf:
            recs.append(buf); buf = ln
        else:
            buf = (buf + "\n" + ln) if buf else ln
    if buf.strip(): recs.append(buf)
    rows, bad = [], 0
    for r in recs:
        r = r.rstrip("\r\n")
        parts = r[1:-1].split('";"') if r.startswith('"') and r.endswith('"') else None
        if parts is None or len(parts) != len(header): bad += 1; continue
        rows.append(parts)
    df = pd.DataFrame(rows, columns=header).replace("", pd.NA)
    return df, bad

d = Path(sys.argv[1])
p, bp = read_cordis(d/"project.csv"); o, bo = read_cordis(d/"organization.csv")
t = pd.read_csv(d/"topics.csv", sep=";", dtype=str)
print(f"projects={len(p)} bad={bp} | orgs rows={len(o)} bad={bo}")
p["sig"] = pd.to_datetime(p.ecSignatureDate, errors="coerce")
print("signature year:\n", p.sig.dt.year.value_counts().sort_index().to_string())
print("missing:", p[["topics","masterCall","subCall","objective","ecMaxContribution","ecSignatureDate","keywords"]].isna().mean().round(3).to_dict())
print("programmes:", p.frameworkProgramme.value_counts().to_dict())
print("calls distinct (subCall):", p.subCall.nunique(), " topics distinct:", t.topic.nunique())
print("top call prefixes:", p.topics.str.extract(r'^([A-Z]+(?:-[A-Z0-9]+)?)')[0].value_counts().head(15).to_dict())
print("activityType:", o.activityType.value_counts(dropna=False).to_dict())
print("SME:", o.SME.value_counts(dropna=False).to_dict())
prc = o[o.activityType=="PRC"]
print("PRC rows", len(prc), "distinct PIC", prc.organisationID.nunique(), "distinct names", prc.name.nunique(),
      "VAT missing", round(prc.vatNumber.isna().mean(),3), "PIC missing", round(prc.organisationID.isna().mean(),3))
names = prc.groupby("organisationID").name.nunique()
print("PICs with >1 name:", (names>1).sum())
print("countries top:", prc.country.value_counts().head(10).to_dict())
prc_c = pd.to_numeric(prc.ecContribution, errors="coerce")
print("PRC ecContribution total EUR bn:", round(prc_c.sum()/1e9,2), " missing:", round(prc_c.isna().mean(),3))
print("roles:", o.role.value_counts().to_dict())
pp = p.merge(o[["projectID","activityType"]], left_on="id", right_on="projectID")
print("projects with >=1 PRC:", pp[pp.activityType=="PRC"].id.nunique())
y = p[p.sig.dt.year.between(2024,2026)]
print("projects signed 2024-26:", len(y), " of which call year <2024:",
      y.subCall.str.extract(r'-(20\d\d)')[0].astype(float).lt(2024).sum())
print("call year distribution (signed 2024-26):", y.subCall.str.extract(r'-(20\d\d)')[0].value_counts().sort_index().to_dict())
