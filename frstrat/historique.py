"""« Quoi de neuf cette semaine » : instantané hebdomadaire de la stratégie et comparaison avec la semaine précédente (HF-84).

À chaque calcul de stratégie, `results/fr/historique/<AAAA-Sss>.json` conserve un instantané compact : rang, probabilité
du top 10 et palier de chaque dispositif classé (par année), statut de pertinence de chaque dispositif, opportunités
ouvertes. `comparer` met en regard l'instantané courant et le plus récent instantané d'une semaine antérieure. Aucune
donnée individuelle : des identifiants de dispositifs et des titres d'appels, jamais de bénéficiaire.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pandas as pd

SEMAINE = re.compile(r"^(\d{4})-S(\d{2})$")


def cle_semaine(version: str):
    """(année, semaine) d'une version AAAA-Sss, None si le nom n'est pas une semaine ISO."""
    m = SEMAINE.match(str(version))
    return (int(m.group(1)), int(m.group(2))) if m else None


def instantane(version: str, mcda: pd.DataFrame, rob: pd.DataFrame | None, pertinence: pd.DataFrame | None,
               opportunites: dict | None, jour: date | None = None, collecte: str | None = None,
               depassements: list | None = None, credits: dict | None = None,
               qualite: dict | None = None) -> dict:
    """Instantané compact d'une stratégie : `dispositifs[année][id] = [rang, P(top k), palier]`, libellés, statuts de
    pertinence, opportunités ouvertes (titre, financeur, clôture) et, s'il est fourni, la liste des dispositifs dont le
    montant déjà versé dans l'année en cours dépasse la prévision (`depassements`, HF-85)."""
    disp: dict[str, dict] = {}
    libelles: dict[str, str] = {}
    d = mcda[mcda["type"] == "dispositif"] if mcda is not None and len(mcda) else pd.DataFrame()
    r = (rob[rob["type"] == "dispositif"].set_index(["horizon", "option_id"])
         if rob is not None and len(rob) else None)
    for _, x in d.iterrows():
        h, oid = int(x["horizon"]), str(x["option_id"])
        p = pal = None
        if r is not None and (x["horizon"], x["option_id"]) in r.index:
            rr = r.loc[(x["horizon"], x["option_id"])]
            p = None if pd.isna(rr.get("p_top_k")) else round(float(rr["p_top_k"]), 4)
            pal = rr.get("palier") if "palier" in rr.index and not pd.isna(rr.get("palier")) else None
        disp.setdefault(str(h), {})[oid] = [int(x["rang"]), p, pal]
        libelles[oid] = str(x["libelle"])
    pert = {} if pertinence is None or not len(pertinence) else {str(a): str(b) for a, b in zip(pertinence["dispositif_id"], pertinence["statut"])}
    opp = []
    for o in (opportunites or {}).get("liste", []):
        opp.append({k: o.get(k) for k in ("t", "f", "c") if o.get(k) is not None})
    snap = {"version": version, "collecte": collecte or version, "jour": (jour or date.today()).isoformat(),
            "dispositifs": disp, "libelles": libelles, "pertinence": pert, "opportunites": opp}
    if credits is not None:      # crédits de l'État (PLF 2027) : étape, variation et crédits cibles par dispositif rattaché
        snap["credits"] = credits
    if qualite is not None:      # santé de chaque source de données (vert / orange / rouge), HF-92 (approuvée)
        snap["qualite"] = {str(k): str(v) for k, v in sorted(qualite.items())}
    if depassements is not None:
        snap["depassements"] = sorted(str(i) for i in depassements)
    return snap


def ecrire(dossier: Path, snap: dict) -> Path:
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{snap['version']}.json"
    tmp = chemin.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    tmp.replace(chemin)
    return chemin


