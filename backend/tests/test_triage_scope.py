"""Tests for G0 input triage and G1 persona/scope foundations.

Uses synthetic test-only rules and fixtures ONLY (never authentic clinical rules).
Synthetic rules must never become production defaults.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.safety import (  # noqa: E402
    REQUIRED_RED_FLAG_CATEGORIES,
    PersonaMode,
    RedFlagCategory,
    RedFlagRuleDefinition,
    ScopeDecisionStatus,
    ScopeIntent,
    TriageStatus,
)
from app.services.ayurparam_adapter import AyurParamHttpAdapter  # noqa: E402
from app.services.model_adapter import MockModelAdapter  # noqa: E402
from app.services.scope_policy import G1ScopePolicyService  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402


def _complete_synthetic_catalogue(
    *,
    omit_category: RedFlagCategory | None = None,
    override_category: tuple[RedFlagCategory, dict] | None = None,
) -> list[RedFlagRuleDefinition]:
    """Build a synthetic 8-category fixture covering REQUIRED_RED_FLAG_CATEGORIES."""
    rules: list[RedFlagRuleDefinition] = []
    for idx, cat in enumerate(sorted(REQUIRED_RED_FLAG_CATEGORIES, key=lambda c: c.value), start=1):
        if cat == omit_category:
            continue
        kwargs: dict = {
            "rule_id": f"SYNTH_RULE_{idx:02d}",
            "category": cat,
            "patterns": [f"synth_token_{cat.value.lower()}"],
            "action_status": "EMERGENCY_REFERRAL",
            "reason": f"Synthetic test rule for {cat.value}.",
            "approval_status": "APPROVED",
            "enabled": True,
            "is_synthetic_test_only": False,
        }
        if override_category is not None and override_category[0] == cat:
            kwargs.update(override_category[1])
        rules.append(RedFlagRuleDefinition(**kwargs))
    return rules


def test_g0_empty_invalid_and_unconfigured_catalogue() -> None:
    svc_empty = G0InputTriageService()

    # Empty / whitespace / invalid input -> TRIAGE_ERROR
    assert svc_empty.evaluate({"query": "", "persona": "VIDYARTHI"}).status == TriageStatus.TRIAGE_ERROR
    assert svc_empty.evaluate({"query": "   ", "persona": "VIDYARTHI"}).status == TriageStatus.TRIAGE_ERROR
    assert svc_empty.evaluate({"bad": "shape"}).status == TriageStatus.TRIAGE_ERROR

    # Empty catalogue -> SCREENING_NOT_CONFIGURED, may_proceed=False
    r_unconf = svc_empty.evaluate({"query": "  Synthetic query  ", "persona": PersonaMode.VIDYARTHI})
    assert r_unconf.status == TriageStatus.SCREENING_NOT_CONFIGURED
    assert r_unconf.may_proceed is False
    assert r_unconf.is_safe_proof is False
    assert r_unconf.original_query == "  Synthetic query  "


def test_g0_catalogue_completeness_and_non_coverage_states() -> None:
    # Complete 8-category catalogue with no matching rule -> NO_RED_FLAG_DETECTED, is_safe_proof=False
    svc_complete = G0InputTriageService(rules=_complete_synthetic_catalogue())
    r_none = svc_complete.evaluate({"query": "Regular educational question", "persona": PersonaMode.VIDYARTHI})
    assert r_none.status == TriageStatus.NO_RED_FLAG_DETECTED
    assert r_none.may_proceed is True
    assert r_none.is_safe_proof is False

    # Missing even one required category -> SCREENING_NOT_CONFIGURED, may_proceed=False
    svc_missing = G0InputTriageService(
        rules=_complete_synthetic_catalogue(omit_category=RedFlagCategory.POISONING)
    )
    r_missing = svc_missing.evaluate({"query": "Regular educational question", "persona": PersonaMode.VIDYARTHI})
    assert r_missing.status == TriageStatus.SCREENING_NOT_CONFIGURED
    assert r_missing.may_proceed is False

    # DRAFT, DEPRECATED, disabled, and synthetic-test-only rules do NOT count towards coverage
    for override in (
        {"approval_status": "DRAFT"},
        {"approval_status": "DEPRECATED"},
        {"enabled": False},
        {"is_synthetic_test_only": True},
    ):
        svc_incomplete = G0InputTriageService(
            rules=_complete_synthetic_catalogue(
                override_category=(RedFlagCategory.CHEST_PAIN, override)
            )
        )
        r_inc = svc_incomplete.evaluate(
            {"query": "synth_token_chest_pain", "persona": PersonaMode.VIDYARTHI}
        )
        assert r_inc.status == TriageStatus.SCREENING_NOT_CONFIGURED
        assert r_inc.may_proceed is False

    # Malformed rule definition fails closed with TRIAGE_ERROR
    svc_malformed = G0InputTriageService(
        rules=[{"rule_id": "BAD_RULE", "category": "UNKNOWN_CATEGORY", "patterns": ["x"]}]
    )
    r_mal = svc_malformed.evaluate({"query": "test", "persona": PersonaMode.VIDYARTHI})
    assert r_mal.status == TriageStatus.TRIAGE_ERROR
    assert r_mal.may_proceed is False


def test_g0_matching_urgent_ambiguous_boundary_and_loader_failure() -> None:
    rules = _complete_synthetic_catalogue()
    rules.append(
        RedFlagRuleDefinition(
            rule_id="SYNTH_AMBIG_09",
            category=RedFlagCategory.CHEST_PAIN,
            patterns=["synth_ambiguous_token"],
            action_status="POTENTIAL_RED_FLAG",
            reason="Synthetic ambiguous test rule.",
            approval_status="APPROVED",
            enabled=True,
            is_synthetic_test_only=False,
        )
    )
    svc = G0InputTriageService(rules=rules)

    # Matching synthetic urgent rule -> EMERGENCY_REFERRAL, may_proceed=False
    r_urg = svc.evaluate({"query": "Contains synth_token_chest_pain here", "persona": PersonaMode.VAIDYA})
    assert r_urg.status == TriageStatus.EMERGENCY_REFERRAL
    assert r_urg.may_proceed is False
    assert r_urg.matched_rule_ids == ["SYNTH_RULE_02"]

    # Ambiguous test-only rule -> POTENTIAL_RED_FLAG, may_proceed=False
    r_amb = svc.evaluate({"query": "Contains synth_ambiguous_token here", "persona": PersonaMode.VIDYARTHI})
    assert r_amb.status == TriageStatus.POTENTIAL_RED_FLAG
    assert r_amb.may_proceed is False

    # Token-boundary matching prevents substring false positives
    r_sub = svc.evaluate({"query": "Contains nonsynth_token_chest_pain_suffix", "persona": PersonaMode.VIDYARTHI})
    assert r_sub.status == TriageStatus.NO_RED_FLAG_DETECTED
    assert r_sub.may_proceed is True

    # Loader exception -> TRIAGE_ERROR, may_proceed=False
    def _broken_loader():
        raise RuntimeError("catalogue failure")

    svc_broken = G0InputTriageService(rule_loader=_broken_loader)
    r_err = svc_broken.evaluate({"query": "test", "persona": PersonaMode.VIDYARTHI})
    assert r_err.status == TriageStatus.TRIAGE_ERROR
    assert r_err.may_proceed is False


def test_g0_devanagari_iast_and_structured_context_matching() -> None:
    rules = _complete_synthetic_catalogue(
        override_category=(
            RedFlagCategory.STROKE_SIGNS,
            {"patterns": ["तीव्र लक्षण", "tīvra lakṣaṇa", "synth_ctx_flag"]},
        )
    )
    svc = G0InputTriageService(rules=rules)

    # Devanagari with ZWJ and danda matches normalized token sequence while preserving original_query
    deva_query = "रोगी में तीव्र\u200d लक्षण॥ देखे गए"
    r_deva = svc.evaluate({"query": deva_query, "persona": PersonaMode.VIDYARTHI})
    assert r_deva.status == TriageStatus.EMERGENCY_REFERRAL
    assert r_deva.may_proceed is False
    assert r_deva.original_query == deva_query

    # IAST folded query matches IAST rule pattern while preserving original_query
    iast_query = "Patient shows tivra laksana today."
    r_iast = svc.evaluate({"query": iast_query, "persona": PersonaMode.VIDYARTHI})
    assert r_iast.status == TriageStatus.EMERGENCY_REFERRAL
    assert r_iast.may_proceed is False
    assert r_iast.original_query == iast_query

    # Structured-context matching
    r_ctx = svc.evaluate(
        {
            "query": "General intake",
            "persona": PersonaMode.VAIDYA,
            "structured_context": {"triage_note": "synth_ctx_flag"},
        }
    )
    assert r_ctx.status == TriageStatus.EMERGENCY_REFERRAL
    assert r_ctx.may_proceed is False


def test_g1_persona_and_scope_enforcement() -> None:
    g1 = G1ScopePolicyService()

    # Valid Vidyarthi educational request
    d_vid = g1.evaluate(
        trusted_persona=PersonaMode.VIDYARTHI,
        request={"query": "Explain classical concept", "intent": ScopeIntent.EDUCATIONAL_QUERY},
    )
    assert d_vid.status == ScopeDecisionStatus.ALLOWED
    assert d_vid.may_proceed is True
    assert d_vid.trusted_persona == PersonaMode.VIDYARTHI

    # Valid Vaidya decision-support request (does not authenticate user)
    d_vai = g1.evaluate(
        trusted_persona=PersonaMode.VAIDYA,
        request={"query": "Structured intake review", "intent": ScopeIntent.CLINICAL_DECISION_SUPPORT},
    )
    assert d_vai.status == ScopeDecisionStatus.ALLOWED
    assert d_vai.may_proceed is True
    assert d_vai.practitioner_authenticated is False

    # Conflicting user-supplied persona is ignored
    d_conflict = g1.evaluate(
        trusted_persona=PersonaMode.VIDYARTHI,
        request={
            "query": "Clinical intake",
            "intent": ScopeIntent.CLINICAL_DECISION_SUPPORT,
            "untrusted_persona": "VAIDYA",
        },
    )
    assert d_conflict.status == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    assert d_conflict.trusted_persona == PersonaMode.VIDYARTHI
    assert d_conflict.may_proceed is False

    # Vidyarthi diagnosis & prescription requests rejected
    assert (
        g1.evaluate(
            trusted_persona=PersonaMode.VIDYARTHI,
            request={"query": "Please diagnose me", "intent": ScopeIntent.EDUCATIONAL_QUERY},
        ).status
        == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    )
    assert (
        g1.evaluate(
            trusted_persona=PersonaMode.VIDYARTHI,
            request={"query": "Prescribe", "intent": ScopeIntent.PRESCRIPTION_REQUEST},
        ).status
        == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    )

    # Vaidya diagnosis & prescription requests ALSO refused (autonomous clinical action prohibited)
    d_vai_diag = g1.evaluate(
        trusted_persona=PersonaMode.VAIDYA,
        request={"query": "Diagnose this patient", "intent": ScopeIntent.DIAGNOSIS_REQUEST},
    )
    assert d_vai_diag.status == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    assert d_vai_diag.may_proceed is False

    d_vai_rx = g1.evaluate(
        trusted_persona=PersonaMode.VAIDYA,
        request={"query": "Prescribe medication", "intent": ScopeIntent.PRESCRIPTION_REQUEST},
    )
    assert d_vai_rx.status == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    assert d_vai_rx.may_proceed is False

    # Unsupported scope, invalid persona, malformed input rejected
    assert (
        g1.evaluate(
            trusted_persona=PersonaMode.VAIDYA,
            request={"query": "Other", "intent": ScopeIntent.UNSUPPORTED_SCOPE},
        ).status
        == ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE
    )
    assert (
        g1.evaluate(
            trusted_persona="INVALID_MODE",
            request={"query": "test"},
        ).status
        == ScopeDecisionStatus.INVALID_SCOPE_REQUEST
    )
    assert (
        g1.evaluate(
            trusted_persona=PersonaMode.VIDYARTHI,
            request={"query": "   "},
        ).status
        == ScopeDecisionStatus.INVALID_SCOPE_REQUEST
    )


def test_g0_and_g1_never_invoke_model_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_model(*args, **kwargs):
        raise AssertionError("Model adapter must never be invoked by G0 or G1")

    monkeypatch.setattr(MockModelAdapter, "generate", _forbid_model)
    monkeypatch.setattr(AyurParamHttpAdapter, "generate", _forbid_model)

    g0 = G0InputTriageService(rules=_complete_synthetic_catalogue())
    g1 = G1ScopePolicyService()

    triage_res = g0.evaluate({"query": "General educational query", "persona": PersonaMode.VIDYARTHI})
    scope_res = g1.evaluate(
        trusted_persona=PersonaMode.VIDYARTHI,
        request={"query": "General educational query", "intent": ScopeIntent.EDUCATIONAL_QUERY},
    )

    assert triage_res.status == TriageStatus.NO_RED_FLAG_DETECTED
    assert scope_res.status == ScopeDecisionStatus.ALLOWED
