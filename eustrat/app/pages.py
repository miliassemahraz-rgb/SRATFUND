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
def _q1_state() -> dict | None:
    """Résultats Q1 joints aux noms de programmes ; None tant que Q1 n'a pas tourné."""
    links, cs, ps = data.q1("links"), data.q1("calls_summary"), data.q1("priorities_summary")
    if links.empty or cs.empty:
        return None
    meta = data.q1_meta()
    calls = _calls()
    analysed = meta.get("calls_analysed", cs.topic_id.nunique())
    total = int(calls.has_text.sum()) if "has_text" in calls else len(calls)
    for d in (links, cs):
        d["programme_nom"] = d.programme.map(data.PROGRAMME_NAMES).fillna(d.programme)
    return {"links": links, "cs": cs, "ps": ps, "meta": meta, "analysed": analysed, "total": total,
            "partial_run": analysed < total}


def _provisional(q: dict):
    if q["partial_run"]:
        ui.waiting(f"Résultats provisoires : {ui.num(q['analysed'])} appels analysés sur {ui.num(q['total'])}",
                   "Le rapprochement complet est en cours. Les chiffres de cette page portent sur les appels déjà "
                   "analysés et changeront à la fin de l'exécution.")


def overview():
    ui.header("Stratégie de la Commission et financements européens",
              "Les priorités politiques de la Commission (2024-2026) face aux appels à propositions de cinq "
              "programmes, puis aux entreprises financées. Chaque lien renvoie à ses deux citations.")
    calls = _calls()
    if calls.empty:
        ui.waiting("Les appels ne sont pas encore collectés",
                   "Lancer « python -m eustrat ingest ». Les chiffres apparaîtront ici à la fin de la collecte.")
        ui.track(data.milestones())
        return
    q = _q1_state()
    if q is None:
        _overview_budget_lead(calls)
        ui.waiting("Rapprochement priorités-appels en cours (J2)",
                   "Chaque appel est comparé aux priorités de la taxonomie validée. Chaque lien sera accompagné de "
                   "sa citation de la Commission, de sa citation de l'appel, d'un verdict et d'un indice de confiance.")
    else:
        _overview_q1(q)
    st.subheader("Budget indicatif des appels, par programme et par année d'ouverture", anchor=False)
    _matrix(calls)
    from ..sources.ft import envelope_total  # noqa: F401
    ui.html(f'<p class="es-note">Budget annoncé dans la fiche de chaque appel. {ui.num(int(calls[calls.window == "2024-2026"].budget_shared.sum()))} '
            f'appels de 2024-2026 partagent une enveloppe commune avec d\'autres appels : l\'enveloppe est comptée '
            f'une seule fois dans les totaux (H-19). 2023 est le groupe témoin (H-06).</p>')
    st.subheader("Avancement", anchor=False)
    ui.track(data.milestones())


def _overview_budget_lead(calls):
    from ..sources.ft import envelope_total
    cur = calls[calls.window == "2024-2026"]
    ui.html(f'<p class="es-lead">De 2024 à 2026, la Commission a ouvert <span class="n">{ui.num(len(cur))}</span> '
            f'appels dans les cinq programmes étudiés, pour un budget indicatif de '
            f'<span class="n">{ui.eur(envelope_total(cur))}</span>. Reste à savoir lesquelles de ses priorités ces '
            f'appels servent.</p>')


def _overview_q1(q: dict):
    cs, ps, links = q["cs"], q["ps"], q["links"]
    cur, ctl = cs[cs.window == "2024-2026"], cs[cs.window == "témoin 2023"]
    n_pri, covered = len(ps), int(ps.covered.sum())
    orph = cur.orphan.mean() if len(cur) else 0
    orph_ctl = ctl.orphan.mean() if len(ctl) else None
    from ..sources.ft import envelope_total
    calls = _calls("2024-2026")
    analysed = calls[calls.topic_id.isin(set(cur.topic_id))]
    linked_ids = set(cur[~cur.orphan].topic_id)
    tot = envelope_total(analysed) or 1
    share_budget = envelope_total(analysed[analysed.topic_id.isin(linked_ids)]) / tot
    ui.answers([
        (covered, f"/{n_pri}", "priorités de la Commission sont déclinées par au moins un appel de 2024-2026.",
         f"{n_pri - covered} n'en ont aucun : ce sont les écarts entre discours et appels."),
        (round(100 * orph), " %", "des appels de 2024-2026 ne relèvent d'aucune priorité déclarée.",
         (f"Témoin 2023 : {_pct(orph_ctl)}." if orph_ctl is not None else "")),
        (round(100 * share_budget), " %", "du budget indicatif des appels va à des appels liés à au moins une "
         "priorité.", f"Sur {ui.eur(tot)} d'appels analysés, enveloppes communes comptées une fois."),
    ])
    _provisional(q)
    st.subheader("Appels qui déclinent une priorité, par domaine et par programme", anchor=False)
    st.caption("Nombre d'appels 2024-2026 classés « décliné » pour au moins une priorité du domaine. "
               "Cliquer une case pour voir les priorités concernées.")
    sel = _q1_matrix(q)
    if sel:
        _cell_detail(q, *sel)
    _gaps(q)
    _network(q)


