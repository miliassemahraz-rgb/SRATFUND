"""Journal des nouveautés de la semaine (Markdown + JSON), calculé sur les aides MASQUÉES.

Aucun bénéficiaire n'est listé s'il n'est pas `siren_statut == "verifie"` (personnes physiques, SIREN non vérifiés
et masqués exclus du classement des plus grosses aides).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

# division NACE (2 chiffres) -> section
_SECTIONS = [("A", 1, 3), ("B", 5, 9), ("C", 10, 33), ("D", 35, 35), ("E", 36, 39), ("F", 41, 43), ("G", 45, 47),
             ("H", 49, 53), ("I", 55, 56), ("J", 58, 63), ("K", 64, 66), ("L", 68, 68), ("M", 69, 75),
             ("N", 77, 82), ("O", 84, 84), ("P", 85, 85), ("Q", 86, 88), ("R", 90, 93), ("S", 94, 96),
             ("T", 97, 98), ("U", 99, 99)]


def section_naf(naf) -> str:
    try:
        div = int(str(naf)[:2])
    except (TypeError, ValueError):
        return "inconnu"
    return next((s for s, a, b in _SECTIONS if a <= div <= b), "inconnu")


def _totaux(d: pd.DataFrame, by: pd.Series) -> dict:
    g = d.groupby(by.fillna("inconnu").astype(str))["montant_eur"].agg(["count", "sum"])
    g = g.sort_values("sum", ascending=False)
    return {k: {"n": int(r["count"]), "montant_eur": float(r["sum"])} for k, r in g.iterrows()}


def semaine(prev_aides: pd.DataFrame | None, aides: pd.DataFrame, version: str | None = None,
            out_dir: Path | None = None, extra: dict | None = None) -> dict:
    """Nouveautés = `aide_id` absents de `prev_aides` (None : première collecte, tout est nouveau)."""
    premiere = prev_aides is None
    new = aides if premiere else aides[~aides["aide_id"].isin(set(prev_aides["aide_id"]))]
    new = new.copy()
    cle = new["famille"] if "famille" in new.columns else new["source"]
    ver = new[new["siren_statut"].astype("string") == "verifie"]
    top = ver.sort_values("montant_eur", ascending=False).head(20)
    res = {
        "version": version, "premiere_collecte": premiere, "nouvelles": int(len(new)),
        "montant_eur": float(new["montant_eur"].sum()),
        "par_famille" if "famille" in new.columns else "par_source": _totaux(new, cle),
        "par_section_naf": _totaux(new, new["naf"].map(section_naf)),
        "par_categorie": _totaux(new, new["categorie"]),
        "par_region_code": _totaux(new, new["region_code"]),
        "plus_grosses": [
            {"aide_id": r.aide_id, "siren": r.siren, "source": r.source, "annee": int(r.annee),
             "montant_eur": float(r.montant_eur),
             "dispositif": None if pd.isna(r.dispositif_source) else str(r.dispositif_source)}
            for r in top.itertuples()],
        "non_listees_siren_non_verifie": int(len(new) - len(ver)),
    }
    res.update(extra or {})
    if version and out_dir is not None:
        ecrire(res, version, Path(out_dir))
    return res


def _n(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _tab(title: str, d: dict) -> list[str]:
    out = [f"### {title}", "", "| Clé | Aides | Montant (EUR) |", "|---|---:|---:|"]
    out += [f"| {k} | {v['n']} | {_n(v['montant_eur'])} |" for k, v in list(d.items())[:15]]
    return out + [""]


def ecrire(res: dict, version: str, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{version}.json").write_text(json.dumps(res, indent=1, ensure_ascii=False, sort_keys=True),
                                             encoding="utf-8")
    md = [f"# Journal de collecte {version}", ""]
    if res.get("premiere_collecte"):
        md += ["**Première collecte** : aucune semaine précédente, toutes les aides sont comptées comme nouvelles "
               "et aucune alerte de volume n'est possible.", ""]
    md += [f"Statut : **{res.get('statut', 'n/d')}**. Nouvelles aides : **{res['nouvelles']}** pour "
           f"**{_n(res['montant_eur'])} EUR**.", ""]
    for a in res.get("alertes", []):
        md.append(f"- ALERTE : {a}")
    if res.get("alertes"):
        md.append("")
    if res.get("sources"):
        md += ["### Sources", "", "| Source | Statut | Lignes | Reprise de |", "|---|---|---:|---|"]
        md += [f"| {k} | {v.get('statut')} | {v.get('lignes')} | {v.get('reprise_de') or ''} |"
               for k, v in res["sources"].items()] + [""]
    for key, title in (("par_famille", "Par famille"), ("par_source", "Par source"),
                       ("par_section_naf", "Par section NAF"), ("par_categorie", "Par catégorie"),
                       ("par_region_code", "Par région")):
        if key in res:
            md += _tab(title, res[key])
    if res.get("actualites"):
        md += ["### Actualités", ""]
        md += [f"- **{x['rubrique']}** : {x['titre']}" for x in res["actualites"]] + [""]
    md += ["### Vingt plus grosses nouvelles aides (SIREN vérifié uniquement)", "",
           "| SIREN | Source | Année | Montant (EUR) | Dispositif |", "|---|---|---:|---:|---|"]
    md += [f"| {r['siren']} | {r['source']} | {r['annee']} | {_n(r['montant_eur'])} | {r['dispositif'] or ''} |"
           for r in res["plus_grosses"]]
    md += ["", f"{res['non_listees_siren_non_verifie']} nouvelle(s) aide(s) non listée(s) individuellement "
           "(bénéficiaire masqué ou non vérifié).", ""]
    (out_dir / f"{version}.md").write_text("\n".join(md), encoding="utf-8")
