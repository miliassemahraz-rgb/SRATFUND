"""Tableau de bord Strat-Fr : rendu sans résultats, libellé obligatoire, pas de SIREN, liens croisés (sans réseau)."""
import json
import re
import shutil

import pandas as pd
import pytest

import eustrat.runlog as runlog
from frstrat import config, tableau_strat as ts
from frstrat.collecte import tableau
from frstrat.justification import AVERTISSEMENT
from tests.fr.test_collecte_run import W51, Fake, go

LIBELLE = "un score n'établit pas de lien de cause à effet ; non contrôlée par des experts humains."
LIEN = "https://collecte-fr-strat-tableau-de-bord-94c52d.artifactdeploy.com"
COURANT = ts.dossier_courant()
HACHE = re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{10,}\b")          # empreintes hexadécimales : exclues du contrôle SIREN
NEUF = re.compile(r"(?<!\d)\d{9,}(?!\d)")


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


@pytest.fixture
def resultats(tmp_path):
    """Copie des résultats courants dans un dossier temporaire (base `results/fr`)."""
    if COURANT is None:
        pytest.skip("aucun résultat publié dans results/fr")
    base = tmp_path / "res"
    shutil.copytree(COURANT, base / COURANT.name)
    (base / "CURRENT").write_text(COURANT.name, encoding="utf-8")
    return base


def page(tmp_path, **kw) -> str:
    return ts.ecrire(tmp_path / "t.html", **kw).read_text(encoding="utf-8")


def test_rendu_sans_resultats(tmp_path):
    vide = tmp_path / "vide"
    vide.mkdir()
    d = ts.donnees(resultats=vide, collecte_base=tmp_path / "pas_de_collecte")
    assert d["present"] is False and set(d["attente"]) == set(ts.SECTIONS)
    html = page(tmp_path, resultats=vide, collecte_base=tmp_path / "pas_de_collecte")
    assert "en attente de résultats" in html.lower() and "python -m frstrat strategie" in html
    assert "Appels à projets en attente de collecte" in html
    assert LIBELLE in html                                          # libellé générique, même sans prévision
    for s in ts.SECTIONS:
        assert f'id="v-{s}"' in html


def test_sections_et_liens(tmp_path):
    html = page(tmp_path, resultats=tmp_path / "x")
    assert html.count(ts.MARQUEUR) == 0 and "{{" not in html
    assert f'href="{LIEN}"' in html and "Plateforme de collecte" in html
    assert config.liens()["collecte"] == LIEN and "strat" in config.liens()
    assert "googleapis.com/css2" in html
    ext = re.findall(r"""(?:src|href)=["'](https?://[^"']+)""", html)
    assert all(u.startswith(("https://fonts.g", LIEN)) for u in ext), ext


def test_avec_resultats(tmp_path, resultats):
    html = page(tmp_path, resultats=resultats)
    d = ts.donnees(resultats=resultats)
    assert d["present"] and d["feuille"] and d["classements"] and d["activites"] and d["dispositifs"]
    assert LIBELLE in html
    assert all(m.endswith(LIBELLE) or LIBELLE in m for m in d["meta"]["mentions"].values())
    assert len(json.dumps(d, ensure_ascii=False).encode()) < ts.TAILLE_MAX
    assert "Appels à projets en attente de collecte" not in html or not d["aap"]["series"]
    brut = HACHE.sub("", html)
    assert not NEUF.findall(brut), NEUF.findall(brut)[:3]           # aucun SIREN ni nombre de neuf chiffres
    assert not re.search(r'"(siren|siret|nom_personne|dirigeant)"', html, re.I)


def test_aap_en_attente(tmp_path, resultats):
    (resultats / COURANT.name / "forecast_aap.parquet").unlink()
    d = ts.donnees(resultats=resultats)
    assert d["aap"]["series"] == [] and "en attente de collecte" in d["attente"]["appels-a-projets"]
    assert d["feuille"]                                             # le reste de la page est intact


