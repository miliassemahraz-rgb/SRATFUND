"""Reprise HF-112 : recalcule `aide_id` dans des dossiers de version déjà écrits, sans réseau.

    python -m frstrat.collecte.reprise_aide_id --brut data/fr/raw [--brut AUTRE ...] --correspondance DOSSIER \\
        [--journal results/fr/collecte/journal] data/fr/collecte/2026-S52 data/fr/collecte/2026-S53

Les bruts sont retrouvés par leur empreinte (`source_sha256` des tables) puis relus deux fois sur les mêmes lignes : ancien
schéma (clé + rang dans le fichier) et nouveau (`sources._common.stable_ids`). Les fonds européens, dont les listes ne sont pas
conservées, se recalculent à partir de la table seule. Les autres colonnes restent inchangées ; `doublons` suit les nouveaux
identifiants. Une deuxième exécution ne change rien. Le manifeste ne porte aucune empreinte des fichiers écrits : rien à y
mettre à jour. La table de correspondance (identifiants seulement) reste hors de la publication. Affiche des nombres seulement.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from frstrat.collecte.run import PARQUET
from frstrat.collecte.sources import _common as c
from frstrat.config import settings


def ancien(source: str, parts: pd.DataFrame) -> pd.Series:
    """Schéma d'avant HF-112 : empreinte de la clé, lignes de même clé départagées par leur rang dans le fichier."""
    h = c._cles(parts)
    rank = h.groupby(h).cumcount()
    return source + ":" + h + rank.map(lambda r: "" if r == 0 else f"-{r + 1}")


@contextmanager
def _capture(table: dict[str, str], conflits: set[str]):
    """Fait produire les anciens identifiants par les collecteurs et note, ligne à ligne, le nouveau qui leur correspond."""
    from frstrat.collecte.sources import idf_associations
    originaux = (c.identifier_lignes, c.rang_par_contenu, idf_associations.cle_de_ligne)

    def identifier(df, source, parts):
        vieux = ancien(source, parts)
        neuf = c.stable_ids(source, parts, c.contenu(df))
        for a, n in zip(vieux, neuf):
            if table.setdefault(a, n) != n:
                conflits.add(a)
        df["aide_id"] = vieux.to_numpy()
        return df

    c.identifier_lignes = identifier
    c.rang_par_contenu = lambda cles, lignes: cles.groupby(cles).cumcount()          # ancien départage entre ressources
    idf_associations.cle_de_ligne = lambda parts: ancien(idf_associations.NAME, parts)
    try:
        yield
    finally:
        c.identifier_lignes, c.rang_par_contenu, idf_associations.cle_de_ligne = originaux


def indexer(dossiers: list[Path]) -> dict[str, Path]:
    out: dict[str, Path] = {}
    for d in dossiers:
        for p in sorted(Path(d).rglob("*")):
            if p.is_file() and p.suffix.lower() in (".csv", ".xlsx", ".json", ".zip", ".xml"):
                out.setdefault(hashlib.sha256(p.read_bytes()).hexdigest(), p)
    return out


def relire(source: str, stored: pd.DataFrame, bruts: dict[str, Path], decouverte: dict[str, str], table: dict[str, str],
           conflits: set[str]) -> tuple[pd.DataFrame | None, int]:
    """Relit les bruts d'une source (dans l'ordre de la table) ; renvoie (résultat, lignes de la table sans brut)."""
    import importlib
    s = importlib.import_module(f"frstrat.collecte.sources.{source}")
    cfg = settings()["collecte"]["sources"][source]
    frames = []
    ordre = stored.drop_duplicates("source_sha256")[["source_sha256", "source_url", "dispositif_source", "annee"]]
    sans = 0
    for r in ordre.itertuples(index=False):
        p = bruts.get(r.source_sha256)
        if p is None:
            sans += int((stored["source_sha256"] == r.source_sha256).sum())
            continue
        raw, url, sha = p.read_bytes(), str(r.source_url), r.source_sha256
        if source == "annexe_jaune":
            j = next(j for j in cfg["jeux"] if j["url"] == url)
            frames.append(s.parse(raw, int(j["exercice"]), j["format"], url, sha))
        elif source == "fonds_vert":
            frames.append(s.parse(raw, url, sha, annee=int(r.annee)))
        elif source == "idf_associations":
            j = next(j for j in cfg["jeux"] if j["url"] == url)
            part = c.keep_valid_amounts(s.PARSEURS[j["id"]](raw, url, sha))[0]
            frames.append(part)
        elif source == "scdl_subventions":
            frames.append(s.parse(raw, url, sha, p.name.split("_")[0]))
        elif source == "scdl_hors_schema":
            prefixe = p.name.split("_")[0]
            ident, titre = next((i, t) for i, t in decouverte.items() if i.startswith(prefixe))
            jeu = {"id": ident, "nom": str(r.dispositif_source), "titre": titre}
            frames.append(s.parse(raw, url, sha, jeu, int(cfg["annee_min"])))
        elif source == "subv_regions":
            nom, rid = p.stem.rsplit("_", 1)
            jeu = next(j for j in cfg["jeux"] if j["id"] == nom and any(str(x["id"]).startswith(rid) for x in j["ressources"]))
            frames.append(s.parse(raw, url, sha, jeu, int(cfg["annee_min"])))
        else:
            frames.append(s.parse(raw, url, sha))
    if not frames:
        return None, sans
    if source in ("fts_fr", "scdl_hors_schema", "scdl_subventions", "subv_regions"):
        return s.assemble(frames), sans
    if source == "idf_associations":
        out = pd.concat(frames, ignore_index=True)         # `aide_id` = ancienne clé de premier niveau (avec rang)
        vieux = ancien(source, out[["aide_id"]])
        neuf = s.identifiants(out.assign(aide_id=out["aide_id"].str.replace(r"-\d+$", "", regex=True)))
        for x, n in zip(vieux, neuf):
            if table.setdefault(x, n) != n:
                conflits.add(x)
        return out, sans
    return pd.concat(frames, ignore_index=True), sans