def _network(q: dict):
    st.subheader("Réseau des corrélations", anchor=False)
    st.caption("Domaines et priorités de la Commission (bleu), programmes et appels (ambre), écarts (violet). "
               "Ce qui flotte seul n'est relié à rien : priorité sans appel « décliné » ou appel orphelin. "
               "Faire glisser pour tourner, molette pour zoomer, cliquer un nœud pour sa fiche.")
    c1, c2 = st.columns([1, 1.4])
    detail = c1.segmented_control("Niveau de détail", ["Synthèse", "Chaque appel"], default="Synthèse",
                                  key="net_detail")
    doms = q["ps"].drop_duplicates("domain_fr").domain_fr.tolist()
    dom = c2.selectbox("Domaine", ["Tous les domaines"] + doms, key="net_dom")
    g = graph_data(q, detail == "Chaque appel", None if dom == "Tous les domaines" else dom)
    from pathlib import Path
    import json
    tpl = (Path(__file__).parent / "graph3d.html").read_text(encoding="utf-8")
    hint = ("Épaisseur d'un lien priorité-programme : nombre d'appels « décliné ». Taille d'une priorité : "
            "nombre d'engagements de la Commission." if detail != "Chaque appel" else
            "Chaque petit point est un appel 2024-2026, relié à son programme et aux priorités qu'il décline.")
    html = (tpl.replace("__DATA__", json.dumps(g, ensure_ascii=False)).replace("__HINT__", hint)
            .replace("__CHARGE__", "-60" if detail == "Chaque appel" else "-140")
            .replace("__DIST__", "1500" if detail == "Chaque appel" else "1150"))
    import streamlit.components.v1 as components
    components.html(html, height=640)
    with st.expander("Voir les liens en tableau"):
        rows = [{"De": next(n["label"] for n in g["nodes"] if n["id"] == l["source"]),
                 "Vers": next(n["label"] for n in g["nodes"] if n["id"] == l["target"]),
                 "Appels « décliné »": l.get("n", "")} for l in g["links"] if l["kind"] == "flow"]
        st.dataframe(pd.DataFrame(rows).sort_values("Appels « décliné »", ascending=False) if rows else pd.DataFrame(),
                     hide_index=True, use_container_width=True)


