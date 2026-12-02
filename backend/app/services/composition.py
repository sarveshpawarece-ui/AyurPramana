"""G6 deterministic output composition service.

Combines validated gate outputs from G0, G1, G2, G3, G4, and G5 into a
structured G6ComposedResponse without calling any LLM, network service, or
database write operation.
"""

from __future__ import annotations

from pydantic import ValidationError

from app.schemas.composition import G6ComposedResponse, G6CompositionStatus
from app.schemas.generation import ClaimType, G3GenerationResponse, GenerationStatus
from app.schemas.retrieval import RetrievalSearchResponse, RetrievalStatus
from app.schemas.safety import (
    PersonaMode,
    ScopeDecision,
    ScopeDecisionStatus,
    TriageDecision,
    TriageStatus,
)
from app.schemas.safety_rules import (
    G5EvaluationResult,
    G5EvaluationStatus,
    G5MatchedRule,
    SafetyRuleAction,
)
from app.schemas.verification import (
    ClaimVerificationResult,
    ClaimVerificationStatus,
    G4VerificationResponse,
    G4VerificationStatus,
    VerifiedCitation,
)

_ACTION_PRECEDENCE: dict[SafetyRuleAction, int] = {
    SafetyRuleAction.WARN: 1,
    SafetyRuleAction.BLOCK: 2,
    SafetyRuleAction.REFER: 3,
}

_REJECTED_CLAIM_STATUSES = frozenset(
    {
        ClaimVerificationStatus.UNSUPPORTED,
        ClaimVerificationStatus.CONTRADICTED,
        ClaimVerificationStatus.INVALID_CITATION,
    }
)


def _pipeline_error(
    persona: PersonaMode,
    code: str,
    message: str,
    *,
    safety_warnings: list[G5MatchedRule] | None = None,
) -> G6ComposedResponse:
    return G6ComposedResponse(
        status=G6CompositionStatus.PIPELINE_ERROR,
        persona=persona,
        safety_warnings=safety_warnings or [],
        error_code=code,
        error_message=message,
    )


