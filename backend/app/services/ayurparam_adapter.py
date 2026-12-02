"""OpenAI-compatible HTTP ModelAdapter for AyurParam-2.9B inference endpoints.

Security & Trust Boundaries:
- Requires HTTPS for all non-localhost endpoints.
- Reads credentials via Pydantic SecretStr and never logs or returns API keys.
- Never logs request bodies containing retrieved evidence or user queries.
- Does not weaken G3 RawModelOutput validation or extract JSON from prose.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

import httpx
from pydantic import SecretStr

from app.services.model_adapter import (
    ModelAdapterError,
    ModelAdapterHealth,
    ModelAuthenticationError,
    ModelGenerationRequest,
    ModelGenerationResponse,
    ModelInfo,
    ModelProviderUnavailableError,
    ModelRateLimitError,
    ModelTimeoutError,
)

logger = logging.getLogger("ayurpramana.adapter")

_LOCALHOST_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_endpoint_url(endpoint_url: str | None) -> str:
    """Validate endpoint URL and enforce HTTPS for any non-localhost host."""
    if endpoint_url is None or not endpoint_url.strip():
        raise ValueError("MODEL_ENDPOINT_URL must be configured for AyurParamHttpAdapter.")

    cleaned = endpoint_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()

    if scheme not in {"https", "http"} or not hostname:
        raise ValueError("MODEL_ENDPOINT_URL must be a valid HTTP/HTTPS URL with a host.")

    if scheme == "http" and hostname not in _LOCALHOST_HOSTS:
        raise ValueError(
            "HTTPS is required for non-localhost MODEL_ENDPOINT_URL endpoints."
        )

    return cleaned


class AyurParamHttpAdapter:
    """Provider-independent OpenAI-compatible HTTP adapter for AyurParam endpoints."""

    def __init__(
        self,
        *,
        endpoint_url: str | None,
        model_id: str,
        api_key: SecretStr | None = None,
        max_context_tokens: int = 2048,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = validate_endpoint_url(endpoint_url)
        self._chat_url = (
            self._base_url
            if self._base_url.endswith("/chat/completions")
            else f"{self._base_url}/chat/completions"
        )
        if not model_id or not model_id.strip():
            raise ValueError("MODEL_ID must not be empty.")
        self._model_id = model_id.strip()
        self._api_key = api_key
        self._max_context_tokens = max_context_tokens
        self._transport = transport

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

    def generate(self, request: ModelGenerationRequest) -> ModelGenerationResponse:
        """Send chat-completions request to configured endpoint and validate response."""
        payload = {
            "model": self._model_id,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "max_tokens": request.max_output_tokens,
            "temperature": 0.0,
        }

        try:
            with httpx.Client(
                timeout=httpx.Timeout(request.timeout_seconds),
                transport=self._transport,
            ) as client:
                response = client.post(
                    self._chat_url,
                    json=payload,
                    headers=self._build_headers(),
                )
        except httpx.TimeoutException as exc:
            logger.warning("AyurParam endpoint request timed out.")
            raise ModelTimeoutError("Model endpoint request timed out.") from exc
        except httpx.RequestError as exc:
            logger.warning("AyurParam endpoint transport error: %s", type(exc).__name__)
            raise ModelProviderUnavailableError(
                f"Model endpoint connection failed ({type(exc).__name__})."
            ) from exc

        status = response.status_code
        if status in {401, 403}:
            raise ModelAuthenticationError(
                f"Model endpoint authentication failed (HTTP {status})."
            )
        if status == 429:
            raise ModelRateLimitError("Model endpoint rate limit exceeded (HTTP 429).")
        if status >= 500:
            raise ModelProviderUnavailableError(
                f"Model endpoint unavailable (HTTP {status})."
            )
        if status < 200 or status >= 300:
            raise ModelAdapterError(f"Model endpoint returned HTTP {status}.")

        try:
            body = response.json()
        except ValueError as exc:
            raise ModelAdapterError("Model endpoint returned malformed JSON.") from exc

        content = self._extract_message_content(body)
        return ModelGenerationResponse(
            raw_text=content,
            model_id=self._model_id,
            provider="ayurparam_http",
            is_mock=False,
        )

    @staticmethod
    def _extract_message_content(body: object) -> str:
        if not isinstance(body, dict):
            raise ModelAdapterError("Model endpoint response must be a JSON object.")
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelAdapterError("Model endpoint response missing non-empty 'choices'.")
        first = choices[0]
        if not isinstance(first, dict):
            raise ModelAdapterError("Model endpoint choice entry must be an object.")
        message = first.get("message")
        if not isinstance(message, dict):
            raise ModelAdapterError("Model endpoint choice missing 'message' object.")
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ModelAdapterError("Model endpoint message 'content' must be a non-empty string.")
        return content

    def health_check(self) -> ModelAdapterHealth:
        """Check endpoint reachability without sending evidence or exposing secrets."""
        models_url = (
            self._base_url[: -len("/chat/completions")] + "/models"
            if self._base_url.endswith("/chat/completions")
            else f"{self._base_url}/models"
        )
        try:
            with httpx.Client(
                timeout=httpx.Timeout(5.0),
                transport=self._transport,
            ) as client:
                resp = client.get(models_url, headers=self._build_headers())
            healthy = 200 <= resp.status_code < 300
            detail = f"Endpoint responded with HTTP {resp.status_code}."
        except httpx.HTTPError as exc:
            healthy = False
            detail = f"Endpoint unreachable ({type(exc).__name__})."

        return ModelAdapterHealth(
            healthy=healthy,
            provider="ayurparam_http",
            model_id=self._model_id,
            detail=detail,
        )

    def get_model_info(self) -> ModelInfo:
        """Return adapter metadata without exposing endpoint credentials."""
        return ModelInfo(
            provider="ayurparam_http",
            model_id=self._model_id,
            is_mock=False,
            max_context_tokens=self._max_context_tokens,
        )
