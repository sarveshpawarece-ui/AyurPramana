"""Health-check endpoint for AyurPramana API v1."""

from fastapi import APIRouter

from app.core.config import settings
from app.schemas.health import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse, summary="Service health check")
def get_health() -> HealthResponse:
    """Return service metadata and operational status."""
    return HealthResponse(
        app_name=settings.APP_NAME,
        status="ok",
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
    )
