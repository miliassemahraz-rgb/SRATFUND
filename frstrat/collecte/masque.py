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
    """Renvoie (aides enrichies et masquées, entreprises publiables).

    Masquage fail-safe : une aide garde son SIREN seulement si ce SIREN est dans `entreprises` avec
    `personne_physique` explicitement False et si la source ne l'a pas marquée personne_physique. Tout le reste
    (Sirene dit oui, non encore interrogé, introuvable, nature juridique inconnue, SIREN absent) est masqué.
    """
    out = aides.copy()
    ent = entreprises.drop_duplicates("siren").set_index("siren")
    sir = out["siren"].astype("string")

    def fill(col: str, values: pd.Series) -> None:
        if col not in out.columns:
            out[col] = pd.Series(pd.NA, index=out.index, dtype="string")
        cur = out[col].astype("string")
        out[col] = cur.where(cur.notna(), values.astype("string"))

    for col in ("naf", "categorie", "region_code"):
        fill(col, sir.map(ent[col]))
    fill("beneficiaire_type", sir.map(ent["nature_juridique"]).map(type_from_nature))

    verifie = sir.map(ent["personne_physique"]).eq(False).fillna(False).astype(bool)
    src_pp = (out["beneficiaire_type"].astype("string") == "personne_physique").fillna(False).astype(bool)
    pp_sirene = sir.map(ent["personne_physique"]).eq(True).fillna(False).astype(bool)
    verifie &= ~src_pp
    masked = ~verifie
    statut = pd.Series("masque_non_verifie", index=out.index, dtype="string")
    statut[verifie] = "verifie"
    statut[masked & (src_pp | pp_sirene)] = "masque_personne_physique"
    out["siren_statut"] = statut
    out.loc[src_pp | pp_sirene, "beneficiaire_type"] = "personne_physique"
    masked_sirens = set(sir[masked].dropna()) - {MASQUE}
    out.loc[masked, "siren"] = MASQUE
    blank = [c for c in out.columns if c in ("objectif", "dispositif_source") or "nom" in c.lower()]
    for c in blank:
        out.loc[masked, c] = pd.NA
    keep = entreprises["personne_physique"].eq(False).fillna(False).astype(bool) \
        & ~entreprises["siren"].isin(masked_sirens)
    return out, entreprises[keep].reset_index(drop=True)