def lire(dossier: Path, version: str) -> dict | None:
    try:
        return json.loads((Path(dossier) / f"{version}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def precedent(dossier: Path, version: str) -> dict | None:
    """Instantané de la semaine la plus récente strictement antérieure à `version`, None s'il n'y en a pas."""
    cle = cle_semaine(version)
    try:
        noms = [p.stem for p in Path(dossier).glob("*.json")]
    except OSError:
        return None
    anterieurs = sorted((cle_semaine(n), n) for n in noms if cle_semaine(n) and cle and cle_semaine(n) < cle)
    return lire(dossier, anterieurs[-1][1]) if anterieurs else None


def _lib(*snaps, i):
    for s in snaps:
        if i in s.get("libelles", {}):
            return s["libelles"][i]
    return i.replace("_", " ")


def regles(cfg: dict) -> dict:
    """Réglages de la comparaison : section `suivi` de config/fr/mcda.yaml et `top_k` de la robustesse."""
    return {"top_k": (cfg.get("robustesse") or {}).get("top_k", 10), **{k: v for k, v in (cfg.get("suivi") or {}).items() if k != "statut"}}


def comparer(cu: dict, av: dict, regles: dict) -> dict:
    """Changements entre l'instantané précédent `av` et le courant `cu` ; `regles` : `top_k`, `seuil_mouvement_rang`,
    `jours_cloture` (config/fr/mcda.yaml, section `suivi`)."""
    k, seuil = int(regles.get("top_k", 10)), int(regles.get("seuil_mouvement_rang", 10))
    out = {"version": cu["version"], "precedente": av["version"], "top10": {}, "mouvements": {}, "paliers": {}}
    for an in sorted(set(cu.get("dispositifs", {})) | set(av.get("dispositifs", {}))):
        c, a = cu.get("dispositifs", {}).get(an, {}), av.get("dispositifs", {}).get(an, {})
        top_c = {i for i, v in c.items() if v[0] <= k}
        top_a = {i for i, v in a.items() if v[0] <= k}
        ent = [{"id": i, "libelle": _lib(cu, av, i=i), "rang": c[i][0], "rang_avant": a[i][0] if i in a else None} for i in sorted(top_c - top_a, key=lambda z: c[z][0])]
        sor = [{"id": i, "libelle": _lib(cu, av, i=i), "rang": c[i][0] if i in c else None, "rang_avant": a[i][0]} for i in sorted(top_a - top_c, key=lambda z: a[z][0])]
        if ent or sor:
            out["top10"][an] = {"entrees": ent, "sorties": sor}
        mv = [{"id": i, "libelle": _lib(cu, av, i=i), "rang": c[i][0], "rang_avant": a[i][0], "ecart": a[i][0] - c[i][0]}
              for i in c if i in a and abs(a[i][0] - c[i][0]) >= seuil]
        if mv:
            out["mouvements"][an] = sorted(mv, key=lambda z: (-abs(z["ecart"]), z["id"]))
        pc = [{"id": i, "libelle": _lib(cu, av, i=i), "avant": a[i][2], "apres": c[i][2]}
              for i in sorted(c) if i in a and a[i][2] != c[i][2] and (a[i][2] or c[i][2])]
        if pc:
            out["paliers"][an] = pc
    pa, pc_ = av.get("pertinence", {}), cu.get("pertinence", {})
    out["statuts"] = [{"id": i, "libelle": _lib(cu, av, i=i), "avant": pa[i], "apres": s}
                      for i, s in sorted(pc_.items()) if i in pa and pa[i] != s]
    out["opportunites"] = _opportunites(cu, av, int(regles.get("jours_cloture", 30)))
    if "depassements" in cu and "depassements" in av:           # comparaison possible seulement si les deux semaines le suivent
        dc, da = set(cu["depassements"]), set(av["depassements"])
        out["depassements"] = {"nouveaux": [{"id": i, "libelle": _lib(cu, av, i=i)} for i in sorted(dc - da)],
                               "disparus": [{"id": i, "libelle": _lib(cu, av, i=i)} for i in sorted(da - dc)]}
    if cu.get("credits") and av.get("credits"):                  # idem : les deux semaines doivent suivre les crédits
        cc, ca = cu["credits"], av["credits"]
        ch = []
        for i in sorted(set(cc.get("dispositifs", {})) | set(ca.get("dispositifs", {}))):
            x, y = cc.get("dispositifs", {}).get(i), ca.get("dispositifs", {}).get(i)
            if x != y and (x is None or y is None or abs((x[0] or 0) - (y[0] or 0)) > 1e-3 or (x[1] or 0) != (y[1] or 0)):
                ch.append({"id": i, "libelle": _lib(cu, av, i=i), "avant": y, "apres": x})
        out["credits"] = {"etape_avant": ca.get("etape"), "etape": cc.get("etape"), "annee": cc.get("annee"), "changements": ch}
    if "qualite" in cu and "qualite" in av:                      # sources qui passent à orange ou rouge depuis la semaine précédente
        ordre = ["vert", "orange", "rouge"]
        out["qualite"] = [{"source": k, "avant": av["qualite"].get(k, "vert"), "apres": v}
                          for k, v in sorted(cu["qualite"].items())
                          if v != "vert" and ordre.index(v) > ordre.index(av["qualite"].get(k, "vert"))]
    return out


def _cle_opp(o):
    return (o.get("t"), o.get("f"), o.get("c"))


def _opportunites(cu: dict, av: dict, jours: int) -> dict:
    ancien = {_cle_opp(o) for o in av.get("opportunites", [])}
    courant = {_cle_opp(o) for o in cu.get("opportunites", [])}
    tri = lambda l: sorted(l, key=lambda o: (o.get("c") is None, o.get("c") or "", o.get("t") or ""))
    nouvelles = tri([o for o in cu.get("opportunites", []) if _cle_opp(o) not in ancien])
    fermees = tri([o for o in av.get("opportunites", []) if _cle_opp(o) not in courant])
    jour = date.fromisoformat(cu["jour"]) if cu.get("jour") else date.today()
    proches = []
    for o in tri(cu.get("opportunites", [])):
        if o.get("c"):
            j = (date.fromisoformat(o["c"]) - jour).days
            if 0 <= j < jours:
                proches.append({**o, "jours": j})
    return {"nouvelles": nouvelles, "fermees": fermees, "clotures_proches": proches}


def nombre_changements(c: dict) -> int:
    o = c["opportunites"]
    return (sum(len(v["entrees"]) + len(v["sorties"]) for v in c["top10"].values()) + len(c["statuts"])
            + sum(len(v) for v in c["mouvements"].values()) + sum(len(v) for v in c["paliers"].values())
            + len(o["nouvelles"]) + len(o["fermees"]) + len(o["clotures_proches"])
            + sum(len(v) for v in (c.get("depassements") or {}).values())
            + len(c.get("qualite") or [])
            + (len((c.get("credits") or {}).get("changements", [])) + (1 if (c.get("credits") or {}).get("etape_avant") != (c.get("credits") or {}).get("etape") else 0)
               if c.get("credits") else 0))
