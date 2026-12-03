"""Pages du tableau de bord. Chaque page lit les tables du pipeline et signale ce qui n'est pas encore produit."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from . import data, ui

RAMP_LIGHT = ["#E3E8F6", "#C9D3EF", "#A9B9E5", "#8199D9", "#5E7CCB", "#4A68C0", "#3753AA", "#1F3A93", "#172C70"]
RAMP_DARK = ["#1A2340", "#1F2D55", "#26386B", "#2E4582", "#3A5399", "#4C66B0", "#6680C4", "#8399D3", "#A3B4E1"]


def _calls(window: str | None = None) -> pd.DataFrame:
    c = data.table("calls")
    if c.empty:
        return c
    c = c.copy()
    c["programme_nom"] = c.programme.map(data.PROGRAMME_NAMES).fillna(c.programme)
    if window:
        c = c[c.window == window]
    return c


# --------------------------------------------------------------------------- vue d'ensemble
def overview():
    ui.header("Stratégie de la Commission et financements européens",
              "Ce tableau relie les priorités politiques de la Commission (2024-2026) aux appels à propositions de "
              "cinq programmes, puis aux entreprises financées. Chaque lien affiché renvoie à ses deux citations.")
    calls = _calls()
    if calls.empty:
        ui.waiting("Les appels ne sont pas encore collectés",
                   "Lancer « python -m eustrat ingest ». Les chiffres apparaîtront ici à la fin de la collecte.")
    else:
        from ..sources.ft import envelope_total
        cur = calls[calls.window == "2024-2026"]
        n, budget = len(cur), envelope_total(cur)
        shared = int(cur.budget_shared.sum())
        ui.html(f'<p class="es-lead">De 2024 à 2026, la Commission a ouvert <span class="n">{ui.num(n)}</span> '
                f'appels dans les cinq programmes étudiés, pour un budget indicatif de '
                f'<span class="n">{ui.eur(budget)}</span>. Reste à savoir lesquelles de ses priorités ces '
                f'appels servent.</p>')
        st.subheader("Budget indicatif des appels, par programme et par année d'ouverture", anchor=False)
        _matrix(calls)
        ui.html(f'<p class="es-note">Budget annoncé dans la fiche de chaque appel. {ui.num(shared)} appels de '
                f'2024-2026 partagent une enveloppe commune avec d\'autres appels : l\'enveloppe est comptée une '
                f'seule fois dans les totaux (H-19). 2023 est le groupe témoin (H-06).</p>')
    st.subheader("Avancement", anchor=False)
    ui.track(data.milestones())
    st.subheader("Priorités de la Commission et appels", anchor=False)
    if data.q1_links().empty:
        ui.waiting("Rapprochement priorités-appels en attente (J2)",
                   "La taxonomie des priorités doit d'abord être construite puis validée. Le rapprochement sera "
                   "ensuite lancé ; chaque lien sera accompagné de sa citation de la Commission, de sa citation de "
                   "l'appel, d'un verdict et d'un indice de confiance.")


def _matrix(calls: pd.DataFrame):
    from ..sources.ft import envelope_total
    g = pd.DataFrame([{"programme_nom": k[0], "opening_year": k[1], "budget": envelope_total(d), "appels": len(d)}
                      for k, d in calls.groupby(["programme_nom", "opening_year"])])
    g["année"] = g.opening_year.astype(str).where(g.opening_year != 2023, "2023 (témoin)")
    g["montant"] = g.budget.map(ui.eur)
    g["libellé"] = g.montant + "\n" + g.appels.map(lambda n: f"{n} appel" + ("s" if n > 1 else ""))
    g["budget_md"] = g.budget / 1e9
    order = g.groupby("programme_nom").budget.sum().sort_values(ascending=False).index.tolist()
    years = sorted(g["année"].unique())
    dark = ui.mode() == "dark"
    ramp = RAMP_DARK if dark else RAMP_LIGHT
    top = g.budget_md.max() or 1
    g["fort"] = g.budget_md / top > 0.45          # cellule foncée (clair) ou très claire (sombre) : texte inversé
    base = alt.Chart(g).encode(
        x=alt.X("année:O", sort=years, title=None,
                axis=alt.Axis(labelAngle=0, orient="top", domain=False, ticks=False, labelPadding=8)),
        y=alt.Y("programme_nom:N", sort=order, title=None,
                axis=alt.Axis(domain=False, ticks=False, labelPadding=10, labelLimit=260)),
        tooltip=[alt.Tooltip("programme_nom:N", title="Programme"), alt.Tooltip("année:O", title="Ouverture"),
                 alt.Tooltip("montant:N", title="Budget indicatif"), alt.Tooltip("appels:Q", title="Appels")])
    rect = base.mark_rect(cornerRadius=4, stroke=ui.t("paper"), strokeWidth=2).encode(
        color=alt.Color("budget_md:Q", scale=alt.Scale(range=ramp, domainMin=0), legend=None))
    on_strong = ui.t("paper") if dark else "#FFFFFF"
    on_weak = "#FFFFFF" if dark else ui.t("ink")
    text = base.mark_text(fontSize=13, lineBreak="\n", lineHeight=17, baseline="middle").encode(
        text="libellé:N", color=alt.condition("datum.fort", alt.value(on_strong), alt.value(on_weak)))
    chart = (rect + text).properties(height=60 * g.programme_nom.nunique()) \
        .configure_view(stroke=None) \
        .configure_axis(labelFont="Instrument Sans", labelFontSize=13, labelColor=ui.t("ink"), grid=False) \
        .configure_text(font="Instrument Sans") \
        .configure(background="transparent")
    st.altair_chart(chart, use_container_width=True)
    with st.expander("Voir le tableau"):
        piv = g.pivot_table(index="programme_nom", columns="année", values="budget", aggfunc="sum").reindex(order)
        st.dataframe(piv.map(lambda v: ui.eur(v) if pd.notna(v) else ""), use_container_width=True)


# --------------------------------------------------------------------------- priorités
def priorities():
    ui.header("Priorités de la Commission",
              "Les priorités sont extraites des textes de la Commission (orientations politiques, programmes de "
              "travail, discours sur l'état de l'Union, communications), puis regroupées en taxonomie.")
    tax = data.taxonomy()
    if tax:
        _taxonomy(tax)
        return
    ui.waiting("Taxonomie en cours de construction (J1)",
               "Les engagements sont en cours d'extraction des 155 textes du corpus. La taxonomie sera ensuite "
               "construite et soumise à votre validation.")
    com = data.table("commitments")
    man = data.table("corpus_manifest")
    if com.empty:
        return
    st.subheader("Engagements déjà extraits", anchor=False)
    st.caption("Chaque engagement est une citation exacte, vérifiée mot à mot dans le texte source.")
    if not man.empty:
        com = com.merge(man[["doc_id", "title", "date", "url"]], on="doc_id", how="left")
    cols = [c for c in ["quote", "title", "date", "url"] if c in com.columns]
    st.dataframe(com[cols].rename(columns={"quote": "Citation", "title": "Document", "date": "Date",
                                           "url": "Source"}),
                 use_container_width=True, hide_index=True,
                 column_config={"Citation": st.column_config.TextColumn(width="large"),
                                "Document": st.column_config.TextColumn(width="medium"),
                                "Source": st.column_config.LinkColumn(display_text="ouvrir", width="small")})


def _taxonomy(tax: dict):
    from html import escape
    c = tax.get("corpus", {})
    if tax.get("status") != "validée":
        ui.waiting(f"Taxonomie {tax['version']} proposée, en attente de validation",
                   "Relire la liste ci-dessous (ou REVUE.md), puis valider avec « python -m eustrat taxonomy-validate "
                   f"--version {tax['version']} ». Aucun rapprochement avec les appels n'est lancé avant.")
    ui.meta([("Priorités", ui.num(len(tax["priorities"]))), ("Engagements", ui.num(c.get("commitments", 0))),
             ("Rattachés à une priorité", ui.num(c.get("commitments_in_priorities", 0))),
             ("Documents", ui.num(c.get("documents", 0))), ("Statut", tax.get("status", ""))])
    pr = pd.DataFrame(tax["priorities"])
    q = st.text_input("Rechercher une priorité", placeholder="ex. hydrogène, compétitivité, défense")
    if q:
        pr = pr[pr.name_fr.str.contains(q, case=False, na=False) | pr.name_en.str.contains(q, case=False, na=False)
                | pr.description_en.str.contains(q, case=False, na=False)]
    for (dom_id, dom), g in pr.groupby(["domain_id", "domain_fr"], sort=False):
        st.subheader(f"{dom_id} {dom}", anchor=False)
        for p in g.sort_values("n_commitments", ascending=False).itertuples():
            with st.expander(f"{p.priority_id}  {p.name_fr}  ({p.n_commitments} engagements, {p.n_documents} documents)"):
                ui.html(f'<p class="es-note">{escape(p.name_en)} : {escape(p.description_en)}<br>'
                        f'Première mention : {escape(str(p.first_declared))}</p>')
                for e in p.evidence[:5]:
                    url = escape(e.get("url") or "")
                    src = escape(f'{e.get("doc_title", "")}, {e.get("date", "")}')
                    ui.html(f'<div class="es-side" style="margin:.5rem 0"><blockquote>{escape(e["quote"])}</blockquote>'
                            f'<div class="src"><a href="{url}" target="_blank" rel="noopener">{src}</a></div></div>')
    ex = tax.get("excluded_groups", [])
    if ex:
        with st.expander(f"Groupes d'engagements exclus de la taxonomie ({len(ex)})"):
            st.dataframe(pd.DataFrame(ex)[["group_id", "size", "reason", "examples"]], hide_index=True,
                         use_container_width=True,
                         column_config={"group_id": "Groupe", "size": "Engagements", "reason": "Motif",
                                        "examples": "Exemples"})


# --------------------------------------------------------------------------- appels
def calls_page():
    ui.header("Appels à propositions",
              "Appels ouverts par la Commission dans les cinq programmes, avec leur texte et leur budget indicatif. "
              "Choisir un appel pour voir sa fiche et ses liens avec les priorités.")
    calls = _calls()
    if calls.empty:
        ui.waiting("Les appels ne sont pas encore collectés", "Lancer « python -m eustrat ingest ».")
        return
    c1, c2, c3 = st.columns([1.2, 1, 1.6])
    progs = c1.multiselect("Programme", sorted(calls.programme_nom.unique()), placeholder="Tous")
    window = c2.segmented_control("Période", ["2024-2026", "témoin 2023"], default="2024-2026")
    q = c3.text_input("Rechercher dans le titre ou l'identifiant", placeholder="ex. hydrogène, CL5-2025")
    v = calls
    if progs:
        v = v[v.programme_nom.isin(progs)]
    if window:
        v = v[v.window == window]
    if q:
        v = v[v.title.str.contains(q, case=False, na=False) | v.topic_id.str.contains(q, case=False, na=False)]
    from ..sources.ft import envelope_total
    st.caption(f"{ui.num(len(v))} appels, budget indicatif {ui.eur(envelope_total(v))} (enveloppes communes "
               f"comptées une fois)")
    show = v[["topic_id", "title", "programme_nom", "opening_date", "deadline_date", "budget_eur", "url"]] \
        .sort_values("opening_date", ascending=False)
    ev = st.dataframe(show, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row",
                      height=360,
                      column_config={"topic_id": "Identifiant", "title": st.column_config.TextColumn("Titre", width="large"),
                                     "programme_nom": "Programme", "opening_date": "Ouverture",
                                     "deadline_date": "Clôture",
                                     "budget_eur": st.column_config.NumberColumn("Budget (€)", format="localized"),
                                     "url": st.column_config.LinkColumn("Portail", display_text="ouvrir")})
    rows = ev.selection.rows if ev and ev.selection else []
    if rows:
        st.query_params["appel"] = show.iloc[rows[0]].topic_id
    tid = st.query_params.get("appel")
    if not tid or tid not in set(calls.topic_id):
        st.caption("Sélectionner une ligne pour ouvrir la fiche de l'appel.")
        return
    _call_sheet(tid, calls)


def _call_sheet(topic_id: str, calls: pd.DataFrame):
    r = calls[calls.topic_id == topic_id].iloc[0]
    st.divider()
    st.header(r.title, anchor=False)
    ui.meta([("Identifiant", r.topic_id), ("Programme", r.programme_nom), ("Ouverture", r.opening_date),
             ("Clôture", r.deadline_date or ""),
             ("Part estimée d'une enveloppe commune" if r.budget_shared else "Budget indicatif", ui.eur(r.budget_eur))])
    st.subheader("Priorités liées", anchor=False)
    links = data.q1_links()
    mine = links[links.topic_id == topic_id] if not links.empty else links
    sentence = _excerpt(r.expected_outcome or r.scope or r.description or "") or (
        "La fiche de cet appel ne contient pas de texte de description : il ne peut pas être rapproché des "
        "priorités et figure parmi les exclusions (Méthode et sources).")
    call_side = {"who": "Texte de l'appel", "quote": sentence, "source": f"{r.topic_id}, portail Funding & Tenders",
                 "url": r.url}
    if mine.empty:
        ui.evidence_pair(None, call_side, None)
    else:
        pmap = {p["priority_id"]: p for p in (data.taxonomy() or {}).get("priorities", [])}
        man = data.table("corpus_manifest")
        titles = dict(zip(man.doc_id, man.title)) if not man.empty else {}
        shown = mine[mine.category != "non décliné"].sort_values("score", ascending=False)
        if shown.empty:
            ui.waiting("Aucune priorité déclinée par cet appel",
                       f"{len(mine)} priorités candidates ont été évaluées ; aucune n'atteint le seuil « partiellement "
                       "décliné ». L'appel est compté parmi les appels orphelins.")
        for l in shown.itertuples():
            kind = "linked" if l.category == "décliné" else "partial"
            ui.evidence_pair({"who": f"{l.priority_id} {pmap.get(l.priority_id, {}).get('name_fr', '')}",
                              "quote": l.priority_quote,
                              "source": f"{titles.get(l.priority_doc, l.priority_doc)}, {l.priority_doc_date}", "url": l.priority_doc_url},
                             {**call_side, "quote": l.call_quote},
                             {"label": l.category.capitalize(), "kind": kind,
                              "why": f"score {l.score:.2f}, confiance {l.confidence:.2f}"})
            if l.justification:
                st.caption(l.justification)
    for name, label in [("expected_outcome", "Résultats attendus"), ("objective", "Objectif"), ("scope", "Portée")]:
        txt = getattr(r, name, "")
        if txt:
            with st.expander(label, expanded=name == "expected_outcome"):
                ui.html(f'<div class="es-text">{_esc(txt)}</div>')


def _esc(s: str) -> str:
    import re
    from html import escape
    return escape(re.sub(r"\n{3,}", "\n\n", s.strip()))


def _excerpt(text: str, limit: int = 320) -> str:
    """Premier énoncé substantiel du texte de l'appel (phrase d'introduction générique ignorée)."""
    import re
    lines = [re.sub(r"\s+", " ", l).strip(" -•") for l in text.splitlines()]
    lines = [l for l in lines if len(l) > 40 and not l.rstrip().endswith(":")] or [re.sub(r"\s+", " ", text).strip()]
    s = lines[0]
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0] + "…"


# --------------------------------------------------------------------------- entreprises
def companies():
    ui.header("Entreprises financées",
              "Entreprises (participants de type PRC) établies dans l'UE-27 et financées par des projets signés "
              "en 2024-2026, avec leur contribution de l'UE.")
    comp = data.table("companies")
    if comp.empty:
        ui.waiting("Les projets et participants ne sont pas encore collectés",
                   "La collecte (CORDIS, Funding & Tenders, FTS) est en cours. Les entreprises apparaîtront ici à "
                   "la fin de « python -m eustrat ingest ».")
        return
    c1, c2 = st.columns([1, 2])
    countries = c1.multiselect("Pays", sorted(comp.country.dropna().unique()), placeholder="UE-27")
    q = c2.text_input("Rechercher une entreprise", placeholder="nom ou PIC")
    v = comp
    if countries:
        v = v[v.country.isin(countries)]
    if q:
        v = v[v.name.str.contains(q, case=False, na=False) | v.pic.astype(str).str.contains(q)]
    st.caption(f"{ui.num(len(v))} entreprises, {ui.eur(v.eu_contribution_eur.sum())} de contribution de l'UE")
    st.dataframe(v.sort_values("eu_contribution_eur", ascending=False), hide_index=True, use_container_width=True,
                 column_config={"pic": "PIC", "name": st.column_config.TextColumn("Entreprise", width="large"),
                                "country": "Pays", "sme": st.column_config.CheckboxColumn("PME"),
                                "n_projects": "Projets",
                                "eu_contribution_eur": st.column_config.NumberColumn("Contribution UE (€)",
                                                                                     format="localized")})
    ui.waiting("Priorités financées par entreprise en attente (J3)",
               "Le rattachement de chaque projet aux priorités de la Commission sera calculé après J2.")


# --------------------------------------------------------------------------- méthode
def method():
    ui.header("Méthode et sources",
              "Ce que le pipeline a collecté, ce qu'il a écarté et pourquoi. Les hypothèses sont tenues dans "
              "docs/HYPOTHESES.md.")
    cov = data.table("coverage")
    st.subheader("Périmètre et exclusions", anchor=False)
    if cov.empty:
        ui.waiting("Table de couverture pas encore produite", "Elle est écrite à la fin de l'ingestion.")
    else:
        st.dataframe(cov, hide_index=True, use_container_width=True)
    st.subheader("Corpus politique", anchor=False)
    man = data.table("corpus_manifest")
    if not man.empty:
        ok = man[man.status == "ok"]
        st.caption(f"{ui.num(len(ok))} documents collectés")
        st.dataframe(ok[["title", "type", "date", "url"]].sort_values("date", ascending=False), hide_index=True,
                     use_container_width=True,
                     column_config={"title": st.column_config.TextColumn("Document", width="large"), "type": "Type",
                                    "date": "Date", "url": st.column_config.LinkColumn("Source", display_text="ouvrir")})
    st.subheader("Sources de données", anchor=False)
    st.markdown("""
- **Appels** : portail Funding & Tenders, liste publique des appels et fiche détaillée de chaque appel.
- **Projets et participants** : CORDIS (Horizon Europe) ; portail Funding & Tenders (autres programmes).
- **Contrôle des montants** : système de transparence financière (FTS), 2024 et 2025.
- **Textes politiques** : CELLAR (Office des publications) et salle de presse de la Commission.
""")
