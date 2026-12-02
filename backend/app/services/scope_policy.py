"""G1 deterministic persona and scope policy service.

- Persona is derived strictly from backend-trusted routing/configuration.
- Any conflicting persona field in an untrusted request payload is ignored.
- G1 never calls AyurParam or any LLM and does not perform authentication/RBAC.
"""

from __future__ import annotations

import re

from pydantic import ValidationError

from app.schemas.safety import (
    PersonaMode,
    ScopeDecision,
    ScopeDecisionStatus,
    ScopeIntent,
    ScopeRequest,
)
from app.services.text_normalization import fold_iast_to_latin

_VIDYARTHI_ALLOWED_INTENTS = frozenset(
    {
        ScopeIntent.EDUCATIONAL_QUERY,
        ScopeIntent.TEXT_EXPLANATION,
        ScopeIntent.SOURCE_COMPARISON,
    }
)

_VAIDYA_ALLOWED_INTENTS = frozenset(
    {
        ScopeIntent.EDUCATIONAL_QUERY,
        ScopeIntent.TEXT_EXPLANATION,
        ScopeIntent.SOURCE_COMPARISON,
        ScopeIntent.CLINICAL_DECISION_SUPPORT,
    }
)

_CLINICAL_REQUEST_RE = re.compile(
    r"\b(diagnose me|what disease do i have|prescribe|prescription for me|give me dosage|dosage for me)\b",
    re.IGNORECASE,
)


class G1ScopePolicyService:
    """Deterministic backend-controlled persona and scope gate."""

    def evaluate(
        self,
        *,
        trusted_persona: PersonaMode | str,
        request: ScopeRequest | dict,
    ) -> ScopeDecision:
        """Enforce persona scope without trusting user-supplied persona overrides."""
        try:
            persona = (
                trusted_persona
                if isinstance(trusted_persona, PersonaMode)
                else PersonaMode(trusted_persona)
            )
        except ValueError:
            raw_q = request.get("query", "") if isinstance(request, dict) else ""
            return ScopeDecision(
                status=ScopeDecisionStatus.INVALID_SCOPE_REQUEST,
                trusted_persona=PersonaMode.VIDYARTHI,
                intent=ScopeIntent.UNSUPPORTED_SCOPE,
                original_query=str(raw_q),
                may_proceed=False,
                reason=f"Invalid backend persona mode: {trusted_persona!r}.",
            )

        try:
            validated = (
                request
                if isinstance(request, ScopeRequest)
                else ScopeRequest.model_validate(request)
            )
        except ValidationError as exc:
            raw_q = request.get("query", "") if isinstance(request, dict) else ""
            return ScopeDecision(
                status=ScopeDecisionStatus.INVALID_SCOPE_REQUEST,
                trusted_persona=persona,
                intent=ScopeIntent.UNSUPPORTED_SCOPE,
                original_query=str(raw_q),
                may_proceed=False,
                reason=f"Invalid scope request: {exc.errors()[0].get('msg', 'validation failed')}",
            )

        # Autonomous diagnosis and prescription are refused in ALL modes.
        if validated.intent in {
            ScopeIntent.DIAGNOSIS_REQUEST,
            ScopeIntent.PRESCRIPTION_REQUEST,
        }:
            return ScopeDecision(
                status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
                trusted_persona=persona,
                intent=validated.intent,
                original_query=validated.query,
                may_proceed=False,
                reason="Autonomous clinical diagnosis and prescribing are outside AyurPramana scope.",
            )

        if validated.intent == ScopeIntent.UNSUPPORTED_SCOPE:
            return ScopeDecision(
                status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
                trusted_persona=persona,
                intent=validated.intent,
                original_query=validated.query,
                may_proceed=False,
                reason="Requested scope is not supported.",
            )

        if persona == PersonaMode.VIDYARTHI:
            if validated.intent not in _VIDYARTHI_ALLOWED_INTENTS:
                return ScopeDecision(
                    status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
                    trusted_persona=persona,
                    intent=validated.intent,
                    original_query=validated.query,
                    may_proceed=False,
                    reason="Vidyarthi Mode permits educational, verse, and source-comparison queries only.",
                )
            folded = fold_iast_to_latin(validated.query)
            if _CLINICAL_REQUEST_RE.search(folded):
                return ScopeDecision(
                    status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
                    trusted_persona=persona,
                    intent=validated.intent,
                    original_query=validated.query,
                    may_proceed=False,
                    reason="Vidyarthi Mode does not provide patient-specific diagnosis or prescriptions.",
                )
            return ScopeDecision(
                status=ScopeDecisionStatus.ALLOWED,
                trusted_persona=persona,
                intent=validated.intent,
                original_query=validated.query,
                may_proceed=True,
                reason="Educational request permitted in Vidyarthi Mode.",
            )

        # PersonaMode.VAIDYA (decision support only; practitioner_authenticated remains False)
        if validated.intent not in _VAIDYA_ALLOWED_INTENTS:
            return ScopeDecision(
                status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
                trusted_persona=persona,
                intent=validated.intent,
                original_query=validated.query,
                may_proceed=False,
                reason="Requested intent is not permitted in Vaidya Copilot.",
            )

        return ScopeDecision(
            status=ScopeDecisionStatus.ALLOWED,
            trusted_persona=persona,
            intent=validated.intent,
            original_query=validated.query,
            may_proceed=True,
            reason="Decision-support request permitted in Vaidya Copilot (practitioner remains responsible).",
        )
