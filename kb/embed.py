"""Local embeddings via fastembed (no API, offline)."""
from __future__ import annotations

import threading
from functools import lru_cache

from . import config

# kb-api runs requests in a thread pool; concurrent ONNX runs each allocate
# their own activations, so one model call at a time keeps memory bounded.
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=config.EMBED_MODEL)


def embed(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    with _lock:
        return [v.tolist() for v in _model().embed(texts, batch_size=config.EMBED_BATCH)]


def embed_query(text: str) -> list[float]:
    """Query-space embedding (FastEmbed query_embed, not passage embed)."""
    with _lock:
        vector = next(_model().query_embed(text))
    return vector.tolist()