def test_colonnes_absentes_et_alerte(tmp_path, resultats):
    p = resultats / COURANT.name / "forecast_dispositifs.parquet"
    t = pd.read_parquet(p).drop(columns=["tendance", "top_variables"])
    t["alerte_annee_en_cours"] = True
    t.to_parquet(p)
    q = resultats / COURANT.name / "mcda.parquet"
    pd.read_parquet(q).drop(columns=["scenario_ecart_max", "quadrant"]).to_parquet(q)
    d = ts.donnees(resultats=resultats)
    e = next(iter(d["dispositifs"][0]["y"].values()))
    assert "t" not in e and "v" not in e and e["al"] is True
    page(tmp_path, resultats=resultats)


def test_previsions_exportent_la_croissance_de_reference(tmp_path, resultats):
    # HF-71 : `gr` (croissance par rapport au niveau de référence) accompagne `g` (par rapport à la dernière année complète)
    p = resultats / COURANT.name / "forecast_dispositifs.parquet"
    t = pd.read_parquet(p)
    t["croissance_reference"] = 0.42
    t.to_parquet(p)
    d = ts.donnees(resultats=resultats)
    es = [e for x in d["dispositifs"] for e in x["y"].values()]
    assert es and all(e.get("gr") == pytest.approx(0.42) for e in es) and any("g" in e for e in es)
    html = page(tmp_path, resultats=resultats)
    assert "par rapport au niveau de référence du dispositif" in html and "crRef" in html


def test_previsions_publiees_coherentes():
    # le libellé des résultats publiés est celui de `croissance_reference` à chaque horizon
    if COURANT is None:
        pytest.skip("aucun résultat publié dans results/fr")
    t = pd.read_parquet(COURANT / "forecast_dispositifs.parquet")
    assert "croissance_reference" in t.columns
    from frstrat.forecast import grid
    attendu = t["croissance_reference"].map(grid.tendance)
    assert (t["tendance"] == attendu).all()


def test_etat_collecte_lu_par_lecture(tmp_path, resultats):
    go(tmp_path, W51, Fake())
    # la collecte simulée est la 2026-S51 : on pointe la copie des résultats vers elle, quelle que soit la version publiée
    meta = resultats / COURANT.name / "meta.json"
    m = json.loads(meta.read_text(encoding="utf-8"))
    m["version_collecte"] = "2026-S51"
    meta.write_text(json.dumps(m), encoding="utf-8")
    base = tmp_path / "data" / "collecte"
    d = ts.donnees(resultats=resultats, collecte_base=base)
    assert d["collecte"]["origine"] == "manifeste" and d["collecte"]["version"] == "2026-S51"
    assert d["collecte"]["statut"] in ("complete", "partielle") and d["collecte"]["date"]
    assert any(s["nom"] == "ademe" for s in d["collecte"]["sources"])


def test_lien_vers_strat_dans_la_collecte(tmp_path, monkeypatch):
    go(tmp_path, W51, Fake())
    base = tmp_path / "data" / "collecte"
    assert "strat" in tableau.donnees(base=base, journal_dir=tmp_path / "j")["liens"]
    monkeypatch.setattr(tableau, "liens", lambda: {"collecte": LIEN, "strat": "https://exemple.test/strat"})
    d = tableau.donnees(base=base, journal_dir=tmp_path / "j")
    assert d["liens"]["strat"] == "https://exemple.test/strat"
    assert "Stratégie Strat-Fr →" in tableau.GABARIT.read_text(encoding="utf-8")
    json.dumps(d, allow_nan=False)


def test_hypotheses_lues():
    hf = ts.hypotheses()
    assert len(hf) >= 50 and hf[0]["id"] == "HF-01" and all(h["texte"] for h in hf)


