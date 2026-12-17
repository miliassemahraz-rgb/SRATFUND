"""Feuille de route 2027-2029, fiches de justification et chaînage (Task 10b et chaînage de la Task 13)."""
import json
import re
from datetime import date

import numpy as np
import pandas as pd
import pytest

import eustrat.runlog as runlog
from frstrat import mcda, run_strategie, strategie
from frstrat.justification import FicheRefusee, fiche, mention
from frstrat.mcda import promethee

H = (2027, 2028, 2029)
FAMILLES = ["innovation", "energie", "numerique", "recherche"]
SECTIONS, CATEGORIES = ["C", "G", "M", "J"], ["PME", "ETI"]
MENTION_DEBUT = "Prévision indicative ; fiabilité mesurée :"


@pytest.fixture(autouse=True)
def _runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(runlog, "ensure_dirs", lambda: (tmp_path / "runs").mkdir(exist_ok=True))


def _refs(n=16):
    return [{"id": f"d{i:02d}", "nom": f"Dispositif {i}", "famille": FAMILLES[i % 4]} for i in range(n)]


def _fd(refs, rng):
    """Prévisions par dispositif : d00 domine (forte croissance, gros montant), d15 s'effondre ; d14 non testé."""
    lignes = []
    for i, r in enumerate(refs):
        base = 1e9 if i == 0 else 1e6 * (1 + i)
        for k, h in enumerate(H):
            g = 0.8 if i == 0 else (-0.6 if i == 15 else float(rng.uniform(-0.2, 0.4)))
            c = base * (1 + g)
            lignes.append({"dispositif_id": r["id"], "horizon": h, "modele": "ridge_contraint", "montant_central": c,
                           "montant_bas": c * 0.6, "montant_haut": c * 1.5, "croissance": g,
                           "croissance_reference": g - 0.05,          # niveau de référence distinct du dernier montant
                           "tendance": "forte baisse" if g < -0.3 else ("hausse" if g > 0.1 else "stable"),
                           "teste": i != 14, "top_variables": ["n_annees (+0.10)"], "version_collecte": "2026-S51"})
    lignes.append({**lignes[0], "dispositif_id": "autre:ademe"})
    return pd.DataFrame(lignes)


def _fc(rng):
    lignes = []
    for f in FAMILLES + ["autre"]:
        for s in SECTIONS + ["inconnue"]:
            for k in CATEGORIES + ["inconnue"]:
                for h in ("prochains_6_mois", "2027", "2028", "2029"):
                    inconnu = "inconnue" in (s, k)
                    lignes.append({"famille": f, "section_naf": s, "categorie": k, "horizon": h,
                                   "p_hausse": float(rng.uniform(0.3, 0.8)), "p_hausse_bas": 0.2, "p_hausse_haut": 0.9,
                                   "suggestion": "Probable", "recommandable": not inconnu,
                                   "n_aides_historique": int(rng.integers(5, 100)),
                                   "montant_derniere_annee_eur": float(rng.uniform(1e5, 5e6))})
    return pd.DataFrame(lignes)


def _acc(refs, rng):
    d = pd.DataFrame({"indice": rng.uniform(0.1, 0.9, len(refs)), "concentration_top10": rng.uniform(0.2, 0.9, len(refs)),
                      "ticket": rng.uniform(1e4, 5e5, len(refs))}, index=pd.Index([r["id"] for r in refs], name="dispositif_id"))
    d.iloc[0] = [0.99, 0.05, 1e6]                      # d00 domine sur tous les critères
    return d


def _prof_acc(rng):
    idx = pd.MultiIndex.from_product([SECTIONS, CATEGORIES], names=["section_naf", "categorie"])
    return pd.DataFrame({"indice": rng.uniform(0.1, 0.9, len(idx)), "part_primo": rng.uniform(0.05, 0.5, len(idx))}, index=idx)


