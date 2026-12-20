"""Assistant des tableaux de bord : marqueurs, injection, base de connaissances, règles de sécurité et de vie privée.

Le comportement du widget dans un navigateur est vérifié par `frstrat/assistant/verif_playwright.js` (Chromium)."""
import json
import re
import unicodedata

import pytest
import yaml

import eustrat.runlog as runlog
from frstrat import assistant, config, tableau_strat as ts
from frstrat.collecte import tableau
from tests.fr.test_collecte_run import W51, Fake, go

GAB_STRAT = ts.GABARIT.read_text(encoding="utf-8")
GAB_COLLECTE = tableau.GABARIT.read_text(encoding="utf-8")
JS = assistant.JS.read_text(encoding="utf-8")
CSS = assistant.CSS.read_text(encoding="utf-8")
BASE = assistant.base()
NEUF = re.compile(r"(?<!\d)\d{9,}(?!\d)")
SECTIONS_COLLECTE = ("vue-ensemble", "actualites", "sources", "qualite", "aides", "entreprises", "contexte")
NS_SVG = "http://www.w3.org/2000/svg"

# libellés et titres présents dans les gabarits, que la base doit expliquer
TERMES_STRAT = ["MASE", "PROMETHEE", "TOPSIS", "AHP", "entropie", "Kendall", "Brier", "AUC", "calibration", "Couverture",
                "Spearman", "robuste", "Horizon non validé", "Persistance", "Empilement", "Grille A", "Ridge", "Pourquoi ?",
                "Flux net", "Ratio de cohérence", "Libellé obligatoire", "Appels prévisibles", "Activités recommandées",
                "Probabilité de hausse", "Probabilité de financement", "élasticité", "effet structurel", "Tendance exacte",
                "Erreur de calibration", "Hypothèses", "cellule", "quadrant", "primo", "Accessibilité", "fenêtre",
                "Enveloppe", "récurrence", "Fourchette", "tirages", "Variables qui pèsent", "Rang médian",
                "PLF", "LFI", "programme budgétaire", "PAP Opérateurs"]
TERMES_COLLECTE = ["Prochaine collecte", "SIREN vérifiés", "masqué", "reprise", "Empreinte", "Licence", "Chaîne de collecte",
                   "Confidentialité", "Contexte économique", "Profil des entreprises", "NAF", "ETI", "Nouveau", "À la une",
                   "Sources collectées"]
# termes exigés par la demande, avec le nom sous lequel la base doit les connaître
TERMES_OBLIGATOIRES = ["MASE", "persistance", "moyenne_propre", "gbm_relatif", "intervalle conforme", "Brier", "AUC", "calibration",
                       "backtest à origine glissante", "horizon_valide", "AHP", "ratio de cohérence", "entropie", "PROMETHEE II",
                       "TOPSIS", "Monte Carlo", "Dirichlet", "P(top10)", "robuste", "tau de Kendall", "scénarios",
                       "élasticité déclarée", "édition déduite", "catalogue", "statut d'AAP", "famille de dispositifs", "dispositif",
                       "cellule", "y_finance", "y_hausse", "SIREN masqué", "version ISO S51", "sources", "reprise", "licences",
                       "Subventions des Régions"]


