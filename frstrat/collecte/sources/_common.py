"""Utilitaires communs aux collecteurs d'aides (sans réseau)."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pandas as pd

from eustrat.http import fetch
from eustrat.runlog import Run
from frstrat.collecte import nettoyage
from frstrat.schema import AIDES_COLUMNS, validate

_SIREN = re.compile(r"^\d{9}$")


def siren_from(value) -> str | None:
    """SIREN (9 chiffres) depuis un SIREN ou un SIRET (14 chiffres) ; sinon None. Un identifiant lu en nombre dont le zéro de tête
    a été perdu (8 ou 13 chiffres) est restauré SEULEMENT si la clé de Luhn du SIREN est alors correcte (HF-94) ; la vérification
    complète (Luhn, valeurs `NR` et `CHORUS`) est refaite par `nettoyage`."""
    if value is None or pd.isna(value):
        return None
    s = re.sub(r"\s", "", str(value))
    if s.endswith(".0"):
        s = s[:-2]
    if re.fullmatch(r"\d{8}|\d{13}", s):
        t = ("0" + s)[:9]
        return t if nettoyage.luhn_ok(t) else None
    if re.fullmatch(r"\d{14}", s):
        s = s[:9]
    return s if _SIREN.match(s) else None


# HF-112 : colonnes métier qui départagent les lignes de même clé. Jamais une métadonnée de collecte (source_url, source_sha256),
# une colonne calculée après la lecture (nature_montant, drapeaux, siren_statut, doublons, dispositif_id) ni un rang.
CONTENU = ("dispositif_source", "dispositif_libelle", "annee", "date_octroi", "date_debut", "date_fin", "montant_eur",
           "montant_type", "instrument", "siren", "naf", "region_code", "categorie", "beneficiaire_type", "objectif")
CLE_REPETEE = "cle_repetee"       # marque provisoire (colonne `drapeau_doublon`), lue puis effacée par `nettoyage` (HF-112)
_NEUF_CHIFFRES = re.compile(r"(?<!\d)\d{9}(?!\d)")


def _normaliser(col: str, v: pd.Series) -> pd.Series:
    """Texte canonique d'une colonne (identique que la valeur vienne d'une lecture brute ou d'un Parquet) ; absent : vide."""
    t = AIDES_COLUMNS[col]
    if t.startswith("datetime"):
        x = pd.to_datetime(v, errors="coerce")
        f = x.map(lambda d: d.isoformat(), na_action="ignore")
    elif t in ("float64", "Int64"):
        x = pd.to_numeric(v, errors="coerce")
        f = x.astype("float64").map(lambda n: f"{n:.2f}", na_action="ignore")
    else:
        f = v.astype("object").map(lambda s: " ".join(unicodedata.normalize("NFC", str(s)).split()), na_action="ignore")
    return f.astype("object").where(f.notna(), "")


def contenu(df: pd.DataFrame, colonnes: tuple[str, ...] = CONTENU) -> pd.Series:
    """Contenu métier normalisé de chaque ligne, sous forme d'une chaîne (colonne absente = valeur absente)."""
    vide = pd.Series("", index=df.index, dtype="object")
    parts = [_normaliser(k, df[k]) if k in df.columns else vide for k in colonnes]
    return pd.Series(["\x1f".join(map(str, ligne)) for ligne in zip(*parts)], index=df.index, dtype="object")


def _h(texte: str) -> str:
    return hashlib.sha1(texte.encode("utf-8")).hexdigest()[:14]


def _h_departage(cle: str, texte: str) -> str:
    """Empreinte d'une ligne ex aequo ; recalculée tant qu'elle contient une suite de neuf chiffres exactement (le format d'un SIREN)."""
    h, n = _h(cle + "\x1f" + texte), 0
    while _NEUF_CHIFFRES.search(h):
        n += 1
        h = _h(f"{cle}\x1f{texte}\x1f{n}")
    return h


