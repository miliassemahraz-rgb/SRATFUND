"""Onglet « Tableau de bord » de la page Prévisions (J6) : huit éléments, tous lus dans la version publiée.

Chaque graphe est construit par une fonction pure (données → alt.Chart). Règles : des comptes de priorités, jamais
une somme de montants prévus ; si le test sur le passé masque les tendances, ni tendance ni montant prévu ; aucun
chiffre écrit en dur, tout vient de forecast.parquet, opportunities.parquet, meta.json et causalite.json (H-38).

Palettes validées avec validate_palette.js (skill dataviz), sur le fond de page (paper) et la surface, clair et
sombre ; le gris neutre (milieu divergent, contexte de l'emphase) est hors plancher de chroma par construction.
"""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from ..forecast.causalite import DELAIS, MENTION_CAUSALE, NON_ESTIMABLE
from ..forecast.causalite_run import HEADERS_DELAIS, MENTION_SCORE, _signe, site_texts
from ..forecast.coverage import (COL_COUVERTURE, GROUP_NEW, NON_CLASSEE, NOT_PUBLISHED, POSITION_LABELS, POSITION_NOTE,
                                 PROG_NAMES, below_all_folds_line, lost_fold_lines, missing_programmes_line, position_remark, trend_label)
from ..forecast.coverage import corr as fmt_corr
from . import ui

HORIZON = "2027-2028"
FUNDED = "financée"
ACTION = "priorité d'action"
NBSP = " "

# Couleurs (validées : voir le ledger SDD). Emphase : contexte gris, élément mis en avant.
EMPH = {"light": ["#878E9C", "#2B4BB0"], "dark": ["#5F6675", "#7C96E6"]}
# Deux nuances d'une teinte : aides actuelles (claire en mode clair), montant prévu ou connu (foncée).
PAIR = {"light": ["#6F8BD6", "#2B4BB0"], "dark": ["#3E5FE1", "#8199DA"]}
# Divergente : mieux placée (froid), dans la moyenne (gris neutre), moins bien placée, moins bien placée sans appel
# publié (pas plus proche du fond).
TRENDS = {"light": ["#2A5FC0", "#878E9C", "#B84420", "#EA9471", "#6E6E6E"],
          "dark": ["#4A86F0", "#5F6675", "#E57B4E", "#A24E2D", "#A8A8A8"]}
TARGET = {"light": "#1F8A5B", "dark": "#3FA875"}        # couleur du quadrant « priorité d'action » (page Détail)

_cap = lambda s: s[0].upper() + s[1:]
# Catégories du graphe 4 (libellés de coverage.POSITION_LABELS) : « très bien placée » est comptée avec « mieux
# placée » (même polarité, même couleur).
TREND_CATS = [f"{_cap(POSITION_LABELS['hausse']).split(' ')[0]} ou {POSITION_LABELS['forte hausse']}",
              _cap(POSITION_LABELS["stable"]), _cap(POSITION_LABELS["baisse"]), _cap(NOT_PUBLISHED),
              _cap(NON_CLASSEE)]
AMOUNT_SERIES = ["Aides des 12 derniers mois", "Aides prévues par an"]
MEASURES = {"spearman_croissance": "Corrélation de rang (croissance)", "precision_top20_hausse": "Top 20 des hausses",
            "tendance_exacte": "Tendance exacte"}
NO_CALL = "aucun appel publié"
NON_CLASSEE_TITLE = "Non classées : programme sans appels publiés pour l'an prochain"
TREND_NOTE = POSITION_NOTE
RANK_NOTE = "Rang : classement par croissance prévue, pas par taille des aides."
TOP_SHOWN = "priorités financées les mieux classées (croissance prévue)"
REF_SHORT = {"stabilite": "Stabilité", "prolongement": "Prolongement", "retour_moyenne": "Retour vers la moyenne"}
SEGMENT_ORDER = ["pme", "non_pme", "nouvel_entrant", "habitue", "ue13", "ue15"]
TITLES = {1: "Chiffres clés", 2: "Fiabilité : ce que l'on savait déjà de l'année suivante",
          3: "Modèle retenu face aux prévisions naïves", 4: "Positions par domaine", 5: "premières priorités financées",
          6: "Aides et appels connus par programme", 7: "Types d'entreprises à cibler",
          8: "Causalité : effet des annonces phares"}
LOCALE = {"number": {"decimal": ",", "thousands": " ", "grouping": [3], "currency": ["", f"{NBSP}€"],
                     "percent": f"{NBSP}%"}}
STEP = 30                                                # hauteur d'une ligne de barres (barre de 16 px, air)
BAR = 16


def _pct(x) -> str:
    return "" if x is None or pd.isna(x) else f"{100 * x:.0f}{NBSP}%"


# --- Données ----------------------------------------------------------------------------------------------------

def _short(fc: pd.DataFrame) -> pd.DataFrame:
    return fc[fc.horizon == HORIZON] if "horizon" in fc else fc


def _funded(fc: pd.DataFrame) -> pd.DataFrame:
    f = _short(fc)
    return f[f.groupe == FUNDED] if "groupe" in f else f


