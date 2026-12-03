"""Document de revue de J2 (Q1 : priorités → appels), en français, à partir des sorties de run_q1.

Tous les chiffres viennent des tables de results/q1/{version} ; chaque exemple cite ses deux passages.
"""
from __future__ import annotations

import json

import pandas as pd

from ..config import PROCESSED, RESULTS
from ..sources.ft import envelope_total
from ..taxonomy.freeze import current
from .q1 import evident_cases, summarise


def _pct(a, b) -> str:
    return f"{100 * a / b:.1f} %" if b else "n.d."


def _eur(x) -> str:
    return f"{x / 1e9:.2f} Md€".replace(".", ",") if abs(x) >= 1e9 else f"{x / 1e6:.1f} M€".replace(".", ",")


def _by_year(links: pd.DataFrame, ps: pd.DataFrame) -> list[str]:
    """Appels « décliné » par année d'ouverture, pour les priorités les plus déclinées, avec la première mention."""
    d = links[(links.category == "décliné") & (links.window == "2024-2026")]
    t = d.groupby(["priority_id", "opening_year"]).topic_id.nunique().unstack(fill_value=0)
    years = [y for y in (2024, 2025, 2026) if y in t.columns]
    t = t.reindex(columns=years, fill_value=0)
    t["total"] = t.sum(axis=1)
    meta = ps.set_index("priority_id")
    L = ["", "## Évolution par année d'ouverture des appels", "",
         "Appels « décliné » par année, pour les 25 priorités les plus déclinées. La première mention est la date "
         "du plus ancien texte de la Commission rattaché à la priorité ; une priorité déclarée en 2025 et déclinée "
         "dès 2024 reprend un thème déjà présent dans les appels plutôt qu'elle ne l'a lancé.", "",
         "| Priorité | Première mention | " + " | ".join(str(y) for y in years) + " | Total |",
         "|---|---|" + "---|" * len(years) + "---|"]
    for pid, r in t.sort_values("total", ascending=False).head(25).iterrows():
        L.append(f"| {pid} {meta.name_fr.get(pid, '')} | {meta.first_declared.get(pid, '')} | "
                 + " | ".join(str(int(r[y])) for y in years) + f" | {int(r.total)} |")
    late = [pid for pid in t.index if str(meta.first_declared.get(pid, ""))[:4] >= "2025"
            and years and t.loc[pid, years[0]] > 0]
    if late:
        L += ["", f"Priorités dont la première mention date de 2025 ou après, mais déjà déclinées par des appels "
                  f"ouverts en 2024 : {len(late)} (" + ", ".join(late[:20]) + ("…" if len(late) > 20 else "") + ")."]
    return L


def _compare(links: pd.DataFrame, cs: pd.DataFrame, ps: pd.DataFrame, ref_dir) -> list[str]:
    """Effet de l'élargissement de la présélection (k = 10 → k actuel) : même taxonomie, même prompt."""
    if not (ref_dir / "links.parquet").exists():
        return []
    l0 = pd.read_parquet(ref_dir / "links.parquet")
    c0 = pd.read_parquet(ref_dir / "calls_summary.parquet")
    p0 = pd.read_parquet(ref_dir / "priorities_summary.parquet")
    k0 = json.loads((ref_dir / "meta.json").read_text(encoding="utf-8"))["thresholds"]["preselection_k"]
    k1 = links.groupby("topic_id").priority_id.nunique().median()
    cur0, cur1 = c0[c0.window == "2024-2026"], cs[cs.window == "2024-2026"]
    def n(df, cat):
        return int((df.category == cat).sum())
    common = l0.merge(links, on=["topic_id", "priority_id"], suffixes=("_0", "_1"))
    agree = (common.category_0 == common.category_1).mean() if len(common) else float("nan")
    new = links.merge(l0[["topic_id", "priority_id"]], on=["topic_id", "priority_id"], how="left", indicator=True)
    new = new[new._merge == "left_only"]
    gained = sorted(set(ps[ps.covered].priority_id) - set(p0[p0.covered].priority_id))
    lost = sorted(set(p0[p0.covered].priority_id) - set(ps[ps.covered].priority_id))
    o0 = set(cur0[cur0.orphan].topic_id)
    o1 = set(cur1[cur1.orphan].topic_id)
    names = dict(zip(ps.priority_id, ps.name_fr))
    return ["", f"## Effet de l'élargissement de la présélection (k = {k0} → {int(k1)})", "",
            "| | k = %d | k = %d |" % (k0, int(k1)), "|---|---|---|",
            f"| Couples « décliné » | {n(l0, 'décliné')} | {n(links, 'décliné')} |",
            f"| Couples « partiellement décliné » | {n(l0, 'partiellement décliné')} | "
            f"{n(links, 'partiellement décliné')} |",
            f"| Priorités couvertes | {int(p0.covered.sum())} | {int(ps.covered.sum())} |",
            f"| Appels orphelins 2024-2026 | {len(o0)} | {len(o1)} |", "",
            f"- Couples évalués dans les deux exécutions : {len(common)} ; même catégorie : {_pct(agree, 1)}.",
            f"- Couples nouveaux (candidats entre le rang {k0 + 1} et {int(k1)}) : {len(new)} ; dont « décliné » "
            f"{n(new, 'décliné')}, « partiellement » {n(new, 'partiellement décliné')}.",
            f"- Appels qui cessent d'être orphelins : {len(o0 - o1)} ; appels qui le deviennent : {len(o1 - o0)}.",
            "- Priorités nouvellement couvertes : " + (", ".join(f"{p} {names.get(p, '')}" for p in gained) or "aucune")
            + ".",
            "- Priorités qui ne le sont plus : " + (", ".join(f"{p} {names.get(p, '')}" for p in lost) or "aucune")
            + "."]


