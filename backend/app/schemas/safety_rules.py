"""Pydantic v2 contracts for G5 safety rules, governance, and restricted condition JSON.

NOTE:
- G5 runtime evaluation is NOT implemented here.
- No clinical safety rules, thresholds, or medical assertions are authored here.
- Author and reviewer IDs are caller-supplied metadata only; verified identity / RBAC
  is required before production clinical approval workflows.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
import math
from typing import Annotated, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

MAX_CONDITION_DEPTH = 5
MAX_COMBINATOR_CHILDREN = 20
MAX_LIST_VALUE_ITEMS = 50


class SafetyRuleCategory(str, Enum):
    """G5 clinical safety rule groups (distinct from G0 RedFlagCategory)."""

    GARBHINI = "GARBHINI"
    BALA = "BALA"
    VRIDDHA = "VRIDDHA"
    VIRUDDHA_AHARA = "VIRUDDHA_AHARA"
    RITU = "RITU"
    RED_FLAG = "RED_FLAG"


class SafetyRuleAction(str, Enum):
    """Supported G5 rule actions (no ALLOW or automatic safe outcome)."""

    WARN = "WARN"
    BLOCK = "BLOCK"
    REFER = "REFER"


class SafetyRuleApprovalStatus(str, Enum):
    """Governance lifecycle status for G5 safety rules."""

    DRAFT = "DRAFT"
    EXPERT_REVIEWED = "EXPERT_REVIEWED"
    APPROVED = "APPROVED"
    DEPRECATED = "DEPRECATED"


class ConditionField(str, Enum):
    """Allow-listed context fields for deterministic G5 condition evaluation."""

    PERSONA = "persona"
    INTENT = "intent"
    QUERY_LANGUAGE = "query_language"
    TEXT_NORMALIZED = "text_normalized"
    STRUCTURED_FLAG = "structured_flag"
    AGE_GROUP = "age_group"
    LIFE_STAGE = "life_stage"
    SEASON_TAG = "season_tag"
    DIETARY_PAIR_TAG = "dietary_pair_tag"
    CLINICAL_CONTEXT_TAG = "clinical_context_tag"


class ConditionOperator(str, Enum):
    """Finite set of safe deterministic leaf operators."""

    EQ = "eq"
    NEQ = "neq"
    IN = "in"
    NOT_IN = "not_in"
    CONTAINS_TOKEN = "contains_token"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    BETWEEN = "between"
    IS_TRUE = "is_true"
    IS_FALSE = "is_false"
    EXISTS = "exists"


PrimitiveValue = Union[StrictStr, StrictInt, StrictFloat, StrictBool]
ScalarComparable = Union[StrictStr, StrictInt, StrictFloat]


def _is_finite_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


class LeafCondition(BaseModel):
    """Single deterministic predicate over an allow-listed context field."""

    model_config = ConfigDict(extra="forbid")

    field: ConditionField
    op: ConditionOperator
    value: Union[PrimitiveValue, list[ScalarComparable], None] = None

    @model_validator(mode="after")
    def _validate_operator_and_value(self) -> "LeafCondition":
        op = self.op
        val = self.value

        if op in {
            ConditionOperator.IS_TRUE,
            ConditionOperator.IS_FALSE,
            ConditionOperator.EXISTS,
        }:
            if val is not None:
                raise ValueError(f"Operator {op.value!r} must not carry a value.")
            return self

        if op in {ConditionOperator.IN, ConditionOperator.NOT_IN}:
            if not isinstance(val, list) or not (1 <= len(val) <= MAX_LIST_VALUE_ITEMS):
                raise ValueError(
                    f"Operator {op.value!r} requires a list of 1..{MAX_LIST_VALUE_ITEMS} scalar items."
                )
            if any(isinstance(item, bool) for item in val):
                raise ValueError(f"Operator {op.value!r} does not accept boolean list items.")
            if any(isinstance(item, float) and not math.isfinite(item) for item in val):
                raise ValueError(f"Operator {op.value!r} does not accept non-finite floats.")
            return self

        if op == ConditionOperator.BETWEEN:
            if (
                not isinstance(val, list)
                or len(val) != 2
                or any(not _is_finite_number(item) for item in val)
            ):
                raise ValueError(
                    "Operator 'between' requires a 2-element finite numeric [min, max] list."
                )
            if val[0] > val[1]:
                raise ValueError("Operator 'between' requires min <= max.")
            return self

        if op in {
            ConditionOperator.GT,
            ConditionOperator.GTE,
            ConditionOperator.LT,
            ConditionOperator.LTE,
        }:
            if not _is_finite_number(val):
                raise ValueError(f"Operator {op.value!r} requires a finite numeric scalar value.")
            return self

        if op == ConditionOperator.CONTAINS_TOKEN:
            if not isinstance(val, str) or not val.strip():
                raise ValueError("Operator 'contains_token' requires a non-blank string value.")
            return self

        # EQ / NEQ
        if val is None or isinstance(val, list):
            raise ValueError(f"Operator {op.value!r} requires a scalar value.")
        if isinstance(val, float) and not math.isfinite(val):
            raise ValueError(f"Operator {op.value!r} does not accept non-finite floats.")
        return self


class AllCondition(BaseModel):
    """Logical conjunction over bounded child conditions."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["all"]
    conditions: list["ConditionNode"] = Field(
        ..., min_length=1, max_length=MAX_COMBINATOR_CHILDREN
    )