def _trend_cat(tendance, published, couverture=None, modele=None) -> str | None:
    """« forte hausse » (forecast/run.py, « très bien placée ») est comptée avec « mieux placée » : même couleur.
    Plus de catégorie « non classée » produite (amendement du 13/12) ; la colonne reste lisible pour d'anciennes
    versions."""
    return {POSITION_LABELS["forte hausse"]: TREND_CATS[0], POSITION_LABELS["hausse"]: TREND_CATS[0],
            POSITION_LABELS["stable"]: TREND_CATS[1], POSITION_LABELS["baisse"]: TREND_CATS[2],
            NOT_PUBLISHED: TREND_CATS[3], NON_CLASSEE: TREND_CATS[4]}.get(
        trend_label(tendance, published, couverture, modele))


def _col(f: pd.DataFrame, name: str, default=None) -> pd.Series:
    return f[name] if name in f else pd.Series(default, index=f.index, dtype=object)


def _cats(f: pd.DataFrame) -> pd.Series:
    pub, cov, mod = (_col(f, "appels_annee_suivante_publies"), _col(f, "couverture_priorite"), _col(f, "modele", "C"))
    return pd.Series([_trend_cat(t, p, c, m) for t, p, c, m in zip(f.tendance, pub, cov, mod)], index=f.index)


def _flag(f: pd.DataFrame) -> pd.Series:
    """Priorités « non classées » (colonne absente d'une ancienne version : aucune)."""
    return _col(f, "non_classee", False).fillna(False).astype(bool)


def non_classees(fc: pd.DataFrame) -> pd.DataFrame:
    """Priorités financées sans rang (modèle C, couverture sous le seuil), listées à part."""
    f = _funded(fc)
    return f[_flag(f)]


def key_counts(fc: pd.DataFrame, shown: bool) -> dict:
    """Comptes de priorités (horizon court) ; jamais de montant."""
    f, s = _funded(fc), _short(fc)
    out = {"financees": len(f)}
    if shown:
        c = _cats(f)
        out |= {"hausse": int((c == TREND_CATS[0]).sum()), "forte_hausse": int((f.tendance == "forte hausse").sum()),
                "stable": int((c == TREND_CATS[1]).sum()),
                "baisse": int(c.isin(TREND_CATS[2:4]).sum()), "baisse_non_publiee": int((c == TREND_CATS[3]).sum())}
        if (c == TREND_CATS[4]).any():
            out["non_classees"] = int((c == TREND_CATS[4]).sum())
    out["nouvelles"] = int((s.groupe == GROUP_NEW).sum()) if "groupe" in s else 0
    return out


def coverage_frame(meta: dict) -> pd.DataFrame | None:
    """Part de l'année suivante déjà couverte : plis testés, puis aujourd'hui (production)."""
    cov = meta.get("couverture_annee_suivante") or {}
    plis, prod = cov.get("plis") or [], cov.get("production") or {}
    if not plis or prod.get("part") is None:
        return None
    rows = [{"libelle": f"{r['cible']}" + (" (mesure)" if r.get("usage") == "mesure" else ""), "part": r.get("part"),
             "spearman_C": r.get("spearman_C"), "spearman_R": r.get("spearman_R"), "production": False}
            for r in plis]
    y = prod.get("annee_suivante")
    rows.append({"libelle": f"{y} (aujourd'hui)" if y else "Aujourd'hui", "part": prod["part"],
                 "spearman_C": None, "spearman_R": None, "production": True})
    f = pd.DataFrame(rows)
    f["spearman_C"] = f.spearman_C.astype(float)
    f["spearman_R"] = f.spearman_R.astype(float)
    f["groupe"] = f.production.map({False: "Plis du test sur le passé", True: "Aujourd'hui (production)"})
    f["part_txt"] = f.part.map(_pct)
    f["corr_txt"] = ["sans objet" if pd.isna(x) else fmt_corr(x) for x in f.spearman_C]
    f["corr_R_txt"] = ["sans objet" if pd.isna(x) else fmt_corr(x) for x in f.spearman_R]
    return f


def model_vs_refs_frame(meta: dict) -> pd.DataFrame | None:
    """Mesure 2026 : modèle retenu et prévisions naïves, sur les trois mesures (format long)."""
    bt = meta.get("backtest") or {}
    k = meta.get("modele") or bt.get("modele_retenu")
    m26 = bt.get("mesure_2026") or {}
    model = meta.get("backtest_2026") or (m26.get("modeles") or {}).get(k)
    refs = meta.get("references_2026") or m26.get("references") or {}
    if not model:
        return None
    series = [(f"Modèle retenu ({k})", model, True)] + [(REF_SHORT.get(r, r), v, False) for r, v in refs.items()]
    rows = [{"serie": lab, "mesure": MEASURES[m], "valeur": float(v.get(m, 0) or 0), "retenu": ret,
             "ordre": i} for i, (lab, v, ret) in enumerate(series) for m in MEASURES]
    f = pd.DataFrame(rows)
    f["groupe"] = f.retenu.map({True: "Modèle retenu", False: "Prévisions naïves"})
    f["valeur_txt"] = [fmt_corr(v) if m == MEASURES["spearman_croissance"] else _pct(v)
                       for v, m in zip(f.valeur, f.mesure)]
    return f


