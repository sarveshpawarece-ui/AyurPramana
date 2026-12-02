"""Comprehensive synthetic tests for Task 12D Schema V4, ScholarReviewRepository, and licensing gates.

Uses temporary/in-memory SQLite databases and synthetic fixtures ONLY.
Never imports authentic Ayurveda corpus material or the professor's 11 review cases.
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

import app.db.schema as db_schema  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import (  # noqa: E402
    _DDL_V1,
    SCHEMA_VERSION,
    MigrationBackupError,
    _migrate_v1_to_v2,
    _migrate_v2_to_v3,
    create_pre_migration_backup,
    get_schema_version,
    init_db,
)
from app.repositories.embedding_repo import (  # noqa: E402
    EmbeddingRepository,
    compute_evidence_text_checksum,
)
from app.repositories.evidence_repo import (  # noqa: E402
    ApprovalGovernanceError,
    DuplicateEvidenceError,
    EvidenceRepository,
)
from app.repositories.scholar_review_repo import (  # noqa: E402
    ScholarReviewGovernanceError,
    ScholarReviewRepository,
)
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    PassageRole,
    ProvenanceInfo,
    SegmentPart,
    VerificationStatus,
)
from app.schemas.scholar_review import (  # noqa: E402
    EscalationEventCreate,
    ReviewerRole,
    ScholarClassification,
    ScholarReviewCaseCreate,
    ScholarReviewEventCreate,
    ScholarReviewStatus,
    SupersessionType,
)


def _seed_v4_base(
    db_path: str | Path = ":memory:",
    *,
    licence_status: LicenceStatus = LicenceStatus.PUBLIC_DOMAIN,
) -> tuple[sqlite3.Connection, EvidenceRepository, EmbeddingRepository, ScholarReviewRepository, str]:
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)
    sr_repo = ScholarReviewRepository(conn)

    ev_repo.register_corpus_version(
        version_id="SYNTH_V4_CORPUS",
        manifest_hash="a" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    ed_id = ev_repo.register_source_and_edition(
        source_id="SYNTH_TEXT",
        source_title="Synthetic Classical Structure Source",
        author="synth_author",
        edition_tag="SYNTH_ED_1",
        numbering_scheme="SYNTH_NUM",
        licence=LicenceInfo(status=licence_status),
        source_location=None,
        checksum="b" * 64,
    )
    return conn, ev_repo, emb_repo, sr_repo, ed_id


def _make_evidence(
    ev_repo: EvidenceRepository,
    *,
    locator: str,
    tier: EvidenceTier = EvidenceTier.T1,
    text: str = "SYNTHETIC_TOKEN passage text",
    trans: str = "Synthetic translation",
    corpus_version: str = "SYNTH_V4_CORPUS",
    edition_tag: str = "SYNTH_ED_1",
    licence_status: LicenceStatus = LicenceStatus.PUBLIC_DOMAIN,
    passage_role: PassageRole | None = None,
    segment_part: SegmentPart | None = None,
    parent_passage_ref: str | None = None,
    sequence_order: int | None = None,
    bracket_local_locator: str | None = None,
    attributed_source: str | None = None,
    approve: bool = True,
) -> str:
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref=parent_passage_ref or f"SYNTH_TEXT:{locator}",
            source_id="SYNTH_TEXT",
            source_title="Synthetic Classical Structure Source",
            author="synth_author",
            edition_tag=edition_tag,
            numbering_scheme="SYNTH_NUM",
            source_locator=locator,
            corpus_version=corpus_version,
            language="en",
            original_text=text,
            approved_translation=trans,
            evidence_tier=tier,
            licence=LicenceInfo(status=licence_status),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="b" * 64,
                ingested_at=datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc),
                ingested_by="test_ingester",
            ),
            passage_role=passage_role,
            segment_part=segment_part,
            parent_passage_ref=parent_passage_ref,
            sequence_order=sequence_order,
            bracket_local_locator=bracket_local_locator,
            attributed_source=attributed_source,
        )
    )
    if approve:
        ev_repo.approve_record(
            rec.evidence_id,
            ApprovalRequest(
                reviewer_id="test_reviewer",
                reviewed_at=datetime(2026, 12, 2, 13, 0, tzinfo=timezone.utc),
            ),
        )
    return rec.evidence_id


# ---------------------------------------------------------------------------
# Migration, Backup, and Rollback Tests
# ---------------------------------------------------------------------------


def test_v3_to_v4_migration_backup_preservation_and_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_v3.db"
    conn = get_connection(db_file)
    conn.executescript(_DDL_V1)
    _migrate_v1_to_v2(conn)
    _migrate_v2_to_v3(conn)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '3')")

    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)
    ev_repo.register_corpus_version(
        version_id="V3_CORPUS", manifest_hash="a" * 64, is_active=True, approved_by="qa"
    )
    ev_repo.register_source_and_edition(
        source_id="V3_SRC",
        source_title="V3 Source",
        author="v3_auth",
        edition_tag="V3_ED",
        numbering_scheme="V3_NUM",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref="V3_SRC:1.1",
            source_id="V3_SRC",
            source_title="V3 Source",
            author="v3_auth",
            edition_tag="V3_ED",
            numbering_scheme="V3_NUM",
            source_locator="1.1",
            corpus_version="V3_CORPUS",
            language="en",
            original_text="V3 PRESERVED TEXT",
            approved_translation="V3 preserved translation.",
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
    emb_repo.save_embedding(
        evidence_id=rec.evidence_id,
        corpus_version="V3_CORPUS",
        embedding_model_id="m1",
        dimension=2,
        vector=[0.6, 0.8],
        text_checksum=compute_evidence_text_checksum("V3 PRESERVED TEXT", "V3 preserved translation."),
    )

    assert get_schema_version(conn) == 3
    assert init_db(conn) == SCHEMA_VERSION == 4
    assert get_schema_version(conn) == 4
    # Idempotent repeated init
    assert init_db(conn) == 4

    # Backup file created and verified
    backups = list(tmp_path.glob("legacy_v3.db.pre_v4.*.bak"))
    assert len(backups) == 1
    assert backups[0].stat().st_size > 0

    # Non-overwriting backup collision test
    bak2 = create_pre_migration_backup(conn, db_file, 4)
    assert bak2.exists()

    # Preserved record, FTS5 search, and embedding
    loaded = ev_repo.get_by_evidence_id(rec.evidence_id)
    assert loaded is not None and loaded.original_text == "V3 PRESERVED TEXT"
    assert len(ev_repo.search_approved("PRESERVED")) == 1
    assert emb_repo.load_embedding(rec.evidence_id, expected_model_id="m1", expected_dimension=2) is not None
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_migration_rollback_on_failure_and_busy_wal_abort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "fail_v3.db"
    conn = get_connection(db_file)
    conn.executescript(_DDL_V1)
    _migrate_v1_to_v2(conn)
    _migrate_v2_to_v3(conn)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '3')")

    def _broken_v4(c: sqlite3.Connection) -> None:
        c.execute("CREATE TABLE temp_v4_should_rollback (x INTEGER)")
        raise RuntimeError("Simulated DDL failure")

    monkeypatch.setitem(db_schema.MIGRATIONS, 4, _broken_v4)
    with pytest.raises(RuntimeError, match="Simulated DDL failure"):
        init_db(conn)

    assert get_schema_version(conn) == 3
    assert (
        conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='temp_v4_should_rollback'"
        ).fetchone()
        is None
    )
    conn.close()

    # Busy WAL checkpoint aborts backup before migration
    db_busy = tmp_path / "busy_wal.db"
    c1 = get_connection(db_busy)
    c1.executescript(_DDL_V1)
    _migrate_v1_to_v2(c1)
    _migrate_v2_to_v3(c1)
    with c1:
        c1.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '3')")

    c2 = get_connection(db_busy)
    c2.execute("BEGIN")
    c2.execute("SELECT COUNT(*) FROM schema_meta").fetchone()

    with pytest.raises(MigrationBackupError, match="busy"):
        create_pre_migration_backup(c1, db_busy, 4)

    c2.rollback()
    c2.close()
    c1.close()


# ---------------------------------------------------------------------------
# Passage Ordering & Edition Consistency Tests
# ---------------------------------------------------------------------------


def test_passage_structure_interleaved_ordering_and_sequence_uniqueness() -> None:
    conn, ev_repo, _emb, _sr, ed_id = _seed_v4_base()

    # Legacy NULL sequence row
    id_null = _make_evidence(ev_repo, locator="0.0", sequence_order=None)
    # Interleaved .ab (10), commentary (20), .cd (30)
    id_cd = _make_evidence(
        ev_repo,
        locator="1.14.cd",
        passage_role=PassageRole.MULA_HALF_VERSE,
        segment_part=SegmentPart.CD,
        parent_passage_ref="SYNTH_TEXT:1.14",
        sequence_order=30,
    )
    id_ab = _make_evidence(
        ev_repo,
        locator="1.14.ab",
        passage_role=PassageRole.MULA_HALF_VERSE,
        segment_part=SegmentPart.AB,
        parent_passage_ref="SYNTH_TEXT:1.14",
        sequence_order=10,
    )
    id_comm = _make_evidence(
        ev_repo,
        locator="1.14.comm1",
        tier=EvidenceTier.T2,
        passage_role=PassageRole.COMMENTARY,
        segment_part=SegmentPart.PROSE,
        parent_passage_ref="SYNTH_TEXT:1.14",
        sequence_order=20,
        bracket_local_locator="(1)",
        attributed_source="Cited Authority",
    )

    ordered = ev_repo.list_edition_passages(edition_id=ed_id, corpus_version="SYNTH_V4_CORPUS")
    assert [r.evidence_id for r in ordered] == [id_ab, id_comm, id_cd, id_null]
    assert ordered[1].bracket_local_locator == "(1)"
    assert ordered[1].attributed_source == "Cited Authority"

    # Duplicate sequence_order within same (edition_id, corpus_version) fails
    with pytest.raises(DuplicateEvidenceError):
        _make_evidence(ev_repo, locator="1.15", sequence_order=20)

    # Same sequence_order in a different corpus_version is allowed
    ev_repo.register_corpus_version(
        version_id="SYNTH_V4_CORPUS_2", manifest_hash="c" * 64, is_active=False, approved_by="qa"
    )
    id_c2 = _make_evidence(
        ev_repo, locator="1.15", corpus_version="SYNTH_V4_CORPUS_2", sequence_order=20, approve=False
    )
    assert id_c2 is not None
    conn.close()


# ---------------------------------------------------------------------------
# Scholarly Review Governance & Direct SQL Trigger Enforcement
# ---------------------------------------------------------------------------


def test_scholar_review_state_machine_supersession_and_sql_triggers() -> None:
    conn, ev_repo, _emb, sr_repo, ed_id = _seed_v4_base()
    other_ed_id = ev_repo.register_source_and_edition(
        source_id="OTHER_SRC",
        source_title="Other Source",
        author="other",
        edition_tag="OTHER_ED",
        numbering_scheme="NUM",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="d" * 64,
    )
    eid = _make_evidence(ev_repo, locator="1.1", approve=False)

    # Composite FK blocks mismatched (target_evidence_id, edition_id) in direct SQL
    with pytest.raises(sqlite3.IntegrityError):
        with conn:
            conn.execute(
                """
                INSERT INTO scholar_review_cases (
                    case_id, package_id, edition_id, target_evidence_id,
                    active_review_cycle, current_review_status, created_at, updated_at
                ) VALUES ('BAD-CASE', 'PKG', ?, ?, 1, 'PENDING_SCHOLAR_REVIEW', '2026-12-02T00:00:00Z', '2026-12-02T00:00:00Z')
                """,
                (other_ed_id, eid),
            )

    case = sr_repo.create_case(
        ScholarReviewCaseCreate(
            case_id="SYNTH-CASE-01",
            package_id="PKG-01",
            edition_id=ed_id,
            target_evidence_id=eid,
        )
    )
    assert case.current_review_status == ScholarReviewStatus.PENDING_SCHOLAR_REVIEW

    # 1. Provisional PRIMARY
    case, ev_pri1 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.PRIMARY,
            actor_id="scholar_1",
            is_provisional=True,
            classification_decision=ScholarClassification.MULA_VERSE,
            canonical_locator_decision="1.1",
            written_rationale="Provisional primary note.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE

    # Append-only trigger blocks UPDATE and DELETE on scholar_review_events
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with conn:
            conn.execute("UPDATE scholar_review_events SET actor_id='tampered' WHERE event_id=?", (ev_pri1.event_id,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        with conn:
            conn.execute("DELETE FROM scholar_review_events WHERE event_id=?", (ev_pri1.event_id,))

    # Arbitrary active_review_cycle increment blocked by trigger
    with pytest.raises(sqlite3.IntegrityError, match="active_review_cycle"):
        with conn:
            conn.execute("UPDATE scholar_review_cases SET active_review_cycle = 5 WHERE case_id='SYNTH-CASE-01'")

    # Invalid status + non-null final_classification blocked by CHECK
    with pytest.raises(sqlite3.IntegrityError):
        with conn:
            conn.execute(
                "UPDATE scholar_review_cases SET current_review_status='REVIEW_DISAGREEMENT', final_classification='MULA_VERSE' WHERE case_id='SYNTH-CASE-01'"
            )

    # Independence enforced: same actor_id as PRIMARY rejected
    with pytest.raises(ScholarReviewGovernanceError, match="differ"):
        sr_repo.append_review_event(
            ScholarReviewEventCreate(
                case_id="SYNTH-CASE-01",
                reviewer_role=ReviewerRole.INDEPENDENT,
                actor_id="scholar_1",
                is_provisional=False,
                classification_decision=ScholarClassification.MULA_VERSE,
                canonical_locator_decision="1.1",
                written_rationale="Same reviewer.",
            )
        )

    # 2. Final INDEPENDENT while PRIMARY is provisional -> stays INDEPENDENT_REVIEW_COMPLETE
    case, ev_ind1 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.INDEPENDENT,
            actor_id="scholar_2",
            is_provisional=False,
            classification_decision=ScholarClassification.COMMENTARY,
            canonical_locator_decision="1.1.c",
            written_rationale="Belongs to commentary.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.INDEPENDENT_REVIEW_COMPLETE

    # Unauthorized cross-reviewer SELF_CORRECTION rejected by SQLite trigger
    with pytest.raises(ScholarReviewGovernanceError):
        sr_repo.append_review_event(
            ScholarReviewEventCreate(
                case_id="SYNTH-CASE-01",
                reviewer_role=ReviewerRole.PRIMARY,
                actor_id="other_person",
                is_provisional=False,
                classification_decision=ScholarClassification.MULA_VERSE,
                canonical_locator_decision="1.1",
                written_rationale="Unauthorized override.",
                supersedes_event_id=ev_pri1.event_id,
                supersession_type=SupersessionType.SELF_CORRECTION,
            )
        )

    # 3. Valid PRIMARY SELF_CORRECTION finalizing decision -> conflicts with INDEPENDENT -> REVIEW_DISAGREEMENT
    case, ev_pri2 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.PRIMARY,
            actor_id="scholar_1",
            qualification="PhD Ayurveda",
            review_date=datetime(2026, 12, 2, 14, 0, tzinfo=timezone.utc),
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_VERSE,
            canonical_locator_decision="1.1",
            written_rationale="Finalized primary classification.",
            supersedes_event_id=ev_pri1.event_id,
            supersession_type=SupersessionType.SELF_CORRECTION,
        )
    )
    assert case.current_review_status == ScholarReviewStatus.REVIEW_DISAGREEMENT

    # ADJUDICATOR rejected before ESCALATION
    with pytest.raises(ScholarReviewGovernanceError, match="PENDING_ADJUDICATION"):
        sr_repo.append_review_event(
            ScholarReviewEventCreate(
                case_id="SYNTH-CASE-01",
                reviewer_role=ReviewerRole.ADJUDICATOR,
                actor_id="scholar_3",
                is_provisional=False,
                classification_decision=ScholarClassification.MULA_VERSE,
                canonical_locator_decision="1.1",
                written_rationale="Premature adjudication.",
            )
        )

    # 4. ESCALATION -> PENDING_ADJUDICATION -> ADJUDICATED
    case, _esc = sr_repo.escalate_case(
        EscalationEventCreate(
            case_id="SYNTH-CASE-01",
            actor_role="COORDINATOR",
            actor_id="coord_1",
            written_rationale="Disagreement escalated.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.PENDING_ADJUDICATION

    case, _adj = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.ADJUDICATOR,
            actor_id="scholar_3",
            qualification="Senior Professor",
            review_date=datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc),
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_VERSE,
            canonical_locator_decision="1.1",
            written_rationale="Adjudicated as MULA_VERSE.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.ADJUDICATED
    assert case.final_classification == ScholarClassification.MULA_VERSE

    # Scholarly adjudication never approves underlying DRAFT evidence
    ev_rec = ev_repo.get_by_evidence_id(eid)
    assert ev_rec is not None and ev_rec.verification_status == VerificationStatus.DRAFT

    # 5. REOPEN_CORRECTION by PRIMARY after ADJUDICATED -> cycle 2, PRIMARY_REVIEW_COMPLETE, final cleared
    case, ev_pri3 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.PRIMARY,
            actor_id="scholar_1",
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_HALF_VERSE,
            canonical_locator_decision="1.1.ab",
            written_rationale="Reopened after re-checking leaf.",
            supersedes_event_id=ev_pri2.event_id,
            supersession_type=SupersessionType.REOPEN_CORRECTION,
        )
    )
    assert case.active_review_cycle == 2
    assert case.current_review_status == ScholarReviewStatus.PRIMARY_REVIEW_COMPLETE
    assert case.final_classification is None

    # Role reassignment in cycle 2 on INDEPENDENT
    case, ev_ind2 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.INDEPENDENT,
            actor_id="scholar_2",
            is_provisional=False,
            classification_decision=ScholarClassification.MULA_HALF_VERSE,
            canonical_locator_decision="1.1.ab",
            written_rationale="Concurs with half-verse.",
        )
    )
    assert case.current_review_status == ScholarReviewStatus.HUMAN_REVIEW_AGREED

    # Reopen by INDEPENDENT after HUMAN_REVIEW_AGREED -> cycle 3
    case, _ev_ind3 = sr_repo.append_review_event(
        ScholarReviewEventCreate(
            case_id="SYNTH-CASE-01",
            reviewer_role=ReviewerRole.INDEPENDENT,
            actor_id="scholar_2",
            is_provisional=False,
            classification_decision=ScholarClassification.UNCERTAIN_REQUIRES_FURTHER_RESEARCH,
            canonical_locator_decision=None,
            written_rationale="Needs further manuscript collation.",
            supersedes_event_id=ev_ind2.event_id,
            supersession_type=SupersessionType.REOPEN_CORRECTION,
        )
    )
    assert case.active_review_cycle == 3
    assert case.current_review_status == ScholarReviewStatus.REVIEW_DISAGREEMENT

    # Projection drift repair preserves historical events
    events_before = sr_repo.list_case_events("SYNTH-CASE-01")
    with conn:
        conn.execute(
            "UPDATE scholar_review_cases SET current_review_status = 'PENDING_SCHOLAR_REVIEW', final_classification = NULL, final_canonical_locator = NULL WHERE case_id = 'SYNTH-CASE-01'"
        )
    was_ok, repaired = sr_repo.verify_and_repair_projection("SYNTH-CASE-01")
    assert was_ok is False
    assert repaired.current_review_status == ScholarReviewStatus.REVIEW_DISAGREEMENT
    assert sr_repo.list_case_events("SYNTH-CASE-01") == events_before
    conn.close()


# ---------------------------------------------------------------------------
# Unconditional Licensing Gates (Lexical, Semantic, and Corpus Activation)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad_licence", [LicenceStatus.UNKNOWN, LicenceStatus.PENDING_REVIEW])
def test_unconditional_licensing_gate_blocks_lexical_semantic_and_activation(
    bad_licence: LicenceStatus,
) -> None:
    conn, ev_repo, emb_repo, _sr, _ed = _seed_v4_base(licence_status=bad_licence)
    eid = _make_evidence(
        ev_repo,
        locator="1.1",
        text="LICENCE_GATE_TOKEN passage",
        trans="Licence gate translation",
        licence_status=bad_licence,
        approve=True,
    )
    emb_repo.save_embedding(
        evidence_id=eid,
        corpus_version="SYNTH_V4_CORPUS",
        embedding_model_id="m1",
        dimension=2,
        vector=[1.0, 0.0],
        text_checksum=compute_evidence_text_checksum("LICENCE_GATE_TOKEN passage", "Licence gate translation"),
    )

    # Blocked in lexical FTS5 retrieval
    assert ev_repo.search_approved("LICENCE_GATE_TOKEN") == []

    # Blocked in semantic governed loading
    sem_res = emb_repo.load_governed_embeddings(embedding_model_id="m1", expected_dimension=2)
    assert sem_res.candidates == []

    # Blocked from corpus activation
    ev_repo.register_corpus_version(
        version_id="INACT_UNLICENSED", manifest_hash="e" * 64, is_active=False, approved_by=None
    )
    _make_evidence(
        ev_repo,
        locator="1.2",
        corpus_version="INACT_UNLICENSED",
        licence_status=bad_licence,
        approve=True,
    )
    with pytest.raises(ApprovalGovernanceError, match="unverified licence_status"):
        ev_repo.activate_corpus_version("INACT_UNLICENSED", approved_by="qa_lead")
    assert ev_repo.is_corpus_version_active("INACT_UNLICENSED") is False
    conn.close()
