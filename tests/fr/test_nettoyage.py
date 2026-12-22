"""Nettoyage des aides avant insertion (HF-94) : un jeu synthétique par règle, sans réseau."""
from datetime import date

import numpy as np
import pandas as pd
import pytest

from frstrat.collecte import nettoyage as n
from frstrat.schema import AIDES_COLUMNS, SchemaError, validate

TODAY = date(2026, 12, 21)


def aide(i, siren="383474814", annee=2025, montant=1000.0, **kw):
    r = dict(aide_id=f"s:{i}", source="s", annee=annee, montant_eur=montant, siren=siren, dispositif_source="D1",
             objectif="obj A", source_url="https://x.test", source_sha256="ab" * 32)
    r.update(kw)
    return r


def frame(*rows):
    return pd.DataFrame(list(rows))


# --- 1. identifiants ---------------------------------------------------------------------------------------------

def test_luhn_et_zeros_de_tete():
    assert n.luhn_ok("383474814") and not n.luhn_ok("383474815")
    assert n.siren_depuis("383474814") == ("383474814", None)


def test_siren_zero_de_tete_restaure():
    s = next(f"{k:09d}" for k in range(10_000_000, 100_000_000) if n.luhn_ok(f"{k:09d}"))
    assert n.siren_depuis(int(s)) == (s, None)
    assert n.siren_depuis(s + ".0") == (s, None)
    # SIRET de 14 chiffres, ou de 13 chiffres si le zéro de tête a été perdu
    siret = s + "00012"
    assert n.siren_depuis(siret) == (s, None)
    assert n.siren_depuis(int(siret)) == (s, None)


@pytest.mark.parametrize("v", ["NR", "CHORUS", "", "  ", None, np.nan, "inconnu", "12AB", "123456789", "38347481\n4x"])
def test_identifiant_non_valide_devient_na(v):
    assert n.siren_depuis(v)[0] is None


def test_appliquer_identifiants():
    d = frame(aide(1), aide(2, siren="NR"), aide(3, siren="CHORUS"), aide(4, siren="123456789"), aide(5, siren="383 474 814", objectif="autre"))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert out["siren"].tolist()[0] == "383474814" and out["siren"].isna().sum() == 3 and out["siren"].iloc[4] == "383474814"
    assert b["identifiants_invalides"] == 3 and b["corrigees"] >= 4 and len(q) == 0


# --- 2. dates et années ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("v,att", [("2024-03-05", "2024-03-05"), ("2024/03/05", "2024-03-05"), ("05/03/2024", "2024-03-05"),
                                   ("2024-03", "2024-03-01"), ("2024", "2024-01-01"), ("2024-03-05T10:00:00", "2024-03-05")])
def test_dates_multiples_formats(v, att):
    assert n.parse_date_texte(v) == pd.Timestamp(att)


def test_dates_invalides():
    assert pd.isna(n.parse_date_texte("n/a")) and pd.isna(n.parse_date_texte("31/02/2024")) and pd.isna(n.parse_date_texte(None))


def test_annee_deduite_et_hors_plage():
    d = frame(aide(1, annee=None, date_octroi=pd.Timestamp("2023-05-01")), aide(2, annee=2027), aide(3, annee=2009), aide(4, annee=2026))
    d["annee"] = d["annee"].astype("Int64")
    out, q, b = n.appliquer(d, "s", TODAY)
    assert sorted(out["annee"].tolist()) == [2023, 2026]
    assert sorted(q["aide_id"]) == ["s:2", "s:3"] and set(q["motif"]) == {"année hors plage"}
    assert b["quarantaine_par_motif"] == {"année hors plage": 2}


# --- 3. montants -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("v,att", [("1 234,56 €", 1234.56), ("12 k€", 12000.0), ("1,5 M€", 1_500_000.0), ("2 Md€", 2e9),
                                   ("1.234.567,89", 1234567.89), ("1\u00a0000", 1000.0), (5, 5.0), ("-300", -300.0)])
def test_montants_unites_et_texte(v, att):
    assert n.parse_montant_texte(v) == pytest.approx(att)


def test_montant_illisible():
    assert np.isnan(n.parse_montant_texte("abc")) and np.isnan(n.parse_montant_texte(None))


def test_montant_nul_en_quarantaine():
    out, q, b = n.appliquer(frame(aide(1), aide(2, montant=0.0)), "s", TODAY)
    assert len(out) == 1 and q["aide_id"].tolist() == ["s:2"] and q["motif"].tolist() == ["montant nul"]
    assert b["montant_avant_eur"] == 1000.0 and b["montant_apres_eur"] == 1000.0