def trends_by_domain(fc: pd.DataFrame, domains: dict, shown: bool) -> pd.DataFrame:
    """Priorités financées par domaine ; par tendance si les tendances sont affichées."""
    f = _funded(fc)
    dom = f.priority_id.map(lambda p: domains.get(p) or "Autre")
    if not shown:
        out = dom.value_counts().rename_axis("domaine").reset_index(name="n")
        return out.sort_values(["n", "domaine"], ascending=[False, True]).reset_index(drop=True)
    d = pd.DataFrame({"domaine": dom, "categorie": _cats(f)}).dropna(subset=["categorie"])
    out = d.groupby(["domaine", "categorie"]).size().reset_index(name="n")
    out["ordre"] = out.categorie.map(TREND_CATS.index)
    out["total"] = out.domaine.map(d.domaine.value_counts())
    return out.sort_values(["total", "domaine", "ordre"], ascending=[False, True, True]).reset_index(drop=True)


def top_priorities(fc: pd.DataFrame, names: dict, n: int = 15, shown: bool = True) -> pd.DataFrame:
    """Les n premières priorités financées (rang) : aides actuelles, et aides prévues si affichées (format long)."""
    f = _funded(fc)
    f = f[~_flag(f)]
    if shown and "budget_central" in f:
        f = f[f.budget_central.notna()]
    f = f.sort_values("rang").head(n)
    lab = f.priority_id.map(lambda p: f"{p} {names.get(p, '')}".strip())
    cur = f.budget_actuel if "budget_actuel" in f else pd.Series(float("nan"), index=f.index)
    parts = [pd.DataFrame({"priorite": lab, "rang": f.rang.astype(int), "serie": AMOUNT_SERIES[0], "montant": cur})]
    if shown:
        parts.append(pd.DataFrame({"priorite": lab, "rang": f.rang.astype(int), "serie": AMOUNT_SERIES[1],
                                   "montant": f.budget_central}))
    out = pd.concat(parts, ignore_index=True)
    out["montant_txt"] = out.montant.map(ui.eur)
    if shown and "budget_haut" in f:                                     # haut de fourchette : info-bulle et tableau
        out["haut_txt"] = out.priorite.map(dict(zip(lab, f.budget_haut.map(ui.eur))))
    if shown and "couverture_priorite" in f:                            # κ_i et remarque de couverture, comme la page
        mod = _col(f, "modele", "C")
        out["part_txt"] = out.priorite.map(dict(zip(lab, f.couverture_priorite.map(_pct))))
        pub = _col(f, "appels_annee_suivante_publies", None)
        out["remarque"] = out.priorite.map(dict(zip(lab, [position_remark(c, m, x, y) for c, m, x, y in
                                                           zip(f.couverture_priorite, mod, f.tendance, pub)])))
    return out


def top_table(top: pd.DataFrame, shown: bool) -> pd.DataFrame:
    """Tableau équivalent du graphe 5 (rang, priorité, montants, haut de fourchette si affiché)."""
    cols = ["Rang", "Priorité"] + AMOUNT_SERIES[:2 if shown else 1]
    t = (top.pivot(index=["rang", "priorite"], columns="serie", values="montant_txt").reset_index()
         .rename(columns={"rang": "Rang", "priorite": "Priorité"}).reindex(columns=cols))
    if shown and "haut_txt" in top:
        t["Haut de fourchette"] = t["Priorité"].map(top.drop_duplicates("priorite").set_index("priorite").haut_txt)
    if shown and "part_txt" in top:
        u = top.drop_duplicates("priorite").set_index("priorite")
        t[COL_COUVERTURE] = t["Priorité"].map(u.part_txt)
        t["Remarque"] = t["Priorité"].map(u.remarque)
    return t


def programme_frame(meta: dict) -> pd.DataFrame | None:
    """Par programme : aides des 12 derniers mois et appels connus de l'année suivante (format long)."""
    prod = (meta.get("couverture_annee_suivante") or {}).get("production") or {}
    pp = prod.get("par_programme") or {}
    if not pp:
        return None
    y = prod.get("annee_suivante")
    calls = f"Appels connus pour {y}" if y else "Appels connus pour l'année suivante"
    rows = []
    for p, v in sorted(pp.items(), key=lambda kv: -(kv[1].get("aides_12_mois_eur") or 0)):
        lab = PROG_NAMES.get(p, p)
        rows += [{"programme": lab, "serie": AMOUNT_SERIES[0], "montant": v.get("aides_12_mois_eur") or 0.0,
                  "part": v.get("part")},
                 {"programme": lab, "serie": calls, "montant": v.get("appels_connus_eur") or 0.0, "part": v.get("part")}]
    f = pd.DataFrame(rows)
    f["montant_txt"] = f.montant.map(ui.eur)
    f["part_txt"] = f.part.map(_pct)
    return f


def targets_by_type(opp: pd.DataFrame, horizon: str = HORIZON) -> pd.DataFrame | None:
    """Nombre de priorités en quadrant « priorité d'action » par type d'entreprises (pays exclus)."""
    from .pages_forecast import SEGMENTS
    if opp is None or opp.empty:
        return None
    o = opp[(opp.horizon == horizon) & (opp.quadrant == ACTION) & opp.segment.isin(SEGMENT_ORDER)]
    if o.empty:
        return None
    n = o.segment.value_counts()
    f = pd.DataFrame({"code": [s for s in SEGMENT_ORDER if s in n.index]})
    f["segment"] = f.code.map(SEGMENTS)
    f["n"] = f.code.map(n).astype(int)
    return f.sort_values("n", ascending=False, kind="stable").reset_index(drop=True)


