"""« Quoi de neuf cette semaine » : instantanés hebdomadaires de la stratégie et comparaison de deux semaines (HF-84)."""
import json
from datetime import date

import pandas as pd
import pytest

from frstrat import historique as hs

REGLES = {"seuil_mouvement_rang": 10, "top_k": 10, "jours_cloture": 30}


def _mcda(lignes):
    """lignes : (horizon, id, rang). Colonnes minimales de `mcda.parquet` pour les dispositifs."""
    return pd.DataFrame([{"type": "dispositif", "horizon": h, "option_id": i, "libelle": i.upper(), "rang": r}
                         for h, i, r in lignes])


def _rob(lignes):
    """lignes : (horizon, id, p_top_k, palier)."""
    return pd.DataFrame([{"type": "dispositif", "horizon": h, "option_id": i, "p_top_k": p, "palier": pal,
                          "label": "robuste" if p >= 0.7 else "non robuste"} for h, i, p, pal in lignes])


def _pert(statuts):
    return pd.DataFrame([{"dispositif_id": i, "statut": s} for i, s in statuts.items()])


def _opp(*items):
    return {"jour": "2026-12-21", "liste": [{"t": t, "f": f, "c": c} for t, f, c in items]}


def snap(version, mcda, rob, pert, opp, jour=date(2026, 12, 21)):
    return hs.instantane(version, mcda, rob, pert, opp, jour=jour)


def test_instantane_compact_et_sans_donnee_individuelle():
    s = snap("2026-S51", _mcda([(2027, "a", 1), (2027, "b", 2)]), _rob([(2027, "a", 0.6, "A"), (2027, "b", 0.1, "B")]),
             _pert({"a": "cible", "b": "inconnue", "c": "hors cible"}), _opp(("Appel X", "Région", "2027-01-15")))
    assert s["version"] == "2026-S51" and s["jour"] == "2026-12-21"
    assert s["dispositifs"]["2027"]["a"] == [1, 0.6, "A"] and s["dispositifs"]["2027"]["b"] == [2, 0.1, "B"]
    assert s["libelles"]["a"] == "A" and s["pertinence"] == {"a": "cible", "b": "inconnue", "c": "hors cible"}
    assert s["opportunites"][0]["t"] == "Appel X" and s["opportunites"][0]["c"] == "2027-01-15"
    json.dumps(s)                                                  # sérialisable tel quel


def test_ecriture_lecture_et_semaine_precedente(tmp_path):
    for v in ("2026-S49", "2026-S51", "2026-S50"):
        hs.ecrire(tmp_path, {"version": v, "dispositifs": {}})
    assert (tmp_path / "2026-S50.json").is_file()
    assert hs.lire(tmp_path, "2026-S51")["version"] == "2026-S51"
    assert hs.lire(tmp_path, "2026-S99") is None
    assert hs.precedent(tmp_path, "2026-S51")["version"] == "2026-S50"      # la plus récente antérieure
    assert hs.precedent(tmp_path, "2026-S49") is None
    assert hs.precedent(tmp_path / "absent", "2026-S51") is None


def test_precedent_ne_se_confond_pas_avec_l_annee():
    # 2025-S52 précède 2026-S01 ; l'ordre est celui des (année, semaine), pas celui des chaînes mal formées
    assert hs.cle_semaine("2025-S52") < hs.cle_semaine("2026-S01") < hs.cle_semaine("2026-S10")
    assert hs.cle_semaine("pas-une-semaine") is None


def test_comparaison_entrees_sorties_du_top_10():
    ids_av = [f"d{i}" for i in range(1, 13)]
    av = snap("2026-S50", _mcda([(2027, i, r) for r, i in enumerate(ids_av, 1)]), _rob([(2027, i, 0.5, "A") for i in ids_av]),
              _pert({i: "cible" for i in ids_av}), _opp())
    # d11 entre dans le top 10, d10 en sort
    ap = [i for i in ids_av if i != "d11"]
    ap.insert(9, "d11")
    ap = ap
    cu = snap("2026-S51", _mcda([(2027, i, r) for r, i in enumerate(ap, 1)]), _rob([(2027, i, 0.5, "A") for i in ap]),
              _pert({i: "cible" for i in ids_av}), _opp())
    c = hs.comparer(cu, av, REGLES)
    t = c["top10"]["2027"]
    assert [x["id"] for x in t["entrees"]] == ["d11"] and [x["id"] for x in t["sorties"]] == ["d10"]
    assert t["entrees"][0]["rang"] == 10 and t["entrees"][0]["rang_avant"] == 11
    assert c["version"] == "2026-S51" and c["precedente"] == "2026-S50"


def test_comparaison_changements_de_statut():
    base = _mcda([(2027, "a", 1)])
    av = snap("2026-S50", base, _rob([(2027, "a", 0.5, "A")]), _pert({"a": "inconnue", "b": "cible", "c": "hors cible"}), _opp())
    cu = snap("2026-S51", base, _rob([(2027, "a", 0.5, "A")]), _pert({"a": "cible", "b": "hors cible", "c": "hors cible", "d": "cible"}), _opp())
    ch = {x["id"]: (x["avant"], x["apres"]) for x in hs.comparer(cu, av, REGLES)["statuts"]}
    assert ch == {"a": ("inconnue", "cible"), "b": ("cible", "hors cible")}     # « d » est nouveau : pas un changement de statut


