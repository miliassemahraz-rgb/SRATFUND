"""Interrogation en langage naturel (cahier des charges § 5.4, décision H-24).

Question → requête DuckDB en lecture seule sur des vues documentées des résultats figés → réponse rédigée à partir
du seul résultat. Garde-fous :
- les vues sont chargées en mémoire, puis tout accès externe est coupé (pas de lecture de fichier ni de réseau) ;
- une seule instruction SELECT ou WITH, sans mot-clé d'écriture ni de chargement ; 500 lignes au plus ;
- chaque nombre de la réponse doit se retrouver dans le résultat (aux arrondis près), sinon la réponse rédigée est
  rejetée et seul le tableau est rendu ;
- noms des entrepreneurs individuels masqués (H-22).
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache

import duckdb
import pandas as pd

from .config import PROCESSED, RESULTS, settings
from .llm import LLM

MAX_ROWS = 500

SCHEMA_DOC = """Tables (DuckDB). Montants en euros. Période étudiée : appels et projets 2024-2026 ; appels 2023 = témoin.

priorites(priority_id, domaine, nom, description_en, n_engagements, n_documents, premiere_mention)
  117 priorités déclarées par la Commission (taxonomie v1), regroupées en 15 domaines.

appels(topic_id, call_id, programme, titre, fenetre, ouverture, annee_ouverture, budget_part_eur, orpheline, url,
       source_texte)
  Appels (topics). programme ∈ HORIZON, DIGITAL, LIFE, INNOVFUND, EDF, EDIP, EDIRPA. fenetre ∈ '2024-2026',
  'témoin 2023', 'complément Q2 (ouvert avant 2023)', 'complément Q2 (EIC Accelerator)'. budget_part_eur = part du
  budget indicatif propre au topic (enveloppes communes réparties : additif, on peut sommer). orpheline = l'appel ne
  décline aucune priorité. Pour les statistiques Q1 (appels et priorités), filtrer fenetre = '2024-2026'.

liens_appel_priorite(topic_id, priority_id, score, categorie, confiance, citation_appel, citation_commission,
                     source_commission, url_appel)
  Verdicts Q1 (un par couple évalué). categorie ∈ 'décliné', 'partiellement décliné', 'non décliné'. Un appel
  « décline » une priorité quand categorie = 'décliné' ; « lié » = décliné ou partiellement décliné.

projets(project_id, acronyme, titre, programme, topic_id, signature, contribution_entreprises_eur, statut,
        priorites_appel, priorites_activite, priorites_communes, url)
  Projets 2024-2026 comptant au moins une entreprise de l'UE-27. contribution_entreprises_eur = contribution UE
  reçue par les entreprises du projet. statut ∈ 'concordant', 'réorienté', 'hors priorités',
  'appel orphelin, activité alignée', 'sans priorité', 'attribution directe', 'appel non analysé'.
  priorites_* sont des listes (VARCHAR[]) : utiliser list_contains(priorites_activite, 'P15') ou unnest().

liens_projet_priorite(project_id, priority_id, score, categorie, confiance, justification, citation_projet,
                      citation_commission, source_commission)
  Verdicts Q2 « activité » : la description du projet sert-elle la priorité ? Mêmes catégories que Q1.

entreprises(pic, nom, pays, pme, n_projets, contribution_eur, part_alignee, part_concordante, profil)
  Entreprises (type PRC) de l'UE-27 financées en 2024-2026. pays = code ISO à 2 lettres (EL = Grèce).
  part_alignee = part de leur contribution dont l'activité sert au moins une priorité (0-1). profil = statut qui
  porte le plus de contribution.

participations(pic, project_id, pays, role, contribution_eur)
  Contribution UE de chaque entreprise sur chaque projet (jointure entreprises ↔ projets).

