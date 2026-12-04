"""Pages Q2 (J4) : entreprises (liste, pays, années, fiche) et questions en langage naturel.

Les statuts comparent deux signaux par projet : les priorités que l'appel d'origine décline (Q1) et celles que sert
l'activité décrite du projet. Couleurs validées pour la vision des couleurs (gris = absence voulue de priorité).
"""
from __future__ import annotations

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from . import data, ui

# statut affiché -> (statuts source, explication) ; « sans signal d'appel » regroupe attribution directe et non analysé
GROUPS = {
    "concordant": (["concordant"], "l'activité sert une priorité de son appel"),
    "réorienté": (["réorienté"], "l'activité sert d'autres priorités que celles de l'appel"),
    "appel sans priorité, activité alignée": (["appel orphelin, activité alignée"],
                                              "l'appel ne décline aucune priorité, l'activité en sert"),
    "hors priorités": (["hors priorités"], "l'appel décline des priorités, l'activité n'en sert aucune"),
    "sans priorité": (["sans priorité"], "ni l'appel ni l'activité"),
    "sans signal d'appel": (["attribution directe", "appel non analysé"],
                            "attribution directe (IBA, SGA) ou appel non analysé"),
}
PALETTE = {"light": ["#1F8A5B", "#C08A1E", "#7050B0", "#C0412F", "#9CA1AE", "#2A5FC0"],
           "dark": ["#3FA875", "#C28E2C", "#9A80DE", "#E0604C", "#6E7382", "#4A86F0"]}
PAYS = {"AT": "Autriche", "BE": "Belgique", "BG": "Bulgarie", "CY": "Chypre", "CZ": "Tchéquie", "DE": "Allemagne",
        "DK": "Danemark", "EE": "Estonie", "EL": "Grèce", "ES": "Espagne", "FI": "Finlande", "FR": "France",
        "HR": "Croatie", "HU": "Hongrie", "IE": "Irlande", "IT": "Italie", "LT": "Lituanie", "LU": "Luxembourg",
        "LV": "Lettonie", "MT": "Malte", "NL": "Pays-Bas", "PL": "Pologne", "PT": "Portugal", "RO": "Roumanie",
        "SE": "Suède", "SI": "Slovénie", "SK": "Slovaquie"}
TO_GROUP = {s: g for g, (ss, _) in GROUPS.items() for s in ss}


def _color():
    return alt.Color("statut:N", scale=alt.Scale(domain=list(GROUPS), range=PALETTE[ui.mode()]),
                     sort=list(GROUPS), legend=alt.Legend(orient="bottom", title=None, columns=3, labelLimit=260))


def _stack(df: pd.DataFrame, by: str, title_by: str, sort=None, height=None):
    """Barres empilées à 100 % de la contribution, par statut (sans double axe ; table équivalente en dessous)."""
    d = df.groupby([by, "statut"], as_index=False).eur.sum()
    d["part"] = d.eur / d.groupby(by).eur.transform("sum")
    d["ordre"] = d.statut.map({g: i for i, g in enumerate(GROUPS)})
    d["montant"] = d.eur.map(ui.eur)
    ch = alt.Chart(d).mark_bar(stroke=ui.t("surface"), strokeWidth=1.5).encode(
        y=alt.Y(f"{by}:N", sort=sort, title=None, axis=alt.Axis(labelLimit=220, labelOverlap=False, ticks=False),
                scale=alt.Scale(paddingInner=0.25)),
        x=alt.X("part:Q", stack="normalize", title="Part de la contribution UE des entreprises",
                axis=alt.Axis(format="%", grid=False, tickCount=5)),
        color=_color(), order=alt.Order("ordre:Q"),
        tooltip=[alt.Tooltip(f"{by}:N", title=title_by), alt.Tooltip("statut:N", title="Statut"),
                 alt.Tooltip("part:Q", title="Part", format=".1%"), alt.Tooltip("montant:N", title="Montant")])
    # autosize « fit » : la hauteur totale inclut la légende (2 lignes) et l'axe ; on les ajoute aux lignes
    st.altair_chart(ch.properties(height=height or 34 * d[by].nunique() + 150), use_container_width=True)
    return d


