"""Exports Excel et CSV (cahier des charges § 6.3) : liens appariés avec scores, catégories, confiance, citations,
identifiants ; plus les tables de référence (appels, entreprises, couverture, priorités).

Seules les tables effectivement produites sont exportées ; l'onglet « Lisez-moi » dit ce qui manque et pourquoi.
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd

from .config import PROCESSED, RESULTS, settings
from .forecast.coverage import COL_COUVERTURE

SHEETS = [
    # (onglet, source, colonnes {colonne: en-tête})
    ("Liens priorité-appel", "q1_links", {
        "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité", "domain_fr": "Domaine",
        "topic_id": "Appel (topic)", "call_id": "Appel (call)", "programme": "Programme", "title": "Titre de l'appel",
        "opening_date": "Ouverture", "score": "Score", "category": "Catégorie", "confidence": "Confiance",
        "priority_quote": "Citation de la Commission", "priority_source": "Source de la citation",
        "call_quote": "Citation de l'appel", "call_quote_verified": "Citation vérifiée", "url": "Lien de l'appel"}),
    ("Priorités", "priorities", {
        "priority_id": "Priorité", "domain_fr": "Domaine", "name_fr": "Nom", "name_en": "Nom (anglais)",
        "description_en": "Description (anglais)", "n_commitments": "Engagements", "n_documents": "Documents",
        "first_declared": "Première mention"}),
    ("Appels", "calls", {
        "topic_id": "Appel (topic)", "call_id": "Appel (call)", "programme": "Programme", "title": "Titre",
        "window": "Période", "opening_date": "Ouverture", "deadline_date": "Clôture",
        "budget_eur": "Budget indicatif (€)", "budget_shared": "Part d'une enveloppe commune",
        "has_text": "Texte disponible", "url": "Lien"}),
    ("Entreprises", "companies", {
        "pic": "PIC", "name": "Entreprise", "country": "Pays", "sme": "PME", "n_projects": "Projets",
        "eu_contribution_eur": "Contribution UE (€)"}),
    ("Liens priorité-projet (Q2)", "q2:activity_links", {
        "project_id": "Projet", "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité",
        "domain_fr": "Domaine", "score": "Score", "category": "Catégorie", "confidence": "Confiance",
        "justification": "Justification", "project_quote": "Citation du projet",
        "project_quote_verified": "Citation vérifiée", "priority_quote": "Citation de la Commission",
        "priority_doc_url": "Source de la citation"}),
    ("Projets (Q2)", "q2:projects_summary", {
        "project_id": "Projet", "acronym": "Acronyme", "title": "Titre", "programme": "Programme",
        "topic_id": "Appel (topic)", "signature_date": "Signature", "eu_contribution_eur": "Contribution UE (€)",
        "status": "Statut appel / activité", "call_priorities": "Priorités de l'appel",
        "activity_priorities": "Priorités de l'activité", "shared_priorities": "Priorités communes",
        "call_source": "Source du signal appel", "url": "Lien"}),
    ("Entreprises (Q2)", "q2:companies_summary", {
        "pic": "PIC", "name": "Entreprise", "country": "Pays", "sme": "PME", "n_projects": "Projets",
        "eu_contribution_eur": "Contribution UE (€)", "share_activity_aligned": "Part alignée (activité)",
        "share_concordant": "Part concordante", "profile": "Profil dominant"}),
    ("Entreprise × priorité (Q2)", "q2:company_priorities", {
        "pic": "PIC", "name": "Entreprise", "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité",
        "signal": "Signal", "eur": "Montant attribué (€)", "n_projects": "Projets"}),
    ("Appels d'origine (Q2)", "q2:origin_links", {
        "topic_id": "Appel (topic)", "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité",
        "score": "Score", "category": "Catégorie", "confidence": "Confiance", "call_quote": "Citation de l'appel",
        "url": "Source du texte"}),
    ("Couverture", "coverage", None),
    # J6 : prévisions (aucun nom d'entreprise, seulement des parts et des comptes par segment)
    ("Prévisions priorités", "prev:priorites", {
        "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité", "horizon": "Horizon", "rang": "Rang",
        "tendance": "Position", "confiance": "Confiance", "budget_actuel": "Aides des 12 derniers mois (€)",
        "budget_bas": "Aides par an, bas (€)",
        "budget_central": "Aides par an, central (€)", "budget_haut": "Aides par an, haut (€)", "modele": "Modèle",
        "teste": "Testé sur le passé", "groupe": "Groupe (financée ou non)",
        "appels_annee_suivante_publies": "Appels de l'an prochain publiés",
        "couverture_priorite": COL_COUVERTURE,
        "part_reference_naive": "Part estimée par la tendance passée", "non_classee": "Non classée",
        "remarque": "Remarque", "signaux_principaux": "Signaux principaux"}),
    ("Prévisions segments", "prev:segments", {
        "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité", "segment": "Segment",
        "part_contribution": "Part de la contribution", "part_projets": "Part des projets",
        "n_entreprises": "Entreprises", "concentration_top10": "Part des 10 premières",
        "part_nouveaux": "Part de nouveaux entrants", "part_concordant": "Part concordante"}),
    ("Prévisions opportunités", "prev:opportunites", {
        "horizon": "Horizon", "segment": "Segment", "priority_id": "Priorité", "priority_name_fr": "Nom de la priorité",
        "quadrant": "Quadrant", "score": "Score", "accessibilite": "Accessibilité",
        "appels_programmes": "Appels programmés 2027-2028"}),
    ("Prévisions fiabilité", "prev:fiabilite", None),
    ("Prévisions avertissements", "prev:avertissements", None),
    ("Causalité", "prev:causalite", None),             # H-38 : effets moyens par délai, jamais par priorité
]

WIDTHS = {"Citation du projet": 70, "Justification": 50, "Priorités de l'appel": 30,
          "Priorités de l'activité": 30, "Citation de la Commission": 70, "Citation de l'appel": 70, "Titre de l'appel": 50, "Titre": 60,
          "Description (anglais)": 70, "Nom": 45, "Nom de la priorité": 40, "Entreprise": 45, "Lien": 30,
          "Lien de l'appel": 30, "Délai (années)": 26, "Statut": 70}


def _version() -> str | None:
    from .app.data import _version as v
    return v()


def _load(name: str) -> pd.DataFrame:
    if name == "q1_links":
        p = RESULTS / "q1" / str(_version()) / "links.parquet"
        return pd.read_parquet(p) if p.exists() else pd.DataFrame()
    if name.startswith("q2:"):
        d = RESULTS / "q2" / str(_version())
        p = d / "origin" / "links.parquet" if name == "q2:origin_links" else d / f"{name[3:]}.parquet"
        if not p.exists():
            return pd.DataFrame()
        df = pd.read_parquet(p)
        for c in df.columns:                      # listes de priorités -> texte
            if df[c].map(lambda x: hasattr(x, "__len__") and not isinstance(x, str)).any():
                df[c] = df[c].map(lambda x: "; ".join(x) if x is not None and not isinstance(x, str) else x)
        if name == "q2:company_priorities":
            from .app.data import taxonomy
            pm = {p["priority_id"]: p["name_fr"] for p in taxonomy()["priorities"]}
            comp = pd.read_parquet(d / "companies_summary.parquet")[["pic", "name"]]
            df = df.merge(comp, on="pic", how="left").assign(priority_name_fr=lambda x: x.priority_id.map(pm))
        if "pic" in df.columns and "name" in df.columns:
            from .matching.persons import mask
            df = mask(df)
        return df
    if name.startswith("prev:"):
        return _forecast(name[5:])
    if name == "priorities":
        from .app.data import taxonomy
        tax = taxonomy()
        return pd.DataFrame(tax["priorities"]).assign(statut=tax["status"]) if tax else pd.DataFrame()
    p = PROCESSED / f"{name}.parquet"
    df = pd.read_parquet(p) if p.exists() else pd.DataFrame()
    if "pic" in df.columns and "name" in df.columns:   # H-22 : pas de nom de personne physique
        from .matching.persons import mask
        df = mask(df)
    return df


HIDDEN_COLS = ["tendance", "confiance", "remarque", "croissance", "budget_bas", "budget_central", "budget_haut",
               "score_variante_causale"]


def _trends_shown(d) -> bool:
    """Drapeau du test sur le passé (meta de la version, sinon backtest.json) ; absent = tendances masquées."""
    for p in (d / "meta.json", RESULTS / "forecast" / "backtest.json"):
        if p.exists():
            v = json.loads(p.read_text(encoding="utf-8")).get("tendances_affichees")
            if v is not None:
                return bool(v)
    return False


def _warnings(d) -> pd.DataFrame:
    """Avertissements de la prévision (meta.json de la version) : couverture de l'année suivante par des appels
    publiés face aux plis testés, moyen terme recopié du court terme (C), causalité."""
    p = d / "meta.json"
    if not p.exists():
        return pd.DataFrame()
    from .forecast.coverage import coverage_lines
    meta = json.loads(p.read_text(encoding="utf-8"))
    lines = coverage_lines(meta["couverture_annee_suivante"]) if meta.get("couverture_annee_suivante") else []
    if meta.get("mention_moyen_terme"):
        mm = meta["mention_moyen_terme"]
        lines.append("Moyen terme 2028-2034 : " + mm + ".")
    if meta.get("mention_exploratoire"):
        lines.append(f"Mention obligatoire : {meta['mention_exploratoire']}.")
    from .forecast.causalite import MENTION_SCORE_VARIANTE
    from .forecast.causalite_variante import SUFFIXE
    lines.append(MENTION_SCORE_VARIANTE if str(meta.get("modele", "")).endswith(SUFFIXE) else
                 "Un score de prévision n'établit pas de lien de cause à effet ; sa fiabilité n'a pas été vérifiée "
                 "par des humains.")
    return pd.DataFrame({"Avertissement": lines})


def _forecast_mention() -> str:
    """Ligne de mention renforcée (couverture de production sous tous les cas testés), vide sinon ; elle figure en tête
    des feuilles des prévisions de priorités et d'opportunités."""
    d = RESULTS / "forecast" / str(_version())
    p = d / "meta.json"
    if not p.exists() or not _trends_shown(d):      # comme la page : pas de mention quand les tendances sont masquées
        return ""
    from .forecast.coverage import below_all_folds_line
    cm = json.loads(p.read_text(encoding="utf-8")).get("couverture_annee_suivante")
    return below_all_folds_line(cm) if cm else ""


