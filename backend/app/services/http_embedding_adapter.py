"""OpenAI-compatible HTTP EmbeddingAdapter using httpx.

Security & Trust Boundaries:
- Requires HTTPS for all non-localhost endpoints (explicit localhost exception).
- Reads credentials via Pydantic SecretStr and never logs or exposes API keys.
- Never logs complete request payloads or sensitive passage/query text.
- Strictly validates response structure, vector counts, dimensions, and finiteness.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx
from pydantic import SecretStr

from app.services.embedding_adapter import (
    EmbeddingAuthenticationError,
    EmbeddingProviderUnavailableError,
    EmbeddingRateLimitError,
    EmbeddingResponseError,
    EmbeddingTimeoutError,
    validate_embedding_vector,
)

logger = logging.getLogger("ayurpramana.embedding_adapter")

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_embedding_endpoint_url(endpoint_url: str | None) -> str:
    """Validate embedding endpoint URL and enforce HTTPS for non-localhost hosts."""
    if endpoint_url is None or not endpoint_url.strip():
        raise ValueError("EMBEDDING_ENDPOINT_URL must be configured for HttpEmbeddingAdapter.")

    cleaned = endpoint_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()

    if scheme not in {"https", "http"} or not hostname:
        raise ValueError("EMBEDDING_ENDPOINT_URL must be a valid HTTP/HTTPS URL with a host.")

    if scheme == "http" and hostname not in _LOCALHOST_HOSTS:
        raise ValueError(
            "HTTPS is required for non-localhost EMBEDDING_ENDPOINT_URL endpoints."
        )

    return cleaned


class HttpEmbeddingAdapter:
    """Provider-independent OpenAI-compatible HTTP adapter for text embeddings."""

    def __init__(
        self,
        *,
        endpoint_url: str | None,
        model_id: str,
        dimension: int,
        api_key: SecretStr | None = None,
        timeout_seconds: float = 20.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = validate_embedding_endpoint_url(endpoint_url)
        self._embeddings_url = (
            self._base_url
            if self._base_url.endswith("/embeddings")
            else f"{self._base_url}/embeddings"
        )
        if not model_id or not model_id.strip():
            raise ValueError("EMBEDDING_MODEL_ID must not be empty.")
        if dimension <= 0:
            raise ValueError("EMBEDDING_DIMENSION must be positive.")
        if timeout_seconds <= 0:
            raise ValueError("EMBEDDING_TIMEOUT_SECONDS must be positive.")
        self._model_id = model_id.strip()
        self._dimension = dimension
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._transport = transport

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int:
        return self._dimension

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._api_key is not None:
            secret = self._api_key.get_secret_value().strip()
            if secret:
                headers["Authorization"] = f"Bearer {secret}"
        return headers

    def embed_query(self, text: str) -> list[float]:
        """Generate an embedding vector for a single query string."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Query text for embedding must be a non-empty string.")
        return self.embed_passages([text])[0]

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """Send an OpenAI-compatible embeddings request and strictly validate the response."""
        if not isinstance(texts, list) or len(texts) == 0:
            raise ValueError("texts must be a non-empty list of strings.")
        for item in texts:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("All passage texts for embedding must be non-empty strings.")

        payload = {
            "model": self._model_id,
            "input": texts,
        }

        try:
            with httpx.Client(
                timeout=httpx.Timeout(self._timeout_seconds),
                transport=self._transport,
            ) as client:
                response = client.post(
                    self._embeddings_url,
                    json=payload,
                    headers=self._build_headers(),
                )
        except httpx.TimeoutException as exc:
            logger.warning("Embedding endpoint request timed out.")
            raise EmbeddingTimeoutError("Embedding endpoint request timed out.") from exc
        except httpx.RequestError as exc:
            logger.warning("Embedding endpoint transport error: %s", type(exc).__name__)
            raise EmbeddingProviderUnavailableError(
                f"Embedding endpoint connection failed ({type(exc).__name__})."
            ) from exc

        status = response.status_code
        if status in (401, 403):
            raise EmbeddingAuthenticationError(
                f"Embedding endpoint authentication failed (HTTP {status})."
            )
        if status == 429:
            raise EmbeddingRateLimitError("Embedding endpoint rate limit exceeded (HTTP 429).")
        if status >= 500:
            raise EmbeddingProviderUnavailableError(
                f"Embedding endpoint unavailable (HTTP {status})."
            )
        if status != 200:
            raise EmbeddingResponseError(f"Embedding endpoint returned HTTP {status}.")

        try:
            body = response.json()
        except ValueError as exc:
            raise EmbeddingResponseError("Embedding endpoint returned malformed JSON.") from exc

        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise EmbeddingResponseError("Embedding response must be a JSON object with a 'data' list.")

        data = body["data"]
        if len(data) != len(texts):
            raise EmbeddingResponseError(
                f"Embedding response count mismatch: expected {len(texts)}, got {len(data)}."
            )

        ordered_vectors: list[list[float] | None] = [None] * len(texts)
        for pos, entry in enumerate(data):
            if not isinstance(entry, dict):
                raise EmbeddingResponseError("Embedding data entry must be a JSON object.")
            idx = entry.get("index", pos)
            if isinstance(idx, bool) or not isinstance(idx, int) or idx < 0 or idx >= len(texts):
                raise EmbeddingResponseError(f"Invalid embedding item index: {idx!r}.")
            if ordered_vectors[idx] is not None:
                raise EmbeddingResponseError(f"Duplicate embedding item index: {idx}.")
            raw_vec = entry.get("embedding")
            ordered_vectors[idx] = validate_embedding_vector(raw_vec, self._dimension)

        return [vec for vec in ordered_vectors if vec is not None]
