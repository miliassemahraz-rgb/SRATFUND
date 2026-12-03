"""Document de revue de J2 (Q1 : priorités → appels), en français, à partir des sorties de run_q1.

Tous les chiffres viennent des tables de results/q1/{version} ; chaque exemple cite ses deux passages.
"""
from __future__ import annotations

import json

import pandas as pd

from ..config import PROCESSED, RESULTS
from ..sources.ft import envelope_total
from ..taxonomy.freeze import current
from .q1 import evident_cases


def _pct(a, b) -> str:
    return f"{100 * a / b:.1f} %" if b else "n.d."


def _eur(x) -> str:
    return f"{x / 1e9:.2f} Md€".replace(".", ",") if abs(x) >= 1e9 else f"{x / 1e6:.1f} M€".replace(".", ",")


def build_review(run, n_evident: int = 20) -> dict:
    tax = current()
    base = RESULTS / "q1" / tax["version"]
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
         "| Programme | Appels 2024-2026 | Orphelins | Part | Témoin 2023 : part d'orphelins |", "|---|---|---|---|---|"]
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
          f"Priorités couvertes (au moins un appel « décliné ») : {int(ps.covered.sum())} sur {len(ps)}.", "",
          "### Priorités avec le plus d'appels 2024-2026", "",
          "| Priorité | Domaine | Déclinés | Partiels | Budget pondéré |", "|---|---|---|---|---|"]
    for r in ps.sort_values("n_calls_2024_2026", ascending=False).head(20).itertuples():
        L.append(f"| {r.priority_id} {r.name_fr} | {r.domain_fr} | {r.n_calls_declined} | {r.n_calls_partial} | "
                 f"{_eur(r.budget_weighted_eur)} |")
    L += ["", "Budget pondéré : le budget d'un appel est réparti entre ses priorités au prorata des scores "
              "(additif sur les priorités).", "",
          "### Priorités déclarées sans aucun appel « décliné » (écart discours / financement)", ""]
    for r in ps[~ps.covered].sort_values(["domain_fr", "priority_id"]).itertuples():
        L.append(f"- {r.priority_id} {r.name_fr} ({r.domain_fr}) : {r.n_calls_partial} appels partiels, "
                 f"première mention {r.first_declared}")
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
