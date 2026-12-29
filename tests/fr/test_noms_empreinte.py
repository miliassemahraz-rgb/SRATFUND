"""Cache des échecs d'identification en empreintes à clé (HF-111) : faux client, aucun réseau."""
import json
import stat
from datetime import date, timedelta

import pandas as pd
import pytest

from eustrat import runlog
from eustrat.http import SourceError
from frstrat.collecte import echecs_noms as ech, garde_publication as g, identification as ident
from frstrat.collecte.sources import fonds_ue_regions as ue

TODAY = date(2026, 12, 29)
NOM = "Zyxoria Développement"
D35 = frozenset({"35"})


def resultat(siren="383474814", nom="ZYXORIA DEVELOPPEMENT", nj="5710", dep="35"):
    return {"siren": siren, "nom_raison_sociale": nom, "nom_complet": nom, "nature_juridique": nj, "siege": {"departement": dep}}


class Faux:
    def __init__(self, resultats=(), erreur=None):
        self.resultats, self.erreur, self.vus = list(resultats), erreur, []

    def __call__(self, nom):
        self.vus.append(nom)
        if self.erreur:
            raise SourceError(f"https://exemple.test/search -> {self.erreur}")
        return {"results": self.resultats}


def lancer(cache, faux, demandes=((NOM, D35),), today=TODAY):
    with runlog.run("test.identification") as r:
        out = ident.identifier(r, list(demandes), cache, today, fetch=faux, sleep=lambda s: None)
    return out, r.record


def entrees(cache):
    p = cache / ech.SOUS_DOSSIER / ech.FICHIER
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


@pytest.mark.parametrize("resultats, motif", [
    ([], ech.AUCUN), ([resultat(dep="29")], ech.AUCUN), ([resultat(nj=None)], ech.AUCUN),
    ([resultat(), resultat("552123457")], ech.AMBIGU), ([resultat(nj="1000")], ech.PHYSIQUE)])
def test_echec_garde_et_non_redemande(tmp_path, resultats, motif):
    out, _ = lancer(tmp_path, Faux(resultats))
    assert out == [None] and list(entrees(tmp_path).values()) == [[TODAY.isoformat(), motif]]
    faux = Faux(resultats)
    out, record = lancer(tmp_path, faux)
    assert out == [None] and faux.vus == [] and record["counts"]["identification_echecs_evites"] == 1


def test_echec_propre_aux_departements(tmp_path):
    lancer(tmp_path, Faux([resultat(dep="29")]))
    faux = Faux([resultat(dep="29")])
    out, _ = lancer(tmp_path, faux, [(NOM, D35), (NOM, frozenset({"29"}))])
    assert out == [None, "383474814"] and len(faux.vus) == 1


@pytest.mark.parametrize("erreur", ["HTTP 429", "HTTP 503", "HTTP 403", "HTTP 400", "échec réseau : coupure"])
def test_erreur_non_gardee(tmp_path, erreur):
    out, record = lancer(tmp_path, Faux(erreur=erreur))
    assert out == [None] and entrees(tmp_path) == {}
    faux = Faux([resultat()])
    assert lancer(tmp_path, faux)[0] == ["383474814"] and len(faux.vus) == 1


def test_expiration_a_90_jours(tmp_path):
    lancer(tmp_path, Faux())
    faux = Faux()
    lancer(tmp_path, faux, today=TODAY + timedelta(days=90))
    assert faux.vus == [] and list(entrees(tmp_path).values())[0][0] == TODAY.isoformat()      # non rafraîchie
    lancer(tmp_path, faux, today=TODAY + timedelta(days=91))
    assert len(faux.vus) == 1 and list(entrees(tmp_path).values())[0][0] == (TODAY + timedelta(days=91)).isoformat()


def test_aucun_nom_en_clair(tmp_path):
    lancer(tmp_path, Faux([resultat(nj="1000")]))
    lancer(tmp_path, Faux(), [("Quorvane Services", D35)])
    fichiers = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(fichiers) == 2
    for p in fichiers:
        texte = p.read_bytes().lower()
        assert b"zyxoria" not in texte and b"quorvane" not in texte


def test_cle_droits_et_recreation(tmp_path):
    lancer(tmp_path, Faux())
    cle = tmp_path / ech.FICHIER_CLE
    assert stat.S_IMODE(cle.stat().st_mode) == 0o600 and len(cle.read_bytes()) == ech.TAILLE_CLE
    avant, anciennes = cle.read_bytes(), set(entrees(tmp_path))
    cle.unlink()
    faux = Faux()
    _, record = lancer(tmp_path, faux)
    assert len(faux.vus) == 1 and cle.read_bytes() != avant and stat.S_IMODE(cle.stat().st_mode) == 0o600
    assert len(entrees(tmp_path)) == 1 and not anciennes & set(entrees(tmp_path))
    texte = json.dumps(record, ensure_ascii=False, default=str)
    assert cle.read_bytes().hex() not in texte


def test_deux_cles_deux_empreintes(tmp_path):
    a, b = ech.CacheEchecs(tmp_path / "a", TODAY, 90), ech.CacheEchecs(tmp_path / "b", TODAY, 90)
    assert a.empreinte("zyxoria", D35) != b.empreinte("zyxoria", D35)
    assert a.empreinte("zyxoria", D35) == ech.CacheEchecs(tmp_path / "a", TODAY, 90).empreinte("zyxoria", D35)


def test_sortie_identique_avec_et_sans_cache(tmp_path):
    noms = [NOM, "Quorvane", "Belmira", NOM]
    lignes = pd.DataFrame({"_nom": noms, "_depts": [D35, D35, D35, frozenset({"29"})], "siren": None, "beneficiaire_type": pd.NA})

    def fetch(nom):
        return {"results": [resultat(dep="29"), resultat("552123457", "BELMIRA")]}

    def passe():
        with runlog.run("test.identification") as r:
            d = ue.identifier_beneficiaires(r, lignes, tmp_path, TODAY, 100, fetch_fn=fetch)
        return d, r.record["counts"]["identification_requetes"]

    (a, n1), (b, n2) = passe(), passe()
    pd.testing.assert_frame_equal(a, b)
    assert n1 == 3 and n2 == 0 and a["siren"].notna().sum() == 2


def test_garde_publication_refuse_le_cache(tmp_path):
    cache = tmp_path / "noms_ue"
    lancer(cache, Faux())
    lancer(cache, Faux([resultat()]), [(NOM, D35), ("Belmira", D35)], today=TODAY + timedelta(days=91))
    lancer(cache, Faux([resultat()]), [(NOM, D35)], today=TODAY + timedelta(days=200))
    fichiers = [p for p in cache.rglob("*") if p.is_file()]
    assert len(fichiers) == 3                                                 # clé, empreintes, correspondance
    for i, p in enumerate(fichiers):                                          # chacun copié seul, hors de son dossier
        stage = tmp_path / f"stage{i}"
        stage.mkdir()
        (stage / p.name).write_bytes(p.read_bytes())
        assert g.main([str(stage), "--cache", str(tmp_path / "sirene"), "--stock", str(tmp_path / "stock")]) == 1, p.name
