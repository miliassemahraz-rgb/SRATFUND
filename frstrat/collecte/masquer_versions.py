"""Applique HF-108 (civilité + nom masqués dans les textes libres) à des dossiers de version déjà écrits, sans réseau.

    python -m frstrat.collecte.masquer_versions data/fr/collecte/2026-S52 data/fr/collecte/2026-S53

Seuls les Parquet dont au moins une valeur change sont réécrits (mêmes schéma et compression) ; les autres restent identiques
octet pour octet. Une deuxième exécution ne change rien. Affiche des nombres seulement, jamais un texte."""
from __future__ import annotations

import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from frstrat.collecte import masque
from frstrat.collecte.run import PARQUET


def traiter(dossier: Path) -> dict[tuple[str, str], tuple[int, int]]:
    """{(fichier relatif, colonne): (lignes modifiées, remplacements)} ; réécrit les fichiers concernés."""
    bilan = {}
    for p in sorted(Path(dossier).rglob("*.parquet")):
        cols = [c for c in masque.TEXTES_LIBRES if c in pq.read_schema(p).names]
        if not cols:
            continue
        t = pq.read_table(p)
        change = False
        for c in cols:
            i = t.schema.get_field_index(c)
            avant = t.column(i).to_pylist()
            apres = [masque.masquer_noms(v) for v in avant]
            diff = [(a, b) for a, b in zip(avant, apres) if a != b]
            if diff:
                n = sum(b.count(masque.NOM_MASQUE) - a.count(masque.NOM_MASQUE) for a, b in diff)
                bilan[(str(p.relative_to(dossier)), c)] = (len(diff), n)
                t = t.set_column(i, t.schema.field(i), pa.array(apres, type=t.schema.field(i).type))
                change = True
        if change:
            pq.write_table(t, p, **PARQUET)
    return bilan


def restants(dossier: Path) -> int:
    """Contrôle : nombre de valeurs où le motif « civilité + nom » est encore présent."""
    n = 0
    for p in sorted(Path(dossier).rglob("*.parquet")):
        for c in (c for c in masque.TEXTES_LIBRES if c in pq.read_schema(p).names):
            n += sum(isinstance(v, str) and bool(masque.CIVILITE_NOM.search(v)) for v in pq.read_table(p, columns=[c]).column(0).to_pylist())
    return n


def main(argv: list[str] | None = None) -> int:
    dossiers = [Path(d) for d in (sys.argv[1:] if argv is None else argv)]
    if not dossiers or not all(d.is_dir() for d in dossiers):
        print("usage : python -m frstrat.collecte.masquer_versions DOSSIER_DE_VERSION [...]", file=sys.stderr)
        return 2
    reste = 0
    for d in dossiers:
        for (f, c), (lignes, n) in traiter(d).items():
            print(f"{d.name} {f} [{c}] : {lignes} ligne(s), {n} remplacement(s)")
        r = restants(d)
        reste += r
        print(f"{d.name} : {r} valeur(s) avec « civilité + nom » après masquage")
    return 1 if reste else 0


if __name__ == "__main__":
    sys.exit(main())