def test_negatif_nette_contre_octroi():
    d = frame(aide(1, montant=1000.0), aide(2, montant=-400.0, annee=2025), aide(3, siren="552100554", montant=50.0))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert sorted(out["aide_id"]) == ["s:1", "s:3"]
    assert out.set_index("aide_id").at["s:1", "montant_eur"] == 600.0
    assert "net_apres_annulation" in out.set_index("aide_id").at["s:1", "drapeau_montant"]
    assert b["nettees"] == 1 and b["corrigees"] == 1 and len(q) == 0
    assert b["montant_avant_eur"] == 650.0 and b["montant_apres_eur"] == 650.0


def test_negatif_egal_a_l_octroi_annule_les_deux():
    d = frame(aide(1, montant=1000.0), aide(2, montant=-1000.0))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 0 and q["aide_id"].tolist() == ["s:1"] and q["motif"].tolist() == ["net nul après annulation"]
    assert b["nettees"] == 1 and b["quarantaine"] == 1 and q["montant_eur"].tolist() == [1000.0]


def test_negatif_sur_plusieurs_octrois_et_reste():
    d = frame(aide(1, montant=300.0), aide(2, montant=200.0, annee=2024), aide(3, montant=-700.0, annee=2025))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 1 and out.iloc[0]["montant_eur"] == -200.0 and "ajustement_negatif" in out.iloc[0]["drapeau_montant"]
    assert b["ajustements_negatifs"] == 1 and sorted(q["aide_id"]) == ["s:1", "s:2"]


def test_negatif_sans_correspondance_ou_autre_objet_est_garde_signale():
    d = frame(aide(1, montant=1000.0, objectif="obj A"), aide(2, montant=-400.0, objectif="obj B"),
              aide(3, siren=None, montant=-50.0), aide(4, montant=-10.0, dispositif_source="D2"))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 4 and b["ajustements_negatifs"] == 3 and b["nettees"] == 0
    assert out["drapeau_montant"].fillna("").str.contains("ajustement_negatif").sum() == 3
    validate(out, AIDES_COLUMNS, "aides")                      # le schéma admet l'ajustement signalé


def test_schema_refuse_negatif_non_signale():
    d = frame(aide(1, montant=-5.0))
    with pytest.raises(SchemaError):
        validate(d, AIDES_COLUMNS, "aides")


def test_montants_extremes_et_ronds_signales_pas_supprimes():
    d = frame(aide(1, montant=150e6), aide(2, montant=3e6), aide(3, montant=3_000_001.0), aide(4, montant=1234.0))
    out, q, b = n.appliquer(d, "s", TODAY)
    f = out.set_index("aide_id")["drapeau_montant"]
    assert "extreme" in f["s:1"] and "rond_million" in f["s:1"] and f["s:2"] == "rond_million"
    assert pd.isna(f["s:3"]) and pd.isna(f["s:4"]) and len(out) == 4
    assert b["drapeaux"] == {"extreme": 1, "rond_million": 2}


def test_seuil_extreme_par_source():
    cfg = n.charger()
    cfg = {**cfg, "montants": {**cfg["montants"], "extreme_eur": {"s": 1000.0}}}
    out, _, _ = n.appliquer(frame(aide(1, montant=5000.0)), "s", TODAY, cfg)
    assert out["drapeau_montant"].iloc[0] == "extreme"


def test_unite_suspecte_signalee():
    d = frame(*[aide(i, siren=None, montant=12.0, objectif=f"o{i}") for i in range(60)])
    _, _, b = n.appliquer(d, "s", TODAY)
    assert b["unite_suspecte"] == 12.0


# --- 4. nature du montant et seuil -------------------------------------------------------------------------------

def test_nature_par_source_et_par_ligne():
    d = frame(aide(1), aide(2, instrument="Prêt/Avances récupérables"), aide(3, montant_type="esb"), aide(4, montant_type="avance"))
    for src, att in (("ademe", ["attribue", "avance_remboursable", "equivalent_subvention", "avance_remboursable"]),
                     ("cordis_fr", ["contribution_ue", "avance_remboursable", "equivalent_subvention", "avance_remboursable"]),
                     ("occitanie_subventions", ["vote", "avance_remboursable", "equivalent_subvention", "avance_remboursable"]),
                     ("inconnue", ["inconnu", "avance_remboursable", "equivalent_subvention", "avance_remboursable"])):
        out, _, _ = n.appliquer(d, src, TODAY)
        assert out["nature_montant"].tolist() == att


def test_nature_deja_fixee_par_le_collecteur_l_emporte():
    d = frame(aide(1, nature_montant="cout_total"), aide(2, objectif="B"))
    out, _, b = n.appliquer(d, "ademe_programmes_etat", TODAY)
    assert out["nature_montant"].tolist() == ["cout_total", "attribue"]
    assert b["hors_series"] == {"lignes": 1, "montant_eur": 1000.0}


