"""Pydantic v2 contracts for Schema V4 scholarly review cases and append-only events.

SECURITY LIMITATION:
No user authentication or RBAC system exists yet. `actor_id` and `reassigned_by`
are recorded attribution strings (`UNAUTHENTICATED_RECORD`), not verified identities.
Scholarly review approval never approves evidence or licensing status.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReviewEventType(str, Enum):
    REVIEW = "REVIEW"
    ESCALATION = "ESCALATION"


class ReviewerRole(str, Enum):
    PRIMARY = "PRIMARY"
    INDEPENDENT = "INDEPENDENT"
    ADJUDICATOR = "ADJUDICATOR"


class ActorRole(str, Enum):
    PRIMARY = "PRIMARY"
    INDEPENDENT = "INDEPENDENT"
    ADJUDICATOR = "ADJUDICATOR"
    COORDINATOR = "COORDINATOR"


class SupersessionType(str, Enum):
    SELF_CORRECTION = "SELF_CORRECTION"
    ROLE_REASSIGNMENT = "ROLE_REASSIGNMENT"
    REOPEN_CORRECTION = "REOPEN_CORRECTION"


class ScholarClassification(str, Enum):
    MULA_VERSE = "MULA_VERSE"
    MULA_HALF_VERSE = "MULA_HALF_VERSE"
    MULA_PROSE = "MULA_PROSE"
    COMMENTARY = "COMMENTARY"
    QUOTATION = "QUOTATION"
    CROSS_REFERENCE = "CROSS_REFERENCE"
    EDITORIAL_MATERIAL = "EDITORIAL_MATERIAL"
    UNCERTAIN_REQUIRES_FURTHER_RESEARCH = "UNCERTAIN_REQUIRES_FURTHER_RESEARCH"


class ScholarReviewStatus(str, Enum):
    PENDING_SCHOLAR_REVIEW = "PENDING_SCHOLAR_REVIEW"
    PRIMARY_REVIEW_COMPLETE = "PRIMARY_REVIEW_COMPLETE"
    INDEPENDENT_REVIEW_COMPLETE = "INDEPENDENT_REVIEW_COMPLETE"
    HUMAN_REVIEW_AGREED = "HUMAN_REVIEW_AGREED"
    REVIEW_DISAGREEMENT = "REVIEW_DISAGREEMENT"
    PENDING_ADJUDICATION = "PENDING_ADJUDICATION"
    ADJUDICATED = "ADJUDICATED"
    UNCERTAIN_REQUIRES_FURTHER_RESEARCH = "UNCERTAIN_REQUIRES_FURTHER_RESEARCH"


class ScholarReviewCaseCreate(BaseModel):
    """Input contract for creating a scholarly review case."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1, max_length=80)
    package_id: str = Field(..., min_length=1, max_length=120)
    edition_id: str = Field(..., min_length=1, max_length=200)
    chapter_number: int | None = Field(default=None, ge=1)
    printed_page: str | None = Field(default=None, max_length=40)
    archive_leaf: int | None = Field(default=None, ge=0)
    target_evidence_id: str | None = Field(default=None, max_length=255)

    @field_validator("case_id", "package_id", "edition_id")
    @classmethod
    def _non_blank_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped


class ScholarReviewCase(BaseModel):
    """Stored scholarly review case with cached projection fields."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    package_id: str
    edition_id: str
    chapter_number: int | None = None
    printed_page: str | None = None
    archive_leaf: int | None = None
    target_evidence_id: str | None = None
    active_review_cycle: int
    current_review_status: ScholarReviewStatus
    final_classification: ScholarClassification | None = None
    final_canonical_locator: str | None = None
    created_at: str
    updated_at: str


class ScholarReviewEventCreate(BaseModel):
    """Append-only scholarly REVIEW event payload."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1)
    reviewer_role: ReviewerRole
    actor_id: str = Field(..., min_length=1, max_length=120)
    qualification: str | None = Field(default=None, max_length=200)
    review_date: datetime | None = None
    is_provisional: bool = True
    classification_decision: ScholarClassification
    canonical_locator_decision: str | None = Field(default=None, max_length=200)
    written_rationale: str = Field(..., min_length=1, max_length=4000)
    supporting_references: list[str] = Field(default_factory=list)
    supersedes_event_id: int | None = Field(default=None, ge=1)
    supersession_type: SupersessionType | None = None
    reassigned_by: str | None = Field(default=None, max_length=120)
    reassignment_reason: str | None = Field(default=None, max_length=1000)

    @field_validator("case_id", "actor_id", "written_rationale")
    @classmethod
    def _non_blank_req(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped

    @model_validator(mode="after")
    def _validate_supersession_fields(self) -> "ScholarReviewEventCreate":
        if (self.supersedes_event_id is None) != (self.supersession_type is None):
            raise ValueError("supersedes_event_id and supersession_type must be provided together.")
        if self.supersession_type == SupersessionType.ROLE_REASSIGNMENT:
            if not self.reassigned_by or not self.reassigned_by.strip():
                raise ValueError("ROLE_REASSIGNMENT requires non-empty reassigned_by.")
            if not self.reassignment_reason or not self.reassignment_reason.strip():
                raise ValueError("ROLE_REASSIGNMENT requires non-empty reassignment_reason.")
            self.reassigned_by = self.reassigned_by.strip()
            self.reassignment_reason = self.reassignment_reason.strip()
        else:
            if self.reassigned_by is not None or self.reassignment_reason is not None:
                raise ValueError("reassigned_by and reassignment_reason are only allowed for ROLE_REASSIGNMENT.")
        if self.reviewer_role == ReviewerRole.ADJUDICATOR and self.is_provisional:
            raise ValueError("ADJUDICATOR review events cannot be provisional.")
        return self


class EscalationEventCreate(BaseModel):
    """Append-only ESCALATION event transitioning REVIEW_DISAGREEMENT -> PENDING_ADJUDICATION."""

    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(..., min_length=1)
    actor_role: Literal["PRIMARY", "INDEPENDENT", "COORDINATOR"] = "COORDINATOR"
    actor_id: str = Field(..., min_length=1, max_length=120)
    written_rationale: str = Field(..., min_length=1, max_length=2000)

    @field_validator("case_id", "actor_id", "written_rationale")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped


class ScholarReviewEvent(BaseModel):
    """Stored immutable scholarly review or escalation event."""

    model_config = ConfigDict(extra="forbid")

    event_id: int
    case_id: str
    review_cycle: int
    event_type: ReviewEventType
    reviewer_role: ReviewerRole | None = None
    actor_role: ActorRole
    actor_id: str
    qualification: str | None = None
    review_date: str | None = None
    identity_verification_mode: Literal["UNAUTHENTICATED_RECORD"] = "UNAUTHENTICATED_RECORD"
    supersedes_event_id: int | None = None
    supersession_type: SupersessionType | None = None
    reassigned_by: str | None = None
    reassignment_reason: str | None = None
    is_provisional: bool
    classification_decision: ScholarClassification | None = None
    canonical_locator_decision: str | None = None
    written_rationale: str
    supporting_references: list[str] = Field(default_factory=list)
    created_at: str
