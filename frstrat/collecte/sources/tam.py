"""TAM (State Aid Transparency Public Search) : lit un export déposé à la main dans `data/fr/depot/tam/`.

Aucune collecte réseau (décision J0 : pas d'export automatisable trouvé, pas de navigateur automatisé) ; la source
est désactivée (`enabled: false`) tant qu'aucun export n'est fourni. Dossier vide ou absent : DataFrame vide et
avertissement, pas d'erreur.

Le format d'export n'a pas été observé (J0 : aucun export obtenu) : les colonnes sont reconnues par noms
alternatifs (anglais ou français, insensibles à la casse et aux accents) tirés des champs du formulaire relevés en
J0. À CONFIRMER sur un vrai export ; le fixture de test est synthétique. Une colonne de montant ou de date
introuvable lève `SchemaError` (jamais de ligne mal lue).
Règles de correspondance (décisions C2) :
- `montant_eur` = montant nominal, à défaut « élément d'aide » (équivalent-subvention) ; `annee` = année de la
  date d'octroi ; `aide_id` = `tam:<empreinte>` toujours (référence, identifiant, date, montant, mesure ;
  rang pour les lignes identiques, calculé après concaténation des fichiers du dépôt).
- `siren` = 9 premiers chiffres de l'identifiant national (SIREN/SIRET) s'il est numérique ; NA sinon.
- `montant_type` d'après l'instrument (subvention/grant -> `subvention`, prêt/loan -> `pret`, garantie ->
  `garantie`, avance remboursable -> `avance`, crédit d'impôt/tax -> `credit_impot`, sinon `autre`).
- `dispositif_source` = titre de la mesure ; `objectif` = objectif ; `naf` = secteur NACE ; `categorie` :
  SME/PME -> `PME`, large/grande -> `GE`, sinon NA ; `beneficiaire_type` : NA (Sirene en C3).
"""
from __future__ import annotations

import io
import re
import unicodedata
from pathlib import Path

import pandas as pd

from eustrat.runlog import Run
from frstrat.config import ROOT, settings
from frstrat.schema import SchemaError

from . import _common as c

NAME = "tam"

