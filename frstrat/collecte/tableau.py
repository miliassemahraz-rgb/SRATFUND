"""Tableau de bord HTML de la collecte : agrégats uniquement (aucun SIREN, aucun nom, aucune ligne individuelle)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from frstrat import assistant
from frstrat.collecte import actualites as moteur, lecture, qualite as qualite_mod
from frstrat.config import RESULTS, liens

GABARIT = Path(__file__).with_name("tableau_gabarit.html")
MARQUEUR = "/*DONNEES*/null"
ANNEE_MIN = 2016                  # première année affichée (historique allongé, HF-91)
JOURNAUX_PRECEDENTS = 8
SOURCES_AIDES = ("ademe", "fonds_vert", "minimis", "cordis_fr", "cordis_h2020", "scdl_subventions", "subv_regions", "fts_fr", "inov_laureats", "fonds_ue_regions")
LICENCES = {"ademe": "Licence Ouverte 2.0 (data.gouv.fr)", "fonds_vert": "Licence Ouverte 2.0 (data.gouv.fr)",
            "minimis": "Licence Ouverte 2.0 (data.gouv.fr)",
            "cordis_fr": "Réutilisation autorisée par la Commission européenne",
            "cordis_h2020": "Réutilisation autorisée par la Commission européenne",
            "eurostat": "Réutilisation autorisée par la Commission européenne",
            "insee_bdm": "Licence Ouverte 2.0 (INSEE)", "eurostat_long": "Réutilisation autorisée par la Commission européenne",
            "insee_climat": "Données publiques de l'INSEE", "insee_creations": "Licence Ouverte 2.0 (INSEE)",
            "insee_defaillances": "Données publiques de l'INSEE", "budget_plf": "Licence Ouverte 2.0 (data.gouv.fr)",
            "budget_etat": "Licence Ouverte 2.0 (ministères économiques et financiers, data.economie.gouv.fr et data.gouv.fr)",
            "bodacc": "Licence Ouverte (DILA, data.gouv.fr)", "cdc_laureats": "Licence Ouverte 2.0 (Caisse des Dépôts)",
            "sirene": "Licence Ouverte 2.0 (INSEE)",
            "scdl_subventions": "Variable selon le jeu : Licence Ouverte 2.0 le plus souvent, parfois non précisée",
            "scdl_hors_schema": "Licence Ouverte (1.0 ou 2.0) ou ODbL, notée par jeu (data.gouv.fr, éditeurs de la liste blanche)",
            "subv_regions": "Licence Ouverte 2.0 (Bretagne, Centre-Val de Loire, Normandie, Pays de la Loire, Grand Est) ; "
                            "non spécifiée sur data.gouv.fr (Bourgogne-Franche-Comté, Hauts-de-France)",
            "fts_fr": "Réutilisation autorisée par la Commission européenne",
            "inov_laureats": "Licence Ouverte 2.0 (ministère chargé de la recherche)",
            "fonds_ue_regions": "Licence Ouverte 2.0 (Régions Île-de-France, Bretagne et Normandie) ; "
                                "Open Database License (ODbL) (attribution : Région des Pays de la Loire, ODbL) ; réutilisation des "
                                "informations publiques, CRPA L321-1 et L322-1 (Régions Centre-Val de Loire, Occitanie et Guyane)",
            "aap_eu": "Réutilisation autorisée par la Commission européenne",
            "aap_idf": "Licence Ouverte 2.0 (Région Île-de-France, data.gouv.fr)",
            "aap_occitanie": "Licence Ouverte 2.0 (Région Occitanie, data.gouv.fr)",
            "aap_anr_dgpie": "Open Database License (ODbL) (ANR, data.gouv.fr)",
            "aap_tee": "Licence Ouverte 2.0 (Transition écologique des entreprises, data.gouv.fr)"}
STATUTS_SIREN = ("verifie", "masque_personne_physique", "masque_non_verifie")


def _lundi_suivant(d: date) -> date:
    return d + timedelta(days=7 - d.weekday())


def _comptes(s: pd.Series, vide: str) -> list[dict]:
    c = s.astype("object").where(s.notna(), vide).value_counts()
    return [{"cle": str(k), "n": int(v)} for k, v in c.items()]


def _actualites(v: str, jr: dict, jd: Path, aides, ctx, bud, man, base, aap=None, aap_prec=None, be=None, be_prec=None) -> list[dict]:
    """Actualités de la version courante (journal, sinon calculées) + celles des 8 journaux précédents,
    dédupliquées par id : un fait « événement » (dispositif, secteurs) garde sa PREMIÈRE semaine (pas de nouvelle carte
    chaque semaine), un fait « état » (contexte, budget, de minimis, sources) la plus récente. Plus récentes d'abord."""
    cour = jr.get("actualites")
    if cour is None:
        prec = next((x for x in reversed(lecture.versions(base)) if x < v), None)
        cour = moteur.actualites(aides, ctx, bud, man, jr, precedent=lecture.manifest(prec, base) if prec else None,
                                 aap=aap, aap_precedent=aap_prec, budget_etat=be, budget_etat_precedent=be_prec)
    toutes = list(cour)
    anciens = sorted((p for p in jd.glob("*.json") if p.stem < v), reverse=True)[:JOURNAUX_PRECEDENTS] if jd.is_dir() else []
    for p in anciens:
        try:
            toutes += json.loads(p.read_text(encoding="utf-8")).get("actualites", [])
        except (OSError, ValueError):
            continue
    vus: dict[str, dict] = {}
    for x in sorted(toutes, key=lambda x: x["version"], reverse=True):
        if x["id"] not in vus or moteur.est_evenement(x["id"]):      # événement : l'écrasement garde la plus ancienne
            vus[x["id"]] = x
    ordre = sorted(vus.values(), key=lambda x: (-x["importance"], x["id"]))
    return sorted(ordre, key=lambda x: x["version"], reverse=True)       # tri stable : version, puis importance


