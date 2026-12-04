"""Fiche de faits du rapport (H-25) : chaque chiffre du rapport est calculé ici, avec sa table source.

Un fait = {id, libelle, valeur, texte (formaté en français), source}. Le commentaire rédigé par le modèle ne peut
citer un chiffre qu'en appelant un fait par son identifiant ({F:id}).
"""
from __future__ import annotations

import json

import pandas as pd

from ..config import PROCESSED, RESULTS
from ..matching.q2 import call_signal
from ..sources.ft import envelope_total
from ..taxonomy.freeze import current

PROG = {"HORIZON": "Horizon Europe", "DIGITAL": "Europe numérique", "LIFE": "LIFE", "INNOVFUND": "Fonds pour "
        "l'innovation", "EDF": "Fonds européen de la défense", "EDIP": "EDIP", "EDIRPA": "EDIRPA"}


def fnum(x: float, dec: int = 0) -> str:
    s = f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")
    return s


def feur(x: float) -> str:
    if abs(x) >= 1e9:
        return f"{fnum(x / 1e9, 2)} Md€"
    if abs(x) >= 1e6:
        return f"{fnum(x / 1e6, 1)} M€"
    return f"{fnum(x)} €"


def fpct(x: float, dec: int = 1) -> str:
    return f"{fnum(100 * x, dec)} %"


class Facts:
    def __init__(self):
        self.items: dict[str, dict] = {}

    def add(self, fid: str, libelle: str, valeur, texte: str, source: str):
        self.items[fid] = {"id": fid, "libelle": libelle, "valeur": valeur, "texte": texte, "source": source}

    def n(self, fid, lib, v, src):
        self.add(fid, lib, int(v), fnum(v), src)

    def eur(self, fid, lib, v, src):
        self.add(fid, lib, float(v), feur(v), src)

    def pct(self, fid, lib, v, src, dec=1):
        self.add(fid, lib, float(v), fpct(v, dec), src)

    def txt(self, fid, lib, v, src):
        self.add(fid, lib, v, v, src)


def corpus_docs(tax_version: str) -> tuple[int, str]:
    """Documents du corpus : manifeste local s'il existe, sinon le décompte commité avec la taxonomie (une session
    mensuelle neuve ne recollecte pas le corpus)."""
    man = PROCESSED / "corpus_manifest.parquet"
    if man.exists():
        return int((pd.read_parquet(man).status == "ok").sum()), "data/processed/corpus_manifest.parquet"
    f = RESULTS / "taxonomy" / tax_version / "corpus.json"
    return int(json.loads(f.read_text(encoding="utf-8"))["documents_ok"]), f"results/taxonomy/{tax_version}/corpus.json"