def _causal(d) -> pd.DataFrame:
    """Feuille « Causalité » (H-38) : une ligne par délai, puis effet moyen après, décision, placebos, contrôle et
    variante ; vide sans résultat. Une valeur absente s'écrit « non estimable », jamais 0."""
    p = d / "causalite.json"
    c = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    if not c.get("delais"):
        return pd.DataFrame()
    from .forecast.causalite import INSUFFISANT, MENTION_CAUSALE, NON_ESTIMABLE
    from .forecast.causalite_run import ESTIME, HEADERS_DELAIS, site_texts
    from .report.facts import fnum
    value = lambda x: NON_ESTIMABLE if x is None else x
    rows = [{**{k: value(r[k]) for k in HEADERS_DELAIS if k != "mention"}} for r in c["delais"]]
    after = c["effet_apres"]
    rows.append({"delai": "Effet moyen après", **{k: value(after[k]) for k in ("effet", "bas", "haut", "n_traites")},
                 "statut": NON_ESTIMABLE if after["effet"] is None else ESTIME})
    share = c["placebos"]["p"]
    variant = c["variante"]
    texts = {r["bloc"]: r["texte"] for r in site_texts(c)}
    for label, status in (
            ("Décision", c["decision"]["texte"]),
            ("Part des placebos", "non testé" if c["decision"]["decision"] == INSUFFISANT
             else NON_ESTIMABLE if share is None else fnum(share, 3)),
            ("Contrôle à effets fixes", texts["controle"]),             # porte MENTION_CONTROLE
            ("Variante", "adoptée" if variant["adoptee"]
             else "calculée, non adoptée" if variant.get("calculee") else "non calculée")):
        rows.append({"delai": label, "statut": status})
    df = pd.DataFrame(rows, columns=list(HEADERS_DELAIS), dtype=object).assign(mention=MENTION_CAUSALE)
    return df.rename(columns=HEADERS_DELAIS)


