"""Pydantic v2 request contracts for G0-G6 pipeline orchestration.

Accepts only validated user inputs; never accepts prebuilt gate decisions,
client-controlled trusted_persona, or internal G5 context overrides.
"""

from __future__ import annotations

import math
from typing import Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
)

from app.schemas.retrieval import EligibleEvidenceTier
from app.schemas.safety import ScopeIntent


class PipelineClinicalContext(BaseModel):
    """Explicitly approved client-suppliable subset of G5EvaluationContext.

    Excludes internal trusted fields (`persona`, `intent`, `text_normalized`).
    Omitted fields remain unset so G5 three-valued logic preserves `model_fields_set`.
    """

    model_config = ConfigDict(extra="forbid")

    query_language: StrictStr | None = Field(default=None, max_length=32)
    structured_flag: StrictBool | None = None
    age_group: Union[StrictStr, StrictInt, StrictFloat, None] = None
    life_stage: StrictStr | None = Field(default=None, max_length=64)
    season_tag: StrictStr | None = Field(default=None, max_length=64)
    dietary_pair_tag: StrictStr | None = Field(default=None, max_length=128)
    clinical_context_tag: StrictStr | None = Field(default=None, max_length=128)

    @field_validator("age_group")
    @classmethod
    def _validate_age_group(
        cls, value: Union[str, int, float, None]
    ) -> Union[str, int, float, None]:
        if value is None:
            return None
        if isinstance(value, bool):
            raise ValueError("age_group must not be a boolean.")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("age_group must be a finite number.")
        if isinstance(value, str) and len(value) > 64:
            raise ValueError("age_group string exceeds maximum length of 64.")
        return value


class PipelineQARequest(BaseModel):
    """Validated entry request for the G0-G6 AyurPramana QA pipeline."""

    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=500)
    intent: ScopeIntent = ScopeIntent.EDUCATIONAL_QUERY
    retrieval_limit: int = Field(default=10, ge=1, le=50)
    evidence_tiers: list[EligibleEvidenceTier] | None = None
    structured_context: dict[str, str | int | float | bool | None] = Field(
        default_factory=dict
    )
    clinical_context: PipelineClinicalContext | None = None
    untrusted_persona: str | None = None

    @field_validator("query")
    @classmethod
    def _preserve_non_blank_query(cls, value: str) -> str:
        # Preserve original query verbatim while rejecting blank whitespace.
        if not value.strip():
            raise ValueError("Query must not be empty or whitespace-only.")
        return value

    @field_validator("evidence_tiers")
    @classmethod
    def _non_empty_tiers(
        cls, value: list[EligibleEvidenceTier] | None
    ) -> list[EligibleEvidenceTier] | None:
        if value is not None and len(value) == 0:
            raise ValueError("evidence_tiers must not be empty; omit or provide T1-T4.")
        return value