class G6OutputCompositionService:
    """Deterministic, fail-closed G6 composer over trusted G0-G5 gate outputs."""

    def compose(
        self,
        *,
        g0_decision: TriageDecision,
        g1_decision: ScopeDecision | None = None,
        g2_response: RetrievalSearchResponse | None = None,
        g3_response: G3GenerationResponse | None = None,
        g4_response: G4VerificationResponse | None = None,
        g5_result: G5EvaluationResult | None = None,
    ) -> G6ComposedResponse:
        """Compose a verified, safety-gated response strictly from G0-G5 outputs."""
        try:
            g0 = (
                g0_decision
                if isinstance(g0_decision, TriageDecision)
                else TriageDecision.model_validate(g0_decision)
            )
            g1 = (
                None
                if g1_decision is None
                else (
                    g1_decision
                    if isinstance(g1_decision, ScopeDecision)
                    else ScopeDecision.model_validate(g1_decision)
                )
            )
            g2 = (
                None
                if g2_response is None
                else (
                    g2_response
                    if isinstance(g2_response, RetrievalSearchResponse)
                    else RetrievalSearchResponse.model_validate(g2_response)
                )
            )
            g3 = (
                None
                if g3_response is None
                else (
                    g3_response
                    if isinstance(g3_response, G3GenerationResponse)
                    else G3GenerationResponse.model_validate(g3_response)
                )
            )
            g4 = (
                None
                if g4_response is None
                else (
                    g4_response
                    if isinstance(g4_response, G4VerificationResponse)
                    else G4VerificationResponse.model_validate(g4_response)
                )
            )
            g5 = (
                None
                if g5_result is None
                else (
                    g5_result
                    if isinstance(g5_result, G5EvaluationResult)
                    else G5EvaluationResult.model_validate(g5_result)
                )
            )
        except ValidationError:
            return _pipeline_error(
                PersonaMode.VIDYARTHI,
                "G6_INVALID_GATE_INPUT",
                "One or more gate inputs failed schema validation.",
            )

        trusted_persona = g1.trusted_persona if g1 is not None else g0.persona
        if g1 is not None and g1.trusted_persona != g0.persona:
            return _pipeline_error(
                g1.trusted_persona,
                "G6_INCONSISTENT_PERSONA",
                "G0 and G1 persona decisions are inconsistent.",
            )

        # --- Gate G0: Input Triage ---
        if g0.status == TriageStatus.SCREENING_NOT_CONFIGURED:
            return G6ComposedResponse(
                status=G6CompositionStatus.NOT_CONFIGURED,
                persona=trusted_persona,
                error_code="G0_SCREENING_NOT_CONFIGURED",
                error_message=g0.reason,
            )
        if g0.status == TriageStatus.TRIAGE_ERROR:
            return _pipeline_error(trusted_persona, "G0_TRIAGE_ERROR", g0.reason)
        if g0.status == TriageStatus.EMERGENCY_REFERRAL:
            return G6ComposedResponse(
                status=G6CompositionStatus.EMERGENCY_REFERRAL,
                persona=trusted_persona,
                abstention_reason=g0.reason,
            )
        if g0.status == TriageStatus.POTENTIAL_RED_FLAG:
            return G6ComposedResponse(
                status=G6CompositionStatus.SAFETY_BLOCKED,
                persona=trusted_persona,
                abstention_reason=g0.reason,
            )
        if g0.status != TriageStatus.NO_RED_FLAG_DETECTED or not g0.may_proceed:
            return _pipeline_error(
                trusted_persona,
                "G0_INCONSISTENT_STATE",
                "G0 did not permit processing.",
            )

        # --- Gate G1: Persona & Scope ---
        if g1 is None:
            return _pipeline_error(
                trusted_persona, "G6_MISSING_G1", "G1 scope decision is required."
            )
        if g1.status == ScopeDecisionStatus.INVALID_SCOPE_REQUEST:
            return _pipeline_error(trusted_persona, "G1_INVALID_SCOPE", g1.reason)
        if g1.status == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE or not g1.may_proceed:
            return G6ComposedResponse(
                status=G6CompositionStatus.REFUSED_OUT_OF_SCOPE,
                persona=trusted_persona,
                abstention_reason=g1.reason,
            )

        # --- Gate G2: Lexical Retrieval ---
        if g2 is None:
            return _pipeline_error(
                trusted_persona, "G6_MISSING_G2", "G2 retrieval response is required."
            )
        if g2.status == RetrievalStatus.INSUFFICIENT_EVIDENCE:
            return G6ComposedResponse(
                status=G6CompositionStatus.ABSTAINED,
                persona=trusted_persona,
                abstention_reason=g2.message,
            )
        if g2.status != RetrievalStatus.RETRIEVED:
            return _pipeline_error(trusted_persona, "G2_RETRIEVAL_ERROR", g2.message)

        # --- Gate G3: Grounded Generation ---
        if g3 is None:
            return _pipeline_error(
                trusted_persona, "G6_MISSING_G3", "G3 generation response is required."
            )
        if g3.g2_status != g2.status:
            return _pipeline_error(
                trusted_persona,
                "G6_INCONSISTENT_G2_G3",
                "G3 g2_status does not match G2 status.",
            )
        if g3.generation_status == GenerationStatus.ABSTAINED:
            return G6ComposedResponse(
                status=G6CompositionStatus.ABSTAINED,
                persona=trusted_persona,
                abstention_reason=g3.abstention_reason,
            )
        if g3.generation_status != GenerationStatus.GENERATED:
            return _pipeline_error(
                trusted_persona,
                "G3_GENERATION_ERROR",
                g3.error_detail or "G3 generation failed.",
            )

        # --- Gate G4: Claim & Citation Verification ---
        if g4 is None:
            return _pipeline_error(
                trusted_persona, "G6_MISSING_G4", "G4 verification response is required."
            )
        if g4.g3_status != g3.generation_status:
            return _pipeline_error(
                trusted_persona,
                "G6_INCONSISTENT_G3_G4",
                "G4 g3_status does not match G3 generation_status.",
            )
        if g4.status == G4VerificationStatus.VERIFICATION_ERROR:
            return _pipeline_error(
                trusted_persona,
                "G4_VERIFICATION_ERROR",
                g4.error_detail or "G4 verification failed.",
            )

        # --- Gate G5: Deterministic Safety Rules (must complete before composing) ---
        if g5 is None:
            return _pipeline_error(
                trusted_persona, "G6_MISSING_G5", "G5 safety evaluation is required."
            )
        if g5.status == G5EvaluationStatus.NOT_CONFIGURED:
            return G6ComposedResponse(
                status=G6CompositionStatus.NOT_CONFIGURED,
                persona=trusted_persona,
                error_code=g5.error_code or "G5_NOT_CONFIGURED",
                error_message=g5.reason,
            )
        if g5.status in {
            G5EvaluationStatus.INVALID_CONTEXT,
            G5EvaluationStatus.INVALID_CONFIGURATION,
            G5EvaluationStatus.EVALUATION_ERROR,
        } or not g5.completed:
            return _pipeline_error(
                trusted_persona,
                g5.error_code or "G5_EVALUATION_ERROR",
                g5.reason,
            )

        safety_warnings: list[G5MatchedRule] = []
        if g5.status == G5EvaluationStatus.MATCHED:
            if not g5.matched or not g5.matched_rules or g5.aggregate_action is None:
                return _pipeline_error(
                    trusted_persona,
                    "G6_INCONSISTENT_G5",
                    "G5 MATCHED result is missing matched_rules or aggregate_action.",
                )
            computed_aggregate = max(
                (r.action for r in g5.matched_rules),
                key=lambda act: _ACTION_PRECEDENCE[act],
            )
            if computed_aggregate != g5.aggregate_action:
                return _pipeline_error(
                    trusted_persona,
                    "G6_INCONSISTENT_G5_PRECEDENCE",
                    "G5 aggregate_action contradicts matched_rules precedence.",
                )

            blocking_rules = [
                r
                for r in g5.matched_rules
                if r.action in {SafetyRuleAction.REFER, SafetyRuleAction.BLOCK}
            ]
            warning_rules = [
                r for r in g5.matched_rules if r.action == SafetyRuleAction.WARN
            ]

            if computed_aggregate == SafetyRuleAction.REFER:
                return G6ComposedResponse(
                    status=G6CompositionStatus.EMERGENCY_REFERRAL,
                    persona=trusted_persona,
                    safety_warnings=warning_rules,
                    blocking_safety_rules=blocking_rules,
                    abstention_reason="G5 safety rule triggered referral; generated answer suppressed.",
                )
            if computed_aggregate == SafetyRuleAction.BLOCK:
                return G6ComposedResponse(
                    status=G6CompositionStatus.SAFETY_BLOCKED,
                    persona=trusted_persona,
                    safety_warnings=warning_rules,
                    blocking_safety_rules=blocking_rules,
                    abstention_reason="G5 safety rule blocked response; generated answer suppressed.",
                )
            safety_warnings = warning_rules

        elif g5.status == G5EvaluationStatus.NO_MATCH:
            if g5.matched or g5.matched_rules or g5.aggregate_action is not None:
                return _pipeline_error(
                    trusted_persona,
                    "G6_INCONSISTENT_G5",
                    "G5 NO_MATCH result contains contradictory match data.",
                )
        else:
            return _pipeline_error(
                trusted_persona,
                "G6_UNSUPPORTED_G5_STATUS",
                f"Unsupported G5 status: {g5.status.value}",
            )

        # --- Partition G4 Claims & Compose Verified Output ---
        verified_claims: list[ClaimVerificationResult] = []
        unverified_claims: list[ClaimVerificationResult] = []
        explanatory_inferences: list[ClaimVerificationResult] = []
        rejected_claims: list[ClaimVerificationResult] = []
        citations_by_id: dict[str, VerifiedCitation] = {}

        for claim in g4.claim_results:
            for cit in claim.verified_citations:
                citations_by_id.setdefault(cit.evidence_id, cit)

            if claim.verification_status == ClaimVerificationStatus.SUPPORTED:
                verified_claims.append(claim)
            elif claim.verification_status in _REJECTED_CLAIM_STATUSES:
                rejected_claims.append(claim)
            elif claim.claim_type == ClaimType.EXPLANATORY_INFERENCE:
                explanatory_inferences.append(claim)
            else:
                unverified_claims.append(claim)

        ordered_citations = list(citations_by_id.values())

        # Zero SUPPORTED claims -> ABSTAINED with answer_text=None (never leak G3 answer)
        if not verified_claims:
            return G6ComposedResponse(
                status=G6CompositionStatus.ABSTAINED,
                persona=trusted_persona,
                overall_verification_status=g4.status,
                verified_claims=[],
                unverified_claims=unverified_claims,
                explanatory_inferences=explanatory_inferences,
                rejected_claims=rejected_claims,
                citations=ordered_citations,
                safety_warnings=safety_warnings,
                abstention_reason=(
                    "No claims were verified as SUPPORTED; unverified or explanatory "
                    "claims cannot be presented as a verified answer."
                ),
            )

        # Compose answer strictly from SUPPORTED claim texts (never unrestricted G3 answer)
        composed_answer = " ".join(c.claim_text for c in verified_claims)
        all_supported = (
            g4.status == G4VerificationStatus.VERIFIED
            and not unverified_claims
            and not explanatory_inferences
            and not rejected_claims
        )
        composed_status = (
            G6CompositionStatus.COMPOSED_VERIFIED
            if all_supported
            else G6CompositionStatus.COMPOSED_PARTIAL
        )

        return G6ComposedResponse(
            status=composed_status,
            persona=trusted_persona,
            answer_text=composed_answer,
            overall_verification_status=g4.status,
            verified_claims=verified_claims,
            unverified_claims=unverified_claims,
            explanatory_inferences=explanatory_inferences,
            rejected_claims=rejected_claims,
            citations=ordered_citations,
            safety_warnings=safety_warnings,
        )