def _base() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame] | None:
    ps, comp = data.q2("projects_summary"), data.q2("companies_summary")
    if ps.empty or comp.empty:
        return None
    parts = data.table("company_participations")
    parts = parts[parts.project_id.isin(set(ps.project_id))].drop(columns=["status"], errors="ignore")
    cp = parts.merge(ps[["project_id", "status", "signature_date", "programme"]], on="project_id")
    cp["statut"] = cp.status.map(TO_GROUP)
    cp["eur"] = cp.eu_contribution_eur.fillna(0)
    cp["annee"] = cp.signature_date.astype(str).str[:4]
    return ps, comp, cp


def companies():
    pic = st.query_params.get("entreprise")
    base = _base()
    if pic and base is not None and pic in set(base[1].pic.astype(str)):
        if st.button("Toutes les entreprises", icon=":material/arrow_back:", type="tertiary"):
            del st.query_params["entreprise"]
            st.rerun()
        _company_sheet(pic, *base)
        return
    ui.header("Entreprises financées",
              "Entreprises (participants de type PRC) établies dans l'UE-27 et financées par des projets signés en "
              "2024-2026. Pour chaque projet, on compare les priorités de son appel et celles que sert son activité.")
    if base is None:
        from .pages import companies as legacy
        return legacy()
    ps, comp, cp = base
    from ..matching.persons import mask
    comp = mask(comp)
    tot = comp.eu_contribution_eur.sum()
    al = (comp.share_activity_aligned.fillna(0) * comp.eu_contribution_eur).sum() / tot
    conc = cp[cp.status == "concordant"].eur.sum() / tot
    reo = cp[cp.status == "réorienté"].eur.sum() / tot
    ui.answers([
        (round(100 * al), " %", "de la contribution des entreprises va à des projets dont l'activité sert une "
         "priorité de la Commission", f"{ui.num(len(comp))} entreprises, {ui.eur(tot)}"),
        (round(100 * conc), " %", "va à des projets dont l'activité sert une priorité de leur propre appel",
         "statut « concordant »"),
        (round(100 * reo), " %", "va à des projets réorientés : l'activité sert d'autres priorités que l'appel",
         f"{ui.num(int((ps.status == 'réorienté').sum()))} projets"),
    ])
    vue = st.segmented_control("Vue", ["Entreprises", "Par pays", "Par année et programme"], default="Entreprises",
                               key="vue_ent", label_visibility="collapsed") or "Entreprises"
    if vue == "Entreprises":
        _company_list(comp)
    elif vue == "Par pays":
        st.caption("Répartition de la contribution UE des entreprises de chaque pays selon le statut de leurs projets.")
        cp = cp.assign(pays=cp.country.map(PAYS).fillna(cp.country))
        cc = cp.groupby("pays").eur.sum().sort_values(ascending=False)
        top = st.slider("Pays affichés (par contribution décroissante)", 5, len(cc), min(15, len(cc)), key="n_pays")
        sub = cp[cp.pays.isin(cc.index[:top])]
        d = _stack(sub, "pays", "Pays", sort=list(cc.index[:top]))
        with st.expander("Tableau"):
            t = d.pivot_table(index="pays", columns="statut", values="part").reindex(cc.index[:top])
            t.insert(0, "contribution", cc.reindex(t.index).map(ui.eur))
            st.dataframe(t, use_container_width=True, column_config={
                c: st.column_config.NumberColumn(c, format="percent") for c in GROUPS})
    else:
        st.caption("Projets signés chaque année (2026 partiel) et par programme.")
        _stack(cp, "annee", "Année", sort=sorted(cp.annee.unique()))
        _stack(cp, "programme", "Programme")