def _faap(refs, rng):
    lignes = []
    for j in range(14):
        for h in H:
            lignes.append({"serie": f"FIN|appel {j}", "financeur": "FIN", "titre": f"Appel {j}", "famille": "innovation",
                           "origine": "catalogue" if j % 3 else "deduite", "source": "aap_x",
                           "dispositif_id": refs[j]["id"] if j % 2 else pd.NA, "annee": h,
                           "p_nouvelle_edition": 0.95 if j == 0 else float(rng.uniform(0.2, 0.8)),
                           "fenetre_ouverture": "mars à mai", "ouverture_mois_median": 3.0 + j % 6,
                           "ouverture_mois_q1": 2.0 + j % 6, "ouverture_mois_q3": 4.0 + j % 6,
                           "enveloppe_prevue": 1e6 * (1 + j), "enveloppe_bas": 5e5 * (1 + j), "enveloppe_haut": 2e6 * (1 + j),
                           "croissance_dispositif": float(rng.uniform(-0.2, 0.3)), "teste": j != 13, "modele": "logit",
                           "n_editions": 3 + j % 3, "annee_derniere_edition": 2026, "version_collecte": "2026-S51"})
    return pd.DataFrame(lignes)


def _modeles():
    ch = {"retenu": "ridge_contraint", "metrique": "mase", "valeur": 0.89, "reference": "persistance",
          "valeur_reference": 1.03, "bat_reference": True, "raison": "ridge_contraint bat la persistance (0.89 contre 1.03)"}
    md = {"choix": ch, "candidats": {"ridge_contraint": {"moyenne": {"mdape": 0.5, "mase": 0.89, "couverture": 0.7}}},
          "version_collecte": "2026-S51"}
    chc = {"retenu": "gbm_clf", "metrique": "brier", "valeur": 0.2, "reference": "frequence", "valeur_reference": 0.28,
           "bat_reference": True, "raison": "gbm_clf bat la fréquence sur le Brier"}
    mc = {"version_collecte": "2026-S51", "cibles": {"y_hausse": {"choix": chc, "candidats": {"gbm_clf": {"metriques": {"auc": 0.58}}},
                                                                    "importance_permutation_gbm": [{"variable": "m_l0", "baisse_auc": 0.05}]}}}
    cha = {"retenu": "logit", "metrique": "brier", "valeur": 0.15, "reference": "frequence", "valeur_reference": 0.43,
           "bat_reference": True, "raison": "logit bat la fréquence sur le Brier"}
    ma = {"choix": cha, "choix_par_origine": {"catalogue": cha, "deduite": {**cha, "retenu": "frequence", "valeur": 0.04}}}
    return md, mc, ma


MANIFEST = {"version": "2026-S51", "date": "2026-12-14", "statut": "complete",
            "sources": {"ademe": {"statut": "ok", "lignes": 10, "sha256_brut": "ab" * 32},
                        "aap_eu": {"statut": "ok", "lignes": 5, "sha256_brut": "cd" * 32}}}