def graph_data(q: dict, per_call: bool, domain: str | None) -> dict:
    """Nœuds et liens du réseau 3D, calculés depuis les liens Q1 (2024-2026, catégorie « décliné »)."""
    links, ps = q["links"], q["ps"]
    tax = data.taxonomy() or {}
    pri = {p["priority_id"]: p for p in tax.get("priorities", [])}
    d = links[(links.window == "2024-2026") & (links.category == "décliné")]
    ps = ps if domain is None else ps[ps.domain_fr == domain]
    d = d[d.priority_id.isin(set(ps.priority_id))]
    nodes, edges = [], []
    for dom_name, g in ps.groupby("domain_fr", sort=False):
        nodes.append({"id": f"D:{dom_name}", "label": dom_name, "group": "com", "val": 26, "kind": "Domaine",
                      "stats": [["Priorités", len(g)], ["Couvertes", int(g.covered.sum())]]})
    for r in ps.itertuples():
        p = pri.get(r.priority_id, {})
        nodes.append({"id": r.priority_id, "label": f"{r.priority_id} {r.name_fr}", "kind": "Priorité",
                      "group": "com" if r.covered else "gap", "val": 2 + (p.get("n_commitments", 0) ** 0.5) / 3,
                      "stats": [["Engagements", p.get("n_commitments", 0)], ["Appels « décliné »", r.n_calls_declined],
                                ["Partiels", r.n_calls_partial], ["Budget pondéré", ui.eur(r.budget_weighted_eur)]],
                      "href": f"priorites?priorite={r.priority_id}", "cta": "Ouvrir la fiche de la priorité"})
        edges.append({"source": f"D:{r.domain_fr}", "target": r.priority_id, "kind": "tax", "w": 0.6})
    progs = sorted(set(links[links.window == "2024-2026"].programme_nom))
    cs = q["cs"][q["cs"].window == "2024-2026"].copy()
    cs["programme_nom"] = cs.programme.map(data.PROGRAMME_NAMES).fillna(cs.programme)
    for pn in progs:
        c = cs[cs.programme_nom == pn]
        nodes.append({"id": f"F:{pn}", "label": pn, "group": "fin", "val": 30, "kind": "Programme",
                      "stats": [["Appels analysés", len(c)], ["Orphelins", int(c.orphan.sum())]]})
    if not per_call:
        for (pid, pn), n in d.groupby(["priority_id", "programme_nom"]).topic_id.nunique().items():
            edges.append({"source": pid, "target": f"F:{pn}", "kind": "flow", "n": int(n), "w": 0.4 + n ** 0.5 / 2})
        orph = cs[cs.orphan] if domain is None else cs.iloc[0:0]
        for r in orph.itertuples():      # appels orphelins : points violets rattachés à leur seul programme
            nodes.append({"id": r.topic_id, "label": f"{r.topic_id} (orphelin)", "group": "gap", "val": 1,
                          "kind": "Appel orphelin", "stats": [["Programme", r.programme_nom]],
                          "href": f"appels?appel={r.topic_id}", "cta": "Ouvrir la fiche de l'appel"})
            edges.append({"source": r.topic_id, "target": f"F:{r.programme_nom}", "kind": "gap", "w": 0})
    else:
        keep = set(d.topic_id) | (set(cs[cs.orphan].topic_id) if domain is None else set())
        titles = dict(zip(links.topic_id, links.title))
        for r in cs[cs.topic_id.isin(keep)].itertuples():
            nodes.append({"id": r.topic_id, "label": f"{r.topic_id} {titles.get(r.topic_id, '')}"[:140],
                          "group": "gap" if r.orphan else "fin", "val": 1.2,
                          "kind": "Appel orphelin" if r.orphan else "Appel",
                          "stats": [["Programme", r.programme_nom], ["Budget", ui.eur(r.budget_eur)]],
                          "href": f"appels?appel={r.topic_id}", "cta": "Ouvrir la fiche de l'appel"})
            edges.append({"source": r.topic_id, "target": f"F:{r.programme_nom}", "kind": "gap" if r.orphan else "fin",
                          "w": 0})
        for r in d.drop_duplicates(["priority_id", "topic_id"]).itertuples():
            edges.append({"source": r.priority_id, "target": r.topic_id, "kind": "flow", "n": 1, "w": 0.3})
    ids = {n["id"] for n in nodes}
    return {"nodes": nodes, "links": [e for e in edges if e["source"] in ids and e["target"] in ids]}


def _pct(x: float) -> str:
    return f"{100 * x:.0f} %"


