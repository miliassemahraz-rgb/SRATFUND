"""Point d'entrée : `python -m frstrat <commande>`.

Commandes : `strategie` (chaîne complète panel -> prévisions -> appels à projets -> scénarios -> multicritère ->
feuille de route -> justifications, publiée dans results/fr/<version>/). La collecte a sa propre commande :
`python -m frstrat.collecte`.
"""
from __future__ import annotations

import sys

COMMANDES = {"strategie": "frstrat.run_strategie"}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in COMMANDES:
        print(__doc__.strip())
        if argv and argv[0] not in ("-h", "--help"):
            print(f"\nCommande inconnue : « {argv[0]} » (disponible : {', '.join(COMMANDES)}).", file=sys.stderr)
            return 2
        return 0
    import importlib
    return importlib.import_module(COMMANDES[argv[0]]).main(argv[1:])


if __name__ == "__main__":
    sys.exit(main())
