"""Historique 2021-2022 des appels (J6, H-27) : classés avec la méthode Q1 et la taxonomie figée v1, dans un dossier
à part (results/q1/historique). Les résultats Q1 validés ne sont pas touchés."""
from __future__ import annotations

import json
import os
import shutil

import pandas as pd
import yaml

from ..config import CONFIG_DIR, PROCESSED, RESULTS, settings
from ..corpus.candidates import verify_celex
from ..corpus.collect import cellar_items, collect_one
from ..http import SourceError
from ..matching.q1 import run_q1
from ..sources import ft

HIST = RESULTS / "q1" / "historique"

# H-38 : programmes de travail 2020 et 2021, ajoutés à l'historique figé avec la méthode de l'historique.
AJOUT_YAML = CONFIG_DIR / "corpus_ajout_2020_2021.yaml"
METHODE_REFERENCE = {
    "run_id": "20261205T122831Z-8bde28",
    "extraction": {"model": "claude-haiku-5-5", "effort": "low", "prompt_version": "e5ff0721a2ed"},
    "rattachement": {"model": "claude-haiku-5-5", "effort": "low", "prompt_version": "fae1c6355796"},
}


def prepare(calls: pd.DataFrame, window: str) -> pd.DataFrame:
    """Colonnes attendues par run_q1 (comme dataset.py) : texte classable, année d'ouverture, fenêtre."""
    calls = calls.copy()
    calls["has_text"] = calls.description.fillna("").str.len() > 200
    calls["opening_year"] = calls.opening_date.astype(str).str[:4].astype(int)
    calls["window"] = window
    return calls


def history_calls(run, since: str = "2021-01-01", until: str = "2022-12-31") -> pd.DataFrame:
    calls = ft.collect_calls(since, run=run)
    calls = prepare(calls[calls.opening_date.astype(str).str[:10] <= until].reset_index(drop=True), "historique")
    calls.to_parquet(PROCESSED / "calls_2021_2022.parquet", index=False)
    run_q1(run, calls=calls, out_dir=HIST, tag="q1-historique")
    return calls


def history_candidates(force: bool = False):
    """Liste des communications 2021-2023 (même règle d'inclusion que le corpus v1), à relire puis figer."""
    from ..corpus.candidates import list_candidates
    path = CONFIG_DIR / "corpus_candidates_2021_2023.csv"
    if path.exists() and not force:
        raise SystemExit(f"{path} existe déjà (liste figée). Utiliser --force pour la régénérer.")
    df = list_candidates("2021-01-01", "2023-12-31")
    df.to_csv(path, index=False)
    return df


