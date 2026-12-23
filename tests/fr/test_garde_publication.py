"""Contrôle avant publication sur la branche de données (dépôt public) : aucune donnée sur une personne physique."""
import json

import pandas as pd

from frstrat.collecte import garde_publication as g, masque
from frstrat.collecte.sources import sirene, sirene_stock

ENT = "383474814"   # société (5710)
IND = "552123457"   # entrepreneur individuel (1000)
INC = "111111118"   # statut inconnu


def _cache(d):
    d.mkdir(parents=True)
    for s, pp in ((ENT, False), (IND, True), (INC, None)):
        (d / f"{s}.json").write_text(json.dumps({"fetched": "2026-12-20", "row": {
            "siren": s, "naf": None, "section_naf": None, "tranche_effectif": None, "categorie": None, "region_code": None,
            "date_creation": None, "nature_juridique": None, "personne_physique": pp}}), encoding="utf-8")


def _stock(d):
    d.mkdir(parents=True)
    pd.DataFrame({"siren": [ENT, IND, "222222226"], "statut_diffusion": ["O", "O", "P"], "tranche_effectif": [None] * 3,
                  "categorie": [None] * 3, "etat_administratif": ["A"] * 3, "nature_juridique": ["5710", "1000", "5499"],
                  "naf": [None] * 3, "nomenclature": [None] * 3}).to_parquet(d / "extrait.parquet", index=False)
    (d / "meta.json").write_text("{}", encoding="utf-8")


def test_cache_publiable_ne_garde_que_les_non_personnes_physiques(tmp_path):
    _cache(tmp_path / "c")
    assert sirene.cache_to_parquet(tmp_path / "c", tmp_path / "tout.parquet") == 3
    assert sirene.cache_to_parquet(tmp_path / "c", tmp_path / "pub.parquet", publiable=True) == 1
    assert pd.read_parquet(tmp_path / "pub.parquet")["siren"].tolist() == [ENT]


def test_extrait_publiable_exclut_personnes_physiques_et_diffusion_partielle(tmp_path):
    _stock(tmp_path / "s")
    e = sirene_stock.extrait_publiable(pd.read_parquet(tmp_path / "s" / "extrait.parquet"))
    assert e["siren"].tolist() == [ENT]


def test_preparer_puis_controle_bloquant(tmp_path):
    _cache(tmp_path / "c")
    _stock(tmp_path / "s")
    stage = tmp_path / "stage"
    (stage / "collecte" / "v" / "aides").mkdir(parents=True)
    pd.DataFrame({"siren": [ENT, "masque"]}).to_parquet(stage / "collecte" / "v" / "aides" / "a.parquet", index=False)
    b = g.preparer(stage, tmp_path / "c", tmp_path / "s")
    assert b["non_publiables"] == {} and b["cache_publie"] == 1 and b["extrait_publie"] == 1
    assert g.main([str(stage), "--cache", str(tmp_path / "c"), "--stock", str(tmp_path / "s")]) == 0
    # un fichier par source non masqué bloque la publication
    pd.DataFrame({"siren": [ENT, IND]}).to_parquet(stage / "collecte" / "v" / "aides" / "b.parquet", index=False)
    assert g.main([str(stage), "--cache", str(tmp_path / "c"), "--stock", str(tmp_path / "s")]) == 1
    ent = g.entreprises_locales(tmp_path / "c", tmp_path / "s")
    assert masque.sirens_non_publiables(stage, ent) == {"collecte/v/aides/b.parquet": 1}


def test_fichier_trop_gros_bloque(tmp_path, monkeypatch):
    _cache(tmp_path / "c")
    _stock(tmp_path / "s")
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "gros.bin").write_bytes(b"x" * 2000)
    monkeypatch.setattr(g, "TAILLE_MAX", 1000)
    assert g.main([str(stage), "--cache", str(tmp_path / "c"), "--stock", str(tmp_path / "s")]) == 1
