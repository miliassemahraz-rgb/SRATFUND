"""Sirene en masse : fichier StockUniteLegale (Parquet, INSEE, Licence Ouverte 2.0) publié sur static.data.gouv.fr (HF-94).

Le fichier (environ 720 Mo, mis à jour le 1er de chaque mois) est téléchargé UNE fois par mois en une seule requête
(1 requête/s/hôte, User-Agent du projet), lu colonne par colonne (seules les 8 colonnes utiles, lecture Parquet par groupes de lignes),
réduit aux seuls SIREN présents dans les aides, puis SUPPRIMÉ : seul l'extrait (quelques Mo) est conservé hors git dans
`data/fr/cache/sirene_stock/` et publié avec le cache Sirene sur la branche de données. Aucune dénomination ni prénom n'est lu.

Règle de masquage (inchangée dans `masque.py`, alimentée ici) : un SIREN devient vérifié (`personne_physique = False`) quand l'unité
est une personne morale à diffusion complète ; une catégorie juridique 1xxx (entrepreneur individuel) ou une diffusion partielle
(`statutDiffusionUniteLegale` = P) donne `personne_physique = True`, donc masqué.

La région du siège n'est PAS lue ici : elle exigerait StockEtablissement (2,2 Go) ; elle reste fournie par l'API Recherche
d'entreprises (`sirene.py`), qui continue de résoudre les SIREN par ordre de priorité.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import pandas as pd

from eustrat.http import SourceError, _throttle, fetch_json, session
from eustrat.runlog import Run
from frstrat.config import settings
from frstrat.schema import ENTREPRISES_COLUMNS

NAME = "sirene_stock"
MANQUANTS_TOLERES = 500       # SIREN demandés absents de l'extrait au-delà de ceux absents du stock lui-même : stock refait
AGE_MAX_JOURS = 35            # un extrait plus ancien est refait (le fichier source est mensuel)
COLONNES = ["siren", "statutDiffusionUniteLegale", "trancheEffectifsUniteLegale", "categorieEntreprise", "etatAdministratifUniteLegale",
            "categorieJuridiqueUniteLegale", "activitePrincipaleUniteLegale", "nomenclatureActivitePrincipaleUniteLegale"]
RENOMMAGE = {"statutDiffusionUniteLegale": "statut_diffusion", "trancheEffectifsUniteLegale": "tranche_effectif",
             "categorieEntreprise": "categorie", "etatAdministratifUniteLegale": "etat_administratif",
             "categorieJuridiqueUniteLegale": "nature_juridique", "activitePrincipaleUniteLegale": "naf",
             "nomenclatureActivitePrincipaleUniteLegale": "nomenclature"}
_SECTIONS = [(1, 3, "A"), (5, 9, "B"), (10, 33, "C"), (35, 35, "D"), (36, 39, "E"), (41, 43, "F"), (45, 47, "G"), (49, 53, "H"),
             (55, 56, "I"), (58, 63, "J"), (64, 66, "K"), (68, 68, "L"), (69, 75, "M"), (77, 82, "N"), (84, 84, "O"), (85, 85, "P"),
             (86, 88, "Q"), (90, 93, "R"), (94, 96, "S"), (97, 98, "T"), (99, 99, "U")]


def section_naf(naf) -> str | None:
    """Section NAF rév. 2 (A à U) d'un code `DD.DDX` ; None si le code n'est pas de cette forme."""
    if naf is None or (not isinstance(naf, str) and pd.isna(naf)) or not re.fullmatch(r"\d{2}\.\d{2}[A-Z]", str(naf)):
        return None
    div = int(str(naf)[:2])
    return next((s for a, b, s in _SECTIONS if a <= div <= b), None)


def url_stock() -> str:
    """Adresse du fichier Parquet, lue dans les métadonnées data.gouv.fr du jeu (la date change à chaque mise à jour)."""
    cfg = settings()["collecte"]["sources"][NAME]
    js = fetch_json(cfg["url"])
    for r in js.get("resources", []):
        if r.get("id") == cfg["resource_id"] and r.get("url"):
            return r["url"]
    raise SourceError(f"{cfg['url']} : ressource {cfg['resource_id']} introuvable")


def telecharger(url: str, dest: Path) -> int:
    """Une seule requête GET en flux vers `dest` (fichier temporaire). Retourne le nombre d'octets."""
    from urllib.parse import urlparse
    dest.parent.mkdir(parents=True, exist_ok=True)
    _throttle(urlparse(url).netloc)
    n = 0
    with session().get(url, stream=True, timeout=settings()["http"]["timeout_seconds"]) as r:
        if r.status_code != 200:
            raise SourceError(f"{url} -> HTTP {r.status_code}")
        with open(dest, "wb") as f:
            for bloc in r.iter_content(1 << 20):
                f.write(bloc)
                n += len(bloc)
    return n


