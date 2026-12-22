"""Interface de lecture : seule entrée de la plateforme fr-strat vers les données collectées."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

import pandas as pd

from frstrat.config import DATA

BASE = DATA / "collecte"
_VERSION = re.compile(r"^\d{4}-S\d{2}$")
TABLES = ("aides", "entreprises", "contexte", "contexte_long", "budget", "aap", "budget_etat", "quarantaine")


def _base(base) -> Path:
    return Path(base) if base is not None else BASE


def versions(base: Path | None = None) -> list[str]:
    b = _base(base)
    return sorted(p.name for p in b.iterdir() if p.is_dir() and _VERSION.match(p.name)) if b.is_dir() else []


def _resolve(version: str | None, base: Path) -> str:
    if version is not None:
        if not (base / version).is_dir():
            raise FileNotFoundError(f"Version « {version} » introuvable dans {base} (disponibles : {versions(base)}).")
        return version
    latest = base / "LATEST"
    if not latest.is_file():
        raise FileNotFoundError(f"Aucune collecte publiée dans {base} : lancer `python -m frstrat.collecte`.")
    return latest.read_text(encoding="utf-8").strip()


def load(table: str, version: str | None = None, base: Path | None = None) -> pd.DataFrame:
    """Table publiée (`aides`, `entreprises`, `contexte`, `budget`, `aap`, `budget_etat`) de la version donnée (dernière par défaut)."""
    if table not in TABLES:
        raise ValueError(f"Table inconnue « {table} » (attendu : {', '.join(TABLES)}).")
    b = _base(base)
    p = b / _resolve(version, b) / f"{table}.parquet"
    if not p.is_file():
        raise FileNotFoundError(f"Table « {table} » absente de la version {p.parent.name}.")
    return pd.read_parquet(p)


def load_aides_series(version: str | None = None, base: Path | None = None) -> pd.DataFrame:
    """Aides qui entrent dans les séries de prévision : la table `aides` SANS les lignes dont la nature de montant est exclue des
    séries (avance remboursable, coût total d'opération ; `natures_exclues_series` de `config/fr/nettoyage.yaml`, HF-94). Ces lignes
    restent dans `aides` et sont comptées à part au bilan de nettoyage : on n'additionne jamais une avance ou un coût total avec des
    subventions. Une version publiée avant le nettoyage (sans `nature_montant`) est rendue telle quelle."""
    from frstrat.collecte import nettoyage
    a = load("aides", version, base)
    if "nature_montant" not in a.columns:
        return a
    exclues = set(nettoyage.charger()["natures_exclues_series"])
    return a[~a["nature_montant"].astype("string").isin(exclues).fillna(False).astype(bool)].reset_index(drop=True)


def manifest(version: str | None = None, base: Path | None = None) -> dict:
    b = _base(base)
    p = b / _resolve(version, b) / "manifest.json"
    return json.loads(p.read_text(encoding="utf-8"))


BRANCHE = "donnees-fr"


def sync(base: Path | None = None, repo: Path | None = None, cache_dir: Path | None = None) -> Path:
    """`git fetch origin donnees-fr` puis extraction de `collecte/` dans `base` et du cache Sirene dans `cache_dir`."""
    from frstrat.collecte.sources import sirene   # import tardif : lecture reste léger pour la plateforme
    b = _base(base)
    repo = Path(repo) if repo is not None else Path(__file__).resolve().parents[2]
    cache_dir = Path(cache_dir) if cache_dir is not None else b.parent / "cache" / "sirene"
    subprocess.run(["git", "-C", str(repo), "fetch", "-q", "origin", f"+{BRANCHE}:refs/remotes/origin/{BRANCHE}"],
                   check=True)
    with tempfile.TemporaryDirectory() as tmp:
        arch = Path(tmp) / "a.tar"
        with open(arch, "wb") as f:
            subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", f"origin/{BRANCHE}"], check=True,
                           stdout=f)
        out = Path(tmp) / "x"
        with tarfile.open(arch) as t:
            t.extractall(out, filter="data")
        src = out / "collecte"
        if not src.is_dir():
            raise FileNotFoundError(f"La branche {BRANCHE} ne contient pas de dossier collecte/.")
        b.mkdir(parents=True, exist_ok=True)
        for item in src.iterdir():
            dest = b / item.name
            if dest.is_dir():
                shutil.rmtree(dest)
            elif dest.exists():
                dest.unlink()
            shutil.move(str(item), dest)
        sirene.parquet_to_cache(out / "cache_sirene.parquet", cache_dir)
        stock = out / "sirene_stock"                       # extrait mensuel du fichier Sirene en masse (HF-94)
        if stock.is_dir():
            dest = cache_dir.parent / "sirene_stock"
            dest.mkdir(parents=True, exist_ok=True)
            for f in stock.iterdir():
                shutil.copy2(f, dest / f.name)
    return b
