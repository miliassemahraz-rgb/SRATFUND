"""Historique 2021-2022 des appels (J6, H-27) : classés avec la méthode Q1 et la taxonomie figée v1, dans un dossier
à part (results/q1/historique). Les résultats Q1 validés ne sont pas touchés."""
from __future__ import annotations

import pandas as pd

from ..config import PROCESSED, RESULTS
from ..matching.q1 import run_q1
from ..sources import ft

HIST = RESULTS / "q1" / "historique"


def history_calls(run, since: str = "2021-01-01", until: str = "2022-12-31") -> pd.DataFrame:
    calls = ft.collect_calls(since, run=run)
    calls = calls[calls.opening_date.astype(str).str[:10] <= until].reset_index(drop=True)
    calls.to_parquet(PROCESSED / "calls_2021_2022.parquet", index=False)
    run_q1(run, calls=calls, out_dir=HIST, tag="q1-historique")
    return calls
