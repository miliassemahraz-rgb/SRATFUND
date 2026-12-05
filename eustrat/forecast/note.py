"""Note stratégique J6 pour un cabinet de conseil en aides et subventions (Word et PDF).

Même garde-fou que le rapport (H-25) : chaque chiffre vient d'une fiche de faits calculée ici, le modèle rédige en
appelant les faits par identifiant ({F:id}) et tout chiffre écrit en dur fait rejeter le texte. Aucun nom
d'entreprise : les recommandations portent sur des types d'entreprises (segments).
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import date

import pandas as pd

from ..config import RESULTS, settings
from ..llm import LLM
from ..report.facts import Facts, feur, fnum
from ..report.write import HERE, REF, check, fill, to_pdf
from .envelopes import remark

SEGS = {"pme": "PME", "grandes": "grandes entreprises et ETI (non PME)", "ue13": "entreprises de l'UE-13",
        "nouveaux": "nouveaux entrants"}
SEG_SRC = {"pme": "pme", "grandes": "non_pme", "ue13": "ue13", "nouveaux": "nouvel_entrant"}
HZ = {"court": "2027-2028", "moyen": "2028-2034"}
NEW = {"B+": "bplus", "C": "c"}          # candidats de H-33 (variable des appels programmés de l'an prochain)

SYSTEM = """Tu rédiges, en français, une note de stratégie pour un cabinet de conseil qui aide des entreprises de
toute l'UE à obtenir des aides et subventions européennes. Lecteur : associé du cabinet, pressé, non spécialiste
des données. Ton direct et sobre, phrases courtes, pas de jargon, pas d'emphase.

Règle absolue sur les chiffres : tu n'écris aucun chiffre toi-même. Chaque nombre, montant, pourcentage ou nom de
priorité passe par un fait de la fiche, écrit {F:identifiant} ; il sera remplacé par sa valeur exacte. Tu peux
écrire des identifiants de priorité (P12) et des années (2027). N'utilise que des identifiants de la fiche.

Prudence : ce sont des prévisions. Un score n'établit pas de lien de cause à effet et sa fiabilité n'a pas été
vérifiée par des humains. Le moyen terme (2028-2034) n'a pas été testé : présente-le comme un scénario. Ne nomme
aucune entreprise."""

AIDES_SHOWN = "- aides : quelles aides devraient monter ou baisser et avec quelle fiabilité, 2 paragraphes ;"
AIDES_HIDDEN = ("- aides : les aides actuelles, les appels déjà programmés et la fiabilité du test sur le passé, "
                "sans aucune prévision, 2 paragraphes ;")
USER = """FICHE DE FAITS (identifiant | libellé | valeur)
{facts}

Rédige :
- resume : 4 à 5 constats clés pour le cabinet, une phrase chacun ;
- priorites : où vont les priorités de l'UE, à court et à moyen terme, 2 à 3 paragraphes ;
{aides}
- recommandations : pour chaque type d'entreprise (pme, grandes, ue13, nouveaux) et chaque horizon (court, moyen),
  une recommandation d'action de 40 à 80 mots : quelles priorités viser, pourquoi, et quoi préparer.
Paragraphes de 60 à 120 mots."""

HIDDEN_USER = """

