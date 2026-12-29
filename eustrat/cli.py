"""Point d'entrée : python -m eustrat <commande>. Chaque commande crée un enregistrement dans data/runs/."""
from __future__ import annotations

import argparse
import logging
import os

from .config import CONFIG_DIR, ensure_dirs, settings
from .runlog import run

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")


def cmd_corpus_candidates(args):
    from .corpus.candidates import list_candidates
    p = settings()["period"]
    with run("corpus-candidates") as r:
        df = list_candidates(p["start"], p["end"])
        path = CONFIG_DIR / "corpus_candidates.csv"
        if path.exists() and not args.force:
            raise SystemExit(f"{path} existe déjà (liste figée). Utiliser --force pour la régénérer.")
        df.to_csv(path, index=False)
        r.output("corpus_candidates", path=str(path), rows=len(df))
        r.count("decisions", df.decision.value_counts().to_dict())
        print(df.decision.value_counts().to_string())


def cmd_corpus_collect(args):
    from .corpus.collect import collect
    p = settings()["period"]
    with run("corpus-collect") as r:
        df = collect(p["start"], p["end"], r)
        r.count("documents", df.status.eq("ok").sum())
        r.count("failures", (~df.status.eq("ok")).sum())
        r.output("corpus_manifest", rows=len(df))
        print(df.groupby("type").status.value_counts().to_string())


def cmd_corpus_segment(args):
    from .corpus.segment import segment_all
    with run("corpus-segment") as r:
        df = segment_all()
        r.count("units", len(df))
        r.output("corpus_units", rows=len(df), docs=df.doc_id.nunique())
        print(f"{len(df)} unités dans {df.doc_id.nunique()} documents")


def cmd_taxonomy_extract(args):
    from .taxonomy.extract import extract_commitments
    with run("taxonomy-extract") as r:
        df = extract_commitments(r, limit_docs=args.limit)
        print(f"{len(df)} engagements extraits")


def cmd_taxonomy_build(args):
    from .taxonomy.build import build_taxonomy
    with run("taxonomy-build") as r:
        tax = build_taxonomy(r, version=args.version)
        print(f"taxonomie {tax['version']} : {len(tax['priorities'])} priorités")


def cmd_taxonomy_recover(args):
    from .taxonomy.recover import recover
    with run("taxonomy-recover") as r:
        res = recover(r, version=args.version)
        print(f"récupération : {res}")


def cmd_taxonomy_reextract(args):
    from .forecast.assign import reextract_v1
    with run("taxonomy-reextract") as r:
        st = reextract_v1(r)
        print(f"v1 : {st['avant']} -> {st['apres']} engagements ; {st['reutilises']} rattachements réutilisés, "
              f"{st['nouveaux']} nouveaux dont {st['nouveaux_rattaches']} rattachés ; {st['anciens_absents']} absents")


def cmd_taxonomy_recount(args):
    from .taxonomy.recount import apply
    with run("taxonomy-recount") as r:
        rc = apply(r, version=args.version)
        print(f"taxonomie {args.version} : {len(rc['avant'])} compteurs mis à jour ; {rc['a_relire']}")


def cmd_taxonomy_validate(args):
    from .taxonomy.freeze import validate
    with run("taxonomy-validate") as r:
        tax = validate(args.version)
        r.output("taxonomy", version=tax["version"], sha256=tax["sha256"])
        print(f"taxonomie {tax['version']} validée et figée (empreinte {tax['sha256'][:16]})")


STAGES = ("calls", "ft_projects", "ft_participants", "cordis_projects", "cordis_participants", "fts")


