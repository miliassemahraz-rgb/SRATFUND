"""Couverture de l'année suivante par des appels déjà publiés (correctif de la relecture finale de J6).

Le candidat C (prog_suivante seule) classe les priorités par les appels connus de l'année suivante. Sa performance
passée suit la part de l'année suivante déjà programmée à l'origine ; cette part est calculée ici en production
(signals.next_year_coverage) et comparée à celle des plis testés (lue dans backtest.json, avec la corrélation de C
par pli). Le texte de l'avertissement (page, export) est écrit ici ; la note le reprend avec des faits tracés.
"""
from __future__ import annotations

PROG_NAMES = {"HORIZON": "Horizon Europe", "DIGITAL": "Europe numérique", "LIFE": "LIFE",
              "INNOVFUND": "Fonds pour l'innovation", "EDF": "FED", "EDIP": "EDIP", "EDIRPA": "EDIRPA"}
MEDIUM_COPY = ("avec ce modèle, le classement 2028-2034 reprend celui de 2027-2028 ; la proposition de budget "
               "2028-2034 n'y entre pas")
GROUP_NEW = "nouvelle priorité programmée"
SEUIL_COUVERTURE = 0.5                 # J7 : κ_i strictement inférieur → remarque de couverture (C) ou de tendance (R)
NON_CLASSEE = "non classée : programme sans appels publiés pour l'an prochain"   # plus produite (amendement 13/12)
MENTION_TENDANCE = "position estimée en partie par la tendance passée"
COL_COUVERTURE = "Couverture de l'an prochain des programmes financeurs"   # κ_i (renommage du 14/12/2026)
REMARQUE_COUVERTURE_C = "programmes financeurs : appels de l'an prochain en majorité non publiés"   # modèle C, κ_i < 0,5
MENTION_J7 = "test exploratoire : le pli 2025 était connu quand R a été conçu"   # = backtest.MENTION_J7
HORS_PREVISION = "hors prévision"      # D4 : sans aide ni appel programmé, jamais « priorité d'action »
# Libellés affichés (page, tableau de bord, note, export) : la valeur stockée `tendance` est le quartile de la
# croissance prévue parmi les priorités financées, une position relative, pas le sens du montant prévu.
POSITION_LABELS = {"forte hausse": "très bien placée", "hausse": "mieux placée", "stable": "dans la moyenne",
                   "baisse": "moins bien placée"}
# Définition fixe de la position (tableau de bord, page Détail, note) : texte écrit ici, jamais par le modèle de langue.
POSITION_NOTE = ("Position : place relative de la priorité parmi les priorités financées (quartile de la croissance "
                 f"prévue), pas le sens du montant prévu ; une priorité « {POSITION_LABELS['hausse']} » peut avoir des "
                 "aides prévues inférieures à ses aides actuelles.")
NOT_PUBLISHED = POSITION_LABELS["baisse"] + " (appels de l'an prochain non publiés)"


def _num(x: float, dec: int) -> str:
    return f"{x:,.{dec}f}".replace(",", " ").replace(".", ",")


def pct(x: float | None) -> str:
    return "n.d." if x is None else f"{_num(100 * x, 0)} %"


def eur(x: float) -> str:
    return f"{_num(x / 1e9, 2)} Md€" if abs(x) >= 1e9 else f"{_num(x / 1e6, 1)} M€"


def corr(x: float | None) -> str:
    return "n.d." if x is None else _num(x, 2)


def _faible(couverture) -> bool:
    """κ_i connue et strictement sous le seuil (NaN, None : jamais « faible »)."""
    return couverture is not None and couverture == couverture and couverture < SEUIL_COUVERTURE


def _base(modele):
    """Modèle de base d'une variante causale (« R+causal » -> « R ») : mêmes libellés et remarques."""
    if not isinstance(modele, str):
        return modele
    from .causalite_variante import base_model     # import tardif : causalite_variante importe ce module
    return base_model(modele)