def _forecast(name: str) -> pd.DataFrame:
    d = RESULTS / "forecast" / str(_version())
    if name == "avertissements":
        return _warnings(d)
    if name == "causalite":
        return _causal(d)
    if name == "fiabilite":
        p = RESULTS / "forecast" / "backtest.json"
        if not p.exists() or not d.exists():
            return pd.DataFrame()
        bt = json.loads(p.read_text(encoding="utf-8"))
        folds = [(pl.get("cible", int(o) + 1), "validation hors pli", pl) for o, pl in bt.get("plis", {}).items()]
        folds.append((2026, "mesure", bt["mesure_2026"]))
        ch = bt.get("choix_du_modele") or {}
        if ch.get("moyennes"):        # moyennes hors pli des plis communs : choix du modèle et condition de H-33
            folds.append((", ".join(str(o + 1) for o in ch.get("plis", [])), "moyenne hors pli (choix et condition)",
                          {"modeles": ch["moyennes"], "references": ch.get("references") or {}}))
        rows = [{"Modèle ou référence": m, "Type": typ, "Cible": an, "Usage": usage, "Métrique": k, "Valeur": v,
                 "Retenu": m == bt["modele_retenu"], "Tendances affichées": bool(bt.get("tendances_affichees")),
                 "Mention": bt.get("mention_exploratoire") or ""}
                for an, usage, pl in folds for typ, grp in (("modèle", "modeles"), ("référence", "references"))
                for m, ms in pl.get(grp, {}).items() for k, v in ms.items()]
        from .forecast.causalite_variante import base_model
        from .forecast.coverage import MENTION_J7
        for r in rows:
            if base_model(r["Modèle ou référence"]) in ("R", "R-stab"):
                r["Mention"] = " ; ".join(x for x in (r["Mention"], MENTION_J7) if x)
        adop = bt.get("adoption_R")
        if adop:
            verdict = "adopté" if adop.get("applique") else ("réussi, non appliqué" if adop.get("adopte") else "non adopté")
            rows.append({"Modèle ou référence": "adoption de R", "Type": "verdict", "Cible": "",
                         "Usage": "règle d'adoption", "Métrique": "verdict", "Valeur": verdict,
                         "Retenu": base_model(bt["modele_retenu"]) == "R", "Tendances affichées": bool(bt.get("tendances_affichees")),
                         "Mention": MENTION_J7})
        return pd.DataFrame(rows)
    f = {"priorites": "forecast", "segments": "segments", "opportunites": "opportunities"}[name]
    p = d / f"{f}.parquet"
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_parquet(p)
    if name == "priorites" and not _trends_shown(d):
        df = df.drop(columns=[c for c in HIDDEN_COLS if c in df.columns])
    elif name == "priorites" and "appels_annee_suivante_publies" in df:
        from .forecast.coverage import position_remark, trend_label
        kap = df["couverture_priorite"] if "couverture_priorite" in df else pd.Series(None, index=df.index, dtype=float)
        mod = df["modele"] if "modele" in df else pd.Series("C", index=df.index)
        pub = df.appels_annee_suivante_publies
        df["remarque"] = [position_remark(k, m, t, p) for k, m, t, p in zip(kap, mod, df.tendance, pub)]
        df["tendance"] = [trend_label(t, p, k, m) for t, p, k, m in zip(df.tendance, pub, kap, mod)]
    from .app.data import taxonomy
    tax = taxonomy()
    if tax:
        df["priority_name_fr"] = df.priority_id.map({x["priority_id"]: x["name_fr"] for x in tax["priorities"]})
    return df


