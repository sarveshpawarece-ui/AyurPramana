"""Tests for AyurPramana backend startup, health endpoint, CORS, and error handling."""

import sys
from pathlib import Path

from fastapi.testclient import TestClient

# Ensure backend/ is importable when pytest is invoked from the repository root.
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app, create_app  # noqa: E402
from app.schemas.health import ErrorResponse, HealthResponse  # noqa: E402


def test_app_import_and_startup() -> None:
    """FastAPI application can be imported and started."""
    with TestClient(app) as client:
        response = client.get("/api/v1/health")
        assert response.status_code == 200


def test_health_endpoint_response_and_schema() -> None:
    """GET /api/v1/health returns HTTP 200 and matches HealthResponse."""
    client = TestClient(app)
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    data = response.json()
    validated = HealthResponse(**data)

    assert validated.app_name == "AyurPramana"
    assert validated.status == "ok"
    assert validated.version == "0.1.0"
    assert validated.environment == "development"


def test_cors_allows_local_frontend_origins() -> None:
    """CORS permits approved local Vite frontend origins."""
    client = TestClient(app)
    for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
        response = client.get("/api/v1/health", headers={"Origin": origin})
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == origin


def test_unknown_route_returns_structured_404() -> None:
    """Unknown routes return HTTP 404 with standardized ErrorResponse JSON."""
    client = TestClient(app)
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    err = ErrorResponse(**response.json())
    assert err.error == "http_error"
    assert err.status_code == 404


def test_validation_error_returns_structured_422() -> None:
    """Request validation errors return HTTP 422 with standardized ErrorResponse JSON."""
    test_app = create_app()

    @test_app.get("/_test/items/{item_id}")
    def _dummy_item(item_id: int) -> dict[str, int]:
        return {"item_id": item_id}

    client = TestClient(test_app)
    response = client.get("/_test/items/not-an-integer")

    assert response.status_code == 422
    err = ErrorResponse(**response.json())
    assert err.error == "validation_error"
    assert err.status_code == 422
    assert isinstance(err.detail, list)
