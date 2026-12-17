"""Correspondance dispositif -> programme budgétaire et variations des crédits (Lot 2)."""
import math

import numpy as np
import pandas as pd
import yaml

from frstrat import budget_etat as be


def _l(jeu, perim, etape, an, prog, cp, ae=None, op=None, lib="Libellé"):
    return {"jeu": jeu, "perimetre": perim, "etape": etape, "annee": an, "programme_code": prog, "programme_libelle": lib,
            "cp": cp, "ae": cp if ae is None else ae, "operateur": op, "mission": "M", "action": "01", "action_libelle": "a",
            "source_url": "https://x", "licence": "Licence Ouverte 2.0", "publie_le": pd.Timestamp("2026-11-09")}


def donnees():
    r = []
    # credits_programme : LFI 2022, PLF 2023 ; budget vert : LFI 2025 + PLF 2026 ; opérateurs : LFI 2026 + PLF 2027
    r += [_l("lfi2022", "credits_programme", "lfi", 2022, "181", 100.0), _l("lfi2023", "credits_programme", "plf", 2023, "181", 110.0),
          _l("lfi2023", "credits_programme", "lfi", 2023, "181", 105.0)]
    r += [_l("bv2026", "budget_vert", "lfi", 2025, "380", 1000.0), _l("bv2026", "budget_vert", "plf", 2026, "380", 900.0)]
    r += [_l("operateurs2027", "subventions_operateurs", "lfi", 2026, "181", 50.0, op="ADEME"),
          _l("operateurs2027", "subventions_operateurs", "lfi", 2026, "181", 50.0, op="Autre"),
          _l("operateurs2027", "subventions_operateurs", "plf", 2027, "181", 120.0, op="ADEME"),
          _l("operateurs2027", "subventions_operateurs", "plf", 2027, "181", 60.0, op="Autre"),
          _l("operateurs2027", "subventions_operateurs", "lfi", 2026, "386", 0.0, op="ONF"),
          _l("operateurs2027", "subventions_operateurs", "plf", 2027, "386", 19.0, op="ONF")]
    d = pd.DataFrame(r)
    d["annee"] = d["annee"].astype("Int64")
    return d


def test_variations_par_programme_meme_perimetre():
    v = be.variations_programmes(donnees())
    a = v[(v.programme_code == "181") & (v.annee == 2023)].iloc[0]
    assert math.isclose(a.var_cp, 110 / 100 - 1) and a.perimetre == "credits_programme"
    b = v[(v.programme_code == "380") & (v.annee == 2026)].iloc[0]
    assert math.isclose(b.var_cp, -0.10) and b.perimetre == "budget_vert" and b.etape_cible == "plf"
    c = v[(v.programme_code == "181") & (v.annee == 2027)].iloc[0]
    assert math.isclose(c.var_cp, 180 / 100 - 1) and c.perimetre == "subventions_operateurs"
    assert c.cp_base == 100.0 and c.cp_cible == 180.0


def test_programme_nouveau_sans_variation():
    v = be.variations_programmes(donnees())
    n = v[(v.programme_code == "386") & (v.annee == 2027)].iloc[0]
    assert np.isnan(n.var_cp) and "nouveau" in n.remarque


def test_programme_sans_operateur_absent_en_2027():
    v = be.variations_programmes(donnees())
    assert v[(v.programme_code == "380") & (v.annee == 2027)].empty


def test_on_ne_melange_pas_les_perimetres():
    d = donnees()
    v = be.variations_programmes(d)
    # 2026 du programme 181 : aucune paire LFI 2025 / PLF 2026 dans un même périmètre
    assert v[(v.programme_code == "181") & (v.annee == 2026)].empty


def test_variation_dispositif_ponderee_et_nan():
    v = be.variations_programmes(donnees())
    corr = {"d1": {"programmes": ["181", "386"]}, "d2": {"programmes": ["380"]}, "d3": {"programmes": []}}
    t = be.variations_dispositifs(v, corr)
    x = t[(t.dispositif_id == "d1") & (t.annee == 2027)].iloc[0]
    assert math.isclose(x.var_cp, 0.8)            # 386 est nouveau : ignoré, 181 seul
    assert t[(t.dispositif_id == "d3")].empty
    y = t[(t.dispositif_id == "d2") & (t.annee == 2026)].iloc[0]
    assert math.isclose(y.var_cp, -0.10)


def test_resume_plf_2027_et_historique():
    v = be.variations_programmes(donnees())
    corr = {"d1": {"programmes": ["181"]}}
    r = be.resume(be.variations_dispositifs(v, corr), corr, annee=2027)
    assert math.isclose(r["d1"]["var_cp"], 0.8) and r["d1"]["perimetre"] == "subventions_operateurs"
    assert math.isclose(r["d1"]["historique"][2023], 0.10)


def test_charger_correspondances_fichier_reel():
    c = be.charger_correspondances()
    assert c, "fichier vide"
    for did, e in c.items():
        assert e["statut"] == "proposé" and e["justification"] and isinstance(e["programmes"], list)
    d = {x["id"]: x for x in yaml.safe_load(open("config/fr/dispositifs.yaml", encoding="utf-8"))}
    assert set(c) <= set(d)
    for did in c:                       # jamais de régional ni d'européen
        assert d[did]["operateur"] and not did.startswith(("fts_", "horizon_", "scdl_", "reg"))
    assert "cir" not in c and "cii" not in c