def _company_list(comp: pd.DataFrame):
    c1, c2, c3 = st.columns([1, 1.6, 1.2])
    countries = c1.multiselect("Pays", sorted(comp.country.dropna().unique()), placeholder="UE-27")
    q = c2.text_input("Rechercher une entreprise", placeholder="nom ou PIC")
    prof = c3.multiselect("Profil", list(GROUPS), placeholder="Tous")
    v = comp.assign(profil=comp.profile.map(TO_GROUP))
    if countries:
        v = v[v.country.isin(countries)]
    if q:
        v = v[v.name.str.contains(q, case=False, na=False) | v.pic.astype(str).str.contains(q)]
    if prof:
        v = v[v.profil.isin(prof)]
    st.caption(f"{ui.num(len(v))} entreprises, {ui.eur(v.eu_contribution_eur.sum())}. Sélectionner une ligne pour "
               "ouvrir la fiche. Les entrepreneurs individuels enregistrés sous leur propre nom apparaissent sous "
               "leur PIC.")
    show = v.sort_values("eu_contribution_eur", ascending=False)[
        ["pic", "name", "country", "sme", "n_projects", "eu_contribution_eur", "share_activity_aligned",
         "share_concordant", "profil"]]
    ev = st.dataframe(show, hide_index=True, use_container_width=True, height=520, on_select="rerun",
                      selection_mode="single-row", key="comp_table", column_config={
                          "pic": "PIC", "name": st.column_config.TextColumn("Entreprise", width="large"),
                          "country": "Pays", "sme": st.column_config.CheckboxColumn("PME"),
                          "n_projects": "Projets",
                          "eu_contribution_eur": st.column_config.NumberColumn("Contribution UE (€)",
                                                                               format="localized"),
                          "share_activity_aligned": st.column_config.ProgressColumn(
                              "Activité alignée", min_value=0, max_value=1, format="percent",
                              help="Part de la contribution dont les projets servent au moins une priorité, d'après "
                                   "leur description"),
                          "share_concordant": st.column_config.ProgressColumn(
                              "Concordante", min_value=0, max_value=1, format="percent",
                              help="Part où l'activité sert une priorité de l'appel d'origine"),
                          "profil": "Profil dominant"})
    rows = ev.selection.rows if ev and ev.selection else []
    if rows:
        st.query_params["entreprise"] = str(show.iloc[rows[0]].pic)
        st.rerun()


def _company_sheet(pic: str, ps: pd.DataFrame, comp: pd.DataFrame, cp: pd.DataFrame):
    from ..matching.persons import mask
    tax = data.taxonomy()
    pmap = {p["priority_id"]: p for p in tax["priorities"]}
    c = mask(comp[comp.pic.astype(str) == pic]).iloc[0]
    st.title(c["name"], anchor=False)
    ui.meta([("PIC", pic), ("Pays", c.country), ("PME", "oui" if c.sme is True else ("non" if c.sme is False else "")),
             ("Projets 2024-2026", ui.num(int(c.n_projects))), ("Contribution UE", ui.eur(c.eu_contribution_eur)),
             ("Activité alignée", f"{100 * (c.share_activity_aligned or 0):.0f} %".replace(".", ",")),
             ("Profil", TO_GROUP.get(c.profile, c.profile))])
    mine = cp[cp.pic.astype(str) == pic]
    pj = ps[ps.project_id.isin(set(mine.project_id))].merge(
        mine.groupby("project_id").eur.sum().rename("part_eur"), on="project_id")
    pj["statut"] = pj.status.map(TO_GROUP)

    cpr = data.q2("company_priorities")
    cpr = cpr[cpr.pic.astype(str) == pic]
    if not cpr.empty:
        st.subheader("Priorités servies : appel et activité", anchor=False)
        st.caption("Contribution de l'entreprise rattachée à chaque priorité, selon l'appel d'origine et selon "
                   "l'activité décrite (montant réparti à parts égales entre les priorités d'un projet).")
        d = cpr.assign(priorite=cpr.priority_id.map(lambda p: f"{p} {pmap[p]['name_fr']}"),
                       montant=cpr.eur.map(ui.eur))
        order = d[d.signal == "activité"].sort_values("eur", ascending=False).priorite.tolist()
        order += [x for x in d.sort_values("eur", ascending=False).priorite if x not in order]
        d = d[d.priorite.isin(order[:12])]
        ch = alt.Chart(d).mark_bar(cornerRadiusEnd=3, height=9).encode(
            y=alt.Y("priorite:N", sort=order, title=None, axis=alt.Axis(labelLimit=320)),
            yOffset=alt.YOffset("signal:N", sort=["appel", "activité"]),
            x=alt.X("eur:Q", title="Contribution attribuée", axis=alt.Axis(
                grid=False, tickCount=6,
                labelExpr="replace(format(datum.value / 1e6, '.1f'), '.', ',') + ' M€'")),
            color=alt.Color("signal:N", scale=alt.Scale(domain=["appel", "activité"],
                                                        range=[ui.t("journal"), PALETTE[ui.mode()][0]]),
                            legend=alt.Legend(orient="bottom", title=None)),
            tooltip=["priorite:N", "signal:N", alt.Tooltip("montant:N", title="Montant"),
                     alt.Tooltip("n_projects:Q", title="Projets")])
        st.altair_chart(ch.properties(height=34 * d.priorite.nunique() + 120), use_container_width=True)

    st.subheader("Projets", anchor=False)
    act = data.q2("activity_links")
    for r in pj.sort_values("part_eur", ascending=False).itertuples():
        call = ", ".join(f"{p} {pmap[p]['name_fr']}" for p in r.call_priorities) or "aucune priorité"
        actp = ", ".join(f"{p} {pmap[p]['name_fr']}" for p in r.activity_priorities) or "aucune priorité"
        with st.expander(f"{r.acronym or r.project_id} · {r.statut} · {ui.eur(r.part_eur)}"):
            st.markdown(f"**{escape(str(r.title))}**  \n{r.programme}, appel `{r.topic_id}`, signé le "
                        f"{r.signature_date}. [Fiche du projet]({r.url})")
            st.markdown(f"- Priorités de l'appel : {call}\n- Priorités de l'activité : {actp}")
            ev = act[(act.project_id == r.project_id) & (act.category != "non décliné")].sort_values(
                "score", ascending=False).head(3)
            for e in ev.itertuples():
                ui.evidence_pair(
                    {"quote": e.priority_quote or "", "who": "Commission européenne",
                     "source": e.priority_doc or "", "url": e.priority_doc_url} if e.priority_quote else None,
                    {"quote": e.project_quote, "who": f"Projet {r.acronym or r.project_id}",
                     "source": "description du projet", "url": r.url},
                    {"label": f"{e.category} ({e.score:.1f})".replace(".", ","),
                     "kind": "linked" if e.category == "décliné" else "partial",
                     "why": f"{e.priority_id} {e.priority_name_fr} : {e.justification}"})


