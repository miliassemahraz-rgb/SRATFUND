"""Embeddings multilingues locaux (gratuits et reproductibles), avec cache disque par empreinte du texte."""
from __future__ import annotations

import hashlib
import os

import numpy as np

from .config import CACHE, settings

os.environ.setdefault("HF_HOME", str(CACHE / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

_model = None


def model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(settings()["embeddings"]["model"], device="cpu")
    return _model


def embed(texts: list[str], kind: str = "query") -> np.ndarray:
    """kind : 'query' (textes courts symétriques, priorités) ou 'passage' (descriptions d'appels, de projets)."""
    name = settings()["embeddings"]["model"]
    store = CACHE / "emb" / hashlib.sha1(f"{name}|{kind}".encode()).hexdigest()[:12]
    store.mkdir(parents=True, exist_ok=True)
    keys = [hashlib.sha1(t.encode()).hexdigest() for t in texts]
    out = np.zeros((len(texts), 768), dtype=np.float32)
    todo = []
    for i, k in enumerate(keys):
        f = store / f"{k}.npy"
        if f.exists():
            out[i] = np.load(f)
        else:
            todo.append(i)
    if todo:
        vecs = model().encode([f"{kind}: {texts[i]}" for i in todo], batch_size=settings()["embeddings"]["batch_size"],
                              normalize_embeddings=True, show_progress_bar=len(todo) > 500)
        for i, v in zip(todo, vecs):
            out[i] = v
            np.save(store / f"{keys[i]}.npy", v.astype(np.float32))
    return out