def measure_year(meta: dict) -> int | None:
    """Année de la mesure du test sur le passé (lue dans les plis, sinon dans le test)."""
    for r in (meta.get("couverture_annee_suivante") or {}).get("plis") or []:
        if r.get("usage") == "mesure":
            return int(r["cible"])
    y = (meta.get("backtest") or {}).get("mesure")
    return int(y) if y else None


def production_text(prod: dict) -> str:
    """Couverture actuelle, en une phrase (nombres au format français)."""
    y = prod.get("annee_suivante")
    txt = (f"Aujourd'hui, {_pct(prod.get('part'))} de l'année {y or 'suivante'} est déjà couverte par des appels "
           "publiés")
    if prod.get("appels_connus_eur") is not None and prod.get("aides_12_mois_eur"):
        txt += (f" ({ui.eur(prod['appels_connus_eur'])} d'appels connus, pour {ui.eur(prod['aides_12_mois_eur'])} "
                "d'aides sur les douze derniers mois)")
    return txt + "."


_CAUSAL_COLS = ["delai", "libelle", "effet", "bas", "haut", "n_traites", "statut"]
_VALEURS = ("effet", "bas", "haut")


def causal_frame(c: dict) -> pd.DataFrame | None:
    """Effets moyens par délai (H-38) ; None sans résultat. Un effet ou une borne absents restent absents."""
    if not c.get("delais"):
        return None
    f = pd.DataFrame(c["delais"])
    f["libelle"] = [f"+{e}" if e > 0 else str(e).replace("-", "−") for e in f.delai]
    f[list(_VALEURS)] = f[list(_VALEURS)].astype(float)
    order = {e: i for i, e in enumerate(DELAIS)}
    return f.sort_values("delai", key=lambda s: s.map(order)).reset_index(drop=True)[_CAUSAL_COLS]


def _ecart(x) -> str:
    return _signe(None if pd.isna(x) else x)


def causal_table(f: pd.DataFrame) -> pd.DataFrame:
    """Tableau équivalent du graphe 8 (« non estimable » à la place d'une valeur absente)."""
    t = f.assign(**{k: f[k].map(_ecart) for k in _VALEURS}, delai=f.libelle)
    return t[[k for k in HEADERS_DELAIS if k != "mention"]].rename(columns=HEADERS_DELAIS)


def causal_lines(c: dict) -> list[str]:
    """Textes de l'onglet du site, dans l'ordre, sans la mention sur les scores (affichée en tête d'onglet)."""
    return [r["texte"] for r in site_texts(c) if r["bloc"] != "mention_scores"]


# --- Graphes ----------------------------------------------------------------------------------------------------

def _style(chart, mode: str):
    k = ui.TOKENS[mode]
    return (chart.configure(locale=LOCALE, background=k["paper"], font="Instrument Sans, system-ui, sans-serif")
            .configure_view(stroke=None)
            .configure_axis(labelColor=k["muted"], titleColor=k["muted"], gridColor=k["rule"], domainColor=k["rule"],
                            tickColor=k["rule"], labelFontSize=12, titleFontSize=12, titleFontWeight="normal",
                            gridWidth=1, domainWidth=1)
            .configure_legend(labelColor=k["ink"], titleColor=k["muted"], labelFontSize=12, orient="top",
                              title=None, symbolType="square", labelLimit=420)
            .configure_header(labelColor=k["ink"], titleColor=k["muted"], labelFontSize=12, labelFontWeight=600)
            .configure_text(color=k["ink"], fontSize=12))


def _ylab(field: str, sort=None, limit: int = 300, title=None):
    return alt.Y(field, sort=sort, title=title, axis=alt.Axis(labelLimit=limit, ticks=False, domain=False,
                                                              labelPadding=8))


