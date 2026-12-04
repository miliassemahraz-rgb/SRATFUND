"""Document de revue de Q2 (J3) : périmètre, qualité, comparaison des deux signaux, entreprises, exemples à relire."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from ..config import RESULTS
from ..taxonomy.freeze import current
from . import persons
from .q2 import LINKED, STATUS, call_signal, scope, summarise
from .review_q1 import _eur


def _pct(a, b) -> str:
    return f"{100 * a / b:.1f} %".replace(".", ",").replace(",0 %", " %") if b else "n.d."


def resummarise(d) -> dict:
    """Recalcule les synthèses Q2 depuis les liens d'activité (sans appel au modèle), noms des personnes masqués."""
    tax = current()
    act = pd.read_parquet(d / "activity_links.parquet")
    allp, parts = scope()
    projects = allp[allp.project_id.isin(set(act.project_id))]
    q1, q1_calls = call_signal(Path(d).name)
    out = summarise(projects, parts, act, q1, q1_calls)
    out["companies_summary"] = persons.mask(out["companies_summary"])
    out["companies_summary"]["natural_person"] = out["companies_summary"].pic.astype(str).isin(persons.flags())
    for name, df in out.items():
        df.to_parquet(d / f"{name}.parquet", index=False)
    return out


def _table(df: pd.DataFrame) -> list[str]:
    cols = list(df.columns)
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for r in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v).replace("|", "/").replace("\n", " ") for v in r) + " |")
    return lines


def _examples(ps, act, pmap, status: str, n: int = 5) -> list[str]:
    sub = ps[ps.status == status].sort_values("eu_contribution_eur", ascending=False).head(n)
    out = []
    for r in sub.itertuples():
        out.append(f"- **{r.acronym or r.project_id}** ({r.programme}, {r.topic_id}, {_eur(r.eu_contribution_eur or 0)}) "
                   f"[{r.project_id}]({r.url})")
        out.append(f"  - appel : {', '.join(pmap[p]['name_fr'] for p in r.call_priorities) or 'aucune priorité'}")
        a = act[(act.project_id == r.project_id) & act.category.isin(LINKED)].sort_values("score", ascending=False)
        if a.empty:
            best = act[act.project_id == r.project_id].sort_values("score", ascending=False).head(1)
            for b in best.itertuples():
                out.append(f"  - activité : aucune priorité (meilleur score {b.score:.2f}, {b.priority_name_fr} : "
                           f"{b.justification})")
        for b in a.head(2).itertuples():
            out.append(f"  - activité : {b.priority_name_fr} ({b.score:.2f}) « {b.project_quote} »")
    return out


