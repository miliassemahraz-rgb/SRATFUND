"""Composants visuels du tableau de bord.

Principe : la paire de preuves (citation de la Commission face à la citation de l'appel) est l'élément central ;
tout le reste reste sobre. Un chiffre affiché renvoie toujours à sa source ; un résultat absent est dit absent,
avec ce qui le débloquera.
"""
from __future__ import annotations

from html import escape

import streamlit as st

TOKENS = {
    "light": {"paper": "#F6F7F9", "surface": "#FFFFFF", "ink": "#1B2333", "muted": "#5A6275", "rule": "#D5D9E2",
              "journal": "#1F3A93", "journal_soft": "#E3E8F6", "linked": "#2E7D5B", "partial": "#9A6512",
              "orphan": "#6B5F92"},
    "dark": {"paper": "#12161F", "surface": "#1A202B", "ink": "#E6E9EF", "muted": "#9AA3B5", "rule": "#2C3445",
             "journal": "#8FA6E8", "journal_soft": "#1F2D55", "linked": "#6CC49A", "partial": "#E0A84A",
             "orphan": "#B2A6DA"},
}


def mode() -> str:
    try:
        return "dark" if st.context.theme.type == "dark" else "light"
    except Exception:
        return "light"


def t(name: str) -> str:
    return TOKENS[mode()][name]


