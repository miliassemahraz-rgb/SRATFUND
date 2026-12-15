"""Assistant des tableaux de bord : widget (CSS + JS) et base de connaissances, injectés en ligne dans chaque page.

Un seul module partagé par les deux tableaux (Strat-Fr et collecte). Chaque gabarit contient exactement un marqueur par
fichier ; `injecter` les remplace et refuse un gabarit qui n'en a pas exactement un. Aucune ressource externe :
la base YAML est convertie en JSON, ajoutée dans un bloc `application/json` de la page.
"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

DOSSIER = Path(__file__).parent
CSS = DOSSIER / "assistant.css"
JS = DOSSIER / "assistant.js"
BASE = DOSSIER / "connaissances.yaml"
MARQUEUR_CSS = "/*ASSISTANT_CSS*/"
MARQUEUR_JS = "/*ASSISTANT_JS*/"
MARQUEUR_BASE = "/*ASSISTANT_BASE*/null"
MARQUEURS = (MARQUEUR_CSS, MARQUEUR_JS, MARQUEUR_BASE)


def base() -> dict:
    """Base de connaissances : glossaire, guides de section, FAQ (connaissances.yaml)."""
    d = yaml.safe_load(BASE.read_text(encoding="utf-8"))
    return {"glossaire": d["glossaire"], "sections": d["sections"], "faq": d["faq"]}


def _json(d: dict) -> str:
    # `</` ne doit jamais fermer le bloc <script> ; `\/` est un échappement JSON valide.
    return json.dumps(d, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")


def verifier(gabarit: str) -> None:
    """Le gabarit contient exactement un marqueur de chaque sorte, sinon ValueError."""
    for m in MARQUEURS:
        if gabarit.count(m) != 1:
            raise ValueError(f"Le gabarit doit contenir exactement un marqueur {m}.")


def injecter(page: str) -> str:
    """Remplace les trois marqueurs de l'assistant (le gabarit est vérifié avant toute substitution)."""
    verifier(page)
    css = CSS.read_text(encoding="utf-8")
    js = JS.read_text(encoding="utf-8")
    for texte in (css, js):
        if any(m in texte for m in MARQUEURS) or "</script" in texte.lower() or "</style" in texte.lower():
            raise ValueError("Les fichiers de l'assistant ne doivent contenir ni marqueur ni balise de fermeture.")
    return page.replace(MARQUEUR_CSS, css).replace(MARQUEUR_JS, js).replace(MARQUEUR_BASE, _json(base()))
