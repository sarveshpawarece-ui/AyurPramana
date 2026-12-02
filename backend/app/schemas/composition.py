"""Pydantic v2 contracts for G6 verified output composition.

G6 combines trusted outputs from G0-G5 without generating new claims,
upgrading unverified claims, or overriding G0/G5 safety decisions.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.safety import PersonaMode
from app.schemas.safety_rules import G5MatchedRule
from app.schemas.verification import (
    ClaimVerificationResult,
    G4VerificationStatus,
    VerifiedCitation,
)


class G6CompositionStatus(str, Enum):
    """Explicit G6 composed response outcomes."""

    COMPOSED_VERIFIED = "COMPOSED_VERIFIED"
    COMPOSED_PARTIAL = "COMPOSED_PARTIAL"
    ABSTAINED = "ABSTAINED"
    REFUSED_OUT_OF_SCOPE = "REFUSED_OUT_OF_SCOPE"
    EMERGENCY_REFERRAL = "EMERGENCY_REFERRAL"
    SAFETY_BLOCKED = "SAFETY_BLOCKED"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    PIPELINE_ERROR = "PIPELINE_ERROR"


class G6ComposedResponse(BaseModel):
    """Structured, Pramana-transparent G6 output composed strictly from G0-G5."""

    model_config = ConfigDict(extra="forbid")

    status: G6CompositionStatus
    persona: PersonaMode
    answer_text: str | None = None
    overall_verification_status: G4VerificationStatus | None = None
    verified_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    unverified_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    explanatory_inferences: list[ClaimVerificationResult] = Field(default_factory=list)
    rejected_claims: list[ClaimVerificationResult] = Field(default_factory=list)
    citations: list[VerifiedCitation] = Field(default_factory=list)
    safety_warnings: list[G5MatchedRule] = Field(default_factory=list)
    blocking_safety_rules: list[G5MatchedRule] = Field(default_factory=list)
    abstention_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    is_safe_proof: Literal[False] = False

    @model_validator(mode="after")
    def _validate_state_invariants(self) -> "G6ComposedResponse":
        if self.status == G6CompositionStatus.COMPOSED_VERIFIED:
            if not self.answer_text or not self.answer_text.strip():
                raise ValueError("COMPOSED_VERIFIED requires non-empty answer_text.")
            if not self.verified_claims:
                raise ValueError("COMPOSED_VERIFIED requires verified_claims.")
            if self.overall_verification_status != G4VerificationStatus.VERIFIED:
                raise ValueError("COMPOSED_VERIFIED requires overall_verification_status=VERIFIED.")
            if self.blocking_safety_rules:
                raise ValueError("COMPOSED_VERIFIED must not contain blocking_safety_rules.")

        elif self.status == G6CompositionStatus.COMPOSED_PARTIAL:
            if not self.answer_text or not self.answer_text.strip():
                raise ValueError("COMPOSED_PARTIAL requires non-empty answer_text.")
            if not self.verified_claims:
                raise ValueError("COMPOSED_PARTIAL requires at least one verified claim.")
            if self.overall_verification_status == G4VerificationStatus.VERIFIED:
                raise ValueError("COMPOSED_PARTIAL must not claim overall VERIFIED status.")
            if self.blocking_safety_rules:
                raise ValueError("COMPOSED_PARTIAL must not contain blocking_safety_rules.")

        else:
            if self.answer_text is not None:
                raise ValueError(
                    f"Status {self.status.value} must suppress answer_text (got non-None)."
                )

        return self
