"""Commande `eustrat-relay` : diagnostic et appel ponctuel.

  eustrat-relay check                  vérifie l'installation et la connexion de Claude Code, puis fait un appel test
  eustrat-relay ask --model M --schema schema.json [--system system.txt] [--effort low] < prompt.txt
"""
from __future__ import annotations

import argparse
import json
import sys

from .client import ClaudeCodeRelay, RelayError


def _check(args) -> int:
    r = ClaudeCodeRelay()
    try:
        print(f"Claude Code : {r.version()} ({r.claude_bin})")
    except FileNotFoundError:
        print("Claude Code introuvable : l'installer (https://code.claude.com) ou définir EUSTRAT_CLAUDE_BIN.")
        return 1
    st = r.status()
    print(f"connecté : {st.get('loggedIn')}  méthode : {st.get('authMethod')}  fournisseur : {st.get('apiProvider')}")
    if not st.get("loggedIn"):
        print("Se connecter avec : claude auth login   (ou CLAUDE_CODE_OAUTH_TOKEN issu de `claude setup-token`)")
        return 1
    try:
        res = r.complete(args.model, "Answer with JSON only.", "Return the number 2.",
                         {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"],
                          "additionalProperties": False}, effort="low")
    except RelayError as e:
        print(f"appel test en échec : {e}")
        return 1
    print(f"appel test : {res.data}  modèle {res.model}  {res.duration_ms} ms  "
          f"(équivalent API {res.equivalent_cost_usd:.5f} USD, non facturé)")
    return 0


def _ask(args) -> int:
    schema = json.load(open(args.schema, encoding="utf-8"))
    system = open(args.system, encoding="utf-8").read() if args.system else "Answer with JSON only."
    res = ClaudeCodeRelay().complete(args.model, system, sys.stdin.read(), schema, effort=args.effort)
    json.dump(res.data, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="eustrat-relay", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="vérifier Claude Code et faire un appel test")
    s.add_argument("--model", default="claude-haiku-5-5")
    s.set_defaults(func=_check)
    s = sub.add_parser("ask", help="un appel à sortie JSON (prompt sur l'entrée standard)")
    s.add_argument("--model", required=True)
    s.add_argument("--schema", required=True)
    s.add_argument("--system")
    s.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    s.set_defaults(func=_ask)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
