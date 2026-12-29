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
from . import causalite as C
from .causalite_run import LIMITES, MENTION_SCORE, _signe
from .causalite_variante import SUFFIXE, base_model, modele_applique
from .coverage import (GROUP_NEW, HORS_PREVISION, MENTION_J7, MENTION_TENDANCE, NOT_PUBLISHED, REMARQUE_COUVERTURE_C,
                       POSITION_LABELS, POSITION_NOTE, PROG_NAMES, SEUIL_COUVERTURE, missing_programmes,
                       position_remark, trend_label)
from .envelopes import remark

SEGS = {"pme": "PME", "grandes": "grandes entreprises et ETI (non PME)", "ue13": "entreprises de l'UE-13",
        "nouveaux": "nouveaux entrants"}
SEG_SRC = {"pme": "pme", "grandes": "non_pme", "ue13": "ue13", "nouveaux": "nouvel_entrant"}
HZ = {"court": "2027-2028", "moyen": "2028-2034"}
# Identifiants des faits de comptage par position (valeur stockée → identifiant lisible par le modèle de langue)
POS_IDS = {"forte hausse": "tres_bien_placees", "hausse": "mieux_placees", "stable": "dans_la_moyenne",
           "baisse": "moins_bien_placees"}
NEW = {"B+": "bplus", "C": "c"}          # candidats de H-33 (variable des appels programmés de l'an prochain)
NEW_J7 = {"R": "r", "R-stab": "rstab"}   # candidats de H-36 (test exploratoire)


def _modele(bt: dict) -> str:
    """Modèle appliqué : R seulement si la règle d'adoption l'a appliqué (jamais « adopte » seul) ; le suffixe de la
    variante causale retenue (H-38) est conservé."""
    m = modele_applique(bt)
    return base_model(m) + SUFFIXE if bt["modele_retenu"].endswith(SUFFIXE) else m

SYSTEM = """Tu rédiges, en français, une note de stratégie pour un cabinet de conseil qui aide des entreprises de
toute l'UE à obtenir des aides et subventions européennes. Lecteur : associé du cabinet, pressé, non spécialiste
des données. Ton direct et sobre, phrases courtes, pas de jargon, pas d'emphase.

Règle absolue sur les chiffres : tu n'écris aucun chiffre toi-même. Chaque nombre, montant, pourcentage ou nom de
priorité passe par un fait de la fiche, écrit {F:identifiant} ; il sera remplacé par sa valeur exacte. Tu peux
écrire des identifiants de priorité (P12) et des années (2027). N'utilise que des identifiants de la fiche.

Prudence : ce sont des prévisions. Un score n'établit pas de lien de cause à effet et sa fiabilité n'a pas été
vérifiée par des humains. Le moyen terme (2028-2034) n'a pas été testé : présente-le comme un scénario. Ne nomme
aucune entreprise."""

AIDES_SHOWN = ("- aides : quelles priorités sont les mieux et les moins bien placées, les aides prévues par an des "
               "premières priorités et avec quelle fiabilité, 2 paragraphes ;")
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
Paragraphes de 60 à 120 mots.
N'écris rien sur le volume global ni sur le total des aides (ni « au total », ni « enveloppe globale », ni
« resserrement ») : seul le classement des priorités a été testé, pas le niveau agrégé ; un texte qui en parle est
rejeté."""

MEDIUM_USER = """

Moyen terme : avec le modèle retenu, le classement 2028-2034 reprend celui de 2027-2028 ; la proposition de budget
2028-2034 n'y entre pas. Ne présente pas le moyen terme comme tiré de la proposition de budget."""

HIDDEN_USER = """

IMPORTANT : les tendances ne sont pas affichées. Le modèle ne bat pas les prévisions naïves (sur 2026 ou en
moyenne de ses prévisions hors pli) ; aucune
tendance (hausse, baisse) ni aucun montant prévu n'est donné. N'annonce aucune hausse ni baisse : présente les
priorités par aides actuelles, les appels déjà programmés et les enveloppes, et dis que la croissance n'a pas pu être
prévue de façon fiable. Pour la partie « aides », décris les aides actuelles et la fiabilité, sans prévision.
N'emploie aucun mot de tendance (hausse, baisse, augmenter, diminuer, progresser, reculer, croître, monter, ni leurs
formes) : un texte qui en contient est rejeté."""

J7_USER = f"""

Remarques de couverture : toutes les priorités financées sont classées. Une priorité dont la couverture de l'année
suivante est faible garde sa position et porte la remarque « {REMARQUE_COUVERTURE_C} » (modèle C) ou
« {MENTION_TENDANCE} » (modèle R) : sa position est moins fondée sur les appels publiés. Ne dis jamais qu'une
priorité n'est pas classée ; ne donne que les nombres fournis par les faits. La note porte déjà une mention de la
couverture de production, sous tous les cas testés : ne la contredis pas et ne présente jamais ces classements comme
aussi fiables que la fiabilité mesurée."""

_P = POSITION_LABELS
POSITION_USER = f"""

Position des priorités : chaque priorité financée a une position relative parmi les priorités financées
(« {_P['forte hausse']} », « {_P['hausse']} », « {_P['stable']} », « {_P['baisse']} ») : c'est le quartile de sa
croissance prévue, pas le sens du montant ; une priorité « {_P['hausse']} » peut avoir des aides prévues
inférieures à ses aides actuelles. Emploie ces libellés. Ne dis jamais qu'une priorité ou ses aides sont en hausse
ou en baisse, ni qu'elles vont augmenter, diminuer ou reculer : n'emploie aucun de ces mots (« hausse », « baisse »,
« augmenter », « diminuer », « reculer », ni leurs formes). Un texte qui en contient est rejeté."""