def _chaine(avec_aap=True, tirages=60, modifier_fd=None):
    """Chaîne multicritère complète sur données factices ; renvoie (feuille, justifications, res, contexte, options)."""
    rng = np.random.default_rng(7)
    refs = _refs()
    fd, fc, acc = _fd(refs, rng), _fc(rng), _acc(refs, rng)
    if modifier_fd is not None:
        fd = modifier_fd(fd)
    md, mc, ma = _modeles()
    cfg = mcda.charger_config()
    cfg["robustesse"] = {**cfg["robustesse"], "tirages": tirages}
    w, _ = strategie.poids_ahp(cfg)
    crit_p, w_p = strategie.criteres_profil(cfg)
    ref = date(2026, 12, 14)
    options = {"dispositif": strategie.options_dispositifs(fd, fc, acc, refs, run_strategie.fiabilite_dispositifs(md)),
               "profil": strategie.options_profils(fc, _prof_acc(rng))}
    if avec_aap:
        options["aap"] = strategie.options_aap(_faap(refs, rng), acc, ma, ref)
    scen = fd.assign(scenario_id="central")
    pire = fd.assign(scenario_id="ralentissement", montant_central=fd["montant_central"][::-1].to_numpy(),
                     croissance=fd["croissance"][::-1].to_numpy())
    res = strategie.mcda_complet(options, cfg["criteres"], w, crit_p, w_p, cfg, pd.concat([scen, pire], ignore_index=True))
    ment = strategie.mentions(md, mc, ma if avec_aap else None)
    m = res["mcda"]
    m["mention"] = m["type"].map(ment)
    act = pd.DataFrame([{"niveau": "section", "code": s, "libelle": f"Section {s}", "horizon": str(h), "p_hausse": 0.6,
                         "p_hausse_bas": 0.4, "p_hausse_haut": 0.8, "suggestion": "Probable", "recommandable": True,
                         "rang_recommande": float(i + 1), "montant_derniere_annee_eur": 1e6}
                        for h in H for i, s in enumerate(SECTIONS)])
    ctx = strategie.contexte("2026-S51", MANIFEST, {"dispositifs": md, "cellules": mc, "aap": ma if avec_aap else None},
                             res, fd, cfg["criteres"] + [strategie.CRITERE_PRIMO], 2025)
    just = strategie.justifier(ctx, act)
    feuille = strategie.feuille_de_route(m, res["robustesse"], act, avec_aap, ment, 2025, {})
    return feuille, just, res, ctx, options


@pytest.fixture(scope="module")
def chaine():
    return _chaine()


def test_every_item_has_justification(chaine):
    feuille, just, res, _, _ = chaine
    ids = feuille["fiche_id"].dropna()
    assert len(ids) > 30
    assert set(ids) <= set(just)
    # toute option classée a aussi sa fiche, avec version de collecte, fiabilité et hypothèses
    for _, x in res["mcda"].iterrows():
        f = just[f"{x['type']}|{x['option_id']}|{int(x['horizon'])}"]
        assert f["version_collecte"] == "2026-S51"
        assert f["fiabilite"]["metrique"] and f["fiabilite"]["valeur"] is not None
        assert f["hypotheses"] and f["sources"] and f["modele"]["nom"]
    assert json.dumps(just, default=str)          # sérialisable


def test_roadmap_years(chaine):
    feuille = chaine[0]
    assert sorted(feuille["annee"].unique()) == [2027, 2028, 2029]
    for h in H:
        rubriques = set(feuille[feuille["annee"] == h]["rubrique"])
        assert {"priorite", "aap", "activite", "profil", "eviter"} <= rubriques
    prio = feuille[(feuille["annee"] == 2027) & (feuille["rubrique"] == "priorite")]
    assert prio["element_id"].iloc[0] == "d00"       # le dispositif qui domine est la première priorité
    assert prio["robustesse"].isin(["robuste", "non robuste"]).all() and len(prio) <= 10 and prio.iloc[0]["robustesse"] == "robuste"
    # le dispositif qui s'effondre (tendance baisse, testé) est à éviter et jamais prioritaire
    assert "d15" in set(feuille[(feuille["annee"] == 2027) & (feuille["rubrique"] == "eviter")]["element_id"])
    assert "d15" not in set(prio["element_id"])


def test_label_present(chaine):
    feuille, just, res, _, _ = chaine
    avec_fiche = feuille[feuille["fiche_id"].notna()]
    assert avec_fiche["mention"].str.startswith(MENTION_DEBUT).all()
    assert avec_fiche["mention"].str.contains("un score n'établit pas de lien de cause à effet").all()
    assert avec_fiche["mention"].str.contains("non contrôlée par des experts humains").all()
    assert res["mcda"]["mention"].str.startswith(MENTION_DEBUT).all()
    assert all(f["mention"].startswith(MENTION_DEBUT) and "non contrôlée par des experts humains" in f["mention"]
               for f in just.values())