entreprise_priorite(pic, priority_id, signal, montant_eur, n_projets)
  Montant de chaque entreprise attribué à chaque priorité, selon le signal 'activité' ou 'appel' (contribution
  répartie à parts égales entre les priorités liées d'un projet : additif).
"""

SYSTEM_SQL = """You translate questions about EU funding results into one DuckDB SQL query. You only use the tables
and columns documented below. You return a single SELECT (or WITH ... SELECT) statement, without a trailing
semicolon. Aggregate when the question asks for totals, counts or rankings; keep identifiers (priority_id, topic_id,
project_id, pic) and names in the output so the answer can cite them; include url columns when listing calls or
projects. Use LIMIT only for rankings (top N, "le plus", "les principales"): 20 rows unless the question gives a
number. When the question asks which items meet a condition, return all of them (no LIMIT). If the question cannot be answered from these tables, set
sql to an empty string and explain why in French.

""" + SCHEMA_DOC

SCHEMA_SQL = {"type": "object", "properties": {"sql": {"type": "string"}, "explication": {"type": "string"}},
              "required": ["sql", "explication"], "additionalProperties": False}

SYSTEM_ANSWER = """You answer a question in French using only the query result given. Every number you write must
come from the result (you may round it or express a share as a percentage, nothing else). Do not add context,
causes or figures that are not in the result. Name the identifiers (priority ids, call ids, companies) found in the
result. Be brief: two to five sentences. If the result is empty, say that no data matches. Never mention identifiers or
values that are not in the result."""

SCHEMA_ANSWER = {"type": "object", "properties": {"reponse": {"type": "string"}},
                 "required": ["reponse"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM_SQL + SYSTEM_ANSWER).encode()).hexdigest()[:12]
FORBIDDEN = re.compile(r"\b(insert|update|delete|create|drop|alter|copy|attach|detach|install|load|pragma|export|"
                       r"import|set|call|checkpoint|vacuum|read_\w+|glob|httpfs)\b", re.I)


def _lists_to_arrays(df: pd.DataFrame) -> pd.DataFrame:
    for c in df.columns:
        if df[c].map(lambda x: hasattr(x, "tolist") and not isinstance(x, str)).any():
            df[c] = df[c].map(lambda x: list(x) if x is not None else [])
    return df


@lru_cache(maxsize=1)
def tables(version: str) -> dict[str, pd.DataFrame]:
    from .matching.persons import mask
    from .matching.q2 import call_signal
    from .taxonomy.freeze import current
    tax = current()
    pri = pd.DataFrame(tax["priorities"])
    t = {"priorites": pri.rename(columns={"domain_fr": "domaine", "name_fr": "nom", "n_commitments": "n_engagements",
                                          "first_declared": "premiere_mention"})[
        ["priority_id", "domaine", "nom", "description_en", "n_engagements", "n_documents", "premiere_mention"]]}

    calls = pd.read_parquet(PROCESSED / "calls.parquet")
    if (PROCESSED / "calls_origin.parquet").exists():
        o = pd.read_parquet(PROCESSED / "calls_origin.parquet")
        calls = pd.concat([calls, o[~o.topic_id.isin(calls.topic_id)]], ignore_index=True)

    def part(v):
        try:
            return sum(e["amount"] / max(1, e["topics"]) for e in json.loads(v)) if v else None
        except (TypeError, ValueError, KeyError):
            return None
    calls["budget_part_eur"] = [part(v) if isinstance(v, str) and v != "[]" else b
                                for v, b in zip(calls.budget_envelopes, calls.budget_eur)]
    links, analysed = call_signal(version)
    linked = set(links[links.category.isin(["décliné", "partiellement décliné"])].topic_id)
    calls = calls[calls.topic_id.isin(analysed) | (calls.window == "2024-2026")]
    calls["orpheline"] = calls.topic_id.isin(analysed) & ~calls.topic_id.isin(linked)
    t["appels"] = calls.rename(columns={"title": "titre", "window": "fenetre", "opening_date": "ouverture",
                                        "opening_year": "annee_ouverture", "text_source": "source_texte"})[
        ["topic_id", "call_id", "programme", "titre", "fenetre", "ouverture", "annee_ouverture", "budget_part_eur",
         "orpheline", "url", "source_texte"]]
    t["liens_appel_priorite"] = links.rename(columns={
        "category": "categorie", "confidence": "confiance", "call_quote": "citation_appel",
        "priority_quote": "citation_commission", "priority_doc_url": "source_commission", "url": "url_appel"})[
        ["topic_id", "priority_id", "score", "categorie", "confiance", "citation_appel", "citation_commission",
         "source_commission", "url_appel"]]

    d = RESULTS / "q2" / version
    ps = _lists_to_arrays(pd.read_parquet(d / "projects_summary.parquet"))
    t["projets"] = ps.rename(columns={"acronym": "acronyme", "title": "titre", "signature_date": "signature",
                                      "eu_contribution_eur": "contribution_entreprises_eur", "status": "statut",
                                      "call_priorities": "priorites_appel", "activity_priorities": "priorites_activite",
                                      "shared_priorities": "priorites_communes"})[
        ["project_id", "acronyme", "titre", "programme", "topic_id", "signature", "contribution_entreprises_eur",
         "statut", "priorites_appel", "priorites_activite", "priorites_communes", "url"]]
    # contribution des entreprises par projet (la colonne du résumé est celle du projet entier)
    parts = pd.read_parquet(PROCESSED / "company_participations.parquet")
    parts = parts[parts.project_id.isin(set(ps.project_id))]
    t["projets"]["contribution_entreprises_eur"] = t["projets"].project_id.map(
        parts.groupby("project_id").eu_contribution_eur.sum()).fillna(0)
    al = pd.read_parquet(d / "activity_links.parquet")
    t["liens_projet_priorite"] = al.rename(columns={
        "category": "categorie", "confidence": "confiance", "project_quote": "citation_projet",
        "priority_quote": "citation_commission", "priority_doc_url": "source_commission"})[
        ["project_id", "priority_id", "score", "categorie", "confiance", "justification", "citation_projet",
         "citation_commission", "source_commission"]]
    comp = mask(pd.read_parquet(d / "companies_summary.parquet"))
    t["entreprises"] = comp.rename(columns={"name": "nom", "country": "pays", "sme": "pme", "n_projects": "n_projets",
                                            "eu_contribution_eur": "contribution_eur",
                                            "share_activity_aligned": "part_alignee",
                                            "share_concordant": "part_concordante", "profile": "profil"})[
        ["pic", "nom", "pays", "pme", "n_projets", "contribution_eur", "part_alignee", "part_concordante", "profil"]]
    t["participations"] = parts.rename(columns={"country": "pays", "eu_contribution_eur": "contribution_eur"})[
        ["pic", "project_id", "pays", "role", "contribution_eur"]]
    t["entreprise_priorite"] = pd.read_parquet(d / "company_priorities.parquet").rename(
        columns={"eur": "montant_eur", "n_projects": "n_projets"})
    for k, v in t.items():
        for c in v.columns:
            if str(v[c].dtype).startswith("string"):
                v[c] = v[c].astype(object)
    return t


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(":memory:")
    from .versions import results_version
    for name, df in tables(results_version()).items():
        con.register(f"_{name}", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _{name}")
        con.unregister(f"_{name}")
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")
    return con


def check_sql(sql: str) -> str:
    s = sql.strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", s):
        raise ValueError("seules les requêtes SELECT sont permises")
    if ";" in s:
        raise ValueError("une seule instruction est permise")
    if FORBIDDEN.search(re.sub(r"'[^']*'", "''", s)):
        raise ValueError("mot-clé non autorisé dans la requête")
    return s


def run_sql(sql: str, con=None) -> pd.DataFrame:
    con = con or connect()
    s = check_sql(sql)
    return con.execute(f"SELECT * FROM ({s}) AS q LIMIT {MAX_ROWS}").df()


# --- contrôle des nombres de la réponse -------------------------------------------------------------------------
_NUM = re.compile(r"\d[\d   .,]*\d|\d")


def _parse_num(tok: str) -> float | None:
    t = tok.replace(" ", "").replace(" ", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", t):            # 1.234.567
        t = t.replace(".", "")
    t = t.replace(",", ".")
    if t.count(".") > 1:
        t = t.replace(".", "", t.count(".") - 1)
    try:
        return float(t)
    except ValueError:
        return None


def _allowed(result: pd.DataFrame, question: str) -> list[float]:
    vals = []
    for c in result.columns:
        for v in result[c].tolist():
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)) and pd.notna(v):
                v = float(v)
                vals += [v, v * 100, v / 1e3, v / 1e6, v / 1e9]
            elif isinstance(v, str):
                vals += [x for x in (_parse_num(m) for m in _NUM.findall(v)) if x is not None]
            elif hasattr(v, "__len__"):
                vals.append(float(len(v)))
    vals += [float(len(result))]
    for c in result.select_dtypes("number").columns:          # totaux et moyennes de colonnes
        col = result[c].dropna()
        if len(col):
            for v in (float(col.sum()), float(col.mean())):
                vals += [v, v / 1e3, v / 1e6, v / 1e9]
    vals += [x for x in (_parse_num(m) for m in _NUM.findall(question)) if x is not None]
    return vals


def unsupported_numbers(answer: str, result: pd.DataFrame, question: str) -> list[str]:
    """Nombres de la réponse introuvables dans le résultat (tolérance d'arrondi : 2 chiffres significatifs)."""
    allowed = _allowed(result, question)
    bad = []
    # identifiants (P15, 101191739, codes de topic) et années de la période ne sont pas des chiffres à contrôler
    text = re.sub(r"\b[A-Z][A-Za-z]*[-_]?\d[\w-]*|\b(?:19|20)\d\d\b", " ", answer)
    for tok in _NUM.findall(text):
        x = _parse_num(tok)
        if x is None or x in (0, 1):
            continue
        norm = tok.replace("\u202f", "").replace("\u00a0", "").replace(" ", "")
        dec = len(re.split(r"[.,]", norm)[-1]) if re.search(r"[.,]\d{1,2}$", norm) else 0
        # admis si une valeur du résultat, arrondie à la précision écrite, donne exactement ce nombre
        if not any(abs(round(a, dec) - x) < 1e-9 for a in allowed):
            bad.append(tok.strip())
    return bad


def ask(question: str, llm: LLM | None = None, con=None) -> dict:
    cfg = settings()
    llm = llm or LLM()
    model, effort = cfg["llm"]["models"]["query"], cfg["llm"]["effort"]["query"]
    con = con or connect()
    out = {"question": question, "sql": "", "explication": "", "result": pd.DataFrame(), "reponse": "",
           "verifiee": False, "erreur": None}
    user = f"Question : {question}"
    for attempt in range(2):
        q = llm.json(purpose="ask-sql", model=model, system=SYSTEM_SQL, user=user, schema=SCHEMA_SQL, effort=effort,
                     prompt_version=PROMPT_VERSION)
        out["sql"], out["explication"] = q["sql"].strip(), q["explication"]
        if not out["sql"]:
            out["erreur"] = q["explication"] or "Question hors du champ des données."
            return out
        try:
            out["result"] = run_sql(out["sql"], con)
            out["erreur"] = None
            break
        except Exception as e:                            # une seconde chance, avec l'erreur
            out["erreur"] = f"Requête refusée ou invalide : {e}"
            user = f"Question : {question}\n\nPrevious query:\n{out['sql']}\nError: {e}\nFix the query."
    if out["erreur"]:
        return out
    res = out["result"]
    shown = res.head(60).to_csv(index=False)[:12000]
    a = llm.json(purpose="ask-answer", model=model, system=SYSTEM_ANSWER,
                 user=f"Question : {question}\n\nQuery:\n{out['sql']}\n\nResult ({len(res)} rows):\n{shown}",
                 schema=SCHEMA_ANSWER, effort=effort, prompt_version=PROMPT_VERSION)
    bad = unsupported_numbers(a["reponse"], res, question)
    out["chiffres_non_trouves"] = bad
    if bad:
        out["reponse"] = ""
        out["erreur"] = ("Réponse rédigée rejetée : nombres absents du résultat (" + ", ".join(bad[:5]) +
                         "). Le tableau ci-dessous est la réponse.")
    else:
        out["reponse"], out["verifiee"] = a["reponse"], True
    return out