# Tendances affichées : la position n'est pas un sens de montant. Refus des seules tournures qui attribuent un sens
# de montant à une priorité ou aux aides : sujet (priorité, aides, financements, montants, budgets, crédits, Pnn,
# fait {F:…}) suivi à quelques mots d'un verbe ou d'un « en hausse/baisse/recul » (« les aides de P76 vont augmenter »,
# « priorités en baisse »), ou nom de tendance suivi de « des aides / des montants… » (« recul des montants »).
# « augmenter leurs chances », « augmenter la part des PME » et les noms de mesures de fiabilité (« Top 20 des
# hausses », « plus fortes hausses réelles ») restent permis.
_SUBJ = r"(?:aides?|financements?|montants?|budgets?|crédits?|priorités?|P\d+|\{F:[^}]*\})"
_PRED = (r"(?:augment\w*|diminu\w*|recul\w*|baiss(?:er|era|eront|e|ent|ait|aient|erait|eraient|é|ée|és|ées)|"
         r"en\s+(?:(?:forte|légère|nette|net)\s+)?(?:hausse|baisse|recul))")
POSITION_AS_TREND = re.compile(
    rf"(?<!\w){_SUBJ}(?:[\s,]+(?:\{{F:[^}}]*\}}|[^\s.;:!?]+)){{0,4}}?[\s,]+{_PRED}\b"
    r"(?!\s+(?:leurs?|la|le|les|sa|ses|son|l'|vos|votre|nos|notre)\b)"
    rf"|\b(?:hausse|baisse|recul|augmentation|diminution)s?(?:\s+[^\s.;:!?,]+){{0,2}}?"
    rf"\s+(?:des\s+|du\s+|de\s+la\s+|de\s+l'|de\s+|d')\s*{_SUBJ}(?!\w)", re.IGNORECASE)
_MEASURE_NAMES = re.compile(r"\btop\s+20\s+des\s+hausses\b|\b(?:vingt|20)\s+plus\s+fortes\s+hausses\b", re.IGNORECASE)


def position_words(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in POSITION_AS_TREND.finditer(_MEASURE_NAMES.sub(" ", text))})


# Mots de tendance refusés quand les tendances sont masquées (toutes formes ; « croissance » et « montant » restent
# permis : la note dit que la croissance n'a pas pu être prévue et donne des montants actuels).
TREND = re.compile(
    r"\b(hauss\w*|baiss\w*|augment\w*|diminu\w*|progress\w*|recul\w*|croîtr\w*|croitr\w*|croîtra\w*|"
    r"croiss(?:e|es|ent|ait|aient|ions|iez)|crû|accro(?:ît|it|iss)\w*|"
    r"mont(?:er|e|es|ent|era|eront|erait|eraient|é|ée|és|ées)|grimp\w*|chut\w*|repli\w*|envol\w*)\b", re.I)


def trend_words(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in TREND.finditer(text)})


# Niveau agrégé non testé (seul le classement l'a été) : toute formulation sur le volume ou le total est refusée,
# tendances affichées ou non.
VOLUME = re.compile(
    r"\b(volume\s+(?:global|total|d'ensemble|des\s+aides)|au\s+total|en\s+tout|totalit\w*|"
    r"(?:montant|budget|enveloppe)s?\s+(?:total|totaux|globa\w*|d'ensemble)|enveloppes?\s+globales?|"
    r"total\s+des\s+(?:aides|montants)|aides\s+totales|somme\s+des\s+aides|resserr\w*)", re.I)


def volume_words(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in VOLUME.finditer(text)})

