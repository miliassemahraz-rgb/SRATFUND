"""Rapport de synthèse (H-25) : faits calculés, graphiques, commentaire contrôlé, Word et PDF.

Le modèle rédige l'analyse en appelant les faits par identifiant ({F:id}) ; il n'écrit aucun chiffre lui-même.
Contrôle : identifiants inconnus ou chiffres écrits en dur (hors identifiants de priorité et années) font rejeter le
texte ; une seconde tentative reçoit l'erreur, puis le rapport échoue plutôt que d'inventer.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import date
from pathlib import Path

import altair as alt
import pandas as pd

from ..config import RESULTS, settings
from ..llm import LLM
from .facts import PROG, build

HERE = Path(__file__).parent
STATUS_ORDER = ["concordant", "réorienté", "appel orphelin, activité alignée", "hors priorités", "sans priorité",
                "attribution directe"]
STATUS_COLORS = ["#1F8A5B", "#C08A1E", "#7050B0", "#C0412F", "#9CA1AE", "#2A5FC0"]

SYSTEM = """Tu rédiges, en français, l'analyse d'un rapport d'étude sur les priorités de la Commission européenne
et les financements européens (appels et entreprises financées, 2024-2026). Lecteur : décideur public, non
spécialiste des données. Ton sobre et factuel, phrases courtes, pas de jargon technique, pas d'emphase.

Règle absolue sur les chiffres : tu n'écris aucun chiffre toi-même. Chaque nombre, montant, pourcentage ou nom de
priorité chiffré passe par un fait de la fiche, écrit {F:identifiant} ; il sera remplacé par sa valeur exacte.
Tu peux écrire des identifiants de priorité (P12) et des années (2024). N'utilise que des identifiants de la fiche.

Prudence : un rapprochement entre une priorité et un appel ou un projet n'établit pas une causalité ; n'écris
jamais qu'une priorité « a causé » ou « a orienté » un financement. Parle de correspondance, de reprise, d'écart."""

USER = """FICHE DE FAITS (identifiant | libellé | valeur)
{facts}

TABLEAUX DU RAPPORT (déjà insérés, tu peux y renvoyer par leur titre)
{tables}

Rédige :
- resume : 4 à 6 constats clés, une phrase chacun ;
- q1 : analyse de Q1 (les priorités déclarées sont-elles reprises par les appels ?), 3 à 5 paragraphes ;
- q2 : analyse de Q2 (les entreprises financées servent-elles ces priorités ?), 3 à 5 paragraphes ;
- ecarts : écarts entre discours et financements (priorités sans appel, priorités servies au-delà ou en deçà des
  appels, projets réorientés), 2 à 4 paragraphes.
