"""Pydantic v2 contracts for G4 claim and citation verification."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.evidence import EvidenceTier, LicenceInfo, VerificationStatus
from app.schemas.generation import ClaimType, GenerationStatus


class ClaimVerificationStatus(str, Enum):
    """Per-claim verification outcome assigned independently by G4."""

    SUPPORTED = "SUPPORTED"
    UNSUPPORTED = "UNSUPPORTED"
    CONTRADICTED = "CONTRADICTED"
    UNVERIFIED = "UNVERIFIED"
    INVALID_CITATION = "INVALID_CITATION"


class QuotationCheckStatus(str, Enum):
    """Verbatim quotation verification status against stored original_text."""

    EXACT_MATCH = "EXACT_MATCH"
    MISMATCH = "MISMATCH"
    NO_QUOTATION = "NO_QUOTATION"
    UNVERIFIABLE = "UNVERIFIABLE"


class NumericCheckStatus(str, Enum):
    """Numeric and unit verification status against cited passages."""

    MATCHED = "MATCHED"
    UNSUPPORTED = "UNSUPPORTED"
    NO_NUMBERS = "NO_NUMBERS"
    UNVERIFIABLE = "UNVERIFIABLE"


class G4VerificationStatus(str, Enum):
    """Overall G4 verification summary status."""

    VERIFIED = "VERIFIED"
    PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
    UNVERIFIED = "UNVERIFIED"
    VERIFICATION_ERROR = "VERIFICATION_ERROR"


class VerifiedCitation(BaseModel):
    """Trusted citation metadata hydrated strictly from EvidenceRepository."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    canonical_passage_ref: str
    source_id: str
    source_title: str
    author: str | None = None
    edition_tag: str
    numbering_scheme: str
    source_locator: str
    corpus_version: str
    original_text: str
    approved_translation: str | None = None
    evidence_tier: EvidenceTier
    verification_status: VerificationStatus
    licence: LicenceInfo
    source_location: str | None = None


class ClaimVerificationResult(BaseModel):
    """Detailed deterministic G4 verification result for a single G3 claim."""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    claim_text: str
    claim_type: ClaimType
    verification_status: ClaimVerificationStatus
    quotation_status: QuotationCheckStatus
    numeric_status: NumericCheckStatus
    verified_citations: list[VerifiedCitation] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)


class G4VerificationResponse(BaseModel):
    """Structured output of G4VerificationService."""

    model_config = ConfigDict(extra="forbid")

    status: G4VerificationStatus
    g3_status: GenerationStatus
    claim_results: list[ClaimVerificationResult] = Field(default_factory=list)
    supported_claim_count: int = 0
    rejected_claim_count: int = 0
    unverified_claim_count: int = 0
    error_detail: str | None = None
