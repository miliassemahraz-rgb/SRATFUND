"""Enrichissement par Sirene et masquage des personnes physiques avant toute publication."""
from __future__ import annotations

import pandas as pd

MASQUE = "masque"


def type_from_nature(nj) -> object:
    """Type de bénéficiaire d'après la catégorie juridique INSEE."""
    if nj is None or pd.isna(nj) or not str(nj):
        return pd.NA
    n = str(nj)
    if n[0] == "1":
        return "personne_physique"
    if n[0] == "9":
        return "association"
    if n[0] == "7":
        return "collectivite" if n[:2] in ("72", "73") else "public"
    if n[0] in "56":
        return "entreprise"
    return "autre"


def apply(aides: pd.DataFrame, entreprises: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Renvoie (aides enrichies et masquées, entreprises sans personnes physiques)."""
    out = aides.copy()
    ent = entreprises.drop_duplicates("siren").set_index("siren")
    sir = out["siren"]

    def fill(col: str, values: pd.Series) -> None:
        if col not in out.columns:
            out[col] = pd.Series(pd.NA, index=out.index, dtype="string")
        out[col] = out[col].where(out[col].notna(), values.astype(out[col].dtype))

    for col, ecol in (("naf", "naf"), ("categorie", "categorie"), ("region_code", "region_code")):
        fill(col, sir.map(ent[ecol]).astype("string"))
    fill("beneficiaire_type", sir.map(ent["nature_juridique"]).map(type_from_nature).astype("string"))

    pp_sirene = sir.map(ent["personne_physique"]).fillna(False).astype(bool)
    pp = pp_sirene | (out["beneficiaire_type"] == "personne_physique").fillna(False) | (sir == MASQUE)
    out.loc[pp, "beneficiaire_type"] = "personne_physique"
    out.loc[pp, "siren"] = MASQUE
    blank = [c for c in out.columns if c in ("objectif", "dispositif_source") or "nom" in c.lower()]
    for c in blank:
        out.loc[pp, c] = pd.NA
    pub = entreprises[~entreprises["personne_physique"].fillna(False).astype(bool)].reset_index(drop=True)
    return out, pub
