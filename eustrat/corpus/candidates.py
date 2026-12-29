"""Liste des communications de la Commission (2024-2026) candidates au corpus politique, par règle explicite.

Source : point SPARQL officiel de l'Office des publications (CELLAR). Règle : toute communication est incluse
sauf les documents de routine (rapports périodiques, comptes, procédures, budget annuel), exclus avec leur raison. Le commanditaire valide la liste ; elle est ensuite figée (H-09).
"""
from __future__ import annotations

import re

import pandas as pd

from ..http import fetch_json

SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"

QUERY = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT ?celex ?date (SAMPLE(?t) AS ?title) (SAMPLE(?st) AS ?subtitle) WHERE {
 ?w cdm:resource_legal_id_celex ?celex . ?w cdm:work_date_document ?date .
 ?e cdm:expression_belongs_to_work ?w ; cdm:expression_title ?t ;
    cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> .
 OPTIONAL { ?e cdm:expression_subtitle ?st }
 FILTER(STRSTARTS(STR(?celex), "5") && CONTAINS(STR(?celex), "DC") && ?date >= "%s"^^xsd:date && ?date <= "%s"^^xsd:date)
} GROUP BY ?celex ?date ORDER BY ?date"""

# Titre anglais et date d'un CELEX exact (vérification d'un document désigné à la main).
CELEX_QUERY = """PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT ?date ?title WHERE {
 ?w cdm:resource_legal_id_celex ?celex . ?w cdm:work_date_document ?date .
 ?e cdm:expression_belongs_to_work ?w ; cdm:expression_title ?title ;
    cdm:expression_uses_language <http://publications.europa.eu/resource/authority/language/ENG> .
 FILTER(?celex = "%s"^^xsd:string)
}"""

# Documents de routine (rapports périodiques, procédures, budget annuel) : exclus avec raison.
EXCLUDE = [
    (r"scoreboard", "tableau de bord périodique"),
    (r"rule of law report|state of schengen|schengen acquis", "rapport périodique ou procédure"),
    (r"financial year|statement of estimates|draft budget|technical adjustment|forecasts for|"
     r"execution \d{4}|implementation \d{4} and forecasts", "budget annuel ou exécution budgétaire"),
    (r"in accordance with article|pursuant to article|on the application of regulation|"
     r"opinion of the european economic|alert mechanism report", "procédure prévue par un texte"),
    (r"fishing capacity", "rapport technique sectoriel"),
    (r"withdrawal of the proposal", "retrait de proposition"),
    (r"annual report|report on the|state of play|implementation review|stock-?taking|"
     r"european year of", "rapport de suivi"),
    (r"fiscal polic|economic governance framework", "coordination budgétaire des États membres"),
    (r"annual accounts|report on progress in|annual asylum and migration report|mid-term evaluation|"
     r"model working arrangement|cohesion report|on force majeure|durability performance|"
     r"status of migration management|enlargement policy|pre-enlargement", "rapport, évaluation ou acte technique"),
    (r"annual single market and competitiveness report|state of the digital decade", "rapport annuel de suivi"),
    (r"evaluation (procedure )?of the|assessment of the final updated national|"
     r"report on economic, social and territorial cohesion", "évaluation ou rapport de suivi"),
]


# Préambule « COMMUNICATION FROM THE COMMISSION TO THE EUROPEAN PARLIAMENT, THE COUNCIL… » à retirer du titre.
_ADDRESSEES = re.compile(
    r"^(?:(?:JOINT )?COMMUNICATION FROM THE (?:EUROPEAN )?COMMISSION|AND THE HIGH REPRESENTATIVE OF THE UNION "
    r"FOR FOREIGN AFFAIRS AND SECURITY POLICY|TO|AND|THE|EUROPEAN PARLIAMENT|EUROPEAN COUNCIL|COUNCIL|"
    r"EUROPEAN ECONOMIC AND SOCIAL COMMIT?TEE|COMMIT?TEES? OF (?:THE )?REGIONS|EUROPEAN INVESTMENT BANK|"
    r"EUROPEAN CENTRAL BANK|COURT OF AUDITORS|EUROGROUP|[,;’'\s])+")


def _subject(title: str, subtitle: str | None) -> str:
    t = re.sub(r"\s+", " ", title).strip()
    t = _ADDRESSEES.sub("", t)
    if subtitle and len(t) < 10:
        t = re.sub(r"\s+", " ", subtitle).strip()
    return t.strip(" ,")


def list_candidates(start: str, end: str) -> pd.DataFrame:
    data = fetch_json(SPARQL, params={"query": QUERY % (start, end)},
                      headers={"Accept": "application/sparql-results+json"})
    rows = []
    for b in data["results"]["bindings"]:
        celex = b["celex"]["value"]
        title = b["title"]["value"]
        if "(" in celex:          # rectificatifs : on garde l'original
            continue
        if not re.match(r"\s*(JOINT )?COMMUNICATION", title, re.I):
            continue
        subject = _subject(title, b.get("subtitle", {}).get("value"))
        decision, reason = "inclure", "communication d'orientation (non routinière)"
        for pat, why in EXCLUDE:
            if re.search(pat, subject, re.I):
                decision, reason = "exclure", why
                break
        else:
            if len(subject) < 10:
                decision, reason = "à revoir", "titre vide dans CELLAR"
        rows.append({"celex": celex, "date": b["date"]["value"], "subject": subject, "decision": decision,
                     "reason": reason, "source_url": f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"})
    return pd.DataFrame(rows)


def verify_celex(celex: str, title_pattern: str, date: str) -> dict:
    """Vérifie dans CELLAR qu'un CELEX porte la date et le titre attendus ; aucune recherche de remplacement.

    statut : « vérifiée » (date identique et titre conforme), « non conforme » ou « introuvable ».
    """
    data = fetch_json(SPARQL, params={"query": CELEX_QUERY % celex},
                      headers={"Accept": "application/sparql-results+json"})
    found = [(b["date"]["value"], re.sub(r"\s+", " ", b["title"]["value"]).strip())
             for b in data["results"]["bindings"]]
    if not found:
        return {"celex": celex, "statut": "introuvable", "titre": None, "date": None}
    for d, t in found:
        if d == date and re.search(title_pattern, t, re.I):
            return {"celex": celex, "statut": "vérifiée", "titre": t, "date": d}
    d, t = found[0]
    return {"celex": celex, "statut": "non conforme", "titre": t, "date": d}
