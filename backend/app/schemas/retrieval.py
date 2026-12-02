"""Pydantic v2 request and response contracts for G2 lexical retrieval (Vidyarthi Mode)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.evidence import EvidenceTier, LicenceInfo, VerificationStatus


class EligibleEvidenceTier(str, Enum):
    """Tiers eligible for normal G2 classical/reference retrieval (excludes T5)."""

    T1 = "T1"
    T2 = "T2"
    T3 = "T3"
    T4 = "T4"


class RetrievalStatus(str, Enum):
    """Explicit G2 retrieval outcomes (finding candidates != verifying an answer)."""

    RETRIEVED = "RETRIEVED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    INVALID_QUERY = "INVALID_QUERY"
    RETRIEVAL_ERROR = "RETRIEVAL_ERROR"


class RetrievalMode(str, Enum):
    """Execution mode diagnostic for G2 retrieval."""

    LEXICAL_ONLY = "lexical_only"
    SEMANTIC_ONLY = "semantic_only"
    HYBRID = "hybrid"
    LEXICAL_FALLBACK = "lexical_fallback"


class RetrievalDiagnostics(BaseModel):
    """Non-sensitive retrieval execution diagnostics."""

    model_config = ConfigDict(extra="forbid")

    retrieval_mode: RetrievalMode
    lexical_candidate_count: int = 0
    semantic_candidate_count: int = 0
    fused_candidate_count: int = 0
    fallback_reason: str | None = None
    skipped_stale_vectors: int = 0
    skipped_invalid_vectors: int = 0


class RetrievalSearchRequest(BaseModel):
    """Validated input for read-only G2 Vidyarthi evidence search."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=500)
    limit: int = Field(default=10, ge=1, le=50)
    evidence_tiers: list[EligibleEvidenceTier] | None = None
    source_ids: list[str] | None = Field(default=None, max_length=25)
    edition_tags: list[str] | None = Field(default=None, max_length=25)
    locator_prefix: str | None = Field(default=None, max_length=120)
    languages: list[str] | None = Field(default=None, max_length=25)

    @field_validator("query")
    @classmethod
    def _non_blank_query(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Search query must not be empty or whitespace-only.")
        return stripped

    @field_validator("evidence_tiers")
    @classmethod
    def _non_empty_tiers(
        cls, value: list[EligibleEvidenceTier] | None
    ) -> list[EligibleEvidenceTier] | None:
        if value is not None and len(value) == 0:
            raise ValueError("evidence_tiers must not be an empty list; omit or provide T1-T4.")
        return value

    @field_validator("source_ids", "edition_tags", "languages")
    @classmethod
    def _validate_filter_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(value) == 0:
            raise ValueError("Filter list must not be empty; omit or provide at least one value.")
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            stripped = item.strip()
            if not stripped:
                raise ValueError("Filter values must not be empty or whitespace-only.")
            if len(stripped) > 100:
                raise ValueError("Filter values must not exceed 100 characters.")
            if stripped not in seen:
                seen.add(stripped)
                normalized.append(stripped)
        return normalized

    @field_validator("locator_prefix")
    @classmethod
    def _validate_locator_prefix(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            raise ValueError("locator_prefix must not be empty or whitespace-only.")
        return stripped


class RetrievedEvidenceCandidate(BaseModel):
    """Student-facing evidence candidate preserving exact edition-specific identity."""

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
    language: str
    original_text: str
    approved_translation: str | None = None
    evidence_tier: EvidenceTier
    verification_status: VerificationStatus
    licence: LicenceInfo
    source_location: str | None = None
    lexical_rank: int | None = None
    semantic_rank: int | None = None
    rrf_score: float | None = None


class RetrievalSearchResponse(BaseModel):
    """Structured G2 retrieval response."""

    model_config = ConfigDict(extra="forbid")

    status: RetrievalStatus
    query: str
    normalized_query: str
    candidate_count: int
    candidates: list[RetrievedEvidenceCandidate]
    message: str
    diagnostics: RetrievalDiagnostics | None = None