def collect_stage(r, refresh: bool, tolerate_missing: bool = True) -> dict:
    """Collecte des sources dans data/processed/stage (étapes conservées : une reprise ne recollecte pas ce qui est
    acquis). `tolerate_missing=False` (mise à jour mensuelle) : une source indisponible est un échec."""
    import pandas as pd
    from .config import PROCESSED
    from .http import SourceError
    from .sources import cordis, fts, ft
    p = settings()["period"]
    stage = PROCESSED / "stage"
    stage.mkdir(parents=True, exist_ok=True)

    def cached(name, fn):
        f = stage / f"{name}.parquet"
        if f.exists() and not refresh:
            return pd.read_parquet(f)
        df = fn()
        df.to_parquet(f, index=False)
        return df

    out = {"calls": cached("calls", lambda: ft.collect_calls(since=p["control_group_calls_from"], run=r))}
    r.count("calls", len(out["calls"]))
    try:
        out["ft_projects"] = cached("ft_projects", lambda: ft.collect_projects(r)[0])
        out["ft_participants"] = cached("ft_participants", lambda: ft.collect_projects(r)[1])
    except SourceError as e:
        if not tolerate_missing:
            raise
        # source indisponible : on continue sans elle, l'absence est tracée et la prochaine exécution reprend
        r.warn(f"projets hors Horizon Europe non collectés : {e}")
        r.count("ft_projects_missing", True)
        out["ft_projects"], out["ft_participants"] = pd.DataFrame(), pd.DataFrame()
    out["cordis_projects"] = cached("cordis_projects", lambda: cordis.collect(r)[0])
    out["cordis_participants"] = cached("cordis_participants", lambda: cordis.collect(r)[1])
    out["fts"] = cached("fts", lambda: fts.collect([2024, 2025, 2026], r))
    return out


def build_from_stage(r, frames: dict | None = None) -> dict:
    import pandas as pd
    from . import dataset
    from .config import PROCESSED
    if frames is None:
        frames = {n: pd.read_parquet(PROCESSED / "stage" / f"{n}.parquet") for n in STAGES}
    projects = pd.concat([frames["cordis_projects"], frames["ft_projects"]], ignore_index=True)
    parts = pd.concat([frames["cordis_participants"], frames["ft_participants"]], ignore_index=True)
    return dataset.build(frames["calls"], projects, parts, frames["fts"], r)


def cmd_ingest(args):
    with run("ingest") as r:
        t = build_from_stage(r, collect_stage(r, refresh=args.refresh))
        print(t["coverage"].to_string(index=False))


def cmd_q1(args):
    from .matching.q1 import run_q1
    with run("q1") as r:
        res = run_q1(r, limit=getattr(args, "limit", None))  # refuse une taxonomie non validée
        m = res["meta"]
        print(f"Q1 : {m['calls_analysed']} appels analysés, {m['calls_failed']} en échec, "
              f"{m['calls_excluded_no_text']} sans texte")


def cmd_q1_review(args):
    from .matching.review_q1 import build_review
    with run("q1-review") as r:
        res = build_review(r)
        print(f"{res['path']} ; cas évidents {res['evident']} ; orphelins 2024-2026 {res['orphans_2024_2026']} ; "
              f"priorités couvertes {res['covered']}")


def cmd_q2(args):
    from .matching.q2 import run_q2
    with run("q2") as r:
        res = run_q2(r, limit=getattr(args, "limit", None))  # exige Q1 validé (J2)
        m = res["meta"]
        print(f"Q2 : {m['projects_analysed']} projets analysés, {m['projects_failed']} en échec, "
              f"{m['projects_excluded_no_text']} sans description")
        print(res["projects_summary"].status.value_counts().to_string())


def cmd_q2_origin(args):
    from .matching.origin import run_origin
    with run("q2-origin") as r:
        res = run_origin(r)
        m = res["missing"]
        print(m.groupby("kind").agg(topics=("topic_id", "count"), projets=("projets", "sum"),
                                    collectés=("collected", "sum")).to_string())
        print({k: res["meta"].get(k) for k in ("calls_analysed", "calls_excluded_no_text", "calls_failed")})


def cmd_q2_review(args):
    from .matching.review_q2 import build_review
    with run("q2-review") as r:
        res = build_review(r)
        print(f"{res['path']} ; {res['projects']} projets ; {res['companies']} entreprises ; {res['statuses']}")


def cmd_ask(args):
    from .ask import ask
    with run("ask") as r:
        from .llm import LLM
        res = ask(args.question, llm=LLM(r))
        print("SQL :", res["sql"])
        print(res["result"].head(15).to_string() if not res["result"].empty else "(aucune ligne)")
        print("Réponse :", res["reponse"] or res["erreur"])


def cmd_report(args):
    from .report.write import build_report
    with run("report") as r:
        res = build_report(r)
        print(f"{res['docx']}\n{res['pdf']}\n{res['faits']} faits")


def cmd_persons(args):
    from .matching.persons import detect
    with run("persons") as r:
        d = detect(r)
        print(f"{len(d)} entreprises ; {int(d.natural_person.sum())} au nom d'une personne ; "
              f"{int((~d.checked).sum())} non vérifiées")


