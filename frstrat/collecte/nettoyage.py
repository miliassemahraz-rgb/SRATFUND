"""Nettoyage des aides d'une source avant insertion dans la plateforme de collecte (HF-94, règles APPROUVÉES le 24/12/2026).

`appliquer(df, source, today)` reçoit les aides d'UNE source telles que le collecteur les lit, et renvoie
`(aides propres, quarantaine, bilan)`. Rien n'est supprimé en silence : toute ligne écartée figure dans la quarantaine avec son
motif, toute ligne nettée ou corrigée est comptée au bilan. La quarantaine ne contient ni nom, ni SIREN : aide_id (empreinte),
source, motif, année, montant.

Règles (config/fr/nettoyage.yaml) :
1. identifiants : SIREN texte à 9 chiffres (zéros de tête restaurés si la colonne a été lue en nombre), clé de Luhn ; `NR`, `CHORUS`,
   vide ou invalide -> NA (SIREN non vérifié) ;
2. années : année déduite de la date si absente ; année > année de la collecte ou < `annee_min` -> quarantaine ;
3. montants : nul -> quarantaine ; négatif -> nettée contre l'octroi correspondant (même source, bénéficiaire, dispositif, objet),
   sinon gardée comme ajustement négatif signalé ; extrême ou rond au million -> signalé (`drapeau_montant`) ;
4. `nature_montant` et `seuil_publication_eur` fixés par source (et par ligne quand la source le dit) ;
5. doublons de la même source : exacts supprimés (tous les champs descriptifs identiques, même clé brute et un objet distinctif), probables
   signalés (même clé sans objet distinctif, ou références de décision différentes) mais gardés.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from functools import lru_cache

import numpy as np
import pandas as pd
import yaml

from frstrat.config import CONFIG
from frstrat.schema import AIDES_COLUMNS

NATURES = ("attribue", "vote", "verse", "contribution_ue", "equivalent_subvention", "avance_remboursable", "cout_total", "inconnu")
MOTIFS = ("montant nul", "année hors plage", "net nul après annulation")
COLONNES_QUARANTAINE = ["version", "source", "aide_id", "motif", "annee", "montant_eur"]
_NON_ID = {"", "nr", "chorus", "inconnu", "non communiqué", "non communique", "n/a", "na", "nan", "none", "null", "-", "?"}


@lru_cache
def _charger() -> dict:
    with open(CONFIG / "nettoyage.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def charger(chemin=None) -> dict:
    if chemin is None:
        return _charger()
    with open(chemin, encoding="utf-8") as f:
        return yaml.safe_load(f)


# --- identifiants ---------------------------------------------------------------------------------------------------

def luhn_ok(s: str) -> bool:
    if not re.fullmatch(r"\d+", s or ""):
        return False
    tot = 0
    for i, ch in enumerate(reversed(s)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        tot += d
    return tot % 10 == 0


def siren_depuis(valeur) -> tuple[str | None, str | None]:
    """(SIREN à 9 chiffres ou None, motif). Accepte un SIREN (zéros de tête restaurés), un SIRET (14 chiffres, ou 13 si le zéro de
    tête a été perdu) ; `NR`, `CHORUS`, vide, lettres ou clé de Luhn fausse -> None avec le motif."""
    if valeur is None or (not isinstance(valeur, str) and pd.isna(valeur)):
        return None, "vide"
    if isinstance(valeur, (int, np.integer)):
        s = str(int(valeur))
    elif isinstance(valeur, (float, np.floating)):
        s = str(int(valeur))
    else:
        s = re.sub(r"[\s\u00a0]", "", str(valeur))
        s = re.sub(r"[,.]0+$", "", s)
    if s.lower() in _NON_ID:
        return None, "non renseigné" if s.lower() in ("", "nan", "none") else "valeur non identifiant"
    if not re.fullmatch(r"\d+", s):
        return None, "non numérique"
    if len(s) < 9:
        s = s.zfill(9)                      # SIREN lu en nombre
    elif 10 <= len(s) < 14:
        s = s.zfill(14)                     # SIRET lu en nombre
    if len(s) == 14:
        s = s[:9]
    if len(s) != 9:
        return None, "longueur invalide"
    if not luhn_ok(s):
        return None, "clé de Luhn fausse"
    return s, None


# --- montants et dates en texte -------------------------------------------------------------------------------------

def parse_montant_texte(v) -> float:
    """Montant en euros depuis un texte : espaces (dont insécables), virgule ou point décimal, `€`, unités `k€`, `M€`, `Md€`."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return float("nan")
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    s = unicodedata.normalize("NFKC", str(v)).lower().strip()
    mult = 1.0
    for motif, m_ in ((r"milliards?|md\s*€?|md\s*eur", 1e9), (r"millions?|m\s*€|m\s*eur|meur", 1e6), (r"milliers?|k\s*€|k\s*eur|keur", 1e3)):
        if re.search(motif, s):
            mult = m_
            s = re.sub(motif, "", s)
            break
    s = re.sub(r"[€\s\u00a0a-z]", "", s)
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+", s):        # 1.234.567,89
        s = s.replace(".", "")
    s = s.replace(",", ".")
    if s.count(".") > 1:
        s = s.replace(".", "")
    try:
        return float(s) * mult
    except ValueError:
        return float("nan")