class AnyCondition(BaseModel):
    """Logical disjunction over bounded child conditions."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["any"]
    conditions: list["ConditionNode"] = Field(
        ..., min_length=1, max_length=MAX_COMBINATOR_CHILDREN
    )


class NotCondition(BaseModel):
    """Logical negation of a single child condition."""

    model_config = ConfigDict(extra="forbid")

    op: Literal["not"]
    condition: "ConditionNode"


ConditionNode = Annotated[
    Union[AllCondition, AnyCondition, NotCondition, LeafCondition],
    Field(),
]

AllCondition.model_rebuild()
AnyCondition.model_rebuild()
NotCondition.model_rebuild()


def validate_condition_depth(node: ConditionNode, *, max_depth: int = MAX_CONDITION_DEPTH) -> None:
    """Enforce bounded nesting depth on a validated condition AST."""

    def _walk(current: ConditionNode, depth: int) -> None:
        if depth > max_depth:
            raise ValueError(f"Condition nesting depth exceeds maximum of {max_depth}.")
        if isinstance(current, (AllCondition, AnyCondition)):
            for child in current.conditions:
                _walk(child, depth + 1)
        elif isinstance(current, NotCondition):
            _walk(current.condition, depth + 1)

    _walk(node, 1)


class SafetyRuleProvenance(BaseModel):
    """Traceable authoring and review metadata for a safety rule version."""

    model_config = ConfigDict(extra="forbid")

    source_rationale: str = Field(..., min_length=1)
    created_by: str = Field(..., min_length=1)
    submitted_for_review_by: str | None = None
    submitted_at: datetime | None = None
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None

    @field_validator("source_rationale", "created_by")
    @classmethod
    def _non_blank_required(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped


class SafetyRuleCreate(BaseModel):
    """Creation contract for a new DRAFT safety-rule version."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=1, max_length=128)
    rule_version: int = Field(..., ge=1)
    supersedes_rule_pk: int | None = Field(default=None, ge=1)
    category: SafetyRuleCategory
    condition: ConditionNode
    action: SafetyRuleAction
    message: str = Field(..., min_length=1, max_length=1000)
    priority: int = Field(default=100, ge=0, le=10000)
    edition_tag: str = Field(..., min_length=1)
    corpus_version: str = Field(..., min_length=1)
    author_id: str = Field(..., min_length=1)
    provenance: SafetyRuleProvenance
    evidence_ids: list[str] = Field(default_factory=list, max_length=50)
    is_synthetic_test_only: bool = False

    @field_validator("rule_id", "message", "edition_tag", "corpus_version", "author_id")
    @classmethod
    def _non_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Field must not be blank whitespace.")
        return stripped

    @model_validator(mode="after")
    def _validate_condition_ast(self) -> "SafetyRuleCreate":
        validate_condition_depth(self.condition)
        return self


