"""Surveillance de la qualité des données collectées (HF-92, seuils APPROUVÉS le 24/12/2026 dans `config/fr/qualite.yaml`).

Pour chaque source, à chaque collecte : fraîcheur (date de la donnée la plus récente, retard), nombre de lignes et écart avec
la version précédente, colonnes brutes ajoutées ou retirées, part de montants nuls ou négatifs, doublons, montants aberrants,
et un indicateur de santé (`vert`, `orange`, `rouge`) accompagné de ses motifs. Le calcul est pur et sans réseau ; il ne
modifie aucune donnée. Il ne contient ni SIREN, ni nom : des comptes, des dates et des libellés de colonnes.

Règles de santé (la pire gagne) :
* échec de la source : rouge ; reprise de la dernière version valide : orange ;
* colonnes changées (source arrêtée à la collecte) : rouge ;
* baisse du nombre de lignes : orange au-delà de `ecart_lignes.orange`, rouge au-delà de `ecart_lignes.rouge` ; hausse
  au-delà de `ecart_lignes.hausse_orange` : orange ;
* fraîcheur : orange / rouge au-delà du retard toléré par type de source (continue, annuelle ; une source « figée » n'est pas jugée) ;
* part de montants nuls, négatifs ou absents, de doublons : orange / rouge selon les seuils ;
* montant aberrant : une ligne au-dessus du seuil absolu donne orange ; une part de lignes au-dessus de `rouge_part`, rouge.
Une mesure impossible (table vide, colonne absente, première collecte) est signalée `None` et n'entre pas dans la santé.
"""
from __future__ import annotations

import copy
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import yaml

from frstrat.config import CONFIG

NIVEAUX = ("vert", "orange", "rouge")
COLONNES_DOUBLONS = ("source", "annee", "date_octroi", "montant_eur", "siren", "dispositif_source", "dispositif_libelle",
                     "instrument", "objectif")
COLONNE_MONTANT = {"aides": "montant_eur", "budget": "cp_eur", "budget_etat": "cp", "aap": "budget_eur"}