def coverage_chart(f: pd.DataFrame, mode: str):
    order = f.libelle.tolist()
    col = alt.Color("groupe:N", scale=alt.Scale(domain=["Plis du test sur le passé", "Aujourd'hui (production)"],
                                                range=EMPH[mode]), legend=alt.Legend())
    tip = [alt.Tooltip("libelle:N", title="Année cible"), alt.Tooltip("part_txt:N", title="Part déjà couverte"),
           alt.Tooltip("corr_txt:N", title="Corrélation de rang de C")]
    base = alt.Chart(f).encode(y=_ylab("libelle:N", sort=order), tooltip=tip)
    part = base.mark_bar(size=BAR, cornerRadiusEnd=4).encode(
        x=alt.X("part:Q", title="Part de l'année suivante déjà couverte par des appels publiés",
                scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format=".0%", tickCount=5)), color=col)
    lab = base.transform_filter("datum.production").mark_text(align="left", dx=6).encode(
        x="part:Q", text="part_txt:N")
    has_r = bool(f.spearman_R.notna().any()) if "spearman_R" in f else False
    cols = ["spearman_C"] + (["spearman_R"] if has_r else [])
    lo = min(0.0, float(f[cols].min(skipna=True).min()) if f[cols].notna().any().any() else 0.0)
    xs = alt.Scale(domain=[lo, 1])
    if has_r:
        long = f.melt(id_vars=["libelle", "part_txt"], value_vars=cols, var_name="serie", value_name="corr")
        long = long[long["corr"].notna()].assign(
            serie=lambda d: d.serie.map({"spearman_C": "C", "spearman_R": "R"}),
            corr_txt=lambda d: d["corr"].map(fmt_corr))
        tip2 = [alt.Tooltip("libelle:N", title="Année cible"), alt.Tooltip("serie:N", title="Candidat"),
                alt.Tooltip("corr_txt:N", title="Corrélation de rang")]
        corr = alt.Chart(long).mark_bar(size=BAR // 2 + 2, cornerRadiusEnd=4).encode(
            y=alt.Y("libelle:N", sort=order, axis=None), yOffset=alt.YOffset("serie:N", sort=["C", "R"]),
            x=alt.X("corr:Q", title="Corrélation de rang (1 = classement parfait)", scale=xs,
                    axis=alt.Axis(format=".1f", tickCount=5)),
            color=alt.Color("serie:N", scale=alt.Scale(domain=["C", "R"], range=EMPH[mode]),
                            legend=alt.Legend(title="Candidat")), tooltip=tip2)
    else:
        corr = alt.Chart(f).mark_bar(size=BAR, cornerRadiusEnd=4, color=EMPH[mode][0]).encode(
            y=alt.Y("libelle:N", sort=order, axis=None),
            x=alt.X("spearman_C:Q", title="Corrélation de rang de C (1 = classement parfait)", scale=xs,
                    axis=alt.Axis(format=".1f", tickCount=5)), tooltip=tip)
    h = alt.Step(STEP)
    return _style(alt.hconcat((part + lab).properties(height=h, width=330), corr.properties(height=h, width=230),
                              spacing=28), mode)


def model_vs_refs_chart(f: pd.DataFrame, mode: str):
    order = f.drop_duplicates("serie").sort_values("ordre").serie.tolist()
    lo = min(0.0, float(f.valeur.min()))
    tip = [alt.Tooltip("serie:N", title="Prévision"), alt.Tooltip("mesure:N", title="Mesure"),
           alt.Tooltip("valeur_txt:N", title="Valeur")]
    col = alt.Color("groupe:N", scale=alt.Scale(domain=["Prévisions naïves", "Modèle retenu"], range=EMPH[mode]))
    panels = []
    for i, (key, mes) in enumerate(MEASURES.items()):
        d = f[f.mesure == mes]
        corr = key == "spearman_croissance"
        lo = min(0.0, float(d.valeur.min()))
        y = _ylab("serie:N", sort=order, limit=200) if i == 0 else alt.Y("serie:N", sort=order, axis=None)
        base = alt.Chart(d).encode(y=y, tooltip=tip)
        bars = base.mark_bar(size=BAR, cornerRadiusEnd=4).encode(
            x=alt.X("valeur:Q", title=mes, scale=alt.Scale(domain=[lo, 1]),
                    axis=alt.Axis(tickCount=4, format=".1f" if corr else ".0%", titleFontWeight=600)), color=col)
        lab = base.transform_filter("datum.retenu").mark_text(align="left", dx=6).encode(x="valeur:Q",
                                                                                          text="valeur_txt:N")
        panels.append((bars + lab).properties(width=190, height=alt.Step(STEP)))
    return _style(alt.hconcat(*panels, spacing=36), mode)


def trends_chart(f: pd.DataFrame, mode: str):
    y = _ylab("domaine:N", sort=f.drop_duplicates("domaine").domaine.tolist(), limit=320)
    x = alt.X("n:Q", title="Nombre de priorités financées", axis=alt.Axis(tickMinStep=1, format="d"))
    if "categorie" not in f:
        ch = alt.Chart(f).mark_bar(size=BAR, cornerRadiusEnd=4, color=EMPH[mode][1]).encode(
            y=y, x=x, tooltip=[alt.Tooltip("domaine:N", title="Domaine"), alt.Tooltip("n:Q", title="Priorités")])
        return _style(ch.properties(height=alt.Step(STEP), width="container"), mode)
    k = ui.TOKENS[mode]
    used = [i for i, c in enumerate(TREND_CATS) if c in set(f.categorie)]      # pas de légende pour une catégorie vide
    ch = alt.Chart(f).mark_bar(size=BAR, stroke=k["paper"], strokeWidth=2).encode(
        y=y, x=x, order=alt.Order("ordre:Q"),
        color=alt.Color("categorie:N", scale=alt.Scale(domain=[TREND_CATS[i] for i in used],
                                                       range=[TRENDS[mode][i] for i in used]), sort=TREND_CATS,
                        legend=alt.Legend(columns=2)),                 # libellés longs : deux colonnes
        tooltip=[alt.Tooltip("domaine:N", title="Domaine"), alt.Tooltip("categorie:N", title="Position"),
                 alt.Tooltip("n:Q", title="Priorités")])
    return _style(ch.properties(height=alt.Step(STEP), width="container"), mode)


def _eur_axis(title: str, div: float, unit: str):
    return alt.Axis(title=title, tickCount=5, labelExpr=f"format(datum.value / {div:g}, ',.1~f') + '{NBSP}{unit}'")