# ---------------------------------------------------------------------------------------------------------------
# Paliers de priorité (HF-82), fiche d'un dispositif (HF-83), quoi de neuf (HF-84)
def test_paliers_exportes_dans_les_donnees(tmp_path, resultats):
    d = ts.donnees(resultats=resultats)
    if not (resultats / COURANT.name / "paliers.json").is_file():
        pytest.skip("résultats publiés avant les paliers")
    p = d["paliers"]
    assert "proposé" in p["statut"] and p["niveaux"] == {"A": 20, "B": 40} and "règle" in p["rappel"]
    for an in ("2027", "2028", "2029"):
        a = p["par_horizon"][an]["a"]
        assert all(x["p2"] >= 0.7 for x in a)                                   # palier A : P(top 20) ≥ 0,7
        assert [x["rg"] for x in a] == sorted(x["rg"] for x in a)
    ligne = d["classements"]["dispositif|2027"]["lignes"][0]
    assert ligne["pl"] in ("A", "B", "C") and "p2" in ligne and "p4" in ligne
    # un seul dispositif hors cible n'a de palier : seuls les dispositifs classés en ont
    hc = {x["i"] for x in d["hors_cible"] if x["t"] == "dispositif"}
    assert not hc & {x["i"] for x in d["classements"]["dispositif|2027"]["lignes"]}


def test_fiche_dispositif_donnees_historique_et_pertinence(tmp_path, resultats):
    d = ts.donnees(resultats=resultats)
    avec = [x for x in d["dispositifs"] if x.get("hi")]
    if not (resultats / COURANT.name / "historique_dispositifs.parquet").is_file():
        pytest.skip("résultats publiés avant l'historique")
    assert avec and all(isinstance(v[0], (int, float, type(None))) and isinstance(v[1], int) for x in avec for v in x["hi"].values())
    assert any("nd" in x and "mo" in x for x in d["dispositifs"])
    html = page(tmp_path, resultats=resultats)
    assert "#dispositif/" in html or "dispositif/" in html and "rendreFiche" in html
    assert not NEUF.findall(HACHE.sub("", html))                                # toujours aucun SIREN ni 9 chiffres
    assert LIBELLE in html


def _instantane(version, rang_a=1, statut="cible"):
    return {"version": version, "jour": "2026-12-21", "libelles": {"x": "Dispositif X"},
            "dispositifs": {"2027": {"x": [rang_a, 0.5, "A"]}}, "pertinence": {"x": statut}, "opportunites": []}


def test_quoi_de_neuf_premiere_semaine_puis_changements(tmp_path, resultats):
    from frstrat import historique as hs
    hdir = resultats / "historique"
    hs.ecrire(hdir, _instantane(COURANT.name))
    n = ts.donnees(resultats=resultats)["nouveautes"]
    assert n == {"premiere": True, "version": COURANT.name}
    html = page(tmp_path, resultats=resultats)
    assert "Première semaine suivie : les changements apparaîtront à partir de la prochaine collecte" in html
    hs.ecrire(hdir, _instantane("2026-S50", rang_a=15, statut="inconnue"))
    n = ts.donnees(resultats=resultats)["nouveautes"]
    assert n["premiere"] is False and n["precedente"] == "2026-S50" and n["n"] >= 2
    assert n["top10"]["2027"]["entrees"][0]["id"] == "x" and n["statuts"][0]["apres"] == "cible"
    assert n["seuil_mouvement_rang"] == 10


def test_quoi_de_neuf_absent_sans_instantane(tmp_path, resultats):
    assert ts.donnees(resultats=resultats)["nouveautes"] is None


# ---------------------------------------------------------------------------------------------------------------
# Signal « année en cours déjà au-dessus de la prévision » (HF-85) et expérience nowcast (HF-86)

def test_depassement_exporte_et_affiche(tmp_path, resultats):
    d = ts.donnees(resultats=resultats)
    A = d["annee_en_cours"]
    assert A and A["annee"] == 2026 and A["n"] == len(A["ids"]) > 0 and A["n_forts"] <= A["n"]
    assert A["seuils"] == {"seuil_depassement": 1.0, "seuil_depassement_fort": 1.0, "couverture_min": 0.5}
    signales = {x["i"]: x["dc"] for x in d["dispositifs"] if "dc" in x}
    assert set(signales) == set(A["ids"])
    dc = signales["ademe_decarbonation_industrie"]               # l'exemple qui a motivé le signal : 845 M€ déjà versés en 2026
    assert dc["pa"] > 800_000 and dc["pa"] > dc["p0"] and dc["r0"] > 1 and dc["n"] == "fort" and dc["dd"].startswith("2026-")
    src = {x["s"]: x for x in A["sources"]}
    assert src["ademe"]["d"].startswith("2026-") and src["ademe"]["c"] > 0.5
    assert src["fonds_vert"].get("d") is None and src["scdl_subventions"]["c"] < 0.5      # source sans date / peu couverte
    html = page(tmp_path, resultats=resultats)
    for t in ("Prévision probablement sous-estimée", "la prévision est probablement sous-estimée.", "prev-dep", "avert-annee",
              "Prévisions déjà dépassées en "):
        assert t in html, t


