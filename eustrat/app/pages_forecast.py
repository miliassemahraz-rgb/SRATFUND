"""Page « Prévisions et stratégie » (J6) : quelles priorités et quelles aides monteront (si le test sur le passé
l'autorise), et quelles entreprises un cabinet de conseil devrait viser en priorité.

Tout est lu dans results/forecast/<version> (rien n'est recalculé ici). La fiabilité mesurée sur le passé est
affichée avant les résultats, avec la mention obligatoire : un score n'établit pas de lien de cause à effet.
"""
from __future__ import annotations

import json
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

from ..forecast.causalite import MENTION_SCORE_VARIANTE
from ..forecast.causalite_variante import SUFFIXE, base_model
from ..forecast.coverage import (GROUP_NEW, HORS_PREVISION, MENTION_J7, NON_CLASSEE, NOT_PUBLISHED,
                                 below_all_folds_line, coverage_lines, position_remark, trend_label, COL_COUVERTURE)

RANGE_NOTE = ("Le bas de fourchette est nul : une priorité sur dix a perdu tout financement d'une année à l'autre dans "
              "le passé.")
from ..forecast.envelopes import remark
from . import data, ui
from .pages_q2 import PAYS

HORIZONS = {"2027-2028": "Court terme, 2027-2028 (testé sur le passé)",
            "2028-2034": "Moyen terme, 2028-2034 (non testé)"}
SEGMENTS = {"pme": "PME", "non_pme": "Grandes entreprises et ETI (non PME)", "ue13": "Entreprises de l'UE-13",
            "ue15": "Entreprises de l'UE-15", "nouvel_entrant": "Nouveaux entrants (aucun projet signé avant 2024)",
            "habitue": "Habitués (projet signé avant 2024)"}
QUADRANTS = ["priorité d'action", "à surveiller", "niche accessible", "secondaire", HORS_PREVISION]
QCOLORS = {"light": ["#1F8A5B", "#C08A1E", "#2A5FC0", "#9CA1AE", "#B8BCC6"], "dark": ["#3FA875", "#C28E2C", "#4A86F0", "#6E7382", "#555A68"]}
SIGNAL_LABELS = {"pol_n": "engagements récents", "pol_docs": "textes récents", "pol_pente": "rythme des annonces",
                 "pol_poids": "poids des textes", "aide_budget": "aides des 12 derniers mois",
                 "aide_croissance": "croissance des aides", "aide_ecart": "annonce peu financée",
                 "prog_budget": "appels déjà programmés", "mff_poids": "proposition de budget 2028-2034",
                 "eco": "contexte économique", "soc": "contexte social", "geo": "contexte géopolitique"}
CAUSE = ("Un score de prévision n'établit pas de lien de cause à effet ; sa fiabilité n'a pas été vérifiée par "
         "des humains.")


def _segment_label(s: str) -> str:
    return SEGMENTS.get(s) or f"Entreprises de {PAYS.get(s, s)}"


REFS = {"stabilite": "Stabilité (croissance nulle)", "prolongement": "Prolongement de la dernière croissance",
        "retour_moyenne": "Retour vers la moyenne"}
HIDDEN_MSG = ("Tendances et montants prévus non affichés : sur 2026, le modèle ne bat pas les prévisions naïves "
              "(stabilité, prolongement, retour vers la moyenne) sur les trois mesures. Restent le classement par "
              "aides actuelles, les appels programmés, les enveloppes 2028-2034, les segments et la matrice.")
HIDDEN_MSG_OOF = ("Tendances et montants prévus non affichés : sur 2026, le modèle bat les prévisions naïves "
                  "(stabilité, prolongement, retour vers la moyenne) sur les trois mesures, mais pas en moyenne de ses "
                  "prévisions hors pli (condition ajoutée par H-33). Restent le classement par aides actuelles, les "
                  "appels programmés, les enveloppes 2028-2034, les segments et la matrice.")
