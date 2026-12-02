"""Tests for SQLite schema, versioning, approval governance, and FTS5 sync.

Uses temporary/in-memory databases and synthetic technical fixtures ONLY.
"""

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.database import get_connection  # noqa: E402
from app.db.schema import (  # noqa: E402
    SCHEMA_VERSION,
    UnsupportedSchemaVersionError,
    get_schema_version,
    init_db,
)
from app.repositories.evidence_repo import (  # noqa: E402
    ApprovalGovernanceError,
    DuplicateEvidenceError,
    EvidenceNotFoundError,
    EvidenceRepository,
)
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
)


def _setup_repo(db_path: str | Path = ":memory:") -> tuple[sqlite3.Connection, EvidenceRepository]:
    conn = get_connection(db_path)
    init_db(conn)
    repo = EvidenceRepository(conn)
    repo.register_corpus_version(
        version_id="v0.0.1-test",
        manifest_hash="hash_fixture_001",
        is_active=True,
        approved_by="qa_lead",
    )
    repo.register_source_and_edition(
        source_id="FIXTURE_SRC",
        source_title="Synthetic Technical Fixture Source",
        author="fixture_author",
        edition_tag="ED_A",
        numbering_scheme="SCHEME_1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="chk_fixture_001",
    )
    return conn, repo


def _make_create(
    locator: str = "LOC_001",
    *,
    edition_tag: str = "ED_A",
    language: str = "mixed",
    original_text: str = "अग्निः मूलम् । āyurvedaḥ śārīram",
    approved_translation: str | None = "Synthetic digestive fire fixture.",
    tier: EvidenceTier = EvidenceTier.T1,
    premises: list[str] | None = None,
) -> EvidenceCreate:
    return EvidenceCreate(
        canonical_passage_ref="FIXTURE_WORK:S1:C1:V1",
        source_id="FIXTURE_SRC",
        source_title="Synthetic Technical Fixture Source",
        author="fixture_author",
        edition_tag=edition_tag,
        numbering_scheme="SCHEME_1",
        source_locator=locator,
        corpus_version="v0.0.1-test",
        language=language,
        original_text=original_text,
        approved_translation=approved_translation,
        evidence_tier=tier,
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        provenance=ProvenanceInfo(
            extraction_method="synthetic_fixture",
            source_checksum="chk_fixture_001",
            ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
            ingested_by="ingester_1",
        ),
        supporting_premise_ids=premises or [],
    )


def test_schema_version_and_unsupported_future_version(tmp_path: Path) -> None:
    db_file = tmp_path / "test_schema.db"
    conn = get_connection(db_file)
    assert init_db(conn) == SCHEMA_VERSION
    assert get_schema_version(conn) == SCHEMA_VERSION

    # Simulate an unsupported future database version.
    with conn:
        conn.execute(
            "UPDATE schema_meta SET value = ? WHERE key = 'schema_version'",
            (str(SCHEMA_VERSION + 99),),
        )
    with pytest.raises(UnsupportedSchemaVersionError):
        init_db(conn)
    conn.close()


def test_foreign_key_on_delete_restrict_protects_source_edition() -> None:
    conn, repo = _setup_repo()
    repo.insert_draft(_make_create())

    with pytest.raises(sqlite3.IntegrityError):
        with conn:
            conn.execute("DELETE FROM source_editions WHERE source_id = 'FIXTURE_SRC'")
    conn.close()


def test_duplicate_evidence_id_rejected() -> None:
    conn, repo = _setup_repo()
    item = _make_create()
    repo.insert_draft(item)

    with pytest.raises(DuplicateEvidenceError):
        repo.insert_draft(item)
    conn.close()


def test_approval_governance_enforces_two_person_and_lifecycle() -> None:
    conn, repo = _setup_repo()
    created = repo.insert_draft(_make_create())
    assert created.verification_status == VerificationStatus.DRAFT

    # Reviewer cannot be the same as ingester or author.
    with pytest.raises(ApprovalGovernanceError):
        repo.approve_record(
            created.evidence_id,
            ApprovalRequest(
                reviewer_id="ingester_1",
                reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
            ),
        )

    with pytest.raises(ApprovalGovernanceError):
        repo.approve_record(
            created.evidence_id,
            ApprovalRequest(
                reviewer_id="fixture_author",
                reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
            ),
        )

    approved = repo.approve_record(
        created.evidence_id,
        ApprovalRequest(
            reviewer_id="expert_reviewer_2",
            reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
        ),
    )
    assert approved.verification_status == VerificationStatus.APPROVED
    assert approved.provenance.reviewer_id == "expert_reviewer_2"

    # Deprecating prevents subsequent approval.
    repo.deprecate_record(created.evidence_id)
    with pytest.raises(ApprovalGovernanceError):
        repo.approve_record(
            created.evidence_id,
            ApprovalRequest(
                reviewer_id="expert_reviewer_3",
                reviewed_at=datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc),
            ),
        )
    conn.close()


