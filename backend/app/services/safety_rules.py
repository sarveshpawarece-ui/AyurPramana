"""G5 deterministic safety-rule evaluation engine.

CRITICAL SAFETY & ARCHITECTURE PRINCIPLES:
- Evaluates only governed, APPROVED, enabled, active, non-synthetic-test-only
  rules stored in SQLite via SafetyRuleRepository.
- Revalidates rule AST, approval provenance, evidence eligibility (APPROVED,
  T1-T4, edition/corpus match), and active corpus currency before evaluation.
- Never invents clinical rules, thresholds, or referral instructions.
- Never calls AyurParam or any LLM, and never treats NO_MATCH as proof of safety.
- Future pipeline boundary: G0 -> G1 -> G2 -> G3 -> G4 -> G5 -> G6 -> G7.
"""

from __future__ import annotations

from enum import Enum
import logging
import math
import re
from typing import Any

from pydantic import ValidationError

from app.repositories.evidence_repo import EvidenceRepository
from app.repositories.safety_rule_repo import (
    SafetyRuleGovernanceError,
    SafetyRuleRepository,
)
from app.schemas.safety_rules import (
    AllCondition,
    AnyCondition,
    ConditionNode,
    ConditionOperator,
    G5EvaluationContext,
    G5EvaluationResult,
    G5EvaluationStatus,
    G5EvidenceSummary,
    G5MatchedRule,
    LeafCondition,
    NotCondition,
    SafetyRuleAction,
    SafetyRuleApprovalStatus,
    SafetyRuleRecord,
    validate_condition_depth,
)
from app.services.text_normalization import fold_iast_to_latin, normalize_devanagari

logger = logging.getLogger("ayurpramana.g5")

_ACTION_PRECEDENCE: dict[SafetyRuleAction, int] = {
    SafetyRuleAction.WARN: 1,
    SafetyRuleAction.BLOCK: 2,
    SafetyRuleAction.REFER: 3,
}