def _frame(src: pd.DataFrame, cols: dict | None) -> pd.DataFrame:
    if src.empty or cols is None:
        return src
    keep = [c for c in cols if c in src.columns]
    return src[keep].rename(columns=cols)


def build(out_dir=None) -> dict:
    out_dir = out_dir or RESULTS / "exports" / date.today().isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    frames, missing, notes = {}, [], {}
    for sheet, src, cols in SHEETS:
        df = _frame(_load(src), cols)
        if df.empty:
            missing.append(sheet)
            continue
        frames[sheet] = df
        if src in ("prev:priorites", "prev:opportunites") and _forecast_mention():
            notes[sheet] = _forecast_mention()
        df.to_csv(out_dir / f"{src.replace(':', '_')}.csv", index=False, encoding="utf-8-sig")
    readme = _readme(frames, missing)
    xlsx = out_dir / f"eu-strat_{date.today().isoformat()}.xlsx"
    with pd.ExcelWriter(xlsx, engine="openpyxl") as w:
        readme.to_excel(w, sheet_name="Lisez-moi", index=False, header=False)
        for sheet, df in frames.items():
            df.to_excel(w, sheet_name=sheet, index=False, startrow=1 if sheet in notes else 0)
            if sheet in notes:
                w.sheets[sheet].cell(row=1, column=1, value=notes[sheet])
        _format(w.book, notes)
    return {"xlsx": xlsx, "sheets": list(frames), "missing": missing}


