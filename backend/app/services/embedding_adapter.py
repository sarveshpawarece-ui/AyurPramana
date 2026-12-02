"""Provider-independent EmbeddingAdapter interface and deterministic MockEmbeddingAdapter.

NOTE: MockEmbeddingAdapter is strictly a technical test/development fixture.
It does NOT represent real semantic understanding or an Ayurveda embedding model.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Protocol


class EmbeddingAdapterError(Exception):
    """Base error for embedding adapter transport, auth, rate-limit, timeout, or format failures."""


class EmbeddingProviderUnavailableError(EmbeddingAdapterError):
    """Raised when the configured embedding provider cannot be reached."""


class EmbeddingAuthenticationError(EmbeddingAdapterError):
    """Raised when embedding provider authentication fails."""


class EmbeddingRateLimitError(EmbeddingAdapterError):
    """Raised when the embedding provider rejects a request due to rate limiting."""


class EmbeddingTimeoutError(EmbeddingAdapterError):
    """Raised when an embedding request exceeds the configured timeout."""


class EmbeddingResponseError(EmbeddingAdapterError):
    """Raised when an embedding provider returns malformed data, wrong dimensions, or non-finite values."""


def validate_embedding_vector(
    vector: Sequence[float],
    expected_dimension: int,
) -> list[float]:
    """Validate vector length, numeric types, and finiteness (no NaN/Inf)."""
    if expected_dimension <= 0:
        raise ValueError("expected_dimension must be positive.")
    if isinstance(vector, (str, bytes, bytearray)) or not isinstance(vector, Sequence):
        raise EmbeddingResponseError("Embedding vector must be a sequence of numbers.")
    if len(vector) != expected_dimension:
        raise EmbeddingResponseError(
            f"Embedding dimension mismatch: expected {expected_dimension}, got {len(vector)}."
        )

    cleaned: list[float] = []
    for item in vector:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise EmbeddingResponseError("Embedding vector contains non-numeric value.")
        val = float(item)
        if math.isnan(val) or math.isinf(val):
            raise EmbeddingResponseError("Embedding vector contains NaN or infinite value.")
        cleaned.append(val)
    return cleaned


class EmbeddingAdapter(Protocol):
    """Provider-independent interface for text embeddings."""

    @property
    def model_id(self) -> str:
        """Identifier of the embedding model."""
        ...

    @property
    def dimension(self) -> int:
        """Expected vector dimension."""
        ...

    def embed_query(self, text: str) -> list[float]:
        """Generate an embedding vector for a single query string."""
        ...

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """Generate embedding vectors for a non-empty list of passages."""
        ...


class MockEmbeddingAdapter:
    """Deterministic offline embedding fixture using SHA-256 (NOT a semantic model)."""

    def __init__(
        self,
        *,
        model_id: str = "mock-embedding-dev",
        dimension: int = 16,
    ) -> None:
        if not model_id or not model_id.strip():
            raise ValueError("model_id must not be empty.")
        if dimension <= 0:
            raise ValueError("dimension must be positive.")
        self._model_id = model_id.strip()
        self._dimension = dimension

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int:
        return self._dimension

    def _embed_single(self, text: str) -> list[float]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Input text for embedding must be a non-empty string.")
        normalized = " ".join(text.strip().split())
        seed_base = f"{self._model_id}:{self._dimension}:{normalized}".encode("utf-8")

        raw: list[float] = []
        counter = 0
        while len(raw) < self._dimension:
            digest = hashlib.sha256(seed_base + counter.to_bytes(4, "big")).digest()
            for idx in range(0, len(digest), 4):
                if len(raw) >= self._dimension:
                    break
                chunk = int.from_bytes(digest[idx : idx + 4], "big", signed=False)
                # Map uint32 onto [-1.0, 1.0]
                raw.append((chunk / 2147483647.5) - 1.0)
            counter += 1

        norm = math.sqrt(sum(v * v for v in raw))
        if norm == 0.0:
            raw[0] = 1.0
            norm = 1.0
        unit_vec = [v / norm for v in raw]
        return validate_embedding_vector(unit_vec, self._dimension)

    def embed_query(self, text: str) -> list[float]:
        """Generate a deterministic normalized vector for a query."""
        return self._embed_single(text)

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """Generate deterministic normalized vectors for a list of passages."""
        if not isinstance(texts, list) or len(texts) == 0:
            raise ValueError("texts must be a non-empty list of strings.")
        return [self._embed_single(item) for item in texts]