def parse_date_texte(v) -> pd.Timestamp:
    """Date depuis AAAA-MM-JJ, AAAA/MM/JJ, JJ/MM/AAAA, AAAA-MM (premier du mois) ou AAAA ; NaT sinon."""
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return pd.NaT
    s = str(v).strip()
    if m := re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[T ].*)?", s):
        a, mo, j = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})(?:[T ].*)?", s):
        j, mo, a = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{4})[-/](\d{1,2})", s):
        a, mo = map(int, m.groups()); j = 1
    elif re.fullmatch(r"\d{4}", s):
        a, mo, j = int(s), 1, 1
    else:
        return pd.NaT
    try:
        return pd.Timestamp(year=a, month=mo, day=j)
    except ValueError:
        return pd.NaT


# --- aides ---------------------------------------------------------------------------------------------------------

def _norm(s) -> str:
    if s is None or (not isinstance(s, str) and pd.isna(s)):
        return ""
    t = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t.lower())).strip()


def _nature(df: pd.DataFrame, source: str, cfg: dict) -> pd.Series:
    n = cfg["nature_montant"]
    base = n["par_source"].get(source, n["defaut"])
    out = pd.Series(base, index=df.index, dtype="object")
    pl = n["par_ligne"]
    mt = df["montant_type"].astype("string").str.lower() if "montant_type" in df else pd.Series(pd.NA, index=df.index, dtype="string")
    for k, v in pl["montant_type"].items():
        out[mt == k] = v
    mots = [m.lower() for m in pl["instrument_avance_remboursable"]]
    if "instrument" in df:
        ins = df["instrument"].astype("string").str.lower().fillna("")
        out[ins.map(lambda t: any(m in t for m in mots))] = "avance_remboursable"
    if "nature_montant" in df:                       # nature déjà fixée par le collecteur (ligne par ligne) : elle l'emporte
        dej = df["nature_montant"].astype("string")
        out[dej.notna()] = dej[dej.notna()]
    return out.astype("string")