def build(version: str | None = None) -> tuple[Facts, dict]:
    tax = current()
    from ..versions import results_version, stamp
    version = version or results_version()
    pmap = {p["priority_id"]: p for p in tax["priorities"]}
    F, T = Facts(), {}
    q1d, q2d = RESULTS / "q1" / version, RESULTS / "q2" / version
    S1 = f"results/q1/{version}"
    S2 = f"results/q2/{version}"
    m1 = json.loads((q1d / "meta.json").read_text(encoding="utf-8"))
    v1 = stamp(q1d)
    m2 = json.loads((q2d / "meta.json").read_text(encoding="utf-8"))
    v2 = stamp(q2d)
    if not v1 or not v2:
        raise RuntimeError(f"version {version} ni validée ni publiée : rapport refusé")

    # --- taxonomie
    F.n("tax_priorites", "Priorités de la taxonomie validée", len(pmap), "taxonomie " + tax["version"])
    F.n("tax_domaines", "Domaines", len({p["domain_fr"] for p in pmap.values()}), "taxonomie " + tax["version"])
    n_docs, src_docs = corpus_docs(tax["version"])
    F.n("corpus_docs", "Documents de la Commission dans le corpus", n_docs, src_docs)

    # --- Q1
    cs = pd.read_parquet(q1d / "calls_summary.parquet")
    ps = pd.read_parquet(q1d / "priorities_summary.parquet")
    links = pd.read_parquet(q1d / "links.parquet")
    calls = pd.read_parquet(PROCESSED / "calls.parquet")
    w = cs[cs.window == "2024-2026"]
    t23 = cs[cs.window == "témoin 2023"]
    F.n("q1_appels", "Appels 2024-2026 analysés", len(w), f"{S1}/calls_summary")
    F.n("q1_appels_temoin", "Appels témoins 2023 analysés", len(t23), f"{S1}/calls_summary")
    F.n("q1_appels_sans_texte", "Appels sans texte exploitable (exclus)", m1["calls_excluded_no_text"],
        f"{S1}/meta.json")
    F.eur("q1_budget", "Budget indicatif des appels 2024-2026 (enveloppes communes comptées une fois)",
          envelope_total(calls[calls.window == "2024-2026"]), "data/processed/calls.parquet")
    F.n("q1_orphelins", "Appels 2024-2026 ne déclinant aucune priorité", int(w.orphan.sum()), f"{S1}/calls_summary")
    F.pct("q1_orphelins_pct", "Part d'appels orphelins 2024-2026", w.orphan.mean(), f"{S1}/calls_summary")
    F.pct("q1_orphelins_pct_2023", "Part d'appels orphelins, témoin 2023", t23.orphan.mean(), f"{S1}/calls_summary")
    cov = int(ps.covered.sum())
    F.n("q1_couvertes", "Priorités déclinées par au moins un appel 2024-2026", cov, f"{S1}/priorities_summary")
    F.n("q1_non_couvertes", "Priorités sans aucun appel « décliné » en 2024-2026", len(ps) - cov,
        f"{S1}/priorities_summary")
    F.pct("q1_couvertes_pct", "Part des priorités déclinées", cov / len(ps), f"{S1}/priorities_summary")
    lw = links[links.window == "2024-2026"]
    F.n("q1_couples", "Couples priorité-appel évalués (2024-2026)", len(lw), f"{S1}/links")
    F.n("q1_couples_declines", "Couples « décliné »", int((lw.category == "décliné").sum()), f"{S1}/links")
    F.n("q1_couples_partiels", "Couples « partiellement décliné »",
        int((lw.category == "partiellement décliné").sum()), f"{S1}/links")
    F.add("q1_stab_ecart", "Écart moyen de score entre deux passages (stabilité)", m1["stability"]["écart_moyen"],
          fnum(m1["stability"]["écart_moyen"], 3), f"{S1}/meta.json")
    F.pct("q1_stab_accord", "Même catégorie entre deux passages", m1["stability"]["accord_catégorie"],
          f"{S1}/meta.json")
    F.txt("version_statut", "Statut de la version des résultats", f"{version}, {v1['kind']}",
          f"{S1}/{'VALIDATED' if v1['kind'] == 'validée' else 'PUBLISHED'}")
    F.txt("q1_run", f"Exécution Q1 {v1['kind']}", v1["run_id"],
          f"{S1}/{'VALIDATED' if v1['kind'] == 'validée' else 'PUBLISHED'}")
    # par programme
    rows = []
    for prog, g in w.groupby("programme"):
        key = prog.lower()
        F.n(f"q1_appels_{key}", f"Appels 2024-2026 analysés, {PROG.get(prog, prog)}", len(g), f"{S1}/calls_summary")
        F.pct(f"q1_orph_{key}", f"Part d'appels orphelins, {PROG.get(prog, prog)}", g.orphan.mean(),
              f"{S1}/calls_summary")
        rows.append([PROG.get(prog, prog), fnum(len(g)), fnum(int(g.orphan.sum())), fpct(g.orphan.mean()),
                     feur(envelope_total(calls[calls.topic_id.isin(g.topic_id)]))])
    T["q1_programmes"] = {"titre": "Appels 2024-2026 par programme",
                          "colonnes": ["Programme", "Appels analysés", "Orphelins", "Part orphelins",
                                       "Budget indicatif"], "lignes": rows, "source": f"{S1}/calls_summary"}
    # priorités les plus déclinées
    top = ps.sort_values(["n_calls_declined", "budget_weighted_eur"], ascending=False).head(12)
    T["q1_top"] = {"titre": "Priorités les plus déclinées par les appels 2024-2026",
                   "colonnes": ["Priorité", "Domaine", "Appels « décliné »", "Partiels", "Budget pondéré"],
                   "lignes": [[f"{r.priority_id} {r.name_fr}", r.domain_fr, fnum(r.n_calls_declined),
                               fnum(r.n_calls_partial), feur(r.budget_weighted_eur or 0)] for r in top.itertuples()],
                   "source": f"{S1}/priorities_summary"}
    for i, r in enumerate(top.head(5).itertuples(), 1):
        F.txt(f"q1_top{i}_nom", f"Priorité n° {i} par appels « décliné »", f"{r.priority_id} {r.name_fr}",
              f"{S1}/priorities_summary")
        F.n(f"q1_top{i}_n", f"Appels « décliné », priorité n° {i}", r.n_calls_declined, f"{S1}/priorities_summary")
    unc = ps[~ps.covered].sort_values(["domain_fr", "priority_id"])
    T["q1_sans_appel"] = {"titre": "Priorités déclarées sans appel « décliné » en 2024-2026",
                          "colonnes": ["Priorité", "Domaine", "Partiels", "Première mention"],
                          "lignes": [[f"{r.priority_id} {r.name_fr}", r.domain_fr, fnum(r.n_calls_partial),
                                      str(r.first_declared or "")[:10]] for r in unc.itertuples()],
                          "source": f"{S1}/priorities_summary"}
    dom = unc.domain_fr.value_counts()
    F.txt("q1_sans_appel_domaine", "Domaine comptant le plus de priorités sans appel", dom.index[0],
          f"{S1}/priorities_summary")
    F.n("q1_sans_appel_domaine_n", "Priorités sans appel dans ce domaine", dom.iloc[0], f"{S1}/priorities_summary")
    F.txt("q1_sans_appel_liste", "Priorités sans appel « décliné »",
          ", ".join(f"{r.priority_id} {r.name_fr}" for r in unc.itertuples()), f"{S1}/priorities_summary")
    nopart = unc[unc.n_calls_partial == 0]
    F.n("q1_sans_aucun_lien", "Priorités sans appel ni décliné ni partiel", len(nopart), f"{S1}/priorities_summary")

    # --- Q2
    p2 = pd.read_parquet(q2d / "projects_summary.parquet")
    comp = pd.read_parquet(q2d / "companies_summary.parquet")
    cpr = pd.read_parquet(q2d / "company_priorities.parquet")
    act = pd.read_parquet(q2d / "activity_links.parquet")
    tot = comp.eu_contribution_eur.sum()
    F.n("q2_projets_perimetre", "Projets 2024-2026 avec au moins une entreprise UE-27", m2["projects_in_scope"],
        f"{S2}/meta.json")
    F.n("q2_projets", "Projets analysés (Q2)", len(p2), f"{S2}/projects_summary")
    F.n("q2_entreprises", "Entreprises UE-27 financées", len(comp), f"{S2}/companies_summary")
    F.eur("q2_contribution", "Contribution UE reçue par ces entreprises", tot, f"{S2}/companies_summary")
    F.n("q2_personnes", "Entrepreneurs individuels au nom d'une personne (noms masqués)",
        int(comp.natural_person.sum()), f"{S2}/companies_summary")
    linked = act[act.category.isin(["décliné", "partiellement décliné"])]
    F.pct("q2_citations", "Citations des projets vérifiées mot à mot", linked.project_quote_verified.mean(),
          f"{S2}/activity_links")
    F.add("q2_stab_ecart", "Écart moyen de score entre deux passages (Q2)", m2["stability"]["écart_moyen"],
          fnum(m2["stability"]["écart_moyen"], 3), f"{S2}/meta.json")
    F.pct("q2_stab_accord", "Même catégorie entre deux passages (Q2)", m2["stability"]["accord_catégorie"],
          f"{S2}/meta.json")
    aligned = (comp.share_activity_aligned.fillna(0) * comp.eu_contribution_eur).sum() / tot
    F.pct("q2_alignee", "Part de la contribution des entreprises dont l'activité sert au moins une priorité",
          aligned, f"{S2}/companies_summary")
    labels = {"concordant": "concordant", "réorienté": "reoriente", "hors priorités": "hors",
              "appel orphelin, activité alignée": "orphelin_aligne", "sans priorité": "sans",
              "attribution directe": "directe", "appel non analysé": "non_analyse"}
    rows = []
    for st_, key in labels.items():
        n = int((p2.status == st_).sum())
        e = comp[f"eur_{st_}"].sum() if f"eur_{st_}" in comp else 0
        F.n(f"q2_n_{key}", f"Projets « {st_} »", n, f"{S2}/projects_summary")
        F.pct(f"q2_pp_{key}", f"Part des projets « {st_} »", n / len(p2), f"{S2}/projects_summary")
        F.eur(f"q2_eur_{key}", f"Contribution des entreprises, projets « {st_} »", e, f"{S2}/companies_summary")
        F.pct(f"q2_pe_{key}", f"Part de la contribution, projets « {st_} »", e / tot, f"{S2}/companies_summary")
        rows.append([st_, fnum(n), fpct(n / len(p2)), feur(e), fpct(e / tot)])
    T["q2_statuts"] = {"titre": "Projets selon la comparaison appel / activité",
                       "colonnes": ["Statut", "Projets", "Part des projets", "Contribution des entreprises",
                                    "Part de la contribution"], "lignes": rows, "source": f"{S2}/projects_summary"}
    rows = []
    for prog, g in p2.groupby("programme"):
        key = prog.lower()
        c = (g.status == "concordant").mean()
        r_ = (g.status == "réorienté").mean()
        F.pct(f"q2_conc_{key}", f"Part de projets concordants, {PROG.get(prog, prog)}", c, f"{S2}/projects_summary")
        F.pct(f"q2_reo_{key}", f"Part de projets réorientés, {PROG.get(prog, prog)}", r_, f"{S2}/projects_summary")
        rows.append([PROG.get(prog, prog), fnum(len(g)), fpct(c), fpct(r_),
                     fpct((g.status == "appel orphelin, activité alignée").mean()),
                     fpct((g.status == "hors priorités").mean())])
    T["q2_programmes"] = {"titre": "Statut des projets par programme (part des projets)",
                          "colonnes": ["Programme", "Projets", "Concordant", "Réorienté",
                                       "Appel sans priorité, activité alignée", "Hors priorités"],
                          "lignes": rows, "source": f"{S2}/projects_summary"}
    pv = cpr.pivot_table(index="priority_id", columns="signal", values="eur", aggfunc="sum").fillna(0)
    pv["ecart"] = pv["activité"] - pv["appel"]
    topa = pv.sort_values("activité", ascending=False).head(10)
    T["q2_priorites"] = {"titre": "Contribution des entreprises rattachée aux priorités : activité et appel",
                         "colonnes": ["Priorité", "Selon l'activité", "Selon l'appel", "Écart"],
                         "lignes": [[f"{i} {pmap[i]['name_fr']}", feur(r["activité"]), feur(r["appel"]),
                                     feur(r["ecart"])] for i, r in topa.iterrows()],
                         "source": f"{S2}/company_priorities"}
    for i, (pid, r) in enumerate(topa.head(5).iterrows(), 1):
        F.txt(f"q2_top{i}_nom", f"Priorité n° {i} selon l'activité des entreprises", f"{pid} {pmap[pid]['name_fr']}",
              f"{S2}/company_priorities")
        F.eur(f"q2_top{i}_act", f"Contribution rattachée par l'activité, priorité n° {i}", r["activité"],
              f"{S2}/company_priorities")
        F.eur(f"q2_top{i}_app", f"Contribution rattachée par l'appel, priorité n° {i}", r["appel"],
              f"{S2}/company_priorities")
    gaps = pd.concat([pv.sort_values("ecart", ascending=False).head(5), pv.sort_values("ecart").head(5)])
    T["q2_ecarts"] = {"titre": "Plus forts écarts entre activité et appel (au-delà, puis en deçà)",
                      "colonnes": ["Priorité", "Selon l'activité", "Selon l'appel", "Écart"],
                      "lignes": [[f"{i} {pmap[i]['name_fr']}", feur(r["activité"]), feur(r["appel"]),
                                  feur(r["ecart"])] for i, r in gaps.iterrows()],
                      "source": f"{S2}/company_priorities"}
    for i, (pid, r) in enumerate(pv.sort_values("ecart", ascending=False).head(3).iterrows(), 1):
        F.txt(f"q2_plus{i}_nom", f"Priorité n° {i} servie par l'activité au-delà des appels",
              f"{pid} {pmap[pid]['name_fr']}", f"{S2}/company_priorities")
        F.eur(f"q2_plus{i}_ecart", f"Écart activité − appel, priorité n° {i} (au-delà)", r["ecart"],
              f"{S2}/company_priorities")
    for i, (pid, r) in enumerate(pv.sort_values("ecart").head(3).iterrows(), 1):
        F.txt(f"q2_moins{i}_nom", f"Priorité n° {i} servie par l'activité en deçà des appels",
              f"{pid} {pmap[pid]['name_fr']}", f"{S2}/company_priorities")
        F.eur(f"q2_moins{i}_ecart", f"Écart appel − activité, priorité n° {i} (en deçà)", -r["ecart"],
              f"{S2}/company_priorities")
    never = [p for p in pmap if pv["activité"].get(p, 0) == 0]
    F.n("q2_jamais", "Priorités servies par aucune activité d'entreprise", len(never), f"{S2}/company_priorities")
    F.txt("q2_jamais_liste", "Priorités servies par aucune activité d'entreprise",
          ", ".join(f"{p} {pmap[p]['name_fr']}" for p in never), f"{S2}/company_priorities")
    # priorités sans appel mais servies par l'activité (écart discours / financement)
    unc_ids = set(unc.priority_id)
    served = pv[pv.index.isin(unc_ids) & (pv["activité"] > 0)].sort_values("activité", ascending=False)
    F.n("ecart_sans_appel_servies", "Priorités sans appel « décliné » mais servies par l'activité d'entreprises",
        len(served), f"{S1}/priorities_summary × {S2}/company_priorities")
    if len(served):
        F.txt("ecart_sans_appel_servie1", "La plus servie de ces priorités",
              f"{served.index[0]} {pmap[served.index[0]]['name_fr']}", f"{S2}/company_priorities")
        F.eur("ecart_sans_appel_servie1_eur", "Contribution rattachée par l'activité à cette priorité",
              served["activité"].iloc[0], f"{S2}/company_priorities")
    topc = comp.sort_values("eu_contribution_eur", ascending=False).head(15)
    T["q2_entreprises"] = {"titre": "Quinze premières entreprises par contribution UE",
                           "colonnes": ["Entreprise", "Pays", "Projets", "Contribution", "Activité alignée",
                                        "Profil"],
                           "lignes": [[r.name, r.country, fnum(r.n_projects), feur(r.eu_contribution_eur),
                                       fpct(r.share_activity_aligned or 0, 0), r.profile] for r in topc.itertuples()],
                           "source": f"{S2}/companies_summary (noms des personnes masqués)"}
    om = q2d / "origin" / "missing_topics.parquet"
    if om.exists():
        mt = pd.read_parquet(om)
        F.n("q2_origine_topics", "Appels d'origine ajoutés hors Q1 (avant 2023, EIC Accelerator)",
            int((mt.kind != "attribution directe").sum()), f"{S2}/origin/missing_topics")
    F.txt("q2_run", f"Exécution Q2 {v2['kind']}", v2["run_id"],
          f"{S2}/{'VALIDATED' if v2['kind'] == 'validée' else 'PUBLISHED'}")
    F.txt("seuils", "Seuils de catégorie (décliné / partiel)",
          f"{fnum(m1['thresholds']['declined'], 2)} / {fnum(m1['thresholds']['partial'], 2)}", f"{S1}/meta.json")
    return F, T