def resummarise(d, tax: dict) -> None:
    """Recalcule les tables de synthèse à partir des liens (sans appel au modèle) avec les règles en vigueur."""
    from ..config import settings
    links = pd.read_parquet(d / "links.parquet")
    calls = pd.read_parquet(PROCESSED / "calls.parquet")
    calls = calls[calls.topic_id.isin(set(links.topic_id)) | calls.has_text]
    analysed = calls[calls.topic_id.isin(set(links.topic_id))]
    out = summarise(links, analysed, tax["priorities"], settings())
    out["calls"].to_parquet(d / "calls_summary.parquet", index=False)
    out["priorities"].to_parquet(d / "priorities_summary.parquet", index=False)


def build_review(run, n_evident: int = 20) -> dict:
    tax = current()
    base = RESULTS / "q1" / tax["version"]
    for d in (base, base.parent / "archive" / f"{tax['version']}-k10"):
        if (d / "links.parquet").exists():
            resummarise(d, tax)
    links = pd.read_parquet(base / "links.parquet")
    cs = pd.read_parquet(base / "calls_summary.parquet")
    ps = pd.read_parquet(base / "priorities_summary.parquet")
    meta = json.loads((base / "meta.json").read_text(encoding="utf-8"))
    calls = pd.read_parquet(PROCESSED / "calls.parquet")
    man = pd.read_parquet(PROCESSED / "corpus_manifest.parquet")
    titles = dict(zip(man.doc_id, man.title))
    ev = evident_cases(run, n=n_evident)

    cur = cs[cs.window == "2024-2026"]
    ctl = cs[cs.window == "témoin 2023"]
    linked = links[links.category != "non décliné"]
    L = [f"# Q1 : priorités de la Commission et appels, taxonomie {tax['version']} (à valider)", "",
         f"Exécution {meta['run_id']}, modèle {meta['model']}, prompt {meta['prompt_version']}. "
         f"Seuils : décliné ≥ {meta['thresholds']['declined']}, partiellement décliné ≥ {meta['thresholds']['partial']}.",
         "", "Un score élevé indique qu'un appel reprend une priorité déclarée ; il n'établit pas que la priorité "
         "a causé l'appel. La validation est automatique : la fiabilité réelle n'est pas mesurée par un échantillon "
         "manuel (choix du commanditaire).", "",
         "## Volumes et contrôles", "",
         f"- Appels analysés : {meta['calls_analysed']} ; sans texte, exclus : {meta['calls_excluded_no_text']} ; "
         f"requêtes en échec : {meta['calls_failed']}.",
         f"- Couples priorité-appel évalués : {len(links)} ; décliné : {(links.category == 'décliné').sum()} ; "
         f"partiellement décliné : {(links.category == 'partiellement décliné').sum()}.",
         f"- Citations de l'appel vérifiées mot à mot : {_pct(linked.call_quote_verified.sum(), len(linked))} des couples "
         f"« décliné » ou « partiellement décliné » (les couples « non décliné » n'ont pas de citation).",
         f"- Stabilité (répétition sur {meta['stability'].get('échantillon')} appels, ordre des candidats permuté) : "
         f"écart moyen de score {meta['stability'].get('écart_moyen', 0):.3f}, accord de catégorie "
         f"{100 * meta['stability'].get('accord_catégorie', 0):.1f} %.",
         f"- Cas évidents construits par l'outil : {ev['classés_décliné']} sur {ev['cas']} classés « décliné » "
         f"(présélection correcte : {ev['présélection_correcte']} sur {ev['cas']}).", "",
         "## Appels orphelins (aucune priorité déclinée ni partiellement déclinée)", "",
         "| Programme | Appels 2024-2026 | Orphelins | Part | Témoin 2023 : part d'orphelins |", "|---|---|---|---|---|---|"]
    for prog, g in cur.groupby("programme"):
        c2 = ctl[ctl.programme == prog]
        L.append(f"| {prog} | {len(g)} | {int(g.orphan.sum())} | {_pct(g.orphan.sum(), len(g))} | "
                 f"{_pct(c2.orphan.sum(), len(c2)) if len(c2) else 'n.d.'} |")
    L.append(f"| **Total** | {len(cur)} | {int(cur.orphan.sum())} | {_pct(cur.orphan.sum(), len(cur))} | "
             f"{_pct(ctl.orphan.sum(), len(ctl))} |")
    cw = calls[calls.window == "2024-2026"]
    absent = cw[~cw.has_text].groupby("programme").size()
    if len(absent):
        L += ["", "Appels 2024-2026 exclus faute de texte sur leur fiche : " + ", ".join(
            f"{p} {n} (budget {_eur(envelope_total(cw[(cw.programme == p) & ~cw.has_text]))})" for p, n in absent.items())
            + ". Un programme dont tous les appels sont dans ce cas n'apparaît pas dans le tableau."]
    if meta.get("failures"):
        L += ["", "Requêtes en échec (appel non classé) : " + "; ".join(
            f"{f['topic_id']} (refus du modèle, politique d'usage)" if "can't help" in f["raison"]
            else f"{f['topic_id']} ({f['raison'][:80]})" for f in meta["failures"]) + "."]
    orph_budget = envelope_total(cw[cw.topic_id.isin(set(cur[cur.orphan].topic_id))])
    L += ["", f"Budget indicatif des appels orphelins 2024-2026 : {_eur(orph_budget)} sur "
              f"{_eur(envelope_total(cw))}.", ""]

    L += ["## Priorités et appels", "",
          f"Priorités couvertes (au moins un appel 2024-2026 « décliné ») : {int(ps.covered.sum())} sur {len(ps)}. "
          "Les comptes par priorité portent sur 2024-2026 ; le témoin 2023 est en dernière colonne.", "",
          "### Priorités avec le plus d'appels 2024-2026", "",
          "| Priorité | Domaine | Déclinés | Partiels | Budget pondéré | Témoin 2023 : déclinés |", "|---|---|---|---|---|---|"]
    for r in ps.sort_values("n_calls_2024_2026", ascending=False).head(20).itertuples():
        L.append(f"| {r.priority_id} {r.name_fr} | {r.domain_fr} | {r.n_calls_declined} | {r.n_calls_partial} | "
                 f"{_eur(r.budget_weighted_eur)} | {r.n_calls_control_2023_declined} |")
    L += ["", "Budget pondéré : le budget d'un appel est réparti entre ses priorités au prorata des scores "
              "(additif sur les priorités).", "",
          "### Priorités déclarées sans aucun appel « décliné » (écart discours / financement)", ""]
    for r in ps[~ps.covered].sort_values(["domain_fr", "priority_id"]).itertuples():
        L.append(f"- {r.priority_id} {r.name_fr} ({r.domain_fr}) : {r.n_calls_partial} appels partiels, "
                 f"première mention {r.first_declared}")
    L += _by_year(links, ps)
    L += _compare(links, cs, ps, base.parent / "archive" / f"{tax['version']}-k10")
    L += ["", "## Exemples (citations des deux côtés)", ""]
    for r in linked[linked.category == "décliné"].sort_values("confidence", ascending=False) \
            .drop_duplicates("priority_id").head(12).itertuples():
        L += [f"**{r.priority_id} {r.priority_name_fr}** ↔ **{r.topic_id}** ({r.programme}, {r.opening_date}), "
              f"score {r.score:.2f}, confiance {r.confidence:.2f}", "",
              f"> Commission : « {r.priority_quote} » ({titles.get(r.priority_doc, r.priority_doc)}, "
              f"{r.priority_doc_date})", ">",
              f"> Appel : « {r.call_quote} »", ""]
    L += ["## Pour valider", "", "Si ces résultats conviennent : valider J2 ; Q2 (priorités → entreprises) sera "
          "lancé ensuite. Les seuils restent réglables (`config/settings.yaml`, section verdicts)."]
    out = base / "REVUE_Q1.md"
    out.write_text("\n".join(L), encoding="utf-8")
    run.output("revue_q1", path=str(out))
    return {"path": out, "evident": ev, "orphans_2024_2026": int(cur.orphan.sum()), "covered": int(ps.covered.sum())}