def lire_stock(path: Path, sirens: set[str]) -> pd.DataFrame:
    """Lignes du Parquet pour les SIREN demandés, 8 colonnes utiles seulement, lues groupe de lignes par groupe de lignes."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    pf = pq.ParquetFile(path)
    cols = [c for c in COLONNES if c in pf.schema_arrow.names]
    valeurs = pa.array(sorted(sirens), type=pa.string())
    morceaux = []
    for i in range(pf.num_row_groups):
        t = pf.read_row_group(i, columns=cols)
        t = t.filter(pc.is_in(t["siren"].cast(pa.string()), value_set=valeurs))
        if t.num_rows:
            morceaux.append(t.to_pandas())
    d = pd.concat(morceaux, ignore_index=True) if morceaux else pd.DataFrame(columns=cols)
    d = d.rename(columns=RENOMMAGE)
    for c in RENOMMAGE.values():
        if c not in d.columns:
            d[c] = None
    return d[["siren", *RENOMMAGE.values()]].astype("string").drop_duplicates("siren").reset_index(drop=True)


def _personne_physique(d: pd.DataFrame) -> pd.Series:
    nj = d["nature_juridique"].astype("string")
    partielle = d["statut_diffusion"].astype("string").eq("P").fillna(False).astype(bool)
    pp = nj.str.startswith("1").fillna(False).astype(bool) | partielle
    inconnue = nj.isna() & ~partielle
    return pp.astype("boolean").mask(inconnue, pd.NA)



def personnes_physiques(extrait: pd.DataFrame | None) -> set[str]:
    """SIREN que le stock désigne comme personnes physiques (ou diffusion partielle)."""
    if extrait is None or not len(extrait):
        return set()
    return set(extrait.loc[_personne_physique(extrait).eq(True).fillna(False).astype(bool), "siren"].astype(str))


def extrait_publiable(extrait: pd.DataFrame) -> pd.DataFrame:
    """Extrait publiable sur la branche de données (dépôt public) : seulement les SIREN dont le stock dit explicitement qu'ils ne
    sont pas des personnes physiques (catégorie juridique connue, hors 1xxx, diffusion complète)."""
    if extrait is None or not len(extrait):
        return extrait
    return extrait[_personne_physique(extrait).eq(False).fillna(False).astype(bool)].reset_index(drop=True)

def vers_entreprises(extrait: pd.DataFrame) -> pd.DataFrame:
    """Extrait du stock -> lignes au schéma `entreprises` (région et date de création non lues : NA)."""
    d = extrait.copy()
    naf = d["naf"].where(d["nomenclature"].astype("string").isin(["NAFRev2", "NAFRev2.0"]) | d["nomenclature"].isna())
    naf = naf.where(naf.astype("string").str.fullmatch(r"\d{2}\.\d{2}[A-Z]").fillna(False))
    out = pd.DataFrame({"siren": d["siren"], "naf": naf, "section_naf": naf.map(section_naf), "tranche_effectif": d["tranche_effectif"],
                        "categorie": d["categorie"], "region_code": pd.NA, "date_creation": pd.NaT,
                        "nature_juridique": d["nature_juridique"], "personne_physique": _personne_physique(d)})
    return out


def fusionner(ent_api: pd.DataFrame, extrait: pd.DataFrame | None) -> pd.DataFrame:
    """Table `entreprises` : lignes de l'API, complétées ou corrigées par le stock (activité, nature juridique, catégorie, effectif,
    personne physique : le stock fait foi quand il connaît le SIREN) ; région et date de création restent celles de l'API."""
    if extrait is None or not len(extrait):
        return ent_api
    s = vers_entreprises(extrait).set_index("siren")
    a = ent_api.drop_duplicates("siren").set_index("siren")
    idx = a.index.union(s.index)
    out = a.reindex(idx)
    for c in ("naf", "section_naf", "tranche_effectif", "categorie", "nature_juridique"):
        out[c] = out[c].astype("string")
        sc = s[c].astype("string").reindex(idx)
        out[c] = sc.where(sc.notna(), out[c])
    pp = s["personne_physique"].reindex(idx).astype("boolean")
    out["personne_physique"] = pp.where(pp.notna(), out["personne_physique"].astype("boolean"))
    out["region_code"] = out["region_code"].astype("string")
    out["date_creation"] = pd.to_datetime(out["date_creation"], errors="coerce")
    return out.reset_index()[list(ENTREPRISES_COLUMNS)]


