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

