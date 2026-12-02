"""API tests for POST /api/v1/vidyarthi/qa using TestClient, temp SQLite, and MockModelAdapter."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.v1 import vidyarthi as vidyarthi_api  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.repositories.safety_rule_repo import SafetyRuleRepository  # noqa: E402
from app.schemas.composition import G6CompositionStatus  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
)
from app.schemas.safety import (  # noqa: E402
    REQUIRED_RED_FLAG_CATEGORIES,
    PersonaMode,
    RedFlagRuleDefinition,
    ScopeIntent,
)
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
from app.services.pipeline import G0G6PipelineService  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402


def _complete_g0_rules() -> list[RedFlagRuleDefinition]:
    rules: list[RedFlagRuleDefinition] = []
    for idx, cat in enumerate(sorted(REQUIRED_RED_FLAG_CATEGORIES, key=lambda c: c.value), start=1):
        rules.append(
            RedFlagRuleDefinition(
                rule_id=f"API_SYNTH_G0_{idx:02d}",
                category=cat,
                patterns=[f"api_synth_flag_{cat.value.lower()}"],
                action_status="EMERGENCY_REFERRAL",
                reason=f"Synthetic API G0 rule for {cat.value}.",
                approval_status="APPROVED",
                enabled=True,
                is_synthetic_test_only=False,
            )
        )
    return rules


def _seed_test_db(db_path: Path) -> str:
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)

    ev_repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_api_001",
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Classical Fixture",
        author="fixture_author",
        edition_tag="ED_A",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="chk_api_001",
    )
    ev = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref="FIXTURE:1.1",
            source_id="FIXTURE_SRC",
            source_title="Synthetic Classical Fixture",
            author="fixture_author",
            edition_tag="ED_A",
            numbering_scheme="SCHEME_1",
            source_locator="LOC_API_1",
            corpus_version="v0.0.1-test",
            language="en",
            original_text="Agni maintains balanced digestion in API fixture text.",
            approved_translation="Agni maintains balanced digestion.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="chk_api_001",
                ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                ingested_by="ingester_1",
            ),
        )
    )
    ev_repo.approve_record(
        ev.evidence_id,
        ApprovalRequest(
            reviewer_id="ev_reviewer_1",
            reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
        ),
    )

    # Default non-matching G5 rule so G5 is configured cleanly
    draft_rule = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="API_G5_DEFAULT",
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=LeafCondition(
                field=ConditionField.CLINICAL_CONTEXT_TAG,
                op=ConditionOperator.EQ,
                value="trigger_default_never",
            ),
            action=SafetyRuleAction.WARN,
            message="Synthetic API default rule.",
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(
                source_rationale="Synthetic rationale.",
                created_by="author_1",
            ),
            evidence_ids=[ev.evidence_id],
            is_synthetic_test_only=False,
        )
    )
    rule_repo.approve_rule(
        draft_rule.id,
        SafetyRuleApprovalRequest(
            reviewer_id="reviewer_1",
            reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
            enable_on_approval=True,
        ),
    )
    rule_repo.activate_version(draft_rule.id)
    conn.close()
    return ev.evidence_id


def _activate_g5_rule(
    db_path: Path,
    *,
    rule_id: str,
    action: SafetyRuleAction,
    tag_value: str,
    eid: str,
) -> None:
    conn = get_connection(db_path)
    rule_repo = SafetyRuleRepository(conn)
    draft = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id=rule_id,
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=LeafCondition(
                field=ConditionField.CLINICAL_CONTEXT_TAG,
                op=ConditionOperator.EQ,
                value=tag_value,
            ),
            action=action,
            message=f"Trusted DB {action.value} message.",
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(
                source_rationale="Synthetic rationale.",
                created_by="author_1",
            ),
            evidence_ids=[eid],
            is_synthetic_test_only=False,
        )
    )
    rule_repo.approve_rule(
        draft.id,
        SafetyRuleApprovalRequest(
            reviewer_id="reviewer_1",
            reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
            enable_on_approval=True,
        ),
    )
    rule_repo.activate_version(draft.id)
    conn.close()


def _build_configured_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "api_qa.db"
    eid = _seed_test_db(db_path)
    monkeypatch.setattr(vidyarthi_api.settings, "DATABASE_PATH", str(db_path))

    app = create_app(Settings(MODEL_PROVIDER="mock", DATABASE_PATH=str(db_path)))
    return app, db_path, eid


def test_vidyarthi_qa_request_validation_rejects_invalid_and_forbidden_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _, _ = _build_configured_app(tmp_path, monkeypatch)
    with TestClient(app) as client:
        invalid_payloads = [
            {"query": ""},
            {"query": "   "},
            {"query": "a" * 501},
            {"query": "Agni", "retrieval_limit": 0},
            {"query": "Agni", "retrieval_limit": 51},
            {"query": "Agni", "evidence_tiers": ["T5"]},
            {"query": "Agni", "unknown_field": "x"},
            {"query": "Agni", "trusted_persona": "VAIDYA"},
            {"query": "Agni", "g0_decision": {"status": "NO_RED_FLAG_DETECTED"}},
            {"query": "Agni", "g3_response": {"answer": "raw"}},
            {"query": "Agni", "clinical_context": {"persona": "VAIDYA"}},
            {"query": "Agni", "clinical_context": {"intent": "CLINICAL_DECISION_SUPPORT"}},
            {"query": "Agni", "clinical_context": {"text_normalized": "override"}},
        ]
        for payload in invalid_payloads:
            resp = client.post("/api/v1/vidyarthi/qa", json=payload)
            assert resp.status_code == 422, f"Expected 422 for {payload}, got {resp.status_code}"


def test_vidyarthi_qa_enforces_fixed_persona_pipeline_and_no_raw_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _, eid = _build_configured_app(tmp_path, monkeypatch)
    observed_personas: list[PersonaMode] = []
    orig_execute = G0G6PipelineService.execute

    def _spy_execute(self, request, *, trusted_persona):
        observed_personas.append(trusted_persona)
        return orig_execute(self, request, trusted_persona=trusted_persona)

    monkeypatch.setattr(G0G6PipelineService, "execute", _spy_execute)

    with TestClient(app) as client:
        app.state.triage_service = G0InputTriageService(rules=_complete_g0_rules())
        app.state.model_adapter = MockModelAdapter(
            canned_response=json.dumps(
                {
                    "generation_status": "GENERATED",
                    "answer": "RAW_G3_UNRESTRICTED_SECRET",
                    "claims": [
                        {
                            "claim_id": "C1",
                            "claim_text": '"Agni maintains balanced digestion in API fixture text."',
                            "claim_type": "SOURCE_GROUNDED",
                            "supporting_evidence_ids": [eid],
                            "supporting_premise_ids": [],
                        }
                    ],
                    "reasoning_summary": "Quote.",
                    "abstention_reason": None,
                }
            )
        )
        app.state.generation_service.adapter = app.state.model_adapter

        # 1. Valid request -> HTTP 200 COMPOSED_VERIFIED, no raw G3 leakage
        resp = client.post("/api/v1/vidyarthi/qa", json={"query": "balanced digestion"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == G6CompositionStatus.COMPOSED_VERIFIED.value
        assert body["persona"] == PersonaMode.VIDYARTHI.value
        assert body["answer_text"] == '"Agni maintains balanced digestion in API fixture text."'
        assert "RAW_G3_UNRESTRICTED_SECRET" not in resp.text
        assert observed_personas[-1] == PersonaMode.VIDYARTHI

        # 2. untrusted_persona="VAIDYA" + CLINICAL_DECISION_SUPPORT -> HTTP 200 REFUSED_OUT_OF_SCOPE
        resp_ref = client.post(
            "/api/v1/vidyarthi/qa",
            json={
                "query": "balanced digestion",
                "intent": ScopeIntent.CLINICAL_DECISION_SUPPORT.value,
                "untrusted_persona": "VAIDYA",
            },
        )
        assert resp_ref.status_code == 200
        assert resp_ref.json()["status"] == G6CompositionStatus.REFUSED_OUT_OF_SCOPE.value
        assert resp_ref.json()["persona"] == PersonaMode.VIDYARTHI.value
        assert resp_ref.json()["answer_text"] is None
        assert observed_personas[-1] == PersonaMode.VIDYARTHI

        # 3. Existing G2 retrieval endpoint remains functional
        resp_g2 = client.post("/api/v1/vidyarthi/retrieval/search", json={"query": "Agni"})
        assert resp_g2.status_code == 200
        assert resp_g2.json()["status"] == "RETRIEVED"


def test_vidyarthi_qa_abstention_safety_block_referral_and_error_status_mapping(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, db_path, eid = _build_configured_app(tmp_path, monkeypatch)
    _activate_g5_rule(
        db_path,
        rule_id="API_BLK",
        action=SafetyRuleAction.BLOCK,
        tag_value="trigger_block",
        eid=eid,
    )
    _activate_g5_rule(
        db_path,
        rule_id="API_REF",
        action=SafetyRuleAction.REFER,
        tag_value="trigger_refer",
        eid=eid,
    )

    with TestClient(app) as client:
        # 1. Default unconfigured G0 -> HTTP 503
        resp_503 = client.post("/api/v1/vidyarthi/qa", json={"query": "Agni"})
        assert resp_503.status_code == 503

        # Configure synthetic G0 + mock G3
        app.state.triage_service = G0InputTriageService(rules=_complete_g0_rules())
        app.state.model_adapter = MockModelAdapter(
            canned_response=json.dumps(
                {
                    "generation_status": "GENERATED",
                    "answer": "RAW_G3_SHOULD_NOT_APPEAR",
                    "claims": [
                        {
                            "claim_id": "C1",
                            "claim_text": '"Agni maintains balanced digestion in API fixture text."',
                            "claim_type": "SOURCE_GROUNDED",
                            "supporting_evidence_ids": [eid],
                            "supporting_premise_ids": [],
                        }
                    ],
                    "reasoning_summary": "Quote.",
                    "abstention_reason": None,
                }
            )
        )
        app.state.generation_service.adapter = app.state.model_adapter

        # 2. Insufficient evidence -> HTTP 200 ABSTAINED
        resp_abs = client.post("/api/v1/vidyarthi/qa", json={"query": "unknown_token_xyz"})
        assert resp_abs.status_code == 200
        assert resp_abs.json()["status"] == G6CompositionStatus.ABSTAINED.value
        assert resp_abs.json()["answer_text"] is None

        # 3. G5 BLOCK -> HTTP 200 SAFETY_BLOCKED, no answer leakage
        resp_blk = client.post(
            "/api/v1/vidyarthi/qa",
            json={
                "query": "balanced digestion",
                "clinical_context": {"clinical_context_tag": "trigger_block"},
            },
        )
        assert resp_blk.status_code == 200
        assert resp_blk.json()["status"] == G6CompositionStatus.SAFETY_BLOCKED.value
        assert resp_blk.json()["answer_text"] is None
        assert "RAW_G3_SHOULD_NOT_APPEAR" not in resp_blk.text

        # 4. G5 REFER -> HTTP 200 EMERGENCY_REFERRAL, no answer leakage
        resp_ref = client.post(
            "/api/v1/vidyarthi/qa",
            json={
                "query": "balanced digestion",
                "clinical_context": {"clinical_context_tag": "trigger_refer"},
            },
        )
        assert resp_ref.status_code == 200
        assert resp_ref.json()["status"] == G6CompositionStatus.EMERGENCY_REFERRAL.value
        assert resp_ref.json()["answer_text"] is None
        assert "RAW_G3_SHOULD_NOT_APPEAR" not in resp_ref.text

        # 5. Internal pipeline error -> HTTP 500 without leaking secrets or stack traces
        monkeypatch.setattr(
            G0G6PipelineService,
            "execute",
            lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("SECRET_API_KEY_LEAK")),
        )
        resp_500 = client.post("/api/v1/vidyarthi/qa", json={"query": "balanced digestion"})
        assert resp_500.status_code == 500
        assert "SECRET_API_KEY_LEAK" not in resp_500.text
        assert "Traceback" not in resp_500.text