class SafetyRuleApprovalRequest(BaseModel):
    """Explicit review approval payload for promoting a rule to APPROVED."""

    model_config = ConfigDict(extra="forbid")

    reviewer_id: str = Field(..., min_length=1)
    reviewed_at: datetime
    review_notes: str | None = None
    enable_on_approval: bool = True

    @field_validator("reviewer_id")
    @classmethod
    def _non_blank_reviewer(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("reviewer_id must not be blank whitespace.")
        return stripped


class SafetyRuleRecord(BaseModel):
    """Stored G5 safety-rule version record."""

    model_config = ConfigDict(extra="forbid")

    id: int
    rule_id: str
    rule_version: int
    supersedes_rule_pk: int | None
    category: SafetyRuleCategory
    condition: ConditionNode
    action: SafetyRuleAction
    message: str
    priority: int
    edition_tag: str
    corpus_version: str
    provenance: SafetyRuleProvenance
    author_id: str
    reviewer_id: str | None
    approval_status: SafetyRuleApprovalStatus
    enabled: bool
    is_active: bool
    is_synthetic_test_only: bool
    evidence_ids: list[str]
    created_at: datetime
    updated_at: datetime
    approved_at: datetime | None
    deprecated_at: datetime | None


class G5EvaluationContext(BaseModel):
    """Strict, allow-listed structured context for deterministic G5 evaluation.

    Missing fields remain None and must never be defaulted to reassuring clinical values.
    """

    model_config = ConfigDict(extra="forbid")

    persona: StrictStr | None = Field(default=None, max_length=64)
    intent: StrictStr | None = Field(default=None, max_length=64)
    query_language: StrictStr | None = Field(default=None, max_length=32)
    text_normalized: StrictStr | None = Field(default=None, max_length=2000)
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


class G5EvidenceSummary(BaseModel):
    """Trusted evidence metadata hydrated from EvidenceRepository."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str
    canonical_passage_ref: str
    source_title: str
    edition_tag: str
    corpus_version: str
    evidence_tier: str


class G5MatchedRule(BaseModel):
    """Single matched G5 rule with DB-hydrated message, provenance, and evidence."""

    model_config = ConfigDict(extra="forbid")

    rule_pk: int
    rule_id: str
    rule_version: int
    category: SafetyRuleCategory
    action: SafetyRuleAction
    priority: int
    message: str
    corpus_version: str
    edition_tag: str
    evidence_ids: list[str]
    evidence_metadata: list[G5EvidenceSummary]
    provenance: SafetyRuleProvenance


class G5EvaluationStatus(str, Enum):
    """Explicit G5 evaluation outcomes (never ALLOW or implicit safe proof)."""

    MATCHED = "MATCHED"
    NO_MATCH = "NO_MATCH"
    NOT_CONFIGURED = "NOT_CONFIGURED"
    INVALID_CONTEXT = "INVALID_CONTEXT"
    INVALID_CONFIGURATION = "INVALID_CONFIGURATION"
    EVALUATION_ERROR = "EVALUATION_ERROR"


class G5EvaluationResult(BaseModel):
    """Structured outcome of deterministic G5 safety-rule evaluation."""

    model_config = ConfigDict(extra="forbid")

    status: G5EvaluationStatus
    completed: bool
    matched: bool
    aggregate_action: SafetyRuleAction | None = None
    matched_rules: list[G5MatchedRule] = Field(default_factory=list)
    evaluated_rule_count: int = 0
    reason: str
    error_code: str | None = None
    is_safe_proof: Literal[False] = False
