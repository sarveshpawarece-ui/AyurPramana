"""Pydantic v2 contracts for Pramana evidence records, provenance, and governance."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SEGMENT_PATTERN = re.compile(r"^[A-Za-z0-9._-]+$")


class EvidenceTier(str, Enum):
    """Epistemic authority tiers for AyurPramana evidence."""

    T1 = "T1"  # Authenticated classical Samhita passages
    T2 = "T2"  # Authorised commentaries and Tika
    T3 = "T3"  # Authorised reference works, pharmacopoeias, and terminology
    T4 = "T4"  # Modern scientific evidence
    T5 = "T5"  # Clearly labelled Yukti or model inference based on verified premises


class VerificationStatus(str, Enum):
    """Governance lifecycle status for evidence records."""

    DRAFT = "DRAFT"
    EXPERT_REVIEWED = "EXPERT_REVIEWED"
    APPROVED = "APPROVED"
    DEPRECATED = "DEPRECATED"


class LicenceStatus(str, Enum):
    """Honest licensing posture without fabricating unverified rights."""

    PUBLIC_DOMAIN = "PUBLIC_DOMAIN"
    VERIFIED_OPEN = "VERIFIED_OPEN"
    PENDING_REVIEW = "PENDING_REVIEW"
    UNKNOWN = "UNKNOWN"


class PassageRole(str, Enum):
    """Fine-grained scholarly passage classification within an edition."""

    MULA_VERSE = "MULA_VERSE"
    MULA_HALF_VERSE = "MULA_HALF_VERSE"
    MULA_PROSE = "MULA_PROSE"
    COMMENTARY = "COMMENTARY"
    QUOTATION = "QUOTATION"
    CROSS_REFERENCE = "CROSS_REFERENCE"
    EDITORIAL_MATERIAL = "EDITORIAL_MATERIAL"
    UNCERTAIN = "UNCERTAIN"


class SegmentPart(str, Enum):
    """Explicit half-verse or prose segment marker."""

    FULL = "FULL"
    AB = "AB"
    CD = "CD"
    PROSE = "PROSE"
    OTHER = "OTHER"


class LicenceInfo(BaseModel):
    """Licensing metadata for an evidence source or edition."""

    model_config = ConfigDict(extra="forbid")

    status: LicenceStatus = LicenceStatus.UNKNOWN
    name: str | None = None
    notes: str | None = None

    @field_validator("name", "notes")
    @classmethod
    def _reject_blank_optional(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Optional licence text must not be blank whitespace; use None.")
        return value


class ProvenanceInfo(BaseModel):
    """Traceable ingestion and expert-review provenance."""

    model_config = ConfigDict(extra="forbid")

    extraction_method: str = Field(..., min_length=1)
    source_checksum: str = Field(..., min_length=8)
    ingested_at: datetime
    ingested_by: str = Field(..., min_length=1)
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None

    @field_validator("extraction_method", "source_checksum", "ingested_by")
    @classmethod
    def _non_blank_required(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Field must not be blank whitespace.")
        return value.strip()

    @field_validator("reviewer_id")
    @classmethod
    def _non_blank_reviewer(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("reviewer_id must not be blank whitespace; use None.")
        return value.strip() if value is not None else None


def validate_evidence_segment(value: str, field_name: str) -> str:
    """Validate an identifier segment: safe characters only, never containing '__'."""
    if not value or not value.strip():
        raise ValueError(f"{field_name} must not be empty.")
    if "__" in value:
        raise ValueError(f"{field_name} must not contain double underscores ('__').")
    if not _SEGMENT_PATTERN.match(value):
        raise ValueError(
            f"{field_name} must match ^[A-Za-z0-9._-]+$ (got {value!r})."
        )
    return value


def build_evidence_id(
    source_id: str,
    edition_tag: str,
    numbering_scheme: str,
    source_locator: str,
    corpus_version: str,
) -> str:
    """Deterministically build an edition- and corpus-scoped evidence_id."""
    parts = [
        validate_evidence_segment(source_id, "source_id"),
        validate_evidence_segment(edition_tag, "edition_tag"),
        validate_evidence_segment(numbering_scheme, "numbering_scheme"),
        validate_evidence_segment(source_locator, "source_locator"),
        validate_evidence_segment(corpus_version, "corpus_version"),
    ]
    return "__".join(parts)


class _EvidenceBase(BaseModel):
    """Shared validation logic for Pramana evidence records."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str | None = None
    canonical_passage_ref: str = Field(..., min_length=1)
    source_id: str = Field(..., min_length=1)
    source_title: str = Field(..., min_length=1)
    author: str | None = None
    edition_tag: str = Field(..., min_length=1)
    numbering_scheme: str = Field(..., min_length=1)
    source_locator: str = Field(..., min_length=1)
    corpus_version: str = Field(..., min_length=1)
    language: Literal["sa", "sa-Latn", "en", "hi", "mr", "mixed"]
    original_text: str = Field(..., min_length=1)
    approved_translation: str | None = None
    evidence_tier: EvidenceTier
    verification_status: VerificationStatus = VerificationStatus.DRAFT
    licence: LicenceInfo = Field(default_factory=LicenceInfo)
    source_location: str | None = None
    provenance: ProvenanceInfo
    supporting_premise_ids: list[str] = Field(default_factory=list)
    passage_role: PassageRole | None = None
    segment_part: SegmentPart | None = None
    parent_passage_ref: str | None = None
    sequence_order: int | None = Field(default=None, ge=0)
    bracket_local_locator: str | None = None
    attributed_source: str | None = None

    @field_validator(
        "canonical_passage_ref",
        "source_title",
    )
    @classmethod
    def _strip_required_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Field must not be blank whitespace.")
        return value.strip()

    @field_validator("source_id", "edition_tag", "numbering_scheme", "source_locator", "corpus_version")
    @classmethod
    def _validate_id_segments(cls, value: str, info) -> str:
        return validate_evidence_segment(value, info.field_name)

    @field_validator("original_text")
    @classmethod
    def _preserve_original_text(cls, value: str) -> str:
        # Preserve original_text verbatim without stripping or normalizing.
        if not value.strip():
            raise ValueError("original_text must contain non-whitespace content.")
        return value

    @field_validator(
        "author",
        "approved_translation",
        "source_location",
        "parent_passage_ref",
        "bracket_local_locator",
        "attributed_source",
    )
    @classmethod
    def _reject_blank_optional_strings(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Optional text fields must not be blank whitespace; use None.")
        return value

    @model_validator(mode="after")
    def _validate_cross_field_rules(self) -> "_EvidenceBase":
        expected_id = build_evidence_id(
            source_id=self.source_id,
            edition_tag=self.edition_tag,
            numbering_scheme=self.numbering_scheme,
            source_locator=self.source_locator,
            corpus_version=self.corpus_version,
        )
        if self.evidence_id is None:
            self.evidence_id = expected_id
        elif self.evidence_id != expected_id:
            raise ValueError(
                f"evidence_id {self.evidence_id!r} does not match expected deterministic ID {expected_id!r}."
            )

        if self.evidence_tier == EvidenceTier.T5:
            cleaned_premises = [p.strip() for p in self.supporting_premise_ids if p.strip()]
            if not cleaned_premises:
                raise ValueError(
                    "T5 (Yukti / model inference) records require non-empty supporting_premise_ids."
                )
            self.supporting_premise_ids = cleaned_premises

        return self


class EvidenceCreate(_EvidenceBase):
    """Ingestion contract: always enters as DRAFT and rejects pre-approved records."""

    @model_validator(mode="after")
    def _enforce_ingestion_status(self) -> "EvidenceCreate":
        if self.verification_status in {VerificationStatus.APPROVED, VerificationStatus.DEPRECATED}:
            raise ValueError(
                f"Ingestion cannot assign status {self.verification_status.value}; new records must enter as DRAFT."
            )
        if self.verification_status != VerificationStatus.DRAFT:
            raise ValueError("New evidence records must enter with verification_status='DRAFT'.")
        return self


class EvidenceRecord(_EvidenceBase):
    """Stored and retrieved Pramana evidence record."""

    evidence_id: str


class ApprovalRequest(BaseModel):
    """Explicit expert approval payload for promoting a DRAFT/EXPERT_REVIEWED record."""

    model_config = ConfigDict(extra="forbid")

    reviewer_id: str = Field(..., min_length=1)
    reviewed_at: datetime
    notes: str | None = None

    @field_validator("reviewer_id")
    @classmethod
    def _non_blank_reviewer(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("reviewer_id must not be blank whitespace.")
        return value.strip()