def top_chart(f: pd.DataFrame, mode: str):
    order = f.drop_duplicates("priorite").sort_values("rang").priorite.tolist()
    y = _ylab("priorite:N", sort=order, limit=420)
    tip = [alt.Tooltip("priorite:N", title="Priorité"), alt.Tooltip("serie:N", title="Montant"),
           alt.Tooltip("montant_txt:N", title="Valeur")]
    if "haut_txt" in f:
        tip.append(alt.Tooltip("haut_txt:N", title="Haut de fourchette"))
    x = alt.X("montant:Q", axis=_eur_axis("Euros par an", 1e6, "M€"))
    if f.serie.nunique() == 1:
        ch = alt.Chart(f).mark_bar(size=BAR, cornerRadiusEnd=4, color=PAIR[mode][0]).encode(y=y, x=x, tooltip=tip)
        return _style(ch.properties(height=alt.Step(STEP), width="container"), mode)
    k = ui.TOKENS[mode]
    rule = alt.Chart(f).mark_rule(strokeWidth=2, color=k["rule"]).encode(
        y=y, x=alt.X("min(montant):Q", axis=_eur_axis("Euros par an", 1e6, "M€")), x2="max(montant):Q")
    dots = alt.Chart(f).mark_circle(size=110, opacity=1, stroke=k["paper"], strokeWidth=2).encode(
        y=y, x=x, tooltip=tip, color=alt.Color("serie:N", scale=alt.Scale(domain=AMOUNT_SERIES, range=PAIR[mode]),
                                               legend=alt.Legend(symbolType="circle")))
    return _style((rule + dots).properties(height=alt.Step(STEP), width="container"), mode)


def programme_chart(f: pd.DataFrame, mode: str):
    series = f.serie.drop_duplicates().tolist()
    f = f.assign(vide=[NO_CALL if (s == series[-1] and not m) else "" for s, m in zip(f.serie, f.montant)])
    base = alt.Chart(f).encode(
        y=_ylab("programme:N", sort=f.programme.drop_duplicates().tolist(), limit=220),
        yOffset=alt.YOffset("serie:N", sort=series, scale=alt.Scale(paddingInner=.15)))
    empty = base.transform_filter("datum.vide != ''").mark_text(align="left", dx=4, fontStyle="italic").encode(
        x=alt.datum(0), text="vide:N", color=alt.value(ui.TOKENS[mode]["muted"]))
    ch = base.mark_bar(size=12, cornerRadiusEnd=4).encode(
        x=alt.X("montant:Q", axis=_eur_axis("Euros, sur douze mois", 1e9, "Md€")),
        color=alt.Color("serie:N", scale=alt.Scale(domain=series, range=PAIR[mode][:len(series)]), sort=series),
        tooltip=[alt.Tooltip("programme:N", title="Programme"), alt.Tooltip("serie:N", title="Montant"),
                 alt.Tooltip("montant_txt:N", title="Valeur"),
                 alt.Tooltip("part_txt:N", title="Part déjà couverte")])
    return _style((ch + empty).properties(height=f.programme.nunique() * 2 * STEP, width="container"), mode)


def targets_chart(f: pd.DataFrame, mode: str):
    base = alt.Chart(f).encode(
        y=_ylab("segment:N", sort=f.segment.tolist(), limit=340),
        tooltip=[alt.Tooltip("segment:N", title="Type d'entreprises"),
                 alt.Tooltip("n:Q", title="Priorités en « priorité d'action »")])
    bars = base.mark_bar(size=BAR, cornerRadiusEnd=4, color=TARGET[mode]).encode(
        x=alt.X("n:Q", title="Nombre de priorités en quadrant « priorité d'action »",
                axis=alt.Axis(tickMinStep=1, format="d", tickCount=6)))
    lab = base.mark_text(align="left", dx=6).encode(x="n:Q", text="n:Q")
    return _style((bars + lab).properties(height=alt.Step(STEP), width="container"), mode)


def causal_chart(f: pd.DataFrame, mode: str):
    """Point et intervalle à 95 % par délai ; un délai sans effet est un trou étiqueté, jamais un point à 0."""
    order = f.libelle.tolist()
    d = f.assign(**{f"{k}_txt": f[k].map(_ecart) for k in _VALEURS})
    x = alt.X("libelle:N", sort=order, scale=alt.Scale(domain=order), title=HEADERS_DELAIS["delai"],
              axis=alt.Axis(labelAngle=0))
    y = lambda field: alt.Y(field, title=HEADERS_DELAIS["effet"])
    tip = [alt.Tooltip("libelle:N", title=HEADERS_DELAIS["delai"])] + [
        alt.Tooltip(f"{k}_txt:N", title=HEADERS_DELAIS[k]) for k in _VALEURS] + [
        alt.Tooltip("n_traites:Q", title=HEADERS_DELAIS["n_traites"]),
        alt.Tooltip("statut:N", title=HEADERS_DELAIS["statut"])]
    zero = alt.Chart(pd.DataFrame({"zero": [0.0]})).mark_rule(color=ui.TOKENS[mode]["muted"]).encode(y=y("zero:Q"))
    known = d[d.effet.notna()]
    bars = alt.Chart(known[known.bas.notna() & known.haut.notna()]).mark_rule(
        strokeWidth=2, color=EMPH[mode][1]).encode(x=x, y=y("bas:Q"), y2="haut:Q", tooltip=tip)
    points = alt.Chart(known).mark_point(filled=True, size=110, opacity=1, color=EMPH[mode][1]).encode(
        x=x, y=y("effet:Q"), tooltip=tip)
    layers = zero + bars + points
    missing = d[d.effet.isna()]
    if not missing.empty:                                                # position en pixels, pas sur l'échelle
        layers += alt.Chart(missing).mark_text(fontStyle="italic").encode(
            x=x, y=alt.value(12), text=alt.value(NON_ESTIMABLE), tooltip=tip)
    return _style(layers.properties(height=260, width="container"), mode)


