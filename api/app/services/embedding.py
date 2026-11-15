"""Embeddings. FastEmbed (local, CPU/ONNX) is used for both ingestion and queries."""

import threading
from typing import Protocol

import numpy as np


class Embedder(Protocol):
    dim: int

    def embed_passages(self, texts: list[str]) -> list[np.ndarray]: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class FastEmbedEmbedder:
    """Lazy-loading wrapper so importing the app does not download/load the model."""

    def __init__(self, model_name: str, dim: int, cache_dir: str | None = None) -> None:
        self.model_name = model_name
        self.dim = dim
        self._cache_dir = cache_dir
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    model = TextEmbedding(model_name=self.model_name, cache_dir=self._cache_dir)
                    probe = next(iter(model.embed(["dimension probe"])))
                    if len(probe) != self.dim:
                        raise RuntimeError(
                            f"model {self.model_name} produces {len(probe)}-dim vectors "
                            f"but EMBEDDING_DIM={self.dim}"
                        )
                    self._model = model
        return self._model

    def warmup(self) -> None:
        self._load()

    def embed_passages(self, texts: list[str]) -> list[np.ndarray]:
        if not texts:
            return []
        return [np.asarray(v, dtype=np.float32) for v in self._load().passage_embed(texts)]

    def embed_query(self, text: str) -> np.ndarray:
        return np.asarray(next(iter(self._load().query_embed(text))), dtype=np.float32)
