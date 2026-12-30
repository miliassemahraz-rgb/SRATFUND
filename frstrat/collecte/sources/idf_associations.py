"""Subventions de la Région Île-de-France aux associations (data.iledefrance.fr, Licence Ouverte 2.0), montants VERSÉS.

Trois jeux se suivent (un export CSV chacun, une requête par jeu et par semaine, décision « téléchargement ciblé ») :
- 2016-2017 : `subventions-versees-aux-associations-par-la-region-ile-de-france` (colonne `ndeg_siren`, `montant_de_la_subvention` ;
  les prêts, garanties et avantages en nature ne sont PAS lus : ce ne sont pas des subventions) ;
- 2019-2023 : `subventions-versees-chaque-annee-par-la-region-aux-associations` (jeu figé, AUCUN identifiant de bénéficiaire :
  SIREN absent, la ligne reste dans les montants mais pas dans les bénéficiaires ; `mtsubv`) ;
- 2024 et suivantes : `subventions-versees-par-la-region-ile-de-france-aux-associations` (SCDL : `idbeneficiaire`, `montant`,
  `anneeexercice`, `dispositifaide`, `referencedecision`).
L'année 2018 n'est dans aucun des trois jeux (trou de la source, signalé). Les noms des bénéficiaires ne sont jamais lus.
`nature_montant` = verse ; `beneficiaire_type` = association (périmètre des jeux). Pas de date d'octroi (les dates de convention ne
correspondent pas à l'exercice de versement).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import settings

from . import _common as c
from . import _export as x

NAME = "idf_associations"
REGION = "11"
DISPOSITIF = "Région Île-de-France - subventions aux associations"


def cle_de_ligne(parts: pd.DataFrame) -> pd.Series:
    """Clé métier d'une ligne dans son jeu, sans rang (HF-112) : le départage se fait après la concaténation des trois jeux."""
    return c.stable_ids(NAME, parts).str.replace(r"-\d+$", "", regex=True)


def identifiants(out: pd.DataFrame) -> pd.Series:
    """HF-112 sur les trois jeux réunis (`out["aide_id"]` = `cle_de_ligne`). Clé répétée au contenu identique : empreintes
    d'avant HF-112 (clé, puis clé numérotée), donc identifiants inchangés et sans suffixe, comme avant : `nettoyage` ne voit
    pas de « copie exacte » dans cette source. Contenu différent : départage par le contenu."""
    cle, texte = out["aide_id"], c.contenu(out)
    ids = c.stable_ids(NAME, out[["aide_id"]], texte)
    rang = ids.str.extract(r"-(\d+)$")[0]
    m = (texte.groupby(cle).transform("nunique") == 1) & rang.notna()
    ids[m] = c.stable_ids(NAME, pd.DataFrame({"k": cle[m] + "-" + rang[m]})).to_numpy()
    return ids


def _base(d: pd.DataFrame, annee, montant, siren, ident: pd.DataFrame, libelle, source_url: str, sha256: str) -> pd.DataFrame:
    out = pd.DataFrame({
        "aide_id": cle_de_ligne(ident.assign(_a=annee)), "source": NAME, "dispositif_source": DISPOSITIF,
        "dispositif_libelle": libelle, "annee": pd.to_numeric(annee, errors="coerce").astype("Int64"),
        "montant_eur": montant.map(c.parse_montant), "montant_type": "subvention", "instrument": "subvention",
        "siren": siren.map(c.siren_from), "region_code": REGION, "beneficiaire_type": "association",
        "source_url": source_url, "source_sha256": sha256})
    out.attrs["sans_annee"] = int(out["annee"].isna().sum())
    return out[out["annee"].notna()]


def parse_2016_2017(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "annee", "ndeg_siren", "montant_de_la_subvention")
    return _base(d, d["annee"], d["montant_de_la_subvention"], d["ndeg_siren"], d[["ndeg_siren", "montant_de_la_subvention"]],
                 pd.Series(pd.NA, index=d.index, dtype="string"), source_url, sha256)


def parse_2019_2023(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "annee", "mtsubv")
    return _base(d, d["annee"], d["mtsubv"], pd.Series(pd.NA, index=d.index, dtype="object"),
                 d[[col for col in ("codnatjurbenefca", "mtsubv", "libprestanat", "codarticle") if col in d.columns]],
                 pd.Series(pd.NA, index=d.index, dtype="string"), source_url, sha256)


def parse_2024(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    d = x.lire_csv(raw)
    x.exiger(d, NAME, "anneeexercice", "idbeneficiaire", "montant")
    out = _base(d, d["anneeexercice"], d["montant"], d["idbeneficiaire"],
                d[[col for col in ("referencedecision", "iddossier", "idbeneficiaire", "montant", "datesperiodeversement") if col in d.columns]],
                x.colonne(d, "dispositifaide").astype("string"), source_url, sha256)
    out["objectif"] = x.colonne(d, "objet")[out.index].values
    return out


PARSEURS = {"2016_2017": parse_2016_2017, "2019_2023": parse_2019_2023, "2024": parse_2024}


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    frames, dropped = [], 0
    for j in settings()["collecte"]["sources"][NAME]["jeux"]:
        try:
            f = c.download(run, f"{NAME}_{j['id']}", j["url"], raw_dir, f"idf_associations_{j['id']}.csv")
            part = PARSEURS[j["id"]](f.content, j["url"], f.sha256)
        except Exception as e:
            run.warn(f"{NAME} {j['id']} : jeu non lu ({type(e).__name__}: {e}).")
            continue
        sans = part.attrs.get("sans_annee", 0)
        part, n = c.keep_valid_amounts(part)
        dropped += n + sans
        frames.append(part)
    if not frames:
        raise RuntimeError("idf_associations : aucun jeu lu")
    out = pd.concat(frames, ignore_index=True)
    out["aide_id"] = identifiants(out)                               # identifiants uniques entre les trois jeux
    out = c.finish(out, dropped)
    run.warn(f"{NAME} : aucune donnée pour 2018 (trou des jeux publiés).")
    c.report_dropped(run, NAME, out)
    return out