IMPORTANT : les tendances ne sont pas affichées. Le modèle ne bat pas les prévisions naïves (sur 2026 ou en
moyenne de ses prévisions hors pli) ; aucune
tendance (hausse, baisse) ni aucun montant prévu n'est donné. N'annonce aucune hausse ni baisse : présente les
priorités par aides actuelles, les appels déjà programmés et les enveloppes, et dis que la croissance n'a pas pu être
prévue de façon fiable. Pour la partie « aides », décris les aides actuelles et la fiabilité, sans prévision.
N'emploie aucun mot de tendance (hausse, baisse, augmenter, diminuer, progresser, reculer, croître, monter, ni leurs
formes) : un texte qui en contient est rejeté."""

# Mots de tendance refusés quand les tendances sont masquées (toutes formes ; « croissance » et « montant » restent
# permis : la note dit que la croissance n'a pas pu être prévue et donne des montants actuels).
TREND = re.compile(
    r"\b(hauss\w*|baiss\w*|augment\w*|diminu\w*|progress\w*|recul\w*|croîtr\w*|croitr\w*|croîtra\w*|"
    r"croiss(?:e|es|ent|ait|aient|ions|iez)|crû|accro(?:ît|it|iss)\w*|"
    r"mont(?:er|e|es|ent|era|eront|erait|eraient|é|ée|és|ées)|grimp\w*|chut\w*|repli\w*|envol\w*)\b", re.I)


def trend_words(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in TREND.finditer(text)})

_REC = {"type": "object", "properties": {"court": {"type": "string"}, "moyen": {"type": "string"}},
        "required": ["court", "moyen"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {
    "resume": {"type": "array", "items": {"type": "string"}},
    "priorites": {"type": "array", "items": {"type": "string"}},
    "aides": {"type": "array", "items": {"type": "string"}},
    "recommandations": {"type": "object", "properties": {k: _REC for k in SEGS}, "required": list(SEGS),
                        "additionalProperties": False}},
    "required": ["resume", "priorites", "aides", "recommandations"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + AIDES_SHOWN + AIDES_HIDDEN + HIDDEN_USER + json.dumps(SCHEMA))
                                .encode()).hexdigest()[:12]


def _texts(out: dict) -> list[str]:
    return [*out["resume"], *out["priorites"], *out["aides"],
            *[v for r in out["recommandations"].values() for v in r.values()]]


def note_commentary(F: Facts, llm, shown: bool = True) -> dict:
    model = settings()["llm"]["models"]["taxonomy"]
    facts = "\n".join(f"{k} | {v['libelle']} | {v['texte']}" for k, v in F.items.items())
    extra = "" if shown else HIDDEN_USER
    base = USER.format(facts=facts, aides=AIDES_SHOWN if shown else AIDES_HIDDEN) + extra
    user, ids = base, set(F.items)
    for attempt in range(3):
        out = llm.json(purpose="forecast-note", model=model, system=SYSTEM, user=user, schema=SCHEMA, effort="medium",
                       prompt_version=PROMPT_VERSION)
        errs = [e for t in _texts(out) for e in check(t, ids)]
        if not shown:          # tendances masquées : aucun mot de tendance, contrôlé comme les chiffres en dur
            errs += [f"mot de tendance interdit : « {w} »" for t in _texts(out) for w in trend_words(t)]
        if not errs:
            filled = {k: [fill(p, F) for p in out[k]] for k in ("resume", "priorites", "aides")}
            filled["recommandations"] = {s: {h: fill(t, F) for h, t in r.items()}
                                         for s, r in out["recommandations"].items()}
            filled["_cites"] = sorted({m for t in _texts(out) for m in REF.findall(t)})
            return filled
        user = (base + "\n\nTa version précédente a été rejetée : "
                + "; ".join(sorted(set(errs))[:20]) + ". Réécris sans aucun chiffre en dur, uniquement des {F:id}"
                + ("." if shown else ", et sans aucun mot de tendance.")
                + f"\n(tentative {attempt + 2})")
    raise RuntimeError("note rejetée : " + "; ".join(sorted(set(errs))[:10]))


MFF_SRC = "results/forecast/mff/envelopes_dedup.parquet"
PROG_SRC = "results/forecast/programmation/calls.parquet"
N_ENV = 8      # enveloppes sur la période citées dans la note (les plus élevées, hors sous-enveloppes « within … »,
               # « Chapter … ») ; la page les donne toutes


def _prog_facts(F: Facts, ap: dict, src: str = PROG_SRC):
    F.n("prog_n", "Appels programmés connus (publiés sur le portail)", ap.get("n", 0), src)
    F.txt("prog_annees", "Années d'ouverture des appels programmés connus",
          ", ".join(str(y) for y in ap.get("annees", [])) or "aucune", src)


def _traced(template: str, F: Facts) -> str:
    errs = check(template, set(F.items))
    if errs:
        raise ValueError("; ".join(errs))
    return fill(template, F)


def envelope_section(F: Facts, dd: pd.DataFrame, ap: dict, src: str = MFF_SRC) -> list[dict]:
    """Couverture du court terme et enveloppes 2028-2034 : un fait par instrument principal, jamais de total (les
    montants se recoupent). Texte écrit ici, mais passé par check() comme le commentaire du modèle."""
    _prog_facts(F, ap)
    years = ap.get("annees", [])
    if not years:
        court = "Court terme : aucun appel programmé connu, le signal de programmation est vide."
    elif 2028 in years:
        court = "Court terme : appels programmés connus : {F:prog_annees} ({F:prog_n} appels publiés sur le portail)."
    else:
        court = ("Court terme : appels programmés connus : {F:prog_annees} seulement ({F:prog_n} appels publiés sur "
                 "le portail). Aucun appel 2028 n'est encore publié : le signal de programmation ne couvre pas 2028 "
                 "et l'horizon 2027-2028 repose, pour 2028, sur les autres signaux.")
    blocks = [{"type": "h1", "texte": "Ce que couvrent les données"}, {"type": "p", "texte": _traced(court, F)},
              {"type": "h2", "texte": "Enveloppes proposées pour 2028-2034"}]
    if dd is None or dd.empty:
        return blocks + [{"type": "p", "texte": "Enveloppes 2028-2034 non disponibles."}]
    sub = dd.instrument.str.contains(r"\bwithin\b|\bChapter\b", case=False, regex=True)
    main = dd[(dd.nature == "enveloppe 2028-2034") & ~sub].sort_values("amount_eur", ascending=False).head(N_ENV)
    items = []
    for i, r in enumerate(main.itertuples(), 1):
        F.txt(f"env_{i}_nom", f"Instrument 2028-2034 n° {i}", r.instrument, src)
        F.eur(f"env_{i}", f"Enveloppe proposée 2028-2034 : {r.instrument}", r.amount_eur, src)
        rem = remark(r.quote, r.instrument)
        items.append(_traced(f"{{F:env_{i}_nom}} : {{F:env_{i}}}" + (f" ({rem})" if rem else ""), F))
    F.n("env_n_plafonds", "Plafonds annuels cités (non repris ici)", int((dd.nature == "plafond annuel").sum()), src)
    F.n("env_n_conditionnels", "Montants conditionnels cités (non repris ici)",
        int((dd.nature == "montant conditionnel").sum()), src)
    intro = ("Montants proposés par la Commission pour le budget 2028-2034, en négociation entre le Parlement "
             "européen et le Conseil : ils peuvent encore changer. Ils se recoupent (un fonds contient des plans, "
             "une ligne contient Horizon Europe) et ne s'additionnent pas. Principales enveloppes sur la période :")
    after = ("Non repris ici, détaillés sur la page Prévisions : plafonds annuels : {F:env_n_plafonds} (montant "
             "maximal par an, pas sur la période) ; montants conditionnels : {F:env_n_conditionnels} (qui "
             "n'existent que si la condition citée se réalise).")
    return blocks + [{"type": "p", "texte": _traced(intro, F)}, {"type": "puces", "items": items},
                     {"type": "p", "texte": _traced(after, F)}]


def facts(version: str) -> tuple[Facts, dict]:
    d = RESULTS / "forecast" / version
    src = f"results/forecast/{version}"
    fc, opp = pd.read_parquet(d / "forecast.parquet"), pd.read_parquet(d / "opportunities.parquet")
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    bt = json.loads((RESULTS / "forecast" / "backtest.json").read_text(encoding="utf-8"))
    tax = json.loads((RESULTS / "taxonomy" / "v1" / "taxonomy.json").read_text(encoding="utf-8"))
    names = {p["priority_id"]: p["name_fr"] for p in tax["priorities"]}
    F = Facts()
    F.txt("version", "Version des résultats", version, src + "/meta.json")
    F.txt("date_coupure", "Date de l'information utilisée", "/".join(reversed(meta["asof"].split("-"))),
          src + "/meta.json")
    F.txt("modele", "Modèle retenu après le test sur le passé", bt["modele_retenu"], "results/forecast/backtest.json")
    # drapeau de la version (comme la page et l'export) ; backtest.json en secours seulement
    shown = bool(meta.get("tendances_affichees", bt.get("tendances_affichees", False)))
    BT = "results/forecast/backtest.json"
    ev = (bt.get("plis_evalues") or {}).get(bt["modele_retenu"],
                                             bt.get("choix_du_modele", {}).get("plis", bt.get("plis_reglage", [])))
    if bt["modele_retenu"] == "C":      # H-33 : C n'apprend rien ; il a été choisi sur les plis communs
        ev = bt.get("choix_du_modele", {}).get("plis", ev)
    F.txt("plis", "Années cibles prévues hors pli par le modèle retenu (appris sur les seules années antérieures)",
          ", ".join(str(o + 1) for o in ev), BT)
    F.txt("plis_reajustement", "Années cibles du réajustement final (avant la mesure 2026)",
          ", ".join(str(o + 1) for o in bt.get("plis_reglage", [])), BT)
    m26 = bt["mesure_2026"]
    who = {"modele": m26["modeles"][bt["modele_retenu"]], **m26["references"]}
    lab = {"modele": "modèle retenu", "stabilite": "référence stabilité (croissance nulle)",
           "prolongement": "référence prolongement de la dernière croissance",
           "retour_moyenne": "référence retour vers la moyenne"}
    for c, key in NEW.items():          # H-33 : B+ et C face aux références (sauf s'il s'agit du modèle retenu)
        if c in m26["modeles"] and c != bt["modele_retenu"]:
            who[key] = m26["modeles"][c]
            lab[key] = f"candidat {c} (test exploratoire)"
    for k, m in who.items():
        F.add(f"fiab_{k}_spearman", f"Corrélation de rang de la croissance, 2026 : {lab[k]}",
              m["spearman_croissance"], fnum(m["spearman_croissance"], 2), BT)
        F.pct(f"fiab_{k}_top20", f"Part des 20 plus fortes hausses prévues parmi les 20 réelles, 2026 : {lab[k]}",
              m["precision_top20_hausse"], BT, 0)
        F.pct(f"fiab_{k}_tendance", f"Part des tendances exactes (quartiles), 2026 : {lab[k]}",
              m["tendance_exacte"], BT, 0)
    F.txt("hyp_h33", "Hypothèse de la variable des appels programmés de l'année suivante", "H-33",
          "docs/HYPOTHESES.md")
    F.n("fiab_n_base", "Priorités déjà financées en 2025 (base des mesures de croissance 2026)",
        who["modele"].get("n_base", 0), BT)
    if shown and "sous_haut_fourchette" in who["modele"]:
        F.pct("fiab_sous_haut", "Part des montants réels sous le haut de fourchette (2026)",
              who["modele"]["sous_haut_fourchette"], BT, 0)
    sig = pd.read_parquet(d / "signals.parquet")
    for h, hz in HZ.items():
        f = fc[fc.horizon == hz].sort_values("rang")
        cur = sig[sig.horizon == hz].aide_budget.sum()
        F.eur(f"{h}_aides_actuelles", "Aides des 12 derniers mois, toutes priorités", cur, src + "/signals.parquet")
        if shown:
            for t in ("forte hausse", "hausse", "stable", "baisse"):
                F.n(f"{h}_n_{t.replace(' ', '_')}", f"Priorités en {t} ({hz})", int((f.tendance == t).sum()),
                    src + "/forecast.parquet")
            F.eur(f"{h}_aides_prevues", f"Aides prévues par an, toutes priorités ({hz})", f.budget_central.sum(),
                  src + "/forecast.parquet")
        rank_lab = "" if shown else " par aides actuelles"
        for i, r in enumerate(f.head(5).itertuples(), 1):
            F.txt(f"{h}_top{i}", f"Priorité au rang {i}{rank_lab} ({hz})", f"{r.priority_id} {names[r.priority_id]}",
                  src + "/forecast.parquet")
            if shown:
                F.txt(f"{h}_top{i}_tendance", f"Tendance de la priorité au rang {i} ({hz})", r.tendance,
                      src + "/forecast.parquet")
                F.add(f"{h}_top{i}_budget", f"Aides prévues par an, priorité au rang {i} ({hz})", r.budget_central,
                      f"{feur(r.budget_central)} (fourchette {feur(r.budget_bas)} à {feur(r.budget_haut)})",
                      src + "/forecast.parquet")
            else:
                F.eur(f"{h}_top{i}_actuel", f"Aides des 12 derniers mois, priorité au rang {i} ({hz})",
                      r.budget_actuel, src + "/forecast.parquet")
        if shown:
            for i, r in enumerate(f[f.tendance == "baisse"].head(3).itertuples(), 1):
                F.txt(f"{h}_baisse{i}", f"Priorité en baisse n° {i} ({hz})", f"{r.priority_id} {names[r.priority_id]}",
                      src + "/forecast.parquet")
        for k, s in SEG_SRC.items():
            o = opp[(opp.horizon == hz) & (opp.segment == s) & (opp.quadrant == "priorité d'action")]
            o = o.merge(f[["priority_id", "rang"]], on="priority_id").sort_values("rang")
            F.n(f"{h}_{k}_n_action", f"Priorités d'action pour les {SEGS[k]} ({hz})", len(o), src + "/opportunities.parquet")
            for i, r in enumerate(o.head(3).itertuples(), 1):
                F.txt(f"{h}_{k}_action{i}", f"Priorité d'action n° {i} pour les {SEGS[k]} ({hz})",
                      f"{r.priority_id} {names[r.priority_id]}", src + "/opportunities.parquet")
                F.pct(f"{h}_{k}_action{i}_part", "Part du segment dans les aides de cette priorité",
                      r.part_contribution, src + "/opportunities.parquet", 0)
    _prog_facts(F, meta.get("appels_programmes") or {})
    prog = opp[(opp.quadrant == "priorité d'action") & (opp.appels_programmes != "")]
    F.n("appels_programmes", "Appels déjà publiés sur les priorités d'action, tous segments (années : voir "
        "prog_annees)",
        len({c for v in prog.appels_programmes for c in v.split(", ") if c}), src + "/opportunities.parquet")
    return F, {"fc": fc, "opp": opp, "names": names, "bt": bt, "meta": meta, "shown": shown}


def build_note(run, version: str, llm: LLM | None = None) -> dict:
    F, ctx = facts(version)
    out = RESULTS / "forecast" / version
    shown = ctx["shown"]
    text = note_commentary(F, llm or LLM(run), shown)
    env_p = RESULTS / "forecast" / "mff" / "envelopes_dedup.parquet"
    horizons = envelope_section(F, pd.read_parquet(env_p) if env_p.exists() else None,
                                ctx["meta"].get("appels_programmes") or {})
    fc, names = ctx["fc"], ctx["names"]
    f = lambda k: F.items[k]["texte"]

    def top_table(hz: str, titre: str) -> dict:
        d = fc[fc.horizon == hz].sort_values("rang").head(15)
        if not shown:
            return {"titre": titre, "colonnes": ["Priorité (rang)", "Aides des douze derniers mois"],
                    "lignes": [[f"{r.rang}. {r.priority_id} {names[r.priority_id]}", feur(r.budget_actuel)]
                               for r in d.itertuples()],
                    "source": f"results/forecast/{version}/forecast.parquet", "petit": True}
        return {"titre": titre, "colonnes": ["Priorité (rang)", "Tendance", "Confiance", "Aides par an, central",
                                             "Haut de fourchette"],
                "lignes": [[f"{r.rang}. {r.priority_id} {names[r.priority_id]}", r.tendance, r.confiance,
                            feur(r.budget_central), feur(r.budget_haut)] for r in d.itertuples()],
                "source": f"results/forecast/{version}/forecast.parquet", "petit": True}

    how = ("Il a été choisi sur ses prévisions hors pli (cibles {F:plis}) ; il n'apprend aucun paramètre (ni "
           "réglage ni réajustement) et prévoit avec la seule information de la fin de l'année précédente. Il a été "
           "mesuré sur 2026 avec l'information de fin 2025," if ctx["bt"]["modele_retenu"] == "C" else
           "Il a été choisi sur ses prévisions hors pli (cibles {F:plis}), chaque année prévue par un modèle appris "
           "sur les seules années antérieures et avec la seule information de la fin de l'année précédente, puis "
           "réajusté sur les cibles {F:plis_reajustement} et mesuré sur 2026 avec l'information de fin 2025,")
    fiab = _traced(
        "Le modèle ({F:modele}) prévoit la croissance des aides d'une année sur l'autre. " + how + " sur les "
        "{F:fiab_n_base} priorités déjà financées en 2025. Il est comparé à trois prévisions naïves : stabilité, prolongement de la dernière "
        "croissance, retour vers la moyenne. Corrélation de rang de la croissance : {F:fiab_modele_spearman} pour "
        "le modèle, contre {F:fiab_stabilite_spearman}, {F:fiab_prolongement_spearman} et "
        "{F:fiab_retour_moyenne_spearman}. Part des vingt plus fortes hausses retrouvées : {F:fiab_modele_top20}, "
        "contre {F:fiab_stabilite_top20}, {F:fiab_prolongement_top20} et {F:fiab_retour_moyenne_top20}. Tendance "
        "exacte : {F:fiab_modele_tendance}, contre {F:fiab_stabilite_tendance}, {F:fiab_prolongement_tendance} et "
        "{F:fiab_retour_moyenne_tendance}.", F)
    cands = [(c, key) for c, key in NEW.items() if f"fiab_{key}_spearman" in F.items]
    if cands:
        fiab += " " + _traced(" ".join(
            f"Candidat {c} (appels programmés de l'année suivante, {{F:hyp_h33}}) : corrélation "
            f"{{F:fiab_{key}_spearman}}, vingt plus fortes hausses {{F:fiab_{key}_top20}}, tendance exacte {{F:fiab_{key}_tendance}}."
            for c, key in cands), F)
    bt = ctx["bt"]
    verdict = bt.get("regle_verdict") or {}
    oof = verdict.get("hors_pli")
    if shown:
        fiab += " " + _traced(
            "Le modèle bat les trois références sur les trois mesures"
            + (", sur 2026 et en moyenne de ses prévisions hors pli" if oof else "")
            + " : ses tendances et montants sont présentés. "
            + ("Le montant réel reste sous le haut de fourchette pour {F:fiab_sous_haut}. "
               if "fiab_sous_haut" in F.items else "") + "Le moyen terme n'a pas pu être testé.", F)
    elif verdict.get("ok_2026") and oof and not oof.get("ok"):
        fiab += " " + _traced(
            "Le modèle bat ces prévisions naïves sur 2026, mais pas en moyenne de ses prévisions hors pli (condition "
            "ajoutée par {F:hyp_h33}) : aucune tendance ni aucun montant prévu n'est donné dans cette note. Les "
            "priorités sont présentées par aides actuelles (douze derniers mois), avec les appels déjà programmés et les "
            "enveloppes 2028-2034.", F)
    else:
        fiab += " " + _traced(
            "Le modèle ne bat pas ces prévisions naïves sur les trois mesures : aucune tendance ni aucun montant "
            "prévu n'est donné dans cette note. Les priorités sont présentées par aides actuelles (douze derniers "
            "mois), avec les appels déjà programmés et les enveloppes 2028-2034.", F)
    tables = ([{"type": "table", **top_table("2027-2028", "Priorités les plus porteuses, 2027-2028 (testé)")},
               {"type": "table", **top_table("2028-2034", "Priorités les plus porteuses, 2028-2034 (scénario non "
                                                          "testé)")}] if shown else
              [{"type": "table", **top_table("2027-2028", "Priorités par aides actuelles (douze derniers mois)")}])

    recs = text["recommandations"]
    spec = {
        "titre": "Où iront les aides européennes : note de stratégie",
        "sous_titre": "Priorités de l'UE, aides futures et entreprises à cibler, 2027-2028 et 2028-2034",
        "date": date.today().strftime("%d/%m/%Y"),
        "faits_ref": f"Résultats : version {f('version')}, information arrêtée au {f('date_coupure')}. "
                     f"Exécution {run.id}.",
        "mention": "Prévisions, pas certitudes. Chaque chiffre vient de la fiche de faits (annexe) et renvoie à sa "
                   "table source. Un score n'établit pas de lien de cause à effet et sa fiabilité n'a pas été "
                   "vérifiée par des humains. Le commentaire a été rédigé avec l'aide d'un modèle de langue, sans "
                   "qu'il puisse écrire de chiffre lui-même. Aucune entreprise n'est nommée.",
        "blocs": [
            {"type": "h1", "texte": "Constats clés"},
            {"type": "puces", "items": text["resume"]},
            {"type": "h1", "texte": "Fiabilité"},
            {"type": "p", "texte": fiab},
            *([{"type": "p", "texte": _traced(f"Mention obligatoire ({{F:hyp_h33}}) : {bt['mention_exploratoire']}.",
                                              F)}] if bt.get("mention_exploratoire") else []),
            *horizons,
            {"type": "h1", "texte": "Où vont les priorités de l'UE"},
            *[{"type": "p", "texte": p} for p in text["priorites"]],
            *tables,
            {"type": "h1", "texte": "Les aides à venir" if shown else "Les aides actuelles"},
            *[{"type": "p", "texte": p} for p in text["aides"]],
            {"type": "h1", "texte": "Quelles entreprises cibler"},
            *[b for k, lab in SEGS.items() for b in (
                {"type": "h2", "texte": lab[0].upper() + lab[1:]},
                {"type": "puces", "items": [f"2027-2028 : {recs[k]['court']}",
                                            f"2028-2034 (scénario) : {recs[k]['moyen']}"]})],
            {"type": "h1", "texte": "Méthode et limites"},
            {"type": "puces", "items": [
                "Signaux par priorité : textes de la Commission (volume, rythme, poids des textes), aides récentes "
                "et leur croissance, appels déjà programmés, proposition de budget 2028-2034 (moyen terme), "
                "contexte économique, social et géopolitique (Eurostat).",
                "Deux modèles de la croissance à un an : une grille de signaux pondérée (poids lisibles) et une "
                "régression qui voit aussi la croissance passée, plus leur combinaison ; le choix se fait sur la "
                "moyenne des prévisions hors pli (chaque année prévue par un modèle appris sur les années "
                "antérieures), puis 2026 sert à la seule mesure finale, face à trois prévisions naïves. Tendances et montants ne sont affichés que si le modèle les bat toutes (règle fixée avant "
                "de lire 2026).",
                "Segments : PME, grandes entreprises, UE-13, UE-15, pays, nouveaux entrants (aucun projet signé "
                "avant 2024), à partir des entreprises financées en 2024-2026 ; accessibilité = place du segment, "
                "faible concentration, part de nouveaux entrants.",
                "Montants : budget pondéré des appels qui déclinent la priorité, par an ; la fourchette vient des "
                "erreurs des prévisions hors pli.",
                "Un score n'établit pas de lien de cause à effet. Les budgets annuels par priorité sont très "
                "volatils. La proposition 2028-2034 est en négociation.",
                "Variable testée ensuite (H-33) : les appels déjà programmés pour l'année suivante, rapportés aux "
                "aides de l'année ; deux candidats de plus, B+ (la régression avec cette variable) et C (cette "
                "variable seule, sans réglage). Tendances affichées seulement si le modèle retenu bat aussi les "
                "trois prévisions naïves en moyenne de ses prévisions hors pli.",
                "Hypothèses H-27 à H-33 : docs/HYPOTHESES.md."]},
            {"type": "saut"},
            {"type": "h1", "texte": "Annexe : faits cités"},
            {"type": "table", "titre": "Faits cités", "colonnes": ["Libellé", "Valeur", "Source"],
             "lignes": [[F.items[k]["libelle"], F.items[k]["texte"][:120], F.items[k]["source"]]
                        for k in sorted(set(text["_cites"]) | {k for k in F.items
                                                                if k.startswith(("env_", "prog_"))})],
             "source": "eustrat/forecast/note.py", "petit": True},
        ]}
    (out / "note.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "faits.json").write_text(json.dumps(F.items, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    docx = out / "note_strategique.docx"
    subprocess.run(["node", str(HERE / "build_docx.js"), str(out / "note.json"), str(docx)], check=True)
    pdf = to_pdf(docx)
    run.output("forecast-note", path=str(docx), pdf=str(pdf) if pdf else None)
    return {"docx": docx, "pdf": pdf, "faits": len(F.items)}