def charger_seuils(chemin: Path | None = None) -> dict:
    with open(Path(chemin) if chemin is not None else CONFIG / "qualite.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _pire(a: str, b: str) -> str:
    return a if NIVEAUX.index(a) >= NIVEAUX.index(b) else b


def _date(x) -> date | None:
    if x is None or (not isinstance(x, (date, datetime, pd.Timestamp)) and pd.isna(x)):
        return None
    if isinstance(x, pd.Timestamp):
        return None if pd.isna(x) else x.date()
    return x.date() if isinstance(x, datetime) else x


def derniere_date(df: pd.DataFrame, table: str, today: date) -> tuple[date | None, str | None]:
    """(date de la donnée la plus récente, précision) : `jour` quand la table porte une date, `annee` (31 décembre de la dernière
    année) sinon. Une date postérieure à la date de collecte (échéance future) est ignorée ; (None, None) si la table est vide."""
    if df is None or not len(df):
        return None, None
    limite = pd.Timestamp(today)
    candidates = {"aides": ("date_octroi",), "contexte": ("date_publication",), "contexte_long": ("date_publication",), "budget_etat": ("publie_le",),
                  "aap": ("date_ouverture",)}.get(table, ())
    for col in candidates:
        if col in df.columns:
            s = pd.to_datetime(df[col], errors="coerce")
            s = s[s <= limite]
            if s.notna().any():
                return _date(s.max()), "jour"
    if "annee" in df.columns:
        a = pd.to_numeric(df["annee"], errors="coerce").dropna()
        a = a[a <= today.year]
        if len(a):
            return date(int(a.max()), 12, 31), "annee"
    return None, None


def _doublons(df: pd.DataFrame) -> tuple[int, float] | None:
    cols = [c for c in COLONNES_DOUBLONS if c in df.columns]
    if not len(df) or len(cols) < 3:
        return None
    n = int(df.duplicated(subset=cols, keep="first").sum())
    return n, n / len(df)


def evaluer(nom: str, table: str, df: pd.DataFrame | None, ms: dict | None, prev_ms: dict | None, today: date,
            seuils: dict | None = None) -> dict:
    """Qualité d'une source. `df` : sa table publiée (None si absente) ; `ms` : sa ligne du manifeste (statut, lignes,
    colonnes brutes, `ecartees` = lignes écartées par le collecteur) ; `prev_ms` : la même ligne de la version précédente."""
    s = seuils or charger_seuils()
    ms, prev_ms = ms or {}, prev_ms or {}
    sante, motifs = "vert", []

    def note(niveau: str, motif: str) -> None:
        nonlocal sante
        sante = _pire(sante, niveau)
        motifs.append(motif)

    statut = ms.get("statut")
    if statut == "echec":
        note("rouge", "collecte en échec" + (" : aucune version valide à reprendre" if not ms.get("lignes") else ""))
    elif statut == "reprise":
        note("orange", f"source non rafraîchie : reprise de la version {ms.get('reprise_de') or 'précédente'}")
    n = int(len(df)) if df is not None else int(ms.get("lignes") or 0)
    out: dict = {"statut_collecte": statut, "lignes": n}

    # lignes et écart avec la version précédente
    n0 = prev_ms.get("lignes")
    out["lignes_precedentes"] = int(n0) if n0 else None
    out["ecart_lignes"] = None
    if n0 and statut != "non_demandee":
        e = n / n0 - 1.0
        out["ecart_lignes"] = round(e, 4)
        el = s["ecart_lignes"]
        if e <= -el["rouge"]:
            note("rouge", f"baisse de {-100 * e:.0f} % du nombre de lignes ({n0} puis {n})")
        elif e <= -el["orange"]:
            note("orange", f"baisse de {-100 * e:.0f} % du nombre de lignes ({n0} puis {n})")
        elif e >= el["hausse_orange"]:
            note("orange", f"hausse de {100 * e:.0f} % du nombre de lignes ({n0} puis {n}) : volume inhabituel ou historique allongé")

    # colonnes brutes
    cols, cols0 = set(ms.get("colonnes") or []), set(prev_ms.get("colonnes") or [])
    out["colonnes_ajoutees"] = sorted(cols - cols0) if cols and cols0 else []
    out["colonnes_retirees"] = sorted(cols0 - cols) if cols and cols0 else []
    if out["colonnes_ajoutees"] or out["colonnes_retirees"]:
        note("rouge" if statut == "reprise" and "colonnes" in str(ms.get("erreur", "")) else "orange",
             f"colonnes brutes changées ({len(out['colonnes_retirees'])} retirée(s), {len(out['colonnes_ajoutees'])} ajoutée(s))")

    # fraîcheur
    d, prec = derniere_date(df, table, today) if df is not None else (None, None)
    type_ = (s.get("sources") or {}).get(nom, "continue")
    out["fraicheur"] = {"derniere_date": d.isoformat() if d else None, "precision": prec,
                        "retard_jours": max(0, (today - d).days) if d else None, "type": type_}
    if d and type_ != "figee":
        f = s["fraicheur"][type_]
        retard = out["fraicheur"]["retard_jours"]
        lib = f"donnée la plus récente du {d.strftime('%d/%m/%Y') if prec == 'jour' else d.year} ({retard} jours de retard)"
        if retard > f["rouge"]:
            note("rouge", lib)
        elif retard > f["orange"]:
            note("orange", lib)

    # montants nuls ou négatifs, doublons, aberrants
    col = COLONNE_MONTANT.get(table)
    out.update(part_montants_nuls_ou_negatifs=None, doublons=None, aberrants=None)
    if df is not None and len(df) and col in (df.columns if col else []):
        m = pd.to_numeric(df[col], errors="coerce")
        ecartees = int(ms.get("ecartees") or 0)
        nuls = int((m.fillna(0) <= 0).sum()) + ecartees
        part = nuls / (len(df) + ecartees)
        out["part_montants_nuls_ou_negatifs"] = {"n": nuls, "part": round(part, 4)}
        sn = s["montants_nuls_ou_negatifs"]
        if part > sn["rouge"]:
            note("rouge", f"{100 * part:.0f} % de montants nuls, négatifs ou absents")
        elif part > sn["orange"]:
            note("orange", f"{100 * part:.0f} % de montants nuls, négatifs ou absents")
    if df is not None and table == "aides":
        dbl = _doublons(df)
        if dbl:
            out["doublons"] = {"n": dbl[0], "part": round(dbl[1], 4)}
            sd = s["doublons"]
            if dbl[1] > sd["rouge"]:
                note("rouge", f"{100 * dbl[1]:.1f} % de lignes en doublon ({dbl[0]})")
            elif dbl[1] > sd["orange"]:
                note("orange", f"{100 * dbl[1]:.1f} % de lignes en doublon ({dbl[0]})")
        if len(df):
            m = pd.to_numeric(df["montant_eur"], errors="coerce")
            seuil = float(s["aberrants"]["montant_eur"])
            na = int((m > seuil).sum())
            out["aberrants"] = {"n": na, "seuil_eur": seuil, "maximum_eur": float(m.max()) if m.notna().any() else None}
            if na:
                if na / len(df) > s["aberrants"]["rouge_part"]:
                    note("rouge", f"{na} ligne(s) de plus de {seuil / 1e9:.0f} milliard(s) d'euros")
                else:
                    note("orange", f"{na} ligne(s) de plus de {seuil / 1e9:.0f} milliard(s) d'euros")
    out["sante"], out["motifs"] = sante, motifs
    return out


def synthese(qualite: dict[str, dict]) -> dict:
    """Comptes par niveau et liste des sources qui ne sont pas vertes."""
    c = {k: 0 for k in NIVEAUX}
    for q in qualite.values():
        c[q["sante"]] += 1
    return {**c, "sources_a_surveiller": sorted(k for k, q in qualite.items() if q["sante"] != "vert")}


def transitions(courant: dict[str, dict], precedent: dict[str, dict] | None) -> list[dict]:
    """Sources qui passent à orange ou rouge, ou qui s'aggravent, par rapport au relevé précédent (`precedent` : source ->
    qualité de la version précédente, None ou source absente = pas de relevé précédent, compté comme vert)."""
    res = []
    for nom, q in sorted(courant.items()):
        avant = ((precedent or {}).get(nom) or {}).get("sante")
        if q["sante"] == "vert" or (avant is not None and NIVEAUX.index(avant) >= NIVEAUX.index(q["sante"])):
            continue
        res.append({"source": nom, "avant": avant, "apres": q["sante"], "motifs": list(q["motifs"]),
                    "premier_releve": avant is None})
    return res


def evaluer_version(base_version: Path, manifest_sources: dict[str, dict], table_of: dict[str, str], prev_sources: dict | None,
                    today: date, seuils: dict | None = None) -> dict[str, dict]:
    """Qualité de toutes les sources d'un dossier de version (tables par source dans `<table>/<source>.parquet`)."""
    s = seuils or charger_seuils()
    out = {}
    for nom, ms in manifest_sources.items():
        table = table_of.get(nom)
        df = None
        if table:
            p = Path(base_version) / table / f"{nom}.parquet"
            if p.is_file():
                df = pd.read_parquet(p)
        out[nom] = evaluer(nom, table or "", df, ms, (prev_sources or {}).get(nom), today, s)
    return out
