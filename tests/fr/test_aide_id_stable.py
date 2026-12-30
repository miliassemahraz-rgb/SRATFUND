"""HF-112 : `aide_id` indépendant de l'ordre des lignes d'une source. Données simulées, aucun réseau."""
import hashlib
import io
import json
import random
from datetime import date

import pandas as pd
import pytest

from frstrat.collecte import nettoyage, reprise_aide_id
from frstrat.collecte.sources import _common as c
from frstrat.collecte.sources import fonds_ue_regions, idf_entreprises, scdl_subventions
from frstrat.schema import AIDES_COLUMNS, validate

CLE = ["ref"]


def _lignes():
    """Clé unique (u), clé répétée à contenus différents (e), vrais doublons (d), clé répétée mixte (m)."""
    ref = ["u1", "u2", "e", "e", "e", "d", "d", "m", "m", "m"]
    montant = [1.0, 2.0, 10.0, 11.0, 12.0, 20.0, 20.0, 30.0, 30.0, 31.0]
    return pd.DataFrame({"ref": ref, "montant_eur": montant, "annee": 2024, "source_url": "u", "source_sha256": "h"})


def _ids(d, url="u"):
    d = d.assign(source_url=url)
    return c.stable_ids("s", d[CLE], c.contenu(d))


def _couples(d, ids):
    return sorted(zip(d["ref"], d["montant_eur"], ids))


@pytest.mark.parametrize("graine", [1, 7, 2026])
def test_permutation_ne_change_aucun_identifiant(graine):
    d = _lignes()
    ordre = list(d.index)
    random.Random(graine).shuffle(ordre)
    p = d.loc[ordre].reset_index(drop=True)
    a, b = _couples(d, _ids(d)), _couples(p, _ids(p))
    assert a == b and len({x[2] for x in a}) == len(d)


def test_cle_unique_inchangee_et_vrais_doublons_suffixes():
    d = _lignes()
    neuf, vieux = _ids(d), reprise_aide_id.ancien("s", d[CLE])
    assert neuf[:2].tolist() == vieux[:2].tolist()                       # clé unique
    assert neuf[5:7].tolist() == vieux[5:7].tolist()                     # vrais doublons : h, h-2
    assert neuf[6] == neuf[5] + "-2"
    assert neuf[8] == neuf[7] + "-2" and neuf[9] != neuf[7]
    assert set(neuf[2:5]).isdisjoint(vieux[2:5]) and not neuf[2:5].str.contains(r"-\d+$").any()
    assert neuf.str.fullmatch(r"s:[0-9a-f]{14}(-\d+)?").all()


def test_metadonnees_de_collecte_sans_effet():
    d = _lignes()
    assert _ids(d, "u").tolist() == _ids(d, "autre").tolist()


def test_pas_de_suite_de_neuf_chiffres_dans_les_empreintes_de_departage():
    for i in range(20000):
        h = c._h_departage("cle", str(i))
        assert len(h) == 14 and not c._NEUF_CHIFFRES.search(h)


def test_contenu_identique_quel_que_soit_le_type():
    a = pd.DataFrame({"annee": pd.Series([2024.0], dtype="Float64"), "montant_eur": [10], "date_debut": ["2024-01-02"],
                      "objectif": ["  un   objet "]})
    b = validate(a.assign(aide_id="x", source="s", source_url="u", source_sha256="h", date_debut=pd.to_datetime(a["date_debut"])),
                 AIDES_COLUMNS, "aides")
    assert c.contenu(a.assign(date_debut=pd.to_datetime(a["date_debut"]))).tolist() == c.contenu(b).tolist()


def _csv_scdl(lignes):
    col = "nomAttribuant;idBeneficiaire;referenceDecision;dateConvention;montant;nature;objet;conditionsVersement"
    return "\n".join([col] + [f"R;{s};{r};2024-03-01;{m};{n};{o};unique" for s, r, m, n, o in lignes]).encode()


