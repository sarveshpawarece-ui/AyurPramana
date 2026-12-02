"""Tests for schema version 2 migration, G5 safety-rule contracts, and governance.

Uses temporary/in-memory databases and synthetic technical fixtures ONLY.
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

import app.db.schema as db_schema  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import (  # noqa: E402
    _DDL_V1,
    SCHEMA_VERSION,
    UnsupportedSchemaVersionError,
    get_schema_version,
    init_db,
)
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.repositories.safety_rule_repo import (  # noqa: E402
    DuplicateSafetyRuleError,
    SafetyRuleGovernanceError,
    SafetyRuleRepository,
)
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
    ConditionField,
    ConditionOperator,
    LeafCondition,
    NotCondition,
    SafetyRuleAction,
    SafetyRuleApprovalRequest,
    SafetyRuleApprovalStatus,
    SafetyRuleCategory,
    SafetyRuleCreate,
    SafetyRuleProvenance,
)


def _setup_v2_env(
    db_path: str | Path = ":memory:",
) -> tuple[sqlite3.Connection, EvidenceRepository, SafetyRuleRepository]:
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    rule_repo = SafetyRuleRepository(conn)
    ev_repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_fixture_001",
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_corpus_version(
        version_id="v0.0.2-inactive",
        manifest_hash="hash_fixture_002",
        is_active=False,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Technical Fixture Source",
        author="fixture_author",
        edition_tag="ED_A",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="chk_fixture_001",
    )
    ev_repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Technical Fixture Source",
        author="fixture_author",
        edition_tag="ED_B",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="chk_fixture_002",
    )
    return conn, ev_repo, rule_repo


def _insert_evidence(
    ev_repo: EvidenceRepository,
    locator: str,
    *,
    edition_tag: str = "ED_A",
    corpus_version: str = "v0.0.1-test",
    tier: EvidenceTier = EvidenceTier.T1,
    approve: bool = True,
    deprecate: bool = False,
) -> str:
    premises = []
    if tier == EvidenceTier.T5:
        premises = ["FIXTURE_SRC__ED_A__SCHEME_1__PREMISE__v0.0.1-test"]
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref=f"FIXTURE_WORK:{locator}",
            source_id="FIXTURE_SRC",
            source_title="Synthetic Technical Fixture Source",
            author="fixture_author",
            edition_tag=edition_tag,
            numbering_scheme="SCHEME_1",
            source_locator=locator,
            corpus_version=corpus_version,
            language="mixed",
            original_text=f"अग्निः मूलम् {locator}",
            approved_translation=f"Synthetic fixture passage {locator}.",
            evidence_tier=tier,
            licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="chk_fixture_001",
                ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                ingested_by="ingester_1",
            ),
            supporting_premise_ids=premises,
        )
    )
    if approve:
        rec = ev_repo.approve_record(
            rec.evidence_id,
            ApprovalRequest(
                reviewer_id="ev_reviewer_1",
                reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
            ),
        )
    if deprecate:
        rec = ev_repo.deprecate_record(rec.evidence_id)
    return rec.evidence_id


def _make_rule_create(
    *,
    rule_id: str = "SYNTH_G5_01",
    rule_version: int = 1,
    supersedes_rule_pk: int | None = None,
    category: SafetyRuleCategory = SafetyRuleCategory.GARBHINI,
    action: SafetyRuleAction = SafetyRuleAction.WARN,
    edition_tag: str = "ED_A",
    corpus_version: str = "v0.0.1-test",
    evidence_ids: list[str] | None = None,
    is_synthetic_test_only: bool = False,
) -> SafetyRuleCreate:
    return SafetyRuleCreate(
        rule_id=rule_id,
        rule_version=rule_version,
        supersedes_rule_pk=supersedes_rule_pk,
        category=category,
        condition=AllCondition(
            op="all",
            conditions=[
                LeafCondition(
                    field=ConditionField.CLINICAL_CONTEXT_TAG,
                    op=ConditionOperator.EQ,
                    value="synthetic_tag",
                )
            ],
        ),
        action=action,
        message="Synthetic test-only governance message.",
        priority=10,
        edition_tag=edition_tag,
        corpus_version=corpus_version,
        author_id="author_1",
        provenance=SafetyRuleProvenance(
            source_rationale="Synthetic test fixture rationale.",
            created_by="author_1",
        ),
        evidence_ids=evidence_ids or [],
        is_synthetic_test_only=is_synthetic_test_only,
    )


def test_fresh_v2_database_and_future_version_guard(tmp_path: Path) -> None:
    db_file = tmp_path / "fresh_v2.db"
    conn = get_connection(db_file)
    assert init_db(conn) == SCHEMA_VERSION
    assert SCHEMA_VERSION >= 2
    assert get_schema_version(conn) == SCHEMA_VERSION
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1

    tables = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    assert {"safety_rules", "safety_rule_evidence", "evidence_records", "evidence_fts"}.issubset(tables)

    with conn:
        conn.execute("UPDATE schema_meta SET value = '99' WHERE key = 'schema_version'")
    with pytest.raises(UnsupportedSchemaVersionError):
        init_db(conn)
    conn.close()


def test_v1_to_v2_migration_preserves_evidence_and_fts5_triggers(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_v1.db"
    conn = get_connection(db_file)
    conn.executescript(_DDL_V1)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '1')")
    ev_repo = EvidenceRepository(conn)
    ev_repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_v1",
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Source",
        author="fixture_author",
        edition_tag="ED_A",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="chk_v1",
    )
    eid = _insert_evidence(ev_repo, "V1_LOC_01", approve=True)

    # Upgrade v1 -> latest schema
    assert get_schema_version(conn) == 1
    assert init_db(conn) == SCHEMA_VERSION
    assert get_schema_version(conn) == SCHEMA_VERSION

    # Existing evidence & FTS5 search + triggers remain intact
    assert ev_repo.get_by_evidence_id(eid) is not None
    assert len(ev_repo.search_approved("V1_LOC_01")) == 1
    ev_repo.update_record(eid, approved_translation="Updated synthetic translation token_xyz")
    assert len(ev_repo.search_approved("token_xyz")) == 1

    triggers = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall()
    }
    assert {"evidence_records_ai", "evidence_records_ad", "evidence_records_au"}.issubset(triggers)
    conn.close()


def test_failed_v2_migration_rolls_back_ddl_and_keeps_v1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "rollback_v1.db"
    conn = get_connection(db_file)
    conn.executescript(_DDL_V1)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '1')")

    def _failing_migration(c: sqlite3.Connection) -> None:
        c.execute("CREATE TABLE temp_partial_table (id INTEGER PRIMARY KEY)")
        raise RuntimeError("simulated migration failure")

    monkeypatch.setitem(db_schema.MIGRATIONS, 2, _failing_migration)
    with pytest.raises(RuntimeError, match="simulated migration failure"):
        init_db(conn)

    assert get_schema_version(conn) == 1
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'temp_partial_table'"
    ).fetchone()
    assert row is None
    conn.close()


def test_condition_and_rule_schema_rejects_invalid_inputs() -> None:
    # Invalid category & action
    with pytest.raises(ValidationError):
        SafetyRuleCreate.model_validate(
            {**_make_rule_create().model_dump(), "category": "UNKNOWN_CAT"}
        )
    with pytest.raises(ValidationError):
        SafetyRuleCreate.model_validate(
            {**_make_rule_create().model_dump(), "action": "ALLOW"}
        )

    # Unknown condition field / operator / extra field
    with pytest.raises(ValidationError):
        LeafCondition.model_validate({"field": "arbitrary_sql", "op": "eq", "value": "x"})
    with pytest.raises(ValidationError):
        LeafCondition.model_validate({"field": "persona", "op": "eval_python", "value": "1+1"})
    with pytest.raises(ValidationError):
        LeafCondition.model_validate(
            {"field": "persona", "op": "eq", "value": "VIDYARTHI", "extra": 1}
        )

    # Bounded nesting depth (> 5 rejected)
    node = LeafCondition(field=ConditionField.PERSONA, op=ConditionOperator.EQ, value="VIDYARTHI")
    for _ in range(5):
        node = NotCondition(op="not", condition=node)
    with pytest.raises(ValidationError, match="depth"):
        SafetyRuleCreate(
            rule_id="DEEP_RULE",
            rule_version=1,
            category=SafetyRuleCategory.RED_FLAG,
            condition=node,
            action=SafetyRuleAction.BLOCK,
            message="Too deep",
            edition_tag="ED_A",
            corpus_version="v0.0.1-test",
            author_id="author_1",
            provenance=SafetyRuleProvenance(source_rationale="x", created_by="author_1"),
        )


def test_governance_evidence_and_approval_validations() -> None:
    conn, ev_repo, rule_repo = _setup_v2_env()
    eid_approved = _insert_evidence(ev_repo, "LOC_APP", approve=True)
    eid_draft = _insert_evidence(ev_repo, "LOC_DRAFT", approve=False)
    eid_t5 = _insert_evidence(ev_repo, "LOC_T5", tier=EvidenceTier.T5, approve=True)
    eid_dep = _insert_evidence(ev_repo, "LOC_DEP", approve=True, deprecate=True)
    eid_ed_b = _insert_evidence(ev_repo, "LOC_EDB", edition_tag="ED_B", approve=True)
    eid_inactive_c = _insert_evidence(
        ev_repo, "LOC_INACT", corpus_version="v0.0.2-inactive", approve=True
    )

    approval = SafetyRuleApprovalRequest(
        reviewer_id="reviewer_1",
        reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
    )

    # Duplicate rule version rejected
    r_no_ev = rule_repo.create_draft(_make_rule_create(rule_id="R_DUP", rule_version=1))
    with pytest.raises(DuplicateSafetyRuleError):
        rule_repo.create_draft(_make_rule_create(rule_id="R_DUP", rule_version=1))

    # Missing evidence prevents approval
    with pytest.raises(SafetyRuleGovernanceError, match="at least one"):
        rule_repo.approve_rule(r_no_ev.id, approval)

    # DRAFT, T5, DEPRECATED, edition-mismatch, and inactive-corpus evidence prevent approval
    for bad_eid in (eid_draft, eid_t5, eid_dep, eid_ed_b):
        r_bad = rule_repo.create_draft(
            _make_rule_create(rule_id=f"R_BAD_{bad_eid}", evidence_ids=[bad_eid])
        )
        with pytest.raises(SafetyRuleGovernanceError):
            rule_repo.approve_rule(r_bad.id, approval)

    r_inact_corpus = rule_repo.create_draft(
        _make_rule_create(
            rule_id="R_INACT_CORP",
            corpus_version="v0.0.2-inactive",
            evidence_ids=[eid_inactive_c],
        )
    )
    with pytest.raises(SafetyRuleGovernanceError, match="inactive"):
        rule_repo.approve_rule(r_inact_corpus.id, approval)

    # Same author and reviewer prevents approval
    r_same_rev = rule_repo.create_draft(
        _make_rule_create(rule_id="R_SAME_REV", evidence_ids=[eid_approved])
    )
    with pytest.raises(SafetyRuleGovernanceError, match="differ from author_id"):
        rule_repo.approve_rule(
            r_same_rev.id,
            SafetyRuleApprovalRequest(
                reviewer_id="author_1",
                reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
            ),
        )

    # Synthetic test-only rules cannot become production-approved rules
    r_synth = rule_repo.create_draft(
        _make_rule_create(
            rule_id="R_SYNTH_ONLY",
            evidence_ids=[eid_approved],
            is_synthetic_test_only=True,
        )
    )
    with pytest.raises(SafetyRuleGovernanceError, match="Synthetic test-only"):
        rule_repo.approve_rule(r_synth.id, approval)

    # Foreign-key ON DELETE RESTRICT prevents deleting evidence referenced by a safety rule
    with pytest.raises(sqlite3.IntegrityError):
        ev_repo.delete_record(eid_approved)
    conn.close()


def test_version_approval_atomic_activation_and_rollback() -> None:
    conn, ev_repo, rule_repo = _setup_v2_env()
    eid = _insert_evidence(ev_repo, "LOC_VER", approve=True)
    approval = SafetyRuleApprovalRequest(
        reviewer_id="reviewer_1",
        reviewed_at=datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc),
    )

    v1 = rule_repo.create_draft(_make_rule_create(rule_id="R_VER", rule_version=1, evidence_ids=[eid]))
    v1 = rule_repo.submit_for_review(v1.id, submitted_by="author_1")
    assert v1.approval_status == SafetyRuleApprovalStatus.EXPERT_REVIEWED
    v1 = rule_repo.approve_rule(v1.id, approval)
    assert v1.approval_status == SafetyRuleApprovalStatus.APPROVED

    # Approved rule cannot be silently edited
    with pytest.raises(SafetyRuleGovernanceError):
        rule_repo.attach_evidence(v1.id, [eid])

    v1 = rule_repo.activate_version(v1.id)
    assert v1.is_active is True

    # Create v2 superseding v1, approve, and activate atomically
    v2 = rule_repo.create_draft(
        _make_rule_create(
            rule_id="R_VER",
            rule_version=2,
            supersedes_rule_pk=v1.id,
            evidence_ids=[eid],
        )
    )
    v2 = rule_repo.approve_rule(v2.id, approval)
    v2 = rule_repo.activate_version(v2.id)

    v1_after = rule_repo.get_rule_by_pk(v1.id)
    assert v1_after is not None
    assert v1_after.is_active is False
    assert v1_after.approval_status == SafetyRuleApprovalStatus.APPROVED  # Historical preserved
    assert v2.is_active is True
    assert len(rule_repo.list_rule_versions("R_VER")) == 2

    # Rollback on activation failure: create v3, approve, then deprecate its evidence -> activation fails & v2 stays active
    eid_v3 = _insert_evidence(ev_repo, "LOC_V3", approve=True)
    v3 = rule_repo.create_draft(
        _make_rule_create(
            rule_id="R_VER",
            rule_version=3,
            supersedes_rule_pk=v2.id,
            evidence_ids=[eid_v3],
        )
    )
    v3 = rule_repo.approve_rule(v3.id, approval)
    ev_repo.deprecate_record(eid_v3)

    with pytest.raises(SafetyRuleGovernanceError, match="DEPRECATED"):
        rule_repo.activate_version(v3.id)

    v2_still_active = rule_repo.get_rule_by_pk(v2.id)
    assert v2_still_active is not None and v2_still_active.is_active is True
    conn.close()



def test_init_db_transaction_ownership_and_savepoint_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. No transaction exists + repeated initialization idempotency
    db_fresh = tmp_path / "tx_fresh.db"
    conn_fresh = get_connection(db_fresh)
    assert conn_fresh.in_transaction is False
    assert init_db(conn_fresh) == SCHEMA_VERSION
    assert conn_fresh.in_transaction is False
    assert init_db(conn_fresh) == SCHEMA_VERSION
    conn_fresh.close()

    # 2. Successful initialization inside a caller's open transaction does NOT commit caller work
    db_caller = tmp_path / "tx_caller.db"
    conn = get_connection(db_caller)
    conn.executescript(_DDL_V1)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '1')")

    conn.execute("BEGIN")
    conn.execute("INSERT INTO sources (source_id, source_title, author, created_at) VALUES ('CALLER_SRC', 'Caller', NULL, '2026-11-29T00:00:00Z')")
    assert conn.in_transaction is True
    assert init_db(conn) == SCHEMA_VERSION
    # Still in caller's transaction!
    assert conn.in_transaction is True
    # Caller rolling back rolls back both caller work and un-committed migration
    conn.rollback()
    assert get_schema_version(conn) == 1
    assert conn.execute("SELECT * FROM sources WHERE source_id = 'CALLER_SRC'").fetchone() is None

    # 3. Failure inside a caller transaction rolls back migration savepoint without destroying caller work
    def _failing_migration(c: sqlite3.Connection) -> None:
        c.execute("CREATE TABLE temp_partial_in_tx (id INTEGER PRIMARY KEY)")
        raise RuntimeError("boom inside savepoint")

    monkeypatch.setitem(db_schema.MIGRATIONS, 2, _failing_migration)
    conn.execute("BEGIN")
    conn.execute("INSERT INTO sources (source_id, source_title, author, created_at) VALUES ('CALLER_KEEP', 'Keep', NULL, '2026-11-29T00:00:00Z')")
    with pytest.raises(RuntimeError, match="boom inside savepoint"):
        init_db(conn)

    assert conn.in_transaction is True
    assert get_schema_version(conn) == 1
    assert (
        conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'temp_partial_in_tx'"
        ).fetchone()
        is None
    )
    conn.commit()
    assert conn.execute("SELECT * FROM sources WHERE source_id = 'CALLER_KEEP'").fetchone() is not None
    conn.close()


def test_non_finite_numeric_and_boolean_condition_validation() -> None:
    non_finite_values = [float("nan"), float("inf"), float("-inf")]

    for bad_val in non_finite_values:
        with pytest.raises(ValidationError):
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GT, value=bad_val)
        with pytest.raises(ValidationError):
            LeafCondition(
                field=ConditionField.AGE_GROUP,
                op=ConditionOperator.BETWEEN,
                value=[0.0, bad_val],
            )
        with pytest.raises(ValidationError):
            LeafCondition(
                field=ConditionField.AGE_GROUP,
                op=ConditionOperator.BETWEEN,
                value=[bad_val, 10.0],
            )
        with pytest.raises(ValidationError):
            LeafCondition(
                field=ConditionField.AGE_GROUP,
                op=ConditionOperator.IN,
                value=[1.0, bad_val],
            )
        with pytest.raises(ValidationError):
            LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.EQ, value=bad_val)

    # Booleans rejected where numeric values are expected
    with pytest.raises(ValidationError):
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GTE, value=True)
    with pytest.raises(ValidationError):
        LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.BETWEEN, value=[False, 1])

    # Valid finite integers and floats accepted
    c_int = LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.GTE, value=0)
    c_flt = LeafCondition(field=ConditionField.AGE_GROUP, op=ConditionOperator.BETWEEN, value=[-10.5, 20.25])
    assert c_int.value == 0
    assert c_flt.value == [-10.5, 20.25]


def test_supersession_lineage_rejects_cross_rule_and_non_earlier_versions() -> None:
    conn, ev_repo, rule_repo = _setup_v2_env()
    eid = _insert_evidence(ev_repo, "LOC_LIN", approve=True)

    v1 = rule_repo.create_draft(_make_rule_create(rule_id="R_LIN", rule_version=1, evidence_ids=[eid]))
    v2 = rule_repo.create_draft(
        _make_rule_create(
            rule_id="R_LIN",
            rule_version=2,
            supersedes_rule_pk=v1.id,
            evidence_ids=[eid],
        )
    )
    assert v2.supersedes_rule_pk == v1.id

    # Cross-rule supersession rejected
    with pytest.raises(SafetyRuleGovernanceError, match="same rule_id"):
        rule_repo.create_draft(
            _make_rule_create(
                rule_id="R_OTHER",
                rule_version=2,
                supersedes_rule_pk=v1.id,
                evidence_ids=[eid],
            )
        )

    # Non-earlier version supersession (v3 cannot be superseded by v3 or lower; here v3 trying to supersede v2 works, but v1_dup/v2_dup or earlier fails)
    with pytest.raises(SafetyRuleGovernanceError, match="earlier version"):
        rule_repo.create_draft(
            _make_rule_create(
                rule_id="R_LIN",
                rule_version=2,  # equal to v2.rule_version
                supersedes_rule_pk=v2.id,
                evidence_ids=[eid],
            )
        )

    # Non-existent supersedes_rule_pk rejected
    with pytest.raises(SafetyRuleGovernanceError, match="does not exist"):
        rule_repo.create_draft(
            _make_rule_create(
                rule_id="R_LIN",
                rule_version=3,
                supersedes_rule_pk=99999,
                evidence_ids=[eid],
            )
        )
    conn.close()
