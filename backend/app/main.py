"""FastAPI application entrypoint for AyurPramana."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_router
from app.core.config import Settings, settings
from app.schemas.health import ErrorResponse
from app.services.composition import G6OutputCompositionService
from app.services.embedding_factory import create_embedding_adapter
from app.services.generation import G3GenerationService
from app.services.model_factory import create_model_adapter
from app.services.scope_policy import G1ScopePolicyService
from app.services.triage import G0InputTriageService

logger = logging.getLogger("ayurpramana")


def create_app(app_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    effective_settings = app_settings or settings

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        adapter = create_model_adapter(effective_settings)
        application.state.model_adapter = adapter
        application.state.embedding_adapter = create_embedding_adapter(effective_settings)
        application.state.triage_service = G0InputTriageService()
        application.state.scope_service = G1ScopePolicyService()
        application.state.generation_service = G3GenerationService(
            adapter=adapter,
            settings=effective_settings,
        )
        application.state.composition_service = G6OutputCompositionService()
        yield

    application = FastAPI(
        title=effective_settings.APP_NAME,
        version=effective_settings.APP_VERSION,
        description="Pramana-verified, source-grounded Ayurveda intelligence framework (foundation).",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=effective_settings.cors_origins_list,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    application.include_router(api_router, prefix="/api/v1")

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        payload = ErrorResponse(
            error="http_error",
            detail=str(exc.detail),
            status_code=exc.status_code,
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorResponse(
            error="validation_error",
            detail=jsonable_encoder(exc.errors()),
            status_code=422,
        )
        return JSONResponse(status_code=422, content=payload.model_dump(mode="json"))

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled internal error: %s", type(exc).__name__)
        payload = ErrorResponse(
            error="internal_server_error",
            detail="An unexpected internal error occurred.",
            status_code=500,
        )
        return JSONResponse(status_code=500, content=payload.model_dump())

    return application


app = create_app()
