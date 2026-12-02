"""Deterministic, fail-closed G0-G6 pipeline orchestrator for AyurPramana."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from app.schemas.composition import G6ComposedResponse, G6CompositionStatus
from app.schemas.generation import GenerationStatus
from app.schemas.pipeline import PipelineQARequest
from app.schemas.retrieval import RetrievalSearchRequest, RetrievalStatus
from app.schemas.safety import (
    PersonaMode,
    ScopeDecisionStatus,
    ScopeRequest,
    TriageRequest,
    TriageStatus,
)
from app.schemas.safety_rules import G5EvaluationContext
from app.schemas.verification import G4VerificationStatus
from app.services.composition import G6OutputCompositionService
from app.services.generation import G3GenerationService
from app.services.retrieval import G2RetrievalService
from app.services.safety_rules import G5SafetyRulesService
from app.services.scope_policy import G1ScopePolicyService
from app.services.text_normalization import normalize_devanagari
from app.services.triage import G0InputTriageService
from app.services.verification import G4VerificationService

logger = logging.getLogger("ayurpramana.pipeline")


class G0G6PipelineService:
    """Orchestrates G0 -> G1 -> G2 -> G3 -> G4 -> G5 -> G6 in strict order."""

    def __init__(
        self,
        *,
        g0_service: G0InputTriageService,
        g1_service: G1ScopePolicyService,
        g2_service: G2RetrievalService,
        g3_service: G3GenerationService,
        g4_service: G4VerificationService,
        g5_service: G5SafetyRulesService,
        g6_service: G6OutputCompositionService,
    ) -> None:
        self._g0 = g0_service
        self._g1 = g1_service
        self._g2 = g2_service
        self._g3 = g3_service
        self._g4 = g4_service
        self._g5 = g5_service
        self._g6 = g6_service

    def execute(
        self,
        request: PipelineQARequest | dict[str, Any],
        *,
        trusted_persona: PersonaMode | str,
    ) -> G6ComposedResponse:
        """Execute G0-G6 sequentially with fail-closed early termination."""
        try:
            persona = (
                trusted_persona
                if isinstance(trusted_persona, PersonaMode)
                else PersonaMode(trusted_persona)
            )
        except ValueError:
            return G6ComposedResponse(
                status=G6CompositionStatus.PIPELINE_ERROR,
                persona=PersonaMode.VIDYARTHI,
                error_code="PIPELINE_INVALID_PERSONA",
                error_message="Invalid backend persona configuration.",
            )

        try:
            validated_req = (
                request
                if isinstance(request, PipelineQARequest)
                else PipelineQARequest.model_validate(request)
            )
        except ValidationError:
            return G6ComposedResponse(
                status=G6CompositionStatus.PIPELINE_ERROR,
                persona=persona,
                error_code="PIPELINE_INVALID_REQUEST",
                error_message="Invalid pipeline QA request.",
            )

        try:
            # --- Gate G0: Input Triage (runs first on original query) ---
            g0_decision = self._g0.evaluate(
                TriageRequest(
                    query=validated_req.query,
                    persona=persona,
                    structured_context=validated_req.structured_context,
                )
            )
            if (
                g0_decision.status != TriageStatus.NO_RED_FLAG_DETECTED
                or not g0_decision.may_proceed
            ):
                return self._g6.compose(g0_decision=g0_decision)

            # --- Gate G1: Trusted Persona & Scope Policy ---
            g1_decision = self._g1.evaluate(
                trusted_persona=persona,
                request=ScopeRequest(
                    query=g0_decision.original_query,
                    intent=validated_req.intent,
                    untrusted_persona=validated_req.untrusted_persona,
                ),
            )
            if (
                g1_decision.status != ScopeDecisionStatus.ALLOWED
                or not g1_decision.may_proceed
            ):
                return self._g6.compose(
                    g0_decision=g0_decision,
                    g1_decision=g1_decision,
                )

            # --- Gate G2: Approved T1-T4 Lexical Retrieval ---
            g2_response = self._g2.search(
                RetrievalSearchRequest(
                    query=g0_decision.original_query,
                    limit=validated_req.retrieval_limit,
                    evidence_tiers=validated_req.evidence_tiers,
                )
            )
            if g2_response.status != RetrievalStatus.RETRIEVED:
                return self._g6.compose(
                    g0_decision=g0_decision,
                    g1_decision=g1_decision,
                    g2_response=g2_response,
                )

            # --- Gate G3: Closed-Set Grounded Generation ---
            g3_response = self._g3.generate(
                query=g0_decision.original_query,
                g2_response=g2_response,
            )
            if g3_response.generation_status != GenerationStatus.GENERATED:
                return self._g6.compose(
                    g0_decision=g0_decision,
                    g1_decision=g1_decision,
                    g2_response=g2_response,
                    g3_response=g3_response,
                )

            # --- Gate G4: Independent Claim & Citation Verification ---
            g4_response = self._g4.verify(
                g3_response=g3_response,
                g2_response=g2_response,
            )
            if g4_response.status == G4VerificationStatus.VERIFICATION_ERROR:
                return self._g6.compose(
                    g0_decision=g0_decision,
                    g1_decision=g1_decision,
                    g2_response=g2_response,
                    g3_response=g3_response,
                    g4_response=g4_response,
                )

            # --- Gate G5: Deterministic Safety Evaluation ---
            # Preserve omitted vs explicit None fields via exclude_unset=True.
            g5_payload: dict[str, Any] = (
                validated_req.clinical_context.model_dump(exclude_unset=True)
                if validated_req.clinical_context is not None
                else {}
            )
            g5_payload["persona"] = persona.value
            g5_payload["intent"] = g1_decision.intent.value
            g5_payload["text_normalized"] = normalize_devanagari(
                g0_decision.original_query
            )

            g5_ctx = G5EvaluationContext.model_validate(g5_payload)
            g5_result = self._g5.evaluate(g5_ctx)

            # --- Gate G6: Verified Output Composition ---
            return self._g6.compose(
                g0_decision=g0_decision,
                g1_decision=g1_decision,
                g2_response=g2_response,
                g3_response=g3_response,
                g4_response=g4_response,
                g5_result=g5_result,
            )
        except Exception as exc:
            logger.error("Pipeline execution failed: %s", type(exc).__name__)
            return G6ComposedResponse(
                status=G6CompositionStatus.PIPELINE_ERROR,
                persona=persona,
                error_code="PIPELINE_INTERNAL_ERROR",
                error_message="An unexpected pipeline error occurred.",
            )