def cmd_history_calls(args):
    from .forecast.history import history_calls
    with run("history-calls") as r:
        c = history_calls(r)
        print(f"{len(c)} appels 2021-2022 classés dans results/q1/historique")


def cmd_history_texts_candidates(args):
    from .forecast.history import history_candidates
    df = history_candidates(force=args.force)
    print(df.decision.value_counts().to_string())


def cmd_history_texts(args):
    from .forecast.history import history_texts
    with run("history-texts") as r:
        out = history_texts(r, reuse_texts=args.reuse_texts)
        print(f"{len(out)} engagements 2021-2023 ; {int(out.priority_id.notna().sum())} rattachés aux priorités v1")


def cmd_history_add_flagship(args):
    from .forecast.history import add_flagship_documents
    with run("history-add-flagship") as r:
        res = add_flagship_documents(r)
        print(f"documents ajoutés : {', '.join(res['ajoutes']) or 'aucun'}")
        print("introuvables ou non conformes : "
              + (", ".join(f"{x['celex']} ({x['statut']})" for x in res["introuvables"]) or "aucun"))
        print(f"{res['engagements']} engagements ajoutés, {res['rattaches']} rattachés aux priorités v1")


def cmd_forecast_sources(args):
    from .forecast.programme import mff_signals, programmed_calls
    if args.mff_commitments_only:
        from .forecast.programme import mff_commitments
        with run("forecast-sources") as r:
            m = mff_commitments(r)
            print(f"{len(m)} engagements du budget 2028-2034 ; {int(m.priority_id.notna().sum())} rattachés")
        return
    with run("forecast-sources") as r:
        c = programmed_calls(r)
        print(f"{len(c)} appels programmés 2027-2028 classés dans results/forecast/programmation")
        if not args.calls_only:
            m = mff_signals(r)
            print(f"{len(m)} engagements du budget 2028-2034 ; {int(m.priority_id.notna().sum())} rattachés")


def cmd_forecast_backtest(args):
    from .forecast.backtest import run_backtest
    with run("forecast-backtest") as r:
        res = run_backtest(r)
        for grp in ("modeles", "references"):
            for k, m in res["mesure_2026"][grp].items():
                print(grp, k, {a: round(b, 3) for a, b in m.items()})
        print("modèle retenu :", res["modele_retenu"])
        print("condition hors pli (H-33) :", ((res.get("regle_verdict") or {}).get("hors_pli") or {}).get("ok"))
        if res.get("mention_exploratoire"):
            print("mention :", res["mention_exploratoire"])
        print("adoption de R :", (res.get("adoption_R") or {}).get("adopte"))
        print("mention :", res.get("mention_J7"))
        print("tendances affichées :", res["tendances_affichees"])


def cmd_forecast(args):
    from .forecast.run import forecast
    from .versions import results_version
    with run("forecast") as r:
        res = forecast(r, args.version or results_version())
        fc = res["forecast"]
        print(fc[fc.horizon == "2027-2028"].head(10)[["priority_id", "rang", "tendance", "confiance"]].to_string())
        print(res["opportunities"].quadrant.value_counts().to_string())


def cmd_forecast_lissage(args):
    from .forecast.exploratoire import build
    from .versions import results_version
    with run("forecast-lissage") as r:
        res = build(r, args.version or results_version())
        meta, g, fiab = res["meta"], res["groupes"], res["fiabilite"]
        print("k retenu :", meta.get("k"))
        if len(g):
            print(g[["groupe", "effectif"]].to_string(index=False))
        if len(fiab):
            moy = fiab[fiab["cible"] == "moyenne"]
            print(moy.groupby("methode")["valeur"].mean().round(3).to_string())


def cmd_forecast_causalite(args):
    from .forecast.causalite import MENTION_CAUSALE, NON_ESTIMABLE
    from .forecast.causalite_run import build
    from .versions import results_version
    with run("forecast-causalite") as r:
        res = build(r, args.version or results_version())
        a, p = res["effet_apres"], res["placebos"]["p"]
        effet, bas, haut = (NON_ESTIMABLE if a[k] is None else f"{a[k]:.3f}" for k in ("effet", "bas", "haut"))
        print("décision :", res["decision"]["texte"])
        print(f"effet moyen après (écart de log) : {effet} ; intervalle à 95 % : {bas} à {haut}")
        print("part des placebos :", NON_ESTIMABLE if p is None else f"{p:.3f}")
        print("variante adoptée :", res["variante"]["adoptee"])
        print("mention :", MENTION_CAUSALE)


