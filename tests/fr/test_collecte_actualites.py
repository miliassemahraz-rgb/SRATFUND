"""Moteur d'actualités : chaque règle sur de petits tableaux synthétiques (sans réseau)."""
import json
import re

import pandas as pd

from frstrat.collecte import actualites as A

MAN = {"version": "2026-S51", "date": "2026-12-14", "statut": "complete", "alertes": [], "sources": {}}


def lignes(source, dispositif, annee, n, montant=1000.0, statut="verifie", naf="7010Z", region="11", **kw):
    return [{"aide_id": f"{source}:{dispositif}:{annee}:{i}", "source": source, "dispositif_source": dispositif,
             "annee": annee, "montant_eur": montant, "siren_statut": statut, "naf": naf, "region_code": region,
             "source_url": f"https://x.test/{source}", **kw} for i in range(n)]


def df(*blocs):
    return pd.DataFrame([r for b in blocs for r in b])


def run(aides, jr=None, ctx=None, bud=None, man=None, prec=None):
    return A.actualites(aides, ctx if ctx is not None else pd.DataFrame(), bud if bud is not None else pd.DataFrame(),
                        man or MAN, jr or {}, precedent=prec)


def rub(res, r):
    return [x for x in res if x["rubrique"] == r]


# base : la source a des aides en 2022 pour que « nouveau » soit comparable
BASE = lignes("ademe", "Ancien", 2022, 60)


def test_dispositif_nouveau():
    res = rub(run(df(BASE, lignes("ademe", "Neuf", 2025, 25))), "Dispositifs")
    assert [x["id"].split(":")[0] for x in res] == ["dispositif-nouveau"]
    x = res[0]
    assert x["id"].startswith("dispositif-nouveau:ademe:") and "Neuf" in x["titre"]
    assert x["detail"]["serie"][-1] == {"annee": 2026, "nombre": 0, "montant_eur": 0.0}
    assert {"libelle": "Aides", "valeur": "25"} in x["chiffres"]


def test_dispositif_nouveau_seuils():
    assert not rub(run(df(BASE, lignes("ademe", "Neuf", 2025, 19))), "Dispositifs")          # < 20 aides
    assert not rub(run(df(BASE, lignes("ademe", "Vieux", 2023, 40))), "Dispositifs")         # première année trop ancienne
    # source qui commence en 2025 : rien à comparer, pas de « nouveau »
    assert not rub(run(df(lignes("ademe", "Neuf", 2025, 30))), "Dispositifs")


def test_dispositif_hausse_et_baisse():
    h = rub(run(df(lignes("ademe", "H", 2024, 40), lignes("ademe", "H", 2025, 60))), "Dispositifs")
    assert [x["id"].split(":")[0] for x in h] == ["dispositif-hausse"] and "+50" in h[0]["resume"].replace(" ", " ")
    b = rub(run(df(lignes("ademe", "B", 2024, 100), lignes("ademe", "B", 2025, 40))), "Dispositifs")
    assert [x["id"].split(":")[0] for x in b] == ["dispositif-baisse"]
    assert not rub(run(df(lignes("ademe", "S", 2024, 100), lignes("ademe", "S", 2025, 120))), "Dispositifs")   # +20 %
    assert not rub(run(df(lignes("ademe", "P", 2024, 10), lignes("ademe", "P", 2025, 40))), "Dispositifs")     # < 50 aides


def test_dispositif_arrete():
    res = rub(run(df(lignes("ademe", "Fini", 2024, 55), lignes("ademe", "Autre", 2026, 5))), "Dispositifs")
    assert [x["id"].split(":")[0] for x in res] == ["dispositif-arrete"] and "Fini" in res[0]["titre"]
    # des aides en 2026 : pas arrêté (c'est alors une baisse 2025 contre 2024)
    ids = [x["id"].split(":")[0] for x in rub(run(df(lignes("ademe", "Fini", 2024, 55), lignes("ademe", "Fini", 2026, 1))), "Dispositifs")]
    assert "dispositif-arrete" not in ids


def test_dispositif_part_renseignee_et_effectifs():
    masque = lignes("ademe", None, 2025, 100, statut="masque_non_verifie", region=None)
    res = rub(run(df(BASE, masque, lignes("ademe", "Neuf", 2025, 25, region="11") +
                     lignes("ademe", "Neuf", 2025, 2, region="76"))), "Dispositifs")
    x = [y for y in res if "Neuf" in y["titre"]][0]
    assert "partiel" not in x["resume"]                                # la réserve va dans le panneau de détail
    assert any("partiel" in t for t in x["detail"]["a_savoir"])        # part renseignée < 50 %
    assert any("libellé" in t for t in x["detail"]["a_savoir"])
    assert x["detail"]["regions"] == [{"region_code": "11", "nombre": 25}]    # 76 : 2 aides, supprimé (< 3)
    assert all(r["nombre"] >= 3 for r in x["detail"]["secteurs"] + x["detail"]["regions"])


