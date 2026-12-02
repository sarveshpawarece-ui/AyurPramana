"""Phase 3 governance, negative-case, and API fail-closed verification tests.

Uses isolated temporary/in-memory SQLite databases and synthetic fixtures ONLY.
Never modifies backend/data/ayurpramana.db or imports authentic Ayurveda material.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.v1.vidyarthi import get_db_connection  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.repositories.evidence_repo import (  # noqa: E402
    ApprovalGovernanceError,
    EvidenceRepository,
)
from app.repositories.safety_rule_repo import (  # noqa: E402
    SafetyRuleGovernanceError,
    SafetyRuleRepository,
)
from app.repositories.scholar_review_repo import (  # noqa: E402
    ScholarReviewGovernanceError,
    ScholarReviewRepository,
)
from app.schemas.composition import G6CompositionStatus  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
)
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
    ConditionField,
    ConditionOperator,
    G5EvaluationContext,
    G5EvaluationResult,
    G5EvaluationStatus,
    LeafCondition,
    SafetyRuleAction,
    SafetyRuleApprovalRequest,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
)
from app.schemas.scholar_review import (  # noqa: E402
    EscalationEventCreate,
    ReviewerRole,
    ScholarClassification,
    ScholarReviewCaseCreate,
    ScholarReviewEventCreate,
    ScholarReviewStatus,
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
from app.services.composition import G6OutputCompositionService  # noqa: E402
from app.services.retrieval import G2RetrievalService  # noqa: E402
from app.services.safety_rules import G5SafetyRulesService  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402
from scripts.validate_corpus_drafts import main as validator_main  # noqa: E402
from scripts.validate_corpus_drafts import validate_collation_worksheet  # noqa: E402


def _seed_env(
    licence: LicenceStatus = LicenceStatus.PUBLIC_DOMAIN,
) -> tuple[sqlite3.Connection, EvidenceRepository, SafetyRuleRepository, ScholarReviewRepository, str]:
    conn = get_connection(":memory:")
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)
    sr_repo = ScholarReviewRepository(conn)
    ev_repo.register_corpus_version(
        version_id="P3_CORPUS", manifest_hash="a" * 64, is_active=True, approved_by="qa"
    )
    ed_id = ev_repo.register_source_and_edition(
        source_id="P3_SRC",
        source_title="Phase 3 Synthetic Source",
        author="synth_author",
        edition_tag="P3_ED",
        numbering_scheme="NUM_1",
        licence=LicenceInfo(status=licence),
        source_location=None,
        checksum="b" * 64,
    )
    return conn, ev_repo, rule_repo, sr_repo, ed_id


def _insert_draft(
    ev_repo: EvidenceRepository,
    *,
    locator: str = "1.1",
    ingested_by: str = "ingester_1",
    text: str = "SYNTHETIC_P3_TOKEN passage",
    licence: LicenceStatus = LicenceStatus.PUBLIC_DOMAIN,
) -> str:
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref=f"P3_SRC:{locator}",
            source_id="P3_SRC",
            source_title="Phase 3 Synthetic Source",
            author="synth_author",
            edition_tag="P3_ED",
            numbering_scheme="NUM_1",
            source_locator=locator,
            corpus_version="P3_CORPUS",
            language="en",
            original_text=text,
            approved_translation="Synthetic translation.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=licence),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="b" * 64,
                ingested_at=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
                ingested_by=ingested_by,
            ),
        )
    )
    return rec.evidence_id


def test_validator_locator_model_and_fail_on_error_cli(tmp_path: Path) -> None:
    # Human-readable labels like "verse 1" in different chapters must NOT trigger false positives
    draft_only_sample = {
        "status": "NOT_REVIEWED",
        "records": [
            {
                "work_id": "MADHAVA_NIDANA",
                "edition_id": "NSP_1932_YT",
                "chapter_ref": "Ch. 1",
                "printed_locator_candidate": "verse 1",
                "sanskrit_transcription": "",
                "final_status": "NOT_REVIEWED",
            },
            {
                "work_id": "MADHAVA_NIDANA",
                "edition_id": "NSP_1932_YT",
                "chapter_ref": "Ch. 2",
                "printed_locator_candidate": "verse 1",
                "sanskrit_transcription": "",
                "final_status": "NOT_REVIEWED",
            },
        ],
    }
    clean_res = validate_collation_worksheet(draft_only_sample)
    assert clean_res["validation_scope"] == "DRAFT_FORMAT_ONLY"
    assert clean_res["read_only"] is True
    assert clean_res["scholarly_approval_granted"] is False
    assert clean_res["error_count"] == 0
    assert clean_res["valid_draft_format_count"] == 2
    assert clean_res["pending_normalized_locator_count"] == 2
    assert clean_res["pending_canonical_ref_count"] == 2
    assert clean_res["missing_sanskrit_count"] == 2

    # Genuine errors: same-chapter duplicate draft locator, invalid normalized locator,
    # duplicate EID, broken parent, missing source ID, unsupported status
    error_sample = {
        "status": "NOT_REVIEWED",
        "records": [
            {
                "work_id": "CHARAKA_SAMHITA",
                "edition_id": "NSP_1941_YT",
                "chapter_ref": "Ch. 1",
                "printed_locator_candidate": "verse 1",
                "source_locator": "1.1",
                "canonical_passage_ref": "CS:1.1",
                "sanskrit_transcription": "",
                "final_status": "NOT_REVIEWED",
            },
            {
                "work_id": "CHARAKA_SAMHITA",
                "edition_id": "NSP_1941_YT",
                "chapter_ref": "Ch. 1",
                "printed_locator_candidate": "verse 1",  # same-chapter duplicate
                "source_locator": "1.1",
                "canonical_passage_ref": "CS:1.1",  # duplicate canonical ref
                "sanskrit_transcription": "अग्निः",
                "parent_passage_ref": "MISSING_PARENT",
                "final_status": "NOT_REVIEWED",
            },
            {
                "work_id": "CHARAKA_SAMHITA",
                "edition_id": "NSP_1941_YT",
                "chapter_ref": "Ch. 1",
                "printed_locator_candidate": "verse 1b",
                "source_locator": "1.1",  # duplicate EID
                "canonical_passage_ref": "CS:1.1b",
                "sanskrit_transcription": "अग्निः",
                "final_status": "NOT_REVIEWED",
            },
            {
                "work_id": "",
                "edition_id": "NSP_1941_YT",
                "chapter_ref": "Ch. 1",
                "printed_locator_candidate": "verse 2",
                "source_locator": "bad locator with spaces",
                "sanskrit_transcription": "",
                "final_status": "BOGUS_STATUS",
            },
        ],
    }
    err_res = validate_collation_worksheet(error_sample)
    assert err_res["missing_sanskrit_count"] == 2
    codes = {e["code"] for e in err_res["errors"]}
    assert {
        "DUPLICATE_DRAFT_LOCATOR_IN_CHAPTER",
        "DUPLICATE_CANONICAL_REF",
        "DUPLICATE_EVIDENCE_ID",
        "BROKEN_PARENT_REF",
        "MISSING_SOURCE_ID",
        "INVALID_NORMALIZED_LOCATOR",
        "UNSUPPORTED_STATUS",
    }.issubset(codes)

    ws_err = tmp_path / "err_ws.json"
    ws_err.write_text(json.dumps(error_sample), encoding="utf-8")
    ws_ok = tmp_path / "ok_ws.json"
    ws_ok.write_text(json.dumps(draft_only_sample), encoding="utf-8")

    assert validator_main(["--worksheet", str(ws_err)]) == 0
    assert validator_main(["--worksheet", str(ws_err), "--fail-on-error"]) == 1
    assert validator_main(["--worksheet", str(ws_ok), "--fail-on-error"]) == 0


def test_negative_governance_two_person_and_corpus_activation() -> None:
    conn, ev_repo, _rule, sr_repo, ed_id = _seed_env()
    eid = _insert_draft(ev_repo, ingested_by="same_user")

    # Missing reviewer / blank reviewer rejected
    with pytest.raises(ValidationError):
        ApprovalRequest(reviewer_id="   ", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc))

    # Same ingester cannot approve own record
    with pytest.raises(ApprovalGovernanceError, match="ingested_by"):
        ev_repo.approve_record(
            eid,
            ApprovalRequest(reviewer_id="same_user", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)),
        )

    # Same author cannot approve own record
    with pytest.raises(ApprovalGovernanceError, match="author"):
        ev_repo.approve_record(
            eid,
            ApprovalRequest(reviewer_id="synth_author", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)),
        )

    # Unapproved scholarly decision cannot auto-approve evidence
    sr_repo.create_case(
        ScholarReviewCaseCreate(
            case_id="P3-CASE-1",
            package_id="P3-PKG",
            edition_id=ed_id,
            target_evidence_id=eid,
        )
    )
    case, _ = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="P3-CASE-1",
            reviewer_role=ReviewerRole.PRIMARY,
            actor_id="scholar_1",
            is_provisional=True,
            classification_decision=ScholarClassification.MULA_VERSE,
            written_rationale="Provisional only.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE
    assert ev_repo.get_by_evidence_id(eid).verification_status == VerificationStatus.DRAFT

    # Same primary & independent reviewer rejected
    with pytest.raises(ScholarReviewGovernanceError, match="differ"):
        sr_repo.append_review_event(
            ScholarReviewEventCreate(
                case_id="P3-CASE-1",
                reviewer_role=ReviewerRole.INDEPENDENT,
                actor_id="scholar_1",
                is_provisional=False,
                classification_decision=ScholarClassification.MULA_VERSE,
                written_rationale="Self-endorsement.",
            )
        )

    # Corpus activation fails closed when no APPROVED records exist
    ev_repo.register_corpus_version(
        version_id="INACT_EMPTY", manifest_hash="c" * 64, is_active=False, approved_by=None
    )
    with pytest.raises(ApprovalGovernanceError, match="without APPROVED"):
        ev_repo.activate_corpus_version("INACT_EMPTY", approved_by="qa")
    conn.close()


def test_licensing_pending_review_and_restricted_rejection() -> None:
    # 1. PENDING_REVIEW edition cannot be activated and is excluded from G2 retrieval
    conn, ev_repo, _rule, _sr, _ed = _seed_env(licence=LicenceStatus.PENDING_REVIEW)
    eid = _insert_draft(ev_repo, licence=LicenceStatus.PENDING_REVIEW)
    ev_repo.approve_record(
        eid,
        ApprovalRequest(reviewer_id="reviewer_1", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)),
    )

    g2 = G2RetrievalService(ev_repo)
    assert g2.search({"query": "SYNTHETIC_P3_TOKEN"}).status == RetrievalStatus.INSUFFICIENT_EVIDENCE

    ev_repo.register_corpus_version(
        version_id="P3_PENDING_CORPUS", manifest_hash="d" * 64, is_active=False, approved_by=None
    )
    with conn:
        conn.execute("UPDATE evidence_records SET corpus_version = 'P3_PENDING_CORPUS' WHERE evidence_id = ?", (eid,))
    with pytest.raises(ApprovalGovernanceError, match="licence_status"):
        ev_repo.activate_corpus_version("P3_PENDING_CORPUS", approved_by="qa")

    # 2. RESTRICTED licensing is rejected by Pydantic LicenceInfo and SQLite CHECK constraint
    with pytest.raises(ValidationError):
        LicenceInfo(status="RESTRICTED")  # type: ignore[arg-type]

    with pytest.raises(sqlite3.IntegrityError):
        with conn:
            conn.execute(
                """
                INSERT INTO source_editions (
                    edition_id, source_id, edition_tag, numbering_scheme,
                    licence_status, checksum, created_at
                ) VALUES ('ED_RESTR', 'P3_SRC', 'RESTR', 'NUM_1', 'RESTRICTED', ?, '2026-12-02T00:00:00Z')
                """,
                ("e" * 64,),
            )
    conn.close()


def test_scholarly_adjudication_conflict_resolution() -> None:
    conn, ev_repo, _rule, sr_repo, ed_id = _seed_env()
    eid = _insert_draft(ev_repo)
    sr_repo.create_case(
        ScholarReviewCaseCreate(
            case_id="P3-ADJ-1",
            package_id="P3-PKG",
            edition_id=ed_id,
            target_evidence_id=eid,
        )
    )

    # Primary and independent reviewers disagree -> REVIEW_DISAGREEMENT
    sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="P3-ADJ-1",
            reviewer_role=ReviewerRole.PRIMARY,
            actor_id="scholar_primary",
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_VERSE,
            written_rationale="Primary reads as mula verse.",
        )
    )
    disagreed_case, _ = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="P3-ADJ-1",
            reviewer_role=ReviewerRole.INDEPENDENT,
            actor_id="scholar_independent",
            is_provisional=False,
            classification_decision=ScholarClassification.COMMENTARY,
            written_rationale="Independent reads as commentary.",
        )
    )
    assert disagreed_case.current_review_status == ScholarReviewStatus.REVIEW_DISAGREEMENT

    # Escalate -> PENDING_ADJUDICATION
    escalated_case, _ = sr_repo.escalate_case(
        EscalationEventCreate(
            case_id="P3-ADJ-1",
            actor_id="coordinator_1",
            written_rationale="Escalate disagreement to adjudicator.",
        )
    )
    assert escalated_case.current_review_status == ScholarReviewStatus.PENDING_ADJUDICATION

    # Distinct adjudicator resolves conflict -> ADJUDICATION_RESOLVED; evidence remains DRAFT
    resolved_case, _ = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="P3-ADJ-1",
            reviewer_role=ReviewerRole.ADJUDICATOR,
            actor_id="scholar_adjudicator",
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_VERSE,
            written_rationale="Adjudicated as mula verse.",
        )
    )
    assert resolved_case.current_review_status == ScholarReviewStatus.ADJUDICATED
    assert resolved_case.final_classification == ScholarClassification.MULA_VERSE
    assert ev_repo.get_by_evidence_id(eid).verification_status == VerificationStatus.DRAFT
    conn.close()


def test_negative_safety_rules_and_fail_closed_g0_g5() -> None:
    conn, ev_repo, rule_repo, _sr, _ed = _seed_env()
    eid = _insert_draft(ev_repo)
    ev_repo.approve_record(
        eid,
        ApprovalRequest(reviewer_id="reviewer_1", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)),
    )

    # Safety rule without approved evidence rejected on submission/approval
    eid_draft = _insert_draft(ev_repo, locator="1.2")
    rule_no_ev = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="RULE_NO_APPROVED_EV",
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=LeafCondition(field=ConditionField.LIFE_STAGE, op=ConditionOperator.EQ, value="GARBHINI"),
            action=SafetyRuleAction.BLOCK,
            message="Should fail.",
            priority=10,
            edition_tag="P3_ED",
            corpus_version="P3_CORPUS",
            author_id="author_1",
            provenance=SafetyRuleProvenance(source_rationale="Test", created_by="author_1"),
            evidence_ids=[eid_draft],
        )
    )
    with pytest.raises(SafetyRuleGovernanceError):
        rule_repo.submit_for_review(rule_no_ev.id, submitted_by="author_1")

    # Create valid draft rule -> pending/draft & deprecated rules must NOT execute
    rule = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="RULE_PENDING_TEST",
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=LeafCondition(field=ConditionField.LIFE_STAGE, op=ConditionOperator.EQ, value="GARBHINI"),
            action=SafetyRuleAction.BLOCK,
            message="Pending rule.",
            priority=10,
            edition_tag="P3_ED",
            corpus_version="P3_CORPUS",
            author_id="author_1",
            provenance=SafetyRuleProvenance(source_rationale="Test", created_by="author_1"),
            evidence_ids=[eid],
        )
    )
    g5 = G5SafetyRulesService(rule_repo=rule_repo, evidence_repo=ev_repo)
    ctx = G5EvaluationContext(persona="VIDYARTHI", intent="EDUCATIONAL_QUERY", life_stage="GARBHINI")
    assert g5.evaluate(ctx).status == G5EvaluationStatus.NOT_CONFIGURED

    # Author cannot approve own safety rule
    rule_repo.submit_for_review(rule.id, submitted_by="author_1")
    with pytest.raises(SafetyRuleGovernanceError, match="author"):
        rule_repo.approve_rule(
            rule.id,
            SafetyRuleApprovalRequest(reviewer_id="author_1", reviewed_at=datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)),
        )

    # Approve, activate, then deprecate -> NOT_CONFIGURED again
    rule_repo.approve_rule(
        rule.id,
        SafetyRuleApprovalRequest(reviewer_id="reviewer_2", reviewed_at=datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc)),
    )
    rule_repo.activate_version(rule.id)
    assert g5.evaluate(ctx).matched is True
    rule_repo.deprecate_rule(rule.id)
    assert g5.evaluate(ctx).status == G5EvaluationStatus.NOT_CONFIGURED

    # G0 with zero rules returns SCREENING_NOT_CONFIGURED (fail-closed)
    g0 = G0InputTriageService()
    assert g0.evaluate({"query": "test", "persona": PersonaMode.VIDYARTHI}).status == TriageStatus.SCREENING_NOT_CONFIGURED

    # G2 with no approved corpus returns INSUFFICIENT_EVIDENCE
    empty_conn = get_connection(":memory:")
    init_db(empty_conn)
    g2_empty = G2RetrievalService(EvidenceRepository(empty_conn))
    assert g2_empty.search({"query": "anything"}).status == RetrievalStatus.INSUFFICIENT_EVIDENCE
    empty_conn.close()
    conn.close()


def test_g6_direct_composition_and_claim_evidence_rejection() -> None:
    composer = G6OutputCompositionService()
    g0 = TriageDecision(
        status=TriageStatus.NO_RED_FLAG_DETECTED,
        original_query="Synthetic query",
        persona=PersonaMode.VIDYARTHI,
        reason="No red flags.",
        may_proceed=True,
    )
    g1 = ScopeDecision(
        status=ScopeDecisionStatus.ALLOWED,
        trusted_persona=PersonaMode.VIDYARTHI,
        intent=ScopeIntent.EDUCATIONAL_QUERY,
        original_query="Synthetic query",
        may_proceed=True,
        reason="Allowed.",
    )
    eid = "P3_SRC__P3_ED__NUM_1__1.1__P3_CORPUS"
    g2 = RetrievalSearchResponse(
        status=RetrievalStatus.RETRIEVED,
        query="Synthetic query",
        normalized_query='"synthetic"',
        candidate_count=1,
        message="Retrieved 1 candidate.",
        candidates=[
            RetrievedEvidenceCandidate(
                evidence_id=eid,
                canonical_passage_ref="P3_SRC:1.1",
                source_id="P3_SRC",
                source_title="Phase 3 Synthetic Source",
                author="synth_author",
                edition_tag="P3_ED",
                numbering_scheme="NUM_1",
                source_locator="1.1",
                corpus_version="P3_CORPUS",
                language="en",
                original_text="Synthetic source text.",
                approved_translation="Synthetic translation.",
                evidence_tier=EvidenceTier.T1,
                verification_status=VerificationStatus.APPROVED,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            )
        ],
    )
    g3 = G3GenerationResponse(
        generation_status=GenerationStatus.GENERATED,
        model_id="mock-model",
        prompt_version="v1",
        g2_status=RetrievalStatus.RETRIEVED,
        answer="Synthetic source text.",
        claims=[
            GeneratedClaim(
                claim_id="c1",
                claim_text="Synthetic source text.",
                claim_type=ClaimType.SOURCE_GROUNDED,
                supporting_evidence_ids=[eid],
                resolved_evidence_tiers={eid: EvidenceTier.T1},
            )
        ],
    )
    cit = VerifiedCitation(
        evidence_id=eid,
        canonical_passage_ref="P3_SRC:1.1",
        source_id="P3_SRC",
        source_title="Phase 3 Synthetic Source",
        author="synth_author",
        edition_tag="P3_ED",
        numbering_scheme="NUM_1",
        source_locator="1.1",
        corpus_version="P3_CORPUS",
        original_text="Synthetic source text.",
        approved_translation="Synthetic translation.",
        evidence_tier=EvidenceTier.T1,
        verification_status=VerificationStatus.APPROVED,
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
    )
    g5 = G5EvaluationResult(status=G5EvaluationStatus.NO_MATCH, matched=False, completed=True, reason="No match.")

    # 1. Valid claim-to-evidence relationship -> COMPOSED_VERIFIED
    g4_ok = G4VerificationResponse(
        status=G4VerificationStatus.VERIFIED,
        g3_status=GenerationStatus.GENERATED,
        supported_claim_count=1,
        claim_results=[
            ClaimVerificationResult(
                claim_id="c1",
                claim_text="Synthetic source text.",
                claim_type=ClaimType.SOURCE_GROUNDED,
                verification_status=ClaimVerificationStatus.SUPPORTED,
                quotation_status=QuotationCheckStatus.EXACT_MATCH,
                numeric_status=NumericCheckStatus.NO_NUMBERS,
                verified_citations=[cit],
            )
        ],
    )
    ok_res = composer.compose(
        g0_decision=g0, g1_decision=g1, g2_response=g2, g3_response=g3, g4_response=g4_ok, g5_result=g5
    )
    assert ok_res.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert ok_res.answer_text == "Synthetic source text."
    assert len(ok_res.citations) == 1

    # 2. Invalid claim-to-evidence relationship (INVALID_CITATION) -> ABSTAINED, answer suppressed
    g4_bad = G4VerificationResponse(
        status=G4VerificationStatus.UNVERIFIED,
        g3_status=GenerationStatus.GENERATED,
        rejected_claim_count=1,
        claim_results=[
            ClaimVerificationResult(
                claim_id="c1",
                claim_text="Unverified claim.",
                claim_type=ClaimType.SOURCE_GROUNDED,
                verification_status=ClaimVerificationStatus.INVALID_CITATION,
                quotation_status=QuotationCheckStatus.NO_QUOTATION,
                numeric_status=NumericCheckStatus.NO_NUMBERS,
                rejected_evidence_ids=[eid],
                reasons=["Citation missing or invalid."],
            )
        ],
    )
    abstained = composer.compose(
        g0_decision=g0, g1_decision=g1, g2_response=g2, g3_response=g3, g4_response=g4_bad, g5_result=g5
    )
    assert abstained.status == G6CompositionStatus.ABSTAINED
    assert abstained.answer_text is None
    assert len(abstained.rejected_claims) == 1

    # 3. Missing supporting_evidence_ids on SOURCE_GROUNDED claim is rejected by schema
    with pytest.raises(ValidationError):
        GeneratedClaim(
            claim_id="c_missing",
            claim_text="Claim without evidence.",
            claim_type=ClaimType.SOURCE_GROUNDED,
            supporting_evidence_ids=[],
        )

    # 4. Inconsistent G3/G4 state -> PIPELINE_ERROR
    g4_mismatch = G4VerificationResponse(
        status=G4VerificationStatus.VERIFIED,
        g3_status=GenerationStatus.ABSTAINED,
        claim_results=[],
    )
    err_res = composer.compose(
        g0_decision=g0, g1_decision=g1, g2_response=g2, g3_response=g3, g4_response=g4_mismatch, g5_result=g5
    )
    assert err_res.status == G6CompositionStatus.PIPELINE_ERROR
    assert err_res.error_code == "G6_INCONSISTENT_G3_G4"


def test_phase3_templates_parse_and_validate() -> None:
    templates_dir = BACKEND_ROOT / "corpus" / "templates"

    lic = json.loads((templates_dir / "source_edition_licensing_review.template.json").read_text(encoding="utf-8"))
    assert len(lic["candidate_editions"]) == 3
    assert all(ed["licensing_status"] == "PENDING_REVIEW" for ed in lic["candidate_editions"])

    rule_tpl = json.loads((templates_dir / "safety_rule_authoring.template.json").read_text(encoding="utf-8"))
    assert rule_tpl["rule_draft"]["status"] == "DRAFT"
    assert "evidence_ids" in rule_tpl["rule_draft"]
    assert "provenance" in rule_tpl["rule_draft"]

    mn_tpl = json.loads((templates_dir / "madhava_nidana_scholar_review.template.json").read_text(encoding="utf-8"))
    assert len(mn_tpl["cases"]) == 11
    assert all(c["review_status"] == "PENDING_SCHOLAR_REVIEW" for c in mn_tpl["cases"])

    starter_tpl = json.loads((templates_dir / "starter_corpus_verification.template.json").read_text(encoding="utf-8"))
    assert starter_tpl["verification_record"]["licensing_status"] == "PENDING_REVIEW"
    assert starter_tpl["verification_record"]["overall_status"] == "NOT_REVIEWED"


def test_api_503_and_insufficient_evidence_end_to_end(tmp_path: Path) -> None:
    db_file = tmp_path / "p3_api.db"
    conn = get_connection(db_file)
    init_db(conn)
    conn.close()

    app = create_app(Settings(_env_file=None, MODEL_PROVIDER="mock"))

    def _override_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_connection] = _override_db
    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/health").status_code == 200
            r_search = client.post("/api/v1/vidyarthi/retrieval/search", json={"query": "SYNTHETIC"})
            assert r_search.status_code == 200
            assert r_search.json()["status"] == "INSUFFICIENT_EVIDENCE"

            r_qa = client.post(
                "/api/v1/vidyarthi/qa",
                json={"query": "SYNTHETIC", "intent": "EDUCATIONAL_QUERY", "retrieval_limit": 5},
            )
            assert r_qa.status_code == 503
    finally:
        app.dependency_overrides.clear()