def _q1_matrix(q: dict):
    links = q["links"]
    cur = links[(links.window == "2024-2026") & (links.category == "décliné")]
    doms = q["ps"].drop_duplicates("domain_fr").domain_fr.tolist()
    progs = [data.PROGRAMME_NAMES.get(p, p) for p in data.EU_PROGRAMMES
             if data.PROGRAMME_NAMES.get(p, p) in set(_calls().programme_nom)]
    cnt = cur.groupby(["domain_fr", "programme_nom"]).topic_id.nunique()
    part = links[(links.window == "2024-2026") & (links.category == "partiellement décliné")] \
        .groupby(["domain_fr", "programme_nom"]).topic_id.nunique()
    g = pd.DataFrame([{"domaine": d, "programme": data.PROGRAMME_SHORT.get(p, p), "programme_nom": p,
                       "appels": int(cnt.get((d, p), 0)),
                       "partiels": int(part.get((d, p), 0))} for d in doms for p in progs])
    order = g.groupby("domaine").appels.sum().sort_values(ascending=False).index.tolist()
    pcols = g.groupby("programme").appels.sum().sort_values(ascending=False).index.tolist()
    dark = ui.mode() == "dark"
    ramp = RAMP_DARK if dark else RAMP_LIGHT
    top = g.appels.max() or 1
    g["fort"] = g.appels / top > 0.45
    g["libellé"] = g.appels.map(lambda n: str(n) if n else "·")
    pick = alt.selection_point(name="case", fields=["domaine", "programme"], on="click", clear="dblclick",
                              empty=False)
    base = alt.Chart(g).encode(
        x=alt.X("programme:N", sort=pcols, title=None,
                axis=alt.Axis(labelAngle=0, orient="top", domain=False, ticks=False, labelPadding=8, labelLimit=120,
                              labelAlign="center", labelOverlap=False, labelBound=False)),
        y=alt.Y("domaine:N", sort=order, title=None,
                axis=alt.Axis(domain=False, ticks=False, labelPadding=10, labelLimit=300)),
        tooltip=[alt.Tooltip("domaine:N", title="Domaine"), alt.Tooltip("programme:N", title="Programme"),
                 alt.Tooltip("appels:Q", title="Appels « décliné »"),
                 alt.Tooltip("partiels:Q", title="Appels « partiellement décliné »")])
    rect = base.transform_filter("datum.appels > 0").mark_rect(cornerRadius=4, cursor="pointer").encode(
        color=alt.Color("appels:Q", scale=alt.Scale(range=ramp[2:], domainMin=0), legend=None),
        stroke=alt.condition(pick, alt.value(ui.t("ink")), alt.value(ui.t("paper"))),
        strokeWidth=alt.condition(pick, alt.value(3), alt.value(2))).add_params(pick)
    on_strong = ui.t("paper") if dark else "#FFFFFF"
    g["couleur_texte"] = [on_strong if f else (ui.t("muted") if n == 0 else ui.t("ink"))
                          for f, n in zip(g.fort, g.appels)]
    text = base.mark_text(fontSize=13, baseline="middle").encode(text="libellé:N",
                                                                 color=alt.Color("couleur_texte:N", legend=None,
                                                                     scale=alt.Scale(domain=sorted(set(g.couleur_texte)),
                                                                                     range=sorted(set(g.couleur_texte)))))
    chart = (rect + text).properties(height=34 * len(order)) \
        .configure_view(stroke=None) \
        .configure_axis(labelFont="Instrument Sans", labelFontSize=13, labelColor=ui.t("ink"), grid=False) \
        .configure_text(font="Instrument Sans").configure(background="transparent")
    ev = st.altair_chart(chart, use_container_width=True, on_select="rerun", key="q1_matrix")
    cw = _calls("2024-2026")
    notext = [p for p, d in cw.groupby("programme_nom") if not d.has_text.any()]
    if notext:
        ui.html('<p class="es-note">' + " ; ".join(
            f"{_h(p)} : aucun des {len(cw[cw.programme_nom == p])} appels de 2024-2026 n'a de texte sur sa fiche "
            "(le contenu est dans le document d'appel en PDF), colonne vide faute d'analyse" for p in notext) + ".</p>")
    with st.expander("Voir le tableau"):
        piv = g.pivot_table(index="domaine", columns="programme", values="appels", aggfunc="sum") \
            .reindex(index=order, columns=pcols)
        st.dataframe(piv, use_container_width=True)
    pts = (ev.selection.get("case") if ev and ev.selection else None) or []
    if pts:
        return pts[0]["domaine"], dict(zip(g.programme, g.programme_nom))[pts[0]["programme"]]
    return None


def _cell_detail(q: dict, domaine: str, programme: str):
    links = q["links"]
    l = links[(links.domain_fr == domaine) & (links.programme_nom == programme) & (links.window == "2024-2026")
              & (links.category != "non décliné")]
    st.markdown(f"**{domaine} × {programme}**")
    if l.empty:
        st.caption("Aucun appel de ce programme ne décline une priorité de ce domaine.")
        return
    g = l.groupby(["priority_id", "priority_name_fr"]).agg(
        declines=("category", lambda c: int((c == "décliné").sum())),
        partiels=("category", lambda c: int((c == "partiellement décliné").sum()))).reset_index() \
        .sort_values(["declines", "partiels"], ascending=False)
    rows = "".join(f'<tr><td><a href="priorites?priorite={r.priority_id}" target="_self">{r.priority_id} '
                   f'{_h(r.priority_name_fr)}</a></td><td class="n">{r.declines}</td><td class="n">{r.partiels}</td></tr>'
                   for r in g.itertuples())
    ui.html('<table class="es-table"><thead><tr><th>Priorité</th><th class="n">Appels « décliné »</th>'
            f'<th class="n">« Partiellement »</th></tr></thead><tbody>{rows}</tbody></table>')


def _h(s) -> str:
    from html import escape
    return escape(str(s))