def update(run: Run, sirens: set[str], stock_dir: Path, today: date,
           telecharger_fn: Callable[[str, Path], int] | None = None, url_fn: Callable[[], str] | None = None) -> tuple[pd.DataFrame, dict]:
    """Extrait du stock pour `sirens` (rafraîchi si plus ancien que `AGE_MAX_JOURS`). Un échec (hôte indisponible, fichier illisible)
    n'arrête jamais la collecte : l'extrait précédent est rendu tel quel, avec le motif dans les métadonnées."""
    stock_dir = Path(stock_dir)
    stock_dir.mkdir(parents=True, exist_ok=True)
    pq_, meta_p = stock_dir / "extrait.parquet", stock_dir / "meta.json"
    meta: dict = {}
    if meta_p.is_file():
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
    ancien = pd.read_parquet(pq_) if pq_.is_file() else pd.DataFrame(columns=["siren", *RENOMMAGE.values()])
    recent = bool(meta.get("telecharge_le")) and date.fromisoformat(meta["telecharge_le"]) > today - timedelta(days=AGE_MAX_JOURS)
    # L'extrait publié ne contient que les SIREN publiables : dans une session neuve, les personnes physiques y manquent. Si
    # beaucoup plus de SIREN manquent qu'au téléchargement, le stock est refait (une requête, fichier statique).
    manquants = len(set(map(str, sirens)) - set(ancien["siren"].astype(str))) if len(ancien) else len(sirens)
    couvert = manquants <= int(meta.get("absents", 0)) + MANQUANTS_TOLERES
    if recent and len(ancien) and couvert:
        run.count("sirene_stock_lignes", len(ancien))
        return ancien, {**meta, "statut": "ok", "rafraichi": False}
    tmp = stock_dir / "stock.parquet.tmp"
    try:
        url = (url_fn or url_stock)()
        n = (telecharger_fn or telecharger)(url, tmp)
        ext = lire_stock(tmp, sirens)
        ext.to_parquet(pq_, index=False)
        meta = {"url": url, "telecharge_le": today.isoformat(), "octets": n, "lignes": int(len(ext)), "sirens_demandes": len(sirens),
                "absents": len(set(map(str, sirens)) - set(ext["siren"].astype(str)))}
        meta_p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        run.count("sirene_stock_lignes", len(ext))
        return ext, {**meta, "statut": "ok", "rafraichi": True}
    except Exception as e:      # hôte indisponible, fichier illisible : on garde l'extrait précédent, sans arrêter la collecte
        run.warn(f"Sirene en masse : échec ({type(e).__name__}: {e}) ; extrait précédent conservé ({len(ancien)} lignes).")
        return ancien, {**meta, "statut": "echec", "erreur": f"{type(e).__name__}: {e}", "rafraichi": False}
    finally:
        tmp.unlink(missing_ok=True)       # le fichier de 720 Mo ne reste jamais sur le disque
