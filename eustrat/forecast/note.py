"""Note stratégique J6 pour un cabinet de conseil en aides et subventions (Word et PDF).

Même garde-fou que le rapport (H-25) : chaque chiffre vient d'une fiche de faits calculée ici, le modèle rédige en
appelant les faits par identifiant ({F:id}) et tout chiffre écrit en dur fait rejeter le texte. Aucun nom
d'entreprise : les recommandations portent sur des types d'entreprises (segments).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import date

import pandas as pd

from ..config import RESULTS, settings
from ..llm import LLM
from ..report.facts import Facts, feur, fnum
from ..report.write import HERE, REF, check, fill, to_pdf

SEGS = {"pme": "PME", "grandes": "grandes entreprises et ETI (non PME)", "ue13": "entreprises de l'UE-13",
        "nouveaux": "nouveaux entrants"}
SEG_SRC = {"pme": "pme", "grandes": "non_pme", "ue13": "ue13", "nouveaux": "nouvel_entrant"}
HZ = {"court": "2027-2028", "moyen": "2028-2034"}

SYSTEM = """Tu rédiges, en français, une note de stratégie pour un cabinet de conseil qui aide des entreprises de
toute l'UE à obtenir des aides et subventions européennes. Lecteur : associé du cabinet, pressé, non spécialiste
des données. Ton direct et sobre, phrases courtes, pas de jargon, pas d'emphase.

Règle absolue sur les chiffres : tu n'écris aucun chiffre toi-même. Chaque nombre, montant, pourcentage ou nom de
priorité passe par un fait de la fiche, écrit {F:identifiant} ; il sera remplacé par sa valeur exacte. Tu peux
écrire des identifiants de priorité (P12) et des années (2027). N'utilise que des identifiants de la fiche.

Prudence : ce sont des prévisions. Un score n'établit pas de lien de cause à effet et sa fiabilité n'a pas été
vérifiée par des humains. Le moyen terme (2028-2034) n'a pas été testé : présente-le comme un scénario. Ne nomme
aucune entreprise."""

USER = """FICHE DE FAITS (identifiant | libellé | valeur)
{facts}

Rédige :
- resume : 4 à 5 constats clés pour le cabinet, une phrase chacun ;
- priorites : où vont les priorités de l'UE, à court et à moyen terme, 2 à 3 paragraphes ;
- aides : quelles aides devraient monter ou baisser et avec quelle fiabilité, 2 paragraphes ;
- recommandations : pour chaque type d'entreprise (pme, grandes, ue13, nouveaux) et chaque horizon (court, moyen),
  une recommandation d'action de 40 à 80 mots : quelles priorités viser, pourquoi, et quoi préparer.
