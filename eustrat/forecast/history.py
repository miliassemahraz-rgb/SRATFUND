"""Historique 2021-2022 des appels (J6, H-27) : classés avec la méthode Q1 et la taxonomie figée v1, dans un dossier
à part (results/q1/historique). Les résultats Q1 validés ne sont pas touchés."""
from __future__ import annotations

import pandas as pd

from ..config import PROCESSED, RESULTS
from ..matching.q1 import run_q1
from ..sources import ft

HIST = RESULTS / "q1" / "historique"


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
    from ..config import CONFIG_DIR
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
    import json
    from ..config import CONFIG_DIR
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
