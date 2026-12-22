"""Schéma canonique des tables fr-strat et validation."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd


class SchemaError(ValueError):
    """Table non conforme au schéma."""


# nom -> dtype pandas
AIDES_COLUMNS: dict[str, str] = {
    "aide_id": "string", "source": "string", "dispositif_id": "string",
    "dispositif_source": "string",          # libellé du dispositif tel que la source le donne
    "dispositif_libelle": "string",         # facultatif : sous-dispositif fin (programme d'une Région, `subv_regions`), distinct
                                            # de l'attribuant porté par `dispositif_source`
    "annee": "Int64", "date_octroi": "datetime64[ns]", "montant_eur": "float64",
    "montant_type": "string", "siren": "string", "naf": "string", "region_code": "string",
    "categorie": "string", "beneficiaire_type": "string", "instrument": "string",
    "objectif": "string", "siren_statut": "string", "source_url": "string", "source_sha256": "string",
    "nature_montant": "string",             # attribue | vote | verse | contribution_ue | equivalent_subvention | avance_remboursable | cout_total | inconnu (HF-94)
    "seuil_publication_eur": "float64",     # seuil sous lequel la source ne publie pas (23 000 € pour certaines), NA si aucun
    "drapeau_montant": "string",            # extreme, rond_million, ajustement_negatif, net_apres_annulation (séparés par « ; »)
    "drapeau_doublon": "string",            # doublon_probable : même clé dans la source sans objet distinctif, gardé
    "date_debut": "datetime64[ns]",         # début de la période financée (engagement pluriannuel), NA si inconnu (HF-99)
    "date_fin": "datetime64[ns]",           # fin de la période financée, NA si inconnue (HF-99)
}
ENTREPRISES_COLUMNS: dict[str, str] = {
    "siren": "string", "naf": "string", "section_naf": "string", "tranche_effectif": "string",
    "categorie": "string", "region_code": "string", "date_creation": "datetime64[ns]",
    "nature_juridique": "string", "personne_physique": "boolean",
}
CONTEXTE_COLUMNS: dict[str, str] = {
    "indicateur_id": "string", "annee": "Int64", "valeur": "float64", "unite": "string",
    "date_publication": "datetime64[ns]", "source_url": "string",
}
# Séries économiques longues (HF-97) : UNE ligne par série × période, unité explicite et normalisée (UNIT_MULT appliqué).
CONTEXTE_LONG_COLUMNS: dict[str, str] = {
    "serie_id": "string", "source": "string", "jeu": "string", "libelle": "string",
    "periode": "string",                    # « 2024 », « 2024-Q3 » ou « 2024-07 »
    "annee": "Int64", "frequence": "string", "fin_periode": "datetime64[ns]",
    "valeur": "float64",                    # dans `unite`, UNIT_MULT de la source déjà appliqué
    "unite": "string", "unite_source": "string", "multiplicateur_source": "Int64",
    "base": "string",                       # base de comptabilité ou d'indice (CNA-2020, base 100 en 2021…), NA si sans objet
    "rupture_base": "string",               # note de rupture de série ou de base, NA si aucune
    "statut_observation": "string", "serie_arretee": "boolean", "usage_modele": "boolean",
    "delai_publication_jours": "Int64",     # délai prudent entre la fin de la période et sa disponibilité (anti-fuite)
    "date_publication": "datetime64[ns]", "source_url": "string",
}
BUDGET_COLUMNS: dict[str, str] = {
    "programme": "string", "annee": "Int64", "etape": "string", "ae_eur": "float64",
    "cp_eur": "float64", "source_url": "string",
}
BUDGET_ETAT_COLUMNS: dict[str, str] = {
    "annee": "Int64", "etape": "string",   # plf (projet de loi déposé) ou lfi (loi votée)
    "perimetre": "string",                 # credits_programme | budget_vert | subventions_operateurs : on ne compare que dans un même périmètre
    "mission": "string", "programme_code": "string", "programme_libelle": "string",
    "action": "string", "action_libelle": "string", "operateur": "string",
    "ae": "float64", "cp": "float64",      # euros ; ae vide pour le budget vert (crédits de paiement seulement)
    "jeu": "string", "source_url": "string", "licence": "string",
    "publie_le": "datetime64[ns]",         # date de mise en ligne du jeu (métadonnées data.gouv.fr), NA si inconnue
}
QUARANTAINE_COLUMNS: dict[str, str] = {      # lignes écartées par le nettoyage (HF-94) : jamais de nom ni d'identifiant de bénéficiaire
    "version": "string", "source": "string", "aide_id": "string", "motif": "string", "annee": "Int64", "montant_eur": "float64",
}
AAP_COLUMNS: dict[str, str] = {
    "aap_id": "string", "titre": "string", "financeur": "string", "programme": "string",
    "famille": "string",                    # famille de config/fr/dispositifs.yaml (`autre` si le rattachement n'est pas net)
    "dispositif_id": "string",              # seulement si une règle évidente existe
    "annee": "Int64",                       # année de l'édition : ouverture si connue, sinon année d'édition de la source
    "date_ouverture": "datetime64[ns]", "date_cloture": "datetime64[ns]", "budget_eur": "float64",
    "beneficiaires_cibles": "string", "secteurs": "string", "region_code": "string", "url": "string",
    "statut": "string", "origine": "string", "source": "string", "source_url": "string", "source_sha256": "string",
}

# colonnes obligatoires par table
REQUIRED: dict[str, tuple[str, ...]] = {
    "aides": ("aide_id", "source", "annee", "montant_eur", "source_url", "source_sha256"),
    "entreprises": ("siren",),
    "contexte": ("indicateur_id", "annee", "valeur"),
    "contexte_long": ("serie_id", "source", "periode", "annee", "frequence", "valeur", "unite", "source_url"),
    "budget": ("programme", "annee", "etape"),
    "budget_etat": ("annee", "etape", "perimetre", "programme_code", "jeu", "source_url"),
    "quarantaine": ("version", "source", "aide_id", "motif"),
    "aap": ("aap_id", "titre", "financeur", "famille", "origine", "source", "source_url", "source_sha256"),
}
# valeurs autorisées (NA toujours admis pour une colonne facultative)
ALLOWED: dict[str, dict[str, tuple[str, ...]]] = {
    "aides": {
        "montant_type": ("subvention", "avance", "pret", "credit_impot", "esb", "garantie", "autre"),
        "categorie": ("PME", "ETI", "GE"),
        "siren_statut": ("verifie", "masque_personne_physique", "masque_non_verifie"),
        "nature_montant": ("attribue", "vote", "verse", "contribution_ue", "equivalent_subvention", "avance_remboursable",
                           "cout_total", "inconnu"),
        "beneficiaire_type": ("entreprise", "collectivite", "association", "public",
                              "personne_physique", "autre"),
    },
    "budget": {"etape": ("PLF", "LFI")},
    "budget_etat": {"etape": ("plf", "lfi"), "perimetre": ("credits_programme", "budget_vert", "subventions_operateurs")},
    "aap": {"statut": ("ouvert", "clos", "a_venir"), "origine": ("catalogue", "deduite"),
            "famille": ("innovation", "industrie_decarbonation", "energie", "numerique", "recherche",
                        "territoires", "export", "emploi_formation", "autre")},
}
UNIQUE: dict[str, str] = {"aides": "aide_id", "aap": "aap_id"}
# `aides.montant_eur` peut être négatif UNIQUEMENT pour un ajustement négatif signalé (nettoyage, HF-94) : voir `validate`.
NON_NEGATIVE: dict[str, tuple[str, ...]] = {"aap": ("budget_eur",)}

_SIREN = re.compile(r"^(\d{9}|masque)$")


def _cast(s: pd.Series, dtype: str, col: str, name: str) -> pd.Series:
    try:
        if dtype == "string":
            return s.astype("string")
        if dtype == "Int64":
            return pd.to_numeric(s, errors="raise").astype("Int64")
        if dtype == "float64":
            return pd.to_numeric(s, errors="raise").astype("float64")
        if dtype == "datetime64[ns]":
            return pd.to_datetime(s, errors="raise").astype("datetime64[ns]")
        if dtype == "boolean":
            return s.astype("boolean")
    except (ValueError, TypeError) as e:
        raise SchemaError(f"Table « {name} » : la colonne « {col} » n'a pas le type {dtype} ({e}).") from e
    raise SchemaError(f"Type inconnu {dtype} pour « {col} ».")


def _empty(index, dtype: str) -> pd.Series:
    """Colonne facultative absente : NA du bon type."""
    if dtype == "float64":
        return pd.Series(float("nan"), index=index, dtype=dtype)
    if dtype == "datetime64[ns]":
        return pd.Series(pd.NaT, index=index, dtype=dtype)
    return pd.Series(pd.NA, index=index, dtype=dtype)


def validate(df: pd.DataFrame, columns: dict[str, str], name: str) -> pd.DataFrame:
    """Valide `df` ; ajoute les colonnes facultatives absentes (NA) ; renvoie les colonnes dans l'ordre du schéma."""
    required = REQUIRED.get(name, ())
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise SchemaError(f"Table « {name} » : colonne(s) obligatoire(s) absente(s) : {', '.join(missing)}.")
    out = pd.DataFrame(index=df.index)
    for col, dtype in columns.items():
        out[col] = _cast(df[col], dtype, col, name) if col in df.columns else _empty(df.index, dtype)
    for col in required:
        if out[col].isna().any():
            raise SchemaError(f"Table « {name} » : la colonne obligatoire « {col} » contient des valeurs manquantes.")
        if columns[col] == "string" and (out[col].str.strip() == "").any():
            raise SchemaError(f"Table « {name} » : la colonne obligatoire « {col} » contient des valeurs vides.")
    for col, dtype in columns.items():
        if dtype == "float64" and np.isinf(out[col].to_numpy(dtype="float64", na_value=np.nan)).any():
            raise SchemaError(f"Table « {name} » : « {col} » contient une valeur infinie.")
    for col in NON_NEGATIVE.get(name, ()):
        if (out[col] < 0).any():
            raise SchemaError(f"Table « {name} » : « {col} » doit être positif ou nul.")
    if name == "aides":
        neg = out["montant_eur"] < 0
        if neg.any() and not (out.loc[neg, "drapeau_montant"].fillna("").str.contains("ajustement_negatif")).all():
            raise SchemaError("Table « aides » : « montant_eur » négatif sans le drapeau « ajustement_negatif » (nettoyage, HF-94).")
    for col, allowed in ALLOWED.get(name, {}).items():
        bad = out[col].dropna()[~out[col].dropna().isin(allowed)]
        if len(bad):
            raise SchemaError(f"Table « {name} » : valeur(s) interdite(s) dans « {col} » : "
                              f"{sorted(set(bad))} (attendu : {', '.join(allowed)}).")
    if "siren" in out.columns:
        s = out["siren"].dropna()
        bad = s[~s.str.match(_SIREN)]
        if len(bad):
            raise SchemaError(f"Table « {name} » : « siren » invalide (9 chiffres ou « masque ») : {sorted(set(bad))[:3]}.")
    key = UNIQUE.get(name)
    if key and out[key].duplicated().any():
        raise SchemaError(f"Table « {name} » : doublon(s) dans « {key} » : {sorted(set(out[key][out[key].duplicated()]))[:3]}.")
    return out
