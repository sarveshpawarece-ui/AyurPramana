"""Provider-independent ModelAdapter interface and deterministic MockModelAdapter.

NOTE: MockModelAdapter is strictly a test/development adapter. It does NOT perform
real AyurParam inference, download weights, or make network calls.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel, ConfigDict


class ModelAdapterError(Exception):
    """Base error for model provider transport, auth, rate-limit, or timeout failures."""


class ModelProviderUnavailableError(ModelAdapterError):
    """Raised when the configured model provider cannot be reached."""


class ModelAuthenticationError(ModelAdapterError):
    """Raised when provider authentication fails."""


class ModelRateLimitError(ModelAdapterError):
    """Raised when the provider rejects a request due to rate limiting."""


class ModelTimeoutError(ModelAdapterError):
    """Raised when model generation exceeds the configured timeout."""


class ModelGenerationRequest(BaseModel):
    """Provider-agnostic text generation request."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str
    user_prompt: str
    max_output_tokens: int
    timeout_seconds: float


class ModelGenerationResponse(BaseModel):
    """Provider-agnostic text generation response."""

    model_config = ConfigDict(extra="forbid")

    raw_text: str
    model_id: str
    provider: str
    is_mock: bool = False


class ModelAdapterHealth(BaseModel):
    """Health status of a configured model adapter."""

    model_config = ConfigDict(extra="forbid")

    healthy: bool
    provider: str
    model_id: str
    detail: str


class ModelInfo(BaseModel):
    """Metadata describing the active model adapter."""

    model_config = ConfigDict(extra="forbid")

    provider: str
    model_id: str
    is_mock: bool
    max_context_tokens: int


class ModelAdapter(Protocol):
    """Provider-independent interface for G3 model generation."""

    def generate(self, request: ModelGenerationRequest) -> ModelGenerationResponse:
        """Execute a generation call and return raw model output."""
        ...

    def health_check(self) -> ModelAdapterHealth:
        """Return adapter readiness status."""
        ...

    def get_model_info(self) -> ModelInfo:
        """Return provider and context metadata."""
        ...


class MockModelAdapter:
    """Deterministic test/development adapter (NOT AyurParam-2.9B)."""

    def __init__(
        self,
        *,
        canned_response: str | Exception | None = None,
        response_factory: Callable[[ModelGenerationRequest], str | Exception] | None = None,
        model_id: str = "mock-ayurpramana-dev",
        max_context_tokens: int = 2048,
        healthy: bool = True,
    ) -> None:
        self._canned_response = canned_response
        self._response_factory = response_factory
        self._model_id = model_id
        self._max_context_tokens = max_context_tokens
        self._healthy = healthy
        self.call_count: int = 0
        self.last_request: ModelGenerationRequest | None = None

    def generate(self, request: ModelGenerationRequest) -> ModelGenerationResponse:
        """Return deterministic canned/factory output or raise a simulated provider error."""
        self.call_count += 1
        self.last_request = request

        if self._response_factory is not None:
            outcome = self._response_factory(request)
        elif self._canned_response is not None:
            outcome = self._canned_response
        else:
            outcome = (
                '{"generation_status":"ABSTAINED",'
                '"answer":null,'
                '"claims":[],'
                '"reasoning_summary":null,'
                '"abstention_reason":"Default MockModelAdapter abstention."}'
            )

        if isinstance(outcome, Exception):
            raise outcome

        return ModelGenerationResponse(
            raw_text=outcome,
            model_id=self._model_id,
            provider="mock",
            is_mock=True,
        )

    def health_check(self) -> ModelAdapterHealth:
        """Report mock adapter status clearly labelled as non-production."""
        return ModelAdapterHealth(
            healthy=self._healthy,
            provider="mock",
            model_id=self._model_id,
            detail="Deterministic MockModelAdapter (not live AyurParam).",
        )

    def get_model_info(self) -> ModelInfo:
        """Return mock adapter metadata."""
        return ModelInfo(
            provider="mock",
            model_id=self._model_id,
            is_mock=True,
            max_context_tokens=self._max_context_tokens,
        )