def test_depassement_absent_sans_les_colonnes(tmp_path, resultats):
    p = resultats / COURANT.name / "forecast_dispositifs.parquet"
    t = pd.read_parquet(p)
    t.drop(columns=[c for c in ("depassement_annee_en_cours", "niveau_depassement", "ratio_annee_en_cours")]).to_parquet(p)
    d = ts.donnees(resultats=resultats)
    assert not any("dc" in x for x in d["dispositifs"])
    page(tmp_path, resultats=resultats)


def test_experience_nowcast_publiee_dans_la_methode(resultats):
    d = ts.donnees(resultats=resultats)
    e = d["nowcast"]
    assert e and e["variante"] == "ridge_contraint_relatif_nowcast" and e["publiee"] is False
    assert e["mase_variante"] > e["mase_publie"] and e["mase_publie"] <= e["mase_reference"] and e["n_origines"] >= 1
    assert e["retard_publication_jours"] == 90 and any("BIAIS" in n for n in e["notes"])
    assert {c["nom"] for c in d["methode"]["dispositifs"]["candidats"]} >= {"ridge_contraint_relatif_nowcast"}
    # HF-91 : avec 7 origines (2019 à 2025), la règle D3 publie la référence naïve (persistance) ; le test suit le résultat réel
    assert d["methode"]["dispositifs"]["choix"]["retenu"] in ("ridge_contraint_relatif", "persistance")


def test_ciblage_exporte_agregats_seulement(resultats):
    d = ts.donnees(resultats=resultats)
    c = d["ciblage"]
    assert c["statut"] and c["part_min"] and c["min_obs"] >= 3 and c["min_profil"] >= 1 and c["fenetre"] == [2021, 2025]
    assert set(c["categories"]) == {"PME", "ETI", "GE"} and c["regions"] and c["d"] and c["o"]
    ex = next(iter(c["d"].values()))
    assert set(ex) <= {"c", "s", "r", "k"} and "*" in ex["c"]
    cases = [v for e in c["d"].values() for dim, m in e.items() for cle, v in m.items() if cle != "*"]
    assert cases and all(v[1] >= c["min_obs"] for v in cases)            # aucune case sous le plancher de bénéficiaires
    assert all(x["i"] in {y["i"] for y in d["dispositifs"]} for x in [{"i": i} for i in c["d"]])
    assert d["opportunites"]["national"] and any("bt" in x for x in d["opportunites"]["liste"])


def test_ciblage_en_attente_sans_resultats(tmp_path):
    vide = tmp_path / "vide"
    vide.mkdir()
    d = ts.donnees(resultats=vide, collecte_base=tmp_path / "x")
    assert "profil" in d["attente"] and "profil" in ts.SECTIONS


def test_synthese_impression_et_exports_dans_le_gabarit(tmp_path):
    html = page(tmp_path, resultats=tmp_path / "x")
    assert 'id="v-synthese"' in html and "synthese" in ts.SECTIONS and 'data-route="synthese"' in html
    assert "@media print" in html and "@page{size:A4" in html and "window.print()" in html
    assert "\\ufeff" in html and "text/csv;charset=utf-8" in html and "join(';')" in html     # BOM et séparateur « ; »
    assert "enCadre()" in html and "Impression indisponible dans ce cadre" in html           # repli sandbox
    assert "location.hash" not in html.replace("(location.hash || '')", "")                   # navigation par aller()/CIBLE


def test_aucune_suite_de_neuf_chiffres_dans_la_page(tmp_path, resultats):
    html = page(tmp_path, resultats=resultats)
    assert not re.search(r"(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)", HACHE.sub("", html))