def test_contributions_somme_phi(chaine):
    # (1) sur un tableau aléatoire avec valeurs manquantes
    rng = np.random.default_rng(3)
    X = rng.random((12, 5))
    X[rng.random(X.shape) < 0.2] = np.nan
    w = rng.dirichlet(np.ones(5))
    sens = np.array([1, 1, -1, 1, -1])
    q, p = promethee.seuils_defaut(X)
    k = strategie.contributions(X, w, sens, q, p)
    assert np.allclose(k.sum(axis=1), promethee.classer(X, w, sens, q, p)["phi"])
    # (2) sur le classement publié : la somme des colonnes k_Cx est le φ net
    m = chaine[2]["mcda"]
    ks = [c for c in m.columns if c.startswith("k_")]
    assert np.allclose(m[ks].sum(axis=1, skipna=True), m["phi"])
    # (3) dans la fiche
    f = chaine[1]["dispositif|d00|2027"]["contributions"]
    assert f["somme_contributions"] == pytest.approx(f["phi"])
    assert sum(c["contribution"] for c in f["criteres"]) == pytest.approx(f["phi"])
    assert all(c["poids"] is not None and c["poids"] > 0 for c in f["criteres"])


def test_profils_inconnus_exclus(chaine):
    prof = chaine[2]["mcda"]
    prof = prof[prof["type"] == "profil"]
    assert len(prof) == len(SECTIONS) * len(CATEGORIES) * 3
    assert not prof["option_id"].str.contains("inconnue").any()
    # le critère de primo-bénéficiaires est classé avec C2, C3, C4
    assert {"C2", "C3", "C4", "C9"} <= set(prof.columns) and prof["C9"].notna().all()
    # une cellule non recommandable n'entre pas dans les profils
    fc = _fc(np.random.default_rng(1))
    fc.loc[(fc["section_naf"] == "C") & (fc["categorie"] == "PME"), "recommandable"] = False
    o = strategie.options_profils(fc, _prof_acc(np.random.default_rng(1)))
    assert "C|PME" not in set(o["option_id"])


def test_aap_absent_section_en_attente():
    feuille, just, res, _, _ = _chaine(avec_aap=False)
    aap = feuille[feuille["rubrique"] == "aap"]
    assert sorted(aap["annee"]) == [2027, 2028, 2029]
    assert aap["detail"].str.contains("en attente de collecte").all()
    assert aap["fiche_id"].isna().all() and aap["libelle"].str.contains("en attente de collecte").all()
    assert not (res["mcda"]["type"] == "aap").any()
    assert not any(k.startswith("aap|") for k in just)
    assert (feuille[feuille["rubrique"] == "priorite"]).shape[0] > 0       # le reste de la feuille de route est servi


def test_aap_absent_pas_de_table(monkeypatch, tmp_path):
    def absent(*a, **k):
        raise FileNotFoundError("aap.parquet")
    monkeypatch.setattr(run_strategie.lecture, "load", absent)
    ctx = run_strategie.Contexte(version="2026-S51", processed=tmp_path, resultats=tmp_path)
    assert run_strategie.editions_aap(ctx) is None
    run_strategie._etape_aap(ctx)                  # n'écrit rien, ne lève pas
    assert ctx.notes["aap"] == "en attente de collecte" and not (tmp_path / "forecast_aap.parquet").exists()


def test_exclusions_dispositifs(chaine):
    d = chaine[4]["dispositif"]
    assert "d14" not in set(d["option_id"]) and "autre:ademe" not in set(d["option_id"])    # non testé, catch-all
    assert d["C8"].isna().all()                                                                # C8 sans objet
    a = chaine[4]["aap"]
    assert 13 not in [int(s.split()[-1]) for s in a["option_id"]]                              # appel non testé écarté
    assert a["C8"].between(0, 1).all() and a["C6"].between(0, 1).all()


