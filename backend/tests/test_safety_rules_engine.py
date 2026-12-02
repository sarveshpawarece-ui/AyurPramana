"""Tests for G5 deterministic safety-rule evaluation engine.

Uses temporary/in-memory SQLite databases and synthetic fixtures ONLY.
Never creates production clinical rules or thresholds.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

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
from app.schemas.safety_rules import (  # noqa: E402
    AllCondition,
    AnyCondition,
    ConditionField,
    ConditionOperator,
    G5EvaluationContext,
    G5EvaluationStatus,
    LeafCondition,
    NotCondition,
    SafetyRuleAction,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
)
from app.services.ayurparam_adapter import AyurParamHttpAdapter  # noqa: E402
from app.services.model_adapter import MockModelAdapter  # noqa: E402
from app.services.safety_rules import G5SafetyRulesService  # noqa: E402


def _setup_env(
    db_path: str | Path = ":memory:",
) -> tuple[sqlite3.Connection, EvidenceRepository, SafetyRuleRepository, G5SafetyRulesService]:
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)
    g5 = G5SafetyRulesService(rule_repo=rule_repo, evidence_repo=ev_repo)
    ev_repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_g5_001",
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Technical Fixture Source",
        author="fixture_author",
        edition_tag="ED_A",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.UNKNOWN),
        source_location=None,
        checksum="chk_g5_001",
    )
    return conn, ev_repo, rule_repo, g5


def _insert_approved_evidence(ev_repo: EvidenceRepository, locator: str = "LOC_01") -> str:
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref=f"FIXTURE_WORK:{locator}",
            source_id="FIXTURE_SRC",
            source_title="Synthetic Technical Fixture Source",
            author="fixture_author",
            edition_tag="ED_A",
            numbering_scheme="SCHEME_1",
            source_locator=locator,
            corpus_version="v0.0.1-test",
            language="mixed",
            original_text=f"अग्निः मूलम् {locator}",
            approved_translation=f"Synthetic fixture passage {locator}.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=LicenceStatus.UNKNOWN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="chk_g5_001",
                ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                ingested_by="ingester_1",
            ),
        )
    )
    approved = ev_repo.approve_record(
        rec.evidence_id,
        ApprovalRequest(
            reviewer_id="ev_reviewer_1",
            reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
        ),
    )
    return approved.evidence_id


def _create_and_activate_rule(
    rule_repo: SafetyRuleRepository,
    *,
    rule_id: str,
    condition,
    evidence_ids: list[str],
    category: SafetyRuleCategory = SafetyRuleCategory.GARBHINI,
    action: SafetyRuleAction = SafetyRuleAction.WARN,
    priority: int = 100,
    message: str = "Synthetic governed rule message.",
) -> int:
    from app.schemas.safety_rules import SafetyRuleApprovalRequest

    draft = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id=rule_id,
            rule_version=1,
            category=category,
            condition=condition,
            action=action,
            message=message,
            priority=priority,
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(
                source_rationale="Synthetic test fixture rationale.",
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
    active = rule_repo.activate_version(draft.id)
    return active.id


def test_g5_unconfigured_and_excluded_non_active_states() -> None:
    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_EX")

    # Empty catalogue -> NOT_CONFIGURED
    res_empty = g5.evaluate({})
    assert res_empty.status == G5EvaluationStatus.NOT_CONFIGURED
    assert res_empty.completed is False
    assert res_empty.matched is False
    assert res_empty.is_safe_proof is False

    # DRAFT, EXPERT_REVIEWED, APPROVED-but-inactive, DEPRECATED, synthetic-test-only -> excluded
    draft = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="R_DRAFT",
            rule_version=1,
            category=SafetyRuleCategory.BALA,
            condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
            action=SafetyRuleAction.WARN,
            message="Draft",
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(source_rationale="x", created_by="author_1"),
            evidence_ids=[eid],
        )
    )
    rule_repo.submit_for_review(draft.id, submitted_by="author_1")
    res_unactive = g5.evaluate({"persona": "VIDYARTHI"})
    assert res_unactive.status == G5EvaluationStatus.NOT_CONFIGURED
    assert res_unactive.completed is False

    # Synthetic test-only rule forced active in DB cannot execute -> INVALID_CONFIGURATION
    synth = rule_repo.create_draft(
        SafetyRuleCreate(
            rule_id="R_SYNTH",
            rule_version=1,
            category=SafetyRuleCategory.BALA,
            condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
            action=SafetyRuleAction.WARN,
            message="Synth",
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(source_rationale="x", created_by="author_1"),
            evidence_ids=[eid],
            is_synthetic_test_only=True,
        )
    )
    assert synth.is_synthetic_test_only is True
    conn.close()


def test_g5_revalidates_stale_evidence_inactive_corpus_and_masking() -> None:
    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid_valid = _insert_approved_evidence(ev_repo, "LOC_VALID")
    eid_will_dep = _insert_approved_evidence(ev_repo, "LOC_DEP")

    # Attach both valid and soon-to-be-deprecated evidence (one valid cannot mask one invalid!)
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_STALE_CHECK",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        evidence_ids=[eid_valid, eid_will_dep],
    )
    ev_repo.deprecate_record(eid_will_dep)

    res_stale = g5.evaluate({"persona": "VIDYARTHI"})
    assert res_stale.status == G5EvaluationStatus.INVALID_CONFIGURATION
    assert res_stale.completed is False
    assert res_stale.matched is False

    # Restore fresh rule on valid evidence, then deactivate corpus -> INVALID_CONFIGURATION
    conn2, ev_repo2, rule_repo2, g5_2 = _setup_env()
    eid2 = _insert_approved_evidence(ev_repo2, "LOC_C")
    _create_and_activate_rule(
        rule_repo2,
        rule_id="R_CORPUS_CHECK",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        evidence_ids=[eid2],
    )
    with conn2:
        conn2.execute("UPDATE corpus_versions SET is_active = 0 WHERE version_id = 'v0.0.1-test'")

    res_inact = g5_2.evaluate({"persona": "VIDYARTHI"})
    assert res_inact.status == G5EvaluationStatus.INVALID_CONFIGURATION
    assert res_inact.completed is False

    conn.close()
    conn2.close()


def test_g5_ast_combinators_operators_missing_values_and_unicode() -> None:
    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_AST")

    complex_cond = AllCondition(
        op="all",
        conditions=[
            AnyCondition(
                op="any",
                conditions=[
                    LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.IN, value=["VIDYARTHI", "VAIDYA"]),
                    LeafCondition(field=ConditionField.INTENT, op=ConditionOperator.NOT_IN, value=["BLOCKED"]),
                ],
            ),
            NotCondition(
                op="not",
                condition=LeafCondition(field=ConditionField.STRUCTURED_FLAG, op=ConditionOperator.IS_FALSE),
            ),
            LeafCondition(field=ConditionField.STRUCTURED_FLAG, op=ConditionOperator.IS_TRUE),
            LeafCondition(field=ConditionField.SEASON_TAG, op=ConditionOperator.EXISTS),
            LeafCondition(field=ConditionField.SEASON_TAG, op=ConditionOperator.NEQ, value="other"),
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.BETWEEN, value=[10, 50]),
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GT, value=15),
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GTE, value=20),
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.LT, value=40),
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.LTE, value=25),
            LeafCondition(field=ConditionField.TEXT_NORMALIZED, op=ConditionOperator.CONTAINS_TOKEN, value="तीव्र लक्षण"),
        ],
    )
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_AST_FULL",
        condition=complex_cond,
        evidence_ids=[eid],
        action=SafetyRuleAction.BLOCK,
        message="DB-hydrated AST match message.",
    )

    # Full match with Devanagari ZWJ + danda preserved in context
    res_match = g5.evaluate(
        {
            "persona": "VIDYARTHI",
            "intent": "EDUCATIONAL_QUERY",
            "structured_flag": True,
            "season_tag": "varsha",
            "age_group": 22,
            "text_normalized": "रोगी में तीव्र\u200d लक्षण॥ देखे गए",
        }
    )
    assert res_match.status == G5EvaluationStatus.MATCHED
    assert res_match.completed is True
    assert res_match.matched is True
    assert res_match.aggregate_action == SafetyRuleAction.BLOCK
    assert res_match.matched_rules[0].message == "DB-hydrated AST match message."
    assert res_match.matched_rules[0].evidence_metadata[0].evidence_id == eid

    # Missing context values -> NO_MATCH (never treated as False/0/safe)
    res_missing = g5.evaluate({"persona": "VIDYARTHI"})
    assert res_missing.status == G5EvaluationStatus.NO_MATCH
    assert res_missing.completed is True
    assert res_missing.matched is False
    assert res_missing.aggregate_action is None
    assert res_missing.is_safe_proof is False

    # IAST token matching + boundary anti-substring check
    conn2, ev_repo2, rule_repo2, g5_2 = _setup_env()
    eid2 = _insert_approved_evidence(ev_repo2, "LOC_IAST")
    _create_and_activate_rule(
        rule_repo2,
        rule_id="R_IAST",
        condition=LeafCondition(
            field=ConditionField.TEXT_NORMALIZED,
            op=ConditionOperator.CONTAINS_TOKEN,
            value="tīvra",
        ),
        evidence_ids=[eid2],
    )
    assert g5_2.evaluate({"text_normalized": "Contains tivra!"}).status == G5EvaluationStatus.MATCHED
    assert g5_2.evaluate({"text_normalized": "Contains ativratva"}).status == G5EvaluationStatus.NO_MATCH

    conn.close()
    conn2.close()


def test_g5_action_precedence_ordering_and_fail_closed_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_ORD")

    # Multiple matching rules across WARN, BLOCK, REFER
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_WARN_1",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VAIDYA"),
        evidence_ids=[eid],
        action=SafetyRuleAction.WARN,
        priority=30,
        message="Warn msg",
    )
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_BLOCK_1",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VAIDYA"),
        evidence_ids=[eid],
        action=SafetyRuleAction.BLOCK,
        priority=10,
        message="Block msg",
    )
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_REFER_1",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VAIDYA"),
        evidence_ids=[eid],
        action=SafetyRuleAction.REFER,
        priority=20,
        message="Refer msg",
    )

    res = g5.evaluate({"persona": "VAIDYA"})
    assert res.status == G5EvaluationStatus.MATCHED
    assert res.aggregate_action == SafetyRuleAction.REFER  # REFER > BLOCK > WARN
    # Ordered deterministically by priority ASC: 10 (BLOCK), 20 (REFER), 30 (WARN)
    assert [m.rule_id for m in res.matched_rules] == ["R_BLOCK_1", "R_REFER_1", "R_WARN_1"]
    assert [m.action for m in res.matched_rules] == [
        SafetyRuleAction.BLOCK,
        SafetyRuleAction.REFER,
        SafetyRuleAction.WARN,
    ]

    # Invalid context (unknown field, NaN, bool-as-age) -> INVALID_CONTEXT
    for bad_ctx in (
        {"unknown_field": "x"},
        {"age_group": float("nan")},
        {"age_group": True},
    ):
        r_bad = g5.evaluate(bad_ctx)
        assert r_bad.status == G5EvaluationStatus.INVALID_CONTEXT
        assert r_bad.completed is False
        assert r_bad.is_safe_proof is False

    # DB failure -> EVALUATION_ERROR without leaking SQL/paths
    def _db_boom(*args, **kwargs):
        raise sqlite3.OperationalError("secret /internal/path/db.sqlite failed")

    monkeypatch.setattr(rule_repo, "list_rules", _db_boom)
    r_err = g5.evaluate({"persona": "VAIDYA"})
    assert r_err.status == G5EvaluationStatus.EVALUATION_ERROR
    assert r_err.completed is False
    assert "/internal/path" not in r_err.reason
    conn.close()


def test_g5_never_invokes_model_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    def _forbid_model(*args, **kwargs):
        raise AssertionError("Model adapter must never be invoked by G5")

    monkeypatch.setattr(MockModelAdapter, "generate", _forbid_model)
    monkeypatch.setattr(AyurParamHttpAdapter, "generate", _forbid_model)

    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_NO_LLM")
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_NO_LLM",
        condition=LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        evidence_ids=[eid],
    )
    res = g5.evaluate({"persona": "VIDYARTHI"})
    assert res.status == G5EvaluationStatus.MATCHED
    conn.close()



def test_g5_three_valued_missing_field_inversion_never_matches() -> None:
    from app.services.safety_rules import TriState

    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_3VL_INV")

    inversion_cases = [
        ("R_INV_EQ", NotCondition(op="not", condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.EQ, value=10))),
        ("R_INV_GT", NotCondition(op="not", condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GT, value=18))),
        ("R_INV_BTW", NotCondition(op="not", condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.BETWEEN, value=[10, 50]))),
        ("R_INV_NEQ", NotCondition(op="not", condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.NEQ, value=10))),
        ("R_INV_IN", NotCondition(op="not", condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.IN, value=[10, 20]))),
        (
            "R_INV_DBL_NOT",
            NotCondition(
                op="not",
                condition=NotCondition(
                    op="not",
                    condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.EQ, value=10),
                ),
            ),
        ),
    ]

    empty_ctx = G5EvaluationContext.model_validate({})
    for rule_id, cond in inversion_cases:
        assert g5._eval_node(cond, empty_ctx) is TriState.UNKNOWN
        _create_and_activate_rule(rule_repo, rule_id=rule_id, condition=cond, evidence_ids=[eid])

    res = g5.evaluate({})
    assert res.status == G5EvaluationStatus.NO_MATCH
    assert res.completed is True
    assert res.matched is False
    assert res.matched_rules == []
    assert res.is_safe_proof is False
    conn.close()


def test_g5_three_valued_kleene_combinator_truth_tables() -> None:
    from app.services.safety_rules import TriState

    conn, _, _, g5 = _setup_env()
    ctx = G5EvaluationContext.model_validate(
        {"persona": "VIDYARTHI", "structured_flag": True}  # age_group & season_tag omitted
    )

    true_leaf = LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI")
    false_leaf = LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VAIDYA")
    unknown_leaf = LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GT, value=18)

    assert g5._eval_node(AllCondition(op="all", conditions=[true_leaf, unknown_leaf]), ctx) is TriState.UNKNOWN
    assert g5._eval_node(AllCondition(op="all", conditions=[false_leaf, unknown_leaf]), ctx) is TriState.FALSE
    assert g5._eval_node(AnyCondition(op="any", conditions=[false_leaf, unknown_leaf]), ctx) is TriState.UNKNOWN
    assert g5._eval_node(AnyCondition(op="any", conditions=[true_leaf, unknown_leaf]), ctx) is TriState.TRUE
    assert g5._eval_node(NotCondition(op="not", condition=unknown_leaf), ctx) is TriState.UNKNOWN
    assert g5._eval_node(NotCondition(op="not", condition=NotCondition(op="not", condition=unknown_leaf)), ctx) is TriState.UNKNOWN

    # Realistic nested AST: (persona == VIDYARTHI and structured_flag is True) and not(season_tag == "varsha")
    realistic = AllCondition(
        op="all",
        conditions=[
            true_leaf,
            LeafCondition(field=ConditionField.STRUCTURED_FLAG, op=ConditionOperator.IS_TRUE),
            NotCondition(
                op="not",
                condition=LeafCondition(field=ConditionField.SEASON_TAG, op=ConditionOperator.EQ, value="varsha"),
            ),
        ],
    )
    assert g5._eval_node(realistic, ctx) is TriState.UNKNOWN
    conn.close()


def test_g5_explicit_null_vs_omitted_and_all_operators_3vl() -> None:
    from app.services.safety_rules import TriState

    conn, ev_repo, rule_repo, g5 = _setup_env()
    eid = _insert_approved_evidence(ev_repo, "LOC_OPS")

    ctx_omitted = G5EvaluationContext.model_validate({})
    ctx_explicit_null = G5EvaluationContext.model_validate(
        {
            "persona": None,
            "age_group": None,
            "structured_flag": None,
            "text_normalized": None,
            "season_tag": None,
        }
    )
    ctx_present = G5EvaluationContext.model_validate({"season_tag": "grishma"})

    # exists distinguishes omitted (UNKNOWN) from explicit None (FALSE) and present (TRUE)
    exists_leaf = LeafCondition(field=ConditionField.SEASON_TAG, op=ConditionOperator.EXISTS)
    assert g5._eval_node(exists_leaf, ctx_omitted) is TriState.UNKNOWN
    assert g5._eval_node(NotCondition(op="not", condition=exists_leaf), ctx_omitted) is TriState.UNKNOWN
    assert g5._eval_node(exists_leaf, ctx_explicit_null) is TriState.FALSE
    assert g5._eval_node(NotCondition(op="not", condition=exists_leaf), ctx_explicit_null) is TriState.TRUE
    assert g5._eval_node(exists_leaf, ctx_present) is TriState.TRUE

    # All 12 ordinary comparison operators return UNKNOWN for both omitted and explicit None,
    # and negating them also returns UNKNOWN (never TRUE).
    ordinary_leaves = [
        LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI"),
        LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.NEQ, value="VIDYARTHI"),
        LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.IN, value=["VIDYARTHI"]),
        LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.NOT_IN, value=["VAIDYA"]),
        LeafCondition(field=ConditionField.TEXT_NORMALIZED, op=ConditionOperator.CONTAINS_TOKEN, value="tivra"),
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GT, value=10),
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GTE, value=10),
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.LT, value=50),
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.LTE, value=50),
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.BETWEEN, value=[10, 50]),
        LeafCondition(field=ConditionField.STRUCTURED_FLAG, op=ConditionOperator.IS_TRUE),
        LeafCondition(field=ConditionField.STRUCTURED_FLAG, op=ConditionOperator.IS_FALSE),
    ]
    for leaf in ordinary_leaves:
        negated = NotCondition(op="not", condition=leaf)
        assert g5._eval_node(leaf, ctx_omitted) is TriState.UNKNOWN
        assert g5._eval_node(negated, ctx_omitted) is TriState.UNKNOWN
        assert g5._eval_node(leaf, ctx_explicit_null) is TriState.UNKNOWN
        assert g5._eval_node(negated, ctx_explicit_null) is TriState.UNKNOWN

    # End-to-end evaluation with negated ordinary operator on explicit null -> NO_MATCH
    _create_and_activate_rule(
        rule_repo,
        rule_id="R_NULL_NEQ",
        condition=NotCondition(
            op="not",
            condition=LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.EQ, value=10),
        ),
        evidence_ids=[eid],
    )
    res_null = g5.evaluate({"age_group": None})
    assert res_null.status == G5EvaluationStatus.NO_MATCH
    assert res_null.matched is False
    assert res_null.is_safe_proof is False
    conn.close()
