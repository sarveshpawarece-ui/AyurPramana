"""Tests for AyurParamHttpAdapter using httpx.MockTransport (no real network calls)."""

import json
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from fastapi.testclient import TestClient

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    VerificationStatus,
)
from app.schemas.generation import GenerationStatus  # noqa: E402
from app.schemas.retrieval import (  # noqa: E402
    RetrievalSearchResponse,
    RetrievalStatus,
    RetrievedEvidenceCandidate,
)
from app.services.ayurparam_adapter import AyurParamHttpAdapter  # noqa: E402
from app.services.generation import G3GenerationService  # noqa: E402
from app.services.model_adapter import (  # noqa: E402
    MockModelAdapter,
    ModelAdapterError,
    ModelAuthenticationError,
    ModelGenerationRequest,
    ModelProviderUnavailableError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from app.services.model_factory import create_model_adapter  # noqa: E402


def _make_adapter(
    handler,
    *,
    endpoint_url: str = "https://inference.example.test/v1",
    api_key: SecretStr | None = SecretStr("test-secret-token-value"),
) -> AyurParamHttpAdapter:
    return AyurParamHttpAdapter(
        endpoint_url=endpoint_url,
        model_id="bharatgenai/AyurParam",
        api_key=api_key,
        max_context_tokens=2048,
        transport=httpx.MockTransport(handler),
    )


def _sample_request() -> ModelGenerationRequest:
    return ModelGenerationRequest(
        system_prompt="System closed-set rule.",
        user_prompt="User grounded question.",
        max_output_tokens=256,
        timeout_seconds=10.0,
    )


def test_successful_response_mapping_and_api_key_header() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": '{"generation_status":"ABSTAINED","answer":null,"claims":[],"abstention_reason":"Test"}',
                        },
                    }
                ],
            },
        )

    adapter = _make_adapter(handler)
    resp = adapter.generate(_sample_request())

    assert captured["url"] == "https://inference.example.test/v1/chat/completions"
    assert captured["auth"] == "Bearer test-secret-token-value"
    assert captured["body"]["model"] == "bharatgenai/AyurParam"
    assert captured["body"]["max_tokens"] == 256
    assert captured["body"]["messages"] == [
        {"role": "system", "content": "System closed-set rule."},
        {"role": "user", "content": "User grounded question."},
    ]
    assert resp.provider == "ayurparam_http"
    assert resp.is_mock is False
    assert "test-secret-token-value" not in str(adapter.get_model_info())


@pytest.mark.parametrize("status_code", [401, 403])
def test_auth_errors_do_not_expose_secret(status_code: int) -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json={"error": "unauthorized"})

    adapter = _make_adapter(handler, api_key=SecretStr("super-secret-xyz"))
    with pytest.raises(ModelAuthenticationError) as exc_info:
        adapter.generate(_sample_request())
    assert "super-secret-xyz" not in str(exc_info.value)


def test_rate_limit_503_connection_and_timeout_errors() -> None:
    adapter_429 = _make_adapter(lambda _r: httpx.Response(429, json={"error": "rate"}))
    with pytest.raises(ModelRateLimitError):
        adapter_429.generate(_sample_request())

    adapter_503 = _make_adapter(lambda _r: httpx.Response(503, json={"error": "down"}))
    with pytest.raises(ModelProviderUnavailableError):
        adapter_503.generate(_sample_request())

    def raise_connect(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    adapter_conn = _make_adapter(raise_connect)
    with pytest.raises(ModelProviderUnavailableError):
        adapter_conn.generate(_sample_request())

    def raise_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    adapter_to = _make_adapter(raise_timeout)
    with pytest.raises(ModelTimeoutError):
        adapter_to.generate(_sample_request())


def test_malformed_json_and_invalid_response_structure() -> None:
    adapter_bad_json = _make_adapter(
        lambda _r: httpx.Response(200, content=b"{not valid json")
    )
    with pytest.raises(ModelAdapterError, match="malformed JSON"):
        adapter_bad_json.generate(_sample_request())

    adapter_missing_choices = _make_adapter(lambda _r: httpx.Response(200, json={"choices": []}))
    with pytest.raises(ModelAdapterError, match="choices"):
        adapter_missing_choices.generate(_sample_request())

    adapter_empty_content = _make_adapter(
        lambda _r: httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "   "}}]}
        )
    )
    with pytest.raises(ModelAdapterError, match="non-empty string"):
        adapter_empty_content.generate(_sample_request())


def test_https_enforcement_for_remote_endpoints_and_localhost_exception() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        _make_adapter(lambda _r: httpx.Response(200), endpoint_url="http://remote.example.com/v1")

    with pytest.raises(ValueError, match="MODEL_ENDPOINT_URL"):
        _make_adapter(lambda _r: httpx.Response(200), endpoint_url="")

    # Localhost HTTP is permitted for local dev servers
    local_adapter = _make_adapter(
        lambda _r: httpx.Response(200, json={"data": []}),
        endpoint_url="http://127.0.0.1:8080/v1",
        api_key=None,
    )
    health = local_adapter.health_check()
    assert health.healthy is True
    assert health.provider == "ayurparam_http"