def test_fiche_refusee_sans_version_ni_fiabilite(chaine):
    ctx = dict(chaine[3])
    e = {"type": "dispositif", "id": "d00", "horizon": 2027}
    assert fiche(e, ctx)["version_collecte"] == "2026-S51"
    with pytest.raises(FicheRefusee, match="version de collecte"):
        fiche(e, {**ctx, "version_collecte": None})
    with pytest.raises(FicheRefusee, match="fiabilité"):
        fiche(e, {**ctx, "modeles_dispositifs": {"choix": {"retenu": "x", "metrique": "mase", "valeur": float("nan")}}})
    with pytest.raises(FicheRefusee, match="fiabilité"):
        fiche({"type": "profil", "id": "C|PME", "horizon": 2027}, {**ctx, "modeles_cellules": {}})
    with pytest.raises(FicheRefusee):
        mention({"metrique": "mase", "valeur": None})


def test_quadrants():
    g = pd.Series([0.5, 0.5, -0.1, -0.1, np.nan], index=list("abcde"))
    a = pd.Series([0.9, 0.1, 0.9, 0.1, 0.5], index=list("abcde"))
    q = strategie.quadrants(g, a)
    assert list(q["action"][:4]) == ["prioriser", "préparer", "niche", "éviter"]
    assert pd.isna(q.loc["e", "action"])


def test_surveiller_ecart_de_rang(chaine):
    m = chaine[2]["mcda"]
    d = m[m["type"] == "dispositif"]
    assert d["ecart_rang_max"].notna().all() and (d["ecart_rang_max"] > strategie.SEUIL_ECART_RANG).any()
    sur = chaine[0][chaine[0]["rubrique"] == "surveiller"]
    assert len(sur) > 0 and sur["detail"].str.contains("scénario|non robuste").all()
    assert len(sur) <= strategie.LIMITES["surveiller"] * 3


def test_proximite():
    ref = date(2026, 12, 14)
    assert strategie.proximite(2027, 12, ref) == pytest.approx(1 - 12 / 36)
    assert strategie.proximite(2026, 12, ref) == 1.0
    assert strategie.proximite(2029, 12, ref) == 0.0
    assert np.isnan(strategie.proximite(2027, float("nan"), ref))


# ---------------------------------------------------------------------------------------------------------------
# Chaînage : CURRENT n'est mis à jour qu'en cas de réussite de toutes les étapes
def _patch_chaine(monkeypatch, resultats, echec=None):
    monkeypatch.setattr(run_strategie.lecture, "manifest", lambda version=None, base=None: MANIFEST)
    appels = []

    def ok(nom):
        def f(ctx):
            appels.append(nom)
            if nom == echec:
                raise RuntimeError("panne simulée")
            if nom == "mcda":
                ctx.provisoire.mkdir(parents=True, exist_ok=True)
                (ctx.provisoire / "meta.json").write_text(json.dumps({"version": ctx.version}), encoding="utf-8")
        return f
    monkeypatch.setattr(run_strategie, "ETAPES_FONCTIONS", {e: ok(e) for e in run_strategie.ETAPES})
    return appels


