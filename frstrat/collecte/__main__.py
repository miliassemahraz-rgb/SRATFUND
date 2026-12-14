"""`python -m frstrat.collecte [--sources a,b] [--date AAAA-MM-JJ] [--sirene-max N]`."""
from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timezone

from frstrat.collecte import run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.collecte", description="Collecte hebdomadaire fr-strat.")
    ap.add_argument("--sources", help="liste séparée par des virgules (défaut : sources actives)")
    ap.add_argument("--date", help="date de lancement AAAA-MM-JJ (défaut : aujourd'hui, UTC)")
    ap.add_argument("--sirene-max", type=int, help="nombre maximal de nouveaux SIREN interrogés")
    a = ap.parse_args(argv)
    today = date.fromisoformat(a.date) if a.date else datetime.now(timezone.utc).date()
    t0 = time.monotonic()
    m = run.hebdo(today, sources=a.sources.split(",") if a.sources else None, sirene_max=a.sirene_max)
    print(f"version {m['version']} : {m['statut']} en {time.monotonic() - t0:.0f} s")
    for k, v in m["sources"].items():
        print(f"  {k:13s} {v['statut']:8s} {v.get('lignes')} lignes {v.get('duree_s', '')} s {v.get('erreur', '')}")
    for al in m["alertes"]:
        print("  ALERTE :", al)
    return 0


if __name__ == "__main__":
    sys.exit(main())
