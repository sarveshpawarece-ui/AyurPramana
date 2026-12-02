"""Schemas for health-check and standard error responses."""

from typing import Any
from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Health-check payload returned by GET /api/v1/health."""

    app_name: str
    status: str
    version: str
    environment: str


class ErrorResponse(BaseModel):
    """Standardized JSON error payload without internal stack traces."""

    error: str
    detail: Any
    status_code: int
