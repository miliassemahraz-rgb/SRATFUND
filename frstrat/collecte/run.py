"""Exécutant hebdomadaire de la collecte.

`hebdo(today)` calcule la version (semaine ISO `AAAA-Sss`, date UTC du lancement), collecte chaque source active
(une source en échec n'arrête pas les autres : on recopie sa dernière version valide, marquée `reprise_de`),
contrôle chaque source (colonnes brutes changées -> source arrêtée et reprise ; perte de plus de 20 % de lignes
-> alerte, données publiées), dédoublonne, interroge Sirene (incrémental), masque, écrit les tables publiées,
le manifeste, `LATEST`, et le journal des nouveautés. Une relance la même semaine reconstruit la même version.
Seule la sortie de `masque.apply` est publiée.
"""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import time
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd

from eustrat import runlog
from frstrat.collecte import actualites, controles, dedup, journal, lecture, masque, nettoyage, qualite
from frstrat.collecte.sources import sirene, sirene_stock
from frstrat.config import DATA, RESULTS, settings
from frstrat.schema import (AAP_COLUMNS, AIDES_COLUMNS, BUDGET_COLUMNS, BUDGET_ETAT_COLUMNS, CONTEXTE_COLUMNS, CONTEXTE_LONG_COLUMNS, ENTREPRISES_COLUMNS,
                            QUARANTAINE_COLUMNS, validate)

TABLE_OF = {"ademe": "aides", "fonds_vert": "aides", "minimis": "aides", "cordis_fr": "aides", "cordis_h2020": "aides", "tam": "aides",
            "scdl_subventions": "aides", "scdl_hors_schema": "aides", "subv_regions": "aides", "fts_fr": "aides", "annexe_jaune": "aides", "occitanie_subventions": "aides", "idf_associations": "aides",
            "idf_entreprises": "aides", "cdc_subventions": "aides", "ademe_programmes_etat": "aides",
            "inov_laureats": "aides", "fonds_ue_regions": "aides",
            "eurostat": "contexte", "insee_climat": "contexte", "insee_creations": "contexte",
            "insee_defaillances": "contexte", "bodacc": "contexte", "cdc_laureats": "contexte",
            "insee_bdm": "contexte_long", "eurostat_long": "contexte_long",
            "budget_plf": "budget", "budget_etat": "budget_etat",
            "aap_eu": "aap", "aap_idf": "aap", "aap_occitanie": "aap", "aap_anr_dgpie": "aap", "aap_tee": "aap"}
COLUMNS = {"quarantaine": QUARANTAINE_COLUMNS, "aides": AIDES_COLUMNS, "contexte": CONTEXTE_COLUMNS, "contexte_long": CONTEXTE_LONG_COLUMNS, "budget": BUDGET_COLUMNS, "aap": AAP_COLUMNS,
           "budget_etat": BUDGET_ETAT_COLUMNS}
ORDRE = ("ademe", "fonds_vert", "minimis", "cordis_fr", "cordis_h2020", "tam", "scdl_subventions", "scdl_hors_schema", "subv_regions", "fts_fr", "annexe_jaune", "occitanie_subventions", "idf_associations",
         "idf_entreprises", "cdc_subventions", "ademe_programmes_etat", "inov_laureats", "fonds_ue_regions", "aap_eu", "aap_idf",
         "aap_occitanie", "aap_anr_dgpie", "aap_tee", "eurostat",
         "insee_climat", "insee_creations", "insee_defaillances", "bodacc", "cdc_laureats", "insee_bdm", "eurostat_long", "budget_plf", "budget_etat", "sirene")


# Compression des fichiers de la version (publiés sur `donnees-fr`) : zstd niveau 9 réduit la table des aides d'environ 40 %
# par rapport à snappy (54 -> 33 Mo en 2026-S52) ; GitHub refuse tout fichier de plus de 100 Mo. Lecture inchangée.
PARQUET = {"compression": "zstd", "compression_level": 9}

def version_of(today: date) -> str:
    iso = today.isocalendar()
    return f"{iso.year}-S{iso.week:02d}"