def test_g3_integration_with_mocked_ayurparam_http_adapter() -> None:
    cand = RetrievedEvidenceCandidate(
        evidence_id="TEST_SRC__ED1__SCH1__LOC1__v0.1",
        canonical_passage_ref="TEST_CANONICAL:1",
        source_id="TEST_SRC",
        source_title="Synthetic Technical Source",
        author=None,
        edition_tag="ED1",
        numbering_scheme="SCH1",
        source_locator="LOC1",
        corpus_version="v0.1",
        language="en",
        original_text="SYNTHETIC TEST TEXT",
        approved_translation="Synthetic translation.",
        evidence_tier=EvidenceTier.T1,
        verification_status=VerificationStatus.APPROVED,
        licence=LicenceInfo(status=LicenceStatus.UNKNOWN),
        source_location=None,
    )
    g2_res = RetrievalSearchResponse(
        status=RetrievalStatus.RETRIEVED,
        query="synthetic",
        normalized_query='"synthetic"',
        candidate_count=1,
        candidates=[cand],
        message="Retrieved 1 candidate.",
    )
    g3_json = json.dumps(
        {
            "generation_status": "GENERATED",
            "answer": "Grounded synthetic answer.",
            "claims": [
                {
                    "claim_id": "C1",
                    "claim_text": "Grounded synthetic claim.",
                    "claim_type": "SOURCE_GROUNDED",
                    "supporting_evidence_ids": [cand.evidence_id],
                }
            ],
        }
    )
    adapter = _make_adapter(
        lambda _r: httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": g3_json}}]}
        )
    )
    res = G3GenerationService(adapter, Settings()).generate("synthetic", g2_res)
    assert res.generation_status == GenerationStatus.GENERATED
    assert res.claims[0].resolved_evidence_tiers[cand.evidence_id] == EvidenceTier.T1


def test_provider_factory_selects_mock_and_ayurparam_http_and_rejects_invalid() -> None:
    mock_adapter = create_model_adapter(Settings(MODEL_PROVIDER="mock"))
    assert isinstance(mock_adapter, MockModelAdapter)
    assert mock_adapter.get_model_info().is_mock is True

    http_adapter = create_model_adapter(
        Settings(
            MODEL_PROVIDER="ayurparam_http",
            MODEL_ENDPOINT_URL="https://inference.example.test/v1",
            MODEL_ID="bharatgenai/AyurParam",
            MODEL_API_KEY=SecretStr("factory-secret-key"),
        ),
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={"data": []})),
    )
    assert isinstance(http_adapter, AyurParamHttpAdapter)
    assert http_adapter.get_model_info().provider == "ayurparam_http"
    assert "factory-secret-key" not in str(http_adapter.get_model_info())

    with pytest.raises(ValueError, match="Unsupported MODEL_PROVIDER"):
        create_model_adapter(Settings(MODEL_PROVIDER="unknown_provider"))

    with pytest.raises(ValueError, match="MODEL_ENDPOINT_URL"):
        create_model_adapter(Settings(MODEL_PROVIDER="ayurparam_http", MODEL_ENDPOINT_URL=None))

    with pytest.raises(ValueError, match="HTTPS"):
        create_model_adapter(
            Settings(
                MODEL_PROVIDER="ayurparam_http",
                MODEL_ENDPOINT_URL="http://remote.example.test/v1",
                MODEL_API_KEY=SecretStr("secret-not-leaked"),
            )
        )


def test_runtime_app_initialization_wires_selected_adapter_into_g3() -> None:
    app_mock = create_app(Settings(MODEL_PROVIDER="mock"))
    with TestClient(app_mock) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert isinstance(app_mock.state.model_adapter, MockModelAdapter)
        assert isinstance(app_mock.state.generation_service, G3GenerationService)
        assert app_mock.state.generation_service.adapter is app_mock.state.model_adapter

    app_http = create_app(
        Settings(
            MODEL_PROVIDER="ayurparam_http",
            MODEL_ENDPOINT_URL="https://inference.example.test/v1",
            MODEL_ID="bharatgenai/AyurParam",
        )
    )
    with TestClient(app_http) as client:
        assert client.get("/api/v1/health").status_code == 200
        assert isinstance(app_http.state.model_adapter, AyurParamHttpAdapter)
        assert app_http.state.generation_service.adapter is app_http.state.model_adapter


def test_endpoint_url_already_ending_in_chat_completions_and_health_failures() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if str(request.url).endswith("/chat/completions"):
            return httpx.Response(
                200,
                json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]},
            )
        return httpx.Response(200, json={"data": []})

    adapter = _make_adapter(
        handler,
        endpoint_url="https://inference.example.test/v1/chat/completions",
    )
    adapter.generate(_sample_request())
    health_ok = adapter.health_check()
    assert seen_urls[0] == "https://inference.example.test/v1/chat/completions"
    assert seen_urls[1] == "https://inference.example.test/v1/models"
    assert health_ok.healthy is True

    adapter_500 = _make_adapter(lambda _r: httpx.Response(500))
    assert adapter_500.health_check().healthy is False

    def raise_conn(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=req)

    adapter_conn = _make_adapter(raise_conn)
    h_conn = adapter_conn.health_check()
    assert h_conn.healthy is False
    assert "ConnectError" in h_conn.detail
