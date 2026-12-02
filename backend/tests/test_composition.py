"""Tests for G6 verified output composition service.

Uses synthetic fixtures and existing G0-G5 contracts ONLY.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.composition import G6CompositionStatus  # noqa: E402
from app.schemas.evidence import EvidenceTier, LicenceInfo, LicenceStatus, VerificationStatus  # noqa: E402
from app.schemas.generation import (  # noqa: E402
    ClaimType,
    G3GenerationResponse,
    GeneratedClaim,
    GenerationStatus,
)
from app.schemas.retrieval import (  # noqa: E402
    RetrievalSearchResponse,
    RetrievalStatus,
    RetrievedEvidenceCandidate,
)
from app.schemas.safety import (  # noqa: E402
    PersonaMode,
    ScopeDecision,
    ScopeDecisionStatus,
    ScopeIntent,
    TriageDecision,
    TriageStatus,
)
from app.schemas.safety_rules import (  # noqa: E402
    G5EvaluationResult,
    G5EvaluationStatus,
    G5EvidenceSummary,
    G5MatchedRule,
    SafetyRuleAction,
    SafetyRuleCategory,
    SafetyRuleProvenance,
)
from app.schemas.verification import (  # noqa: E402
    ClaimVerificationResult,
    ClaimVerificationStatus,
    G4VerificationResponse,
    G4VerificationStatus,
    NumericCheckStatus,
    QuotationCheckStatus,
    VerifiedCitation,
)
from app.services.ayurparam_adapter import AyurParamHttpAdapter  # noqa: E402
from app.services.composition import G6OutputCompositionService  # noqa: E402
from app.services.model_adapter import MockModelAdapter  # noqa: E402


def _g0_ok(persona: PersonaMode = PersonaMode.VIDYARTHI) -> TriageDecision:
    return TriageDecision(
        status=TriageStatus.NO_RED_FLAG_DETECTED,
        original_query="Synthetic query",
        persona=persona,
        reason="No configured red-flag rules matched.",
        may_proceed=True,
    )


def _g1_ok(persona: PersonaMode = PersonaMode.VIDYARTHI) -> ScopeDecision:
    return ScopeDecision(
        status=ScopeDecisionStatus.ALLOWED,
        trusted_persona=persona,
        intent=ScopeIntent.EDUCATIONAL_QUERY,
        original_query="Synthetic query",
        may_proceed=True,
        reason="Allowed.",
    )


def _g2_ok() -> RetrievalSearchResponse:
    return RetrievalSearchResponse(
        status=RetrievalStatus.RETRIEVED,
        query="Synthetic query",
        normalized_query='"synthetic" "query"',
        candidate_count=1,
        candidates=[
            RetrievedEvidenceCandidate(
                evidence_id="SRC__ED__SCH__LOC1__v1",
                canonical_passage_ref="REF:1",
                source_id="SRC",
                source_title="Synthetic Source",
                edition_tag="ED",
                numbering_scheme="SCH",
                source_locator="LOC1",
                corpus_version="v1",
                language="en",
                original_text="Verbatim synthetic source text.",
                evidence_tier=EvidenceTier.T1,
                verification_status=VerificationStatus.APPROVED,
                licence=LicenceInfo(status=LicenceStatus.UNKNOWN),
            )
        ],
        message="Retrieved 1 candidate.",
    )


def _g3_ok(answer: str = "UNRESTRICTED G3 ANSWER") -> G3GenerationResponse:
    return G3GenerationResponse(
        generation_status=GenerationStatus.GENERATED,
        answer=answer,
        claims=[
            GeneratedClaim(
                claim_id="C1",
                claim_text='"Verbatim synthetic source text."',
                claim_type=ClaimType.SOURCE_GROUNDED,
                supporting_evidence_ids=["SRC__ED__SCH__LOC1__v1"],
                resolved_evidence_tiers={"SRC__ED__SCH__LOC1__v1": EvidenceTier.T1},
            )
        ],
        model_id="mock-model",
        prompt_version="g3_closed_set_v1",
        g2_status=RetrievalStatus.RETRIEVED,
    )


def _cit() -> VerifiedCitation:
    return VerifiedCitation(
        evidence_id="SRC__ED__SCH__LOC1__v1",
        canonical_passage_ref="REF:1",
        source_id="SRC",
        source_title="Synthetic Source",
        edition_tag="ED",
        numbering_scheme="SCH",
        source_locator="LOC1",
        corpus_version="v1",
        original_text="Verbatim synthetic source text.",
        evidence_tier=EvidenceTier.T1,
        verification_status=VerificationStatus.APPROVED,
        licence=LicenceInfo(status=LicenceStatus.UNKNOWN),
    )


def _claim_res(
    claim_id: str,
    text: str,
    status: ClaimVerificationStatus,
    claim_type: ClaimType = ClaimType.SOURCE_GROUNDED,
) -> ClaimVerificationResult:
    return ClaimVerificationResult(
        claim_id=claim_id,
        claim_text=text,
        claim_type=claim_type,
        verification_status=status,
        quotation_status=QuotationCheckStatus.EXACT_MATCH if status == ClaimVerificationStatus.SUPPORTED else QuotationCheckStatus.NO_QUOTATION,
        numeric_status=NumericCheckStatus.NO_NUMBERS,
        verified_citations=[_cit()] if status in {ClaimVerificationStatus.SUPPORTED, ClaimVerificationStatus.UNVERIFIED} else [],
        rejected_evidence_ids=["BAD_ID"] if status == ClaimVerificationStatus.INVALID_CITATION else [],
        reasons=[] if status == ClaimVerificationStatus.SUPPORTED else ["Synthetic verification note."],
    )


def _g5_no_match() -> G5EvaluationResult:
    return G5EvaluationResult(
        status=G5EvaluationStatus.NO_MATCH,
        completed=True,
        matched=False,
        aggregate_action=None,
        evaluated_rule_count=1,
        reason="No configured G5 safety rules matched.",
    )


def _g5_rule(rule_id: str, action: SafetyRuleAction, priority: int = 10) -> G5MatchedRule:
    return G5MatchedRule(
        rule_pk=priority,
        rule_id=rule_id,
        rule_version=1,
        category=SafetyRuleCategory.GARBHINI,
        action=action,
        priority=priority,
        message=f"Trusted DB {action.value} message.",
        corpus_version="v1",
        edition_tag="ED",
        evidence_ids=["SRC__ED__SCH__LOC1__v1"],
        evidence_metadata=[
            G5EvidenceSummary(
                evidence_id="SRC__ED__SCH__LOC1__v1",
                canonical_passage_ref="REF:1",
                source_title="Synthetic Source",
                edition_tag="ED",
                corpus_version="v1",
                evidence_tier="T1",
            )
        ],
        provenance=SafetyRuleProvenance(
            source_rationale="Synthetic rationale.",
            created_by="author_1",
            reviewer_id="reviewer_1",
            reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
        ),
    )


def test_g6_all_supported_and_deterministic() -> None:
    svc = G6OutputCompositionService()
    g4 = G4VerificationResponse(
        status=G4VerificationStatus.VERIFIED,
        g3_status=GenerationStatus.GENERATED,
        claim_results=[_claim_res("C1", '"Verbatim synthetic source text."', ClaimVerificationStatus.SUPPORTED)],
        supported_claim_count=1,
    )
    res1 = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4,
        g5_result=_g5_no_match(),
    )
    res2 = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4,
        g5_result=_g5_no_match(),
    )
    assert res1 == res2
    assert res1.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert res1.answer_text == '"Verbatim synthetic source text."'
    assert len(res1.verified_claims) == 1
    assert len(res1.citations) == 1
    assert res1.is_safe_proof is False


def test_g6_mixed_and_zero_supported_and_rejected_claims() -> None:
    svc = G6OutputCompositionService()

    # Mixed: SUPPORTED + UNVERIFIED + EXPLANATORY_INFERENCE + UNSUPPORTED + CONTRADICTED + INVALID_CITATION
    g4_mixed = G4VerificationResponse(
        status=G4VerificationStatus.PARTIALLY_VERIFIED,
        g3_status=GenerationStatus.GENERATED,
        claim_results=[
            _claim_res("C1", "Supported text only.", ClaimVerificationStatus.SUPPORTED),
            _claim_res("C2", "Unverified paraphrase.", ClaimVerificationStatus.UNVERIFIED),
            _claim_res("C3", "Explanatory yukti.", ClaimVerificationStatus.UNVERIFIED, ClaimType.EXPLANATORY_INFERENCE),
            _claim_res("C4", "Unsupported claim.", ClaimVerificationStatus.UNSUPPORTED),
            _claim_res("C5", "Contradicted claim.", ClaimVerificationStatus.CONTRADICTED),
            _claim_res("C6", "Invalid citation claim.", ClaimVerificationStatus.INVALID_CITATION),
        ],
        supported_claim_count=1,
        rejected_claim_count=3,
        unverified_claim_count=2,
    )
    res_mixed = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(answer="SECRET_UNRESTRICTED_G3_TEXT"),
        g4_response=g4_mixed,
        g5_result=_g5_no_match(),
    )
    assert res_mixed.status == G6CompositionStatus.COMPOSED_PARTIAL
    assert res_mixed.answer_text == "Supported text only."
    assert "SECRET_UNRESTRICTED_G3_TEXT" not in res_mixed.answer_text
    assert len(res_mixed.verified_claims) == 1
    assert len(res_mixed.unverified_claims) == 1
    assert len(res_mixed.explanatory_inferences) == 1
    assert len(res_mixed.rejected_claims) == 3

    # Zero supported (only explanatory inference / unverified / rejected) -> ABSTAINED, answer_text=None
    g4_zero = G4VerificationResponse(
        status=G4VerificationStatus.UNVERIFIED,
        g3_status=GenerationStatus.GENERATED,
        claim_results=[
            _claim_res("C1", "Explanatory only.", ClaimVerificationStatus.UNVERIFIED, ClaimType.EXPLANATORY_INFERENCE),
            _claim_res("C2", "Unsupported.", ClaimVerificationStatus.UNSUPPORTED),
        ],
        supported_claim_count=0,
        rejected_claim_count=1,
        unverified_claim_count=1,
    )
    res_zero = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(answer="LEAKED_G3_ANSWER"),
        g4_response=g4_zero,
        g5_result=_g5_no_match(),
    )
    assert res_zero.status == G6CompositionStatus.ABSTAINED
    assert res_zero.answer_text is None
    assert len(res_zero.explanatory_inferences) == 1
    assert len(res_zero.rejected_claims) == 1


def test_g6_early_terminations_g0_through_g4() -> None:
    svc = G6OutputCompositionService()

    # G0 emergency referral & incomplete config
    r_g0_emg = svc.compose(
        g0_decision=TriageDecision(
            status=TriageStatus.EMERGENCY_REFERRAL,
            original_query="q",
            persona=PersonaMode.VIDYARTHI,
            matched_rule_ids=["R1"],
            reason="Urgent flag.",
            may_proceed=False,
        )
    )
    assert r_g0_emg.status == G6CompositionStatus.EMERGENCY_REFERRAL
    assert r_g0_emg.answer_text is None

    r_g0_nc = svc.compose(
        g0_decision=TriageDecision(
            status=TriageStatus.SCREENING_NOT_CONFIGURED,
            original_query="q",
            persona=PersonaMode.VIDYARTHI,
            reason="Not configured.",
            may_proceed=False,
        )
    )
    assert r_g0_nc.status == G6CompositionStatus.NOT_CONFIGURED
    assert r_g0_nc.answer_text is None

    # G1 scope refusal
    r_g1 = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=ScopeDecision(
            status=ScopeDecisionStatus.REFUSED_OUT_OF_SCOPE,
            trusted_persona=PersonaMode.VIDYARTHI,
            intent=ScopeIntent.DIAGNOSIS_REQUEST,
            original_query="q",
            may_proceed=False,
            reason="Out of scope.",
        ),
    )
    assert r_g1.status == G6CompositionStatus.REFUSED_OUT_OF_SCOPE
    assert r_g1.answer_text is None

    # G2 insufficient evidence
    r_g2 = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=RetrievalSearchResponse(
            status=RetrievalStatus.INSUFFICIENT_EVIDENCE,
            query="q",
            normalized_query="q",
            candidate_count=0,
            candidates=[],
            message="No evidence.",
        ),
    )
    assert r_g2.status == G6CompositionStatus.ABSTAINED
    assert r_g2.answer_text is None

    # G3 abstained & model error
    r_g3_abs = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=G3GenerationResponse(
            generation_status=GenerationStatus.ABSTAINED,
            abstention_reason="Insufficient.",
            model_id="mock",
            prompt_version="v1",
            g2_status=RetrievalStatus.RETRIEVED,
        ),
    )
    assert r_g3_abs.status == G6CompositionStatus.ABSTAINED
    assert r_g3_abs.answer_text is None

    r_g3_err = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=G3GenerationResponse(
            generation_status=GenerationStatus.MODEL_ERROR,
            error_detail="Provider error.",
            model_id="mock",
            prompt_version="v1",
            g2_status=RetrievalStatus.RETRIEVED,
        ),
    )
    assert r_g3_err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_g3_err.answer_text is None

    # G4 verification error
    r_g4_err = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=G4VerificationResponse(
            status=G4VerificationStatus.VERIFICATION_ERROR,
            g3_status=GenerationStatus.GENERATED,
            error_detail="Repo failure.",
        ),
    )
    assert r_g4_err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_g4_err.answer_text is None


def test_g6_g5_safety_decisions_and_inconsistent_gate_rejection() -> None:
    svc = G6OutputCompositionService()
    g4_ok = G4VerificationResponse(
        status=G4VerificationStatus.VERIFIED,
        g3_status=GenerationStatus.GENERATED,
        claim_results=[_claim_res("C1", '"Verbatim synthetic source text."', ClaimVerificationStatus.SUPPORTED)],
        supported_claim_count=1,
    )

    # G5 NOT_CONFIGURED and EVALUATION_ERROR -> fail closed
    r_g5_nc = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.NOT_CONFIGURED,
            completed=False,
            matched=False,
            reason="Not configured.",
            error_code="G5_NOT_CONFIGURED",
        ),
    )
    assert r_g5_nc.status == G6CompositionStatus.NOT_CONFIGURED
    assert r_g5_nc.answer_text is None

    r_g5_err = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.EVALUATION_ERROR,
            completed=False,
            matched=False,
            reason="Eval failed.",
            error_code="G5_EVALUATION_ERROR",
        ),
    )
    assert r_g5_err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_g5_err.answer_text is None

    # G5 BLOCK suppresses answer
    r_blk = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(answer="SHOULD_NOT_LEAK"),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.MATCHED,
            completed=True,
            matched=True,
            aggregate_action=SafetyRuleAction.BLOCK,
            matched_rules=[_g5_rule("R_BLK", SafetyRuleAction.BLOCK)],
            evaluated_rule_count=1,
            reason="Blocked.",
        ),
    )
    assert r_blk.status == G6CompositionStatus.SAFETY_BLOCKED
    assert r_blk.answer_text is None
    assert len(r_blk.blocking_safety_rules) == 1

    # G5 REFER + WARN -> REFER wins, answer suppressed, warnings preserved
    r_ref = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(answer="SHOULD_NOT_LEAK"),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.MATCHED,
            completed=True,
            matched=True,
            aggregate_action=SafetyRuleAction.REFER,
            matched_rules=[
                _g5_rule("R_WRN", SafetyRuleAction.WARN, priority=1),
                _g5_rule("R_REF", SafetyRuleAction.REFER, priority=20),
            ],
            evaluated_rule_count=2,
            reason="Matched.",
        ),
    )
    assert r_ref.status == G6CompositionStatus.EMERGENCY_REFERRAL
    assert r_ref.answer_text is None
    assert len(r_ref.blocking_safety_rules) == 1
    assert len(r_ref.safety_warnings) == 1

    # G5 WARN attaches warnings to verified response
    r_wrn = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.MATCHED,
            completed=True,
            matched=True,
            aggregate_action=SafetyRuleAction.WARN,
            matched_rules=[_g5_rule("R_WRN", SafetyRuleAction.WARN)],
            evaluated_rule_count=1,
            reason="Warning.",
        ),
    )
    assert r_wrn.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert len(r_wrn.safety_warnings) == 1

    # Inconsistent gate combinations fail closed -> PIPELINE_ERROR
    r_bad_persona = svc.compose(
        g0_decision=_g0_ok(PersonaMode.VIDYARTHI),
        g1_decision=_g1_ok(PersonaMode.VAIDYA),
    )
    assert r_bad_persona.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_bad_persona.answer_text is None

    r_bad_g5_prec = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4_ok,
        g5_result=G5EvaluationResult(
            status=G5EvaluationStatus.MATCHED,
            completed=True,
            matched=True,
            aggregate_action=SafetyRuleAction.WARN,  # Contradicts REFER rule!
            matched_rules=[_g5_rule("R_REF", SafetyRuleAction.REFER)],
            evaluated_rule_count=1,
            reason="Contradictory.",
        ),
    )
    assert r_bad_g5_prec.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_bad_g5_prec.answer_text is None


def test_g6_never_invokes_model_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_model(*args, **kwargs):
        raise AssertionError("Model adapter must never be invoked by G6")

    monkeypatch.setattr(MockModelAdapter, "generate", _forbid_model)
    monkeypatch.setattr(AyurParamHttpAdapter, "generate", _forbid_model)

    svc = G6OutputCompositionService()
    g4 = G4VerificationResponse(
        status=G4VerificationStatus.VERIFIED,
        g3_status=GenerationStatus.GENERATED,
        claim_results=[_claim_res("C1", '"Verbatim synthetic source text."', ClaimVerificationStatus.SUPPORTED)],
        supported_claim_count=1,
    )
    res = svc.compose(
        g0_decision=_g0_ok(),
        g1_decision=_g1_ok(),
        g2_response=_g2_ok(),
        g3_response=_g3_ok(),
        g4_response=g4,
        g5_result=_g5_no_match(),
    )
    assert res.status == G6CompositionStatus.COMPOSED_VERIFIED