def test_secteurs():
    # section M stable à 50 %, section C passe de 0 % à 50 % en 2026, section M tombe
    a = df(lignes("ademe", "D", 2024, 20, naf="7010Z"), lignes("ademe", "D", 2025, 20, naf="7010Z"),
           lignes("ademe", "D", 2026, 10, naf="7010Z"), lignes("ademe", "D", 2026, 10, naf="2511Z"),
           lignes("ademe", "D", 2026, 50, statut="masque_non_verifie", naf=None))
    res = rub(run(a), "Secteurs")
    assert len(res) == 1 and res[0]["id"] == "secteurs:2026"
    assert res[0]["chiffres"][0]["libelle"].startswith("C ")
    assert "SIREN vérifié" in res[0]["resume"] and "%" in res[0]["resume"]
    assert res[0]["detail"]["secteurs"] == [{"section": "C", "nombre": 10}]
    # moins de 3 points d'écart : rien
    b = df(lignes("ademe", "D", 2024, 100, naf="7010Z"), lignes("ademe", "D", 2025, 100, naf="7010Z"),
           lignes("ademe", "D", 2026, 100, naf="7010Z"))
    assert not rub(run(b), "Secteurs")


def test_secteurs_max_cinq():
    nafs = ["0111Z", "1011Z", "2511Z", "4110Z", "4511Z", "5510Z", "6201Z"]
    prev = lignes("ademe", "D", 2024, 70, naf="9999Z") + lignes("ademe", "D", 2025, 70, naf="9999Z")
    cour = [r for k, n in enumerate(nafs) for r in lignes("ademe", "D", 2026, 10 + k, naf=n)]
    res = rub(run(df(prev, cour)), "Secteurs")
    assert len(res[0]["chiffres"]) == 5


def test_sources_premiere_collecte():
    res = rub(run(df(BASE), jr={"premiere_collecte": True, "nouvelles": 60, "montant_eur": 60000.0}), "Sources")
    assert [x["id"] for x in res] == ["sources:premiere-collecte:2026-S51"]
    assert res[0]["chiffres"][0] == {"libelle": "Aides", "valeur": "60"}


def test_sources_nouvelles_reprise_colonnes_alertes():
    man = {**MAN, "alertes": ["ademe : colonnes changées (disparues : ['a']).", "cordis_fr : échec (RuntimeError: x).",
                              "fonds_vert : perte de lignes (10 -> 5, 50 %)."],
           "sources": {"ademe": {"statut": "ok", "lignes": 5}, "cordis_fr": {"statut": "reprise", "lignes": 3,
                                                                              "reprise_de": "2026-S50", "erreur": "RuntimeError: x"}}}
    jr = {"premiere_collecte": False, "par_source": {"ademe": {"n": 12, "montant_eur": 5e5}, "minimis": {"n": 0, "montant_eur": 0}}}
    prec = {"sources": {"cordis_fr": {"statut": "ok"}}}
    res = rub(run(df(BASE), jr=jr, man=man, prec=prec), "Sources")
    ids = {x["id"].rsplit(":", 1)[0] for x in res}
    assert "sources:nouvelles:ademe" in ids and "sources:nouvelles:minimis" not in ids
    assert "sources:reprise:cordis_fr" in ids
    titres = " | ".join(x["titre"] for x in res)
    assert "Changement de colonnes : ADEME" in titres and "Perte de lignes" in titres
    assert not any(x["titre"].startswith("Alerte de collecte : CORDIS") for x in res)      # déjà couverte par la reprise
    rep = [x for x in res if x["id"].startswith("sources:reprise")][0]
    assert "2026-S50" in rep["titre"] and "à jour" in rep["resume"]


def test_contexte():
    ctx = pd.DataFrame({"indicateur_id": ["eurostat.nama_10_gdp"] * 3, "annee": [2023, 2024, 2025],
                        "valeur": [1000.0, 1100.0, 1210.0], "unite": ["u"] * 3, "source_url": ["https://e.test"] * 3})
    res = rub(run(pd.DataFrame(), ctx=ctx), "Contexte")
    assert len(res) == 1 and "Produit intérieur brut" in res[0]["titre"] and "2025" in res[0]["titre"]
    assert {"libelle": "Variation", "valeur": "+10 %"} in res[0]["chiffres"]
    assert res[0]["detail"]["serie"][-1]["valeur"] == 1210.0 and res[0]["detail"]["source_url"] == "https://e.test"


def test_budget():
    bud = pd.DataFrame({"programme": ["1", "2", "1"], "annee": [2024, 2024, 2025], "etape": ["PLF"] * 3,
                        "ae_eur": [0.0] * 3, "cp_eur": [50e9, 50e9, 120e9], "source_url": ["https://b.test"] * 3})
    res = rub(run(pd.DataFrame(), bud=bud), "Budget")
    assert len(res) == 1 and res[0]["id"] == "budget:2025"
    assert {"libelle": "Variation", "valeur": "+20 %"} in res[0]["chiffres"]
    assert [p["annee"] for p in res[0]["detail"]["serie"]] == [2024, 2025]


