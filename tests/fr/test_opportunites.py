"""Section « Opportunités ouvertes » : appels ouverts ou à venir pertinents, tri, badges, liens https, vie privée."""
import json
import re
from datetime import date

import pandas as pd
import pytest

from frstrat import tableau_strat as ts

JOUR = date(2026, 12, 17)
NEUF = re.compile(r"(?<!\d)\d{9,}(?!\d)")


def _aap(rows):
    cols = ["aap_id", "titre", "financeur", "famille", "dispositif_id", "date_ouverture", "date_cloture", "region_code",
            "url", "statut", "origine", "beneficiaires_cibles"]
    d = pd.DataFrame(rows, columns=cols)
    for c in ("date_ouverture", "date_cloture"):
        d[c] = pd.to_datetime(d[c])
    return d


BASE = dict(financeur="Région X", famille="innovation", dispositif_id=None, region_code="11", origine="catalogue",
            url="https://exemple.fr/a", statut="ouvert", beneficiaires_cibles="Professionnel - PME < 250",
            date_ouverture="2026-11-01", date_cloture="2027-03-01")


def ligne(i, **kw):
    d = {**BASE, "aap_id": f"a{i}", "titre": f"Appel {i}", **kw}
    return (d["aap_id"], d["titre"], d["financeur"], d["famille"], d["dispositif_id"], d["date_ouverture"],
            d["date_cloture"], d["region_code"], d["url"], d["statut"], d["origine"], d["beneficiaires_cibles"])


def test_selection_exclusions_et_tri():
    t = _aap([ligne(1, date_cloture="2027-03-01"),
              ligne(2, date_cloture="2026-12-31"),                       # < 30 jours : en tête
              ligne(3, date_cloture=None),                               # sans clôture : à la fin
              ligne(4, statut="clos", date_cloture="2026-12-01"),        # clos
              ligne(5, statut="ouvert", date_cloture="2026-12-10"),      # « ouvert » mais clôture passée : écarté
              ligne(6, statut=None, date_cloture="2027-01-31"),          # statut absent, clôture future : retenu
              ligne(7, origine="deduite"),                               # édition déduite : exclue
              ligne(8, beneficiaires_cibles="Association - ONG"),        # hors cible : exclu
              ligne(9, beneficiaires_cibles=None, statut="a_venir", date_ouverture="2027-02-01")])   # inconnue : gardé
    o = ts.opportunites(t, JOUR, set(), set())
    assert [x["t"] for x in o["liste"]] == ["Appel 2", "Appel 6", "Appel 1", "Appel 9", "Appel 3"]
    assert o["n_hors_cible"] == 1 and o["publie"] is True and o["jour"] == "2026-12-17"
    par = {x["t"]: x for x in o["liste"]}
    assert par["Appel 2"]["j"] == 14 and par["Appel 3"].get("j") is None
    assert par["Appel 9"]["pe"] == "inconnue" and par["Appel 1"]["pe"] == "cible"


def test_liens_https_seulement_et_region():
    t = _aap([ligne(1, url="http://pas-https.fr/x"), ligne(2, url="javascript:alert(1)"), ligne(3, url=None),
              ligne(4, region_code=None), ligne(5, region_code="76")])
    o = {x["t"]: x for x in ts.opportunites(t, JOUR, set(), set())["liste"]}
    assert all("u" not in o[f"Appel {i}"] for i in (1, 2, 3))
    assert o["Appel 5"]["r"] == "Occitanie" and o["Appel 4"]["r"] == "National ou non précisée"
    assert o["Appel 1"]["r"] == "Île-de-France"


def test_lien_avec_une_priorite_2027():
    t = _aap([ligne(1, famille="energie"), ligne(2, famille="autre"), ligne(3, famille="numerique", dispositif_id="d_prio"),
              ligne(4, famille="export")])
    o = {x["t"]: x for x in ts.opportunites(t, JOUR, {"energie", "autre"}, {"d_prio"})["liste"]}
    assert o["Appel 1"]["lp"] is True          # famille d'une priorité
    assert "lp" not in o["Appel 2"]            # la famille « autre » ne désigne rien
    assert o["Appel 3"]["lp"] is True          # dispositif d'une priorité
    assert "lp" not in o["Appel 4"]


def test_etat_vide_et_table_absente():
    assert ts.opportunites(_aap([ligne(1, statut="clos", date_cloture="2026-01-01")]), JOUR, set(), set())["liste"] == []
    assert ts.opportunites(None, JOUR, set(), set()) == {"publie": False, "liste": []}
    assert ts.opportunites(_aap([]), JOUR, set(), set())["liste"] == []


def test_donnees_reelles_section_et_vie_privee(tmp_path):
    if ts.dossier_courant() is None:
        pytest.skip("aucun résultat publié")
    d = ts.donnees()
    assert "opportunites" in d["sections"] and d["sections"][1] == "opportunites"
    o = d["opportunites"]
    if o["publie"]:
        assert all(x["u"].startswith("https://") for x in o["liste"] if "u" in x)
        assert [x.get("c") or "9999" for x in o["liste"]] == sorted(x.get("c") or "9999" for x in o["liste"])
    assert not NEUF.findall(json.dumps(o, ensure_ascii=False))


def test_documentation_hypotheses_et_assistant():
    from frstrat import assistant
    h = {x["id"]: x for x in ts.hypotheses()}
    assert all(h[i]["statut"] == "proposée" for i in ("HF-77", "HF-78"))
    b = assistant.base()
    assert "opportunites" in b["sections"]["strat"] and any(x["id"] == "opportunite_ouverte" for x in b["glossaire"])
    assert sum(1 for x in b["faq"] if x["sec"] == "strat:opportunites") >= 1