def cmd_forecast_note(args):
    from .forecast.note import build_note
    from .versions import results_version
    with run("forecast-note") as r:
        out = build_note(r, args.version or results_version())
        print(out["docx"], out["pdf"], f"{out['faits']} faits")


def cmd_monthly(args):
    """Mise à jour mensuelle (J5) : voir eustrat/update/monthly.py. Code de sortie 1 en cas d'échec."""
    from datetime import date
    from pathlib import Path
    from .update.monthly import run_monthly
    res = run_monthly(Path(args.etat), date.today(), simulate_format_change=args.simulate_format_change,
                      step_file=Path(args.step_file) if args.step_file else None)
    print(res["journal"].with_suffix(".md").read_text(encoding="utf-8"))
    if not res["ok"]:
        raise SystemExit(1)


def cmd_monthly_expired(args):
    """Appelé par scripts/monthly.sh quand l'étape Python expire ou est tuée : journal partiel, état, issue.
    Dernière ligne de la sortie : l'étape atteinte."""
    from datetime import date
    from pathlib import Path
    from .update.monthly import record_expiry
    print(record_expiry(Path(args.etat), Path(args.step_file), args.reason, date.today()))


def cmd_export(args):
    from .export import build
    with run("export") as r:
        res = build()
        r.output("export", path=str(res["xlsx"]), sheets=res["sheets"], missing=res["missing"])
        print(f"{res['xlsx']} : {', '.join(res['sheets']) or 'aucune table'}"
              + (f" ; pas encore produits : {', '.join(res['missing'])}" if res["missing"] else ""))


def cmd_estimate(args):
    from .estimate import report
    print(report())