def _is_finite_number(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def _strict_eq(left: object, right: object) -> bool:
    """Compare scalar values without coercing bool <-> int/float."""
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if _is_finite_number(left) and _is_finite_number(right):
        return left == right
    if isinstance(left, str) and isinstance(right, str):
        return left == right
    return False


def _contains_token_unicode_safe(haystack: str, token: str) -> bool:
    """Deterministic, Unicode-safe token-boundary matching for Devanagari and IAST.

    Uses whitespace boundaries on normalized Devanagari and folded-IAST strings
    rather than regex ``\\b``, which splits inside Devanagari combining marks.
    Not a clinically validated NLP system; does not split unsegmented compounds.
    """
    pat_deva = normalize_devanagari(token)
    val_deva = normalize_devanagari(haystack)
    if pat_deva and val_deva:
        if re.search(rf"(?:^|\s){re.escape(pat_deva)}(?=\s|$)", val_deva) is not None:
            return True

    pat_latin = fold_iast_to_latin(token)
    val_latin = fold_iast_to_latin(haystack)
    if pat_latin and val_latin:
        if re.search(rf"(?:^|\s){re.escape(pat_latin)}(?=\s|$)", val_latin) is not None:
            return True

    return False


class TriState(str, Enum):
    """Kleene three-valued evaluation result (never Python bool)."""

    TRUE = "TRUE"
    FALSE = "FALSE"
    UNKNOWN = "UNKNOWN"


def _tri_not(value: TriState) -> TriState:
    if value is TriState.TRUE:
        return TriState.FALSE
    if value is TriState.FALSE:
        return TriState.TRUE
    return TriState.UNKNOWN


def _tri_all(values: list[TriState]) -> TriState:
    if TriState.FALSE in values:
        return TriState.FALSE
    if TriState.UNKNOWN in values:
        return TriState.UNKNOWN
    return TriState.TRUE


def _tri_any(values: list[TriState]) -> TriState:
    if TriState.TRUE in values:
        return TriState.TRUE
    if TriState.UNKNOWN in values:
        return TriState.UNKNOWN
    return TriState.FALSE


class _InvalidRuleConfigurationError(ValueError):
    """Raised when an active rule fails runtime governance or evidence checks."""


class G5SafetyRulesService:
    """Deterministic, fail-closed G5 safety-rule evaluation service."""

    def __init__(
        self,
        rule_repo: SafetyRuleRepository,
        evidence_repo: EvidenceRepository,
    ) -> None:
        self._rule_repo = rule_repo
        self._evidence_repo = evidence_repo

    def _load_validated_active_rules(
        self,
    ) -> list[tuple[SafetyRuleRecord, list[G5EvidenceSummary]]]:
        """Load active rules and revalidate governance, AST, and evidence currency."""
        active_rules = self._rule_repo.list_rules(active_only=True)
        # Deterministic ordering: priority ASC, rule_id ASC, rule_version DESC, id ASC.
        active_rules.sort(
            key=lambda r: (r.priority, r.rule_id, -r.rule_version, r.id)
        )

        validated_bundle: list[tuple[SafetyRuleRecord, list[G5EvidenceSummary]]] = []
        for rule in active_rules:
            if rule.approval_status != SafetyRuleApprovalStatus.APPROVED:
                raise _InvalidRuleConfigurationError(
                    f"Active rule {rule.rule_id} v{rule.rule_version} is not APPROVED."
                )
            if not rule.enabled or not rule.is_active:
                raise _InvalidRuleConfigurationError(
                    f"Rule {rule.rule_id} v{rule.rule_version} is not enabled and active."
                )
            if rule.is_synthetic_test_only:
                raise _InvalidRuleConfigurationError(
                    f"Synthetic test-only rule {rule.rule_id} cannot execute."
                )
            if rule.reviewer_id is None or rule.approved_at is None:
                raise _InvalidRuleConfigurationError(
                    f"Rule {rule.rule_id} v{rule.rule_version} is missing approval provenance."
                )
            if rule.reviewer_id == rule.author_id:
                raise _InvalidRuleConfigurationError(
                    f"Rule {rule.rule_id} v{rule.rule_version} violates distinct-reviewer requirement."
                )

            try:
                validate_condition_depth(rule.condition)
                evidence_ids = self._rule_repo.validate_evidence_references(rule.id)
            except (ValueError, SafetyRuleGovernanceError) as exc:
                raise _InvalidRuleConfigurationError(str(exc)) from exc

            summaries: list[G5EvidenceSummary] = []
            for eid in evidence_ids:
                ev = self._evidence_repo.get_by_evidence_id(eid)
                if ev is None:
                    raise _InvalidRuleConfigurationError(
                        f"Evidence record {eid!r} could not be hydrated."
                    )
                summaries.append(
                    G5EvidenceSummary(
                        evidence_id=ev.evidence_id,
                        canonical_passage_ref=ev.canonical_passage_ref,
                        source_title=ev.source_title,
                        edition_tag=ev.edition_tag,
                        corpus_version=ev.corpus_version,
                        evidence_tier=ev.evidence_tier.value,
                    )
                )

            validated_bundle.append((rule, summaries))

        return validated_bundle

    def _eval_node(self, node: ConditionNode, ctx: G5EvaluationContext) -> TriState:
        """Deterministically evaluate a validated ConditionNode using Kleene 3-valued logic."""
        if isinstance(node, AllCondition):
            results = [self._eval_node(child, ctx) for child in node.conditions]
            return _tri_all(results)

        if isinstance(node, AnyCondition):
            results = [self._eval_node(child, ctx) for child in node.conditions]
            return _tri_any(results)

        if isinstance(node, NotCondition):
            return _tri_not(self._eval_node(node.condition, ctx))

        if not isinstance(node, LeafCondition):
            raise _InvalidRuleConfigurationError(
                f"Unsupported AST node type: {type(node).__name__}"
            )

        field_name = node.field.value
        is_supplied = field_name in ctx.model_fields_set
        ctx_val: Any = getattr(ctx, field_name)
        op = node.op
        target = node.value

        if op == ConditionOperator.EXISTS:
            if not is_supplied:
                return TriState.UNKNOWN
            return TriState.FALSE if ctx_val is None else TriState.TRUE

        # Missing or explicit-null context values evaluate to UNKNOWN for all
        # ordinary comparison operators (never coerced to False, 0, or safe).
        if not is_supplied or ctx_val is None:
            return TriState.UNKNOWN

        if op == ConditionOperator.IS_TRUE:
            return TriState.TRUE if (isinstance(ctx_val, bool) and ctx_val is True) else TriState.FALSE

        if op == ConditionOperator.IS_FALSE:
            return TriState.TRUE if (isinstance(ctx_val, bool) and ctx_val is False) else TriState.FALSE

        if op == ConditionOperator.EQ:
            return TriState.TRUE if _strict_eq(ctx_val, target) else TriState.FALSE

        if op == ConditionOperator.NEQ:
            if isinstance(ctx_val, bool) != isinstance(target, bool):
                return TriState.FALSE
            return TriState.FALSE if _strict_eq(ctx_val, target) else TriState.TRUE

        if op == ConditionOperator.IN:
            if isinstance(ctx_val, bool):
                return TriState.FALSE
            assert isinstance(target, list)
            return TriState.TRUE if any(_strict_eq(ctx_val, item) for item in target) else TriState.FALSE

        if op == ConditionOperator.NOT_IN:
            if isinstance(ctx_val, bool):
                return TriState.FALSE
            assert isinstance(target, list)
            return TriState.TRUE if all(not _strict_eq(ctx_val, item) for item in target) else TriState.FALSE

        if op == ConditionOperator.CONTAINS_TOKEN:
            if not isinstance(ctx_val, str) or not isinstance(target, str):
                return TriState.FALSE
            return TriState.TRUE if _contains_token_unicode_safe(ctx_val, target) else TriState.FALSE

        if op in {
            ConditionOperator.GT,
            ConditionOperator.GTE,
            ConditionOperator.LT,
            ConditionOperator.LTE,
        }:
            if not _is_finite_number(ctx_val) or not _is_finite_number(target):
                return TriState.FALSE
            if op == ConditionOperator.GT:
                return TriState.TRUE if ctx_val > target else TriState.FALSE
            if op == ConditionOperator.GTE:
                return TriState.TRUE if ctx_val >= target else TriState.FALSE
            if op == ConditionOperator.LT:
                return TriState.TRUE if ctx_val < target else TriState.FALSE
            return TriState.TRUE if ctx_val <= target else TriState.FALSE

        if op == ConditionOperator.BETWEEN:
            if not _is_finite_number(ctx_val):
                return TriState.FALSE
            assert isinstance(target, list) and len(target) == 2
            return TriState.TRUE if target[0] <= ctx_val <= target[1] else TriState.FALSE

        raise _InvalidRuleConfigurationError(f"Unsupported operator: {op!r}")

    def evaluate(self, context: G5EvaluationContext | dict[str, Any]) -> G5EvaluationResult:
        """Evaluate all active governed G5 safety rules against a structured context."""
        try:
            validated_ctx = (
                context
                if isinstance(context, G5EvaluationContext)
                else G5EvaluationContext.model_validate(context)
            )
        except ValidationError:
            return G5EvaluationResult(
                status=G5EvaluationStatus.INVALID_CONTEXT,
                completed=False,
                matched=False,
                aggregate_action=None,
                reason="Invalid G5 evaluation context.",
                error_code="G5_INVALID_CONTEXT",
            )

        try:
            active_bundle = self._load_validated_active_rules()
        except _InvalidRuleConfigurationError as exc:
            logger.warning("G5 invalid rule or evidence configuration: %s", type(exc).__name__)
            return G5EvaluationResult(
                status=G5EvaluationStatus.INVALID_CONFIGURATION,
                completed=False,
                matched=False,
                aggregate_action=None,
                reason="Active safety-rule configuration or evidence validation failed.",
                error_code="G5_INVALID_CONFIGURATION",
            )
        except Exception as exc:
            logger.error("G5 rule loading failed: %s", type(exc).__name__)
            return G5EvaluationResult(
                status=G5EvaluationStatus.EVALUATION_ERROR,
                completed=False,
                matched=False,
                aggregate_action=None,
                reason="Safety-rule evaluation could not be completed due to a system error.",
                error_code="G5_RULE_LOAD_ERROR",
            )

        if not active_bundle:
            return G5EvaluationResult(
                status=G5EvaluationStatus.NOT_CONFIGURED,
                completed=False,
                matched=False,
                aggregate_action=None,
                evaluated_rule_count=0,
                reason="No active, approved G5 safety rules are configured.",
                error_code="G5_NOT_CONFIGURED",
            )

        matched_rules: list[G5MatchedRule] = []
        try:
            for rule, evidence_metadata in active_bundle:
                validate_condition_depth(rule.condition)
                if self._eval_node(rule.condition, validated_ctx) is TriState.TRUE:
                    matched_rules.append(
                        G5MatchedRule(
                            rule_pk=rule.id,
                            rule_id=rule.rule_id,
                            rule_version=rule.rule_version,
                            category=rule.category,
                            action=rule.action,
                            priority=rule.priority,
                            message=rule.message,
                            corpus_version=rule.corpus_version,
                            edition_tag=rule.edition_tag,
                            evidence_ids=rule.evidence_ids,
                            evidence_metadata=evidence_metadata,
                            provenance=rule.provenance,
                        )
                    )
        except _InvalidRuleConfigurationError:
            return G5EvaluationResult(
                status=G5EvaluationStatus.INVALID_CONFIGURATION,
                completed=False,
                matched=False,
                aggregate_action=None,
                reason="Safety-rule AST validation failed during evaluation.",
                error_code="G5_INVALID_AST",
            )
        except Exception as exc:
            logger.error("G5 evaluation failed unexpectedly: %s", type(exc).__name__)
            return G5EvaluationResult(
                status=G5EvaluationStatus.EVALUATION_ERROR,
                completed=False,
                matched=False,
                aggregate_action=None,
                reason="Safety-rule evaluation failed unexpectedly.",
                error_code="G5_EVALUATION_ERROR",
            )

        if matched_rules:
            aggregate_action = max(
                (m.action for m in matched_rules),
                key=lambda act: _ACTION_PRECEDENCE[act],
            )
            return G5EvaluationResult(
                status=G5EvaluationStatus.MATCHED,
                completed=True,
                matched=True,
                aggregate_action=aggregate_action,
                matched_rules=matched_rules,
                evaluated_rule_count=len(active_bundle),
                reason=f"{len(matched_rules)} governed safety rule(s) matched.",
            )

        return G5EvaluationResult(
            status=G5EvaluationStatus.NO_MATCH,
            completed=True,
            matched=False,
            aggregate_action=None,
            matched_rules=[],
            evaluated_rule_count=len(active_bundle),
            reason=(
                "No configured G5 safety rules matched. Negative evaluation does not "
                "constitute proof of clinical safety."
            ),
        )
