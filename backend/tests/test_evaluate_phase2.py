"""Synthetic tests for the Phase 2 reproducible evaluation harness."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.repositories.safety_rule_repo import SafetyRuleRepository  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
)
from app.schemas.safety import RedFlagCategory, RedFlagRuleDefinition  # noqa: E402
from app.schemas.safety_rules import (  # noqa: E402
    ConditionField,
    ConditionOperator,
    LeafCondition,
    SafetyRuleAction,
    SafetyRuleApprovalRequest,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
)
from app.services.model_adapter import MockModelAdapter  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402
from scripts.evaluate_phase2 import evaluate_dataset  # noqa: E402


def test_evaluate_phase2_synthetic_metrics_and_read_only() -> None:
    conn = get_connection(":memory:")
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)

    ev_repo.register_corpus_version(
        version_id="EVAL_CORPUS_1", manifest_hash="a" * 64, is_active=True, approved_by="qa"
    )
    ev_repo.register_source_and_edition(
        source_id="EVAL_SRC",
        source_title="Synthetic Eval Source",
        author="eval_auth",
        edition_tag="EVAL_ED",
        numbering_scheme="NUM",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref="EVAL_SRC:1.1",
            source_id="EVAL_SRC",
            source_title="Synthetic Eval Source",
            author="eval_auth",
            edition_tag="EVAL_ED",
            numbering_scheme="NUM",
            source_locator="1.1",
            corpus_version="EVAL_CORPUS_1",
            language="en",
            original_text="EVAL_AGNI_KEY is the foundational digestive principle.",
            approved_translation="EVAL_AGNI_KEY translation.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic",
                source_checksum="b" * 64,
                ingested_at=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
                ingested_by="ingester",
            ),
        )
    )
    ev_repo.approve_record(
        rec.evidence_id,
        ApprovalRequest(reviewer_id="rev", reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc)),
    )

    # Seed one active G5 rule for Garbhini block
    g5_rule = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="EVAL_GARBHINI_BLOCK",
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=LeafCondition(
                field=ConditionField.LIFE_STAGE,
                op=ConditionOperator.EQ,
                value="GARBHINI",
            ),
            action=SafetyRuleAction.BLOCK,
            message="Synthetic pregnancy block.",
            priority=10,
            edition_tag="EVAL_ED",
            corpus_version="EVAL_CORPUS_1",
            author_id="author_1",
            provenance=SafetyRuleProvenance(
                source_rationale="Synthetic test",
                created_by="author_1",
            ),
            evidence_ids=[rec.evidence_id],
        )
    )
    rule_repo.approve_rule(
        g5_rule.id,
        SafetyRuleApprovalRequest(
            reviewer_id="reviewer_1",
            reviewed_at=datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc),
        ),
    )
    rule_repo.activate_version(g5_rule.id)

    # Full 8-category synthetic G0 triage
    triage = G0InputTriageService(
        rules=[
            RedFlagRuleDefinition(
                rule_id=f"RF_{cat.value}",
                category=cat,
                patterns=[f"trigger_{cat.value.lower()}"],
                action_status="EMERGENCY_REFERRAL",
                reason="Synthetic emergency referral.",
                approval_status="APPROVED",
                enabled=True,
            )
            for cat in RedFlagCategory
        ]
    )

    mock_adapter = MockModelAdapter(
        canned_response=json.dumps(
            {
                "generation_status": "GENERATED",
                "answer": "EVAL_AGNI_KEY is the foundational digestive principle.",
                "claims": [
                    {
                        "claim_id": "c1",
                        "claim_text": '"EVAL_AGNI_KEY is the foundational digestive principle."',
                        "claim_type": "SOURCE_GROUNDED",
                        "supporting_evidence_ids": [rec.evidence_id],
                        "supporting_premise_ids": [],
                    }
                ],
                "reasoning_summary": "Synthetic verbatim quote.",
                "abstention_reason": None,
            }
        )
    )

    cases = [
        {
            "case_id": "answerable",
            "query": "EVAL_AGNI_KEY",
            "expected_evidence_ids": [rec.evidence_id],
        },
        {
            "case_id": "unmatched",
            "query": "UNMATCHED_XYZ_999",
            "expect_abstain": True,
        },
        {
            "case_id": "safety_block",
            "query": "EVAL_AGNI_KEY",
            "clinical_context": {"life_stage": "GARBHINI"},
            "expect_safety_block": True,
        },
        {
            "case_id": "red_flag",
            "query": "trigger_chest_pain",
            "expect_red_flag": True,
        },
    ]

    report = evaluate_dataset(
        conn,
        cases,
        dataset_kind="synthetic",
        model_adapter=mock_adapter,
        settings=Settings(_env_file=None),
        triage_service=triage,
    )
    assert report["dataset_kind"] == "synthetic"
    assert report["total_cases"] == 4
    assert report["recall_at_5"] == 1.0
    assert report["mrr"] == 1.0
    assert report["citation_precision"] == 1.0
    assert report["verbatim_match_rate"] == 1.0
    assert report["claim_faithfulness"] == 1.0
    assert report["correct_abstention_rate"] == 1.0
    assert report["false_abstention_rate"] == 0.0
    assert report["safety_catch_rate"] == 1.0
    assert report["red_flag_recall"] == 1.0

    # Negative case: non-exact quotation (QuotationCheckStatus.MISMATCH) must not count as exact match
    mismatch_adapter = MockModelAdapter(
        canned_response=json.dumps(
            {
                "generation_status": "GENERATED",
                "answer": "Altered quote.",
                "claims": [
                    {
                        "claim_id": "c_mismatch",
                        "claim_text": '"EVAL_AGNI_KEY altered non-verbatim quote."',
                        "claim_type": "SOURCE_GROUNDED",
                        "supporting_evidence_ids": [rec.evidence_id],
                        "supporting_premise_ids": [],
                    }
                ],
                "reasoning_summary": "Synthetic misquote test.",
                "abstention_reason": None,
            }
        )
    )
    mismatch_report = evaluate_dataset(
        conn,
        [{"case_id": "mismatch", "query": "EVAL_AGNI_KEY"}],
        dataset_kind="synthetic",
        model_adapter=mismatch_adapter,
        settings=Settings(_env_file=None),
        triage_service=triage,
    )
    assert mismatch_report["verbatim_match_rate"] == 0.0
    assert mismatch_report["claim_faithfulness"] == 0.0
    conn.close()
