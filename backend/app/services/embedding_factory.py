"""Factory selecting the configured EmbeddingAdapter from Settings."""

from __future__ import annotations

import httpx

from app.core.config import Settings
from app.services.embedding_adapter import EmbeddingAdapter, MockEmbeddingAdapter
from app.services.http_embedding_adapter import HttpEmbeddingAdapter

SUPPORTED_EMBEDDING_PROVIDERS = ("disabled", "mock", "http")


def create_embedding_adapter(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> EmbeddingAdapter | None:
    """Instantiate the configured EmbeddingAdapter from Settings, or None when disabled."""
    provider = (settings.EMBEDDING_PROVIDER or "disabled").strip().lower()

    if provider == "disabled":
        return None

    if provider == "mock":
        return MockEmbeddingAdapter(
            model_id=settings.EMBEDDING_MODEL_ID,
            dimension=settings.EMBEDDING_DIMENSION,
        )

    if provider == "http":
        return HttpEmbeddingAdapter(
            endpoint_url=settings.EMBEDDING_ENDPOINT_URL,
            model_id=settings.EMBEDDING_MODEL_ID,
            dimension=settings.EMBEDDING_DIMENSION,
            api_key=settings.EMBEDDING_API_KEY,
            timeout_seconds=settings.EMBEDDING_TIMEOUT_SECONDS,
            transport=transport,
        )

    raise ValueError(
        f"Unsupported EMBEDDING_PROVIDER {settings.EMBEDDING_PROVIDER!r}. "
        f"Supported providers: {', '.join(SUPPORTED_EMBEDDING_PROVIDERS)}."
    )