def test_profils_ecartes_exportes_et_absents_du_classement(resultats):
    """HF-90 : la section O et les profils non actionnables ne sont pas classés ; ils sont listés avec leur motif."""
    d = ts.donnees(resultats=resultats)
    ec = d["profils_ecartes"]
    assert ec and {x["mc"] for x in ec} <= {"section_exclue", "aucun_dispositif", "observations_insuffisantes"}
    assert all(x["m"] and x["i"] == x["sn"] + "|" + x["ca"] for x in ec)
    assert {x["i"] for x in ec if x["mc"] == "section_exclue"} == {"O|PME", "O|ETI", "O|GE"}
    assert {x["i"] for x in ec if x["mc"] == "aucun_dispositif"}   # F|GE y figurait avant HF-95 : les nouvelles sources lui ouvrent des dispositifs
    assert "O" in d["ciblage"]["ex"] and "collectivit" in d["ciblage"]["ex"]["O"]
    classes = {x["sn"] + "|" + x["ca"] for h in ("2027", "2028", "2029") for x in d["classements"]["profil|" + h]["lignes"]}
    assert not classes & {x["i"] for x in ec}                       # écartés AVANT le classement
    assert not any(x["e"].startswith("O|") for x in d["feuille"] if x["r"] == "profil")


def test_profils_ecartes_dans_la_page(resultats, tmp_path):
    html = page(tmp_path, resultats=resultats)
    assert "blocProfilsEcartes" in html and "Profils écartés" in html
    assert not re.search(r"(^|[^0-9.,])[0-9]{9}([^0-9.,]|$)", html)


def test_administration_publique_retiree_des_activites_a_prospecter(resultats, tmp_path):
    """Décision utilisateur du 21/12/2026 : la section O ne figure plus dans « Activités à prospecter » ; P, Q, R, S restent."""
    note = "Administration publique retirée (décision utilisateur du 21/12/2026)"
    d = ts.donnees(resultats=resultats)
    assert d["activites_retirees"] == [{"s": "O", "n": note}]
    liste = [x for x in d["feuille"] if x["r"] == "activite"]
    assert liste and all(x["e"] != "O" for x in liste)
    for an in sorted({x["a"] for x in liste}):
        rangs = [x["g"] for x in sorted((x for x in liste if x["a"] == an), key=lambda x: x["g"])]
        assert rangs == list(range(1, len(rangs) + 1))                          # rangs sans trou
    o = [x for x in d["activites"] if x["n"] == "section" and x["c"] == "O"]
    assert o and all(not x["rc"] and note in x["rr"] and x.get("rg") is None for x in o)    # reste consultable, non recommandable
    div_o = [x for x in d["activites"] if x["n"] == "division" and "section O" in (x["l"] or "")]
    assert all(not x["rc"] for x in div_o)
    assert any(x["rc"] for x in d["activites"] if x["n"] == "section")          # P, Q, R, S non exclues : toujours recommandables
    assert note in page(tmp_path, resultats=resultats)


def test_methode_origine_exclue_du_choix_marquee(resultats, tmp_path):
    m = ts.donnees(resultats=resultats)["methode"]["dispositifs"]
    assert m["origines_exclues_choix"] == [2021] and 2021 not in m["origines_choix"] and 2021 in m["cibles"]
    assert m["motif_origines_exclues"] == "rupture FTS"
    assert all(c["mase_choix"] is not None for c in m["candidats"] if c["nom"] == "persistance")
    h = page(tmp_path, resultats=resultats)
    assert "exclue du choix du modèle" in h and "Choix du modèle (règle D3)" in h


def test_scripts_du_gabarit_syntaxe_valide(tmp_path):
    """Une erreur de syntaxe JavaScript bloque toute la page : chaque script du gabarit doit passer `node --check`."""
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node absent")
    gabarit = (config.ROOT / "frstrat" / "tableau_strat_gabarit.html").read_text(encoding="utf-8")
    scripts = [s for s in re.findall(r"<script(?![^>]*application/json)[^>]*>(.*?)</script>", gabarit, re.S) if s.strip()]
    assert scripts
    for i, s in enumerate(scripts):
        f = tmp_path / f"s{i}.js"
        f.write_text(re.sub(r"/\*__[A-Z_]+__\*/|__[A-Z_]+__", "null", s), encoding="utf-8")
        r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr[:500]
