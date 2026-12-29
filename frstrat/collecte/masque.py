"""Enrichissement par Sirene et masquage des personnes physiques avant toute publication."""
from __future__ import annotations

import re

import pandas as pd

MASQUE = "masque"
NOM_MASQUE = "[nom masqué]"
TEXTES_LIBRES = ("objectif", "titre")      # colonnes de texte libre publiées (tables `aides` et `aap`)

# HF-108 : civilité suivie d'un à quatre mots à majuscule initiale (particules comprises). Les noms sans civilité ne sont pas détectés.
_CIV = (r"(?:monsieur|messieurs|madame|mesdames|mademoiselle|mmes|mme|mlle|mr|docteur|dr|professeur|pr|ma[iî]tre|me"
        r"|(?<![\d\-&.])(?<!\d\s)mm?(?!\.)|mm?(?=\.))")       # « 50 m », « 150 MM », « ZFE-m » : pas des civilités
_DEBUT = r"(?<![\w¨©])(?i:" + _CIV + r")(?![\w’'\-])(?:\.\s*|\s+)"       # ¨© : texte mal encodé (« 4Ã¨me »)
# Mots de fonction (ou expressions : maître d'ouvrage, maître d'œuvre…) : « M. le Maire » n'est pas un nom.
_FONCTION = (r"(?:maire|mairesse|pr[ée]sidente?|directeur|directrice|pr[ée]fète|pr[ée]fet|sous-pr[ée]fet|proviseure?|principale?"
             r"|ministre|d[ée]put[ée]e?|s[ée]nateur|s[ée]natrice|recteur|rectrice|secr[ée]taire|commissaire"
             r"|ouvrage|oeuvre|œuvre|armes|nageur|autel)(?![\w\-])")
_ARTICLE = r"(?:(?:le|la|les|de|du|d)\s+|[ld]['’]\s*)?"
_PARTICULE = r"(?:(?i:de|du|le|la|van|von)\s+|(?i:d)['’]\s*)"
_INITIALE = r"(?:[A-ZÀ-ÖØ-Þ](?:\.-?\s*|-|\s+))"
_MOT = r"[A-ZÀ-ÖØ-Þ](?:[^\W\d_]|['’\-](?=[^\W\d_]))+(?![\w])"       # deux lettres au moins : « M.A.O. » reste un sigle
_UNITE = _PARTICULE + r"*" + _INITIALE + r"*" + _MOT
_SUITE = r"(?:\s+(?!(?i:" + _CIV + r")(?![\w]))" + _UNITE + r"){0,3}"      # une autre civilité ouvre un autre nom
CIVILITE_NOM = re.compile(_DEBUT + r"(?!(?i:" + _ARTICLE + _FONCTION + r"))" + _UNITE + _SUITE)
# « Madame la Présidente Prénom NOM » : la fonction reste, le nom qui la suit est masqué.
_FONCTION_NOM = re.compile(
    r"(" + _DEBUT + r"(?i:(?:le|la)\s+" + _FONCTION + r"(?:[ \t]+(?:g[ée]n[ée]rale?|adjointe?|r[ée]gionale?|d[ée]l[ée]gu[ée]e?))*)[ \t]+)"
    r"(?!(?i:g[ée]n[ée]rale?|adjointe?|r[ée]gionale?|d[ée]l[ée]gu[ée]e?|de|du|d['’]|des)(?![\w]))" + _INITIALE + r"*" + _MOT + _SUITE)


def masquer_noms(texte):
    """HF-108 : remplace « civilité + nom » par « [nom masqué] » ; valeur absente ou non textuelle inchangée. Idempotent."""
    if not isinstance(texte, str):
        return texte
    return _FONCTION_NOM.sub(lambda m: m.group(1) + NOM_MASQUE, CIVILITE_NOM.sub(NOM_MASQUE, texte))


def masquer_textes(df: pd.DataFrame) -> pd.DataFrame:
    """Copie de `df` avec HF-108 appliquée aux colonnes de texte libre présentes (`TEXTES_LIBRES`), sur toutes les lignes."""
    out = df.copy()
    for c in (c for c in TEXTES_LIBRES if c in out.columns):
        neuf = out[c].map(masquer_noms, na_action="ignore")
        if len(out):
            out[c] = neuf.astype(out[c].dtype)
    return out


