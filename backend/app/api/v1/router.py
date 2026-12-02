"""Version 1 API router aggregation."""

from fastapi import APIRouter

from app.api.v1 import health, vidyarthi

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(vidyarthi.router, tags=["vidyarthi"])