def _readme(frames: dict, missing: list) -> pd.DataFrame:
    s = settings()
    lines = [
        ["eu-strat : stratégie de la Commission et financements européens"],
        [f"Export du {date.today().isoformat()}. Période étudiée : {s['period']['start']} au {s['period']['end']} ; "
         f"appels 2023 = groupe témoin."],
        [""],
        ["Onglets"],
        *[[f"{k} : {len(v)} lignes"] for k, v in frames.items()],
        *[[f"{k} : pas encore produit (étape du pipeline non exécutée ou non validée)"] for k in missing],
        [""],
        ["À lire avant d'utiliser les chiffres"],
        ["Un score élevé n'établit pas une causalité : il indique qu'un appel reprend une priorité déclarée, pas que la "
         "priorité a causé l'appel."],
        ["La validation est automatique (choix du commanditaire) : la fiabilité réelle des liens n'est pas mesurée par "
         "un échantillon manuel. La colonne « Confiance » combine stabilité, accord des signaux et qualité des citations."],
        ["Budgets : quand plusieurs appels partagent une enveloppe commune, la colonne budget donne une part égale "
         "(estimation) ; additionner cette colonne donne le bon total uniquement pour un ensemble complet d'appels de "
         "l'enveloppe (H-19)."],
        ["Hypothèses et décisions : docs/HYPOTHESES.md et docs/DECISIONS.md du dépôt."],
        [f"Seuils de catégorie : décliné ≥ {s['verdicts']['declined']}, partiel ≥ {s['verdicts']['partial']}."],
    ]
    return pd.DataFrame(lines)


def _format(book, notes: dict | None = None):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    head = PatternFill("solid", fgColor="E3E8F6")
    for ws in book.worksheets:
        if ws.title == "Lisez-moi":
            ws.column_dimensions["A"].width = 120
            for r in ws.iter_rows():
                r[0].alignment = Alignment(wrap_text=True, vertical="top")
            for row in (1, 4):
                ws.cell(row=row, column=1).font = Font(bold=True, size=13 if row == 1 else 11)
            for row in range(1, ws.max_row + 1):
                if ws.cell(row=row, column=1).value == "À lire avant d'utiliser les chiffres":
                    ws.cell(row=row, column=1).font = Font(bold=True)
            continue
        h = 2 if ws.title in (notes or {}) else 1       # ligne d'en-tête (la ligne 1 porte la mention)
        if h == 2:
            ws.cell(row=1, column=1).font = Font(bold=True)
        ws.freeze_panes = f"A{h + 1}"
        ws.auto_filter.ref = f"A{h}:{get_column_letter(ws.max_column)}{ws.max_row}"
        for i, c in enumerate(ws[h], start=1):
            c.font = Font(bold=True)
            c.fill = head
            c.alignment = Alignment(wrap_text=True, vertical="top")
            name = str(c.value)
            ws.column_dimensions[get_column_letter(i)].width = WIDTHS.get(name, max(12, min(28, len(name) + 4)))
            wrap = name in WIDTHS
            fmt = "#,##0" if "(€)" in name else ("0.00" if name in ("Score", "Confiance") else None)
            for cell in ws.iter_cols(min_col=i, max_col=i, min_row=h + 1):
                for x in cell:
                    if fmt:
                        x.number_format = fmt
                    if wrap:
                        x.alignment = Alignment(wrap_text=True, vertical="top")
