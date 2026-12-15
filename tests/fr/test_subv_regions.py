"""Subventions des Régions (`subv_regions`) : parse, colonnes interdites, fenêtre, ids, rattachement, éditions déduites.

Fixtures synthétiques : les noms de bénéficiaires sont fictifs et servent à prouver qu'ils ne sont jamais lus.
Aucun accès réseau : `fetch_json` est remplacé par un faux serveur tabular-api.
"""
from pathlib import Path

import pandas as pd
import pytest

from eustrat.http import SourceError
from frstrat import aap_deduites, dispositifs
from frstrat.collecte import masque
from frstrat.collecte.sources import subv_regions as sr
from frstrat.schema import AAP_COLUMNS, AIDES_COLUMNS, SchemaError, validate

FX = Path(__file__).parent / "fixtures"
URL, SHA = "https://exemple.test/fichier", "cd" * 32
NOR = {"id": "normandie", "code": "28", "nom": "Région Normandie", "dispositif": "dispositifaide"}
PDL = {"id": "pdl", "code": "52", "nom": "Région Pays de la Loire", "dispositif": "libelleaide"}
BFC = {"id": "bfc", "code": "27", "nom": "Région Bourgogne-Franche-Comté", "dispositif": "dispositifaide"}
INTERDITS = ("FICTIF", "FICTIVE")


def raw(nom):
    return (FX / nom).read_bytes()


def alltext(df):
    return " ".join(df.astype("string").fillna("").to_numpy().ravel())


def test_parse_normandie_regles_de_correspondance():
    df = sr.parse(raw("subv_regions_normandie.csv"), URL, SHA, NOR, 2021)
    assert df["source"].eq("subv_regions").all() and df["dispositif_source"].eq("Région Normandie").all()
    assert sorted(df["annee"].astype(int)) == [2021, 2021, 2022, 2023]       # 2019 hors fenêtre, ligne sans montant écartée
    assert df.attrs["hors_fenetre"] == 1 and df.attrs["dropped"] == 1
    l1 = df[df["objectif"] == "Conseil 2"].iloc[0]
    assert l1["dispositif_libelle"] == "Impulsion Conseil"                    # espaces normalisés
    assert l1["date_octroi"] == pd.Timestamp("2021-03-09") and l1["siren"] == "186100111" and l1["montant_type"] == "subvention"
    assert df[df["objectif"] == "Conseil 1"].iloc[0]["date_octroi"] == pd.Timestamp("2021-03-08")   # date avec fuseau (+00)
    nat = df[df["objectif"] == "Forfait externat"].iloc[0]
    assert nat["montant_type"] == "autre" and pd.isna(nat["siren"]) and pd.isna(nat["dispositif_libelle"])   # RNA -> NA
    assert nat["date_octroi"] == pd.Timestamp("2022-06-15")
    zero = df[df["objectif"] == "SIRET sans zéro"].iloc[0]
    assert zero["siren"] == "012345678" and zero["annee"] == 2023 and pd.isna(zero["date_octroi"])
    assert df["region_code"].isna().all() if "region_code" in df else True


def test_parse_pays_de_la_loire_colonnes_specifiques():
    df = sr.parse(raw("subv_regions_pdl.csv"), URL, SHA, PDL, 2021)
    assert sorted(df["montant_eur"]) == [5000.0, 8000.0, 12000.5]             # MANDAT_VALEUR, virgule décimale
    assert set(df["siren"]) == {"377756853", "348064312", "315769315"}
    assert df["dispositif_libelle"].notna().sum() == 2
    assert df.loc[df["date_octroi"].dt.year == 2023, "dispositif_libelle"].isna().all()


def test_colonnes_interdites_jamais_lues(monkeypatch):
    lus = []
    vrai = pd.read_csv

    def espion(*a, **k):
        if k.get("usecols") is not None:
            lus.append(list(k["usecols"]))
        return vrai(*a, **k)
    monkeypatch.setattr(pd, "read_csv", espion)
    for nom, jeu in (("subv_regions_normandie.csv", NOR), ("subv_regions_pdl.csv", PDL), ("subv_regions_bfc.csv", BFC)):
        df = sr.parse(raw(nom), URL, SHA, jeu, 2021)
        assert not any(m in alltext(df) for m in INTERDITS)
        assert not any("nom" in c.lower() and c != "dispositif_source" for c in df.columns)
    assert lus and all(sr.c.norm_col(x) not in sr.INTERDITES for u in lus for x in u)
    assert all("nombeneficiaire" not in sr.c.norm_col(x) for u in lus for x in u)