def test_de_minimis():
    d = lambda m, n, mt: [{"aide_id": f"m{m}{i}", "source": "minimis", "annee": 2026, "montant_eur": mt,
                           "date_octroi": pd.Timestamp(f"2026-{m:02d}-10"), "source_url": "https://m.test"}
                          for i in range(n)]
    res = rub(run(pd.DataFrame(d(10, 4, 100.0) + d(11, 6, 200.0) + d(12, 9, 5.0))), "De minimis")
    assert len(res) == 1 and res[0]["id"] == "minimis:2026-11"                # décembre (mois en cours) ignoré
    assert "novembre 2026" in res[0]["titre"] and {"libelle": "Variation du nombre", "valeur": "+50 %"} in res[0]["chiffres"]
    assert len(res[0]["detail"]["serie"]) == 12


def test_ids_stables_tri_et_determinisme():
    a = df(BASE, lignes("ademe", "Neuf", 2025, 25), lignes("ademe", "Fini", 2024, 55))
    r1, r2 = run(a), run(a.sample(frac=1, random_state=3).reset_index(drop=True))
    assert [x["id"] for x in r1] == [x["id"] for x in r2] and json.dumps(r1) == json.dumps(r2)
    imp = [x["importance"] for x in r1]
    assert imp == sorted(imp, reverse=True) and len({x["id"] for x in r1}) == len(r1)
    for x in r1:
        assert set(x) == {"id", "version", "date", "rubrique", "titre", "resume", "chiffres", "detail", "importance"}
        assert x["version"] == "2026-S51" and x["date"] == "2026-12-14"
        assert set(x["detail"]) >= {"serie", "secteurs", "regions", "source_url"}


def test_aucun_siren_ni_nom():
    a = df(BASE, lignes("ademe", "Neuf", 2025, 25, siren="383474814", nomBeneficiaire="ACME SECRETE SA"))
    a["siren"] = "383474814"
    a["nom_beneficiaire"] = "ACME SECRETE SA"
    txt = json.dumps(run(a), ensure_ascii=False)
    assert "383474814" not in txt and "ACME" not in txt and "aide_id" not in txt
    assert not re.search(r"\b\d{9}\b", txt)


def test_resume_dispositif_court_sans_reserve():
    res = rub(run(df(BASE, lignes("ademe", "Neuf", 2025, 25))), "Dispositifs")
    x = res[0]
    assert x["resume"].count(".") == 1 and "libellé" not in x["resume"]
    assert x["detail"]["a_savoir"] and "libellé" in x["detail"]["a_savoir"][0]


def test_erreurs_classees_sans_message_brut_ni_url():
    url = "https://static.data.gouv.fr/resources/x/fonds-vert-2025-export.csv?format=JSON"
    cas = {f"SourceError: {url} -> échec réseau : ('Connection aborted.', ConnectionResetError(104))": "erreur réseau",
           f"SourceError: {url} -> HTTP 503": "erreur réseau",
           f"SourceError: {url} -> HTTP 403": "accès refusé",
           f"SourceError: {url} -> HTTP 429": "accès refusé",
           "SchemaError: colonne montant absente": "format changé",
           "colonnes changées : source arrêtée, aucune ligne lue": "format changé",
           "RuntimeError: boum": "autre erreur"}
    for err, cat in cas.items():
        assert A.classer_erreur(err) == cat, err
    man = {**MAN, "sources": {"fonds_vert": {"statut": "reprise", "lignes": 3, "reprise_de": "2026-S50",
                                             "erreur": list(cas)[0]},
                              "ademe": {"statut": "echec", "lignes": 0, "erreur": list(cas)[2]}},
           "alertes": [f"fonds_vert : échec ({list(cas)[0]}).", f"ademe : échec ({list(cas)[2]})."]}
    res = rub(run(df(BASE), man=man), "Sources")
    textes = " ".join(x["titre"] + " " + x["resume"] for x in res)
    assert "http" not in textes.lower() and "Connection" not in textes and "SourceError" not in textes
    rep = [x for x in res if x["id"].startswith("sources:reprise:fonds_vert")][0]
    assert rep["resume"].startswith("Fonds Vert : la collecte a échoué cette semaine (erreur réseau) ; "
                                    "dernière version valide reprise")
    ech = [x for x in res if x["id"].startswith("sources:echec:ademe")][0]
    assert "accès refusé" in ech["resume"] and "aucune version antérieure disponible" in ech["resume"]


def test_evenements_deja_parus_ne_reviennent_pas():
    aides = df(BASE, lignes("ademe", "Neuf", 2025, 25), lignes("ademe", "H", 2024, 40), lignes("ademe", "H", 2025, 60))
    tous = run(aides)
    ev = {x["id"] for x in tous if A.est_evenement(x["id"])}
    assert len(ev) >= 2
    avec = A.actualites(aides, pd.DataFrame(), pd.DataFrame(), MAN, {}, connues=ev)
    assert not {x["id"] for x in avec} & ev
    assert not A.est_evenement("contexte:eurostat.x:2024") and not A.est_evenement("sources:ok:x:2026-S51")
