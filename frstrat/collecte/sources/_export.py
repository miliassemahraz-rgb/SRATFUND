"""Aides lues dans un export CSV d'un portail Opendatasoft (Régions, Caisse des Dépôts) : lecture et colonnes communes (sans réseau)."""
from __future__ import annotations

import io

import pandas as pd

from . import _common as c
from .. import nettoyage


def lire_csv(raw: bytes) -> pd.DataFrame:
    """CSV « ; » (BOM, UTF-8 ou Latin-1), tout en texte : un identifiant lu en nombre perdrait son zéro de tête."""
    d = pd.read_csv(io.StringIO(c.decode_bytes(raw)), sep=";", dtype=str)
    d.columns = [str(x).lstrip("\ufeff").strip() for x in d.columns]
    return d


def colonne(d: pd.DataFrame, nom: str) -> pd.Series:
    return d[nom] if nom in d.columns else pd.Series(pd.NA, index=d.index, dtype="object")


def exiger(d: pd.DataFrame, source: str, *noms: str) -> None:
    from frstrat.schema import SchemaError
    manque = [n for n in noms if n not in d.columns]
    if manque:
        raise SchemaError(f"{source} : colonnes attendues absentes : {manque} (reçues : {list(d.columns)}).")


def annee_depuis(date: pd.Series, annee: pd.Series | None = None) -> pd.Series:
    a = pd.to_numeric(annee, errors="coerce") if annee is not None else pd.Series(float("nan"), index=date.index)
    return a.where(a.notna(), date.dt.year).astype("Int64")


def dates(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s.map(nettoyage.parse_date_texte))