def test_comparaison_gros_mouvements_de_rang_seuil_configurable():
    av = snap("2026-S50", _mcda([(2027, "a", 5), (2027, "b", 20), (2027, "c", 30)]), _rob([(2027, i, .1, "B") for i in "abc"]),
              _pert({}), _opp())
    cu = snap("2026-S51", _mcda([(2027, "a", 8), (2027, "b", 6), (2027, "c", 45)]), _rob([(2027, i, .1, "B") for i in "abc"]),
              _pert({}), _opp())
    mv = {x["id"]: x["ecart"] for x in hs.comparer(cu, av, REGLES)["mouvements"]["2027"]}
    assert mv == {"b": 14, "c": -15}                                  # écart = rang avant − rang après ; a : 3 places, ignoré
    petit = hs.comparer(cu, av, {**REGLES, "seuil_mouvement_rang": 3})["mouvements"]["2027"]
    assert {x["id"] for x in petit} == {"a", "b", "c"}
    ordre = [x["id"] for x in hs.comparer(cu, av, REGLES)["mouvements"]["2027"]]
    assert ordre == ["c", "b"]                                         # plus gros mouvement d'abord


def test_comparaison_changements_de_palier():
    av = snap("2026-S50", _mcda([(2027, "a", 1), (2027, "b", 2)]), _rob([(2027, "a", .5, "B"), (2027, "b", .5, "A")]), _pert({}), _opp())
    cu = snap("2026-S51", _mcda([(2027, "a", 1), (2027, "b", 2)]), _rob([(2027, "a", .5, "A"), (2027, "b", .5, "A")]), _pert({}), _opp())
    ch = hs.comparer(cu, av, REGLES)["paliers"]["2027"]
    assert [(x["id"], x["avant"], x["apres"]) for x in ch] == [("a", "B", "A")]


def test_comparaison_opportunites_nouvelles_fermees_et_clotures_proches():
    mc, rb, pe = _mcda([(2027, "a", 1)]), _rob([(2027, "a", .5, "A")]), _pert({})
    av = snap("2026-S50", mc, rb, pe, _opp(("Appel vieux", "F1", "2026-12-31"), ("Appel stable", "F2", "2027-06-30")))
    cu = snap("2026-S51", mc, rb, pe, _opp(("Appel stable", "F2", "2027-06-30"), ("Appel neuf", "F3", "2027-02-01"),
                                           ("Appel urgent", "F4", "2027-01-05"), ("Sans date", "F5", None)))
    o = hs.comparer(cu, av, REGLES)["opportunites"]
    assert [x["t"] for x in o["nouvelles"]] == ["Appel neuf", "Appel urgent", "Sans date"] or \
        {x["t"] for x in o["nouvelles"]} == {"Appel neuf", "Appel urgent", "Sans date"}
    assert [x["t"] for x in o["fermees"]] == ["Appel vieux"]
    assert [x["t"] for x in o["clotures_proches"]] == ["Appel urgent"]          # 15 jours après le 21/12 ; 30 jours = seuil
    assert o["clotures_proches"][0]["jours"] == 15


def test_aucun_changement():
    s = snap("2026-S51", _mcda([(2027, "a", 1)]), _rob([(2027, "a", .5, "A")]), _pert({"a": "cible"}), _opp())
    c = hs.comparer(s, snap("2026-S50", _mcda([(2027, "a", 1)]), _rob([(2027, "a", .5, "A")]), _pert({"a": "cible"}), _opp()), REGLES)
    assert hs.nombre_changements(c) == 0


def test_reglages_proposes_a_valider():
    from frstrat import mcda
    r = mcda.charger_config()["suivi"]
    assert r["seuil_mouvement_rang"] == 10 and r["jours_cloture"] == 30 and "proposé" in r["statut"]


def test_l_instantane_est_archive_apres_la_publication(tmp_path):
    from frstrat import run_strategie as rs
    ctx = rs.Contexte(version="2026-S51", resultats=tmp_path)
    rs._archiver_instantane(ctx)                                       # rien à archiver : aucun fichier, aucune erreur
    assert not (tmp_path / "historique").exists()
    ctx.notes["instantane"] = {"version": "2026-S51", "dispositifs": {}}
    rs._archiver_instantane(ctx)
    assert json.loads((tmp_path / "historique" / "2026-S51.json").read_text(encoding="utf-8"))["version"] == "2026-S51"


def test_depassements_suivis_dans_l_instantane_et_la_comparaison():
    m = _mcda([(2027, "a", 1), (2027, "b", 2)])
    r = _rob([(2027, "a", 0.6, "A"), (2027, "b", 0.1, "B")])
    p = _pert({"a": "cible", "b": "cible"})
    av = hs.instantane("2026-S50", m, r, p, _opp(), jour=date(2026, 12, 14), depassements=["b", "c"])
    cu = hs.instantane("2026-S51", m, r, p, _opp(), jour=date(2026, 12, 21), depassements=["a", "b"])
    assert cu["depassements"] == ["a", "b"]
    c = hs.comparer(cu, av, REGLES)
    assert [x["id"] for x in c["depassements"]["nouveaux"]] == ["a"] and [x["id"] for x in c["depassements"]["disparus"]] == ["c"]
    assert hs.nombre_changements(c) == 2
    # un instantané qui ne suit pas encore le signal : pas de comparaison inventée
    ancien = hs.instantane("2026-S49", m, r, p, _opp(), jour=date(2026, 12, 7))
    assert "depassements" not in ancien and "depassements" not in hs.comparer(cu, ancien, REGLES)