def _aap(v: str, base) -> tuple:
    """Tables `aap` de la version et de la précédente ; None quand une version n'en a pas (collectes antérieures à C7)."""
    def charge(x):
        try:
            return lecture.load("aap", x, base)
        except FileNotFoundError:
            return None
    prec = next((x for x in reversed(lecture.versions(base)) if x < v), None)
    return charge(v), (charge(prec) if prec else None)


def _qualite(man: dict) -> dict:
    """Qualité des données par source (HF-92), depuis le manifeste : champs choisis, montants en millions d'euros."""
    out = []
    for nom, s in man["sources"].items():
        q = s.get("qualite")
        if not q:
            continue
        ab = q.get("aberrants") or {}
        nt = s.get("nettoyage")
        out.append({"nettoyage": ({"lues": int(nt["lignes_lues"]), "corrigees": int(nt["corrigees"]), "nettees": int(nt["nettees"]),
                                   "quarantaine": int(nt["quarantaine"]), "motifs": nt.get("quarantaine_par_motif") or {},
                                   "doublons_retires": int(nt["doublons_retires"]), "doublons_probables": int(nt["doublons_probables"]),
                                   "ajustements_negatifs": int(nt.get("ajustements_negatifs", 0)),
                                   "identifiants_invalides": int(nt.get("identifiants_invalides", 0)),
                                   "avant_meur": round(float(nt["montant_avant_eur"]) / 1e6, 1),
                                   "apres_meur": round(float(nt["montant_apres_eur"]) / 1e6, 1),
                                   "drapeaux": nt.get("drapeaux") or {}, "hors_series": nt.get("hors_series"),
                                   "unite_suspecte": nt.get("unite_suspecte")} if nt else None), "nom": nom, "sante": q["sante"], "motifs": list(q.get("motifs") or []), "statut": q.get("statut_collecte"),
                    "lignes": int(q.get("lignes") or 0), "lignes_precedentes": q.get("lignes_precedentes"),
                    "ecart_lignes": q.get("ecart_lignes"), "fraicheur": q.get("fraicheur"),
                    "colonnes_ajoutees": list(q.get("colonnes_ajoutees") or []),
                    "colonnes_retirees": list(q.get("colonnes_retirees") or []),
                    "nuls": q.get("part_montants_nuls_ou_negatifs"), "doublons": q.get("doublons"),
                    "aberrants": ({"n": int(ab.get("n", 0)), "seuil_meur": round(float(ab["seuil_eur"]) / 1e6),
                                   "maximum_meur": round(float(ab["maximum_eur"]) / 1e6, 1) if ab.get("maximum_eur") is not None else None}
                                  if ab else None)})
    seuils = qualite_mod.charger_seuils()
    return {"nettoyage": man.get("nettoyage"), "sources": out, "synthese": man.get("qualite") or qualite_mod.synthese({x["nom"]: x for x in out}),
            "transitions": [{k: t.get(k) for k in ("source", "avant", "apres", "motifs")} for t in man.get("transitions_qualite") or []],
            "seuils": {**{k: seuils[k] for k in ("statut", "ecart_lignes", "montants_nuls_ou_negatifs", "doublons", "fraicheur")},
                       "aberrants_meur": round(float(seuils["aberrants"]["montant_eur"]) / 1e6)}}