def test_strategy_failure_keeps_previous(tmp_path, monkeypatch, capsys):
    res = tmp_path / "fr"
    (res / "2026-S50").mkdir(parents=True)
    (res / "2026-S50" / "meta.json").write_text("{}", encoding="utf-8")
    (res / "CURRENT").write_text("2026-S50\n", encoding="utf-8")
    appels = _patch_chaine(monkeypatch, res, echec="scenarios")
    code = run_strategie.strategie_complete(resultats=res, processed=tmp_path / "p")
    assert code != 0
    assert (res / "CURRENT").read_text(encoding="utf-8").strip() == "2026-S50"
    assert (res / "2026-S50" / "meta.json").is_file() and not (res / "2026-S51").exists()
    assert not any(p.name.startswith(".2026-S51") for p in res.iterdir())              # dossier provisoire nettoyé
    assert appels == ["panel", "dispositifs", "cellules", "aap", "scenarios"]            # mcda jamais lancée
    err = capsys.readouterr().err
    assert "scenarios" in err and "CURRENT" in err and "panne simulée" in err
    # même échec à l'étape finale : rien n'est publié
    appels = _patch_chaine(monkeypatch, res, echec="mcda")
    assert run_strategie.strategie_complete(resultats=res, processed=tmp_path / "p") != 0
    assert (res / "CURRENT").read_text(encoding="utf-8").strip() == "2026-S50" and not (res / "2026-S51").exists()
    # succès : la version est publiée puis CURRENT mis à jour
    _patch_chaine(monkeypatch, res)
    assert run_strategie.strategie_complete(resultats=res, processed=tmp_path / "p") == 0
    assert (res / "CURRENT").read_text(encoding="utf-8").strip() == "2026-S51"
    assert (res / "2026-S51" / "meta.json").is_file() and (res / "2026-S50" / "meta.json").is_file()
    # une relance la même semaine remplace la version sans laisser de trace
    assert run_strategie.strategie_complete(["mcda"], resultats=res, processed=tmp_path / "p") == 0
    assert sorted(p.name for p in res.iterdir() if p.name.startswith(".")) == []


def test_etapes_inconnues_et_collecte_absente(tmp_path, monkeypatch, capsys):
    assert run_strategie.strategie_complete(["tableau"], resultats=tmp_path) == 2

    def pas_de_collecte(version=None, base=None):
        raise FileNotFoundError("aucune collecte")
    monkeypatch.setattr(run_strategie.lecture, "manifest", pas_de_collecte)
    (tmp_path / "CURRENT").write_text("2026-S50\n", encoding="utf-8")
    assert run_strategie.strategie_complete(resultats=tmp_path) == 1
    assert (tmp_path / "CURRENT").read_text(encoding="utf-8").strip() == "2026-S50"
    assert "aucune collecte" in capsys.readouterr().err


def test_commande_strategie_dans_main(monkeypatch):
    from frstrat import __main__ as cli
    vu = {}
    monkeypatch.setattr(run_strategie, "strategie_complete", lambda etapes, **kw: vu.update(etapes=etapes, **kw) or 0)
    assert cli.main(["strategie", "--etapes", "mcda", "--sans-deduites"]) == 0
    assert vu["etapes"] == ["mcda"] and vu["sans_deduites"] is True
    assert cli.main(["inconnue"]) == 2


def test_phrase_eviter_utilise_la_croissance_de_reference():
    # HF-71 : la tendance et le pourcentage de la phrase sont ceux du niveau de référence, pas C1 (vs année de base)
    feuille = _chaine()[0]
    e = feuille[(feuille["annee"] == 2027) & (feuille["rubrique"] == "eviter") & (feuille["element_id"] == "d15")]
    assert len(e) == 1
    detail = e.iloc[0]["detail"]
    assert "tendance « forte baisse »" in detail and "par rapport au niveau de référence du dispositif" in detail
    assert not re.search(r"par rapport à 20\d\d\)", detail)
    pct = re.search(r"\(([+\-−]\d+) % par rapport au niveau de référence", detail)
    assert pct is not None
    fd = _fd(_refs(), np.random.default_rng(7))
    assert abs(int(pct.group(1).replace("−", "-")) - 100 * (fd[(fd["dispositif_id"] == "d15")]["croissance_reference"].iloc[0])) <= 1