def _netter(d: pd.DataFrame) -> tuple[pd.DataFrame, list[int], list[int], int]:
    """Nette les montants négatifs contre les octrois de la même source, du même bénéficiaire, dispositif et objet.
    Renvoie (d modifié, index des négatifs absorbés, index des octrois tombés à zéro, nombre d'octrois diminués)."""
    absorbes: list[int] = []
    annules: list[int] = []
    corriges = set()
    neg = d[(d["montant_eur"] < 0) & d["siren"].notna()]
    if not len(neg):
        return d, absorbes, annules, 0
    cle = [d["siren"].astype(str), d["dispositif_source"].map(_norm), d["dispositif_libelle"].map(_norm), d["objectif"].map(_norm)]
    d = d.assign(_cle=pd.Series(list(zip(*cle)), index=d.index))
    for k, gneg in d.loc[neg.index].groupby("_cle"):
        cands = d[(d["_cle"] == k) & (d["montant_eur"] > 0)]
        for i, r in gneg.sort_values("date_octroi", kind="stable").iterrows():
            reste = -float(r["montant_eur"])
            ordre = sorted(cands.index, key=lambda j: (abs(int(d.at[j, "annee"]) - int(r["annee"])) if pd.notna(r["annee"]) and pd.notna(d.at[j, "annee"]) else 99,
                                                      d.at[j, "date_octroi"] if pd.notna(d.at[j, "date_octroi"]) else pd.Timestamp.max))
            for j in ordre:
                if reste <= 0:
                    break
                dispo = float(d.at[j, "montant_eur"])
                if dispo <= 0:
                    continue
                pris = min(dispo, reste)
                d.at[j, "montant_eur"] = dispo - pris
                reste -= pris
                corriges.add(j)
                if d.at[j, "montant_eur"] <= 1e-9:
                    annules.append(j)
            if reste <= 1e-9:
                absorbes.append(i)
            else:
                d.at[i, "montant_eur"] = -reste
    return d.drop(columns="_cle"), absorbes, annules, len(corriges - set(annules))


def _ajout(flag: pd.Series, mask: pd.Series, nom: str) -> pd.Series:
    cur = flag.fillna("")
    mask = mask & ~cur.str.contains(nom, regex=False)
    new = cur.where(~mask, cur.where(cur == "", cur + ";") + nom)
    return new.replace("", pd.NA)