_REC = {"type": "object", "properties": {"court": {"type": "string"}, "moyen": {"type": "string"}},
        "required": ["court", "moyen"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {
    "resume": {"type": "array", "items": {"type": "string"}},
    "priorites": {"type": "array", "items": {"type": "string"}},
    "aides": {"type": "array", "items": {"type": "string"}},
    "recommandations": {"type": "object", "properties": {k: _REC for k in SEGS}, "required": list(SEGS),
                        "additionalProperties": False}},
    "required": ["resume", "priorites", "aides", "recommandations"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + AIDES_SHOWN + AIDES_HIDDEN + HIDDEN_USER + MEDIUM_USER + POSITION_USER
                                 + J7_USER + json.dumps(SCHEMA))
                                .encode()).hexdigest()[:12]


def _texts(out: dict) -> list[str]:
    return [*out["resume"], *out["priorites"], *out["aides"],
            *[v for r in out["recommandations"].values() for v in r.values()]]


def note_commentary(F: Facts, llm, shown: bool = True, medium_copy: bool = False) -> dict:
    model = settings()["llm"]["models"]["taxonomy"]
    facts = "\n".join(f"{k} | {v['libelle']} | {v['texte']}" for k, v in F.items.items())
    extra = (POSITION_USER + J7_USER if shown else HIDDEN_USER) + (MEDIUM_USER if medium_copy else "")
    base = USER.format(facts=facts, aides=AIDES_SHOWN if shown else AIDES_HIDDEN) + extra
    user, ids = base, set(F.items)
    for attempt in range(3):
        out = llm.json(purpose="forecast-note", model=model, system=SYSTEM, user=user, schema=SCHEMA, effort="medium",
                       prompt_version=PROMPT_VERSION)
        errs = [e for t in _texts(out) for e in check(t, ids)]
        if not shown:          # tendances masquées : aucun mot de tendance, contrôlé comme les chiffres en dur
            errs += [f"mot de tendance interdit : « {w} »" for t in _texts(out) for w in trend_words(t)]
        else:                  # tendances affichées : une position n'est ni une hausse ni une baisse de montant
            errs += [f"position présentée comme une hausse ou une baisse : « {w} »" for t in _texts(out)
                     for w in position_words(t)]
        errs += [f"formulation sur le volume ou le total interdite : « {w} »" for t in _texts(out)
                 for w in volume_words(t)]
        if not errs:
            filled = {k: [fill(p, F) for p in out[k]] for k in ("resume", "priorites", "aides")}
            filled["recommandations"] = {s: {h: fill(t, F) for h, t in r.items()}
                                         for s, r in out["recommandations"].items()}
            filled["_cites"] = sorted({m for t in _texts(out) for m in REF.findall(t)})
            return filled
        user = (base + "\n\nTa version précédente a été rejetée : "
                + "; ".join(sorted(set(errs))[:20]) + ". Réécris sans aucun chiffre en dur, uniquement des {F:id}"
                + (", avec les libellés de position et sans « hausse », « baisse », « augmenter », « diminuer » ni "
                   "« reculer »" if shown else ", sans aucun mot de tendance")
                + ", et sans rien dire du volume ou du total des aides."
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
    modele = _modele(bt)
    F.txt("modele", "Modèle retenu après le test sur le passé", modele, "results/forecast/backtest.json")
    # drapeau de la version (comme la page et l'export) ; backtest.json en secours seulement
    shown = bool(meta.get("tendances_affichees", bt.get("tendances_affichees", False)))
    BT = "results/forecast/backtest.json"
    base = base_model(modele)          # H-38 : « C+causal » se lit comme C, « R+causal » comme R
    ev = (bt.get("plis_evalues") or {}).get(base,
                                             bt.get("choix_du_modele", {}).get("plis", bt.get("plis_reglage", [])))
    if base == "C":        # H-33 : C n'apprend rien ; il a été choisi sur les plis communs
        ev = bt.get("choix_du_modele", {}).get("plis", ev)
    elif base == "R":      # H-36 : R n'apprend rien ; il a été adopté sur les plis de réglage
        ev = bt.get("plis_reglage", ev)
    F.txt("plis", "Années cibles prévues hors pli par le modèle retenu (appris sur les seules années antérieures)",
          ", ".join(str(o + 1) for o in ev), BT)
    F.txt("plis_reajustement", "Années cibles du réajustement final (avant la mesure 2026)",
          ", ".join(str(o + 1) for o in bt.get("plis_reglage", [])), BT)
    m26 = bt["mesure_2026"]
    who = {"modele": m26["modeles"].get(modele) or m26["modeles"][bt["modele_retenu"]], **m26["references"]}
    lab = {"modele": "modèle retenu", "stabilite": "référence stabilité (croissance nulle)",
           "prolongement": "référence prolongement de la dernière croissance",
           "retour_moyenne": "référence retour vers la moyenne"}
    for c, key in NEW.items():          # H-33 : B+ et C face aux références (sauf s'il s'agit du modèle retenu)
        if c in m26["modeles"] and c != base:
            who[key] = m26["modeles"][c]
            lab[key] = f"candidat {c} (test exploratoire)"
    for c, key in NEW_J7.items():       # H-36 : R et R-stab face aux références (sauf s'il s'agit du modèle appliqué)
        if c in m26["modeles"] and c != base:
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
    F.txt("hyp_h36", "Hypothèse du candidat R (mélange selon la couverture) et de la règle d'adoption", "H-36",
          "docs/HYPOTHESES.md")
    cm = meta.get("couverture_annee_suivante") or {}
    mention = bt.get("mention_J7") or cm.get("mention_J7")
    if mention:
        F.txt("mention_j7", "Mention obligatoire du test exploratoire de R", mention, BT)
    if "adoption_R" in bt:         # verdict de la règle d'adoption : « adopté » seulement si R est appliqué
        F.txt("adoption_r", "Verdict de la règle d'adoption de R", "adopté" if base == "R" else "non adopté : C gardé",
              BT)
    F.pct("cov_seuil", "Seuil de couverture d'une priorité financée : en dessous, sa position porte une remarque "
          "de couverture", SEUIL_COUVERTURE, "eustrat/forecast/coverage.py", 0)
    F.n("fiab_n_base", "Priorités déjà financées en 2025 (base des mesures de croissance 2026)",
        who["modele"].get("n_base", 0), BT)
    if shown and "sous_haut_fourchette" in who["modele"] and base_model(bt["modele_retenu"]) != "C":   # C : non informatif
        F.pct("fiab_sous_haut", "Part des montants réels sous le haut de fourchette (2026)",
              who["modele"]["sous_haut_fourchette"], BT, 0)
    sig = pd.read_parquet(d / "signals.parquet")
    for h, hz in HZ.items():
        f = fc[fc.horizon == hz].sort_values("rang")
        nc = f.non_classee.fillna(False).astype(bool) if "non_classee" in f else pd.Series(False, index=f.index)
        f = f[~nc]             # H-36 : une priorité non classée n'est citée dans aucun classement
        cur = sig[sig.horizon == hz].aide_budget.sum()
        F.eur(f"{h}_aides_actuelles", "Aides des 12 derniers mois, toutes priorités", cur, src + "/signals.parquet")
        if shown:
            # I3 : classement, tendances et montants sur les seules priorités financées ; aucun total prévu (non testé)
            grp = f.groupe if "groupe" in f else pd.Series("financée", index=f.index)
            new, f = f[grp == GROUP_NEW], f[grp == "financée"]
            pub = f.appels_annee_suivante_publies if "appels_annee_suivante_publies" in f else pd.Series(
                None, index=f.index)
            for t, key in POS_IDS.items():
                F.n(f"{h}_n_{key}", f"Priorités financées « {POSITION_LABELS[t]} » ({hz})",
                    int((f.tendance == t).sum()), src + "/forecast.parquet")
            F.n(f"{h}_n_moins_bien_non_publies", f"Priorités financées « {POSITION_LABELS['baisse']} » sans aucun "
                f"appel de l'année suivante publié ({hz})",
                int(((f.tendance == "baisse") & (pub == False)).sum()), src + "/forecast.parquet")  # noqa: E712
            cov = f.couverture_priorite if "couverture_priorite" in f else pd.Series(float("nan"), index=f.index)
            n_rem = sum(bool(position_remark(c, base, t, p)) for c, t, p in zip(cov, f.tendance, pub))
            if base == "R":
                F.n(f"{h}_n_tendance_passee", f"Priorités financées dont la position est estimée en partie par la "
                    f"tendance passée (couverture sous le seuil) ({hz})", n_rem,
                    src + "/forecast.parquet")
            else:
                F.n(f"{h}_n_remarque_couverture", f"Priorités financées classées portant la remarque « "
                    f"{REMARQUE_COUVERTURE_C} » (couverture sous le seuil) ({hz})", n_rem,
                    src + "/forecast.parquet")
            F.n(f"{h}_n_nouvelles", f"Nouvelles priorités programmées : sans aide sur les douze derniers mois, avec "
                f"des appels programmés ({hz})", len(new), src + "/forecast.parquet")
        rank_lab = "" if shown else " par aides actuelles"
        for i, r in enumerate(f.head(5).itertuples(), 1):
            F.txt(f"{h}_top{i}", f"Priorité au rang {i}{rank_lab} ({hz})", f"{r.priority_id} {names[r.priority_id]}",
                  src + "/forecast.parquet")
            if shown:
                F.txt(f"{h}_top{i}_position", f"Position de la priorité au rang {i} parmi les priorités financées "
                      f"({hz})",
                      trend_label(r.tendance, getattr(r, "appels_annee_suivante_publies", None),
                                  getattr(r, "couverture_priorite", None), base), src + "/forecast.parquet")
                F.add(f"{h}_top{i}_budget", f"Aides prévues par an, priorité au rang {i} ({hz})", r.budget_central,
                      f"{feur(r.budget_central)} (fourchette {feur(r.budget_bas)} à {feur(r.budget_haut)})",
                      src + "/forecast.parquet")
            else:
                F.eur(f"{h}_top{i}_actuel", f"Aides des 12 derniers mois, priorité au rang {i} ({hz})",
                      r.budget_actuel, src + "/forecast.parquet")
        if shown:
            for i, r in enumerate(f[f.tendance == "baisse"].head(3).itertuples(), 1):
                lab = trend_label(r.tendance, getattr(r, "appels_annee_suivante_publies", None),
                                  getattr(r, "couverture_priorite", None), base)
                F.txt(f"{h}_moins_bien{i}", f"Priorité « {POSITION_LABELS['baisse']} » n° {i} ({hz})",
                      f"{r.priority_id} {names[r.priority_id]}"
                      + (" : appels de l'an prochain non publiés" if lab == NOT_PUBLISHED else ""),
                      src + "/forecast.parquet")
        for k, s in SEG_SRC.items():
            o = opp[(opp.horizon == hz) & (opp.segment == s) & (opp.quadrant == "priorité d'action")]
            o = o.merge(f[["priority_id", "rang"]], on="priority_id").sort_values("rang")
            F.n(f"{h}_{k}_n_action", f"Priorités d'action pour les {SEGS[k]} ({hz})", len(o), src + "/opportunities.parquet")
            nhp = int(((opp.horizon == hz) & (opp.segment == s) & (opp.quadrant == HORS_PREVISION)).sum())
            F.n(f"{h}_{k}_n_hors_prevision", f"Priorités hors prévision (sans aide ni appel programmé) pour les "
                f"{SEGS[k]} ({hz})", nhp, src + "/opportunities.parquet")
            for i, r in enumerate(o.head(3).itertuples(), 1):
                F.txt(f"{h}_{k}_action{i}", f"Priorité d'action n° {i} pour les {SEGS[k]} ({hz})",
                      f"{r.priority_id} {names[r.priority_id]}", src + "/opportunities.parquet")
                F.pct(f"{h}_{k}_action{i}_part", "Part du segment dans les aides de cette priorité",
                      r.part_contribution, src + "/opportunities.parquet", 0)
    _prog_facts(F, meta.get("appels_programmes") or {})
    _coverage_facts(F, meta.get("couverture_annee_suivante"), src + "/meta.json")
    prog = opp[(opp.quadrant == "priorité d'action") & (opp.appels_programmes != "")]
    F.n("appels_programmes", "Appels déjà publiés sur les priorités d'action, tous segments (années : voir "
        "prog_annees)",
        len({c for v in prog.appels_programmes for c in v.split(", ") if c}), src + "/opportunities.parquet")
    return F, {"fc": fc, "opp": opp, "names": names, "bt": bt, "meta": meta, "shown": shown}


def _pid(p: str) -> str:
    """Code de programme en identifiant de fait appelable par {F:...} (minuscules, [a-z0-9_])."""
    return re.sub(r"[^a-z0-9_]", "_", str(p).lower())


def _coverage_facts(F: Facts, cm: dict | None, src: str) -> None:
    """Couverture de l'année suivante par des appels publiés : production (meta.json) et plis testés (lus dans
    backtest.json par la prévision)."""
    if not cm:
        return
    prod = cm["production"]
    date_fr = lambda s: "/".join(reversed(str(s).split("-")))
    F.pct("cov_part", "Part de l'année suivante déjà couverte par des appels publiés (appels connus de la fenêtre / "
          "aides des douze derniers mois)", prod.get("part") or 0.0, src, 0)
    F.eur("cov_appels", "Appels connus qui ouvrent dans les douze mois suivant la date de l'information",
          prod.get("appels_connus_eur", 0.0), src)
    F.eur("cov_aides", "Aides des douze derniers mois (dénominateur de la couverture)", prod.get("aides_12_mois_eur", 0.0),
          src)
    F.txt("cov_debut", "Début (exclu) de la fenêtre des appels connus", date_fr(prod["fenetre"]["apres"]), src)
    F.txt("cov_fin", "Fin de la fenêtre des appels connus", date_fr(prod["fenetre"]["jusqu_au"]), src)
    parts = [r["part"] for r in cm["plis"] if r.get("part") is not None]
    if parts:
        F.pct("cov_min_plis", "Plus faible part de l'année suivante couverte à l'origine parmi les plis testés et la "
              "mesure", min(parts), "results/forecast/backtest.json", 0)
    for r in cm["plis"]:
        c = r["cible"]
        F.pct(f"cov_pli_{c}_part", f"Part de l'année {c} couverte par des appels connus à l'origine (même calcul)",
              r["part"] or 0.0, "results/forecast/backtest.json", 0)
        if r["spearman_C"] is not None:
            F.add(f"cov_pli_{c}_c", f"Corrélation de rang de C, cible {c}", r["spearman_C"], fnum(r["spearman_C"], 2),
                  "results/forecast/backtest.json")
        if r["spearman_retour_moyenne"] is not None:
            F.add(f"cov_pli_{c}_rm", f"Corrélation de rang du retour vers la moyenne, cible {c}",
                  r["spearman_retour_moyenne"], fnum(r["spearman_retour_moyenne"], 2), "results/forecast/backtest.json")
        if r.get("spearman_R") is not None:
            F.add(f"cov_pli_{c}_r", f"Corrélation de rang de R (test exploratoire), cible {c}", r["spearman_R"],
                  fnum(r["spearman_R"], 2), "results/forecast/backtest.json")
    miss = missing_programmes(cm)
    F.txt("cov_non_publies", "Programmes financés sur les douze derniers mois sans aucun appel publié pour l'année "
          "suivante", ", ".join(miss) or "aucun", src)
    pp = prod.get("par_programme") or {}
    F.txt("cov_par_programme", "Couverture de l'année suivante par programme", " ; ".join(
        f"{PROG_NAMES.get(p, p)} : {fnum(100 * (v.get('part') or 0.0))} %" for p, v in pp.items()
        if v.get("aides_12_mois_eur", 0) > 0) or "aucune", src)
    for p, v in pp.items():       # H-36 : couverture κ de chaque programme financé (plafonnée à 100 %)
        if v.get("aides_12_mois_eur", 0) > 0:
            k = _pid(p)
            F.txt(f"cov_prog_{k}_nom", f"Nom du programme {p}", PROG_NAMES.get(p, p), src)
            F.pct(f"cov_prog_{k}_part", f"Couverture de l'année suivante, programme {p} (appels connus / aides des "
                  "douze derniers mois, plafonnée à 100 %)", min(1.0, v.get("part") or 0.0), src, 0)


def below_all_folds_sentence(F: Facts, cm: dict | None) -> str | None:
    """Mention renforcée (décision du 14/12/2026) en faits tracés ; None si la couverture n'est pas sous tous les cas
    testés ou si un fait manque."""
    mesure = next((r for r in (cm or {}).get("plis") or [] if r.get("usage") == "mesure"), None)
    if not cm or not cm.get("sous_tous_les_plis") or not mesure or "cov_min_plis" not in F.items \
            or f"cov_pli_{mesure['cible']}_c" not in F.items:
        return None
    return ("Couverture de production : {F:cov_part} des appels de l'an prochain publiés, plus faible que dans tous les "
            "cas du test sur le passé (minimum {F:cov_min_plis}). La fiabilité mesurée (corrélation de rang de C : "
            f"{{F:cov_pli_{mesure['cible']}_c}} en {mesure['cible']}) ne s'applique donc pas directement à ces "
            "classements : à lire comme fragiles.")


def coverage_paragraph(F: Facts, cm: dict | None) -> str | None:
    """Avertissement de la section Fiabilité, entièrement en faits tracés."""
    if not cm or "cov_part" not in F.items:
        return None
    t = ("Lire avant d'utiliser : la part de l'année suivante déjà couverte par des appels publiés est de "
         "{F:cov_part} aujourd'hui ({F:cov_appels} d'appels connus qui ouvrent après le {F:cov_debut} et jusqu'au "
         "{F:cov_fin}, pour {F:cov_aides} d'aides sur les douze derniers mois).")
    rows = [r for r in cm["plis"] if f"cov_pli_{r['cible']}_c" in F.items]
    if rows:
        t += (" Dans le test sur le passé, la même part valait " + " ; ".join(
            f"{{F:cov_pli_{r['cible']}_part}} pour la cible {r['cible']}{' (mesure)' if r['usage'] == 'mesure' else ''}"
            f" (corrélation de rang de C : {{F:cov_pli_{r['cible']}_c}})" for r in rows)
            + ". La performance de C suit cette part.")
    if cm.get("sous_tous_les_plis"):
        mention = below_all_folds_sentence(F, cm)
        if mention:
            t += " " + mention
    for r in rows:
        if r["cible"] in cm.get("plis_perdus_contre_retour_moyenne", []) and f"cov_pli_{r['cible']}_rm" in F.items:
            c = r["cible"]
            t += (f" Au pli de la cible {c} (couverture {{F:cov_pli_{c}_part}}), C n'a pas battu la prévision naïve "
                  f"« retour vers la moyenne » ({{F:cov_pli_{c}_c}} contre {{F:cov_pli_{c}_rm}}).")
    progs = [p for p in (cm["production"].get("par_programme") or {}) if f"cov_prog_{_pid(p)}_part" in F.items]
    if progs:
        t += (" Couverture de l'année suivante par programme, plafonnée à la couverture complète : " + " ; ".join(
            f"{{F:cov_prog_{_pid(p)}_nom}} {{F:cov_prog_{_pid(p)}_part}}" for p in progs) + ".")
    rr = [r for r in rows if f"cov_pli_{r['cible']}_r" in F.items]
    if rr:
        t += (" Face à C, le candidat R (mélange de C et du retour vers la moyenne selon la couverture, "
              "test exploratoire, {F:hyp_h36}) a une corrélation de rang de " + " ; ".join(
                  f"{{F:cov_pli_{r['cible']}_r}} contre {{F:cov_pli_{r['cible']}_c}} pour C à la cible {r['cible']}"
                  for r in rr) + ".")
    if "adoption_r" in F.items:
        t += " Règle d'adoption de R : {F:adoption_r}."
    modele = base_model(F.items["modele"]["valeur"]) if "modele" in F.items else None
    if modele == "R":
        if "court_n_tendance_passee" in F.items:
            t += (" Pour {F:court_n_tendance_passee} priorités financées dont la couverture est inférieure à "
                  "{F:cov_seuil}, la mention « " + MENTION_TENDANCE + " » est portée.")
    else:
        if "court_n_remarque_couverture" in F.items:
            t += (" Toutes les priorités financées sont classées ; {F:court_n_remarque_couverture} d'entre elles, "
                  "dont la couverture est inférieure à {F:cov_seuil}, portent la remarque « " + REMARQUE_COUVERTURE_C
                  + " ».")
    if modele != "R" and cm["production"].get("programmes_sans_appels_publies"):
        t += (" Programmes financés sur les douze derniers mois sans aucun appel publié pour l'année suivante : "
              "{F:cov_non_publies}. Une priorité financée par ces programmes peut être classée « "
              + POSITION_LABELS["baisse"] + " » faute d'appels connus, sans qu'aucune réduction ne soit annoncée ; "
              "elle est marquée « " + NOT_PUBLISHED + " ».")
    if not progs:
        t += " Couverture par programme : {F:cov_par_programme}."
    return _traced(t, F)


# Délais publiés (H-38) : (identifiant de fait, délai, libellé en lettres)
_DELAIS_NOTE = (("m3", -3, "trois ans avant"), ("m2", -2, "deux ans avant"), ("0", 0, "l'année d'entrée"),
                ("1", 1, "un an après"), ("2", 2, "deux ans après"))
_CONDITIONS = (("tendances_avant", "Tendances avant l'entrée"), ("effet_apres", "Intervalle de l'effet après"),
               ("placebos", "Placebos"))
# Nombres et dates des textes fixes LIMITES (les années sont admises telles quelles par check())
_NOMBRE_LIMITE = re.compile(r"\b\d{2}/\d{2}/\d{4}\b|\b(?!20[0-3]\d\b)\d+\b")


def _limites_facts(F: Facts) -> list[str]:
    """LIMITES réécrites avec des faits : chaque nombre ou date devient un fait tracé."""
    def fact(m: re.Match) -> str:
        fid = f"caus_lim_{sum(k.startswith('caus_lim_') for k in F.items) + 1}"
        F.txt(fid, "Valeur citée dans les limites de l'étude des annonces phares", m.group(0),
              "eustrat/forecast/causalite_run.py")
        return f"{{F:{fid}}}"
    return [_NOMBRE_LIMITE.sub(fact, t) for t in LIMITES]


def causal_facts(F: Facts, c: dict, src: str) -> None:
    """Faits de la section « Effet des annonces phares » (H-38), lus dans `causalite.json`."""
    def signed(fid: str, lib: str, v: float | None):
        F.add(fid, lib, v, _signe(v), src)

    decision = c["decision"]["decision"]
    F.txt("caus_decision", "Décision sur l'effet des annonces phares", c["decision"]["texte"], src)
    after = c["effet_apres"]
    for suffix, key, what in (("", "effet", "Effet moyen après l'entrée (écart de log)"),
                              ("_bas", "bas", "Effet moyen après l'entrée, bas de l'intervalle"),
                              ("_haut", "haut", "Effet moyen après l'entrée, haut de l'intervalle")):
        signed("caus_apres" + suffix, what, after[key])
    delais = {d["delai"]: d for d in c["delais"]}
    coef = c["controle_effets_fixes"]["coefficients"]
    for k, e, lab in _DELAIS_NOTE:
        d = delais.get(e, {})
        signed(f"caus_e_{k}", f"Écart de log, {lab}", d.get("effet"))
        signed(f"caus_e_{k}_bas", f"Écart de log, {lab}, bas de l'intervalle", d.get("bas"))
        signed(f"caus_e_{k}_haut", f"Écart de log, {lab}, haut de l'intervalle", d.get("haut"))
        signed(f"caus_fe_{k}", f"Contrôle à effets fixes, {lab}", coef.get(str(e)))
    F.n("caus_n_traites", "Priorités des vagues traitées", sum(c["vagues"].values()), src)
    for g, n in c["vagues"].items():
        F.n(f"caus_vague_{g}", f"Priorités entrées en {g}", n, src)
    p = c["placebos"]["p"]
    lab = "Part des placebos à effet au moins aussi grand en valeur absolue"
    if p is None:
        F.add("caus_p_placebo", lab, None, C.NON_ESTIMABLE, src)
    else:
        F.pct("caus_p_placebo", lab, p, src)
    F.pct("caus_niveau", "Niveau des intervalles", 0.95, "eustrat/forecast/causalite.py", 0)
    F.txt("caus_mention", "Mention obligatoire de l'estimation causale", C.MENTION_CAUSALE, src)
    F.txt("caus_mention_controle", "Mention du contrôle à effets fixes", C.MENTION_CONTROLE, src)
    variante = ("adoptée" if c["variante"]["adoptee"] else "non adoptée : modèle retenu inchangé"
                if decision == C.DEMONTRE else "non calculée : effet non démontré")
    F.txt("caus_variante", "Variante de prévision avec l'effet des annonces phares", variante, src)
    F.txt("hyp_h38", "Hypothèse du module causalité", "H-38", "docs/HYPOTHESES.md")


def causal_section(F: Facts, c: dict) -> list[dict]:
    """Section « Effet des annonces phares » : constat, décision et tests, écarts par délai, contrôle, limites et
    mention. Effets moyens par délai seulement, jamais par priorité. Appeler `causal_facts` d'abord."""
    decision = c["decision"]["decision"]
    if decision == C.DEMONTRE:
        constat = ("Après l'entrée d'une priorité dans un document phare, le budget de ses appels s'écarte en moyenne "
                   "de {F:caus_apres} (écart de log, intervalle à {F:caus_niveau} : {F:caus_apres_bas} à "
                   "{F:caus_apres_haut}) de celui des priorités pas encore entrées.")
    else:
        constat = ("Pas d'effet démontrable de l'entrée d'une priorité dans un document phare sur le budget de ses "
                   "appels.")
    constat += (" Priorités des vagues traitées : {F:caus_n_traites} ("
                + " ; ".join(f"{g} : {{F:caus_vague_{g}}}" for g in c["vagues"]) + ").")
    tests = "Décision : {F:caus_decision}."
    if decision == C.INSUFFISANT:          # rien n'a été testé : aucun résultat de condition
        tests += " Conditions du seuil : non testé."
    else:
        tests += "".join(f" {lab} : condition {'remplie' if c['tests'][k] else 'non remplie'}."
                         for k, lab in _CONDITIONS)
        tests += (" Effet moyen après : {F:caus_apres} (intervalle à {F:caus_niveau} : {F:caus_apres_bas} à "
                  "{F:caus_apres_haut}). Part des placebos à effet au moins aussi grand : {F:caus_p_placebo}.")
    tests += " Variante de prévision avec cet effet : {F:caus_variante}."
    delais = ("Écart moyen par délai (écart de log, intervalle à {F:caus_niveau}) : " + " ; ".join(
        f"{lab} : {{F:caus_e_{k}}} ({{F:caus_e_{k}_bas}} à {{F:caus_e_{k}_haut}})"
        for k, _, lab in _DELAIS_NOTE) + ". L'année précédant l'entrée sert de base.")
    controle = ("Contrôle par régression à effets fixes (écart de log par délai) : " + " ; ".join(
        f"{lab} : {{F:caus_fe_{k}}}" for k, _, lab in _DELAIS_NOTE) + " ({F:caus_mention_controle}).")
    p = lambda t: {"type": "p", "texte": _traced(t, F)}
    limites = [_traced(t, F) for t in _limites_facts(F)]
    return [{"type": "h1", "texte": "Effet des annonces phares"}, p(constat), p(tests), p(delais), p(controle),
            {"type": "puces", "items": limites}, p("Mention obligatoire ({F:hyp_h38}) : {F:caus_mention}.")]


def position_cell(r, modele) -> str:
    """Cellule « Position » : libellé, suivi de la remarque de couverture sauf si le libellé la porte déjà."""
    couv = getattr(r, "couverture_priorite", None)
    pub = getattr(r, "appels_annee_suivante_publies", None)
    lab = trend_label(r.tendance, pub, couv, modele)
    rem = position_remark(couv, modele, r.tendance, pub)
    return f"{lab} ({rem})" if rem else lab


def build_note(run, version: str, llm: LLM | None = None) -> dict:
    F, ctx = facts(version)
    out = RESULTS / "forecast" / version
    shown = ctx["shown"]
    medium_copy = bool(ctx["meta"].get("mention_moyen_terme"))
    text = note_commentary(F, llm or LLM(run), shown, medium_copy)
    env_p = RESULTS / "forecast" / "mff" / "envelopes_dedup.parquet"
    horizons = envelope_section(F, pd.read_parquet(env_p) if env_p.exists() else None,
                                ctx["meta"].get("appels_programmes") or {})
    fc, names = ctx["fc"], ctx["names"]
    f = lambda k: F.items[k]["texte"]

    def funded(hz: str) -> pd.DataFrame:
        d = fc[fc.horizon == hz]
        if "non_classee" in d:          # H-36 : une priorité non classée ne figure dans aucun classement
            d = d[~d.non_classee.fillna(False).astype(bool)]
        return d[d.groupe == "financée"] if shown and "groupe" in d else d

    modele = F.items["modele"]["valeur"]
    base = base_model(modele)
    variante = modele.endswith(SUFFIXE)
    mention_score = C.MENTION_SCORE_VARIANTE if variante else MENTION_SCORE
    causal_p, causal = out / "causalite.json", []
    c = json.loads(causal_p.read_text(encoding="utf-8")) if causal_p.exists() else {}
    if "decision" in c:          # règle seule écrite (calcul interrompu) : pas de section
        causal_facts(F, c, f"results/forecast/{version}/causalite.json")
        causal = causal_section(F, c)

    _position_cell = position_cell

    def top_table(hz: str, titre: str) -> dict:
        d = funded(hz).sort_values("rang").head(15)
        if not shown:
            return {"titre": titre, "colonnes": ["Priorité (rang)", "Aides des douze derniers mois"],
                    "lignes": [[f"{r.rang}. {r.priority_id} {names[r.priority_id]}", feur(r.budget_actuel)]
                               for r in d.itertuples()],
                    "source": f"results/forecast/{version}/forecast.parquet", "petit": True}
        return {"titre": titre, "colonnes": ["Priorité (rang)", "Position", "Confiance", "Aides par an, central",
                                             "Haut de fourchette"],
                "lignes": [[f"{r.rang}. {r.priority_id} {names[r.priority_id]}",
                            _position_cell(r, base), r.confiance,
                            feur(r.budget_central), feur(r.budget_haut)] for r in d.itertuples()],
                "source": f"results/forecast/{version}/forecast.parquet", "petit": True}

    how_r = ("Il a été adopté sur ses prévisions hors pli des cibles {F:plis} par la règle écrite avant son calcul ; il "
             "n'apprend aucun paramètre (mélange de C et du retour vers la moyenne selon la couverture de chaque "
             "priorité), sans réglage, et prévoit avec la seule information de la fin de l'année précédente. Il a été "
             "mesuré sur 2026 avec l'information de fin 2025,")
    how = (how_r if base == "R" else "Il a été choisi sur ses prévisions hors pli (cibles {F:plis}) ; il n'apprend aucun paramètre de "
           "classement (retrait et fourchette viennent des erreurs hors pli), sans réglage ni réajustement, et prévoit avec la seule information de la fin de l'année précédente. Il a été "
           "mesuré sur 2026 avec l'information de fin 2025," if base == "C" else
           "Il a été choisi sur ses prévisions hors pli (cibles {F:plis}), chaque année prévue par un modèle appris "
           "sur les seules années antérieures et avec la seule information de la fin de l'année précédente, puis "
           "réajusté sur les cibles {F:plis_reajustement} et mesuré sur 2026 avec l'information de fin 2025,")
    if variante and "hyp_h38" not in F.items:
        F.txt("hyp_h38", "Hypothèse du module causalité", "H-38", "docs/HYPOTHESES.md")
    plus = ", plus l'effet des annonces phares ({F:hyp_h38})," if variante else ""
    fiab = _traced(
        "Le modèle ({F:modele})" + plus + " prévoit la croissance des aides d'une année sur l'autre. " + how + " sur les "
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
    cands_j7 = [(c, key) for c, key in NEW_J7.items() if f"fiab_{key}_spearman" in F.items]
    if cands_j7:
        fiab += " " + _traced(" ".join(
            f"Candidat {c} (test exploratoire, {{F:hyp_h36}}) : corrélation {{F:fiab_{key}_spearman}}, vingt plus "
            f"fortes hausses {{F:fiab_{key}_top20}}, tendance exacte {{F:fiab_{key}_tendance}}."
            for c, key in cands_j7), F)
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
                                                          "testé)")},
               {"type": "p", "texte": POSITION_NOTE}] if shown else
              [{"type": "table", **top_table("2027-2028", "Priorités par aides actuelles (douze derniers mois)")}])
    if shown and "groupe" in fc:
        nw = fc[(fc.horizon == "2027-2028") & (fc.groupe == GROUP_NEW)].sort_values("budget_central", ascending=False)
        if len(nw):
            tables.append({"type": "table", "titre": "Nouvelles priorités programmées, 2027-2028 (sans aide sur les "
                                                     "douze derniers mois, sans tendance)",
                           "colonnes": ["Priorité", "Appels programmés par an"],
                           "lignes": [[f"{r.priority_id} {names[r.priority_id]}", feur(r.budget_central)]
                                      for r in nw.head(15).itertuples()],
                           "source": f"results/forecast/{version}/forecast.parquet", "petit": True})
    if medium_copy:
        mm = ctx["meta"]["mention_moyen_terme"]
        tables.append({"type": "p", "texte": "Moyen terme : " + mm + "."})
    cov_p = coverage_paragraph(F, ctx["meta"].get("couverture_annee_suivante"))
    mention_cov = below_all_folds_sentence(F, ctx["meta"].get("couverture_annee_suivante"))

    recs = text["recommandations"]
    spec = {
        "titre": "Où iront les aides européennes : note de stratégie",
        "sous_titre": "Priorités de l'UE, aides futures et entreprises à cibler, 2027-2028 et 2028-2034",
        "date": date.today().strftime("%d/%m/%Y"),
        "faits_ref": f"Résultats : version {f('version')}, information arrêtée au {f('date_coupure')}. "
                     f"Exécution {run.id}.",
        "mention": "Prévisions, pas certitudes. Chaque chiffre vient de la fiche de faits (annexe) et renvoie à sa "
                   "table source. " + (
                       f"{mention_score} La fiabilité du score n'a pas été vérifiée par des humains." if variante else
                       "Un score n'établit pas de lien de cause à effet et sa fiabilité n'a pas été vérifiée par des "
                       "humains.") + " Le commentaire a été rédigé avec l'aide d'un modèle de langue, sans "
                   "qu'il puisse écrire de chiffre lui-même. Aucune entreprise n'est nommée.",
        "blocs": [
            {"type": "h1", "texte": "Constats clés"},
            {"type": "puces", "items": text["resume"]},
            {"type": "h1", "texte": "Fiabilité"},
            *([{"type": "p", "texte": cov_p}] if cov_p else []),
            {"type": "p", "texte": fiab},
            *([{"type": "p", "texte": _traced(f"Mention obligatoire ({{F:hyp_h33}}) : {bt['mention_exploratoire']}.",
                                              F)}] if bt.get("mention_exploratoire") else []),
            *([{"type": "p", "texte": _traced("Mention obligatoire ({F:hyp_h36}) : {F:mention_j7}.", F)}]
              if "mention_j7" in F.items else []),
            *causal,
            *horizons,
            {"type": "h1", "texte": "Où vont les priorités de l'UE"},
            *([{"type": "p", "texte": _traced(mention_cov, F)}] if mention_cov else []),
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
                f"{mention_score} Les budgets annuels par priorité sont très volatils. La proposition 2028-2034 est "
                "en négociation.",
                "Variable testée ensuite (H-33) : les appels déjà programmés pour l'année suivante, rapportés aux "
                "aides de l'année ; deux candidats de plus, B+ (la régression avec cette variable) et C (cette "
                "variable seule, sans réglage). Tendances affichées seulement si le modèle retenu bat aussi les "
                "trois prévisions naïves en moyenne de ses prévisions hors pli.",
                "Hypothèses H-27 à H-38 : docs/HYPOTHESES.md."]},
            {"type": "saut"},
            {"type": "h1", "texte": "Annexe : faits cités"},
            {"type": "table", "titre": "Faits cités", "colonnes": ["Libellé", "Valeur", "Source"],
             "lignes": [[F.items[k]["libelle"], F.items[k]["texte"][:120], F.items[k]["source"]]
                        for k in sorted(set(text["_cites"]) | {k for k in F.items
                                                                if k.startswith(("env_", "prog_", "cov_", "caus_"))})],
             "source": "eustrat/forecast/note.py", "petit": True},
        ]}
    (out / "note.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "faits.json").write_text(json.dumps(F.items, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    docx = out / "note_strategique.docx"
    subprocess.run(["node", str(HERE / "build_docx.js"), str(out / "note.json"), str(docx)], check=True)
    pdf = to_pdf(docx)
    run.output("forecast-note", path=str(docx), pdf=str(pdf) if pdf else None)
    return {"docx": docx, "pdf": pdf, "faits": len(F.items)}