def test_seuil_de_publication():
    out, _, _ = n.appliquer(frame(aide(1)), "occitanie_subventions", TODAY)
    assert out["seuil_publication_eur"].iloc[0] == 23000.0
    out, _, _ = n.appliquer(frame(aide(1)), "ademe", TODAY)
    assert out["seuil_publication_eur"].isna().all()


# --- 5. doublons de la même source -------------------------------------------------------------------------------

def test_doublon_exact_supprime():
    d = frame(aide(1), aide("1-2"), aide(3, objectif="obj B"))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert sorted(out["aide_id"]) == ["s:1", "s:3"] and b["doublons_retires"] == 1 and len(q) == 0
    assert b["montant_avant_eur"] - b["montant_apres_eur"] == b["doublons_retires_eur"] == 1000.0


def test_references_differentes_ne_sont_pas_des_copies():
    d = frame(aide("a"), aide("b"))               # mêmes champs descriptifs, clés brutes différentes (autre référence de décision)
    out, _, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 2 and b["doublons_retires"] == 0 and b["doublons_probables"] == 2


def test_meme_cle_sans_objet_est_signale_et_garde():
    d = frame(aide(1, objectif=None), aide(2, objectif=None), aide(3, objectif="x", date_octroi=pd.Timestamp("2025-01-01")),
              aide(4, objectif="y", date_octroi=pd.Timestamp("2025-02-01")))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 4 and b["doublons_retires"] == 0 and b["doublons_probables"] == 4
    assert out["drapeau_doublon"].eq("doublon_probable").all()


def test_republication_dans_une_autre_ressource_retiree():
    # même ligne publiée dans deux ressources du même jeu (HF-100) : une seule est gardée
    d = frame(aide("a", source_url="https://x.test/r1"), aide("b", source_url="https://x.test/r2"),
              aide("c", source_url="https://x.test/r2", objectif="obj B"))
    out, q, b = n.appliquer(d, "s", TODAY)
    assert sorted(out["aide_id"]) == ["s:a", "s:c"] and b["republications_retirees"] == 1
    assert b["republications_retirees_eur"] == 1000.0 and len(q) == 0


def test_republication_exige_siren_verifie_et_objet():
    d = frame(aide("a", siren="masque", source_url="https://x.test/r1"), aide("b", siren="masque", source_url="https://x.test/r2"),
              aide("c", objectif=None, source_url="https://x.test/r1"), aide("d", objectif=None, source_url="https://x.test/r2"))
    out, _, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 4 and b["republications_retirees"] == 0


def test_sans_siren_jamais_supprime():
    d = frame(aide(1, siren=None), aide(2, siren=None))
    out, _, b = n.appliquer(d, "s", TODAY)
    assert len(out) == 2 and b["doublons_retires"] == 0


def test_releves_cumulatifs_dernier_gagne():
    d = frame(aide(1, releve="2025-04"), aide(2, releve="2026-01"), aide(3, releve="2025-04", objectif="seul ancien"))
    out = n.garder_releve_recent(d, "releve")
    assert sorted(out["aide_id"]) == ["s:2", "s:3"]


# --- 6. bilan et schéma ------------------------------------------------------------------------------------------

def test_bilan_complet_et_sortie_valide():
    d = frame(aide(1), aide(2, montant=0.0), aide(3, annee=2030), aide(4, siren="NR", montant=2e6), aide(5, montant=-100.0))
    out, q, b = n.appliquer(d, "s", TODAY)
    for k in ("lignes_lues", "corrigees", "nettees", "quarantaine", "doublons_retires", "montant_avant_eur", "montant_apres_eur"):
        assert k in b
    assert b["lignes_lues"] == 5 and b["quarantaine"] == 2 and b["nettees"] == 1 and b["lignes_apres"] == 2
    assert b["montant_avant_eur"] == pytest.approx(1000 + 0 + 1000 + 2e6 - 100) and b["montant_apres_eur"] == pytest.approx(900 + 2e6)
    v = validate(out, AIDES_COLUMNS, "aides")
    assert {"nature_montant", "seuil_publication_eur", "drapeau_montant", "drapeau_doublon"} <= set(v.columns)
    assert not {"nom", "siren"} & set(q.columns)


def test_series_sans_avance_ni_cout_total(tmp_path):
    from frstrat.collecte import lecture
    d = frame(aide(1, nature_montant="attribue"), aide(2, nature_montant="avance_remboursable", objectif="B"),
              aide(3, nature_montant="cout_total", objectif="C"), aide(4, nature_montant="contribution_ue", objectif="D"))
    v = tmp_path / "2026-S51"
    v.mkdir()
    validate(d, AIDES_COLUMNS, "aides").to_parquet(v / "aides.parquet", index=False)
    (tmp_path / "LATEST").write_text("2026-S51")
    assert len(lecture.load("aides", base=tmp_path)) == 4
    assert sorted(lecture.load_aides_series(base=tmp_path)["aide_id"]) == ["s:1", "s:4"]