def cmd_costs(args):
    from .llm import CostLedger
    print(CostLedger().summary())


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    ensure_dirs()
    ap = argparse.ArgumentParser(prog="eustrat")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("corpus-candidates", help="lister les communications candidates (CELLAR)")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_corpus_candidates)
    sub.add_parser("corpus-collect", help="télécharger les textes du corpus").set_defaults(func=cmd_corpus_collect)
    sub.add_parser("corpus-segment", help="découper le corpus en unités").set_defaults(func=cmd_corpus_segment)
    s = sub.add_parser("taxonomy-extract", help="extraire les engagements (LLM)")
    s.add_argument("--limit", type=int, default=None, help="limiter à N documents (test de la chaîne)")
    s.set_defaults(func=cmd_taxonomy_extract)
    s = sub.add_parser("taxonomy-build", help="construire la taxonomie (embeddings + LLM)")
    s.add_argument("--version", default="v1")
    s.set_defaults(func=cmd_taxonomy_build)
    s = sub.add_parser("taxonomy-recover", help="rattacher un à un les engagements exclus (avant validation)")
    s.add_argument("--version", default="v1")
    s.set_defaults(func=cmd_taxonomy_recover)
    sub.add_parser("taxonomy-reextract", help="réextraire le corpus v1 (cache) en gardant les rattachements existants"
                   ).set_defaults(func=cmd_taxonomy_reextract)
    s = sub.add_parser("taxonomy-recount", help="recalculer les compteurs de taxonomy.json depuis "
                       "commitments_assigned.parquet (priorités et preuves inchangées)")
    s.add_argument("--version", default="v1")
    s.set_defaults(func=cmd_taxonomy_recount)
    s = sub.add_parser("taxonomy-validate", help="valider et figer une taxonomie (décision du commanditaire)")
    s.add_argument("--version", default="v1")
    s.set_defaults(func=cmd_taxonomy_validate)
    s = sub.add_parser("ingest", help="collecter appels, projets, participants et FTS")
    s.add_argument("--refresh", action="store_true", help="tout recollecter (sinon reprise des étapes acquises)")
    s.set_defaults(func=cmd_ingest)
    s = sub.add_parser("q1", help="rapprocher priorités et appels (taxonomie validée requise)")
    s.add_argument("--limit", type=int, default=None, help="essai sur N appels")
    s.set_defaults(func=cmd_q1)
    sub.add_parser("q1-review", help="document de revue de Q1 (avec test des cas évidents)").set_defaults(func=cmd_q1_review)
    s = sub.add_parser("q2", help="rapprocher priorités et entreprises financées (Q1 validé requis)")
    s.add_argument("--limit", type=int, default=None, help="essai sur N projets")
    s.set_defaults(func=cmd_q2)
    sub.add_parser("q2-origin", help="classer les appels d'origine des projets absents de Q1 (H-23)").set_defaults(
        func=cmd_q2_origin)
    sub.add_parser("q2-review", help="document de revue de Q2 (J3)").set_defaults(func=cmd_q2_review)
    s = sub.add_parser("ask", help="poser une question en langage naturel sur les résultats (H-24)")
    s.add_argument("question")
    s.set_defaults(func=cmd_ask)
    sub.add_parser("report", help="rapport de synthèse Word et PDF (H-25)").set_defaults(func=cmd_report)
    sub.add_parser("persons", help="repérer les entreprises individuelles au nom d'une personne (H-22)").set_defaults(
        func=cmd_persons)
    sub.add_parser("history-calls", help="J6 : appels 2021-2022 classés (taxonomie v1)").set_defaults(
        func=cmd_history_calls)
    s = sub.add_parser("history-texts-candidates", help="J6 : communications 2021-2023 candidates (liste à figer)")
    s.add_argument("--force", action="store_true")
    s.set_defaults(func=cmd_history_texts_candidates)
    s = sub.add_parser("history-texts", help="J6 : textes 2021-2023 rattachés aux priorités v1")
    s.add_argument("--reuse-texts", action="store_true", help="textes déjà collectés et segmentés (réextraction)")
    s.set_defaults(func=cmd_history_texts)
    sub.add_parser("history-add-flagship",
                   help="H-38 : programmes de travail 2020 et 2021 ajoutés à l'historique (ajout seul)"
                   ).set_defaults(func=cmd_history_add_flagship)
    s = sub.add_parser("forecast-sources", help="J6 : appels programmés 2027-2028 et budget 2028-2034")
    s.add_argument("--calls-only", action="store_true")
    s.add_argument("--mff-commitments-only", action="store_true",
                   help="engagements du budget 2028-2034 seuls (textes déjà collectés ; ni appels ni enveloppes)")
    s.set_defaults(func=cmd_forecast_sources)
    sub.add_parser("forecast-backtest", help="J6 : test sur le passé (réglage 2025, mesure 2026)").set_defaults(
        func=cmd_forecast_backtest)
    s = sub.add_parser("forecast", help="J6 : prévisions, segments et opportunités (version publiée)")
    s.add_argument("--version", default=None)
    s.set_defaults(func=cmd_forecast)
    s = sub.add_parser("forecast-lissage", help="exploratoire : lissage SES/Holt et groupes d'entreprises (H-37)")
    s.add_argument("--version", default=None)
    s.set_defaults(func=cmd_forecast_lissage)
    s = sub.add_parser("forecast-causalite",
                       help="H-38 : effet des annonces phares sur le budget des appels (étude causale)")
    s.add_argument("--version", default=None)
    s.set_defaults(func=cmd_forecast_causalite)
    s = sub.add_parser("forecast-note", help="J6 : note stratégique (Word et PDF)")
    s.add_argument("--version", default=None)
    s.set_defaults(func=cmd_forecast_note)
    s = sub.add_parser("monthly", help="mise à jour mensuelle (J5) : état, collecte, contrôles, Q1, Q2, publication")
    s.add_argument("--etat", default="data/etat", help="worktree de la branche etat")
    s.add_argument("--simulate-format-change", action="store_true", help="test de l'alerte (colonne retirée)")
    s.add_argument("--step-file", default=None, help="fichier de l'étape en cours (lu en cas d'expiration)")
    s.set_defaults(func=cmd_monthly)
    s = sub.add_parser("monthly-expired", help="journal partiel et issue après expiration de la mise à jour (J5)")
    s.add_argument("--etat", default="data/etat")
    s.add_argument("--step-file", required=True)
    s.add_argument("--reason", required=True)
    s.set_defaults(func=cmd_monthly_expired)
    sub.add_parser("export", help="exporter les résultats en Excel et CSV").set_defaults(func=cmd_export)
    sub.add_parser("estimate", help="prévoir le coût d'API des étapes (sans appel)").set_defaults(func=cmd_estimate)
    sub.add_parser("costs", help="afficher le compteur de coûts d'API").set_defaults(func=cmd_costs)
    args = ap.parse_args(argv)
    args.func(args)