def type_from_nature(nj) -> object:
    """Type de bénéficiaire d'après la catégorie juridique INSEE."""
    if nj is None or pd.isna(nj) or not str(nj):
        return pd.NA
    n = str(nj)
    if n[0] == "1":
        return "personne_physique"
    if n[0] == "9":
        return "association"
    if n[0] in "47":     # 7xxx : droit public administratif ; 4xxx : droit public soumis au droit commercial (office public de l'habitat…)
        return "collectivite" if n[:2] in ("72", "73") else "public"
    if n[0] in "56":
        return "entreprise"
    return "autre"


def apply(aides: pd.DataFrame, entreprises: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Renvoie (aides enrichies et masquées, entreprises publiables).

    Masquage fail-safe : une aide garde son SIREN seulement si ce SIREN est dans `entreprises` avec
    `personne_physique` explicitement False et si la source ne l'a pas marquée personne_physique. Tout le reste
    (Sirene dit oui, non encore interrogé, introuvable, nature juridique inconnue, SIREN absent) est masqué.
    Type de bénéficiaire (HF-96) : celui de la catégorie juridique Sirene remplace le type déclaré pour les formes de droit public et les
    associations (4xxx, 7xxx, 9xxx) ; il complète le type déclaré absent pour toutes les autres formes.
    Sur une ligne masquée, `objectif` (texte libre) et toute colonne dont le nom contient « nom » sont vidés ;
    `dispositif_source` est CONSERVÉ (nom de programme, de régime ou d'attribuant), sans lui la plupart des aides
    n'auraient plus de dispositif.
    HF-108 : sur TOUTES les lignes, « civilité + nom » dans les textes libres est remplacé par « [nom masqué] ».
    """
    out = masquer_textes(aides)
    ent = entreprises.drop_duplicates("siren").set_index("siren")
    sir = out["siren"].astype("string")

    def fill(col: str, values: pd.Series) -> None:
        if col not in out.columns:
            out[col] = pd.Series(pd.NA, index=out.index, dtype="string")
        cur = out[col].astype("string")
        out[col] = cur.where(cur.notna(), values.astype("string"))

    for col in ("naf", "categorie", "region_code"):
        fill(col, sir.map(ent[col]))
    nj = sir.map(ent["nature_juridique"]).astype("string")
    t_nj = nj.map(type_from_nature).astype("string")
    fill("beneficiaire_type", t_nj)
    # HF-96 : la catégorie juridique Sirene fait foi pour une forme sans ambiguïté (droit public 4xxx/7xxx, association 9xxx) : un type
    # déclaré par la source (par exemple « entreprise » pour un établissement public) est corrigé ; les autres formes gardent le type déclaré.
    ferme = nj.str[:1].isin(["4", "7", "9"]).fillna(False).astype(bool) & t_nj.notna()
    out.loc[ferme, "beneficiaire_type"] = t_nj[ferme]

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
    # `dispositif_source` est conservé : nom de programme, de régime ou d'attribuant, jamais une personne.
    blank = [c for c in out.columns if c == "objectif" or "nom" in c.lower()]
    for c in blank:
        out.loc[masked, c] = pd.NA
    keep = entreprises["personne_physique"].eq(False).fillna(False).astype(bool) \
        & ~entreprises["siren"].isin(masked_sirens)
    return out, entreprises[keep].reset_index(drop=True)


def sirens_non_publiables(stage_dir, entreprises: pd.DataFrame) -> dict[str, int]:
    """Contrôle avant publication (dépôt public) : pour chaque Parquet du dossier préparé ayant une colonne `siren`, nombre de
    SIREN réels (9 chiffres) qui ne sont pas explicitement vérifiés « pas une personne physique » dans `entreprises`
    (table locale complète : cache Sirene + stock). Un résultat non vide doit bloquer la publication."""
    from pathlib import Path
    import pyarrow.parquet as pq
    ok = set(entreprises.loc[entreprises["personne_physique"].eq(False).fillna(False).astype(bool), "siren"].astype(str))
    out = {}
    for p in sorted(Path(stage_dir).rglob("*.parquet")):
        if "siren" not in pq.read_schema(p).names:
            continue
        s = pd.read_parquet(p, columns=["siren"])["siren"].dropna().astype(str)
        s = s[s.str.fullmatch(r"\d{9}")]
        n = int((~s.isin(ok)).sum())
        if n:
            out[str(p.relative_to(stage_dir))] = n
    return out