Paragraphes de 60 à 120 mots."""

_REC = {"type": "object", "properties": {"court": {"type": "string"}, "moyen": {"type": "string"}},
        "required": ["court", "moyen"], "additionalProperties": False}
SCHEMA = {"type": "object", "properties": {
    "resume": {"type": "array", "items": {"type": "string"}},
    "priorites": {"type": "array", "items": {"type": "string"}},
    "aides": {"type": "array", "items": {"type": "string"}},
    "recommandations": {"type": "object", "properties": {k: _REC for k in SEGS}, "required": list(SEGS),
                        "additionalProperties": False}},
    "required": ["resume", "priorites", "aides", "recommandations"], "additionalProperties": False}
PROMPT_VERSION = hashlib.sha256((SYSTEM + USER + json.dumps(SCHEMA)).encode()).hexdigest()[:12]


def _texts(out: dict) -> list[str]:
    return [*out["resume"], *out["priorites"], *out["aides"],
            *[v for r in out["recommandations"].values() for v in r.values()]]


def note_commentary(F: Facts, llm) -> dict:
    model = settings()["llm"]["models"]["taxonomy"]
    facts = "\n".join(f"{k} | {v['libelle']} | {v['texte']}" for k, v in F.items.items())
    user, ids = USER.format(facts=facts), set(F.items)
    for attempt in range(3):
        out = llm.json(purpose="forecast-note", model=model, system=SYSTEM, user=user, schema=SCHEMA, effort="medium",
                       prompt_version=PROMPT_VERSION)
        errs = [e for t in _texts(out) for e in check(t, ids)]
        if not errs:
            filled = {k: [fill(p, F) for p in out[k]] for k in ("resume", "priorites", "aides")}
            filled["recommandations"] = {s: {h: fill(t, F) for h, t in r.items()}
                                         for s, r in out["recommandations"].items()}
            filled["_cites"] = sorted({m for t in _texts(out) for m in REF.findall(t)})
            return filled
        user = (USER.format(facts=facts) + "\n\nTa version précédente a été rejetée : "
                + "; ".join(sorted(set(errs))[:20]) + ". Réécris sans aucun chiffre en dur, uniquement des {F:id}."
                + f"\n(tentative {attempt + 2})")
    raise RuntimeError("note rejetée : " + "; ".join(sorted(set(errs))[:10]))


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
    m = bt["mesure_2026"][bt["modele_retenu"]]
    F.add("fiab_spearman", "Corrélation de rang entre prévu et réel (2026)", m["spearman"],
          fnum(m["spearman"], 2), "results/forecast/backtest.json")
    F.pct("fiab_top20", "Part des 20 priorités prévues en tête réellement en tête (2026)", m["precision_top20"],
          "results/forecast/backtest.json", 0)
    F.pct("fiab_tendance", "Part des tendances exactes (2026)", m.get("tendance_exacte", 0),
          "results/forecast/backtest.json", 0)
    F.add("fiab_spearman_croissance", "Corrélation de rang entre croissance prévue et réelle (2026)",
          m.get("spearman_croissance", 0), fnum(m.get("spearman_croissance", 0), 2), "results/forecast/backtest.json")
    F.pct("fiab_top20_hausse", "Part des 20 plus fortes hausses prévues parmi les 20 plus fortes réelles (2026)",
          m.get("precision_top20_hausse", 0), "results/forecast/backtest.json", 0)
    F.pct("fiab_sous_haut", "Part des montants réels sous le haut de fourchette (2026)",
          m.get("sous_haut_fourchette", 0), "results/forecast/backtest.json", 0)
    F.n("fiab_n_base", "Priorités déjà financées en 2023 (base des mesures de croissance)", m.get("n_base", 0),
        "results/forecast/backtest.json")
    sig = pd.read_parquet(d / "signals.parquet")
    for h, hz in HZ.items():
        f = fc[fc.horizon == hz].sort_values("rang")
        for t in ("forte hausse", "hausse", "stable", "baisse"):
            F.n(f"{h}_n_{t.replace(' ', '_')}", f"Priorités en {t} ({hz})", int((f.tendance == t).sum()),
                src + "/forecast.parquet")
        cur = sig[sig.horizon == hz].aide_budget.sum()
        F.eur(f"{h}_aides_actuelles", "Aides des 12 derniers mois, toutes priorités", cur, src + "/signals.parquet")
        F.eur(f"{h}_aides_prevues", f"Aides prévues par an, toutes priorités ({hz})", f.budget_central.sum(),
              src + "/forecast.parquet")
        for i, r in enumerate(f.head(5).itertuples(), 1):
            F.txt(f"{h}_top{i}", f"Priorité au rang {i} ({hz})", f"{r.priority_id} {names[r.priority_id]}",
                  src + "/forecast.parquet")
            F.txt(f"{h}_top{i}_tendance", f"Tendance de la priorité au rang {i} ({hz})", r.tendance,
                  src + "/forecast.parquet")
            F.add(f"{h}_top{i}_budget", f"Aides prévues par an, priorité au rang {i} ({hz})", r.budget_central,
                  f"{feur(r.budget_central)} (fourchette {feur(r.budget_bas)} à {feur(r.budget_haut)})",
                  src + "/forecast.parquet")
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
    prog = opp[(opp.quadrant == "priorité d'action") & (opp.appels_programmes != "")]
    F.n("appels_programmes", "Appels 2027-2028 déjà publiés sur les priorités d'action (tous segments)",
        len({c for v in prog.appels_programmes for c in v.split(", ") if c}), src + "/opportunities.parquet")
    return F, {"fc": fc, "opp": opp, "names": names, "bt": bt, "meta": meta}


def build_note(run, version: str, llm: LLM | None = None) -> dict:
    F, ctx = facts(version)
    out = RESULTS / "forecast" / version
    text = note_commentary(F, llm or LLM(run))
    fc, names = ctx["fc"], ctx["names"]
    f = lambda k: F.items[k]["texte"]

    def top_table(hz: str, titre: str) -> dict:
        d = fc[fc.horizon == hz].sort_values("rang").head(15)
        return {"titre": titre, "colonnes": ["Priorité (rang)", "Tendance", "Confiance", "Aides par an, central",
                                             "Haut de fourchette"],
                "lignes": [[f"{r.rang}. {r.priority_id} {names[r.priority_id]}", r.tendance, r.confiance,
                            feur(r.budget_central), feur(r.budget_haut)] for r in d.itertuples()],
                "source": f"results/forecast/{version}/forecast.parquet", "petit": True}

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
            {"type": "p", "texte": (
                f"Le modèle ({f('modele')}) a été testé sur le passé : avec la seule information disponible fin "
                f"2023, réglé sur 2025, puis mesuré sur 2026. Corrélation de rang entre aides prévues et réelles : "
                f"{f('fiab_spearman')}. Parmi les 20 priorités annoncées en tête, {f('fiab_top20')} y étaient "
                "réellement. Ce classement reflète surtout la taille actuelle des priorités. Sur la seule "
                f"croissance, mesurée sur les {f('fiab_n_base')} priorités déjà financées en 2023, la corrélation "
                f"tombe à {f('fiab_spearman_croissance')} et {f('fiab_top20_hausse')} des 20 plus fortes hausses "
                f"annoncées l'ont été réellement. La tendance n'est exacte que pour {f('fiab_tendance')} d'entre "
                f"elles ; le montant réel reste sous le haut de fourchette pour {f('fiab_sous_haut')}. Le "
                "classement des priorités est donc plus fiable que la prévision de leur croissance et que les "
                "montants ; le moyen terme n'a pas pu être testé.")},
            {"type": "h1", "texte": "Où vont les priorités de l'UE"},
            *[{"type": "p", "texte": p} for p in text["priorites"]],
            {"type": "table", **top_table("2027-2028", "Priorités les plus porteuses, 2027-2028 (testé)")},
            {"type": "table", **top_table("2028-2034", "Priorités les plus porteuses, 2028-2034 (scénario non testé)")},
            {"type": "h1", "texte": "Les aides à venir"},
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
                "Deux modèles : une grille de signaux pondérée (poids lisibles, réglés sur 2025) et une "
                "régression ; la combinaison n'est retenue que si elle bat la grille sur 2026.",
                "Segments : PME, grandes entreprises, UE-13, UE-15, pays, nouveaux entrants (aucun projet signé "
                "avant 2024), à partir des entreprises financées en 2024-2026 ; accessibilité = place du segment, "
                "faible concentration, part de nouveaux entrants.",
                "Montants : budget pondéré des appels qui déclinent la priorité, par an ; la fourchette vient des "
                "erreurs observées en 2025.",
                "Un score n'établit pas de lien de cause à effet. Les budgets annuels par priorité sont très "
                "volatils. La proposition 2028-2034 est en négociation.",
                "Hypothèses H-27 à H-30 : docs/HYPOTHESES.md."]},
            {"type": "saut"},
            {"type": "h1", "texte": "Annexe : faits cités"},
            {"type": "table", "titre": "Faits cités", "colonnes": ["Libellé", "Valeur", "Source"],
             "lignes": [[F.items[k]["libelle"], F.items[k]["texte"][:120], F.items[k]["source"]]
                        for k in text["_cites"]],
             "source": "eustrat/forecast/note.py", "petit": True},
        ]}
    (out / "note.json").write_text(json.dumps(spec, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "faits.json").write_text(json.dumps(F.items, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    docx = out / "note_strategique.docx"
    subprocess.run(["node", str(HERE / "build_docx.js"), str(out / "note.json"), str(docx)], check=True)
    pdf = to_pdf(docx)
    run.output("forecast-note", path=str(docx), pdf=str(pdf) if pdf else None)
    return {"docx": docx, "pdf": pdf, "faits": len(F.items)}