def inject_css():
    k = TOKENS[mode()]
    st.markdown(f"""<style>
    :root {{ --ink:{k['ink']}; --muted:{k['muted']}; --rule:{k['rule']}; --journal:{k['journal']};
             --journal-soft:{k['journal_soft']}; --surface:{k['surface']}; --linked:{k['linked']};
             --partial:{k['partial']}; --orphan:{k['orphan']}; }}
    .block-container {{ max-width: 1180px; padding-top: 2.2rem; }}
    [data-testid="stMarkdownContainer"] p {{ max-width: 72ch; }}
    .es-intro {{ color: var(--muted); max-width: 64ch; margin: -.4rem 0 1.6rem; line-height: 1.55; }}
    .es-lead {{ font-family: 'Source Serif 4', Georgia, serif; font-size: clamp(1.35rem, 2.4vw, 1.85rem);
               line-height: 1.38; max-width: 34em; margin: .2rem 0 1.4rem; font-weight: 400; color: var(--ink); }}
    .es-lead .n {{ font-variant-numeric: lining-nums tabular-nums; }}
    .es-note {{ color: var(--muted); font-size: .9rem; line-height: 1.5; max-width: 70ch; }}

    /* Avancement : séquence réelle J0 → J5 */
    .es-track {{ display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 0; margin: .4rem 0 2rem;
                 border-top: 2px solid var(--rule); }}
    .es-step {{ padding: 1.05rem .8rem 0 0; position: relative; }}
    .es-step::before {{ content: ""; position: absolute; top: -7px; left: 0; width: 12px; height: 12px;
                        border-radius: 50%; background: var(--surface); border: 2px solid var(--rule); }}
    .es-step.fait::before {{ background: var(--journal); border-color: var(--journal); }}
    .es-step.encours::before, .es-step.avalider::before, .es-step.maquette::before {{ border-color: var(--journal); }}
    .es-step .c {{ font-weight: 600; font-size: .85rem; }}
    .es-step .nm {{ font-size: .88rem; line-height: 1.3; margin: .1rem 0 .25rem; }}
    .es-step .st {{ font-size: .8rem; color: var(--muted); }}
    @media (max-width: 760px) {{ .es-track {{ grid-template-columns: repeat(2, minmax(0, 1fr)); row-gap: 1.2rem; }} }}

    /* Paire de preuves */
    .es-pair {{ display: grid; grid-template-columns: minmax(0,1fr) 9.5rem minmax(0,1fr); gap: 1.1rem;
                align-items: start; margin: .6rem 0 1.4rem; }}
    .es-side {{ background: var(--surface); border: 1px solid var(--rule); border-radius: 4px; padding: 1rem 1.1rem; }}
    .es-side .who {{ font-size: .8rem; color: var(--muted); margin-bottom: .55rem; }}
    .es-side blockquote {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.04rem; line-height: 1.55;
                           margin: 0; padding: 0 0 0 .9rem; border-left: 3px solid var(--journal); color: var(--ink) !important; }}
    .es-side.call blockquote {{ border-left-color: var(--ink); }}
    .es-side .src {{ font-size: .8rem; color: var(--muted); margin-top: .7rem; }}
    .es-side .src a {{ color: var(--journal); }}
    .es-side.pending {{ background: transparent; border-style: dashed; }}
    .es-side.pending blockquote {{ border-left-style: dashed; color: var(--muted); font-style: normal;
                                   font-family: inherit; font-size: .92rem; }}
    .es-verdict {{ display: flex; flex-direction: column; justify-content: center; align-items: center;
                   text-align: center; gap: .35rem; font-size: .85rem; }}
    .es-verdict .v {{ font-weight: 600; padding: .25rem .6rem; border-radius: 4px; border: 1.5px solid currentColor; }}
    .es-verdict .v.linked {{ color: var(--linked); }} .es-verdict .v.partial {{ color: var(--partial); }}
    .es-verdict .v.none {{ color: var(--muted); border-style: dashed; }}
    .es-verdict .why {{ color: var(--muted); font-size: .78rem; line-height: 1.35; }}
    @media (max-width: 760px) {{ .es-pair {{ grid-template-columns: 1fr; }} .es-verdict {{ flex-direction: row; }} }}

    /* Bloc « en attente » */
    .es-wait {{ border: 1px dashed var(--rule); border-radius: 4px; padding: 1rem 1.1rem; margin: .4rem 0 1.2rem;
                max-width: 72ch; }}
    .es-wait .h {{ font-weight: 600; margin-bottom: .25rem; }}
    .es-wait .b {{ color: var(--muted); font-size: .92rem; line-height: 1.5; }}

    .es-meta {{ display: flex; flex-wrap: wrap; gap: .4rem 1.6rem; font-size: .88rem; color: var(--muted);
                margin: -.2rem 0 1.2rem; }}
    .es-meta b {{ color: var(--ink); font-weight: 600; }}
    .es-section h4 {{ font-family: 'Source Serif 4', Georgia, serif; }}
    .es-text {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.02rem; line-height: 1.6; max-width: 70ch;
                white-space: pre-wrap; }}
    /* Tableaux de lecture (écarts, détail d'une case) */
    .es-table {{ width: 100%; border-collapse: collapse; font-size: .9rem; margin: .2rem 0 .6rem; }}
    .es-table th {{ text-align: left; font-weight: 600; font-size: .8rem; color: var(--muted);
                    border-bottom: 1px solid var(--rule); padding: .35rem .5rem .35rem 0; }}
    .es-table td {{ border-bottom: 1px solid var(--rule); padding: .45rem .5rem .45rem 0; vertical-align: top;
                    line-height: 1.35; }}
    .es-table .n {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .es-table .muted, .es-table .sub {{ color: var(--muted); }}
    .es-table .sub {{ font-size: .8rem; margin-top: .1rem; }}
    .es-table a, .es-pairhead a, .es-note a {{ color: var(--journal); text-decoration-thickness: 1px;
                                             text-underline-offset: 3px; }}
    .es-pairhead {{ margin: 1.4rem 0 -.1rem; font-weight: 600; display: flex; flex-wrap: wrap; gap: .2rem 1rem;
                    align-items: baseline; }}
    .es-pairhead span {{ font-weight: 400; font-size: .82rem; color: var(--muted); }}
    /* Trois réponses : les chiffres montent une fois à l'ouverture (CSS seul) */
    @property --n {{ syntax: '<integer>'; inherits: false; initial-value: 0; }}
    .es-answers {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0; margin: .4rem 0 2rem;
                   border-top: 2px solid var(--ink); }}
    .es-answer {{ padding: 1rem 1.4rem 0 0; }}
    .es-answer + .es-answer {{ padding-left: 1.4rem; border-left: 1px solid var(--rule); }}
    .es-answer .big {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 3.4rem; line-height: 1;
                       font-weight: 600; color: var(--journal); font-variant-numeric: lining-nums tabular-nums;
                       letter-spacing: -0.02em; }}
    .es-answer .big .c {{ counter-reset: n var(--n); animation: es-count 1.4s cubic-bezier(.16, 1, .3, 1) both; }}
    .es-answer .big .c::after {{ content: counter(n); }}
    .es-answer .big .u {{ font-size: 1.5rem; color: var(--muted); font-weight: 400; margin-left: .1rem; }}
    .es-answer .s {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 1.08rem; line-height: 1.4;
                     margin: .55rem 0 .35rem; max-width: 30ch; }}
    .es-answer .d {{ color: var(--muted); font-size: .85rem; line-height: 1.45; max-width: 34ch; }}
    @keyframes es-count {{ from {{ --n: 0; }} }}
    @media (prefers-reduced-motion: reduce) {{ .es-answer .big .c {{ animation: none; }} }}
    @media (max-width: 760px) {{ .es-answers {{ grid-template-columns: 1fr; }}
        .es-answer + .es-answer {{ padding-left: 0; border-left: 0; border-top: 1px solid var(--rule); margin-top: 1rem; }} }}
    ::selection {{ background: var(--journal-soft); color: var(--ink); }}
    a:focus-visible, button:focus-visible {{ outline: 2px solid var(--journal); outline-offset: 2px; }}
    </style>""", unsafe_allow_html=True)