NEW_CANDIDATES = ("B+", "C", "R", "R-stab")       # H-33 : variable des appels programmés de l'année suivante


def oof_only_failure(meta: dict) -> bool:
    """Vrai si la règle passe sur 2026 et que seule la condition hors pli (H-33) masque les tendances."""
    v = (meta.get("backtest") or {}).get("regle_verdict") or meta.get("regle_verdict") or {}
    return bool(v.get("ok_2026")) and not (v.get("hors_pli") or {}).get("ok", True)


def exploratory(meta: dict) -> str | None:
    return meta.get("mention_exploratoire") or (meta.get("backtest") or {}).get("mention_exploratoire")


def trends_shown(meta: dict) -> bool:
    """Drapeau du test sur le passé ; absent = tendances masquées (prudence)."""
    v = meta.get("tendances_affichees", (meta.get("backtest") or {}).get("tendances_affichees"))
    return bool(v)


def _years(origins) -> str:
    """Années cibles (origine + 1) : « 2024 et 2025 », « 2022 à 2025 », « 2023 »."""
    y = sorted(int(o) + 1 for o in origins or [])
    if not y:
        return "aucune"
    if len(y) == 1:
        return str(y[0])
    if len(y) == 2:
        return f"{y[0]} et {y[1]}"
    return f"{y[0]} à {y[-1]}" if y == list(range(y[0], y[-1] + 1)) else ", ".join(map(str, y))


def cause_text(meta: dict) -> str:
    """Mention sur les scores : celle de la variante causale si c'est elle qui est utilisée."""
    return MENTION_SCORE_VARIANTE if model_used(meta).endswith(SUFFIXE) else CAUSE


def folds_text(bt: dict, model: str) -> str:
    """Plis du modèle, lus dans le test sur le passé ; la variante causale reprend ceux de son modèle de base."""
    text = _base_folds_text(bt, base_model(model))
    return text + (", plus l'effet des annonces phares" if model.endswith(SUFFIXE) else "")


def _base_folds_text(bt: dict, model: str) -> str:
    """Prévisions hors pli, puis réajustement."""
    if model == "C":                    # H-33 : C n'apprend rien, il n'est ni réglé ni réajusté
        return (f"choisi sur ses prévisions hors pli sur les années cibles "
                f"{_years((bt.get('choix_du_modele') or {}).get('plis'))}, sans aucun réglage ni réajustement")
    ev = (bt.get("plis_evalues") or {}).get(model)
    fit = _years(bt.get("plis_reglage"))
    if ev is None:
        return f"réglé sur les années cibles {fit}"
    return (f"choisi sur ses prévisions hors pli sur les années cibles {_years(ev)}, puis réajusté sur les années "
            f"cibles {fit}")


def _adoption(meta: dict) -> dict:
    return meta.get("adoption_R") or (meta.get("backtest") or {}).get("adoption_R") or {}


def adoption_text(meta: dict) -> str:
    """« Adoption de R : oui » seulement si R est appliqué ; `adopte` seul (règle réussie) ne suffit pas."""
    a = _adoption(meta)
    if not a:
        return ""
    if a.get("applique"):
        return "Adoption de R : oui."
    return "Adoption de R : non" + (" (règle réussie mais non appliquée)." if a.get("adopte") else ".")


def model_used(meta: dict) -> str:
    """Modèle lu dans adoption_R.applique puis modele_retenu, jamais dans `adopte` seul."""
    retained = (meta.get("backtest") or {}).get("modele_retenu")
    if _adoption(meta).get("applique"):
        return "R" + (SUFFIXE if (retained or "").endswith(SUFFIXE) else "")
    return retained or meta.get("modele") or "A"