def history_texts(run, reuse_texts: bool = False) -> pd.DataFrame:
    """Textes 2021-2023 : collecte, segmentation, extraction, rattachement aux priorités v1 (sans en créer).

    Un rattachement antérieur (results/taxonomy/v1/historique) est réutilisé : seuls les engagements nouveaux
    passent au modèle, les anciens gardent identifiant et priorité. `reuse_texts` : réextraction sur les textes
    déjà collectés et segmentés (mêmes passages, réponses d'extraction en cache), sans nouvelle collecte."""
    from ..corpus.collect import collect
    from ..corpus.segment import segment_all
    from ..taxonomy.extract import extract_commitments
    from ..taxonomy.freeze import current
    from . import assign as A
    HIST_PROCESSED, HIST_RESULTS = A.HIST_PROCESSED, A.HIST_RESULTS
    HIST_PROCESSED.mkdir(parents=True, exist_ok=True)
    HIST_RESULTS.mkdir(parents=True, exist_ok=True)
    man_p, units_p, com_p = (HIST_PROCESSED / f for f in ("corpus_manifest.parquet", "corpus_units.parquet",
                                                           "commitments.parquet"))
    if reuse_texts:
        man = pd.read_parquet(man_p)
    else:
        man = collect("2021-01-01", "2023-12-31", run, manifest_path=man_p,
                      candidates_csv=CONFIG_DIR / "corpus_candidates_2021_2023.csv",
                      fixed_yaml=CONFIG_DIR / "corpus_fixed_2021_2023.yaml")
        v1 = set(pd.read_parquet(PROCESSED / "corpus_manifest.parquet").doc_id)
        man = man[~man.doc_id.isin(v1) & (man.date.astype(str) <= "2023-12-31")]   # déjà dans le corpus v1 : écarté
        man.to_parquet(man_p, index=False)
        segment_all(manifest_path=man_p, units_path=units_p)
    out_p = HIST_RESULTS / "commitments_assigned.parquet"
    old = pd.read_parquet(out_p) if out_p.exists() else None
    com = extract_commitments(run, units_path=units_p, manifest_path=man_p, out_path=com_p)
    com["commitment_id"] = "H" + com.commitment_id.astype(str)   # identifiants distincts de ceux de la v1
    m = man.set_index("doc_id")
    com["date"], com["doc_type"], com["url"] = (com.doc_id.map(m.date), com.doc_id.map(m.type),
                                                com.doc_id.map(m.url))
    out, reuse = A.assign_reusing(com, old, current(), run, purpose="historique-assign")
    out.to_parquet(out_p, index=False)
    meta = {"run_id": run.id, "documents": int((man.status == "ok").sum()),
            "documents_echec": int((man.status != "ok").sum()), "engagements": len(out),
            "rattaches": int(out.priority_id.notna().sum()), "hors_taxonomie": int(out.priority_id.isna().sum()),
            "par_type": man[man.status == "ok"].type.value_counts().to_dict()}
    if reuse:
        meta["reextraction"] = {"run_id": run.id, **reuse}
    (HIST_RESULTS / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    run.count("historique_textes", meta)
    return out


def check_method() -> None:
    """Refuse l'ajout si modèle, effort ou version de consigne diffèrent de ceux de l'historique."""
    from ..taxonomy import extract, recover
    llm = settings()["llm"]
    ecarts = []
    for etape, cle, version in (("extraction", "extraction", extract.PROMPT_VERSION),
                                ("rattachement", "classification", recover.PROMPT_VERSION)):
        actuel = {"model": llm["models"][cle], "effort": llm["effort"][cle], "prompt_version": version}
        ecarts += [f"{etape} {k} = {actuel[k]} au lieu de {v}" for k, v in METHODE_REFERENCE[etape].items()
                   if actuel[k] != v]
    if ecarts:
        raise RuntimeError("méthode différente de l'historique : " + " ; ".join(ecarts))


def _appended(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """`old` suivi de `new`, aux colonnes et types de `old` ; les lignes existantes sont contrôlées inchangées."""
    old = old.reset_index(drop=True)
    out = pd.concat([old, new.reindex(columns=old.columns).astype(old.dtypes)], ignore_index=True)
    pd.testing.assert_frame_equal(out.iloc[:len(old)], old)
    return out


def add_flagship_documents(run, yaml_path=AJOUT_YAML, llm=None) -> dict:
    """Ajout seul à l'historique figé des documents phares de `yaml_path` (H-38).

    CELEX vérifiés (introuvable ou non conforme : signalé, jamais remplacé), même méthode que l'historique, lignes
    existantes inchangées. Une erreur de source, ou tout avertissement de l'extraction ou du rattachement (lot en
    échec), interrompt l'ajout avant toute écriture dans l'historique."""
    from ..corpus.segment import segment_text
    from ..taxonomy.extract import extract_commitments
    from ..taxonomy.freeze import current
    from . import assign as A
    check_method()
    docs = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))["documents"]
    com_p, man_p, units_p = (A.HIST_PROCESSED / f"{n}.parquet"
                             for n in ("commitments", "corpus_manifest", "corpus_units"))
    out_p, meta_p = A.HIST_RESULTS / "commitments_assigned.parquet", A.HIST_RESULTS / "meta.json"
    man, old = pd.read_parquet(man_p), pd.read_parquet(out_p)

    verified, unknown, present, todo = [], [], [], []
    for d in docs:
        try:
            v = verify_celex(d["celex"], d["verifier_titre"], d["date"])
        except SourceError as e:
            raise RuntimeError(f"vérification de {d['celex']} : {e} ; ajout interrompu, rien n'est écrit") from e
        if v["statut"] != "vérifiée":
            run.warn(f"{d['celex']} : référence {v['statut']}, document ignoré (aucun remplacement)")
            unknown.append(v)
            continue
        verified.append(v)
        if d["doc_id"] in set(man.doc_id):
            present.append(d["doc_id"])
        elif d["doc_id"] in set(old.doc_id):      # le manifeste est remplacé en dernier : ajout interrompu
            raise RuntimeError(f"historique incohérent : {d['doc_id']} a des engagements rattachés mais n'est pas "
                               "au manifeste ; restaurer les fichiers d'historique, rien n'est écrit")
        else:
            todo.append(d)
    res = {"ajoutes": [], "deja_presents": present, "introuvables": unknown, "engagements": 0, "rattaches": 0,
           "ids": []}
    if not todo:
        return res

    try:
        items = cellar_items([d["celex"] for d in todo])
    except SourceError as e:
        raise RuntimeError(f"liste des fichiers CELLAR : {e} ; ajout interrompu, rien n'est écrit") from e
    collected = []
    for d in todo:
        try:
            collected.append(collect_one(d, items))
        except SourceError as e:
            raise RuntimeError(f"collecte de {d['celex']} : {e} ; ajout interrompu, rien n'est écrit") from e
    new_man = pd.DataFrame([row for _, row in collected])
    new_units = pd.DataFrame([u for text, row in collected
                              for u in segment_text(row["doc_id"], text, is_pdf=row["format"] == "pdf")])

    # un lot en échec n'est signalé que par un avertissement : ne rien figer d'incomplet
    n_warnings = len(run.record["warnings"])

    def check_complete():
        if added := len(run.record["warnings"]) - n_warnings:
            raise RuntimeError(f"{added} avertissement(s) pendant l'extraction ou le rattachement (voir le journal "
                               "d'exécution) ; ajout interrompu, rien n'est écrit")

    tmp = A.HIST_PROCESSED / f"ajout_{run.id}"
    tmp.mkdir()
    try:
        new_man.to_parquet(tmp / "corpus_manifest.parquet", index=False)
        new_units.to_parquet(tmp / "corpus_units.parquet", index=False)
        com = extract_commitments(run, llm=llm, units_path=tmp / "corpus_units.parquet",
                                  manifest_path=tmp / "corpus_manifest.parquet",
                                  out_path=tmp / "commitments.parquet")
    finally:
        shutil.rmtree(tmp)
    if com.empty:
        check_complete()
        raise RuntimeError("aucun engagement extrait ; ajout interrompu, rien n'est écrit")

    old_com = pd.read_parquet(com_p)
    start = max(int(x.commitment_id.str.extract(r"(\d+)$")[0].astype(int).max()) for x in (old, old_com))
    numbers = [f"C{i:06d}" for i in range(start + 1, start + 1 + len(com))]
    com = com.assign(commitment_id=numbers)
    m = new_man.set_index("doc_id")
    hist = com.assign(commitment_id=["H" + i for i in numbers], date=com.doc_id.map(m.date),
                      doc_type=com.doc_id.map(m.type), url=com.doc_id.map(m.url))
    assigned = A.assign(hist, current(), run, llm=llm, purpose="historique-assign")
    check_complete()
    assigned["added_reextraction"] = False

    frames = {out_p: _appended(old, assigned), units_p: _appended(pd.read_parquet(units_p), new_units),
              com_p: _appended(old_com, com), man_p: _appended(man, new_man)}
    res.update(ajoutes=[d["doc_id"] for d in todo], engagements=len(assigned),
               rattaches=int(assigned.priority_id.notna().sum()),
               ids=[assigned.commitment_id.iloc[0], assigned.commitment_id.iloc[-1]])
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    meta.setdefault("ajouts", []).append(
        {"run_id": run.id, "objet": "programmes de travail 2020 et 2021 (H-38)", "documents": res["ajoutes"],
         "celex_verifies": verified, "introuvables": unknown, "engagements": res["engagements"],
         "rattaches": res["rattaches"], "ids": res["ids"], "methode": METHODE_REFERENCE})
    for path, df in frames.items():          # tout est écrit à côté avant de remplacer les fichiers
        df.to_parquet(path.with_name(path.name + ".tmp"), index=False)
    meta_p.with_name("meta.json.tmp").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    for path in sorted([*frames, meta_p], key=lambda p: p == man_p):   # manifeste en dernier
        os.replace(path.with_name(path.name + ".tmp"), path)
    run.count("historique_ajout", res)
    return res