def donnees(version: str | None = None, base: Path | None = None, journal_dir: Path | None = None) -> dict:
    """Agrégats JSON-sérialisables de la version (dernière par défaut)."""
    man = lecture.manifest(version, base)
    v = man["version"]
    jd = Path(journal_dir) if journal_dir is not None else RESULTS / "collecte" / "journal"
    jr = man.get("journal")
    if not jr and (jd / f"{v}.json").is_file():
        jr = json.loads((jd / f"{v}.json").read_text(encoding="utf-8"))
    jr = jr or {}
    d_man = date.fromisoformat(man["date"])
    annee_cours = d_man.year

    aides = lecture.load("aides", v, base)
    a = aides[aides["annee"].notna() & (aides["annee"] >= ANNEE_MIN)].copy()
    a["annee"] = a["annee"].astype(int)
    a["montant_eur"] = a["montant_eur"].astype(float).fillna(0.0)
    annees = sorted(int(x) for x in a["annee"].unique())
    if annee_cours not in annees:
        annees.append(annee_cours)
    srcs = [s for s in SOURCES_AIDES if s in set(a["source"].astype(str))]
    srcs += sorted(set(a["source"].astype(str)) - set(srcs))
    g = a.groupby([a["source"].astype(str), "annee"])["montant_eur"].agg(["size", "sum"])
    sources_aides = [{"nom": s, "annees": [
        {"annee": y, "n": int(g.loc[(s, y), "size"]) if (s, y) in g.index else 0,
         "montant_eur": float(g.loc[(s, y), "sum"]) if (s, y) in g.index else 0.0} for y in annees]} for s in srcs]

    tot = len(aides)
    st = aides["siren_statut"].astype("object").fillna("masque_non_verifie").value_counts()
    siren = [{"statut": k, "n": int(st.get(k, 0)), "part": (int(st.get(k, 0)) / tot) if tot else 0.0}
             for k in STATUTS_SIREN]

    ent = lecture.load("entreprises", v, base)
    ctx_brut = lecture.load("contexte", v, base)
    ctx = ctx_brut.sort_values(["indicateur_id", "annee"])
    contexte = [{"id": str(i), "unite": str(x["unite"].dropna().iloc[0]) if x["unite"].notna().any() else "",
                 "serie": [{"annee": int(r.annee), "valeur": float(r.valeur)} for r in x.itertuples()]}
                for i, x in ctx.groupby("indicateur_id")]
    bud = lecture.load("budget", v, base)
    aap, aap_prec = _aap(v, base)
    try:
        be = lecture.load("budget_etat", v, base)
    except FileNotFoundError:
        be = None
    actus = _actualites(v, jr, jd, aides, ctx_brut, bud, man, base, aap, aap_prec, be)
    cp = bud.assign(annee=bud["annee"].astype(int), cp_eur=bud["cp_eur"].astype(float)).groupby("annee")["cp_eur"].sum()

    return {
        "version": v,
        "genere": date.today().isoformat(),
        "manifeste": {
            "version": v, "date": man["date"], "statut": man["statut"], "alertes": [moteur.alerte_lisible(x) for x in man["alertes"]],
            "lignes": {k: int(n) for k, n in man["lignes"].items()},
            "sources": [{"nom": k, "statut": s.get("statut"), "lignes": int(s.get("lignes") or 0),
                         "duree_s": float(s["duree_s"]) if s.get("duree_s") is not None else None,
                         "reprise_de": s.get("reprise_de"),
                         "empreinte": (s.get("sha256_brut") or "")[:12] or None} for k, s in man["sources"].items()]},
        "aides": {"annees": annees, "annee_en_cours": annee_cours, "sources": sources_aides,
                  "total_n": int(len(a)), "total_publie_n": tot,
                  "total_montant_eur": float(aides["montant_eur"].astype(float).sum())},
        "siren": siren,
        "entreprises": {"total": int(len(ent)),
                        "par_section": [{"code": x["cle"], "n": x["n"]} for x in _comptes(ent["section_naf"], "n/d")],
                        "par_categorie": [{"categorie": x["cle"], "n": x["n"]}
                                          for x in _comptes(ent["categorie"], "n/d")]},
        "contexte": contexte,
        "budget": [{"annee": int(y), "cp_eur": float(c)} for y, c in cp.items()],
        "journal": {"nouvelles": int(jr.get("nouvelles", 0)), "montant_eur": float(jr.get("montant_eur", 0.0)),
                    "premiere_collecte": bool(jr.get("premiere_collecte", False))},
        "qualite": _qualite(man),
        "actualites": actus,
        "noms": dict(moteur.NOMS), "licences": dict(LICENCES),
        "prochaine": _lundi_suivant(d_man).isoformat(),
        "liens": liens(),                       # liens croisés (config/fr/tableau.yaml) ; un lien vide n'est pas affiché
    }


def ecrire(out: Path = Path("results/fr/collecte/tableau.html"), version: str | None = None,
           base: Path | None = None, journal_dir: Path | None = None) -> Path:
    gab = GABARIT.read_text(encoding="utf-8")
    if gab.count(MARQUEUR) != 1:
        raise ValueError(f"Le gabarit doit contenir exactement un marqueur {MARQUEUR}.")
    gab = assistant.injecter(gab)                    # widget d'assistance (CSS, JS, base de connaissances), en ligne
    d = donnees(version, base) if journal_dir is None else donnees(version, base, journal_dir)
    js = json.dumps(d, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(gab.replace(MARQUEUR, js), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.collecte.tableau", description="Tableau de bord de la collecte.")
    ap.add_argument("--out", default="results/fr/collecte/tableau.html")
    ap.add_argument("--version")
    a = ap.parse_args(argv)
    print(ecrire(Path(a.out), a.version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
