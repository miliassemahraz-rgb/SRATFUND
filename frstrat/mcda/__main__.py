"""Démonstration réelle : `python -m frstrat.mcda --demo [--profil section_naf=C] [--version AAAA-Sss]`.

Calcule les poids AHP par défaut (avec le ratio de cohérence), les poids d'entropie sur une table d'accessibilité
réelle par dispositif, le top 10 PROMETHEE II avec les seuls critères disponibles aujourd'hui (C3 montant de la
dernière année complète, C4 accessibilité, C5 concentration, C7 ticket moyen) et la robustesse. Ne lance aucune collecte.
Les critères qui dépendent des prévisions (C1, C2, C6, C8) ne sont pas encore disponibles.
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from frstrat import dispositifs, mcda, targeting
from frstrat.collecte import lecture
from frstrat.mcda import ahp, entropie, promethee, robustesse, topsis

DISPONIBLES = ["C3", "C4", "C5", "C7"]
ANNEE_COMPLETE = 2025


def table_options(aides: pd.DataFrame, profil: dict, annees=range(2022, ANNEE_COMPLETE + 1)) -> pd.DataFrame:
    """Une ligne par dispositif (hors « autre:… ») : C3, C4, C5, C7 et le nombre de bénéficiaires."""
    a = dispositifs.assign(aides, dispositifs.load())
    a = a[~a["dispositif_id"].str.startswith("autre:")]
    acc = targeting.accessibilite(a, profil, annees=annees).set_index("dispositif_id")
    cible = a[a["annee"] == ANNEE_COMPLETE].groupby("dispositif_id")["montant_eur"].sum()
    ticket = a[a["annee"].isin(list(annees))].groupby("dispositif_id")["montant_eur"].mean()
    opt = pd.DataFrame({"C3": cible, "C4": acc["indice"], "C5": acc["concentration_top10"], "C7": ticket,
                        "n_beneficiaires": acc["n_beneficiaires"]})
    return opt[opt["C3"].gt(0) & opt["C4"].notna()]


def _profil(args: list[str] | None) -> dict:
    p = {"section_naf": "*", "categorie": "*", "region_code": "*"}
    for kv in args or []:
        k, _, v = kv.partition("=")
        if k not in p:
            raise SystemExit(f"Dimension inconnue « {k} » (attendu : {', '.join(p)}).")
        p[k] = v
    return p


def demo(version: str | None = None, profil: dict | None = None) -> pd.DataFrame:
    cfg = mcda.charger_config()
    ids = cfg["ahp"]["ordre"]
    r = ahp.poids(ahp.matrice_depuis_jugements(ids, cfg["ahp"]["jugements"]))
    print(f"Statut de la matrice : {cfg['statut']}")
    print(f"AHP par défaut ({len(ids)} critères) : λmax = {r.lambda_max:.4f}, IC = {r.ic:.4f}, RC = {r.rc:.4f} (< 0,10)")
    for c, w in zip(cfg["criteres"], r.poids):
        print(f"  {c['id']} {c['libelle']:<42} {w:6.1%}")

    aides = lecture.load_aides_series(version)
    profil = profil or {"section_naf": "*", "categorie": "*", "region_code": "*"}
    opt = table_options(aides, profil)
    print(f"\nProfil : {profil} ; {len(opt)} dispositifs avec ≥ {targeting.min_beneficiaires_defaut()} bénéficiaires "
          f"identifiés et un montant {ANNEE_COMPLETE}.")
    crit = {c["id"]: c for c in cfg["criteres"] if c["id"] in DISPONIBLES}
    X, sens, bas, haut = targeting.table_criteres(opt, crit)
    w_ent = entropie.poids(X.to_numpy(), sens)
    pos = [ids.index(c) for c in X.columns]
    w_ahp = r.poids[pos] / r.poids[pos].sum()
    print("\nPoids sur les critères disponibles (AHP renormalisé / entropie) :")
    for c, a, e in zip(X.columns, w_ahp, w_ent):
        print(f"  {c} {crit[c]['libelle']:<42} AHP {a:6.1%}   entropie {e:6.1%}")

    q, p = promethee.seuils_defaut(X.to_numpy())
    prom = promethee.classer(X.to_numpy(), w_ahp, sens, q, p)
    prom_e = promethee.classer(X.to_numpy(), w_ent, sens, q, p)
    top = topsis.classer(X.to_numpy(), w_ahp, sens)
    tau_pt = robustesse.kendall(prom["rang"], top["rang"])
    tau_ae = robustesse.kendall(prom["rang"], prom_e["rang"])
    rob = robustesse.monte_carlo(bas, haut, w_ahp, sens, n=cfg["robustesse"]["tirages"],
                                 concentration=cfg["robustesse"]["concentration"], top_k=cfg["robustesse"]["top_k"],
                                 graine=cfg["robustesse"]["graine"])
    res = mcda.en_table(prom, X.index, topsis_c=top["c"], rang_topsis=top["rang"])
    res = res.join(rob[["rang_median", "p_top_k", "label"]]).join(opt[["n_beneficiaires"]])
    res = res.sort_values("phi", ascending=False)
    print(f"\nKendall τ PROMETHEE/TOPSIS = {tau_pt:.3f} ; AHP/entropie (PROMETHEE avec chaque jeu de poids) = {tau_ae:.3f}")
    print(f"Robustesse : {rob.attrs['n']} tirages, Dirichlet(concentration {rob.attrs['concentration']} × poids AHP), "
          "pas d'intervalle sur les critères (aucune prévision) ; « robuste » si P(top 10) ≥ 0,7.")
    print("\nTop 10 PROMETHEE II :")
    aff = res.head(10).copy()
    aff["C3"], aff["C4"], aff["C5"] = X.loc[aff.index, "C3"], X.loc[aff.index, "C4"], X.loc[aff.index, "C5"]
    print(aff[["phi", "rang_topsis", "rang_median", "p_top_k", "label", "C3", "C4", "C5", "n_beneficiaires"]]
          .round({"phi": 3, "p_top_k": 2, "C3": 0, "C4": 2, "C5": 2}).to_string())
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m frstrat.mcda", description=__doc__.split("\n\n")[0])
    ap.add_argument("--demo", action="store_true", help="démonstration sur la collecte publiée (aucune collecte lancée)")
    ap.add_argument("--version", default=None, help="version de la collecte (dernière par défaut)")
    ap.add_argument("--profil", nargs="*", default=None, metavar="DIM=VAL",
                    help="profil : section_naf=C categorie=PME region_code=11 (tout par défaut)")
    args = ap.parse_args(argv)
    if not args.demo:
        ap.print_help()
        return 0
    demo(args.version, _profil(args.profil))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