# --------------------------------------------------------------------------- questions
EXAMPLES = [
    "Quelles priorités reçoivent le plus de contribution d'entreprises selon leur activité ?",
    "Combien d'appels 2024-2026 ne déclinent aucune priorité, par programme ?",
    "Quelles entreprises allemandes reçoivent le plus pour des projets réorientés ?",
    "Quelles priorités déclarées n'ont aucun appel « décliné » en 2024-2026 ?",
]


@st.cache_data(show_spinner=False, max_entries=200)
def _ask(question: str) -> dict:
    from ..ask import ask
    return ask(question)


def questions():
    ui.header("Poser une question",
              "La question est traduite en une requête sur les résultats figés (Q1 et Q2) ; la réponse est rédigée à "
              "partir du seul résultat, et tout nombre absent du résultat la fait rejeter. Requête et tableau restent "
              "visibles.")
    if data.q2_dir() is None:
        ui.waiting("Résultats Q2 pas encore produits", "Les questions portent sur Q1 et Q2 validés.")
        return
    st.caption("Exemples")
    cols = st.columns(2)
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 2].button(ex, key=f"ex{i}", type="tertiary", icon=":material/subdirectory_arrow_right:"):
            st.session_state["q"] = ex
    with st.form("ask", border=False):
        q = st.text_area("Votre question", key="q", height=80,
                         placeholder="ex. Quelle part du budget des appels LIFE décline la priorité P42 ?")
        go = st.form_submit_button("Poser la question", type="primary", icon=":material/search:")
    if not (go and q.strip()):
        return
    with st.spinner("Traduction en requête, exécution, rédaction…"):
        try:
            res = _ask(q.strip())
        except Exception as e:                            # relais indisponible, limite d'usage…
            st.error(f"La question n'a pas pu être traitée : {e}. Réessayer dans quelques minutes.")
            return
    if res["reponse"]:
        st.success(res["reponse"], icon=":material/verified:")
        st.caption("Chaque nombre de la réponse a été retrouvé dans le résultat de la requête.")
    elif res["erreur"]:
        st.warning(res["erreur"], icon=":material/warning:")
    df = res["result"]
    if not df.empty:
        cfg = {c: st.column_config.LinkColumn(c, display_text="ouvrir") for c in df.columns
               if c.startswith("url") or c.startswith("source")}
        st.dataframe(df, hide_index=True, use_container_width=True, column_config=cfg)
        st.download_button("Télécharger le résultat (CSV)", df.to_csv(index=False).encode("utf-8-sig"),
                           "resultat.csv", "text/csv", icon=":material/download:")
    if res["sql"]:
        with st.expander("Requête exécutée"):
            st.code(res["sql"], language="sql")
            if res.get("explication"):
                st.caption(res["explication"])
