"""Dédoublonnage entre sources.

Règle (plan fr-strat, Task 3, étendue en C2) : deux lignes sont la même aide si elles ont le même `siren`,
la même `annee`, des `source` différentes et des montants à ± 1 % l'un de l'autre (écart relatif au plus grand
des deux). On garde la ligne de la source la plus prioritaire, ordre `ademe` > `fonds_vert` > `cordis_fr` >
`tam` > `minimis` (autre source : en dernier), et on note les `aide_id` écartés dans `doublons` (séparés par
« ; »). Une ligne conservée absorbe au plus un doublon par autre source (le plus proche en montant) ; deux montants nuls ne sont jamais fusionnés ; les lignes sans SIREN utilisable
(NA ou `masque`) ne sont jamais fusionnées ; deux lignes de la même source ne sont jamais fusionnées.
"""
from __future__ import annotations

import pandas as pd

PRIORITE = ("ademe", "fonds_vert", "cordis_fr", "tam", "minimis")
TOLERANCE = 0.01


def cross_source(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy().reset_index(drop=True)
    rank = out["source"].map({s: i for i, s in enumerate(PRIORITE)}).fillna(len(PRIORITE))
    out["_rank"] = rank
    out["doublons"] = pd.Series(pd.NA, index=out.index, dtype="string")
    drop: set[int] = set()
    cand = out[out["siren"].notna() & (out["siren"] != "masque") & out["annee"].notna()]
    cand = cand[cand.groupby(["siren", "annee"])["source"].transform("nunique") >= 2]
    for _, g in cand.groupby(["siren", "annee"]):
        g = g.sort_values(["_rank", "montant_eur"], kind="stable")
        for i in g.index:
            if i in drop:
                continue
            best: dict[str, tuple[float, int]] = {}   # par source : (écart, ligne) le plus proche
            for j in g.index:
                if j == i or j in drop or out.at[j, "_rank"] < out.at[i, "_rank"]:
                    continue
                sj = out.at[j, "source"]
                if sj == out.at[i, "source"]:
                    continue
                a, b = float(out.at[i, "montant_eur"]), float(out.at[j, "montant_eur"])
                m = max(abs(a), abs(b))
                if m > 0 and abs(a - b) <= TOLERANCE * m and (sj not in best or abs(a - b) < best[sj][0]):
                    best[sj] = (abs(a - b), j)
            found = [j for _, j in best.values()]
            if found:
                drop.update(found)
                out.at[i, "doublons"] = ";".join(out.loc[found, "aide_id"].astype(str))
    out = out.drop(index=sorted(drop)).drop(columns="_rank").reset_index(drop=True)
    return out