def trend_label(tendance, published, couverture=None, modele="C") -> str:
    """Libellé de position d'une valeur stockée. Modèle C : position habituelle quelle que soit κ_i (amendement du
    13/12 : plus de « non classée ») ; une « baisse » sans aucun appel publié pour l'année suivante est marquée
    comme telle. Modèle R : jamais
    NOT_PUBLISHED (la remarque `position_remark` porte l'information). Toute autre valeur (« non affichée », vide)
    passe telle quelle."""
    if not isinstance(tendance, str):
        return tendance
    modele = _base(modele)
    if modele == "R":
        return POSITION_LABELS.get(tendance, tendance)
    if tendance == "baisse" and published is not None and not bool(published):
        return NOT_PUBLISHED
    return POSITION_LABELS.get(tendance, tendance)


def position_remark(couverture, modele, tendance=None, published=None) -> str:
    """Remarque par priorité quand κ_i est sous le seuil (strict ; NaN, None : jamais) : MENTION_TENDANCE sous R,
    REMARQUE_COUVERTURE_C sous C ; sinon vide. Sous C, vide aussi quand la position porte déjà NOT_PUBLISHED
    (tendance et publication fournies) : pas de double mention."""
    if not _faible(couverture):
        return ""
    modele = _base(modele)
    if modele != "R" and trend_label(tendance, published, couverture, modele) == NOT_PUBLISHED:
        return ""
    return MENTION_TENDANCE if modele == "R" else REMARQUE_COUVERTURE_C


def coverage_meta(prod: dict, bt: dict) -> dict:
    """Couverture de production et couvertures des plis testés (validation hors pli et mesure 2026)."""
    rows = []
    folds = [(pl.get("cible", int(o) + 1), "validation hors pli", pl) for o, pl in (bt.get("plis") or {}).items()]
    folds.append((bt.get("mesure", 2026), "mesure", bt.get("mesure_2026") or {}))
    for cible, usage, pl in folds:
        c = pl.get("couverture_annee_suivante")
        if not c:
            continue
        sp = lambda grp, k: ((pl.get(grp) or {}).get(k) or {}).get("spearman_croissance")
        rows.append({"cible": int(cible), "usage": usage, "part": c.get("part"),
                     "part_sur_aides_cible": c.get("part_sur_aides_cible"), "spearman_C": sp("modeles", "C"),
                     "spearman_retour_moyenne": sp("references", "retour_moyenne"),
                     "spearman_R": sp("modeles", "R"), "spearman_R_stab": sp("modeles", "R-stab")})
    parts = [r["part"] for r in rows if r["part"] is not None]
    lost = [r["cible"] for r in rows if r["spearman_C"] is not None and r["spearman_retour_moyenne"] is not None
            and r["spearman_C"] <= r["spearman_retour_moyenne"]]
    p = prod.get("part")
    modele = "R" if (bt.get("adoption_R") or {}).get("applique") else bt.get("modele_retenu")
    return {"production": prod, "plis": rows, "modele": modele, "mention_J7": MENTION_J7,
            "definition": "appels connus qui ouvrent dans les 12 mois suivant la date de l'information (budget "
                          "pondéré, liens déclinés) / aides des 12 derniers mois ; part_sur_aides_cible : même "
                          "numérateur / aides réalisées de l'année cible (définition de H-33, plis seulement)",
            "sous_tous_les_plis": bool(p is not None and parts and p < min(parts)),
            "plis_perdus_contre_retour_moyenne": lost}


def missing_programmes(cm: dict) -> list[str]:
    prod = cm["production"]
    y = prod.get("annee_suivante")
    out = []
    for p in prod.get("programmes_sans_appels_publies", []):
        adopted = (prod.get("par_programme") or {}).get(p, {}).get("programme_de_travail_adopte")
        out.append(f"{PROG_NAMES.get(p, p)} (" + (f"programme de travail {y} adopté, appels non publiés" if adopted
                                                  else f"aucun programme de travail {y} connu") + ")")
    return out


def lost_fold_lines(cm: dict) -> list[str]:
    """Plis où C n'a pas battu le retour vers la moyenne (repris sous le graphe de fiabilité du tableau de bord)."""
    lost = cm.get("plis_perdus_contre_retour_moyenne") or []
    return [f"Au pli de la cible {r['cible']} (couverture {pct(r['part'])}), C n'a pas battu la prévision naïve "
            f"« retour vers la moyenne » ({corr(r['spearman_C'])} contre {corr(r['spearman_retour_moyenne'])})."
            for r in cm.get("plis") or [] if r["cible"] in lost]