# --- Onglet -----------------------------------------------------------------------------------------------------

def _table(df: pd.DataFrame):
    with st.expander("Voir les données en tableau"):
        st.dataframe(df, hide_index=True, width="stretch")


def _chart(chart):
    st.altair_chart(chart, width="stretch", theme=None)


def _causal_section(causal: dict, mode: str):
    st.subheader(TITLES[8], anchor=False)
    f = causal_frame(causal)
    if f is None:
        ui.waiting("Étude causale non lancée", "Cette version ne contient pas encore le résultat de l'étude "
                                               "(python -m eustrat forecast-causalite).")
        return
    _chart(causal_chart(f, mode))
    for line in causal_lines(causal):
        if line != MENTION_CAUSALE:
            st.markdown(line)
    _table(causal_table(f))
    st.caption(MENTION_CAUSALE)


def render(fc: pd.DataFrame, opp: pd.DataFrame, meta: dict, tax: dict | None, causal: dict | None = None):
    from . import pages_forecast as pf
    mode, shown = ui.mode(), pf.trends_shown(meta)
    names = {p["priority_id"]: p["name_fr"] for p in (tax or {}).get("priorities", [])}
    domains = {p["priority_id"]: p.get("domain_fr") for p in (tax or {}).get("priorities", [])}
    version = f", version {meta['version']}" if meta.get("version") else ""
    ui.html(f'<p class="es-note">Horizon {HORIZON}{version}. {pf.cause_text(meta)}</p>')

    # 1. Chiffres clés
    st.subheader(TITLES[1], anchor=False)
    k = key_counts(fc, shown)
    if shown:
        tiles = [("Priorités financées mieux placées", k["hausse"],
                  f"Dont {k['forte_hausse']} très bien placées" if k["forte_hausse"] else None),
                 ("Priorités financées dans la moyenne", k["stable"], None),
                 ("Priorités financées moins bien placées", k["baisse"],
                  f"Dont {k['baisse_non_publiee']} sans appel de l'an prochain publié"),
                 ("Nouvelles priorités programmées", k["nouvelles"], None)]
        if k.get("non_classees"):
            tiles.insert(3, ("Priorités non classées", k["non_classees"], "Programme sans appels publiés"))
    else:
        tiles = [("Priorités financées", k["financees"], None),
                 ("Nouvelles priorités programmées", k["nouvelles"], None)]
    for col, (lab, v, sub) in zip(st.columns(len(tiles)), tiles):
        col.metric(lab, ui.num(v))
        if sub:
            col.caption(sub)
    st.caption("Des comptes de priorités, jamais une somme de montants. Priorités financées : aides sur les douze "
               "derniers mois ; nouvelles priorités programmées : aucune aide encore, mais des appels déjà programmés."
               + (f" {TREND_NOTE}" if shown else ""))
    if not shown:
        st.markdown(pf.HIDDEN_MSG_OOF if pf.oof_only_failure(meta) else pf.HIDDEN_MSG)

    # 2. Fiabilité
    st.subheader(TITLES[2], anchor=False)
    cf = coverage_frame(meta)
    if cf is None:
        ui.waiting("Couverture non mesurée", "Cette version ne donne pas la part de l'année suivante déjà couverte "
                                             "par des appels publiés.")
    else:
        _chart(coverage_chart(cf, mode))
        cov = meta["couverture_annee_suivante"]
        st.markdown(production_text(cov.get("production") or {}))
        if cov.get("sous_tous_les_plis"):
            st.markdown(f"**{below_all_folds_line(cov)}**")
        for line in lost_fold_lines(cov) + missing_programmes_line(cov):
            st.markdown(line)
        st.caption("Chaque barre grise est un pli du test sur le passé : la part de l'année cible déjà couverte par "
                   "des appels publiés au moment de la prévision. À droite, la corrélation de rang du candidat C "
                   "(classement par appels connus) sur ce pli : sa performance suit cette part.")
        cols = ["libelle", "part_txt", "corr_txt"] + (["corr_R_txt"] if cf.spearman_R.notna().any() else [])
        _table(cf[cols].rename(columns={
            "libelle": "Année cible", "part_txt": "Part déjà couverte", "corr_txt": "Corrélation de rang de C",
            "corr_R_txt": "Corrélation de rang de R"}))

    # 3. Modèle face aux références
    st.subheader(TITLES[3], anchor=False)
    mf = model_vs_refs_frame(meta)
    if mf is None:
        ui.waiting("Fiabilité non mesurée", "Le test sur le passé n'a pas encore tourné.")
    else:
        _chart(model_vs_refs_chart(mf, mode))
        y = measure_year(meta)
        st.caption((f"Mesure sur {y}, avec l'information disponible au 31/12/{y - 1}. " if y else "")
                   + "Prévisions naïves : stabilité (croissance nulle), prolongement de la dernière croissance, "
                   "retour vers la moyenne.")
        if pf.exploratory(meta):
            st.markdown(f"Mention obligatoire : {pf.exploratory(meta)}.")
        if pf.adoption_text(meta):
            st.markdown(pf.adoption_text(meta))
        _table(mf.pivot(index="serie", columns="mesure", values="valeur_txt").reindex(
            mf.drop_duplicates("serie").serie)[list(MEASURES.values())].reset_index().rename(
            columns={"serie": "Prévision"}))

    # 4. Tendances par domaine
    st.subheader(TITLES[4] if shown else "Priorités financées par domaine", anchor=False)
    tf = trends_by_domain(fc, domains, shown)
    if tf.empty:
        ui.waiting("Aucune priorité financée", "Aucune priorité n'a reçu d'aide sur les douze derniers mois.")
    else:
        _chart(trends_chart(tf, mode))
        st.caption("Priorités déjà financées, par domaine de la taxonomie" + (
            f" et par position prévue. « {_cap(NOT_PUBLISHED)} » : aucun appel de l'année "
            f"suivante n'est encore publié pour cette priorité. {TREND_NOTE}" if shown else "."))
        tab = (tf.pivot(index="domaine", columns="categorie", values="n").reindex(
            columns=[c for c in TREND_CATS if c in set(tf.categorie)]).fillna(0).astype(int)
            .reindex(tf.domaine.drop_duplicates()).reset_index() if shown else tf)
        _table(tab.rename(columns={"domaine": "Domaine", "n": "Priorités financées"}))

    # 5. Premières priorités financées
    n = 15
    top = top_priorities(fc, names, n=n, shown=shown)
    st.subheader(f"Les {top.priorite.nunique()} {TOP_SHOWN if shown else TITLES[5]}", anchor=False)
    if top.empty:
        ui.waiting("Aucune priorité financée", "Aucune priorité n'a reçu d'aide sur les douze derniers mois.")
    else:
        _chart(top_chart(top, mode))
        st.caption((f"{RANK_NOTE} {TREND_NOTE} Pour chaque priorité, aides des douze derniers mois et aides prévues "
                    "par an, sans jamais les additionner entre priorités." if shown else
                    "Classement par aides des douze derniers mois, sans montant prévu.")
                   + " Montants : aides par an des appels qui déclinent la priorité."
                   + (f" {pf.RANGE_NOTE} Le haut de fourchette figure dans l'info-bulle et le tableau." if shown else ""))
        mention = below_all_folds_line(meta.get("couverture_annee_suivante") or {}) if shown else ""
        if mention:
            st.markdown(f"**{mention}**")
        _table(top_table(top, shown))

    nc = non_classees(fc)
    if not nc.empty:
        st.subheader(NON_CLASSEE_TITLE, anchor=False)
        st.caption("Priorités financées dont moins de la moitié de l'an prochain est couverte par des appels publiés : "
                   "elles n'ont pas de rang. " + (pf.cause_text(meta) if pf.cause_text(meta) != pf.CAUSE
                                                 else MENTION_SCORE))
        _table(pd.DataFrame({"Priorité": nc.priority_id.map(lambda p: f"{p} {names.get(p, '')}".strip()),
                             "Aides des 12 derniers mois": _col(nc, "budget_actuel").map(ui.eur),
                             COL_COUVERTURE: _col(nc, "couverture_priorite").map(_pct)}))

    # 6. Par programme
    st.subheader(TITLES[6], anchor=False)
    pfr = programme_frame(meta)
    if pfr is None:
        ui.waiting("Programmes non disponibles", "Cette version ne donne pas la couverture par programme.")
    else:
        _chart(programme_chart(pfr, mode))
        st.caption("Aides signées sur les douze derniers mois et appels déjà publiés qui ouvrent dans les douze mois "
                   "suivants, programme par programme. Un programme sans barre d'appels n'a encore publié aucun appel "
                   "pour l'année suivante.")
        _table(pfr.pivot(index="programme", columns="serie", values="montant_txt")
               .reindex(pfr.programme.drop_duplicates())[pfr.serie.drop_duplicates().tolist()].reset_index()
               .rename(columns={"programme": "Programme"}))

    # 7. Types d'entreprises
    st.subheader(TITLES[7], anchor=False)
    gf = targets_by_type(opp)
    if gf is None:
        ui.waiting("Aucune priorité d'action", "Aucun type d'entreprises n'est en quadrant « priorité d'action ».")
    else:
        mention = below_all_folds_line(meta.get("couverture_annee_suivante") or {}) if shown else ""
        if mention:
            st.markdown(f"**{mention}**")
        _chart(targets_chart(gf, mode))
        st.caption("Nombre de priorités où ce type d'entreprises est en quadrant « priorité d'action » (perspective "
                   "des aides et accessibilité au-dessus de la médiane), horizon " + HORIZON + ". Les pays sont dans "
                   "l'onglet Détail.")
        _table(gf[["segment", "n"]].rename(columns={"segment": "Type d'entreprises",
                                                     "n": "Priorités en « priorité d'action »"}))

    # 8. Causalité (H-38)
    _causal_section(causal or {}, mode)