def test_choisir_colonnes_refuse_une_colonne_interdite(monkeypatch):
    en_tete = ["dateconvention", "montant", "idbeneficiaire", "nomBeneficiaire", "dossier_latitude", "point_geo",
               "TIERS ATTRIBUTAIRE - Nom"]
    choix = sr.choisir_colonnes(en_tete)
    assert set(choix.values()) == {"dateconvention", "montant", "idbeneficiaire"}
    monkeypatch.setitem(sr.CANDIDATS, "siret", ("nombeneficiaire",))
    with pytest.raises(SchemaError):
        sr.choisir_colonnes(en_tete)


def test_ressource_illisible():
    with pytest.raises(SchemaError):
        sr.parse(b"a;b\n1;2\n", URL, SHA, NOR, 2021)
    with pytest.raises(SchemaError):
        sr.parse(b"idbeneficiaire;montant\n1;2\n", URL, SHA, NOR, 2021)       # aucune date ni année


def test_assemble_ids_stables_dedoublonnage_et_schema():
    a = sr.parse(raw("subv_regions_normandie.csv"), URL, SHA, NOR, 2021)
    b = sr.parse(raw("subv_regions_normandie.csv"), URL + "2", SHA, NOR, 2021)    # même jeu republié
    c = sr.parse(raw("subv_regions_pdl.csv"), URL, SHA, PDL, 2021)
    out = sr.assemble([a, b, c])
    assert len(out) == len(a) + len(c) and out.attrs["doublons_entre_ressources"] == len(a)
    assert out["aide_id"].is_unique and out["aide_id"].str.startswith("subv_regions:").all()
    assert sr.assemble([a, b, c])["aide_id"].tolist() == out["aide_id"].tolist()
    assert list(out.columns) == list(AIDES_COLUMNS)
    assert out.attrs["hors_fenetre"] == 2
    validate(out, AIDES_COLUMNS, "aides")


# --- API tabular (faux serveur) ----------------------------------------------------------------------------------

class FauxServeur:
    def __init__(self, lignes, header, total=None, pages_de=2):
        self.lignes, self.header, self.total, self.pages_de, self.appels = lignes, header, total, pages_de, []

    def __call__(self, url, params=None, **kw):
        self.appels.append((url, params))
        if url.endswith("/profile/"):
            return {"profile": {"header": self.header, "total_lines": len(self.lignes)}}
        n = int(url.split("page=")[1]) if "page=" in url else 1
        morceau = self.lignes[(n - 1) * self.pages_de: n * self.pages_de]
        suite = f"https://tabular-api.data.gouv.fr/api/resources/r/data/?page={n + 1}" if n * self.pages_de < len(self.lignes) else None
        return {"data": morceau, "meta": {"total": self.total if self.total is not None else len(self.lignes)},
                "links": {"next": suite}}


CFG = {"url": "https://tabular-api.data.gouv.fr/api/resources/{rid}/", "page_size": 200, "annee_min": 2021, "pages_max": 10}
HEADER = ["annee", "nombeneficiaire", "idbeneficiaire", "dateconvention", "objet", "montant", "dispositifaide", "point_geo"]
LIGNES = [{"annee": 2022, "idbeneficiaire": 80869147100011, "dateconvention": "2022-03-01", "objet": f"o{i}", "montant": 100 + i,
           "dispositifaide": "Aide X"} for i in range(5)]


def test_tabular_colonnes_demandees_pagination_et_filtre(monkeypatch):
    srv = FauxServeur(LIGNES, HEADER)
    monkeypatch.setattr(sr, "fetch_json", srv)
    csv, choix = sr.lire_tabular("r", NOR, CFG)
    params = srv.appels[1][1]
    assert set(params["columns"].split(",")) == {"annee", "idbeneficiaire", "dateconvention", "objet", "montant", "dispositifaide"}
    assert "nombeneficiaire" not in params["columns"] and "point_geo" not in params["columns"]
    assert params["annee__greater"] == 2021 and params["page_size"] == 200
    assert len(srv.appels) == 1 + 3                                              # profil + 3 pages (2+2+1)
    df = sr.parse(csv, URL, SHA, NOR, 2021)
    assert len(df) == 5 and df["siren"].eq("808691471").all() and df["dispositif_libelle"].eq("Aide X").all()
    assert b"nombeneficiaire" not in csv