def _cles(parts: pd.DataFrame) -> pd.Series:
    key = parts.fillna("").astype(str).agg("|".join, axis=1) if len(parts) else pd.Series(dtype="object")
    return key.map(_h).astype("object")


def stable_ids(source: str, parts: pd.DataFrame, lignes: pd.Series | None = None) -> pd.Series:
    """`<source>:<empreinte>` de la clé métier `parts` (HF-112). `lignes` = `contenu(...)` des mêmes lignes.

    Clé unique, ou lignes de même clé au contenu identique : empreinte de la clé (inchangée), les copies suivantes
    suffixées `-2`, `-3`. Lignes de même clé au contenu différent : empreinte de la clé ET du contenu, copies identiques
    suffixées de même. Le résultat ne dépend jamais de l'ordre du fichier source."""
    h = _cles(parts)
    if lignes is not None and len(h):
        texte = pd.Series(lignes.to_numpy(), index=h.index, dtype="object")
        multiple = texte.groupby(h).transform("nunique") > 1
        if multiple.any():
            h = h.copy()
            h[multiple] = [_h_departage(k, t) for k, t in zip(h[multiple], texte[multiple])]
    rank = h.groupby(h).cumcount()
    return source + ":" + h + rank.map(lambda r: "" if r == 0 else f"-{r + 1}")


def rang_par_contenu(cles: pd.Series, lignes: pd.Series) -> pd.Series:
    """Indice d'occurrence (0, 1...) de chaque ligne parmi celles de même clé, dans l'ordre de leur CONTENU (jamais du fichier)."""
    ordre = pd.DataFrame({"k": cles.to_numpy(), "c": lignes.map(_h).to_numpy()}, index=cles.index).sort_values(["k", "c"], kind="stable")
    return ordre.groupby("k", sort=False).cumcount().reindex(cles.index)


def identifier_lignes(df: pd.DataFrame, source: str, parts: pd.DataFrame) -> pd.DataFrame:
    """Pose `aide_id` (voir `stable_ids`) et marque `cle_repetee` les lignes dont la clé brute est déjà portée par une autre
    (nettoyage : « copie exacte » exige la même clé brute)."""
    texte = contenu(df)
    df["aide_id"] = stable_ids(source, parts, texte).to_numpy()
    repete = rang_par_contenu(pd.Series(_cles(parts).to_numpy(), index=df.index), texte) > 0
    if repete.any():
        df["drapeau_doublon"] = pd.Series(pd.NA, index=df.index, dtype="string").mask(repete, CLE_REPETEE)
    return df


def finish(df: pd.DataFrame, dropped: int = 0) -> pd.DataFrame:
    """Valide au schéma `aides` ; `attrs['dropped']` = lignes écartées (montant absent ou négatif)."""
    df = df.copy()
    neg = pd.to_numeric(df["montant_eur"], errors="coerce") < 0         # montant négatif : traité par `nettoyage` (netté ou signalé)
    if neg.any():
        df["drapeau_montant"] = pd.Series(df.get("drapeau_montant"), index=df.index, dtype="string").mask(neg, "ajustement_negatif")
    out = validate(df, AIDES_COLUMNS, "aides").reset_index(drop=True)
    out.attrs["dropped"] = dropped
    return out


def keep_valid_amounts(df: pd.DataFrame, strictly_positive: bool = False) -> tuple[pd.DataFrame, int]:
    """Écarte seulement les montants ABSENTS ou infinis (comptés dans `dropped`). Les montants nuls et négatifs sont conservés ici :
    `nettoyage.appliquer` met les nuls en quarantaine et nette les négatifs contre l'octroi correspondant (HF-94).
    `strictly_positive` n'est plus utilisé (conservé pour les appelants existants)."""
    m = pd.to_numeric(df["montant_eur"], errors="coerce")
    ok = m.notna() & (m.abs() != float("inf"))
    return df[ok].copy(), int((~ok).sum())