Chaque paragraphe : 60 à 120 mots."""

SCHEMA = {"type": "object", "properties": {
    "resume": {"type": "array", "items": {"type": "string"}},
    "q1": {"type": "array", "items": {"type": "string"}},
    "q2": {"type": "array", "items": {"type": "string"}},
    "ecarts": {"type": "array", "items": {"type": "string"}}},
    "required": ["resume", "q1", "q2", "ecarts"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]
REF = re.compile(r"\{F:([a-z0-9_]+)\}")


def check(text: str, ids: set) -> list[str]:
    errs = [f"fait inconnu {m}" for m in REF.findall(text) if m not in ids]
    bare = REF.sub("", text)
    bare = re.sub(r"\bP\d{1,3}\b|\b20[0-3]\d\b|\bQ[12]\b|\bJ\d\b", "", bare)
    errs += [f"chiffre écrit en dur « {m} »" for m in re.findall(r"\d[\d\s,.]*", bare)]
    return errs


def fill(text: str, F) -> str:
    return REF.sub(lambda m: F.items[m.group(1)]["texte"], text)


def commentary(F, T, llm: LLM) -> dict:
    cfg = settings()
    model, effort = cfg["llm"]["models"]["taxonomy"], "medium"
    facts = "\n".join(f"{k} | {v['libelle']} | {v['texte']}" for k, v in F.items.items())
    tables = "\n".join(f"- {t['titre']}" for t in T.values())
    user = USER.format(facts=facts, tables=tables)
    ids = set(F.items)
    for attempt in range(3):
        out = llm.json(purpose="report", model=model, system=SYSTEM, user=user, schema=SCHEMA, effort=effort,
                       prompt_version=PROMPT_VERSION)
        errs = [e for part in out.values() for p in part for e in check(p, ids)]
        if not errs:
            filled = {k: [fill(p, F) for p in v] for k, v in out.items()}
            filled["_cites"] = sorted({m for part in out.values() for p in part for m in REF.findall(p)})
            return filled
        user = (USER.format(facts=facts, tables=tables) + "\n\nTa version précédente a été rejetée : "
                + "; ".join(sorted(set(errs))[:20]) + ". Réécris sans aucun chiffre en dur, uniquement des {F:id}."
                + f"\n(tentative {attempt + 2})")
    raise RuntimeError("commentaire rejeté : " + "; ".join(sorted(set(errs))[:10]))


def charts(out: Path, version: str) -> dict:
    import vl_convert as vlc
    q2d = RESULTS / "q2" / version
    p2 = pd.read_parquet(q2d / "projects_summary.parquet")
    p2["statut"] = p2.status.replace({"appel non analysé": "attribution directe"})
    d = p2.groupby(["programme", "statut"]).size().rename("n").reset_index()
    d["part"] = d.n / d.groupby("programme").n.transform("sum")
    d["programme"] = d.programme.map(PROG)
    d["ordre"] = d.statut.map({s: i for i, s in enumerate(STATUS_ORDER)})
    font = "Carlito"
    c1 = alt.Chart(d).mark_bar(stroke="white", strokeWidth=1.5).encode(
        y=alt.Y("programme:N", title=None, sort="-x", axis=alt.Axis(labelFontSize=12, ticks=False)),
        x=alt.X("part:Q", stack="normalize", title="Part des projets",
                axis=alt.Axis(format="%", grid=False, tickCount=5, labelFontSize=11)),
        color=alt.Color("statut:N", scale=alt.Scale(domain=STATUS_ORDER, range=STATUS_COLORS),
                        legend=alt.Legend(orient="bottom", columns=3, title=None, labelFontSize=11,
                                          labelLimit=260, symbolType="square")),
        order="ordre:Q").properties(width=560, height=200)
    cpr = pd.read_parquet(q2d / "company_priorities.parquet")
    from ..taxonomy.freeze import current
    pmap = {p["priority_id"]: p["name_fr"] for p in current()["priorities"]}
    pv = cpr.pivot_table(index="priority_id", columns="signal", values="eur", aggfunc="sum").fillna(0)
    top = pv.sort_values("activité", ascending=False).head(10)
    e = top.reset_index().melt(id_vars="priority_id", value_vars=["appel", "activité"], var_name="signal",
                               value_name="eur")
    def short(pid: str, n: int = 44) -> str:
        name = pmap[pid]
        if len(name) > n:
            name = name[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"
        return f"{pid} {name}"
    e["priorite"] = e.priority_id.map(short)
    e["md"] = e.eur / 1e9
    order = [short(i) for i in top.index]
    c2 = alt.Chart(e).mark_bar(height=9, cornerRadiusEnd=2).encode(
        y=alt.Y("priorite:N", sort=order, title=None, axis=alt.Axis(labelLimit=330, labelFontSize=11, ticks=False)),
        yOffset=alt.YOffset("signal:N", sort=["appel", "activité"]),
        x=alt.X("md:Q", title="Contribution des entreprises rattachée (Md€)",
                axis=alt.Axis(grid=False, labelFontSize=11, labelExpr="replace(format(datum.value, '.1f'), '.', ',')")),
        color=alt.Color("signal:N", scale=alt.Scale(domain=["appel", "activité"], range=["#1F3A93", "#1F8A5B"]),
                        legend=alt.Legend(orient="bottom", title=None, labelFontSize=11, symbolType="square"))
    ).properties(width=360, height=330)
    paths = {}
    for name, ch in {"statuts_programmes": c1, "priorites_activite_appel": c2}.items():
        spec = ch.configure(font=font).configure_view(stroke=None).configure_axis(
            labelColor="#1B2333", titleColor="#5A6275", domainColor="#D5D9E2").to_dict()
        png = vlc.vegalite_to_png(spec, scale=2.5)
        p = out / f"{name}.png"
        p.write_bytes(png)
        paths[name] = str(p)
    return paths


def build_report(run, version: str | None = None, llm: LLM | None = None) -> dict:
    from ..versions import results_version
    version = version or results_version()
    F, T = build(version)
    out = RESULTS / "report" / date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    llm = llm or LLM(run)
    text = commentary(F, T, llm)
    img = charts(out, version)
    f = lambda k: F.items[k]["texte"]
    spec = {
        "titre": "Priorités de la Commission européenne et financements de l'UE, 2024-2026",
        "sous_titre": "Rapport de synthèse : appels à propositions (Q1) et entreprises financées (Q2)",
        "date": date.today().strftime("%d/%m/%Y"),
        "faits_ref": f"Résultats : version {f('version_statut')}"
                     + ("" if F.items["version_statut"]["texte"].endswith("validée")
                        else " (non revue par le commanditaire)")
                     + f". Exécutions Q1 {f('q1_run')}, Q2 {f('q2_run')}.",
        "blocs": [
            {"type": "h1", "texte": "Constats clés"},
            {"type": "puces", "items": text["resume"]},
            {"type": "h1", "texte": "Question et périmètre"},
            {"type": "p", "texte": (
                "L'étude répond à deux questions. Q1 : les priorités que la Commission européenne déclare pour "
                "2024-2029 sont-elles reprises dans les appels à propositions des programmes Horizon Europe, Europe "
                "numérique, LIFE, Fonds pour l'innovation et Fonds européen de la défense (avec EDIP et EDIRPA) ? "
                "Q2 : les entreprises de l'UE-27 financées par ces programmes servent-elles ces priorités ?")},
            {"type": "p", "texte": (
                f"Les priorités ont été extraites de {f('corpus_docs')} textes de la Commission (orientations "
                f"politiques, programmes de travail, discours sur l'état de l'Union, communications), puis regroupées "
                f"en une taxonomie de {f('tax_priorites')} priorités dans {f('tax_domaines')} domaines, validée par "
                f"le commanditaire. Q1 porte sur {f('q1_appels')} appels ouverts en 2024-2026 (budget indicatif de "
                f"{f('q1_budget')}), avec les appels de 2023 comme témoin. Q2 porte sur {f('q2_projets')} projets "
                f"signés en 2024-2026 et {f('q2_entreprises')} entreprises, qui ont reçu {f('q2_contribution')} de "
                "contribution de l'UE.")},
            {"type": "h1", "texte": "Q1 : les priorités dans les appels"},
            *[{"type": "p", "texte": p} for p in text["q1"]],
            {"type": "table", **T["q1_programmes"]},
            {"type": "table", **T["q1_top"]},
            {"type": "h1", "texte": "Q2 : les entreprises financées"},
            *[{"type": "p", "texte": p} for p in text["q2"]],
            {"type": "table", **T["q2_statuts"]},
            {"type": "image", "chemin": img["statuts_programmes"], "largeur": 620, "hauteur": 330,
             "legende": "Statut des projets par programme : comparaison entre les priorités de l'appel d'origine et "
                        "celles que sert l'activité décrite du projet.", "source": T["q2_programmes"]["source"]},
            {"type": "table", **T["q2_programmes"]},
            {"type": "table", **T["q2_entreprises"]},
            {"type": "h1", "texte": "Écarts entre discours et financements"},
            *[{"type": "p", "texte": p} for p in text["ecarts"]],
            {"type": "image", "chemin": img["priorites_activite_appel"], "largeur": 620, "hauteur": 400,
             "legende": "Dix priorités les plus servies par l'activité des entreprises, comparées au montant que leur "
                        "rattachent les appels d'origine.", "source": T["q2_priorites"]["source"]},
            {"type": "table", **T["q2_ecarts"]},
            {"type": "table", **T["q1_sans_appel"]},
            {"type": "h1", "texte": "Méthode"},
            {"type": "puces", "items": [
                "Taxonomie : engagements extraits mot à mot des textes de la Commission, regroupés en priorités ; "
                "validée et figée avant tout rapprochement.",
                "Rapprochement : pour chaque appel (Q1) ou chaque projet (Q2), présélection des priorités les plus "
                "proches par similarité de texte, puis verdict d'un modèle de langue avec score, justification et "
                f"citation. Seuils : {f('seuils')}. Une citation non retrouvée mot à mot dans le texte source "
                "déclasse le lien.",
                "Q2 compare deux signaux par projet : les priorités que l'appel d'origine décline, et celles que sert "
                "l'activité décrite du projet. Les montants sont la contribution de l'UE reçue par chaque entreprise.",
                f"Contrôles automatiques : stabilité mesurée en reclassant un échantillon (écart moyen de score "
                f"{f('q1_stab_ecart')} en Q1, {f('q2_stab_ecart')} en Q2 ; même catégorie dans {f('q1_stab_accord')} "
                f"et {f('q2_stab_accord')} des cas) ; citations des projets vérifiées à {f('q2_citations')} ; en Q1, "
                "cas évidents construits et testés.",
                f"Données personnelles : les noms de {f('q2_personnes')} entrepreneurs individuels enregistrés sous "
                "leur propre nom sont masqués.",
                "Hypothèses et décisions : docs/HYPOTHESES.md ; chaque chiffre de ce rapport vient de la fiche de "
                "faits en annexe, avec sa table source."]},
            {"type": "h1", "texte": "Limites"},
            {"type": "puces", "items": [
                "Un rapprochement n'établit pas une causalité : qu'un appel reprenne une priorité ne prouve pas que "
                "la priorité l'a fait naître, et l'activité d'un projet peut servir une priorité sans en découler.",
                "La fiabilité réelle n'est pas mesurée par un contrôle humain : le commanditaire a écarté "
                "l'échantillon d'annotation. Les contrôles automatiques réduisent ce risque sans le lever.",
                "Décalage dans le temps : une priorité annoncée en 2025 ne peut se retrouver que dans des appels "
                "ultérieurs ; une partie des projets 2024-2026 vient d'appels plus anciens.",
                "L'activité d'une entreprise est lue dans la description de ses projets financés, pas dans ses "
                "autres activités. L'unité est l'entité juridique, sans regroupement par groupe.",
                "Le Fonds pour l'innovation 2024-2026 et l'EIC Accelerator sont analysés à partir des documents "
                "d'appel et programmes de travail, faute de texte sur les fiches.",
                "Les montants de 2026 sont partiels (projets signés à la date de collecte)."]},
            {"type": "saut"},
            {"type": "h1", "texte": "Annexe : fiche de faits"},
            {"type": "p", "texte": "Les faits cités dans le commentaire, avec leur valeur et leur table source. "
                                   "Les tableaux du rapport portent leur propre source. La fiche complète "
                                   f"({len(F.items)} faits) est dans faits.json, à côté de ce document."},
            {"type": "table", "titre": "Faits cités", "colonnes": ["Libellé", "Valeur", "Source"],
             "lignes": [[F.items[k]["libelle"], F.items[k]["texte"][:120], F.items[k]["source"]]
                        for k in text["_cites"]],
             "source": "eustrat/report/facts.py", "petit": True},
        ]}
    (out / "rapport.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "faits.json").write_text(json.dumps(F.items, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    docx = out / "eu-strat_rapport.docx"
    subprocess.run(["node", str(HERE / "build_docx.js"), str(out / "rapport.json"), str(docx)], check=True)
    pdf = to_pdf(docx)
    run.output("report", path=str(docx), pdf=str(pdf) if pdf else None)
    return {"docx": docx, "pdf": pdf, "faits": len(F.items)}


def to_pdf(docx: Path) -> Path | None:
    import shutil
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent), str(docx)],
                   check=True, capture_output=True, timeout=300)
    p = docx.with_suffix(".pdf")
    return p if p.exists() else None
