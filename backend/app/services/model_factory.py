"""Provider factory selecting MockModelAdapter or AyurParamHttpAdapter from Settings."""

from __future__ import annotations

import httpx

from app.core.config import Settings
from app.services.ayurparam_adapter import AyurParamHttpAdapter
from app.services.model_adapter import MockModelAdapter, ModelAdapter

SUPPORTED_PROVIDERS = ("mock", "ayurparam_http")


def create_model_adapter(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> ModelAdapter:
    """Instantiate the configured ModelAdapter once from Settings.

    Supported MODEL_PROVIDER values:
    - 'mock': Deterministic MockModelAdapter (default, no network calls).
    - 'ayurparam_http': OpenAI-compatible AyurParamHttpAdapter (validates HTTPS/URL).
    """
    provider = (settings.MODEL_PROVIDER or "").strip().lower()

    if provider == "mock":
        return MockModelAdapter(
            model_id=settings.MODEL_ID,
            max_context_tokens=settings.MODEL_MAX_CONTEXT_TOKENS,
        )

    if provider == "ayurparam_http":
        return AyurParamHttpAdapter(
            endpoint_url=settings.MODEL_ENDPOINT_URL,
            model_id=settings.MODEL_ID,
            api_key=settings.MODEL_API_KEY,
            max_context_tokens=settings.MODEL_MAX_CONTEXT_TOKENS,
            transport=transport,
        )

    raise ValueError(
        f"Unsupported MODEL_PROVIDER {settings.MODEL_PROVIDER!r}. "
        f"Supported providers: {', '.join(SUPPORTED_PROVIDERS)}."
    )