def raw_columns(content: bytes) -> list[str]:
    """Colonnes de l'en-tête brut d'un CSV (ou des CSV d'un zip), lues AVANT tout traitement : sert à détecter
    un changement de format de la source (`schema.validate` écarte sans bruit les colonnes inconnues)."""
    import io
    import zipfile

    def head(b: bytes) -> list[str]:
        line = b.decode("utf-8-sig", errors="replace").split("\n", 1)[0].strip("\r")
        sep = ";" if line.count(";") > line.count(",") else ","
        return [x.strip().strip('"') for x in line.split(sep)]
    if content[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(content))
        except zipfile.BadZipFile:
            return []
        return sorted(f"{n}:{col}" for n in z.namelist() if n.lower().endswith(".csv")
                      for col in head(z.read(n)[:65536]))
    return head(content[:65536])


def download(run: Run, name: str, url: str, raw_dir: Path, filename: str, **kw):
    """Télécharge via eustrat.http.fetch (1 requête/s/hôte), note l'entrée dans le journal."""
    f = fetch(url, save_to=Path(raw_dir) / filename, **kw)
    run.input(name, url=url, sha256=f.sha256, fetched_at=f.fetched_at, bytes=len(f.content),
              colonnes=raw_columns(f.content))
    return f


def report_dropped(run: Run, name: str, df: pd.DataFrame) -> None:
    n = df.attrs.get("dropped", 0)
    run.count(f"{name}.lignes", len(df))
    if n:
        run.warn(f"{name} : {n} ligne(s) écartée(s) à la lecture (montant absent ou illisible).")


# --- lecture de fichiers SCDL (partagée par scdl_subventions et subv_regions) ---

def norm_col(nom) -> str:
    """Nom de colonne sans accents, majuscules, ponctuation ni astérisque : « Montant total de la subvention* »."""
    t = unicodedata.normalize("NFKD", str(nom)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t.lower())


def norm_col_espaces(texte: str) -> str:
    """Minuscules sans accents, espaces conservés (recherche de mots dans un titre)."""
    t = unicodedata.normalize("NFKD", str(texte)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t)


def decode_bytes(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):          # UTF-16 avec marque d'ordre des octets (export Excel)
        return raw.decode("utf-16")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def parse_montant(v) -> float:
    if pd.isna(v):
        return float("nan")
    s = re.sub(r"[\s €]", "", str(v)).replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


def parse_dates(s: pd.Series) -> pd.Series:
    """Dates ISO, jj/mm/aaaa ou horodatage Unix en secondes (certains producteurs exportent ainsi `dateConvention`)."""
    s = s.astype("object")
    epoch = s.astype(str).str.fullmatch(r"\d{9,10}")
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    out[epoch] = _dt(pd.to_numeric(s[epoch]), unit="s")
    reste = ~epoch & s.notna()
    out[reste] = _dt(s[reste], format="ISO8601").fillna(_dt(s[reste], dayfirst=True, format="mixed"))
    return out


def _dt(s: pd.Series, **kw) -> pd.Series:
    """`to_datetime` tolérant, en nanosecondes : une date aberrante (année 225 ou 5019) devient NaT."""
    try:
        r = pd.to_datetime(s, errors="coerce", **kw)
    except (OverflowError, ValueError):                    # hors bornes : élément par élément
        def un(v):
            try:
                return pd.to_datetime(v, errors="coerce", **kw)
            except (OverflowError, ValueError):
                return pd.NaT
        r = pd.to_datetime(s.map(un), errors="coerce")
    if getattr(r.dt, "tz", None) is not None:            # décalage horaire : jour de Paris, sans fuseau
        r = r.dt.tz_convert("Europe/Paris").dt.tz_localize(None)
    r = r.where(r.dt.year.between(1900, 2200))
    return r.astype("datetime64[ns]")