def _split(f: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Priorités classées, puis non classées (rang vide ; colonne absente d'une ancienne version : aucune)."""
    if "non_classee" not in f:
        return f, f.iloc[0:0]
    nc = f.non_classee.fillna(False).astype(bool)
    return f[~nc], f[nc]


def intro(shown: bool) -> str:
    if shown:
        return ("Quelles priorités de la Commission sont les mieux placées pour l'an prochain, et quels types d'entreprises "
                "viser en priorité. À lire comme une aide à la décision, pas comme une certitude.")
    return ("Quelles priorités de la Commission reçoivent aujourd'hui le plus d'aides, quels appels sont déjà "
            "programmés, et quels types d'entreprises viser en priorité. À lire comme une aide à la décision, pas "
            "comme une certitude.")


def reliability(meta: dict):
    bt = meta.get("backtest") or {}
    m26 = bt.get("mesure_2026") or {}
    k = model_used(meta)
    m = (m26.get("modeles") or {}).get(k, {})
    if not m:
        ui.waiting("Fiabilité non mesurée", "Le test sur le passé n'a pas encore tourné. " + cause_text(meta))
        return
    pct = lambda x: f"{100 * x:.0f} %"
    body = (f"Fiabilité mesurée sur 2026, avec l'information disponible au 31/12/2025 (un an d'avance ; modèle "
            f"{folds_text(bt, k)}) : modèle retenu {k}, sur la croissance des aides des "
            f"{m.get('n_base', 0)} priorités déjà financées en 2025. Le tableau compare le modèle à trois "
            "prévisions naïves ; il doit les battre toutes sur les trois mesures, avec plus de 25 % de tendances "
            "exactes" + (", et aussi en moyenne de ses prévisions hors pli (H-33)"
                         if (bt.get("regle_affichage") or {}).get("condition_hors_pli") else "")
            + ", pour que ses tendances soient affichées.")
    if "sous_haut_fourchette" in m and trends_shown(meta) and base_model(k) not in ("C", "R"):   # C : fourchette non informative
        body += f" Montant réel sous le haut de fourchette pour {pct(m['sous_haut_fourchette'])}."
    body += " Le moyen terme (2028-2034) n'a pas pu être testé. " + cause_text(meta)
    rows = ([(f"Modèle {k}", m)]
            + [(f"Candidat {c} (test exploratoire)", (m26.get("modeles") or {})[c]) for c in NEW_CANDIDATES
               if c != base_model(k) and c in (m26.get("modeles") or {})]
            + [(REFS.get(r, r), v) for r, v in (m26.get("references") or {}).items()])
    cell = lambda x: f"<td>{escape(x, quote=False)}</td>"
    table = ("<table><tr><th></th><th>Corrélation de rang (croissance)</th><th>Top 20 des hausses</th>"
             "<th>Tendance exacte</th></tr>" + "".join(
                 "<tr>" + cell(lab) + cell(f"{v.get('spearman_croissance', 0):.2f}")
                 + cell(pct(v.get("precision_top20_hausse", 0))) + cell(pct(v.get("tendance_exacte", 0))) + "</tr>"
                 for lab, v in rows) + "</table>")
    cov = meta.get("couverture_annee_suivante")
    warn = "".join(f'<div class="b">{escape(x, quote=False)}</div>' for x in coverage_lines(cov)) if cov else ""
    ui.html(f'<div class="es-wait" role="note"><div class="h">Lire avant d\'utiliser</div>{warn}'
            f'<div class="b">{escape(body, quote=False)}</div>{table}</div>')
    st.markdown(" ".join(f"{lab} : {v.get('spearman_croissance', 0):.2f}, {pct(v.get('precision_top20_hausse', 0))}, "
                         f"{pct(v.get('tendance_exacte', 0))}." for lab, v in rows))
    if exploratory(meta):
        st.markdown(f"Mention obligatoire : {exploratory(meta)}.")
    if any(c in (m26.get("modeles") or {}) for c in ("R", "R-stab")):
        st.markdown(f"Mention obligatoire : {MENTION_J7}.")
    if adoption_text(meta):
        st.markdown(adoption_text(meta))
    if not trends_shown(meta):
        st.markdown(HIDDEN_MSG_OOF if oof_only_failure(meta) else HIDDEN_MSG)


NON_CLASSEE_TITLE = "Non classées : programme sans appels publiés pour l'an prochain"


def _cov(f: pd.DataFrame) -> list:
    return f.couverture_priorite.tolist() if "couverture_priorite" in f else [None] * len(f)


def _mod(f: pd.DataFrame, meta: dict) -> list:
    return f.modele.tolist() if "modele" in f else [model_used(meta)] * len(f)


def _part(c) -> str:
    return "" if c is None or c != c else f"{100 * c:.0f} %"


def _signals_text(js: str) -> str:
    try:
        items = json.loads(js)
    except (TypeError, ValueError):
        return ""
    return " ; ".join(f"{SIGNAL_LABELS.get(i['signal'], i['signal'])} (données au {i['source'] or 'n.d.'})"
                      for i in items)


def calls_coverage(ap: dict) -> str:
    """Années couvertes par les appels déjà programmés (lues dans les données, pas supposées)."""
    years, n = [str(y) for y in ap.get("annees", [])], ap.get("n", 0)
    if not years:
        return "Aucun appel programmé connu : le signal de programmation est vide."
    if "2028" in years:
        return f"Appels programmés connus : {', '.join(years)} ({n} appels publiés sur le portail)."
    return (f"Appels programmés connus : {', '.join(years)} seulement ({n} appels publiés sur le portail ; aucun "
            "appel 2028 publié à ce jour). Le libellé 2027-2028 est conservé, mais le signal des appels programmés "
            "ne couvre pas 2028.")


def envelopes(env: pd.DataFrame | None):
    st.subheader("Enveloppes proposées pour 2028-2034", anchor=False)
    if env is None or env.empty:
        ui.waiting("Enveloppes non disponibles", "Lancer python -m eustrat forecast-sources.")
        return
    others = env.autres_sources.fillna("").map(lambda s: len([x for x in s.split(", ") if x]))
    t = pd.DataFrame({"Instrument": env.instrument, "Montant": env.amount_eur.map(ui.eur), "Nature": env.nature,
                      "Remarque": [remark(q, i) for q, i in zip(env.quote, env.instrument)],
                      "Document": env.document if "document" in env else env.doc_id, "Sources": 1 + others})
    cc = st.column_config
    st.dataframe(t, hide_index=True, use_container_width=True, height=33 * (len(t) + 1) + 4,
                 column_config={"Instrument": cc.TextColumn(width=360), "Montant": cc.TextColumn(width=95),
                                "Nature": cc.TextColumn(width=140), "Remarque": cc.TextColumn(width=165),
                                "Document": cc.TextColumn(width=130), "Sources": cc.NumberColumn(width=70)})
    st.caption("Montants proposés par la Commission, en négociation entre le Parlement européen et le Conseil : ils "
               "peuvent encore changer. Ils se recoupent (un fonds contient des plans, une ligne contient Horizon "
               "Europe) : ne pas les additionner. Nature : « plafond annuel » = montant maximal par an, pas sur la "
               "période ; « montant conditionnel » = n'existe que si la condition citée dans le texte se réalise. "
               "Sources : nombre de passages des textes qui donnent ce montant (doublons fusionnés).")


def view(fc: pd.DataFrame, fa: pd.DataFrame, fb: pd.DataFrame, opp: pd.DataFrame, meta: dict, tax: dict | None,
         env: pd.DataFrame | None = None):
    names = {p["priority_id"]: p["name_fr"] for p in (tax or {}).get("priorities", [])}
    domains = {p["priority_id"]: p["domain_fr"] for p in (tax or {}).get("priorities", [])}
    evidence = {p["priority_id"]: p.get("evidence") for p in (tax or {}).get("priorities", [])}
    reliability(meta)
    c1, c2 = st.columns(2)
    horizon = c1.radio("Horizon", list(HORIZONS), format_func=HORIZONS.get, horizontal=False)
    segs = sorted(opp.segment.unique(), key=lambda s: (s not in SEGMENTS, list(SEGMENTS).index(s) if s in SEGMENTS
                                                       else 0, _segment_label(s))) if not opp.empty else ["pme"]
    segment = c2.selectbox("Entreprises visées", segs, format_func=_segment_label)
    f = fc[fc.horizon == horizon].sort_values("rang")
    f, nc = _split(f)
    if not HORIZONS[horizon].endswith("(testé sur le passé)"):
        st.caption("Non testé : la proposition de budget 2028-2034 est en négociation ; ce classement est un "
                   "scénario, pas une prévision mesurée.")
        if meta.get("mention_moyen_terme"):
            mm = meta["mention_moyen_terme"]
            st.caption(mm[0].upper() + mm[1:] + ".")
    elif meta.get("appels_programmes") is not None:
        st.caption(calls_coverage(meta["appels_programmes"]))

    shown = trends_shown(meta)
    prio = lambda: f.priority_id.map(lambda p: f"{p} {names.get(p, '')}")
    if shown:
        grp = f.groupe if "groupe" in f else pd.Series("financée", index=f.index)
        new = f[grp == GROUP_NEW]
        f = f[grp == "financée"]
        st.subheader("Priorités les plus porteuses", anchor=False)
        mention = below_all_folds_line(meta.get("couverture_annee_suivante") or {})
        if mention:
            st.markdown(mention)
        pub = f.appels_annee_suivante_publies if "appels_annee_suivante_publies" in f else pd.Series(None, index=f.index)
        cov = _cov(f)
        mod = _mod(f, meta)
        t = pd.DataFrame({
            "Rang": f.rang, "Priorité": prio(),
            "Position": [trend_label(x, y, c, m) for x, y, c, m in zip(f.tendance, pub, cov, mod)],
            COL_COUVERTURE: [_part(c) for c in cov],
            "Remarque": [position_remark(c, m, x, y) for c, m, x, y in zip(cov, mod, f.tendance, pub)], "Confiance": f.confiance,
            "Aides prévues par an": f.budget_central.map(ui.eur), "Haut de fourchette": f.budget_haut.map(ui.eur)})
        st.dataframe(t.head(30), hide_index=True, use_container_width=True)
        st.caption("Priorités déjà financées (aides des 12 derniers mois), comme dans le test sur le passé. Montants : "
                   f"aides par an des appels qui déclinent la priorité. {RANGE_NOTE} Position : place relative parmi "
                   "les priorités financées (quartile de la croissance prévue), pas le sens du montant prévu. "
                   f"« {NOT_PUBLISHED[0].upper() + NOT_PUBLISHED[1:]} » : aucun appel de l'année suivante n'est "
                   "encore publié pour cette priorité.")
        if not new.empty:
            st.subheader("Nouvelles priorités programmées", anchor=False)
            st.dataframe(pd.DataFrame({"Priorité": new.priority_id.map(lambda p: f"{p} {names.get(p, '')}"),
                                       "Appels programmés par an": new.budget_central.map(ui.eur)}),
                         hide_index=True, use_container_width=True)
            st.caption("Aucune aide sur les 12 derniers mois, mais des appels déjà programmés : montant = budget "
                       "annuel des appels programmés. Sans tendance : le test sur le passé ne porte que sur les "
                       "priorités déjà financées.")
    else:
        st.subheader("Priorités par aides actuelles", anchor=False)
        cur = f.budget_actuel if "budget_actuel" in f else pd.Series(float("nan"), index=f.index)
        st.dataframe(pd.DataFrame({"Rang": f.rang, "Priorité": prio(), "Aides des 12 derniers mois": cur.map(ui.eur)}
                                  ).head(30), hide_index=True, use_container_width=True)
        st.caption("Classement par aides des 12 derniers mois (appels qui déclinent la priorité). Aucune tendance ni "
                   "aucun montant prévu : le modèle ne bat pas les prévisions naïves "
                   + ("en moyenne de ses prévisions hors pli." if oof_only_failure(meta) else "sur 2026."))
    if not nc.empty:
        st.subheader(NON_CLASSEE_TITLE, anchor=False)
        cur = nc.budget_actuel if "budget_actuel" in nc else pd.Series(float("nan"), index=nc.index)
        st.dataframe(pd.DataFrame({"Priorité": nc.priority_id.map(lambda p: f"{p} {names.get(p, '')}"),
                                   "Position": NON_CLASSEE, "Aides des 12 derniers mois": cur.map(ui.eur),
                                   COL_COUVERTURE: [_part(c) for c in _cov(nc)]}),
                     hide_index=True, use_container_width=True)
        st.caption("Priorités financées dont moins de la moitié de l'an prochain est couverte par des appels "
                   "publiés : sans rang, hors des classements affichés.")
    for r in f.head(10).itertuples():
        with st.expander(f"{r.rang}. {r.priority_id} {names.get(r.priority_id, '')}"
                         + (f" : {trend_label(r.tendance, getattr(r, 'appels_annee_suivante_publies', None), getattr(r, 'couverture_priorite', None), getattr(r, 'modele', None) or model_used(meta))}"
                            if shown else "")):
            st.markdown(f"**Domaine** : {domains.get(r.priority_id, '')}  \n"
                        f"**Signaux principaux** : {_signals_text(r.signaux_principaux)}")
            ev = evidence.get(r.priority_id)
            if isinstance(ev, str):
                try:
                    import ast
                    ev = ast.literal_eval(ev)
                except (ValueError, SyntaxError):
                    ev = None
            for e in (ev or [])[:2]:
                st.markdown(f"> {e.get('quote', '')}\n\n{e.get('doc_title', '')}, {e.get('date', '')}")

    if horizon == "2028-2034":
        envelopes(env)

    if shown:
        st.subheader("Modèle A et modèle B", anchor=False)
        bt = meta.get("backtest") or {}
        st.caption(f"A : grille de signaux pondérée (poids réglés sur la croissance ; {folds_text(bt, 'A')}). B : "
                   f"régression sur les mêmes signaux et la croissance passée ({folds_text(bt, 'B')}). Quand ils "
                   "divergent, la prévision est fragile.")
        ca, cb = st.columns(2)
        for col, df, lab in ((ca, fa, "Modèle A"), (cb, fb, "Modèle B")):
            d = df[df.horizon == horizon]
            if "non_classee" in d:
                d = d[~d.non_classee.fillna(False).astype(bool)]
            elif "non_classee" in fc:
                d = d[~d.priority_id.isin(nc.priority_id)]
            d = d.sort_values("score", ascending=False).head(15)
            col.markdown(f"**{lab}**")
            col.dataframe(pd.DataFrame({"Rang": range(1, len(d) + 1),
                                        "Priorité": d.priority_id.map(lambda p: f"{p} {names.get(p, '')}")}),
                          hide_index=True, use_container_width=True)

    st.subheader(f"Opportunités : {_segment_label(segment)}", anchor=False)
    o = opp[(opp.horizon == horizon) & (opp.segment == segment)].copy() if not opp.empty else opp
    if o.empty:
        ui.waiting("Aucune entreprise de ce segment", "Ce segment n'a aucune entreprise financée sur ces priorités.")
        return
    mention = below_all_folds_line(meta.get("couverture_annee_suivante") or {}) if shown else ""
    if mention:
        st.markdown(mention)
    o["priorite"] = o.priority_id.map(lambda p: f"{p} {names.get(p, '')}")
    ch = alt.Chart(o).mark_point(filled=True, size=90, opacity=.85, stroke=ui.t("surface"), strokeWidth=1.5).encode(
        x=alt.X("score:Q", title="Perspective des aides (score du modèle)" if shown else
                "Aides actuelles et programmées (rang)", scale=alt.Scale(zero=False),
                axis=alt.Axis(grid=False)),
        y=alt.Y("accessibilite:Q", title="Accessibilité pour ce segment", scale=alt.Scale(domain=[0, 1]),
                axis=alt.Axis(grid=False, format=".1f")),
        color=alt.Color("quadrant:N", scale=alt.Scale(domain=QUADRANTS, range=QCOLORS[ui.mode()]),
                        legend=alt.Legend(orient="bottom", title=None)),
        tooltip=[alt.Tooltip("priorite:N", title="Priorité"), alt.Tooltip("quadrant:N", title="Quadrant"),
                 alt.Tooltip("part_contribution:Q", title="Part du segment", format=".0%"),
                 alt.Tooltip("concentration_top10:Q", title="Part des 10 premiers", format=".0%"),
                 alt.Tooltip("part_nouveaux:Q", title="Part de nouveaux entrants", format=".0%"),
                 alt.Tooltip("n_entreprises:Q", title="Entreprises")])
    st.altair_chart(ch.properties(height=380), use_container_width=True)
    st.caption("Accessibilité : place du segment dans les aides de la priorité, faible concentration sur les dix "
               "premières entreprises, part de nouveaux entrants (moyenne de rangs entre priorités). Les quadrants "
               "coupent chaque axe à la médiane des priorités prévues (hors prévision exclues).")
    om = o[o.quadrant != HORS_PREVISION]
    st.dataframe(pd.DataFrame({"Priorité": om.priorite, "Quadrant": om.quadrant,
                               "Part du segment": om.part_contribution.map(lambda x: f"{100 * x:.0f} %"),
                               "Entreprises": om.n_entreprises,
                               "_o": om.quadrant.map(QUADRANTS.index), "_s": -om.score}
                              ).sort_values(["_o", "_s"]).drop(columns=["_o", "_s"]),
                 hide_index=True, use_container_width=True)

    hp = o[o.quadrant == HORS_PREVISION]
    if not hp.empty:
        st.subheader("Hors prévision (sans aide ni appel programmé)", anchor=False)
        st.caption("Ces priorités n'ont ni aide sur les douze derniers mois ni appel programmé"
                   + (", ou ne sont pas classées (programme sans appels publiés pour l'an prochain)"
                      if not nc.empty else "") + " : elles ne sont jamais en priorité d'action.")
        st.dataframe(pd.DataFrame({"Priorité": hp.priorite, "Part du segment": hp.part_contribution.map(
            lambda x: f"{100 * x:.0f} %"), "Entreprises": hp.n_entreprises}), hide_index=True, use_container_width=True)

    act = o[o.quadrant == "priorité d'action"]
    st.subheader("Appels déjà programmés pour 2027-2028 sur les priorités d'action", anchor=False)
    calls = sorted({c for v in act.appels_programmes for c in str(v).split(", ") if c})
    if calls:
        st.markdown("\n".join(f"- {c}" for c in calls[:40]))
    else:
        st.caption("Aucun appel 2027-2028 déjà publié sur le portail pour ces priorités.")


def forecast():
    meta = data.forecast_meta()
    ui.header("Prévisions et stratégie", intro(trends_shown(meta)))
    fc = data.forecast("forecast")
    if fc.empty:
        ui.waiting("Prévisions pas encore calculées", "Lancer python -m eustrat forecast-backtest puis forecast.")
        return
    page(fc, data.forecast("forecast_a"), data.forecast("forecast_b"), data.forecast("opportunities"),
         meta, data.taxonomy(), env=data.mff_envelopes(), causal=data.causalite())


def page(fc: pd.DataFrame, fa: pd.DataFrame, fb: pd.DataFrame, opp: pd.DataFrame, meta: dict, tax: dict | None,
         env: pd.DataFrame | None = None, causal: dict | None = None):
    """Deux onglets : le tableau de bord (graphes), puis le détail (contenu historique de la page, inchangé)."""
    from .dashboard_forecast import render
    dash, detail = st.tabs(["Tableau de bord", "Détail"])
    with dash:
        render(fc, opp, meta, tax, causal=causal)
    with detail:
        view(fc, fa, fb, opp, meta, tax, env=env)
