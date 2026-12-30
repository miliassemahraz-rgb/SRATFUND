"""Annexe jaune « Effort financier de l'État en faveur des associations » (Ministères économiques et financiers, Licence Ouverte 2.0).

Un jeu par projet de loi de finances (PLF), chacun donnant les crédits ATTRIBUÉS (Chorus) de l'exercice N-2 : association x
programme budgétaire x objet, avec SIREN. Exercices 2016 à 2023 (PLF 2018 à PLF 2025), sauf 2022 : le jeu du PLF 2024 ne contient
qu'un agrégat de 111 lignes et aucune pièce jointe détaillée (vérifié le 21/12/2026), l'exercice 2022 est donc absent.

Accès : export CSV du portail Opendatasoft `data.economie.gouv.fr` (jeu entier, UNE requête par jeu et par semaine, décision
« téléchargement ciblé » de SOURCES.md) ou classeur Excel / CSV en pièce jointe des jeux plus anciens ; adresses dans
`config/fr/settings.yaml`. Jamais la colonne `denomination` (nom de l'association, parfois d'une personne) n'est lue.

Règles de correspondance :
- `annee` = exercice ; `dispositif_source` = « Annexe jaune associations » ; `dispositif_libelle` = « Programme NNN » ;
- `siren` : `NR`, `CHORUS` et valeurs vides (retours à la ligne dans la cellule) donnent NA ; `montant` : texte avec espaces insécables
  et virgule décimale converti en euros ; `objectif` = objet de la subvention ; `beneficiaire_type` = association quand la catégorie
  juridique commence par 9 ;
- schéma variable d'une année à l'autre (`programme` / `programme_2016`, `objet_2023` / `objet`) : colonnes retrouvées par préfixe ;
- `nature_montant` = attribue (config/fr/nettoyage.yaml).
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import SchemaError

from . import _common as c
from .. import nettoyage

NAME = "annexe_jaune"
DISPOSITIF = "Annexe jaune associations"


def _trouver(cols: dict[str, str], *prefixes: str) -> str | None:
    for p in prefixes:
        for norm, brut in cols.items():
            if norm.startswith(p):
                return brut
    return None


def lire(raw: bytes, fmt: str) -> pd.DataFrame:
    """Table brute (texte) d'un jeu : CSV (UTF-8 ou Latin-1) ou classeur Excel dont l'en-tête n'est pas la première ligne."""
    if fmt == "xlsx":
        brut = pd.read_excel(io.BytesIO(raw), header=None, dtype=str)
        for i in range(min(15, len(brut))):
            cellules = {c.norm_col(x) for x in brut.iloc[i].dropna()}
            if "siren" in cellules and "montant" in cellules:
                d = brut.iloc[i + 1:].copy()
                d.columns = [str(x) for x in brut.iloc[i]]
                return d.reset_index(drop=True)
        raise SchemaError("Annexe jaune : en-tête (siren, montant) introuvable dans le classeur.")
    return pd.read_csv(io.StringIO(c.decode_bytes(raw)), sep=";", dtype=str)


def parse(raw: bytes, exercice: int, fmt: str, source_url: str, sha256: str) -> pd.DataFrame:
    d = lire(raw, fmt)
    cols = {c.norm_col(x): x for x in d.columns}
    col = {"siren": _trouver(cols, "siren"), "montant": _trouver(cols, "montant"), "programme": _trouver(cols, "programme"),
           "objet": _trouver(cols, "objet"), "convention": _trouver(cols, "convention"), "nic": _trouver(cols, "nic"),
           "cat": _trouver(cols, "categoriejuridique", "nomenclaturejuridique")}
    if not col["siren"] or not col["montant"]:
        raise SchemaError(f"Annexe jaune {exercice} : colonnes siren et montant attendues (reçues : {list(d.columns)}).")
    g = lambda k: d[col[k]] if col[k] else pd.Series(pd.NA, index=d.index, dtype="object")      # noqa: E731
    prog = g("programme").astype("string").str.replace(r"\.0+$", "", regex=True).str.strip()
    cat = g("cat").astype("string").str.strip()
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME, "dispositif_source": DISPOSITIF, "dispositif_libelle": "Programme " + prog.fillna("inconnu"),
        "annee": exercice, "montant_eur": g("montant").map(nettoyage.parse_montant_texte),
        "montant_type": "subvention", "siren": g("siren").map(c.siren_from), "instrument": "subvention",
        "objectif": g("objet").astype("string").str.replace("\u00a0", " ").str.strip(),
        "beneficiaire_type": pd.Series("association", index=d.index, dtype="string").where(cat.str.startswith("9").fillna(False)),
        "source_url": source_url, "source_sha256": sha256})
    out = c.identifier_lignes(out, NAME, pd.DataFrame({"p": prog, "s": g("siren"), "n": g("nic"), "m": g("montant"), "o": g("objet"),
                                                       "c": g("convention"), "e": str(exercice)}))
    out, dropped = c.keep_valid_amounts(out)
    return c.finish(out, dropped)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    cfg = settings()["collecte"]["sources"][NAME]
    frames, dropped = [], 0
    for j in cfg["jeux"]:
        try:
            f = c.download(run, f"{NAME}_{j['exercice']}", j["url"], raw_dir, f"annexe_jaune_{j['exercice']}.{j['format']}")
            df = parse(f.content, int(j["exercice"]), j["format"], j["url"], f.sha256)
        except Exception as e:           # un jeu indisponible n'arrête pas les autres : noté, la source reste partielle
            run.warn(f"{NAME} {j['exercice']} : jeu non lu ({type(e).__name__}: {e}).")
            continue
        dropped += int(df.attrs.get("dropped", 0))
        frames.append(df)
    if not frames:
        raise RuntimeError("annexe_jaune : aucun jeu lu")
    out = c.finish(pd.concat(frames, ignore_index=True), dropped)
    c.report_dropped(run, NAME, out)
    return out