def appliquer(df: pd.DataFrame, source: str, today: date, cfg: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    cfg = cfg or _charger()
    d = df.copy().reset_index(drop=True)
    for col, dt in AIDES_COLUMNS.items():              # colonnes facultatives absentes : NA du bon type
        if col not in d.columns:
            d[col] = pd.Series(float("nan") if dt == "float64" else pd.NaT if dt.startswith("datetime") else pd.NA, index=d.index,
                               dtype="object" if dt == "float64" else dt)
    d["annee"] = pd.to_numeric(d["annee"], errors="coerce").astype("Int64")
    d["date_octroi"] = pd.to_datetime(d["date_octroi"], errors="coerce")
    ecartees_source = int(df.attrs.get("dropped", 0))
    n_lues = len(d) + ecartees_source
    montant_avant = float(pd.to_numeric(d["montant_eur"], errors="coerce").sum())
    for col, dt in (("drapeau_montant", "string"), ("drapeau_doublon", "string")):
        if col not in d:
            d[col] = pd.Series(pd.NA, index=d.index, dtype=dt)
    d["montant_eur"] = pd.to_numeric(d["montant_eur"], errors="coerce").astype("float64")
    quar: list[pd.DataFrame] = []
    bilan = {"lignes_lues": n_lues, "ecartees_source": ecartees_source, "corrigees": 0, "nettees": 0, "quarantaine": 0,
             "quarantaine_par_motif": {}, "doublons_retires": 0, "doublons_probables": 0, "identifiants_invalides": 0,
             "drapeaux": {}, "montant_avant_eur": montant_avant, "ajustements_negatifs": 0}
    corrigees = pd.Series(False, index=d.index)

    def mettre_en_quarantaine(mask: pd.Series, motif: str) -> None:
        nonlocal d, corrigees
        if mask.any():
            q = d[mask]
            quar.append(pd.DataFrame({"source": source, "aide_id": q["aide_id"].astype(str), "motif": motif,
                                      "annee": q["annee"], "montant_eur": q["montant_eur"]}))
            bilan["quarantaine_par_motif"][motif] = bilan["quarantaine_par_motif"].get(motif, 0) + int(mask.sum())
            keep = ~mask
            d, corrigees = d[keep].reset_index(drop=True), corrigees[keep].reset_index(drop=True)

    # 1. identifiants
    if "siren" in d.columns:
        res = d["siren"].map(siren_depuis)
        nouveau = res.map(lambda r: r[0]).astype("string")
        est_masque = (d["siren"].astype("string") == "masque").fillna(False).astype(bool)
        avait = d["siren"].astype("string").notna() & ~est_masque
        change = avait & (nouveau.isna() | (nouveau != d["siren"].astype("string")))
        bilan["identifiants_invalides"] = int((avait & nouveau.isna()).sum())
        corrigees |= change
        d["siren"] = nouveau.mask(est_masque, "masque")
    # 2. dates et années
    if "date_octroi" in d.columns and "annee" in d.columns:
        sans = d["annee"].isna() & d["date_octroi"].notna()
        d.loc[sans, "annee"] = d.loc[sans, "date_octroi"].dt.year.astype("Int64")
        corrigees |= sans
    a = pd.to_numeric(d["annee"], errors="coerce")
    mettre_en_quarantaine(a.isna() | (a > today.year) | (a < cfg["annee_min"]), "année hors plage")
    # 3. montants
    mettre_en_quarantaine(d["montant_eur"] == 0, "montant nul")
    if (d["montant_eur"] < 0).any():
        avant = d["montant_eur"].copy()
        d, absorbes, annules, _ = _netter(d)
        bilan["nettees"] = len(absorbes)
        if annules:
            q = d.loc[annules]
            quar.append(pd.DataFrame({"source": source, "aide_id": q["aide_id"].astype(str), "motif": "net nul après annulation",
                                      "annee": q["annee"], "montant_eur": avant.loc[annules].values}))
            bilan["quarantaine_par_motif"]["net nul après annulation"] = len(annules)
        retirer = d.index.isin(absorbes) | d.index.isin(annules)
        modif = d["montant_eur"].ne(avant)
        corrigees = corrigees | (modif & ~retirer)
        d["drapeau_montant"] = _ajout(d["drapeau_montant"], modif & ~retirer & (d["montant_eur"] > 0), "net_apres_annulation")
        d, corrigees = d[~retirer].reset_index(drop=True), corrigees[~retirer].reset_index(drop=True)
        reste = d["montant_eur"] < 0
        d["drapeau_montant"] = _ajout(d["drapeau_montant"], reste, "ajustement_negatif")
        bilan["ajustements_negatifs"] = int(reste.sum())
    seuil_ext = cfg["montants"]["extreme_eur"].get(source, cfg["montants"]["extreme_eur_defaut"])
    d["drapeau_montant"] = _ajout(d["drapeau_montant"], d["montant_eur"] > seuil_ext, "extreme")
    rond = (d["montant_eur"] >= cfg["montants"]["rond_million_min_eur"]) & (np.mod(d["montant_eur"], 1e6) == 0)
    d["drapeau_montant"] = _ajout(d["drapeau_montant"], rond, "rond_million")
    if len(d) >= cfg["montants"]["unite_min_lignes"] and 0 < d["montant_eur"].median() < cfg["montants"]["unite_mediane_min_eur"]:
        bilan["unite_suspecte"] = float(d["montant_eur"].median())
    # 4. nature et seuil
    d["nature_montant"] = _nature(d, source, cfg)
    seuil = cfg["seuil_publication_eur"].get(source)
    d["seuil_publication_eur"] = float(seuil) if seuil is not None else np.nan
    # 5. doublons de la même source
    dc = cfg["doublons"]
    champs = [c for c in dc["champs_exacts"] if c in d.columns]
    obj = d["objectif"].map(_norm) if "objectif" in d.columns else pd.Series("", index=d.index)
    # copie exacte : tous les champs descriptifs identiques ET même clé brute dans la source (la référence de décision, le SIRET,
    # la date, le montant et l'objet du fichier sont strictement identiques). Même clé brute : identifiant suffixé « -2 » (contenu
    # identique) ou marque `cle_repetee` posée à la lecture (HF-112), effacée ici. La ligne gardée est celle sans marque.
    marque = d["drapeau_doublon"].astype("string").eq("cle_repetee").fillna(False).astype(bool)
    d["drapeau_doublon"] = d["drapeau_doublon"].mask(marque)
    rang = d["aide_id"].astype("string").str.contains(r"-\d+$", regex=True).fillna(False).astype(bool) | marque
    deja = d.loc[rang.sort_values(kind="stable").index].duplicated(subset=champs, keep="first").reindex(d.index)
    exact = d["siren"].notna() & (obj != "") & rang & deja
    # republication (HF-100) : même ligne, à l'identique sur tous les champs descriptifs, publiée dans PLUSIEURS ressources
    # du même jeu (ex. millésimes successifs d'un compte administratif). Bénéficiaire identifié (SIREN vérifié, jamais
    # « masque ») et objet renseigné exigés ; on garde la première ressource. Des lignes identiques dans une même ressource
    # (plusieurs versements de même montant et même objet) ne sont PAS concernées.
    republie = pd.Series(False, index=d.index)
    if dc.get("republications", True) and "source_url" in d.columns and len(d):
        ident = d["siren"].notna() & (d["siren"].astype("string") != "masque") & (obj != "")
        sous = d[ident]
        if len(sous):
            n_url = sous.groupby(champs, dropna=False)["source_url"].transform("nunique")
            rep = sous[n_url > 1]
            republie.loc[rep.index[rep.duplicated(subset=champs, keep="first")]] = True
    republie &= ~exact
    bilan["republications_retirees"] = int(republie.sum())
    bilan["republications_retirees_eur"] = float(d.loc[republie, "montant_eur"].sum())
    exact = exact | republie
    bilan["doublons_retires"] = int(exact.sum())
    bilan["doublons_retires_eur"] = float(d.loc[exact, "montant_eur"].sum())
    corrigees = corrigees[~exact].reset_index(drop=True)
    d = d[~exact].reset_index(drop=True)
    cle = [c for c in dc["cle_probable"] if c in d.columns]
    prob = d.duplicated(subset=cle, keep=False) & d["siren"].notna() if len(d) else pd.Series(False, index=d.index)
    d["drapeau_doublon"] = d["drapeau_doublon"].where(~prob, "doublon_probable")
    bilan["doublons_probables"] = int(prob.sum())
    # bilan
    bilan["corrigees"] = int(corrigees.sum())
    bilan["lignes_apres"] = int(len(d))
    bilan["montant_apres_eur"] = float(d["montant_eur"].sum())
    for f in d["drapeau_montant"].dropna().str.split(";").explode().value_counts().items():
        bilan["drapeaux"][f[0]] = int(f[1])
    bilan["quarantaine"] = int(sum(bilan["quarantaine_par_motif"].values()))
    ex = set(cfg["natures_exclues_series"])
    hors = d["nature_montant"].isin(ex)
    bilan["hors_series"] = {"lignes": int(hors.sum()), "montant_eur": float(d.loc[hors, "montant_eur"].sum())}
    bilan["natures"] = {k: int(v) for k, v in d["nature_montant"].value_counts().items()}
    q = pd.concat(quar, ignore_index=True) if quar else pd.DataFrame(columns=[c for c in COLONNES_QUARANTAINE if c != "version"])
    d.attrs["dropped"] = ecartees_source
    return d, q, bilan


def garder_releve_recent(df: pd.DataFrame, releve: str, cles: list[str] | None = None) -> pd.DataFrame:
    """Jeux publiés en relevés CUMULATIFS (chaque relevé répète les précédents) : une ligne présente dans plusieurs relevés n'est gardée
    que dans le plus récent ; une ligne présente seulement dans un relevé ancien est gardée telle quelle."""
    cles = cles or [c for c in df.columns if c not in (releve, "aide_id", "source_url", "source_sha256")]
    d = df.sort_values(releve, kind="stable")
    return d.drop_duplicates(subset=cles, keep="last").sort_index().reset_index(drop=True)