def build_review(run) -> dict:
    tax = current()
    pmap = {p["priority_id"]: p for p in tax["priorities"]}
    d = RESULTS / "q2" / tax["version"]
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    out = resummarise(d)
    ps, comp, cpp = out["projects_summary"], out["companies_summary"], out["company_priorities"]
    act = pd.read_parquet(d / "activity_links.parquet")
    linked = act[act.category.isin(LINKED)]
    tot_eur = comp.eu_contribution_eur.sum()

    L = [f"# Revue de Q2 : priorités et entreprises financées (taxonomie {tax['version']})", "",
         f"Exécution {meta['run_id']}, modèle {meta['model']}, prompt {meta['prompt_version']}, "
         f"Q1 validé {meta['q1_validated']['run_id']}. Décision H-21 ; noms des personnes masqués (H-22).", ""]
    if meta.get("sample"):
        L += [f"> Essai sur {meta['sample']} projets tirés au hasard : chiffres non représentatifs.", ""]

    L += ["## Périmètre et qualité", "",
          f"- Projets 2024-2026 avec au moins une entreprise UE-27 : {meta['projects_in_scope']} ; analysés "
          f"{meta['projects_analysed']} ; exclus sans description {meta['projects_excluded_no_text']} ; "
          f"en échec {meta['projects_failed']}.",
          f"- Entreprises couvertes : {len(comp)} ({_eur(tot_eur)} de contribution UE), dont "
          f"{int(comp.natural_person.sum())} entreprise(s) individuelle(s) au nom d'une personne (nom masqué).",
          f"- Couples projet-priorité évalués : {len(act)} ; décliné {int((act.category == 'décliné').sum())}, "
          f"partiel {int((act.category == 'partiellement décliné').sum())}.",
          f"- Citations du projet vérifiées mot à mot : {_pct(linked.project_quote_verified.sum(), len(linked))} "
          f"des couples liés.",
          f"- Stabilité (variante, {meta['stability']['échantillon']} projets) : écart moyen de score "
          f"{(meta['stability']['écart_moyen'] or 0):.3f}".replace(".", ",") + ", même catégorie "
          f"{_pct(meta['stability']['accord_catégorie'] or 0, 1)}.",
          f"- Confiance moyenne des couples liés : {linked.confidence.mean():.2f}.".replace(".", ",", 1), ""]
    if meta["failures"]:
        L += ["Échecs : " + "; ".join(f"{f['project_id']} ({f['raison'][:80]})" for f in meta["failures"]), ""]

    od = d / "origin"
    if (od / "missing_topics.parquet").exists():
        mt = pd.read_parquet(od / "missing_topics.parquet")
        om = json.loads((od / "meta.json").read_text(encoding="utf-8"))
        g = mt.groupby("kind").agg(t=("topic_id", "count"), p=("projets", "sum"))
        L += ["### Appels d'origine hors Q1 (H-23)", "",
              "Appels d'origine des projets absents de Q1, classés avec la même méthode sans modifier Q1 validé : "
              + "; ".join(f"{k} {int(r.t)} topics ({int(r.p)} projets)" for k, r in g.iterrows())
              + f". Classés : {om.get('calls_analysed')}, sans texte : {om.get('calls_excluded_no_text')}. "
              "EIC Accelerator : texte du programme de travail EIC de l'année. EIC Accelerator Open n'a « aucune "
              "priorité thématique prédéfinie » : traité comme appel sans thème (décision du 4/12/2026).", ""]
    L += ["## Les deux signaux, projet par projet", "",
          "| Statut | Signification | Projets | Contribution UE des entreprises |", "|---|---|---|---|"]
    eur_by = {s: comp[f"eur_{s}"].sum() for s in STATUS}
    for s, txt in STATUS.items():
        n = int((ps.status == s).sum())
        L.append(f"| {s} | {txt} | {n} ({_pct(n, len(ps))}) | {_eur(eur_by[s])} ({_pct(eur_by[s], tot_eur)}) |")
    L += ["", "Par programme (part des projets) :", ""]
    pt = pd.crosstab(ps.programme, ps.status, normalize="index").mul(100).round(1).astype(str).replace(
        r"\.", ",", regex=True) + " %"
    pt.insert(0, "projets", ps.programme.value_counts())
    L += _table(pt.reset_index()) + [""]

    L += ["## Entreprises", "",
          f"- Part de la contribution UE dont l'activité sert au moins une priorité : "
          f"{_pct((comp.share_activity_aligned.fillna(0) * comp.eu_contribution_eur).sum(), tot_eur)}.",
          f"- Part concordante (activité et appel d'accord) : {_pct(eur_by['concordant'], tot_eur)}.",
          "", "Profil dominant (statut qui porte le plus de contribution) :", ""]
    prof = comp.groupby("profile").agg(entreprises=("pic", "count"), contribution=("eu_contribution_eur", "sum"))
    prof["contribution"] = prof.contribution.map(_eur)
    L += _table(prof.reset_index()) + ["", "Vingt premières entreprises par contribution UE :", ""]
    top = comp.sort_values("eu_contribution_eur", ascending=False).head(20)
    top = pd.DataFrame({"entreprise": top.name, "pays": top.country, "projets": top.n_projects.astype(int),
                        "contribution": top.eu_contribution_eur.map(_eur),
                        "part alignée": top.share_activity_aligned.map(lambda x: _pct(x or 0, 1)),
                        "profil": top.profile})
    L += _table(top) + [""]

    L += ["## Priorités : appel et activité", "",
          "Contribution UE des entreprises rattachée à chaque priorité par chaque signal (vingt premières). "
          "Un écart positif signale une priorité servie par l'activité au-delà de ce que les appels déclinent.", ""]
    pv = cpp.pivot_table(index="priority_id", columns="signal", values="eur", aggfunc="sum").fillna(0)
    for c in ("activité", "appel"):
        if c not in pv:
            pv[c] = 0.0
    pv["écart"] = pv["activité"] - pv["appel"]
    pv = pv.sort_values("activité", ascending=False)
    view = lambda t: pd.DataFrame({"priorité": [f"{i} {pmap[i]['name_fr']}" for i in t.index],
                                   "activité": t["activité"].map(_eur), "appel": t["appel"].map(_eur),
                                   "écart": t["écart"].map(_eur)})
    L += _table(view(pv.head(20))) + ["", "Plus forts écarts (activité au-delà des appels, puis l'inverse) :", ""]
    L += _table(view(pd.concat([pv.sort_values("écart", ascending=False).head(5),
                                pv.sort_values("écart").head(5)]))) + [""]
    never = [p for p in pmap if pv.get("activité", pd.Series(dtype=float)).get(p, 0) == 0]
    L += [f"Priorités servies par aucune activité d'entreprise : {len(never)} sur {len(pmap)}"
          + (f" ({', '.join(never[:30])}{'…' if len(never) > 30 else ''})." if never else "."), ""]

    L += ["## Exemples à relire", "",
          "Les plus gros projets de chaque statut de désaccord, avec les citations. À relire pour juger si le "
          "désaccord est réel.", ""]
    for s in ("réorienté", "hors priorités", "appel orphelin, activité alignée"):
        L += [f"### {s}", ""] + _examples(ps, act, pmap, s) + [""]

    L += ["## Points à valider (J3)", "",
          "1. Les six statuts de comparaison et leur lecture.",
          "2. H-22 : masquer le nom des entreprises individuelles au nom d'une personne (détection par le modèle, "
          "faux positifs possibles, toujours du côté prudent).",
          "3. Agrégation par entreprise au prorata de sa contribution UE ; répartition égale entre les priorités "
          "d'un projet dans la table entreprise × priorité.", ""]
    path = d / "REVUE_Q2.md"
    path.write_text("\n".join(L), encoding="utf-8")
    run.output("q2-review", path=str(path))
    return {"path": path, "projects": len(ps), "companies": len(comp),
            "statuses": ps.status.value_counts().to_dict()}
