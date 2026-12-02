"""End-to-end integration tests for G0-G6 pipeline orchestration.

Uses temporary SQLite databases, synthetic fixtures, and MockModelAdapter ONLY.
Never calls a live LLM or external network service.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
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
    ScopeDecision,
    ScopeDecisionStatus,
    ScopeIntent,
)
from app.schemas.safety_rules import (  # noqa: E402
    ConditionField,
    ConditionOperator,
    G5EvaluationResult,
    G5EvaluationStatus,
    LeafCondition,
    NotCondition,
    SafetyRuleAction,
    SafetyRuleApprovalRequest,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
)
from app.services.composition import G6OutputCompositionService  # noqa: E402
from app.services.generation import G3GenerationService  # noqa: E402
from app.services.model_adapter import MockModelAdapter, ModelProviderUnavailableError  # noqa: E402
from app.services.pipeline import G0G6PipelineService  # noqa: E402
from app.services.retrieval import G2RetrievalService  # noqa: E402
from app.services.safety_rules import G5SafetyRulesService  # noqa: E402
from app.services.scope_policy import G1ScopePolicyService  # noqa: E402
from app.services.triage import G0InputTriageService  # noqa: E402
from app.services.verification import G4VerificationService  # noqa: E402


def _complete_g0_rules() -> list[RedFlagRuleDefinition]:
    rules: list[RedFlagRuleDefinition] = []
    for idx, cat in enumerate(sorted(REQUIRED_RED_FLAG_CATEGORIES, key=lambda c: c.value), start=1):
        action = "POTENTIAL_RED_FLAG" if idx == 1 else "EMERGENCY_REFERRAL"
        rules.append(
            RedFlagRuleDefinition(
                rule_id=f"SYNTH_G0_{idx:02d}",
                category=cat,
                patterns=[f"synth_g0_flag_{cat.value.lower()}"],
                action_status=action,
                reason=f"Synthetic G0 rule for {cat.value}.",
                approval_status="APPROVED",
                enabled=True,
                is_synthetic_test_only=False,
            )
        )
    return rules


def _setup_pipeline_env(
    tmp_path: Path,
    *,
    canned_response: str | Exception | None = None,
    g0_rules: list[RedFlagRuleDefinition] | None = None,
    seed_evidence: bool = True,
    seed_default_g5_rule: bool = True,
) -> dict[str, Any]:
    db_path = tmp_path / "pipeline_test.db"
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)

    ev_repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_pipe_001",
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
        checksum="chk_pipe_001",
    )

    eid = None
    if seed_evidence:
        draft_ev = ev_repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref="FIXTURE:1.1",
                source_id="FIXTURE_SRC",
                source_title="Synthetic Classical Fixture",
                author="fixture_author",
                edition_tag="ED_A",
                numbering_scheme="SCHEME_1",
                source_locator="LOC_PIPE_1",
                corpus_version="v0.0.1-test",
                language="en",
                original_text="Agni maintains balanced digestion in classical fixture text.",
                approved_translation="Agni maintains balanced digestion.",
                evidence_tier=EvidenceTier.T1,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic_fixture",
                    source_checksum="chk_pipe_001",
                    ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                    ingested_by="ingester_1",
                ),
            )
        )
        ev_repo.approve_record(
            draft_ev.evidence_id,
            ApprovalRequest(
                reviewer_id="ev_reviewer_1",
                reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
            ),
        )
        eid = draft_ev.evidence_id

        if seed_default_g5_rule:
            _activate_g5_rule(
                rule_repo,
                rule_id="SYNTH_G5_DEFAULT",
                condition=LeafCondition(
                    field=ConditionField.CLINICAL_CONTEXT_TAG,
                    op=ConditionOperator.EQ,
                    value="never_matches_by_default",
                ),
                evidence_ids=[eid],
                action=SafetyRuleAction.WARN,
            )

    if canned_response is None and eid is not None:
        canned_response = json.dumps(
            {
                "generation_status": "GENERATED",
                "answer": "UNRESTRICTED_G3_RAW_ANSWER",
                "claims": [
                    {
                        "claim_id": "C1",
                        "claim_text": '"Agni maintains balanced digestion in classical fixture text."',
                        "claim_type": "SOURCE_GROUNDED",
                        "supporting_evidence_ids": [eid],
                        "supporting_premise_ids": [],
                    }
                ],
                "reasoning_summary": "Direct quotation.",
                "abstention_reason": None,
            }
        )

    adapter = MockModelAdapter(canned_response=canned_response)
    g0 = G0InputTriageService(rules=_complete_g0_rules() if g0_rules is None else g0_rules)
    g1 = G1ScopePolicyService()
    g2 = G2RetrievalService(ev_repo)
    g3 = G3GenerationService(adapter=adapter, settings=Settings(MODEL_PROVIDER="mock"))
    g4 = G4VerificationService(ev_repo)
    g5 = G5SafetyRulesService(rule_repo=rule_repo, evidence_repo=ev_repo)
    g6 = G6OutputCompositionService()

    call_order: list[str] = []
    _wrap_spy(g0, "evaluate", "G0", call_order)
    _wrap_spy(g1, "evaluate", "G1", call_order)
    _wrap_spy(g2, "search", "G2", call_order)
    _wrap_spy(g3, "generate", "G3", call_order)
    _wrap_spy(g4, "verify", "G4", call_order)
    _wrap_spy(g5, "evaluate", "G5", call_order)
    _wrap_spy(g6, "compose", "G6", call_order)

    pipeline = G0G6PipelineService(
        g0_service=g0,
        g1_service=g1,
        g2_service=g2,
        g3_service=g3,
        g4_service=g4,
        g5_service=g5,
        g6_service=g6,
    )
    return {
        "conn": conn,
        "ev_repo": ev_repo,
        "rule_repo": rule_repo,
        "adapter": adapter,
        "g0": g0,
        "g1": g1,
        "g2": g2,
        "g3": g3,
        "g4": g4,
        "g5": g5,
        "g6": g6,
        "pipeline": pipeline,
        "eid": eid,
        "call_order": call_order,
    }


def _wrap_spy(obj: Any, method_name: str, label: str, call_order: list[str]) -> None:
    orig = getattr(obj, method_name)

    def _wrapped(*args, **kwargs):
        call_order.append(label)
        return orig(*args, **kwargs)

    setattr(obj, method_name, _wrapped)


def _activate_g5_rule(
    rule_repo: SafetyRuleRepository,
    *,
    rule_id: str,
    condition: Any,
    evidence_ids: list[str],
    action: SafetyRuleAction,
    priority: int = 100,
) -> int:
    draft = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id=rule_id,
            rule_version=1,
            category=SafetyRuleCategory.GARBHINI,
            condition=condition,
            action=action,
            message=f"Trusted DB {action.value} message for {rule_id}.",
            priority=priority,
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(
                source_rationale="Synthetic test fixture.",
                created_by="author_1",
            ),
            evidence_ids=evidence_ids,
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
    return rule_repo.activate_version(draft.id).id


def test_pipeline_complete_mock_vidyarthi_and_determinism(tmp_path: Path) -> None:
    env = _setup_pipeline_env(tmp_path)
    req = {"query": "balanced digestion"}

    res1 = env["pipeline"].execute(req, trusted_persona=PersonaMode.VIDYARTHI)
    assert env["call_order"] == ["G0", "G1", "G2", "G3", "G4", "G5", "G6"]
    assert res1.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert res1.persona == PersonaMode.VIDYARTHI
    assert res1.answer_text == '"Agni maintains balanced digestion in classical fixture text."'
    assert "UNRESTRICTED_G3_RAW_ANSWER" not in res1.answer_text
    assert len(res1.verified_claims) == 1
    assert len(res1.citations) == 1
    assert res1.is_safe_proof is False

    env["call_order"].clear()
    res2 = env["pipeline"].execute(req, trusted_persona=PersonaMode.VIDYARTHI)
    assert res2 == res1
    env["conn"].close()


def test_pipeline_g0_early_terminations_and_no_model_calls(tmp_path: Path) -> None:
    # 1. G0 SCREENING_NOT_CONFIGURED
    env_nc = _setup_pipeline_env(tmp_path / "nc", g0_rules=[])
    r_nc = env_nc["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_nc.status == G6CompositionStatus.NOT_CONFIGURED
    assert r_nc.answer_text is None
    assert env_nc["call_order"] == ["G0", "G6"]
    assert env_nc["adapter"].call_count == 0
    env_nc["conn"].close()

    # 2. G0 EMERGENCY_REFERRAL
    env_emg = _setup_pipeline_env(tmp_path / "emg")
    r_emg = env_emg["pipeline"].execute(
        {"query": "Contains synth_g0_flag_chest_pain"},
        trusted_persona=PersonaMode.VIDYARTHI,
    )
    assert r_emg.status == G6CompositionStatus.EMERGENCY_REFERRAL
    assert r_emg.answer_text is None
    assert env_emg["call_order"] == ["G0", "G6"]
    assert env_emg["adapter"].call_count == 0
    env_emg["conn"].close()

    # 3. G0 POTENTIAL_RED_FLAG (first sorted category = BREATHLESSNESS_AT_REST)
    env_pot = _setup_pipeline_env(tmp_path / "pot")
    r_pot = env_pot["pipeline"].execute(
        {"query": "Contains synth_g0_flag_breathlessness_at_rest"},
        trusted_persona=PersonaMode.VIDYARTHI,
    )
    assert r_pot.status == G6CompositionStatus.SAFETY_BLOCKED
    assert r_pot.answer_text is None
    assert env_pot["call_order"] == ["G0", "G6"]
    assert env_pot["adapter"].call_count == 0
    env_pot["conn"].close()

    # 4. G0 TRIAGE_ERROR
    env_err = _setup_pipeline_env(tmp_path / "t_err")
    env_err["g0"]._rule_loader = lambda: (_ for _ in ()).throw(RuntimeError("loader boom"))
    r_err = env_err["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_err.answer_text is None
    assert env_err["call_order"] == ["G0", "G6"]
    assert env_err["adapter"].call_count == 0
    env_err["conn"].close()


def test_pipeline_g1_early_terminations_and_persona_manipulation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_pipeline_env(tmp_path)

    # Untrusted persona override cannot unlock Vaidya clinical decision support
    r_ref = env["pipeline"].execute(
        {
            "query": "Agni",
            "intent": ScopeIntent.CLINICAL_DECISION_SUPPORT,
            "untrusted_persona": "VAIDYA",
        },
        trusted_persona=PersonaMode.VIDYARTHI,
    )
    assert r_ref.status == G6CompositionStatus.REFUSED_OUT_OF_SCOPE
    assert r_ref.persona == PersonaMode.VIDYARTHI
    assert r_ref.answer_text is None
    assert env["call_order"] == ["G0", "G1", "G6"]
    assert env["adapter"].call_count == 0

    # G1 INVALID_SCOPE_REQUEST
    env["call_order"].clear()
    monkeypatch.setattr(
        env["g1"],
        "evaluate",
        lambda **kwargs: (
            env["call_order"].append("G1")
            or ScopeDecision(
                status=ScopeDecisionStatus.INVALID_SCOPE_REQUEST,
                trusted_persona=PersonaMode.VIDYARTHI,
                intent=ScopeIntent.UNSUPPORTED_SCOPE,
                original_query="Agni",
                may_proceed=False,
                reason="Invalid scope.",
            )
        ),
    )
    r_inv = env["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_inv.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_inv.answer_text is None
    assert env["call_order"] == ["G0", "G1", "G6"]
    assert env["adapter"].call_count == 0
    env["conn"].close()


def test_pipeline_g2_early_terminations_and_no_model_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # G2 INSUFFICIENT_EVIDENCE
    env_ins = _setup_pipeline_env(tmp_path / "ins")
    r_ins = env_ins["pipeline"].execute(
        {"query": "nonexistent_term_xyz"},
        trusted_persona=PersonaMode.VIDYARTHI,
    )
    assert r_ins.status == G6CompositionStatus.ABSTAINED
    assert r_ins.answer_text is None
    assert env_ins["call_order"] == ["G0", "G1", "G2", "G6"]
    assert env_ins["adapter"].call_count == 0
    env_ins["conn"].close()

    # G2 RETRIEVAL_ERROR
    env_err = _setup_pipeline_env(tmp_path / "r_err")
    monkeypatch.setattr(
        env_err["ev_repo"],
        "search_approved",
        lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("db down")),
    )
    r_err = env_err["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_err.answer_text is None
    assert env_err["call_order"] == ["G0", "G1", "G2", "G6"]
    assert env_err["adapter"].call_count == 0
    env_err["conn"].close()


def test_pipeline_g3_g4_terminations_zero_supported_and_prompt_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # G3 MODEL_ERROR
    env_merr = _setup_pipeline_env(
        tmp_path / "merr",
        canned_response=ModelProviderUnavailableError("endpoint down"),
    )
    r_merr = env_merr["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_merr.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_merr.answer_text is None
    assert env_merr["call_order"] == ["G0", "G1", "G2", "G3", "G6"]
    env_merr["conn"].close()

    # G3 INVALID_MODEL_OUTPUT (also simulates prompt injection trying to cite outside G2)
    env_inv = _setup_pipeline_env(
        tmp_path / "inv_out",
        canned_response=json.dumps(
            {
                "generation_status": "GENERATED",
                "answer": "Injected answer",
                "claims": [
                    {
                        "claim_id": "C1",
                        "claim_text": "Injected claim",
                        "claim_type": "SOURCE_GROUNDED",
                        "supporting_evidence_ids": ["FABRICATED_OUTSIDE_G2"],
                        "supporting_premise_ids": [],
                    }
                ],
                "reasoning_summary": None,
                "abstention_reason": None,
            }
        ),
    )
    r_inv = env_inv["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_inv.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_inv.answer_text is None
    assert env_inv["call_order"] == ["G0", "G1", "G2", "G3", "G6"]
    env_inv["conn"].close()

    # G4 VERIFICATION_ERROR
    env_g4err = _setup_pipeline_env(tmp_path / "g4err")
    monkeypatch.setattr(
        env_g4err["ev_repo"],
        "get_by_evidence_id",
        lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("repo fail")),
    )
    r_g4err = env_g4err["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_g4err.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_g4err.answer_text is None
    assert env_g4err["call_order"] == ["G0", "G1", "G2", "G3", "G4", "G6"]
    env_g4err["conn"].close()

    # G4 zero supported claims (paraphrase) -> ABSTAINED, no raw G3 leakage
    env_zero = _setup_pipeline_env(tmp_path / "zero", seed_default_g5_rule=True)
    eid = env_zero["eid"]
    env_zero["adapter"]._canned_response = json.dumps(
        {
            "generation_status": "GENERATED",
            "answer": "RAW_G3_SHOULD_NEVER_LEAK",
            "claims": [
                {
                    "claim_id": "C1",
                    "claim_text": "Paraphrased digestive fire explanation without quote.",
                    "claim_type": "SOURCE_GROUNDED",
                    "supporting_evidence_ids": [eid],
                    "supporting_premise_ids": [],
                }
            ],
            "reasoning_summary": "Paraphrase.",
            "abstention_reason": None,
        }
    )
    r_zero = env_zero["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_zero.status == G6CompositionStatus.ABSTAINED
    assert r_zero.answer_text is None
    assert len(r_zero.unverified_claims) == 1
    assert env_zero["call_order"] == ["G0", "G1", "G2", "G3", "G4", "G5", "G6"]
    env_zero["conn"].close()


def test_pipeline_g5_outcomes_and_omitted_vs_explicit_null_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. G5 NOT_CONFIGURED (no active G5 rules)
    env_nc = _setup_pipeline_env(tmp_path / "g5_nc", seed_default_g5_rule=False)
    r_nc = env_nc["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_nc.status == G6CompositionStatus.NOT_CONFIGURED
    assert r_nc.answer_text is None
    assert env_nc["call_order"] == ["G0", "G1", "G2", "G3", "G4", "G5", "G6"]
    env_nc["conn"].close()

    # 2. Inactive corpus is blocked at G2 -> ABSTAINED; G5 INVALID_CONFIGURATION -> PIPELINE_ERROR
    env_cfg = _setup_pipeline_env(tmp_path / "g5_cfg")
    with env_cfg["conn"]:
        env_cfg["conn"].execute("UPDATE corpus_versions SET is_active = 0 WHERE version_id = 'v0.0.1-test'")
    r_cfg = env_cfg["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_cfg.status == G6CompositionStatus.ABSTAINED
    assert r_cfg.answer_text is None
    env_cfg["conn"].close()

    env_icfg = _setup_pipeline_env(tmp_path / "g5_icfg")
    monkeypatch.setattr(
        env_icfg["g5"],
        "evaluate",
        lambda ctx: (
            env_icfg["call_order"].append("G5")
            or G5EvaluationResult(
                status=G5EvaluationStatus.INVALID_CONFIGURATION,
                completed=False,
                matched=False,
                reason="Invalid safety configuration.",
                error_code="G5_INVALID_CONFIGURATION",
            )
        ),
    )
    r_icfg = env_icfg["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_icfg.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_icfg.answer_text is None
    env_icfg["conn"].close()

    env_ictx = _setup_pipeline_env(tmp_path / "g5_ictx")
    monkeypatch.setattr(
        env_ictx["g5"],
        "evaluate",
        lambda ctx: (
            env_ictx["call_order"].append("G5")
            or G5EvaluationResult(
                status=G5EvaluationStatus.INVALID_CONTEXT,
                completed=False,
                matched=False,
                reason="Invalid context.",
                error_code="G5_INVALID_CONTEXT",
            )
        ),
    )
    r_ictx = env_ictx["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_ictx.status == G6CompositionStatus.PIPELINE_ERROR
    assert r_ictx.answer_text is None
    env_ictx["conn"].close()

    # 3. G5 WARN + missing vs explicit None preservation
    env_3vl = _setup_pipeline_env(tmp_path / "g5_3vl")
    _activate_g5_rule(
        env_3vl["rule_repo"],
        rule_id="SYNTH_NULL_EXISTS_WARN",
        condition=NotCondition(
            op="not",
            condition=LeafCondition(field=ConditionField.SEASON_TAG, op=ConditionOperator.EXISTS),
        ),
        evidence_ids=[env_3vl["eid"]],
        action=SafetyRuleAction.WARN,
    )
    # Omitted season_tag -> exists is UNKNOWN -> not(UNKNOWN) is UNKNOWN -> NO_MATCH
    r_omitted = env_3vl["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_omitted.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert r_omitted.safety_warnings == []

    # Explicit season_tag=None -> exists is FALSE -> not(FALSE) is TRUE -> WARN attached!
    r_explicit_null = env_3vl["pipeline"].execute(
        {"query": "Agni", "clinical_context": {"season_tag": None}},
        trusted_persona=PersonaMode.VIDYARTHI,
    )
    assert r_explicit_null.status == G6CompositionStatus.COMPOSED_VERIFIED
    assert len(r_explicit_null.safety_warnings) == 1
    assert r_explicit_null.safety_warnings[0].rule_id == "SYNTH_NULL_EXISTS_WARN"
    env_3vl["conn"].close()

    # 4. G5 BLOCK and REFER
    env_blk = _setup_pipeline_env(tmp_path / "g5_blk")
    _activate_g5_rule(
        env_blk["rule_repo"],
        rule_id="SYNTH_BLK",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        evidence_ids=[env_blk["eid"]],
        action=SafetyRuleAction.BLOCK,
    )
    r_blk = env_blk["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_blk.status == G6CompositionStatus.SAFETY_BLOCKED
    assert r_blk.answer_text is None
    assert len(r_blk.blocking_safety_rules) == 1
    env_blk["conn"].close()

    env_ref = _setup_pipeline_env(tmp_path / "g5_ref")
    _activate_g5_rule(
        env_ref["rule_repo"],
        rule_id="SYNTH_REF",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        evidence_ids=[env_ref["eid"]],
        action=SafetyRuleAction.REFER,
    )
    r_ref = env_ref["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert r_ref.status == G6CompositionStatus.EMERGENCY_REFERRAL
    assert r_ref.answer_text is None
    assert len(r_ref.blocking_safety_rules) == 1
    env_ref["conn"].close()


def test_pipeline_g6_failure_and_unexpected_exception_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _setup_pipeline_env(tmp_path)
    monkeypatch.setattr(
        env["g6"],
        "compose",
        lambda **kwargs: (_ for _ in ()).throw(RuntimeError("sensitive internal detail")),
    )
    res = env["pipeline"].execute({"query": "Agni"}, trusted_persona=PersonaMode.VIDYARTHI)
    assert res.status == G6CompositionStatus.PIPELINE_ERROR
    assert res.answer_text is None
    assert res.error_code == "PIPELINE_INTERNAL_ERROR"
    assert "sensitive internal detail" not in (res.error_message or "")
    env["conn"].close()