def test_fts5_search_devanagari_iast_folded_translation_and_filtering() -> None:
    conn, repo = _setup_repo()

    draft_rec = repo.insert_draft(
        _make_create(
            locator="LOC_DRAFT",
            original_text="अग्निः draftonly",
            approved_translation="Draft only fixture.",
        )
    )
    approved_rec = repo.insert_draft(_make_create(locator="LOC_APP"))
    repo.approve_record(
        approved_rec.evidence_id,
        ApprovalRequest(
            reviewer_id="expert_reviewer_2",
            reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
        ),
    )

    t5_rec = repo.insert_draft(
        _make_create(
            locator="LOC_T5",
            original_text="āyurvedaḥ inference fixture",
            tier=EvidenceTier.T5,
            premises=[approved_rec.evidence_id],
        )
    )
    repo.approve_record(
        t5_rec.evidence_id,
        ApprovalRequest(
            reviewer_id="expert_reviewer_2",
            reviewed_at=datetime(2026, 11, 28, 13, 5, tzinfo=timezone.utc),
        ),
    )

    # DRAFT excluded
    assert repo.search_approved("draftonly") == []

    # T5 excluded from classical T1-T4 retrieval
    hits = repo.search_approved("ayurvedah")
    assert [h.evidence_id for h in hits] == [approved_rec.evidence_id]

    # Devanagari, IAST, folded Latin, and translation all resolve to exact original_text
    assert len(repo.search_approved("अग्निः")) == 1
    assert len(repo.search_approved("āyurvedaḥ")) == 1
    assert len(repo.search_approved("sariram")) == 1
    assert len(repo.search_approved("digestive")) == 1

    # Exact lookup by evidence_id works and preserves verbatim text
    fetched = repo.get_by_evidence_id(approved_rec.evidence_id)
    assert fetched is not None
    assert fetched.original_text == "अग्निः मूलम् । āyurvedaḥ śārīram"
    assert draft_rec.verification_status == VerificationStatus.DRAFT
    conn.close()


def test_fts5_sync_on_update_delete_and_transaction_rollback() -> None:
    conn, repo = _setup_repo()
    rec = repo.insert_draft(_make_create(locator="LOC_SYNC"))
    repo.approve_record(
        rec.evidence_id,
        ApprovalRequest(
            reviewer_id="expert_reviewer_2",
            reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
        ),
    )
    assert len(repo.search_approved("sariram")) == 1

    # Update syncs FTS5
    repo.update_record(
        rec.evidence_id,
        original_text="नवम् मूलम् । navam",
        approved_translation="Updated fixture text.",
    )
    assert repo.search_approved("sariram") == []
    assert len(repo.search_approved("navam")) == 1

    # Simulate indexing failure during update -> transaction rolls back evidence_records too
    with conn:
        conn.execute(
            """
            CREATE TRIGGER _fail_fts_test BEFORE UPDATE ON evidence_records BEGIN
                SELECT RAISE(ABORT, 'simulated_index_failure');
            END;
            """
        )
    with pytest.raises(sqlite3.DatabaseError, match="simulated_index_failure"):
        repo.update_record(rec.evidence_id, original_text="rollback_should_revert")
    assert repo.get_by_evidence_id(rec.evidence_id).original_text == "नवम् मूलम् । navam"
    with conn:
        conn.execute("DROP TRIGGER _fail_fts_test")

    # Delete removes from FTS5
    repo.delete_record(rec.evidence_id)
    assert repo.search_approved("navam") == []
    assert repo.get_by_evidence_id(rec.evidence_id) is None

    with pytest.raises(EvidenceNotFoundError):
        repo.delete_record(rec.evidence_id)
    conn.close()