def test_a_eviter_suit_la_tendance_de_l_horizon():
    # d15 ne tombe en forte baisse qu'en 2029 : il n'est à éviter qu'en 2029 (tendance de l'horizon concerné)
    def mod(fd):
        fd = fd.copy()
        m = (fd["dispositif_id"] == "d15") & (fd["horizon"] < 2029)
        fd.loc[m, "tendance"] = "stable"
        return fd
    feuille = _chaine(modifier_fd=mod)[0]
    ev = {h: set(feuille[(feuille["annee"] == h) & (feuille["rubrique"] == "eviter")]["element_id"]) for h in H}
    assert "d15" not in ev[2027] and "d15" not in ev[2028] and "d15" in ev[2029]


def test_synthese_paliers_dispositifs_seulement():
    # HF-82 : noyau stable = palier A par année ; seuls les dispositifs sont synthétisés ; export JSON sérialisable
    rob = pd.DataFrame([
        {"type": "dispositif", "horizon": 2027, "option_id": "a", "p_top_k": 0.6, "p_top_20": 0.9, "p_top_40": 1.0, "palier": "A"},
        {"type": "dispositif", "horizon": 2027, "option_id": "b", "p_top_k": 0.1, "p_top_20": 0.4, "p_top_40": 0.8, "palier": "B"},
        {"type": "dispositif", "horizon": 2027, "option_id": "c", "p_top_k": 0.0, "p_top_20": 0.0, "p_top_40": 0.1, "palier": "C"},
        {"type": "aap", "horizon": 2027, "option_id": "x", "p_top_k": 0.9, "p_top_20": 1.0, "p_top_40": 1.0, "palier": "A"},
    ])
    m = pd.DataFrame([{"type": "dispositif", "horizon": 2027, "option_id": o, "libelle": o.upper(), "rang": r}
                      for o, r in (("a", 2), ("b", 15), ("c", 50))])
    cfg = {"robustesse": {"top_k": 10, "seuil_robuste": 0.7,
                          "paliers": {"statut": "proposé, à valider au jalon J3", "seuil": 0.7, "niveaux": {"A": 20, "B": 40}}}}
    s = strategie.synthese_paliers(rob, m, cfg)
    h = s["par_horizon"]["2027"]
    assert [x["id"] for x in h["A"]] == ["a"] and [x["id"] for x in h["B"]] == ["b"] and h["C"] == 1
    assert h["A"][0]["libelle"] == "A" and h["A"][0]["rang"] == 2 and h["A"][0]["p_top_k"] == 0.6
    assert s["statut"].startswith("proposé") and s["niveaux"] == {"A": 20, "B": 40}
    assert "top 10" in s["rappel"] and "règle" in s["rappel"]
    import json
    json.dumps(s)


def test_synthese_paliers_sans_colonne_palier():
    rob = pd.DataFrame([{"type": "dispositif", "horizon": 2027, "option_id": "a", "p_top_k": 0.6}])
    assert strategie.synthese_paliers(rob, pd.DataFrame(), {"robustesse": {}}) is None


def test_historique_dispositifs_montants_et_nombre_d_aides():
    aides = pd.DataFrame({"dispositif_id": ["a", "a", "a", "b", "b", None],
                          "annee": [2021, 2021, 2022, 2021, 2030, 2021],
                          "montant_eur": [100.0, 50.0, 70.0, np.nan, 9.0, 5.0]})
    h = strategie.historique_dispositifs(aides, range(2021, 2023))
    assert list(h.columns) == ["dispositif_id", "annee", "montant_eur", "n_aides"]
    a21 = h[(h["dispositif_id"] == "a") & (h["annee"] == 2021)].iloc[0]
    assert a21["montant_eur"] == 150.0 and a21["n_aides"] == 2
    b21 = h[(h["dispositif_id"] == "b") & (h["annee"] == 2021)].iloc[0]
    assert b21["n_aides"] == 1 and b21["montant_eur"] == 0.0           # aide sans montant : comptée, 0 €
    assert not ((h["annee"] > 2022) | h["dispositif_id"].isna()).any()