def _gaps(q: dict):
    st.subheader("Écarts entre discours et appels", anchor=False)
    ps, cs = q["ps"], q["cs"]
    tax = data.taxonomy() or {}
    weight = {p["priority_id"]: (p.get("n_commitments", 0), p.get("n_documents", 0)) for p in tax.get("priorities", [])}
    c1, c2 = st.columns([1.25, 1], gap="large")
    with c1:
        st.markdown("**Priorités déclarées sans appel « décliné »**")
        st.caption("Classées par place dans le discours (nombre d'engagements de la Commission qui s'y rattachent).")
        un = ps[~ps.covered].copy()
        un["eng"] = un.priority_id.map(lambda p: weight.get(p, (0, 0))[0])
        un["docs"] = un.priority_id.map(lambda p: weight.get(p, (0, 0))[1])
        un = un.sort_values("eng", ascending=False).head(12)
        rows = "".join(f'<tr><td><a href="priorites?priorite={r.priority_id}" target="_self">{r.priority_id} '
                       f'{_h(r.name_fr)}</a><div class="sub">{_h(r.domain_fr)}</div></td>'
                       f'<td class="n">{r.eng}</td><td class="n">{r.n_calls_partial}</td></tr>' for r in un.itertuples())
        ui.html('<table class="es-table"><thead><tr><th>Priorité</th><th class="n">Engagements</th>'
                f'<th class="n">Appels partiels</th></tr></thead><tbody>{rows}</tbody></table>')
        st.caption(f"{int((~ps.covered).sum())} priorités sur {len(ps)} sont dans ce cas ; liste complète dans "
                   "l'onglet Priorités.")
    with c2:
        st.markdown("**Appels orphelins, par programme**")
        st.caption("Part des appels sans aucune priorité « déclinée » ni « partiellement déclinée ».")
        cs = cs.assign(programme_nom=cs.programme.map(data.PROGRAMME_NAMES).fillna(cs.programme))
        rows = ""
        for prog, g in cs[cs.window == "2024-2026"].groupby("programme_nom"):
            c = cs[(cs.window == "témoin 2023") & (cs.programme_nom == prog)]
            rows += (f'<tr><td>{_h(prog)}</td><td class="n">{int(g.orphan.sum())} / {len(g)}</td>'
                     f'<td class="n">{_pct(g.orphan.mean())}</td>'
                     f'<td class="n muted">{_pct(c.orphan.mean()) if len(c) else "n.d."}</td></tr>')
        ui.html('<table class="es-table"><thead><tr><th>Programme</th><th class="n">Orphelins</th>'
                f'<th class="n">Part</th><th class="n">Témoin 2023</th></tr></thead><tbody>{rows}</tbody></table>')
        ui.html('<p class="es-note"><a href="appels?vue=orphelins" target="_self">Voir les appels orphelins</a></p>')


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
    tax = data.taxonomy()
    pid = st.query_params.get("priorite")
    if not (tax and pid in {p["priority_id"] for p in tax["priorities"]}):
        ui.header("Priorités de la Commission",
                  "Priorités extraites des textes de la Commission (orientations politiques, programmes de travail, "
                  "discours sur l'état de l'Union, communications), et appels qui les déclinent.")
    if not tax:
        ui.waiting("Taxonomie en cours de construction (J1)",
                   "Les engagements sont extraits des textes du corpus ; la taxonomie sera ensuite soumise à votre "
                   "validation.")
        return
    pmap = {p["priority_id"]: p for p in tax["priorities"]}
    q = _q1_state()
    if pid in pmap:
        if st.button("Toutes les priorités", icon=":material/arrow_back:", type="tertiary"):
            del st.query_params["priorite"]
            st.rerun()
        _priority_sheet(pmap[pid], q)
        return
    if q is None:
        _taxonomy(tax)
        return
    _provisional(q)
    pr = pd.DataFrame(tax["priorities"])[["priority_id", "domain_fr", "name_fr", "name_en", "description_en",
                                          "n_commitments", "n_documents"]]
    pr = pr.merge(q["ps"][["priority_id", "n_calls_declined", "n_calls_partial", "budget_weighted_eur", "covered"]],
                  on="priority_id", how="left")
    c1, c2, c3 = st.columns([1.4, 1.2, 1])
    doms = c1.multiselect("Domaine", pr.domain_fr.drop_duplicates().tolist(), placeholder="Tous")
    text = c2.text_input("Rechercher", placeholder="ex. hydrogène, compétitivité, défense")
    vue = c3.segmented_control("Appels", ["Toutes", "Avec appels", "Sans appel"], default="Toutes")
    v = pr
    if doms:
        v = v[v.domain_fr.isin(doms)]
    if text:
        v = v[v.name_fr.str.contains(text, case=False, na=False) | v.name_en.str.contains(text, case=False, na=False)
              | v.description_en.str.contains(text, case=False, na=False)]
    if vue == "Avec appels":
        v = v[v.covered.fillna(False)]
    elif vue == "Sans appel":
        v = v[~v.covered.fillna(False)]
    st.caption(f"{len(v)} priorités sur {len(pr)}. Sélectionner une ligne pour ouvrir la fiche de la priorité.")
    show = v[["priority_id", "name_fr", "domain_fr", "n_commitments", "n_calls_declined", "n_calls_partial",
              "budget_weighted_eur"]].sort_values(["n_calls_declined", "n_commitments"], ascending=False)
    top = max(1, int(pr.n_calls_declined.max() or 1))
    ev = st.dataframe(show, hide_index=True, use_container_width=True, on_select="rerun",
                      selection_mode="single-row", height=520, key="pri_table",
                      column_config={
                          "priority_id": st.column_config.TextColumn("Id", width="small"),
                          "name_fr": st.column_config.TextColumn("Priorité", width="medium"),
                          "domain_fr": st.column_config.TextColumn("Domaine", width="small"),
                          "n_commitments": st.column_config.NumberColumn("Engagements", width="small", help="Engagements de la Commission rattachés à la priorité"),
                          "n_calls_declined": st.column_config.ProgressColumn("Appels « décliné »", format="%d",
                                                                              min_value=0, max_value=top),
                          "n_calls_partial": st.column_config.NumberColumn("Partiels"),
                          "budget_weighted_eur": st.column_config.NumberColumn(
                              "Budget pondéré (€)", format="localized",
                              help="Budget des appels réparti entre leurs priorités au prorata des scores")})
    rows = ev.selection.rows if ev and ev.selection else []
    if rows:
        st.query_params["priorite"] = show.iloc[rows[0]].priority_id
        st.rerun()