def default_collectors() -> dict[str, Callable]:
    """Un collecteur par module de `frstrat.collecte.sources` (NAME et collect), dans l'ordre de `ORDRE`."""
    import importlib
    modules = {"insee_climat": "insee"}              # le module `insee` porte la source `insee_climat`
    out = {}
    for n in ORDRE:
        if n == "sirene" or n not in TABLE_OF:
            continue
        m = importlib.import_module(f"frstrat.collecte.sources.{modules.get(n, n)}")
        out[m.NAME] = m.collect
    return out


def _alert_default(title: str, body: str):
    from eustrat.update.alert import open_issue
    return open_issue(title, body)


def _empty(columns: dict) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype="object") for c in columns})


def _concat(frames: list[pd.DataFrame], table: str) -> pd.DataFrame:
    cols = COLUMNS[table]
    frames = [f for f in frames if len(f)]
    if not frames:
        return _empty(cols)
    return pd.concat(frames, ignore_index=True)


def _raw_info(record: dict, df: pd.DataFrame) -> tuple[list[str], str | None]:
    """Colonnes brutes (relevées par le collecteur dans `inputs`) et empreinte du brut ; à défaut, `df`."""
    ins = record.get("inputs", {}).values()
    cols = sorted({str(c) for i in ins for c in (i.get("colonnes") or [])}) or list(df.columns)
    shas = sorted(i["sha256"] for i in ins if i.get("sha256"))
    sha = shas[0] if len(shas) == 1 else (hashlib.sha256("".join(shas).encode()).hexdigest() if shas else None)
    return cols, sha


def _ids_connus(journal_dir: Path, version: str) -> set[str]:
    """Identifiants d'actualités déjà parus dans les journaux des semaines précédentes."""
    ids: set[str] = set()
    for p in sorted(journal_dir.glob("*.json")) if journal_dir.is_dir() else []:
        if p.stem >= version:
            continue
        try:
            ids |= {str(x["id"]) for x in json.loads(p.read_text(encoding="utf-8")).get("actualites", [])}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return ids


def _priorite_sirene(aides: pd.DataFrame, today: date) -> dict | None:
    """Ordre de résolution des SIREN (HF-81) : montant d'aide dans les dispositifs « inconnue » de la stratégie publiée, puis
    dans les dispositifs classés, puis le reste ; par montant décroissant sans stratégie. Calculé sur les aides non masquées
    de la collecte en cours, qui portent encore les SIREN à résoudre (la table publiée les a déjà masqués). Un échec de ce
    calcul ne bloque pas la collecte (ordre par défaut)."""
    try:
        from frstrat import dispositifs
        a = dispositifs.assign(aides, dispositifs.load())
        annees = range(today.year - sirene.FENETRE_ANNEES, today.year)
        return sirene.scores_priorite(a, sirene.statuts_courants(), annees)
    except Exception:
        return None


