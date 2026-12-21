"""ADEME programmes d'État (PIA, France 2030) : subvention et avance remboursable séparées (sans réseau)."""
from datetime import date

import pandas as pd

from frstrat.collecte import dedup, nettoyage
from frstrat.collecte.sources import ademe_programmes_etat as pe
from frstrat.schema import AIDES_COLUMNS

URL, SHA = "https://x.test/pe", "ab" * 32
S1, S2 = "383474814", "552100554"
CSV = ("Dossier code,PIA / France 2030 Reporting,AAP objet Reporting,Date contractualisation,Date engagement juridique,SIRET,SIREN,0 - Code NAF ,"
       "Tiers type détail,Montant Subvention Modalité,Montant Avance remboursable Modalité,Tiers région code,Dossier statut technique\n"
       f"A1,PIA,AMI Véhicules,2010-12-17,2011-05-05,{S1}00014,{S1},45.31.Z,Petite ou moyenne entreprise,487314.8,100000,11,Terminé\n"
       f",France 2030,AAP X,2023-03-01,2023-06-01,,{S2},70.10Z,Grande entreprise,,2500000,84,En cours\n"
       f"A3,France 2030,AAP X,,2023-06-01,,{S1},62.01Z,Collectivité,50000,,76,En cours\n"
       "A4,PIA,AAP Y,,,,,10.11Z,Association,100,,,En cours\n").encode("utf-8")


def test_subvention_et_avance_separees():
    d = pe.parse(CSV, URL, SHA)
    assert list(d.columns) == list(AIDES_COLUMNS) and d["source"].eq("ademe_programmes_etat").all() and d["aide_id"].is_unique
    s = d[d["montant_type"] == "subvention"].sort_values("montant_eur")
    a = d[d["montant_type"] == "avance"].sort_values("montant_eur")
    assert s["montant_eur"].tolist() == [50000.0, 487314.8] and a["montant_eur"].tolist() == [100000.0, 2500000.0]
    assert s["nature_montant"].eq("attribue").all() and a["nature_montant"].eq("avance_remboursable").all()
    assert (d["montant_eur"].sum() == 487314.8 + 100000 + 2500000 + 50000)      # jamais la somme « aide » des deux : chaque montant une fois
    x = d.set_index("montant_eur")
    assert x.at[487314.8, "annee"] == 2010 and x.at[487314.8, "naf"] == "45.31Z" and x.at[487314.8, "categorie"] == "PME"
    assert x.at[50000.0, "annee"] == 2023 and x.at[50000.0, "beneficiaire_type"] == "collectivite"        # date d'engagement à défaut
    assert x.at[2500000.0, "categorie"] == "GE" and x.at[2500000.0, "region_code"] == "84"
    assert d["annee"].notna().all() and len(d) == 4 and d.attrs["dropped"] == 1        # ligne A4 sans aucune date : écartée


def test_les_avances_sortent_des_series_et_le_doublon_avec_ademe_est_retire():
    d = pe.parse(CSV, URL, SHA)
    out, _, b = nettoyage.appliquer(d, "ademe_programmes_etat", date(2026, 12, 21))
    assert b["hors_series"]["lignes"] == 2 and b["hors_series"]["montant_eur"] == 2600000.0
    ademe = pd.DataFrame([{"aide_id": "ademe:1", "source": "ademe", "annee": 2010, "montant_eur": 487314.8, "siren": S1,
                           "source_url": URL, "source_sha256": SHA}])
    ademe = ademe.reindex(columns=list(AIDES_COLUMNS))
    fus = dedup.cross_source(pd.concat([ademe, out.drop(columns=[c for c in out.columns if c not in AIDES_COLUMNS])], ignore_index=True))
    assert (fus["source"] == "ademe_programmes_etat").sum() == len(out) - 1 and fus.set_index("aide_id").at["ademe:1", "doublons"]