def nstem(s: str) -> str:
    t = unicodedata.normalize("NFD", str(s).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return " ".join(x[:-1] if len(x) > 3 and x[-1] in "sx" else x for x in t.split())


def phrase(texte: str, p: str) -> bool:
    return bool(p) and f" {p} " in f" {texte} "


NOMS = {g["id"]: [nstem(n) for n in [g["terme"]] + list(g.get("synonymes", []))] for g in BASE["glossaire"]}


def couvert(terme: str) -> bool:
    t = nstem(terme)
    return any(phrase(t, n) or phrase(n, t) for noms in NOMS.values() for n in noms)


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


@pytest.fixture
def pages(tmp_path):
    go(tmp_path, W51, Fake())
    base = tmp_path / "data" / "collecte"
    strat = ts.ecrire(tmp_path / "s.html", resultats=tmp_path / "x").read_text(encoding="utf-8")
    coll = tableau.ecrire(tmp_path / "c.html", base=base, journal_dir=tmp_path / "j").read_text(encoding="utf-8")
    return strat, coll


# ---------------------------------------------------------------------------------------------------------------
# Marqueurs et injection
@pytest.mark.parametrize("gab", [GAB_STRAT, GAB_COLLECTE], ids=["strat", "collecte"])
def test_marqueurs_presents_et_uniques(gab):
    for m in assistant.MARQUEURS:
        assert gab.count(m) == 1, m
    assert gab.count("/*DONNEES*/null") == 1
    assistant.verifier(gab)


def test_gabarit_sans_marqueur_ou_double_refuse():
    for m in assistant.MARQUEURS:
        with pytest.raises(ValueError):
            assistant.verifier(GAB_STRAT.replace(m, ""))
        with pytest.raises(ValueError):
            assistant.verifier(GAB_STRAT + m)


def test_module_injecte_dans_les_deux_pages(pages):
    for html in pages:
        assert not any(m in html for m in assistant.MARQUEURS) and "{{" not in html
        assert "window.AssistantFr" in html and ".as-racine" in html and "AssistantFr.init" in html
        m = re.search(r'<script type="application/json" id="assistant-base">(.*?)</script>', html, re.S)
        assert m and json.loads(m.group(1)) == json.loads(json.dumps(BASE))
    assert "plateforme: 'strat'" in pages[0] and "plateforme: 'collecte'" in pages[1]


def test_base_echappee_dans_le_bloc_json():
    page = assistant.injecter(GAB_STRAT)
    bloc = re.search(r'id="assistant-base">(.*?)</script>', page, re.S).group(1)
    assert "</" not in bloc


# ---------------------------------------------------------------------------------------------------------------
# Base de connaissances
def test_glossaire_au_moins_60_entrees_valides():
    g = BASE["glossaire"]
    assert len(g) >= 60
    ids = [x["id"] for x in g]
    assert len(ids) == len(set(ids))
    valides = {f"strat:{s}" for s in ts.SECTIONS} | {f"collecte:{s}" for s in SECTIONS_COLLECTE}
    for x in g:
        assert x["terme"].strip() and len(x["d"].split()) >= 8, x["id"]
        assert isinstance(x.get("synonymes", []), list) and all(isinstance(s, str) and s for s in x.get("synonymes", [])), x["id"]
        assert x.get("sec") in valides, (x["id"], x.get("sec"))
        assert all(v in ids for v in x.get("voir", [])), x["id"]


def test_guides_de_section_complets():
    assert set(BASE["sections"]["strat"]) == set(ts.SECTIONS)
    assert set(BASE["sections"]["collecte"]) == set(SECTIONS_COLLECTE)
    assert re.search(r"const ROUTES = \[([^\]]*)\]", GAB_COLLECTE).group(1).replace("'", "").replace(" ", "").split(",") == list(SECTIONS_COLLECTE)
    for pl in BASE["sections"].values():
        for sid, s in pl.items():
            assert s["titre"].strip()
            for k in ("role", "lecture", "decisions"):
                assert len(s[k].split()) >= 4, (sid, k)
            assert len(s["questions"]) >= 3, sid


def test_faq_une_vingtaine_de_questions():
    f = BASE["faq"]
    assert len(f) >= 25
    valides = {f"strat:{s}" for s in ts.SECTIONS} | {f"collecte:{s}" for s in SECTIONS_COLLECTE}
    for x in f:
        assert x["q"].endswith("?") and len(x["r"].split()) >= 12 and x["mots"] and x["sec"] in valides, x["q"]
    assert len({x["q"] for x in f}) == len(f)


@pytest.mark.parametrize("terme", TERMES_OBLIGATOIRES)
def test_termes_obligatoires_couverts(terme):
    assert couvert(terme), terme


@pytest.mark.parametrize("terme", TERMES_STRAT)
def test_termes_du_gabarit_strat_couverts(terme):
    assert terme.lower() in GAB_STRAT.lower(), f"{terme} absent du gabarit : mettre la liste à jour"
    assert couvert(terme), terme


@pytest.mark.parametrize("terme", TERMES_COLLECTE)
def test_termes_du_gabarit_collecte_couverts(terme):
    assert terme.lower() in GAB_COLLECTE.lower(), f"{terme} absent du gabarit : mettre la liste à jour"
    assert couvert(terme), terme


def test_definitions_conformes_a_la_configuration():
    """Les chiffres cités par la base viennent des réglages : un réglage modifié sans la base fait échouer le test."""
    d = {g["id"]: g["d"] for g in BASE["glossaire"]}
    mcda = yaml.safe_load((config.CONFIG / "mcda.yaml").read_text(encoding="utf-8"))
    fc = yaml.safe_load((config.CONFIG / "forecast.yaml").read_text(encoding="utf-8"))
    assert mcda["robustesse"]["seuil_robuste"] == 0.7 and "0,7" in d["robuste"]
    assert mcda["robustesse"]["tirages"] == 2000 and "2 000" in d["monte_carlo"]
    assert len(mcda["ahp"]["jugements"]) == 28 and "28 jugements" in d["ahp"]
    assert mcda["promethee"]["quantile_indifference"] == 0.10 and mcda["promethee"]["quantile_preference"] == 0.90
    t = fc["seuils_tendance"]
    assert (t["forte_hausse"], t["hausse"], t["baisse"], t["forte_baisse"]) == (0.15, 0.05, -0.05, -0.15)
    assert "+15 %" in d["tendance"] and "+5 %" in d["tendance"] and "-15 %" in d["tendance"]
    assert fc["aap"]["ecart_vague_jours"] == 60 and "60 jours" in d["edition_deduite"]
    assert fc["cellules"]["min_aides"] == 3 and fc["cellules"]["facteur_hausse"] == 1.10
    assert "trois aides" in d["y_finance_hausse"] and "10 %" in d["y_finance_hausse"]
    s = fc["cellules"]["suggestion"]
    assert (s["forte_p_bas"], s["probable_p"], s["quasi_certain_p_bas"]) == (0.7, 0.5, 0.95)
    assert fc["modeles_dispositifs"]["non_publiables"] == ["gbm", "ridge_contraint", "gbm_pool", "ridge_contraint_pool"]
    assert fc["cellules"]["min_aides_cellule"] == 10 and "dix aides" in d["cellule"]
    assert fc["modeles_dispositifs"]["seuil_alerte_annee_en_cours"] == 0.5


# ---------------------------------------------------------------------------------------------------------------
# Sécurité, vie privée, réseau
def test_widget_sans_reseau_ni_html_dynamique():
    interdits = [r"\bfetch\s*\(", r"XMLHttpRequest", r"WebSocket", r"sendBeacon", r"EventSource", r"\beval\s*\(", r"new\s+Function",
                 r"innerHTML", r"outerHTML", r"insertAdjacentHTML", r"document\.write", r"new\s+Image\b", r"importScripts",
                 r"\.src\s*=", r"srcdoc", r"localStorage", r"document\.cookie", r"indexedDB"]
    for p in interdits:
        assert not re.search(p, JS), p
    urls = re.findall(r"https?://[^\s'\"`)]+", JS)
    assert set(urls) <= {NS_SVG}, urls


def test_css_sans_ressource_externe():
    assert "url(" not in CSS and "@import" not in CSS and "http" not in CSS


def test_seul_use_est_lu_sur_window_claude():
    assert set(re.findall(r"window\.claude\.(\w+)", JS)) == {"use"}
    assert not re.search(r"window\.claude\s*\[", JS)
    assert "sessionStorage" in JS
    for m in re.finditer(r"sessionStorage", JS):          # chaque accès est dans un try/catch
        avant = JS[max(0, m.start() - 120):m.start()]
        assert "try" in avant, avant


def test_ia_sur_action_de_l_utilisateur_sans_cache():
    assert "cache: false" in JS and "onText" in JS and "signal" in JS
    assert JS.count("demanderIA(") == 3                   # définition + deux appels (question, explication)
    assert "not_granted" in JS and "rate_limited" in JS
    assert "setInterval" not in JS


def test_aucune_url_externe_nouvelle_dans_les_pages(pages):
    strat, coll = pages
    lien = config.liens()["collecte"]
    ext = re.findall(r"""(?:src|href)=["'](https?://[^"']+)""", strat)
    assert all(u.startswith(("https://fonts.g", lien)) for u in ext), ext
    ext = re.findall(r"""(?:src|href)=["'](https?://[^"']+)""", coll)
    assert all(u.startswith("https://fonts.g") for u in ext), ext
    for html in pages:
        assert not re.search(r"<(script|link|img|iframe)[^>]+(src|href)=[\"']https?://(?!fonts\.g)", html)


def test_pas_de_suite_de_neuf_chiffres(pages):
    hache = re.compile(r"\b(?=[0-9a-f]*[a-f])[0-9a-f]{10,}\b")
    for html in pages:
        assert not NEUF.findall(hache.sub("", html))
    for texte in (JS, CSS, assistant.BASE.read_text(encoding="utf-8")):
        assert not NEUF.findall(texte)
    assert not re.search(r"\b[\w.-]+@[\w-]+\.\w+\b", assistant.BASE.read_text(encoding="utf-8"))   # aucune adresse, aucun nom


def test_fichiers_sans_balise_de_fermeture():
    for t in (JS, CSS):
        assert "</script" not in t.lower() and "</style" not in t.lower()
        assert not any(m in t for m in assistant.MARQUEURS)