def test_tabular_filtre_serveur_desactive_et_filtre_par_date(monkeypatch):
    header = ["dateconvention", "idbeneficiaire", "montant"]
    srv = FauxServeur([{"dateconvention": "2022-01-01", "idbeneficiaire": 1, "montant": 3}], header)
    monkeypatch.setattr(sr, "fetch_json", srv)
    sr.lire_tabular("r", {"id": "x"}, CFG)
    assert srv.appels[1][1]["dateconvention__greater"] == "2021-01-01"
    srv2 = FauxServeur([{"dateconvention": "2022-01-01", "idbeneficiaire": 1, "montant": 3}], header)
    monkeypatch.setattr(sr, "fetch_json", srv2)
    sr.lire_tabular("r", {"id": "x", "filtre_serveur": False}, CFG)
    assert not any(k.endswith("__greater") for k in srv2.appels[1][1])


def test_tabular_incomplet_ou_plafond(monkeypatch):
    monkeypatch.setattr(sr, "fetch_json", FauxServeur(LIGNES, HEADER, total=9))
    with pytest.raises(SourceError, match="annoncées"):
        sr.lire_tabular("r", NOR, CFG)
    monkeypatch.setattr(sr, "fetch_json", FauxServeur(LIGNES, HEADER))
    with pytest.raises(SourceError, match="plafond"):
        sr.lire_tabular("r", NOR, {**CFG, "pages_max": 2})


def test_reprises_de_page_apres_coupure(monkeypatch):
    attentes, essais = [], {"n": 0}
    monkeypatch.setattr(sr.time, "sleep", attentes.append)

    def capricieux():
        essais["n"] += 1
        if essais["n"] < 3:
            raise SourceError("u -> échec réseau : connection reset")
        return "ok"
    assert sr._avec_reprises(capricieux) == "ok" and attentes == [15, 45]
    with pytest.raises(SourceError, match="HTTP 403"):
        sr._avec_reprises(lambda: (_ for _ in ()).throw(SourceError("u -> HTTP 403")))       # jamais de reprise sur un refus


class FauxRun:
    def __init__(self):
        self.inputs, self.counts, self.warnings = {}, {}, []

    def input(self, nom, **m): self.inputs[nom] = m
    def count(self, nom, v): self.counts[nom] = v
    def warn(self, m): self.warnings.append(m)


def test_collect_saute_une_ressource_en_echec(monkeypatch, tmp_path):
    cfg = {"collecte": {"sources": {"subv_regions": {**CFG, "jeux": [
        {**NOR, "ressources": [{"id": "aaaaaaaa-1"}]}, {**PDL, "ressources": [{"id": "bbbbbbbb-2"}]}]}}}}
    monkeypatch.setattr(sr, "settings", lambda: cfg)
    srv = FauxServeur(LIGNES, HEADER)

    def fetch(url, params=None, **kw):
        if "bbbbbbbb-2" in url:
            raise SourceError(url + " -> HTTP 404")
        return srv(url, params)
    monkeypatch.setattr(sr, "fetch_json", fetch)
    run = FauxRun()
    df = sr.collect(run, tmp_path)
    assert len(df) == 5 and run.counts["subv_regions.ressources_sautees"] == 1 and run.counts["subv_regions.ressources_lues"] == 1
    assert any("sautée" in w for w in run.warnings)
    assert (tmp_path / "subv_regions" / "normandie_aaaaaaaa.csv").exists()
    assert "nombeneficiaire" not in (tmp_path / "subv_regions" / "normandie_aaaaaaaa.csv").read_text()

    def tout_echoue(url, params=None, **kw):
        raise SourceError(url + " -> HTTP 404")
    monkeypatch.setattr(sr, "fetch_json", tout_echoue)
    with pytest.raises(SourceError, match="aucune ressource"):
        sr.collect(FauxRun(), tmp_path)


# --- rattachement aux dispositifs et éditions déduites -----------------------------------------------------------

