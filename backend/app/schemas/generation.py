"""Pydantic v2 contracts for G3 grounded generation (unverified until G4)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.evidence import EvidenceTier
from app.schemas.retrieval import RetrievalStatus


class GenerationStatus(str, Enum):
    """Explicit G3 generation outcomes."""

    GENERATED = "GENERATED"
    ABSTAINED = "ABSTAINED"
    MODEL_ERROR = "MODEL_ERROR"
    INVALID_MODEL_OUTPUT = "INVALID_MODEL_OUTPUT"


class ClaimType(str, Enum):
    """Distinction between direct source-grounded claims and explanatory inference."""

    SOURCE_GROUNDED = "SOURCE_GROUNDED"
    EXPLANATORY_INFERENCE = "EXPLANATORY_INFERENCE"


class RawModelClaim(BaseModel):
    """Untrusted claim shape parsed directly from model JSON output.

    Notice: The model is NOT permitted to supply verification_status,
    evidence_tier, or authoritative source metadata.
    """

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    claim_text: str = Field(..., min_length=1)
    claim_type: ClaimType
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    supporting_premise_ids: list[str] = Field(default_factory=list)

    @field_validator("claim_id", "claim_text")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped


class RawModelOutput(BaseModel):
    """Untrusted top-level JSON shape expected from ModelAdapter."""

    model_config = ConfigDict(extra="forbid")

    generation_status: GenerationStatus
    answer: str | None = None
    claims: list[RawModelClaim] = Field(default_factory=list)
    reasoning_summary: str | None = None
    abstention_reason: str | None = None


class GeneratedClaim(BaseModel):
    """G3 claim candidate validated against the G2 evidence allow-list.

    IMPORTANT: G3 claims are NOT verified (`SUPPORTED`). Independent verification
    is performed later by G4.
    """

    model_config = ConfigDict(extra="forbid")

    claim_id: str = Field(..., min_length=1)
    claim_text: str = Field(..., min_length=1)
    claim_type: ClaimType
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    supporting_premise_ids: list[str] = Field(default_factory=list)
    resolved_evidence_tiers: dict[str, EvidenceTier] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_claim_rules(self) -> "GeneratedClaim":
        if self.claim_type == ClaimType.SOURCE_GROUNDED:
            if not self.supporting_evidence_ids:
                raise ValueError(
                    "SOURCE_GROUNDED claims require at least one supporting_evidence_id."
                )
        elif self.claim_type == ClaimType.EXPLANATORY_INFERENCE:
            if not self.supporting_premise_ids:
                raise ValueError(
                    "EXPLANATORY_INFERENCE claims require non-empty supporting_premise_ids."
                )
            if self.claim_id in self.supporting_premise_ids:
                raise ValueError("EXPLANATORY_INFERENCE claim cannot cite itself as a premise.")
        return self


class G3GenerationResponse(BaseModel):
    """Structured G3 response contract."""

    model_config = ConfigDict(extra="forbid")

    generation_status: GenerationStatus
    answer: str | None = None
    claims: list[GeneratedClaim] = Field(default_factory=list)
    reasoning_summary: str | None = None
    abstention_reason: str | None = None
    error_detail: str | None = None
    model_id: str = Field(..., min_length=1)
    prompt_version: str = Field(..., min_length=1)
    g2_status: RetrievalStatus

    @model_validator(mode="after")
    def _validate_state_consistency(self) -> "G3GenerationResponse":
        if self.generation_status == GenerationStatus.GENERATED:
            if self.answer is None or not self.answer.strip():
                raise ValueError("GENERATED response requires a non-empty answer.")
            if not self.claims:
                raise ValueError("GENERATED response requires at least one claim.")
            if self.abstention_reason is not None:
                raise ValueError("GENERATED response must not include abstention_reason.")
            if self.error_detail is not None:
                raise ValueError("GENERATED response must not include error_detail.")

        elif self.generation_status == GenerationStatus.ABSTAINED:
            if self.abstention_reason is None or not self.abstention_reason.strip():
                raise ValueError("ABSTAINED response requires a non-empty abstention_reason.")
            if self.claims:
                raise ValueError("ABSTAINED response must not contain claims.")
            if self.answer is not None:
                raise ValueError("ABSTAINED response must not contain an answer.")

        elif self.generation_status in {
            GenerationStatus.MODEL_ERROR,
            GenerationStatus.INVALID_MODEL_OUTPUT,
        }:
            if self.answer is not None:
                raise ValueError(f"{self.generation_status.value} must not contain an answer.")
            if self.claims:
                raise ValueError(f"{self.generation_status.value} must not contain claims.")
            if self.error_detail is None or not self.error_detail.strip():
                raise ValueError(f"{self.generation_status.value} requires error_detail.")

        return self
