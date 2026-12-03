"""FTS : engagements budgétaires annuels (contrôle de cohérence des montants 2024-2025, H-02)."""
from __future__ import annotations

import io

import pandas as pd

from ..config import RAW
from ..http import SourceError, fetch

URL = "https://ec.europa.eu/budget/financial-transparency-system/download/{year}_FTS_dataset_en.xlsx"

# Libellés exacts (le sigle EDF désigne aussi le Fonds européen de développement : jamais de filtre sur le sigle)
PROGRAMMES = {
    "1.0.11 - Horizon Europe": "HORIZON", "1.0.23 - Digital Europe Programme": "DIGITAL",
    "3.2.21 - Programme for Environment and Climate Action (LIFE)": "LIFE", "O.0.1 - Innovation Fund (IF)": "INNOVFUND",
    "5.0.211 - European Defence Fund (Research)": "EDF", "5.0.212 - European Defence Fund (Non Research)": "EDF",
    "5.0.24 - Defence Industrial Reinforcement Instrument": "EDIP",
    "5.0.23 - Short-term Defence instrument on common procurement": "EDIRPA",
}
COLUMNS = {"Year": "year", "Name of beneficiary": "name", "VAT number of beneficiary": "vat",
           "Beneficiary country": "country_name", "Beneficiary type": "beneficiary_type",
           "Not-for-profit organisation (NFPO)": "nfpo", "Beneficiary’s contracted amount (EUR)": "amount_eur",
           "Project ID": "project_id_field", "Subject of grant or contract": "subject", "Call ID": "call_id",
           "Type of contract*": "contract_type", "Programme name": "programme_name",
           "Reference (Budget)": "budget_ref"}


def collect(years: list[int], run) -> pd.DataFrame:
    frames = []
    for y in years:
        try:
            f = fetch(URL.format(year=y), save_to=RAW / "fts" / f"{y}_en.xlsx")
        except SourceError as e:
            run.warn(f"FTS {y} indisponible : {e}")
            continue
        run.input(f"fts_{y}", url=URL.format(year=y), sha256=f.sha256, fetched_at=f.fetched_at)
        df = pd.read_excel(io.BytesIO(f.content), dtype=str, engine="openpyxl")
        missing = set(COLUMNS) - set(df.columns)
        if missing:
            raise RuntimeError(f"FTS {y} : format modifié, colonnes manquantes {missing}")
        df = df[list(COLUMNS)].rename(columns=COLUMNS)
        df = df[df.programme_name.isin(PROGRAMMES)].copy()
        df["programme"] = df.programme_name.map(PROGRAMMES)
        na = df.project_id_field.isna() | df.project_id_field.str.startswith("N/A", na=False)
        df["project_id"] = df.project_id_field.where(~na).fillna(df.subject.str.extract(r"^\s*(1\d{8})\b")[0])
        df["amount_eur"] = pd.to_numeric(df.amount_eur, errors="coerce")
        frames.append(df.drop(columns=["project_id_field"]))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