def _aides_reg(n_a=25, n_b=3):
    rows = []
    for i in range(n_a):          # un dispositif régional fréquent, deux vagues d'octroi en 2022 puis une en 2023
        rows.append(("Région Normandie", "Impulsion Conseil", pd.Timestamp("2022-02-01") + pd.Timedelta(days=i % 5 if i < 15 else 150 + i % 5)))
    for i in range(n_b):          # libellé rare : reste dans autre:subv_regions
        rows.append(("Région Normandie", "Dispositif rare", pd.Timestamp("2022-03-01")))
    rows.append(("Région Bretagne", "Impulsion Conseil", pd.Timestamp("2022-03-01")))        # autre Région, un seul exemplaire
    rows.append(("Région Normandie", None, pd.Timestamp("2022-03-01")))
    d = pd.DataFrame(rows, columns=["dispositif_source", "dispositif_libelle", "date_octroi"])
    d["aide_id"] = [f"subv_regions:{i}" for i in range(len(d))]
    d["source"], d["annee"], d["montant_eur"] = "subv_regions", 2022, 1000.0
    d["source_sha256"] = "ab" * 32
    return d


def test_rattachement_dispositif_regional_et_catch_all():
    out = dispositifs.assign(_aides_reg(), [])
    ids = out["dispositif_id"]
    assert (ids == "reg28:impulsion-conseil").sum() == 25
    assert (ids == "autre:subv_regions").sum() == 3 + 1 + 1
    rare = out[out["dispositif_libelle"] == "Dispositif rare"]["dispositif_id"]
    assert rare.eq("autre:subv_regions").all()
    assert out[out["dispositif_libelle"].isna()]["dispositif_id"].eq("autre:subv_regions").all()
    assert out[out["dispositif_source"] == "Région Bretagne"]["dispositif_id"].eq("autre:subv_regions").all()   # sous le seuil
    refs = dispositifs.etendre([], out)
    assert [r["id"] for r in refs] == ["reg28:impulsion-conseil"]
    r = refs[0]
    assert r["nom"] == "Impulsion Conseil" and r["operateur"] == "Région Normandie" and r["region_code"] == "28"
    assert r["famille"] in dispositifs.FAMILLES


def test_assign_sans_colonne_libelle_ne_casse_pas_les_anciennes_versions():
    a = _aides_reg().drop(columns="dispositif_libelle")
    assert dispositifs.assign(a, [])["dispositif_id"].eq("autre:subv_regions").all()


def test_editions_deduites_regionales():
    a = dispositifs.assign(_aides_reg(), [])
    ded = aap_deduites.vagues(a, [])
    assert len(ded) and ded["dispositif_id"].eq("reg28:impulsion-conseil").all()
    assert ded["financeur"].eq("Région Normandie").all() and ded["region_code"].eq("28").all()
    assert ded["origine"].eq("deduite").all() and ded["source"].eq("deduite_subv_regions").all()
    assert sorted(ded["annee"]) == [2022, 2022] and ded["aap_id"].str.startswith("deduite:reg28:impulsion-conseil:2022:").all()
    assert not ded["dispositif_id"].str.startswith("autre:").any()
    validate(ded, AAP_COLUMNS, "aap")
    assert not any(m in alltext(ded) for m in INTERDITS)


def test_masquage_conserve_le_libelle_de_dispositif():
    a = sr.assemble([sr.parse(raw("subv_regions_normandie.csv"), URL, SHA, NOR, 2021)])
    ent = pd.DataFrame({"siren": pd.Series([], dtype="string"), "personne_physique": pd.Series([], dtype="boolean"),
                        "naf": pd.Series([], dtype="string"), "categorie": pd.Series([], dtype="string"),
                        "region_code": pd.Series([], dtype="string"), "nature_juridique": pd.Series([], dtype="string")})
    out, _ = masque.apply(a, ent)
    assert out["siren"].eq("masque").all() and out["objectif"].isna().all()
    assert out["dispositif_libelle"].notna().sum() == 3 and out["dispositif_source"].eq("Région Normandie").all()
    assert not any(m in alltext(out) for m in INTERDITS)