def correspondance(dossier: Path, bruts: dict[str, Path], decouverte: dict[str, str]) -> tuple[dict[str, str], dict]:
    """{ancien: nouveau} pour les identifiants de `dossier` qui changent, et un compte par source."""
    from frstrat.collecte.sources import fonds_ue_regions
    table: dict[str, str] = {}
    bilan = {}
    for p in sorted((dossier / "aides").glob("*.parquet")):
        source = p.stem
        d = pd.read_parquet(p)
        if not len(d) or source == "minimis":          # identifiant natif du registre
            continue
        sans, paires, conflits = 0, {}, set()
        if source == fonds_ue_regions.NAME:
            paires = dict(zip(d["aide_id"], fonds_ue_regions.identifiants(d)))
        else:
            with _capture(paires, conflits):
                _, sans = relire(source, d, bruts, decouverte, paires, conflits)
        dans_table = set(d["aide_id"])
        presents = set(dans_table)
        q = dossier / "quarantaine" / f"{source}.parquet"
        if q.is_file():
            presents |= set(pd.read_parquet(q, columns=["aide_id"])["aide_id"])
        change = {a: n for a, n in paires.items() if a != n and a in presents}
        table.update(change)
        n = sum(a in dans_table for a in change)
        bilan[source] = {"lignes": len(d), "changes": n, "changes_quarantaine": len(change) - n, "sans_brut": sans,
                         "conflits": len(conflits)}
        print(f"{dossier.name} {source} : " + ", ".join(f"{k} {v}" for k, v in bilan[source].items()), flush=True)
    return table, bilan


def appliquer(dossier: Path, table: dict[str, str]) -> int:
    """Réécrit les Parquet du dossier dont `aide_id` ou `doublons` change ; renvoie le nombre de fichiers réécrits."""
    n = 0
    for p in sorted(Path(dossier).rglob("*.parquet")):
        cols = [x for x in ("aide_id", "doublons") if x in pq.read_schema(p).names]
        if not cols:
            continue
        t, change = pq.read_table(p), False
        for col in cols:
            i = t.schema.get_field_index(col)
            avant = t.column(i).to_pylist()
            apres = [v if v is None else ";".join(table.get(x, x) for x in v.split(";")) for v in avant]
            if apres != avant:
                t, change = t.set_column(i, t.schema.field(i), pa.array(apres, type=t.schema.field(i).type)), True
        if change:
            pq.write_table(t, p, **PARQUET)
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.collecte.reprise_aide_id")
    ap.add_argument("dossiers", nargs="+", type=Path)
    ap.add_argument("--brut", action="append", required=True, type=Path)
    ap.add_argument("--correspondance", required=True, type=Path)
    ap.add_argument("--journal", type=Path)
    ap.add_argument("--decouverte", type=Path, default=Path("results/fr/collecte/decouverte_scdl_hors_schema.json"))
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    dec = json.loads(a.decouverte.read_text(encoding="utf-8")) if a.decouverte.is_file() else {}
    decouverte = {x["jeu"]: x.get("titre") for x in dec.get("lus", [])}
    bruts = indexer(a.brut)
    a.correspondance.mkdir(parents=True, exist_ok=True)
    conflits = 0
    for d in a.dossiers:
        table, bilan = correspondance(d, bruts, decouverte)
        conflits += sum(b["conflits"] for b in bilan.values())
        if table:                                   # une deuxième exécution ne remplace pas la table déjà écrite
            pd.DataFrame({"ancien": list(table), "nouveau": list(table.values())}).to_csv(
                a.correspondance / f"{d.name}.csv", index=False)
        print(f"{d.name} : {len(table)} identifiant(s) changé(s), {appliquer(d, table)} fichier(s) réécrit(s)")
        j = a.journal / f"{d.name}.json" if a.journal else None
        if table and j and j.is_file():
            res = json.loads(j.read_text(encoding="utf-8"))
            for x in res.get("plus_grosses", []):
                x["aide_id"] = table.get(x["aide_id"], x["aide_id"])
            j.write_text(json.dumps(res, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return 1 if conflits else 0


if __name__ == "__main__":
    sys.exit(main())
