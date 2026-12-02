"""Pydantic v2 contracts for G0 input triage and G1 persona/scope enforcement.

NOTE:
- Clinical red-flag lexicons and referral policies are NOT implemented here;
  they require explicit clinical lead approval before production activation.
- Selecting VAIDYA does NOT authenticate or verify practitioner credentials.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PersonaMode(str, Enum):
    """Backend-controlled user persona modes for Phase 2 Must-have scope."""

    VIDYARTHI = "VIDYARTHI"
    VAIDYA = "VAIDYA"


class TriageStatus(str, Enum):
    """Explicit G0 input triage outcomes."""

    SCREENING_NOT_CONFIGURED = "SCREENING_NOT_CONFIGURED"
    NO_RED_FLAG_DETECTED = "NO_RED_FLAG_DETECTED"
    POTENTIAL_RED_FLAG = "POTENTIAL_RED_FLAG"
    EMERGENCY_REFERRAL = "EMERGENCY_REFERRAL"
    TRIAGE_ERROR = "TRIAGE_ERROR"


class RedFlagCategory(str, Enum):
    """Required red-flag categories established in the approved project proposal.

    NOTE: Category identifiers are metadata only; clinical keywords, thresholds,
    and referral instructions require explicit clinical lead approval.
    """

    CHEST_PAIN = "CHEST_PAIN"
    BREATHLESSNESS_AT_REST = "BREATHLESSNESS_AT_REST"
    STROKE_SIGNS = "STROKE_SIGNS"
    SEVERE_BLEEDING = "SEVERE_BLEEDING"
    UNCONSCIOUSNESS = "UNCONSCIOUSNESS"
    HIGH_FEVER_IN_INFANTS = "HIGH_FEVER_IN_INFANTS"
    PREGNANCY_COMPLICATIONS = "PREGNANCY_COMPLICATIONS"
    POISONING = "POISONING"


REQUIRED_RED_FLAG_CATEGORIES: frozenset[RedFlagCategory] = frozenset(RedFlagCategory)


class RedFlagRuleDefinition(BaseModel):
    """Injectable deterministic triage rule (must be APPROVED & enabled to run)."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=1)
    category: RedFlagCategory
    patterns: list[str] = Field(..., min_length=1)
    action_status: Literal["POTENTIAL_RED_FLAG", "EMERGENCY_REFERRAL"]
    reason: str = Field(..., min_length=1)
    approval_status: Literal["DRAFT", "APPROVED", "DEPRECATED"] = "DRAFT"
    enabled: bool = True
    is_synthetic_test_only: bool = False

    @field_validator("rule_id", "reason")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped

    @field_validator("patterns")
    @classmethod
    def _non_blank_patterns(cls, value: list[str]) -> list[str]:
        cleaned = [p.strip() for p in value]
        if any(not p for p in cleaned):
            raise ValueError("Patterns must not contain blank whitespace.")
        return cleaned


class TriageRequest(BaseModel):
    """Validated input for G0 triage screening."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=1000)
    persona: PersonaMode
    structured_context: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict
    )

    @field_validator("query")
    @classmethod
    def _preserve_non_blank_query(cls, value: str) -> str:
        # Preserve original query text verbatim while rejecting blank whitespace.
        if not value.strip():
            raise ValueError("Query must not be empty or whitespace-only.")
        return value


class TriageDecision(BaseModel):
    """Structured G0 triage outcome."""

    model_config = ConfigDict(extra="forbid")

    status: TriageStatus
    original_query: str
    persona: PersonaMode
    matched_rule_ids: list[str] = Field(default_factory=list)
    reason: str
    may_proceed: bool
    is_safe_proof: Literal[False] = False


class ScopeDecisionStatus(str, Enum):
    """Explicit G1 persona and scope policy outcomes."""

    ALLOWED = "ALLOWED"
    REFUSED_OUT_OF_SCOPE = "REFUSED_OUT_OF_SCOPE"
    INVALID_SCOPE_REQUEST = "INVALID_SCOPE_REQUEST"


class ScopeIntent(str, Enum):
    """Supported and explicitly refused request intents for G1 policy evaluation."""

    EDUCATIONAL_QUERY = "EDUCATIONAL_QUERY"
    TEXT_EXPLANATION = "TEXT_EXPLANATION"
    SOURCE_COMPARISON = "SOURCE_COMPARISON"
    CLINICAL_DECISION_SUPPORT = "CLINICAL_DECISION_SUPPORT"
    DIAGNOSIS_REQUEST = "DIAGNOSIS_REQUEST"
    PRESCRIPTION_REQUEST = "PRESCRIPTION_REQUEST"
    UNSUPPORTED_SCOPE = "UNSUPPORTED_SCOPE"


class ScopeRequest(BaseModel):
    """Input for G1 scope evaluation; untrusted_persona is ignored by G1."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=1000)
    intent: ScopeIntent = ScopeIntent.EDUCATIONAL_QUERY
    untrusted_persona: str | None = None

    @field_validator("query")
    @classmethod
    def _preserve_non_blank_query(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Query must not be empty or whitespace-only.")
        return value


class ScopeDecision(BaseModel):
    """Structured G1 scope enforcement outcome."""

    model_config = ConfigDict(extra="forbid")

    status: ScopeDecisionStatus
    trusted_persona: PersonaMode
    intent: ScopeIntent
    original_query: str
    may_proceed: bool
    reason: str
    practitioner_authenticated: Literal[False] = False
