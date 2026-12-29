"""Préparation des fichiers Sirene publiables et contrôle bloquant avant publication sur la branche de données (dépôt public).

    python -m frstrat.collecte.garde_publication STAGE [--cache data/fr/cache/sirene] [--stock data/fr/cache/sirene_stock]

1. écrit dans STAGE le cache Sirene et l'extrait du stock réduits aux SIREN vérifiés « pas une personne physique » par la table
   locale complète (API + stock, le stock faisant foi) ;
2. contrôle tous les Parquet de STAGE : un SIREN réel non vérifié fait échouer la commande (code 1) et rien ne doit être publié.
Aucun SIREN n'est imprimé : seulement des fichiers et des nombres."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

import pandas as pd

from frstrat.collecte import echecs_noms, identification, masque
from frstrat.collecte.sources import sirene, sirene_stock
from frstrat.schema import ENTREPRISES_COLUMNS


TAILLE_MAX = 95_000_000      # octets : GitHub refuse un fichier de plus de 100 Mo ; au-delà, la publication échouerait au push
_CACHE_NOM = re.compile(r"[0-9a-f]{24}\.json")          # fichier du cache nom -> SIREN, copié hors de son dossier


def _cache_des_noms(rel: Path) -> bool:
    """Fichier du cache d'identification (HF-107, HF-111), même copié hors de `noms_ue`."""
    return (identification.DOSSIER in str(rel) or bool(_CACHE_NOM.fullmatch(rel.name))
            or rel.name.startswith(echecs_noms.FICHIER_CLE) or rel.name.startswith(Path(echecs_noms.FICHIER).stem))


def entreprises_locales(cache_dir: Path, stock_dir: Path) -> pd.DataFrame:
    """Table `entreprises` complète, locale (jamais publiée telle quelle) : cache de l'API complété par l'extrait du stock."""
    rows = []
    for p in sorted(Path(cache_dir).glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if d.get("row"):
            rows.append(d["row"])
    api = pd.DataFrame(rows, columns=list(ENTREPRISES_COLUMNS))
    api["personne_physique"] = api["personne_physique"].astype("boolean")
    ext_p = Path(stock_dir) / "extrait.parquet"
    ext = pd.read_parquet(ext_p) if ext_p.is_file() else None
    return sirene_stock.fusionner(api, ext)


def preparer(stage: Path, cache_dir: Path, stock_dir: Path) -> dict:
    stage = Path(stage)
    ent = entreprises_locales(cache_dir, stock_dir)
    ok = set(ent.loc[ent["personne_physique"].eq(False).fillna(False).astype(bool), "siren"].astype(str))
    tmp = stage / "cache_sirene.parquet"
    sirene.cache_to_parquet(cache_dir, tmp, publiable=True)
    c = pd.read_parquet(tmp)
    c = c[c["siren"].astype(str).isin(ok)].reset_index(drop=True)
    c.to_parquet(tmp, index=False)
    bilan = {"cache_publie": int(len(c))}
    ext_p = Path(stock_dir) / "extrait.parquet"
    if ext_p.is_file():
        (stage / "sirene_stock").mkdir(parents=True, exist_ok=True)
        e = sirene_stock.extrait_publiable(pd.read_parquet(ext_p))
        e = e[e["siren"].astype(str).isin(ok)].reset_index(drop=True)
        e.to_parquet(stage / "sirene_stock" / "extrait.parquet", index=False)
        if (Path(stock_dir) / "meta.json").is_file():
            shutil.copy2(Path(stock_dir) / "meta.json", stage / "sirene_stock" / "meta.json")
        bilan["extrait_publie"] = int(len(e))
    bilan["non_publiables"] = masque.sirens_non_publiables(stage, ent)
    bilan["trop_gros"] = {str(p.relative_to(stage)): round(p.stat().st_size / 1e6, 1) for p in sorted(stage.rglob("*"))
                          if p.is_file() and p.stat().st_size > TAILLE_MAX}
    # HF-107, HF-111 : le cache d'identification (noms, clé, empreintes) reste local, jamais dans le dossier publié
    bilan["noms_caches"] = [str(p.relative_to(stage)) for p in sorted(stage.rglob("*"))
                            if _cache_des_noms(p.relative_to(stage))]
    return bilan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.collecte.garde_publication")
    ap.add_argument("stage")
    ap.add_argument("--cache", default="data/fr/cache/sirene")
    ap.add_argument("--stock", default="data/fr/cache/sirene_stock")
    a = ap.parse_args(argv)
    b = preparer(Path(a.stage), Path(a.cache), Path(a.stock))
    print(f"{b['cache_publie']} SIREN publiables dans le cache ; {b.get('extrait_publie', 0)} dans l'extrait du stock.")
    for f, mo in b["trop_gros"].items():
        print(f"BLOQUÉ : {f} pèse {mo} Mo (GitHub refuse plus de 100 Mo) : découper la table avant publication.", file=sys.stderr)
    for f, n in b["non_publiables"].items():
        print(f"BLOQUÉ : {f} contient {n} SIREN non vérifié(s) « pas une personne physique ».", file=sys.stderr)
    for f in b["noms_caches"]:
        print(f"BLOQUÉ : {f} : le cache des noms de bénéficiaires ne se publie jamais.", file=sys.stderr)
    if b["non_publiables"] or b["trop_gros"] or b["noms_caches"]:
        return 1
    print("Contrôle avant publication : aucun SIREN non vérifié.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