def test_collect_repli_tabular_quand_le_telechargement_direct_est_coupe(monkeypatch, tmp_path):
    cfg = {"collecte": {"sources": {"subv_regions": {**CFG, "jeux": [
        {**NOR, "ressources": [{"id": "aaaaaaaa-1", "acces": "direct", "url": "https://static.data.gouv.fr/x.csv"}]}]}}}}
    monkeypatch.setattr(sr, "settings", lambda: cfg)
    monkeypatch.setattr(sr, "fetch_json", FauxServeur(LIGNES, HEADER))

    def coupe(url, **kw):
        raise SourceError(url + " -> échec réseau : connection reset")
    monkeypatch.setattr(sr, "fetch", coupe)
    run = FauxRun()
    assert len(sr.collect(run, tmp_path)) == 5 and any("repli" in w for w in run.warnings)


# --- classeur Excel (Hauts-de-France, REHA) ----------------------------------------------------------------------

def _classeur_reha() -> bytes:
    import io
    import openpyxl
    from datetime import datetime
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ID", "TIERS ATTRIBUTAIRE - Nom", "SIRET", "NAF", "Code commune", "Nom commune", "Cout Previsionnel Travaux Ht (en €)",
               "Montant Accorde (en €)", "Date Validation Decision", "Ent Enseigne"])
    ws.append(["REHA1", "COMMERCANT FICTIF UN", 80869147100011.0, "47.11", "59350", "LILLE", 10000, 4000.5, datetime(2022, 5, 3), "ENSEIGNE FICTIVE UN"])
    ws.append(["REHA2", "COMMERCANT FICTIF DEUX", "18610011100019", "56.10", "59350", "LILLE", 9000, 3000, datetime(2019, 5, 3), "ENSEIGNE FICTIVE DEUX"])
    ws.append(["REHA3", "COMMERCANT FICTIF TROIS", None, "47.11", "59350", "LILLE", 9000, 2000, datetime(2024, 1, 9), "ENSEIGNE FICTIVE TROIS"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


REHA = {"id": "hdf_reha", "code": "32", "nom": "Région Hauts-de-France", "dispositif_fixe": "Aide REHA (artisans et commerçants)"}


def test_lire_xlsx_ne_garde_que_les_colonnes_utiles():
    csv = sr.lire_xlsx(_classeur_reha(), REHA)
    texte = csv.decode()
    assert texte.splitlines()[0] == "ID,SIRET,Montant Accorde (en €),Date Validation Decision"
    assert not any(m in texte for m in INTERDITS + ("ENSEIGNE", "COMMERCANT", "LILLE", "TIERS"))
    df = sr.parse(csv, URL, SHA, REHA, 2021)
    assert len(df) == 2 and df.attrs["hors_fenetre"] == 1                      # 2019 écarté et compté
    assert sorted(df["montant_eur"]) == [2000.0, 4000.5] and df["dispositif_libelle"].eq("Aide REHA (artisans et commerçants)").all()
    assert df["siren"].dropna().tolist() == ["808691471"] and df["date_octroi"].dropna().iloc[0] == pd.Timestamp("2022-05-03")


def test_lire_xlsx_illisible():
    with pytest.raises(SchemaError):
        sr.lire_xlsx(b"pas un classeur", REHA)


def test_collect_xlsx_conserve_un_brut_sans_nom(monkeypatch, tmp_path):
    cfg = {"collecte": {"sources": {"subv_regions": {**CFG, "jeux": [
        {**REHA, "ressources": [{"id": "dddddddd-9", "acces": "xlsx", "url": "https://sig.hautsdefrance.fr/x.xlsx"}]}]}}}}
    monkeypatch.setattr(sr, "settings", lambda: cfg)
    classeur, appels = _classeur_reha(), []

    class F:
        content, sha256 = classeur, "ef" * 32

    def faux_fetch(url, **kw):
        appels.append(url)
        return F
    monkeypatch.setattr(sr, "fetch", faux_fetch)
    df = sr.collect(FauxRun(), tmp_path)
    assert len(df) == 2 and appels == ["https://sig.hautsdefrance.fr/x.xlsx"]
    brut = (tmp_path / "subv_regions" / "hdf_reha_dddddddd.csv").read_text(encoding="utf-8")
    assert "COMMERCANT" not in brut and "ENSEIGNE" not in brut
    assert not list(tmp_path.rglob("*.xlsx"))
