"""HF-108 : masquage de « civilité + nom » dans les textes libres publiés. Tous les noms sont inventés."""
import pandas as pd
import pytest

from frstrat.collecte import masque, masquer_versions

N = masque.NOM_MASQUE


@pytest.mark.parametrize("texte, attendu", [
    ("Lycée dirigé par Monsieur Zorg Blimbec, proviseur", f"Lycée dirigé par {N}, proviseur"),
    ("DOTATION M. TRUCMUCHE SAINT ZÉPHYRIN", f"DOTATION {N}"),
    ("Cotisation 2016 mme Zibeline", f"Cotisation 2016 {N}"),
    ("Aide à M. de Vaublimont et à Mme Le Zorglec", f"Aide à {N} et à {N}"),
    ("rue du Docteur d'Arbrelune", f"rue du {N}"),
    ("Bourse Pr. J.-P. Quenouillard (2024)", f"Bourse {N} (2024)"),
    ("MADAME ZÉLIE VAN DER QUOI", f"{N}"),
    ("M.Glopin, atelier", f"{N}, atelier"),
    ("M. et Mme BRIMBORION", f"M. et {N}"),
    ("Me Barnabé Zinzolin", N),
    ("Madame la Présidente Zoé PLUMETIS", f"Madame la Présidente {N}"),
])
def test_civilite_nom_masque(texte, attendu):
    assert masque.masquer_noms(texte) == attendu


@pytest.mark.parametrize("texte", [
    "Convention signée avec M. le Maire", "Courrier à Madame la Présidente", "Accord de Monsieur le Préfet de région",
    "M. LE DIRECTEUR GÉNÉRAL", "Assistance à maître d'ouvrage", "ASSISTANCE A MAITRE D OUVRAGE", "MAITRE NAGEUR",
    "Rénovation de la toiture du gymnase", "Bassin de 50 m Port Zinzin", "Réseau de 150 MM POUR la défense incendie",
    "Déploiement de la ZFE-m du Grand Zinzin", "Atelier M.A.O.", "4ème Trimestre", "",
])
def test_texte_inchange(texte):
    assert masque.masquer_noms(texte) == texte


def test_idempotence_et_valeurs_absentes():
    t = "M. Zorg Blimbec Mme Zibeline, Monsieur le Maire Dr Quenouillard"
    une = masque.masquer_noms(t)
    assert masque.masquer_noms(une) == une and "Blimbec" not in une and "Zibeline" not in une and "Quenouillard" not in une
    assert masque.masquer_noms(None) is None and masque.masquer_noms(pd.NA) is pd.NA


def test_apply_masque_aussi_les_lignes_verifiees():
    aides = pd.DataFrame({"siren": ["111111118"], "beneficiaire_type": pd.array(["entreprise"], dtype="string"),
                          "objectif": pd.array(["Projet porté par M. Zorg Blimbec"], dtype="string"),
                          "dispositif_source": ["Programme"]})
    ent = pd.DataFrame([{"siren": "111111118", "naf": None, "categorie": None, "region_code": None,
                         "nature_juridique": "5710", "personne_physique": False}])
    out, _ = masque.apply(aides, ent)
    assert out.loc[0, "siren_statut"] == "verifie" and out.loc[0, "objectif"] == f"Projet porté par {N}"
    assert str(out["objectif"].dtype) == "string"


def test_masquer_versions(tmp_path):
    a, b = tmp_path / "aides.parquet", tmp_path / "autre.parquet"
    pd.DataFrame({"objectif": ["Stage de M. Zorg Blimbec", None], "montant_eur": [1.0, 2.0]}).to_parquet(a, index=False)
    pd.DataFrame({"titre": ["Appel sans civilité"]}).to_parquet(b, index=False)
    avant = b.read_bytes()
    assert masquer_versions.traiter(tmp_path) == {("aides.parquet", "objectif"): (1, 1)}
    assert pd.read_parquet(a)["objectif"].tolist()[0] == f"Stage de {N}" and pd.read_parquet(a)["montant_eur"].tolist() == [1.0, 2.0]
    assert b.read_bytes() == avant and masquer_versions.restants(tmp_path) == 0
    octets = a.read_bytes()
    assert masquer_versions.traiter(tmp_path) == {} and a.read_bytes() == octets