_ALIASES = {
    "ref": ["reference number", "reference", "numero de reference", "id", "aid id", "award id"],
    "ident": ["national id", "beneficiary national id", "beneficiary id", "identifiant national",
              "identifiant du beneficiaire", "siret", "siren", "identifiant"],
    "nominal": ["nominal amount eur", "nominal amount", "montant nominal", "montant nominal eur", "montant"],
    "element": ["aid element eur", "aid element", "element d aide", "element d aide eur"],
    "date": ["date of granting", "granting date", "date d octroi", "date octroi"],
    "instrument": ["aid instrument", "instrument", "instrument d aide"],
    "objectif": ["objective", "aid objective", "objectif", "objectif de l aide"],
    "naf": ["sector nace", "sector", "nace", "secteur", "secteur nace"],
    "type": ["beneficiary type", "type de beneficiaire", "type"],
    "mesure": ["measure title", "title of the measure", "titre de la mesure", "mesure"],
    "region": ["region", "region code", "code region"],
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _pick(d: pd.DataFrame, key: str):
    cols = {_norm(col): col for col in d.columns}
    for a in _ALIASES[key]:
        if a in cols:
            return d[cols[a]]
    return None


def _num(v) -> float:
    if v is None or pd.isna(v):
        return float("nan")
    s = re.sub(r"[\s €]", "", str(v))
    if "," in s and "." in s:
        s = s.replace(",", "") if s.rfind(".") > s.rfind(",") else s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def _montant_type(v) -> str:
    n = "" if pd.isna(v) else _norm(v)
    for pat, t in (("avance|repayable", "avance"), ("pret|loan", "pret"), ("garantie|guarantee", "garantie"),
                   ("credit d impot|tax", "credit_impot"), ("subvention|grant", "subvention")):
        if re.search(pat, n):
            return t
    return "autre"


def _read(raw: bytes) -> pd.DataFrame:
    if raw[:2] == b"PK":   # xlsx
        return pd.read_excel(io.BytesIO(raw), dtype=str)
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(io.BytesIO(raw), dtype=str, sep=None, engine="python", encoding=enc)
        except UnicodeDecodeError:
            continue
    raise SchemaError("TAM : encodage du fichier illisible.")


def parse(raw: bytes, source_url: str, sha256: str) -> pd.DataFrame:
    return _parse(raw, source_url, sha256)[0]


def _parse(raw: bytes, source_url: str, sha256: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    d = _read(raw)
    nominal, element, date = _pick(d, "nominal"), _pick(d, "element"), _pick(d, "date")
    if (nominal is None and element is None) or date is None:
        raise SchemaError(f"TAM : colonnes de montant ou de date introuvables (colonnes : {list(d.columns)}).")
    na = pd.Series(pd.NA, index=d.index, dtype="string")

    def col(k):
        s = _pick(d, k)
        return s if s is not None else na
    montant = (nominal.map(_num) if nominal is not None else pd.Series(float("nan"), index=d.index))
    if element is not None:
        montant = montant.fillna(element.map(_num))
    dt = pd.to_datetime(date, errors="coerce", dayfirst=True)
    ref = _pick(d, "ref")
    key = pd.DataFrame({"r": ref if ref is not None else na, "i": col("ident"), "d": date,
                        "m": montant.astype(str), "me": col("mesure")})
    typ = col("type").map(lambda v: "" if pd.isna(v) else _norm(v))
    out = pd.DataFrame({
        "aide_id": pd.NA,
        "source": NAME,
        "dispositif_source": col("mesure"),
        "annee": dt.dt.year,
        "date_octroi": dt,
        "montant_eur": montant,
        "montant_type": col("instrument").map(_montant_type),
        "siren": col("ident").map(c.siren_from),
        "naf": col("naf"),
        "region_code": na,
        "categorie": typ.map(lambda t: "PME" if t in ("sme", "pme") else ("GE" if t in ("large", "grande entreprise")
                                                                          else pd.NA)),
        "instrument": col("instrument"),
        "objectif": col("objectif"),
        "source_url": source_url,
        "source_sha256": sha256,
    })
    out = c.identifier_lignes(out, NAME, key)   # toujours une empreinte : le schéma d'id ne change jamais
    out, dropped = c.keep_valid_amounts(out)
    bad_date = out["annee"].isna()
    dropped += int(bad_date.sum())
    kept = out[~bad_date]
    res = c.finish(kept, dropped)
    return res, key.loc[kept.index].reset_index(drop=True)


def collect(run: Run, raw_dir: Path) -> pd.DataFrame:
    depot = ROOT / settings()["collecte"]["sources"][NAME]["depot"]
    files = sorted([*depot.glob("*.csv"), *depot.glob("*.xlsx")]) if depot.is_dir() else []
    if not files:
        run.warn(f"tam : aucun export déposé dans {depot} ; source ignorée (aucune ligne).")
        return c.finish(pd.DataFrame(columns=["aide_id", "source", "annee", "montant_eur", "source_url",
                                              "source_sha256"]))
    import hashlib
    frames, keys = [], []
    for p in files:
        raw = p.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        f, k = _parse(raw, f"file://{p.relative_to(ROOT)}", sha)
        run.input(f"{NAME}:{p.name}", path=str(p), sha256=sha, bytes=len(raw), colonnes=list(_read(raw).columns))
        frames.append(f)
        keys.append(k)
    df = pd.concat(frames, ignore_index=True)
    allkeys = pd.concat(keys, ignore_index=True)
    # Exports cumulatifs : une ligne déjà vue dans un fichier précédent (même clé, même rang dans son fichier)
    # est la même aide ré-exportée ; les lignes identiques d'un MÊME fichier restent distinctes.
    sig = allkeys.fillna("").astype(str).agg("|".join, axis=1)
    fileno = pd.Series([i for i, k in enumerate(keys) for _ in range(len(k))], index=sig.index)
    rank = c.rang_par_contenu(pd.Series(fileno.astype(str) + "\x1e" + sig, index=sig.index), c.contenu(df))
    dup = pd.DataFrame({"s": sig, "r": rank}).duplicated(keep="first")
    n_dup = int(dup.sum())
    df, allkeys = df[~dup.values].reset_index(drop=True), allkeys[~dup.values].reset_index(drop=True)
    if n_dup:
        run.warn(f"tam : {n_dup} ligne(s) identique(s) entre fichiers déposés (exports cumulatifs) ignorée(s).")
    df = c.identifier_lignes(df.drop(columns="drapeau_doublon", errors="ignore"), NAME, allkeys)
    df.attrs["dropped"] = sum(x.attrs.get("dropped", 0) for x in frames)
    c.report_dropped(run, NAME, df)
    return df
