"""Vidyarthi Mode API endpoints (G2 retrieval and G0-G6 verified QA)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.config import settings
from app.db.database import get_connection
from app.db.schema import init_db
from app.repositories.embedding_repo import EmbeddingRepository
from app.repositories.evidence_repo import EvidenceRepository
from app.repositories.safety_rule_repo import SafetyRuleRepository
from app.schemas.composition import G6ComposedResponse, G6CompositionStatus
from app.schemas.pipeline import PipelineQARequest
from app.schemas.retrieval import (
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievalStatus,
)
from app.schemas.safety import PersonaMode
from app.services.composition import G6OutputCompositionService
from app.services.pipeline import G0G6PipelineService
from app.services.retrieval import G2RetrievalService
from app.services.safety_rules import G5SafetyRulesService
from app.services.scope_policy import G1ScopePolicyService
from app.services.triage import G0InputTriageService
from app.services.verification import G4VerificationService

logger = logging.getLogger("ayurpramana.api.vidyarthi")
router = APIRouter(prefix="/vidyarthi")


def get_db_connection() -> Iterator[sqlite3.Connection]:
    """Open a request-scoped SQLite connection without creating a DB at import time."""
    conn = get_connection(settings.DATABASE_PATH)
    try:
        init_db(conn)
        yield conn
    finally:
        conn.close()


def get_pipeline_service(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db_connection),
) -> G0G6PipelineService:
    """Assemble the G0-G6 pipeline from lifespan services and request-scoped repos."""
    override_pipeline = getattr(request.app.state, "pipeline_service", None)
    if override_pipeline is not None:
        return override_pipeline

    g3_service = getattr(request.app.state, "generation_service", None)
    if g3_service is None:
        raise HTTPException(
            status_code=503,
            detail="Vidyarthi QA pipeline is not configured.",
        )

    g0_service = getattr(request.app.state, "triage_service", None) or G0InputTriageService()
    g1_service = getattr(request.app.state, "scope_service", None) or G1ScopePolicyService()
    g6_service = (
        getattr(request.app.state, "composition_service", None)
        or G6OutputCompositionService()
    )

    evidence_repo = EvidenceRepository(conn)
    embedding_repo = EmbeddingRepository(conn)
    embedding_adapter = getattr(request.app.state, "embedding_adapter", None)
    safety_rule_repo = SafetyRuleRepository(conn)

    return G0G6PipelineService(
        g0_service=g0_service,
        g1_service=g1_service,
        g2_service=G2RetrievalService(
            evidence_repo,
            embedding_repo=embedding_repo,
            embedding_adapter=embedding_adapter,
            strict_hybrid=settings.RETRIEVAL_STRICT_HYBRID,
            rrf_k=settings.RETRIEVAL_RRF_K,
            lexical_weight=settings.RETRIEVAL_LEXICAL_WEIGHT,
            semantic_weight=settings.RETRIEVAL_SEMANTIC_WEIGHT,
            pool_multiplier=settings.RETRIEVAL_POOL_MULTIPLIER,
            min_pool_size=settings.RETRIEVAL_MIN_POOL_SIZE,
            max_pool_size=settings.RETRIEVAL_MAX_POOL_SIZE,
        ),
        g3_service=g3_service,
        g4_service=G4VerificationService(evidence_repo),
        g5_service=G5SafetyRulesService(
            rule_repo=safety_rule_repo,
            evidence_repo=evidence_repo,
        ),
        g6_service=g6_service,
    )


@router.post(
    "/retrieval/search",
    response_model=RetrievalSearchResponse,
    summary="Read-only G2 lexical evidence retrieval for Vidyarthi Mode",
)
def search_vidyarthi_evidence(
    request: RetrievalSearchRequest,
    http_request: Request,
    conn: sqlite3.Connection = Depends(get_db_connection),
) -> RetrievalSearchResponse:
    """Search APPROVED T1-T4 evidence candidates without modifying the database."""
    embedding_adapter = getattr(http_request.app.state, "embedding_adapter", None)
    service = G2RetrievalService(
        EvidenceRepository(conn),
        embedding_repo=EmbeddingRepository(conn),
        embedding_adapter=embedding_adapter,
        strict_hybrid=settings.RETRIEVAL_STRICT_HYBRID,
        rrf_k=settings.RETRIEVAL_RRF_K,
        lexical_weight=settings.RETRIEVAL_LEXICAL_WEIGHT,
        semantic_weight=settings.RETRIEVAL_SEMANTIC_WEIGHT,
        pool_multiplier=settings.RETRIEVAL_POOL_MULTIPLIER,
        min_pool_size=settings.RETRIEVAL_MIN_POOL_SIZE,
        max_pool_size=settings.RETRIEVAL_MAX_POOL_SIZE,
    )
    result = service.search(request)

    if result.status == RetrievalStatus.INVALID_QUERY:
        raise HTTPException(status_code=422, detail=result.message)

    if result.status == RetrievalStatus.RETRIEVAL_ERROR:
        raise HTTPException(status_code=500, detail=result.message)

    return result


@router.post(
    "/qa",
    response_model=G6ComposedResponse,
    summary="Pramana-verified G0-G6 Vidyarthi Mode question answering",
)
def answer_vidyarthi_question(
    request: PipelineQARequest,
    pipeline: G0G6PipelineService = Depends(get_pipeline_service),
) -> G6ComposedResponse:
    """Execute the complete G0-G6 pipeline using fixed PersonaMode.VIDYARTHI."""
    try:
        result = pipeline.execute(
            request,
            trusted_persona=PersonaMode.VIDYARTHI,
        )
    except Exception as exc:
        logger.error("Vidyarthi QA endpoint failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail="An internal pipeline error occurred.",
        ) from exc

    if result.status == G6CompositionStatus.NOT_CONFIGURED:
        raise HTTPException(
            status_code=503,
            detail="Vidyarthi QA safety screening or rule catalogue is not configured.",
        )

    if result.status == G6CompositionStatus.PIPELINE_ERROR:
        raise HTTPException(
            status_code=500,
            detail="An internal pipeline error occurred.",
        )

    return result
