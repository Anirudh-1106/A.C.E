"""Text embeddings for semantic memory (local, via Ollama)."""

from __future__ import annotations

from typing import Literal, Protocol

import httpx
import numpy as np

from app.core.errors import ProviderUnavailable

Kind = Literal["document", "query"]


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str], kind: Kind) -> np.ndarray:
        """Return an (n, dim) float32 array of L2-normalised vectors."""
        ...

    async def aclose(self) -> None: ...


def normalise(mat: np.ndarray) -> np.ndarray:
    mat = np.asarray(mat, dtype=np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return mat / norms


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout_s: float = 30.0):
        self.model = model
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=timeout_s)
        # nomic-embed models are trained with task prefixes, which improves retrieval.
        self._prefixed = "nomic" in model

    def _prep(self, texts: list[str], kind: Kind) -> list[str]:
        if not self._prefixed:
            return texts
        prefix = "search_query: " if kind == "query" else "search_document: "
        return [prefix + t for t in texts]

    async def embed(self, texts: list[str], kind: Kind) -> np.ndarray:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        try:
            r = await self._client.post(
                "/api/embed", json={"model": self.model, "input": self._prep(texts, kind), "keep_alive": "30m"}
            )
        except httpx.HTTPError as e:
            raise ProviderUnavailable(f"Embedding model unreachable: {type(e).__name__}") from e
        if r.status_code == 404:
            raise ProviderUnavailable(f"Embedding model '{self.model}' not installed. Run: ollama pull {self.model}")
        if r.status_code >= 400:
            raise ProviderUnavailable(f"Embedding failed ({r.status_code})")
        vecs = r.json().get("embeddings") or []
        if len(vecs) != len(texts):
            raise ProviderUnavailable("Embedding response size mismatch")
        return normalise(np.array(vecs, dtype=np.float32))

    async def aclose(self) -> None:
        await self._client.aclose()