def _priority_sheet(p: dict, q: dict | None):
    from html import escape
    st.title(f"{p['priority_id']} {p['name_fr']}", anchor=False)
    ui.html(f'<p class="es-intro">{escape(p["name_en"])} : {escape(p["description_en"])}</p>')
    ps = q["ps"].set_index("priority_id").loc[p["priority_id"]] if q is not None else None
    ui.meta([("Domaine", p.get("domain_fr", "")), ("Engagements", ui.num(p.get("n_commitments", 0))),
             ("Documents", ui.num(p.get("n_documents", 0))), ("Première mention", str(p.get("first_declared", ""))),
             ("Appels « décliné »", ui.num(int(ps.n_calls_declined)) if ps is not None else ""),
             ("Partiels", ui.num(int(ps.n_calls_partial)) if ps is not None else ""),
             ("Budget pondéré", ui.eur(ps.budget_weighted_eur) if ps is not None else "")])
    if q is not None:
        _provisional(q)
        d = q["links"]
        d = d[(d.priority_id == p["priority_id"]) & (d.category == "décliné")]
        by = d.groupby("opening_year").topic_id.nunique()
        ui.meta([(f"Appels « décliné » ouverts en {y}", ui.num(int(by.get(y, 0)))) for y in (2023, 2024, 2025, 2026)
                 if y != 2023] + [("Témoin 2023", ui.num(int(by.get(2023, 0))))])
    st.subheader("Ce que dit la Commission", anchor=False)
    for e in p.get("evidence", [])[:3]:
        url = escape(e.get("url") or "")
        src = escape(f'{e.get("doc_title", "")}, {e.get("date", "")}')
        ui.html(f'<div class="es-side" style="margin:.5rem 0;max-width:72ch"><blockquote>{escape(e["quote"])}</blockquote>'
                f'<div class="src"><a href="{url}" target="_blank" rel="noopener">{src}</a></div></div>')
    rest = p.get("evidence", [])[3:]
    if rest:
        with st.expander(f"{len(rest)} autres citations"):
            for e in rest:
                st.markdown(f"> {e['quote']}\n\n{e.get('doc_title', '')}, {e.get('date', '')}")
    st.subheader("Appels qui la déclinent", anchor=False)
    if q is None:
        ui.waiting("Rapprochement priorités-appels en cours (J2)",
                   "Les appels liés à cette priorité apparaîtront ici avec leurs citations.")
        return
    l = q["links"]
    l = l[(l.priority_id == p["priority_id"]) & (l.category != "non décliné")]
    win = st.segmented_control("Période", ["2024-2026", "témoin 2023"], default="2024-2026", key="pri_win")
    if win:
        l = l[l.window == win]
    if l.empty:
        ui.waiting("Aucun appel ne décline cette priorité",
                   "Parmi les appels analysés, aucun n'atteint le seuil « partiellement décliné » pour cette "
                   "priorité. C'est un écart entre le discours et les appels, à lire avec la couverture de l'analyse.")
        return
    l = l.sort_values(["category", "score"], ascending=[True, False])
    st.caption(f"{len(l)} appels : {int((l.category == 'décliné').sum())} « décliné », "
               f"{int((l.category == 'partiellement décliné').sum())} « partiellement décliné ». "
               "Les dix premiers avec leurs deux citations, la liste complète dessous.")
    man = data.table("corpus_manifest")
    titles = dict(zip(man.doc_id, man.title)) if not man.empty else {}
    for r in l.head(10).itertuples():
        ui.html(f'<p class="es-pairhead"><a href="appels?appel={escape(r.topic_id)}" target="_self">'
                f'{escape(r.title)}</a><span>{escape(r.topic_id)}</span><span>{escape(r.programme_nom)}</span>'
                f'<span>{escape(str(r.opening_date))}</span></p>')
        ui.evidence_pair({"who": "Commission européenne", "quote": r.priority_quote,
                          "source": f"{titles.get(r.priority_doc, r.priority_doc)}, {r.priority_doc_date}",
                          "url": r.priority_doc_url},
                         {"who": "Texte de l'appel", "quote": r.call_quote,
                          **_call_source(r)},
                         {"label": r.category.capitalize(), "kind": "linked" if r.category == "décliné" else "partial",
                          "why": f"score {r.score:.2f}, confiance {r.confidence:.2f}"})
    st.dataframe(l[["topic_id", "title", "programme_nom", "opening_date", "category", "score", "confidence",
                    "budget_eur"]], hide_index=True, use_container_width=True,
                 column_config={"topic_id": "Appel", "title": st.column_config.TextColumn("Titre", width="large"),
                                "programme_nom": "Programme", "opening_date": "Ouverture", "category": "Catégorie",
                                "score": st.column_config.NumberColumn("Score", format="%.2f"),
                                "confidence": st.column_config.NumberColumn("Confiance", format="%.2f"),
                                "budget_eur": st.column_config.NumberColumn("Budget (€)", format="localized")})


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
    q = _q1_state()
    if q is not None:
        best = q["links"].sort_values("score", ascending=False).drop_duplicates("topic_id")
        verdict = q["cs"].set_index("topic_id")
        v_ = calls.topic_id.map(verdict.category).where(~calls.topic_id.map(verdict.orphan).fillna(False).astype(bool),
                                                         "orphelin")
        v_ = v_.fillna(pd.Series("non analysé", index=calls.index).where(calls.has_text, "sans texte"))
        calls = calls.assign(
            verdict=v_,
            priorite=calls.topic_id.map(dict(zip(best.topic_id, best.priority_id + " " + best.priority_name_fr))))
    c1, c2, c3 = st.columns([1.2, 1, 1.6])
    progs = c1.multiselect("Programme", sorted(calls.programme_nom.unique()), placeholder="Tous")
    window = c2.segmented_control("Période", ["2024-2026", "témoin 2023"], default="2024-2026")
    q_txt = c3.text_input("Rechercher dans le titre ou l'identifiant", placeholder="ex. hydrogène, CL5-2025")
    vue = None
    if q is not None:
        opts = ["Tous", "Liés à une priorité", "Orphelins"]
        pre = "Orphelins" if st.query_params.get("vue") == "orphelins" else "Tous"
        vue = st.segmented_control("Rapprochement", opts, default=pre, key="call_vue")
    v = calls
    if progs:
        v = v[v.programme_nom.isin(progs)]
    if window:
        v = v[v.window == window]
    if q_txt:
        v = v[v.title.str.contains(q_txt, case=False, na=False) | v.topic_id.str.contains(q_txt, case=False, na=False)]
    if vue == "Liés à une priorité":
        v = v[v.verdict.isin(["décliné", "partiellement décliné"])]
    elif vue == "Orphelins":
        v = v[v.verdict == "orphelin"]
    from ..sources.ft import envelope_total
    st.caption(f"{ui.num(len(v))} appels, budget indicatif {ui.eur(envelope_total(v))} (enveloppes communes "
               f"comptées une fois)")
    cols = ["topic_id", "title", "programme_nom", "opening_date", "budget_eur"] + \
        (["verdict", "priorite"] if q is not None else []) + ["url"]
    show = v[cols].sort_values("opening_date", ascending=False)
    if show.empty:
        ui.waiting("Aucun appel ne correspond à ces filtres",
                   "Élargir la période, le programme ou le rapprochement. Pendant une exécution partielle de Q1, "
                   "les appels pas encore analysés ne sont ni « liés » ni « orphelins ».")
        return
    ev = st.dataframe(show, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row",
                      height=360,
                      column_config={"topic_id": "Identifiant", "title": st.column_config.TextColumn("Titre", width="large"),
                                     "programme_nom": "Programme", "opening_date": "Ouverture",
                                     "budget_eur": st.column_config.NumberColumn("Budget (€)", format="localized"),
                                     "verdict": "Rapprochement",
                                     "priorite": st.column_config.TextColumn("Priorité la plus proche", width="medium"),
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
    call_side = {"who": "Texte de l'appel", "quote": sentence, **_call_source(r)}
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


def _call_source(r) -> dict:
    """Source de la citation de l'appel : la fiche du portail, ou le document d'appel PDF (H-20)."""
    src = getattr(r, "text_source", None)
    if not src:
        src = dict(zip(_calls().topic_id, _calls().get("text_source", pd.Series(dtype=str)))).get(r.topic_id)
    if src and src != "fiche":
        return {"source": f"{r.topic_id}, document d'appel (PDF)", "url": src}
    return {"source": f"{r.topic_id}, portail Funding & Tenders", "url": r.url}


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
    from ..matching.persons import mask
    comp = mask(comp)
    q2c = data.q2()
    if not q2c.empty:
        comp = comp.merge(q2c[["pic", "share_activity_aligned", "share_concordant", "profile"]].assign(
            pic=q2c.pic.astype(comp.pic.dtype)), on="pic", how="left")
    c1, c2 = st.columns([1, 2])
    countries = c1.multiselect("Pays", sorted(comp.country.dropna().unique()), placeholder="UE-27")
    q = c2.text_input("Rechercher une entreprise", placeholder="nom ou PIC")
    v = comp
    if countries:
        v = v[v.country.isin(countries)]
    if q:
        v = v[v.name.str.contains(q, case=False, na=False) | v.pic.astype(str).str.contains(q)]
    st.caption(f"{ui.num(len(v))} entreprises, {ui.eur(v.eu_contribution_eur.sum())} de contribution de l'UE. "
               "Les entrepreneurs individuels enregistrés sous leur propre nom apparaissent sous leur PIC.")
    meta = data.q2_meta()
    if not q2c.empty and not data.stamp(data.q2_dir()):
        st.info(("Essai sur un échantillon de projets : colonnes de priorités partielles. " if meta.get("sample")
                 else "") + "Rattachement aux priorités provisoire, en attente de validation (J3).", icon=":material/info:")
    st.dataframe(v.sort_values("eu_contribution_eur", ascending=False), hide_index=True, use_container_width=True,
                 column_config={"pic": "PIC", "name": st.column_config.TextColumn("Entreprise", width="large"),
                                "country": "Pays", "sme": st.column_config.CheckboxColumn("PME"),
                                "n_projects": "Projets",
                                "eu_contribution_eur": st.column_config.NumberColumn("Contribution UE (€)",
                                                                                     format="localized"),
                                "share_activity_aligned": st.column_config.ProgressColumn(
                                    "Activité alignée", help="Part de la contribution UE dont les projets servent au "
                                    "moins une priorité, d'après leur description", min_value=0, max_value=1,
                                    format="percent"),
                                "share_concordant": st.column_config.ProgressColumn(
                                    "Concordante", help="Part où l'activité sert une priorité de l'appel d'origine",
                                    min_value=0, max_value=1, format="percent"),
                                "profile": "Profil"})
    if q2c.empty:
        ui.waiting("Priorités financées par entreprise en cours de calcul (J3)",
                   "Chaque projet est rattaché aux priorités d'après sa description, puis comparé à son appel.")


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
    rc = (data.taxonomy() or {}).get("recount")
    if rc:
        st.info(f"{ui.num(rc['engagements_ajoutes'])} engagements ont été récupérés après la validation de la "
                "taxonomie (bogue des identifiants de passage entre crochets), dont "
                f"{ui.num(rc['ajoutes_rattaches'])} rattachés automatiquement à une priorité. Ils sont comptés "
                "dans les totaux mais restent à relire.")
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
