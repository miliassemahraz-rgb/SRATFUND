"""Utilitaires communs aux collecteurs d'aides (sans réseau)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.schema import AIDES_COLUMNS, validate

_SIREN = re.compile(r"^\d{9}$")


def siren_from(value) -> str | None:
    """SIREN (9 chiffres) depuis un SIREN ou un SIRET (14 chiffres) ; sinon None."""
    if value is None or pd.isna(value):
        return None
    s = re.sub(r"\s", "", str(value))
    if s.endswith(".0"):
        s = s[:-2]
    if re.fullmatch(r"\d{14}", s):
        s = s[:9]
    return s if _SIREN.match(s) else None


def stable_ids(source: str, parts: pd.DataFrame) -> pd.Series:
    """`<source>:<empreinte>` calculée sur les colonnes `parts` ; les lignes strictement identiques
    sont départagées par un rang (`-2`, `-3`...), stable tant que l'ordre du fichier l'est."""
    key = parts.fillna("").astype(str).agg("|".join, axis=1)
    h = key.map(lambda k: hashlib.sha1(k.encode("utf-8")).hexdigest()[:14])
    rank = h.groupby(h).cumcount()
    return source + ":" + h + rank.map(lambda r: "" if r == 0 else f"-{r + 1}")


def finish(df: pd.DataFrame, dropped: int = 0) -> pd.DataFrame:
    """Valide au schéma `aides` ; `attrs['dropped']` = lignes écartées (montant absent ou négatif)."""
    out = validate(df, AIDES_COLUMNS, "aides").reset_index(drop=True)
    out.attrs["dropped"] = dropped
    return out


def keep_valid_amounts(df: pd.DataFrame, strictly_positive: bool = False) -> tuple[pd.DataFrame, int]:
    m = pd.to_numeric(df["montant_eur"], errors="coerce")
    ok = m.notna() & ((m > 0) if strictly_positive else (m >= 0)) & (m != float("inf"))
    return df[ok].copy(), int((~ok).sum())


def download(run: Run, name: str, url: str, raw_dir: Path, filename: str, **kw):
    """Télécharge via eustrat.http.fetch (1 requête/s/hôte), note l'entrée dans le journal."""
    f = fetch(url, save_to=Path(raw_dir) / filename, **kw)
    run.input(name, url=url, sha256=f.sha256, fetched_at=f.fetched_at, bytes=len(f.content))
    return f


def report_dropped(run: Run, name: str, df: pd.DataFrame) -> None:
    n = df.attrs.get("dropped", 0)
    run.count(f"{name}.lignes", len(df))
    if n:
        run.warn(f"{name} : {n} ligne(s) écartée(s) (montant absent ou négatif).")