def header(title: str, intro: str | None = None):
    st.title(title, anchor=False)
    if intro:
        st.markdown(f'<p class="es-intro">{escape(intro)}</p>', unsafe_allow_html=True)


def html(s: str):
    st.markdown(s, unsafe_allow_html=True)


def waiting(title: str, body: str):
    html(f'<div class="es-wait" role="note"><div class="h">{escape(title)}</div>'
         f'<div class="b">{escape(body)}</div></div>')


def answers(items: list[tuple]):
    """Trois réponses chiffrées : (valeur entière, unité, phrase, détail). Le chiffre monte de 0 à sa valeur."""
    cells = "".join(
        f'<div class="es-answer"><div class="big" aria-label="{v}{escape(u)}"><span class="c" style="--n:{int(v)}" '
        f'aria-hidden="true"></span><span class="u">{escape(u)}</span></div><p class="s">{escape(s)}</p>'
        f'<div class="d">{escape(d)}</div></div>' for v, u, s, d in items)
    html(f'<div class="es-answers">{cells}</div>')


def track(steps: list[dict]):
    labels = {"fait": "Fait", "en cours": "En cours", "à valider": "À valider", "en attente": "En attente",
              "maquette": "Maquette"}
    cls = {"fait": "fait", "en cours": "encours", "à valider": "avalider", "en attente": "attente",
           "maquette": "maquette"}
    items = "".join(f'<li class="es-step {cls[s["state"]]}"><div class="c">{s["code"]}</div>'
                    f'<div class="nm">{escape(s["name"])}</div><div class="st">{labels[s["state"]]}</div></li>'
                    for s in steps)
    html(f'<ol class="es-track" aria-label="Avancement du projet" style="list-style:none;padding-left:0">{items}</ol>')


def meta(pairs: list[tuple[str, str]]):
    html('<div class="es-meta">' + "".join(f"<span>{escape(k)} <b>{escape(v)}</b></span>" for k, v in pairs if v)
         + "</div>")


def evidence_pair(commission: dict | None, call: dict, verdict: dict | None):
    """commission / call : {quote, who, source, url}. verdict : {label, kind (linked|partial|none), why}.
    Sans lien établi, le côté Commission et le verdict sont affichés en attente : rien n'est inventé."""
    def side(d, kind, pending=False):
        if pending:
            return (f'<div class="es-side {kind} pending"><div class="who">Commission européenne</div>'
                    f'<blockquote>{escape(d)}</blockquote></div>')
        src = escape(d.get("source", ""))
        if d.get("url"):
            src = f'<a href="{escape(d["url"])}" target="_blank" rel="noopener">{src}</a>'
        return (f'<div class="es-side {kind}"><div class="who">{escape(d["who"])}</div>'
                f'<blockquote>{escape(d["quote"])}</blockquote><div class="src">{src}</div></div>')

    left = side(commission, "commission") if commission else side(
        "La citation de la Commission qui justifie le lien apparaîtra ici après le rapprochement des priorités "
        "et des appels (J2).", "commission", pending=True)
    if verdict:
        v = (f'<div class="es-verdict"><span class="v {verdict["kind"]}">{escape(verdict["label"])}</span>'
             f'<span class="why">{escape(verdict.get("why", ""))}</span></div>')
    else:
        v = ('<div class="es-verdict"><span class="v none">Pas encore évalué</span>'
             '<span class="why">Verdict et confiance après J2</span></div>')
    html(f'<div class="es-pair">{left}{v}{side(call, "call")}</div>')


def eur(x: float | None) -> str:
    if x is None or x != x:
        return "non communiqué"
    if abs(x) >= 1e9:
        return f"{x / 1e9:,.2f}\u00a0Md€".replace(",", "\u202f").replace(".", ",")
    if abs(x) >= 1e6:
        return f"{x / 1e6:,.1f}\u00a0M€".replace(",", "\u202f").replace(".", ",")
    return f"{x:,.0f}\u00a0€".replace(",", "\u202f")


def num(x: int) -> str:
    return f"{x:,}".replace(",", "\u202f")