def missing_programmes_line(cm: dict) -> list[str]:
    """Programmes financés sans aucun appel publié pour l'année suivante (zéro ou une ligne)."""
    miss = missing_programmes(cm) if cm.get("production") else []
    if not miss:
        return []
    base = ("Programmes financés sur les douze derniers mois sans aucun appel publié pour l'année suivante : "
            + ", ".join(miss) + ". ")
    if _base(cm.get("modele")) == "R":
        return [base + "Pour une priorité financée par ces programmes, la " + MENTION_TENDANCE + "."]
    return [base + "Une priorité financée par ces programmes peut être classée « " + POSITION_LABELS["baisse"]
            + " » faute d'appels connus, sans qu'aucune réduction ne soit annoncée."]


def fold_stats(cm: dict) -> tuple[float | None, float | None, float | None]:
    """(part de production, plus faible part des plis y compris la mesure, corrélation de rang de C à la mesure),
    lues dans cm."""
    parts = [r["part"] for r in cm.get("plis") or [] if r.get("part") is not None]
    mesure = next((r for r in cm.get("plis") or [] if r.get("usage") == "mesure"), None) or {}
    return (cm["production"].get("part"), min(parts) if parts else None, mesure.get("spearman_C"))


def below_all_folds_line(cm: dict) -> str:
    """Mention renforcée (décision du 14/12/2026) : la couverture de production est sous tous les cas testés, donc la
    fiabilité mesurée ne s'applique pas directement aux classements. Vide si ce n'est pas le cas. Chiffres lus de cm."""
    if not cm.get("sous_tous_les_plis"):
        return ""
    prod, mini, c26 = fold_stats(cm)
    return (f"Couverture de production : {pct(prod)} des appels de l'an prochain publiés, plus faible que dans tous "
            f"les cas du test sur le passé (minimum {pct(mini)}). La fiabilité mesurée (corrélation de rang de C : "
            f"{corr(c26)} en 2026) ne s'applique donc pas directement à ces classements : à lire comme fragiles.")


def coverage_lines(cm: dict) -> list[str]:
    """Avertissement en texte simple (page, export) : couverture par programme, puis totale, face aux plis testés."""
    prod = cm["production"]
    f = prod.get("fenetre") or {}
    d = lambda s: "/".join(reversed(str(s).split("-")))
    lines = [f"{PROG_NAMES.get(p, p)} : {pct(v.get('part'))} de l'an prochain déjà publiée "
             f"({eur(v.get('appels_connus_eur', 0))} d'appels connus pour {eur(v['aides_12_mois_eur'])} d'aides)"
             for p, v in (prod.get("par_programme") or {}).items() if v.get("aides_12_mois_eur", 0) > 0]
    lines.append(f"Part de l'année suivante déjà couverte par des appels publiés : {pct(prod.get('part'))} "
                 f"aujourd'hui ({eur(prod.get('appels_connus_eur', 0))} d'appels connus qui ouvrent après le "
                 f"{d(f.get('apres'))} et jusqu'au {d(f.get('jusqu_au'))}, pour "
                 f"{eur(prod.get('aides_12_mois_eur', 0))} d'aides sur les douze derniers mois).")
    if cm["plis"]:
        def fold(r):
            t = f"{r['cible']}{' (mesure)' if r['usage'] == 'mesure' else ''} : {pct(r['part'])}, corrélation de rang " \
                f"de C {corr(r['spearman_C'])}"
            return t + (f", de R {corr(r['spearman_R'])}" if r.get("spearman_R") is not None else "")
        lines.append("Dans le test sur le passé, la même part valait : " + " ; ".join(fold(r) for r in cm["plis"])
                     + ". La performance de C suit cette part.")
    if cm["sous_tous_les_plis"]:
        lines.append(below_all_folds_line(cm))
    lines += lost_fold_lines(cm) + missing_programmes_line(cm)
    return lines