def test_scdl_ordre_inverse_entre_ressources():
    """Deux ressources qui publient les mêmes lignes dans des ordres différents, dont deux de même clé."""
    lignes = [("12345678200010", "A", 100, "aide en numéraire", "x"), ("12345678200010", "A", 100, "avance", "x"),
              ("12345678200010", "B", 5, "aide en numéraire", "y")]

    def lire(ordres):
        frames = [scdl_subventions.parse(_csv_scdl(o), f"u{i}", f"h{i}", "jeu") for i, o in enumerate(ordres)]
        d = scdl_subventions.assemble(frames)
        return sorted(zip(d["instrument"], d["montant_eur"], d["aide_id"]))
    a = lire([lignes, lignes])
    assert a == lire([lignes[::-1], lignes]) == lire([lignes, lignes[::-1]]) and len(a) == 3


def _csv_idf(lignes):
    col = "dossier_id_iris;benef_code_siret_etablissement;dossier_date_deliberation_attribution;dossier_montant_attribue_subvention;" \
          "dossier_type_de_decision;libelle_procedure;annee_d_attribution;benef_type_d_entreprise"
    return "\n".join([col] + [f"1;12345678200010;2024-03-01;100;A;proc;2024;{t}" for t in lignes]).encode()


def test_meme_cle_et_memes_champs_reste_une_copie_exacte_au_nettoyage():
    """Comportement de `nettoyage` inchangé : même clé brute et mêmes champs exacts, une seule ligne gardée, la même quel que soit l'ordre."""
    gardes = []
    for ordre in (["PME", "ETI"], ["ETI", "PME"]):
        d = idf_entreprises.parse(_csv_idf(ordre), "u", "h")
        assert not d["aide_id"].str.contains(r"-\d+$").any() and (d["drapeau_doublon"] == c.CLE_REPETEE).sum() == 1
        out, _, bilan = nettoyage.appliquer(d, "idf_entreprises", date(2026, 12, 30))
        assert bilan["doublons_retires"] == 1 and len(out) == 1 and not (out["drapeau_doublon"] == c.CLE_REPETEE).any()
        gardes.append(out["aide_id"].iloc[0])
    assert gardes[0] == gardes[1]


JEU = {"id": "j", "code": "11", "nom": "Région X", "montant": "explicite", "geo_mode": "liste",
       "colonnes": {"beneficiaire": "b", "debut": "d", "fin": "f", "fonds": "fo", "montant_ue": "m"}}


def _ue(noms_montants):
    raw = json.dumps([{"b": n, "d": "2024-01-01", "f": "2024-12-31", "fo": "FEDER", "m": m} for n, m in noms_montants]).encode()
    d = fonds_ue_regions.parse(raw, JEU, "u", "h")
    return fonds_ue_regions.assemble([d.drop(columns=["_nom", "_depts"])])


def test_fonds_ue_cle_effective_et_ordre_inverse():
    """Régression : sans référence ni année dans la liste, la clé était vide (toutes les lignes départagées par leur rang)."""
    lignes = [("A", 10), ("B", 20), ("C", 20), ("D", 30)]
    a, b = _ue(lignes), _ue(lignes[::-1])
    assert sorted(zip(a["montant_eur"], a["aide_id"])) == sorted(zip(b["montant_eur"], b["aide_id"]))
    vide = "fonds_ue_regions:" + hashlib.sha1(b"").hexdigest()[:14]
    assert not a["aide_id"].str.startswith(vide).any() and a["aide_id"].str.replace(r"-\d+$", "", regex=True).nunique() == 3
    # la reprise recalcule les mêmes identifiants à partir de la table seule, et ne change plus rien ensuite
    stocke = pd.read_parquet(io.BytesIO(a.to_parquet()))
    assert fonds_ue_regions.identifiants(stocke).tolist() == a["aide_id"].tolist()


def test_reprise_reecrit_identifiants_et_doublons_puis_ne_change_rien(tmp_path):
    (tmp_path / "aides").mkdir()
    pd.DataFrame({"aide_id": ["s:a", "s:b"], "doublons": ["s:c;s:d", None]}).to_parquet(tmp_path / "aides.parquet")
    table = {"s:a": "s:z", "s:d": "s:y"}
    assert reprise_aide_id.appliquer(tmp_path, table) == 1 and reprise_aide_id.appliquer(tmp_path, table) == 0
    out = pd.read_parquet(tmp_path / "aides.parquet")
    assert out["aide_id"].tolist() == ["s:z", "s:b"] and out["doublons"].iloc[0] == "s:c;s:y"
