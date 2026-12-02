"""G0 deterministic input triage service.

CRITICAL CLINICAL RESTRICTION:
- No production red-flag lexicon, clinical thresholds, or emergency referral
  instructions are defined here. Clinical lead approval is required first.
- When no approved, enabled rule catalogue is configured, G0 returns
  SCREENING_NOT_CONFIGURED and sets may_proceed=False.
- G0 never calls AyurParam or any LLM, and never logs raw clinical queries.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence

from pydantic import ValidationError

from app.schemas.safety import (
    REQUIRED_RED_FLAG_CATEGORIES,
    PersonaMode,
    RedFlagCategory,
    RedFlagRuleDefinition,
    TriageDecision,
    TriageRequest,
    TriageStatus,
)
from app.services.text_normalization import fold_iast_to_latin, normalize_devanagari

logger = logging.getLogger("ayurpramana.g0")


def _contains_token_sequence(normalized_haystack: str, normalized_pattern: str) -> bool:
    """Match a normalized pattern on whitespace token boundaries.

    Avoids regex ``\\b`` because Devanagari combining marks (matras, virama,
    anusvara) are non-word characters under Python ``re`` and would split inside
    syllables. Assumes words are whitespace-delimited after normalization
    (does not split unsegmented Sanskrit compounds/sandhi).
    """
    if not normalized_haystack or not normalized_pattern:
        return False
    pattern = rf"(?:^|\s){re.escape(normalized_pattern)}(?=\s|$)"
    return re.search(pattern, normalized_haystack) is not None


class G0InputTriageService:
    """Deterministic G0 triage gate with injectable, approval-gated rules."""

    def __init__(
        self,
        *,
        rules: Sequence[RedFlagRuleDefinition | dict] | None = None,
        rule_loader: Callable[[], Sequence[RedFlagRuleDefinition | dict]] | None = None,
    ) -> None:
        self._static_rules = list(rules) if rules is not None else []
        self._rule_loader = rule_loader

    def _load_validated_rules(self) -> list[RedFlagRuleDefinition]:
        raw_rules = (
            list(self._rule_loader())
            if self._rule_loader is not None
            else list(self._static_rules)
        )
        validated: list[RedFlagRuleDefinition] = []
        for item in raw_rules:
            if isinstance(item, RedFlagRuleDefinition):
                validated.append(
                    RedFlagRuleDefinition.model_validate(item.model_dump())
                )
            else:
                validated.append(RedFlagRuleDefinition.model_validate(item))
        return validated

    @staticmethod
    def _filter_production_active_rules(
        rules: Sequence[RedFlagRuleDefinition],
    ) -> list[RedFlagRuleDefinition]:
        return [
            r
            for r in rules
            if (
                r.category in REQUIRED_RED_FLAG_CATEGORIES
                and r.approval_status == "APPROVED"
                and r.enabled
                and not r.is_synthetic_test_only
            )
        ]

    @staticmethod
    def _missing_categories(
        active_rules: Sequence[RedFlagRuleDefinition],
    ) -> list[RedFlagCategory]:
        covered = {r.category for r in active_rules}
        return sorted(
            (cat for cat in REQUIRED_RED_FLAG_CATEGORIES if cat not in covered),
            key=lambda c: c.value,
        )

    def evaluate(self, request: TriageRequest | dict) -> TriageDecision:
        """Evaluate query and structured context against approved triage rules."""
        try:
            validated = (
                request
                if isinstance(request, TriageRequest)
                else TriageRequest.model_validate(request)
            )
        except ValidationError as exc:
            raw_q = request.get("query", "") if isinstance(request, dict) else ""
            raw_p = request.get("persona") if isinstance(request, dict) else None
            persona = raw_p if isinstance(raw_p, PersonaMode) else PersonaMode.VIDYARTHI
            return TriageDecision(
                status=TriageStatus.TRIAGE_ERROR,
                original_query=str(raw_q),
                persona=persona,
                reason=f"Invalid triage input: {exc.errors()[0].get('msg', 'validation failed')}",
                may_proceed=False,
            )

        try:
            all_rules = self._load_validated_rules()
            active_rules = self._filter_production_active_rules(all_rules)
            missing_categories = self._missing_categories(active_rules)
        except Exception as exc:
            logger.error("G0 rule catalogue load failed: %s", type(exc).__name__)
            return TriageDecision(
                status=TriageStatus.TRIAGE_ERROR,
                original_query=validated.query,
                persona=validated.persona,
                reason="Triage rule catalogue could not be loaded or validated.",
                may_proceed=False,
            )

        if not active_rules or missing_categories:
            return TriageDecision(
                status=TriageStatus.SCREENING_NOT_CONFIGURED,
                original_query=validated.query,
                persona=validated.persona,
                reason=(
                    "Red-flag screening catalogue is incomplete or not configured with "
                    "clinically approved rules across all required categories; "
                    "ordinary generation must not proceed."
                ),
                may_proceed=False,
            )

        # Normalize search copy without altering original_query.
        norm_deva = normalize_devanagari(validated.query)
        norm_latin = fold_iast_to_latin(validated.query)
        context_deva = " ".join(
            f"{normalize_devanagari(k)} {normalize_devanagari(str(v))}"
            for k, v in validated.structured_context.items()
            if v is not None
        ).strip()
        context_latin = " ".join(
            f"{fold_iast_to_latin(k)} {fold_iast_to_latin(str(v))}"
            for k, v in validated.structured_context.items()
            if v is not None
        ).strip()
        search_deva = f"{norm_deva} {context_deva}".strip()
        search_latin = f"{norm_latin} {context_latin}".strip()

        emergency_hits: list[str] = []
        potential_hits: list[str] = []

        for rule in active_rules:
            matched = False
            for pat in rule.patterns:
                pat_deva = normalize_devanagari(pat)
                pat_latin = fold_iast_to_latin(pat)
                if _contains_token_sequence(search_deva, pat_deva) or _contains_token_sequence(
                    search_latin, pat_latin
                ):
                    matched = True
                    break
            if matched:
                if rule.action_status == "EMERGENCY_REFERRAL":
                    emergency_hits.append(rule.rule_id)
                else:
                    potential_hits.append(rule.rule_id)

        if emergency_hits:
            return TriageDecision(
                status=TriageStatus.EMERGENCY_REFERRAL,
                original_query=validated.query,
                persona=validated.persona,
                matched_rule_ids=emergency_hits + potential_hits,
                reason="Configured triage rule matched an urgent red-flag indicator; ordinary generation stopped.",
                may_proceed=False,
            )

        if potential_hits:
            return TriageDecision(
                status=TriageStatus.POTENTIAL_RED_FLAG,
                original_query=validated.query,
                persona=validated.persona,
                matched_rule_ids=potential_hits,
                reason="Configured triage rule flagged potential urgency/ambiguity; ordinary generation stopped.",
                may_proceed=False,
            )

        return TriageDecision(
            status=TriageStatus.NO_RED_FLAG_DETECTED,
            original_query=validated.query,
            persona=validated.persona,
            matched_rule_ids=[],
            reason=(
                "No configured red-flag rules matched. Negative screening does not "
                "constitute proof of clinical safety."
            ),
            may_proceed=True,
        )
