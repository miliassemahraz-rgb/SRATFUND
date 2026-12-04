"""Contrôle des sources collectées avant tout calcul (J5) : un changement de format arrête la mise à jour."""
from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq

PROJECT = ["project_id", "programme", "title", "objective", "topic_id", "signature_date", "eu_contribution_eur"]
PARTICIPANT = ["project_id", "pic", "name", "activity_type", "sme", "country", "eu_contribution_eur"]
# colonnes dont dépendent dataset.build et les calculs Q1/Q2
EXPECTED: dict[str, list[str]] = {
    "calls": ["topic_id", "call_id", "programme", "title", "description", "opening_date", "budget_eur", "url"],
    "ft_projects": PROJECT,
    "ft_participants": PARTICIPANT,
    "cordis_projects": PROJECT,
    "cordis_participants": PARTICIPANT,
    "fts": ["year", "name", "amount_eur", "contract_type", "project_id"],
}
THRESHOLD = 0.80


def volumes(stage: Path) -> dict[str, int]:
    return {n: pq.ParquetFile(Path(stage) / f"{n}.parquet").metadata.num_rows
            for n in EXPECTED if (Path(stage) / f"{n}.parquet").exists()}


def check(stage: Path, previous: dict[str, int] | None) -> list[str]:
    issues = []
    for name, cols in EXPECTED.items():
        f = Path(stage) / f"{name}.parquet"
        if not f.exists():
            issues.append(f"{name} : fichier absent")
            continue
        have = set(pq.read_schema(f).names)
        issues += [f"{name} : colonne absente {c}" for c in cols if c not in have]
        n, p = pq.ParquetFile(f).metadata.num_rows, (previous or {}).get(name)
        if p and n < THRESHOLD * p:
            issues.append(f"{name} : {n} lignes contre {p} le mois précédent (seuil 80 %)")
    return issues