def hebdo(today: date, base: Path | None = None, sources: list[str] | None = None, *,
          collectors: dict[str, Callable] | None = None, sirene_fetch: Callable | None = None,
          sirene_max: int | None = None, journal_dir: Path | None = None, alert: Callable | None = None,
          raw_dir: Path | None = None, cache_dir: Path | None = None, stock_fns: tuple | None = None) -> dict:
    base = Path(base) if base is not None else lecture.BASE
    raw_dir = Path(raw_dir) if raw_dir is not None else base.parent / "raw"
    cache_dir = Path(cache_dir) if cache_dir is not None else base.parent / "cache" / "sirene"
    journal_dir = Path(journal_dir) if journal_dir is not None else RESULTS / "collecte" / "journal"
    alert = alert or _alert_default
    stock_reel = collectors is None and stock_fns is None      # production : le stock Sirene est téléchargé (une fois par mois)
    collectors = collectors if collectors is not None else default_collectors()
    cfg = copy.deepcopy(settings()["collecte"])        # `settings()` est partagé (lru_cache) : jamais modifié
    enabled = [n for n in ORDRE if cfg["sources"].get(n, {}).get("enabled")]
    chosen = [n for n in ORDRE if n in sources] if sources is not None else enabled
    if sirene_max is not None:
        cfg["sources"]["sirene"]["max_par_semaine"] = sirene_max

    version = version_of(today)
    prev_v = max((v for v in lecture.versions(base) if v < version), default=None)
    prev_m = lecture.manifest(prev_v, base) if prev_v else None
    prev_dir = base / prev_v if prev_v else None
    tmp = base / f"{version}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)

    manifest_src: dict[str, dict] = {}
    alertes: list[str] = []

    # versions où chercher la dernière donnée valide d'une source : (a) la version de la même semaine déjà publiée
    # (relance après un échec partiel), sinon (b) la version précédente. Lues avant tout remplacement de `final`.
    candidates: list[tuple[Path, dict, str]] = []
    if (base / version / "manifest.json").is_file():
        try:
            candidates.append((base / version, json.loads((base / version / "manifest.json").read_text(
                encoding="utf-8")), version))
        except (OSError, ValueError):
            pass
    if prev_v and prev_m:
        candidates.append((prev_dir, prev_m, prev_v))

    def reprise(name: str, cause: str, statut: str = "reprise") -> None:
        table = TABLE_OF[name]
        for vdir, vman, vlabel in candidates:
            prev = (vman.get("sources") or {}).get(name)
            src_file = vdir / table / f"{name}.parquet"
            # une source valide : ok, reprise ou simplement non demandée (donnée recopiée) avec son parquet
            if prev and prev.get("statut") in ("ok", "reprise", "non_demandee") and src_file.is_file():
                (tmp / table).mkdir(exist_ok=True)
                shutil.copy2(src_file, tmp / table / f"{name}.parquet")
                qf = vdir / "quarantaine" / f"{name}.parquet"
                if qf.is_file():
                    (tmp / "quarantaine").mkdir(exist_ok=True)
                    shutil.copy2(qf, tmp / "quarantaine" / f"{name}.parquet")
                if vlabel == version:
                    # même semaine : la donnée est celle de cette semaine, elle garde son statut d'origine
                    # (ok reste ok, avec durée, colonnes, sha) ; seul `reprise_de` d'origine est conservé
                    keep = {k: v for k, v in prev.items() if k != "erreur"}
                    if keep.get("reprise_de") == version:      # manifeste hérité : donnée déjà de cette semaine
                        keep.update(statut="ok", reprise_de=None)
                    if cause != "non demandée":
                        keep["erreur"] = cause
                    manifest_src[name] = keep
                    return
                manifest_src[name] = {**{k: prev.get(k) for k in ("lignes", "colonnes_sha", "colonnes", "sha256_brut", "ecartees", "nettoyage")},
                                      "statut": statut, "reprise_de": prev.get("reprise_de") or vlabel,
                                      "erreur": cause}
                return
        # source non demandée et jamais collectée : pas un échec
        manifest_src[name] = {"statut": "non_demandee" if statut == "non_demandee" else "echec", "lignes": 0,
                              "colonnes_sha": None, "sha256_brut": None, "reprise_de": None, "erreur": cause}

    for name in [n for n in chosen if n != "sirene"]:
        t0 = time.monotonic()
        if name not in collectors:
            reprise(name, "collecteur inconnu")
            alertes.append(f"{name} : collecteur inconnu.")
            continue
        try:
            with runlog.run(f"collecte.{name}") as r:
                df = collectors[name](r, raw_dir)
            cols, sha = _raw_info(r.record, df)
            table = TABLE_OF[name]
            quar, bilan = None, None
            if table == "aides" and len(df):          # nettoyage (HF-94) : après la lecture brute, avant validation et dédoublonnage
                df, quar, bilan = nettoyage.appliquer(df, name, today)
            ctl = controles.compare(prev_m, name, df, cols, (cfg.get("colonnes_acceptees") or {}).get(name))
            alertes += ctl
            if any(controles.COLONNES + "." in a or controles.COLONNES + " (" in a for a in ctl):
                reprise(name, "colonnes changées : source arrêtée, aucune ligne lue")
                continue
            ecartees = int(df.attrs.get("dropped", 0))
            df = validate(df, COLUMNS[table], table) if len(df) else df
            (tmp / table).mkdir(exist_ok=True)
            df.to_parquet(tmp / table / f"{name}.parquet", index=False, **PARQUET)
            if quar is not None:
                (tmp / "quarantaine").mkdir(exist_ok=True)
                quar = quar.assign(version=version)
                validate(quar, QUARANTAINE_COLUMNS, "quarantaine").to_parquet(tmp / "quarantaine" / f"{name}.parquet", index=False, **PARQUET)
            manifest_src[name] = {"statut": "ok", "lignes": int(len(df)), "colonnes_sha": controles.colonnes_sha(cols),
                                  "colonnes": cols, "sha256_brut": sha, "reprise_de": None,
                                  "ecartees": ecartees, "duree_s": round(time.monotonic() - t0, 1)}
            if bilan is not None:
                manifest_src[name]["nettoyage"] = bilan
        except Exception as e:      # une source en échec n'arrête pas les autres
            cause = f"{type(e).__name__}: {e}"
            alertes.append(f"{name} : échec ({cause}).")
            reprise(name, cause)

    # sources actives non demandées (--sources) : version précédente reprise telle quelle, sans alerte
    for name in [n for n in enabled if n not in chosen and n != "sirene" and n in TABLE_OF]:
        reprise(name, "non demandée", statut="non_demandee")

    # --- aides : dédoublonnage, Sirene, masquage -------------------------------------------------------------
    parts = []
    for name, table in TABLE_OF.items():
        p = tmp / table / f"{name}.parquet"
        if table == "aides" and p.is_file():
            parts.append(validate(pd.read_parquet(p), AIDES_COLUMNS, "aides"))
    aides = _concat(parts, "aides")
    if len(aides):
        aides = dedup.cross_source(validate(aides, AIDES_COLUMNS, "aides"))
    sirens = set(aides["siren"].dropna().astype(str)) - {masque.MASQUE} if len(aides) else set()
    t0 = time.monotonic()
    scfg = cfg["sources"]["sirene"]
    sirene_actif = "sirene" in chosen
    # Sirene en masse (HF-94), AVANT l'API : activité, nature juridique, catégorie et personne physique pour tous les SIREN des
    # aides. Les personnes physiques connues du stock ne sont pas envoyées à l'API (elles sont masquées quoi qu'il arrive) :
    # le quota hebdomadaire sert aux autres SIREN, même dans une session neuve où le cache publié ne les contient plus.
    stock_info, extrait, exclure = None, None, set()
    if sirene_actif and len(aides) and cfg["sources"].get("sirene_stock", {}).get("enabled") and (stock_reel or stock_fns):
        with runlog.run("collecte.sirene_stock") as rs:
            tel, url = (stock_fns if stock_fns else (None, None))
            extrait, stock_info = sirene_stock.update(rs, sirens, cache_dir.parent / "sirene_stock", today, tel, url)
        exclure = sirene_stock.personnes_physiques(extrait)
    elif len(aides) and (cache_dir.parent / "sirene_stock" / "extrait.parquet").is_file():
        # Collecte sans Sirene (une seule source demandée, par exemple) : l'extrait déjà présent fait foi quand même, sinon une
        # personne physique que seul le stock reconnaît resterait « vérifiée » dans la table des entreprises.
        extrait = pd.read_parquet(cache_dir.parent / "sirene_stock" / "extrait.parquet")
        exclure = sirene_stock.personnes_physiques(extrait)
    try:
        prio = _priorite_sirene(aides, today) if sirene_actif and len(aides) else None
        with runlog.run("collecte.sirene") as r:
            ent = sirene.update(r, sirens - exclure, cache_dir, scfg["max_par_semaine"] if sirene_actif else 0, today,
                                fetch=sirene_fetch, priorite=prio)
        restants = r.record["counts"].get("sirene_restants", 0)
        arret = r.record["counts"].get("sirene_arret")
        if arret:
            alertes.append("sirene : " + ("coupure réseau persistante" if arret == "reseau" else f"HTTP {arret}")
                           + f", arrêt propre après {r.record['counts'].get('sirene_resolus', 0)} SIREN résolus "
                           "(cache conservé, reprise à la prochaine exécution).")
        if not sirene_actif and "sirene" in enabled:
            for vdir, vman, vlabel in candidates:        # non demandée : statut de la version reprise (même semaine)
                prev = (vman.get("sources") or {}).get("sirene")
                if prev:
                    manifest_src["sirene"] = (dict(prev) if vlabel == version else
                                              {**prev, "statut": "non_demandee", "reprise_de": vlabel})
                    break
            else:
                manifest_src["sirene"] = {"statut": "non_demandee", "lignes": int(len(ent)), "colonnes_sha": None,
                                          "sha256_brut": None, "reprise_de": None, "erreur": "non demandée"}
        if sirene_actif:
            manifest_src["sirene"] = {"statut": "ok", "lignes": int(len(ent)), "restants": int(restants),
                                      "colonnes_sha": None, "sha256_brut": None, "reprise_de": None,
                                      "resolus": int(r.record["counts"].get("sirene_resolus", 0)),
                                      **({"arret": arret} if arret else {}),
                                      "duree_s": round(time.monotonic() - t0, 1)}
    except Exception as e:
        cause = f"{type(e).__name__}: {e}"
        alertes.append(f"sirene : échec ({cause}).")
        with runlog.run("collecte.sirene.cache") as r:     # le cache existant reste utilisable
            ent = sirene.update(r, sirens, cache_dir, 0, today, fetch=sirene_fetch)
        manifest_src["sirene"] = {"statut": "echec", "lignes": int(len(ent)), "colonnes_sha": None,
                                  "sha256_brut": None, "reprise_de": None, "erreur": cause}
    if extrait is not None:
        ent = validate(sirene_stock.fusionner(ent, extrait), ENTREPRISES_COLUMNS, "entreprises")
        if stock_info and stock_info.get("statut") == "echec":
            alertes.append(f"sirene_stock : {stock_info.get('erreur')} (extrait précédent conservé).")
        if stock_info and "sirene" in manifest_src:
            manifest_src["sirene"]["stock"] = stock_info
    if len(aides):
        aides_pub, ent_pub = masque.apply(aides, ent)
    else:
        aides_pub, ent_pub = aides, ent
    # Les fichiers par source sont publiés avec la version (dépôt public) : même masquage que la table consolidée, pour qu'aucun
    # SIREN de personne physique ni texte libre d'une ligne masquée n'y reste. Une source reprise la semaine suivante repart de
    # ces fichiers masqués (fail-safe : un SIREN masqué ne redevient jamais visible par la reprise).
    for name, table in TABLE_OF.items():
        p = tmp / table / f"{name}.parquet"
        if table == "aides" and p.is_file():
            part = validate(pd.read_parquet(p), AIDES_COLUMNS, "aides")
            if len(part):
                part = validate(masque.apply(part, ent)[0], AIDES_COLUMNS, "aides")
            part.reset_index(drop=True).to_parquet(p, index=False, **PARQUET)
    # HF-108 : les titres d'appels à projets (autre texte libre publié), dans les fichiers par source comme dans la table consolidée
    for p in sorted((tmp / "aap").glob("*.parquet")):
        masque.masquer_textes(pd.read_parquet(p)).to_parquet(p, index=False, **PARQUET)
    doublons = aides_pub["doublons"] if "doublons" in aides_pub.columns else None
    aides_pub = validate(aides_pub, AIDES_COLUMNS, "aides").reset_index(drop=True)
    if doublons is not None:
        aides_pub["doublons"] = doublons.astype("string").values
    ent_pub = validate(ent_pub, ENTREPRISES_COLUMNS, "entreprises")

    publies = {"aides": aides_pub, "entreprises": ent_pub}
    for table in ("contexte", "contexte_long", "budget", "budget_etat", "aap", "quarantaine"):
        frames = [pd.read_parquet(p) for p in sorted((tmp / table).glob("*.parquet"))] if (tmp / table).is_dir() else []
        publies[table] = validate(_concat(frames, table), COLUMNS[table], table).reset_index(drop=True)
    for table, df in publies.items():
        df.to_parquet(tmp / f"{table}.parquet", index=False, **PARQUET)

    ok = all(v["statut"] == "ok" for v in manifest_src.values())
    statut = "complete" if ok else "partielle"
    # qualité des données (HF-92) : comparée à la version précédente, à défaut à l'exécution précédente de la même semaine
    ref_m = prev_m or next((m for _, m, lab in candidates if lab == version), None)
    prev_src = (ref_m or {}).get("sources") or {}
    try:
        quals = qualite.evaluer_version(tmp, manifest_src, TABLE_OF, prev_src, today)
        for nom, q in quals.items():
            manifest_src[nom]["qualite"] = q
        trans = qualite.transitions(quals, {k: v.get("qualite") for k, v in prev_src.items() if v.get("qualite")} or None)
        resume_q = qualite.synthese(quals)
    except Exception as e:          # la surveillance ne doit jamais faire échouer la collecte
        alertes.append(f"qualité : calcul impossible ({type(e).__name__}).")
        trans, resume_q = [], None
    manifest = {"version": version, "date": today.isoformat(), "statut": statut, "sources": manifest_src,
                "alertes": alertes, "lignes": {t: int(len(d)) for t, d in publies.items()}}
    bilans = {k: v["nettoyage"] for k, v in manifest_src.items() if v.get("nettoyage")}
    if bilans:
        manifest["nettoyage"] = {"statut": "approuvee (HF-94)", "total": {
            k: round(sum(b.get(k, 0) for b in bilans.values()), 2) for k in
            ("lignes_lues", "corrigees", "nettees", "quarantaine", "doublons_retires", "doublons_probables", "ajustements_negatifs",
             "montant_avant_eur", "montant_apres_eur")}, "natures_exclues_series": nettoyage.charger()["natures_exclues_series"]}
    if resume_q is not None:
        manifest["qualite"] = resume_q
        manifest["transitions_qualite"] = trans
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")

    # --- journal : sur les aides masquées, comparées à la semaine précédente ---------------------------------
    prev_aides = None
    if prev_v and (prev_dir / "aides.parquet").is_file():
        prev_aides = pd.read_parquet(prev_dir / "aides.parquet")
    prev_aap = None
    if prev_v and (prev_dir / "aap.parquet").is_file():
        prev_aap = pd.read_parquet(prev_dir / "aap.parquet")
    prev_be = None
    if prev_v and (prev_dir / "budget_etat.parquet").is_file():
        prev_be = pd.read_parquet(prev_dir / "budget_etat.parquet")
    jr = journal.semaine(prev_aides, aides_pub, version, None,
                         extra={"statut": statut, "alertes": alertes,
                                "sources": {k: {x: v.get(x) for x in ("statut", "lignes", "reprise_de")}
                                            for k, v in manifest_src.items()}})
    jr["actualites"] = actualites.actualites(aides_pub, publies["contexte"], publies["budget"], manifest, jr,
                                             precedent=prev_m, connues=_ids_connus(journal_dir, version),
                                             aap=publies["aap"], aap_precedent=prev_aap,
                                             budget_etat=publies.get("budget_etat"), budget_etat_precedent=prev_be)
    journal.ecrire(jr, version, journal_dir)

    final = base / version
    old_alertes, old_url = None, None
    if (final / "manifest.json").is_file():       # relance de la même semaine
        try:
            old = json.loads((final / "manifest.json").read_text(encoding="utf-8"))
            old_alertes, old_url = old.get("alertes"), old.get("alerte_url")
        except (OSError, ValueError):
            pass
    shutil.rmtree(final, ignore_errors=True)
    tmp.rename(final)
    if version >= max(lecture.versions(base), default=version):     # un rattrapage ne recule pas LATEST
        (base / "LATEST").write_text(version, encoding="utf-8")
    if alertes:
        if old_alertes == alertes:                 # mêmes alertes qu'à la précédente exécution : pas de nouvelle issue
            url = old_url
        else:
            try:
                url = alert(f"fr-strat collecte {version} : {len(alertes)} alerte(s)",
                            "\n".join(f"- {a}" for a in alertes))
            except Exception as e:     # l'alerte ne doit jamais faire échouer la collecte
                url = None
                manifest["alerte_erreur"] = jr["alerte_erreur"] = str(e)
                journal.ecrire(jr, version, journal_dir)
        manifest["alerte_url"] = url
        (final / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False), encoding="utf-8")
    manifest["journal"] = jr
    return manifest
