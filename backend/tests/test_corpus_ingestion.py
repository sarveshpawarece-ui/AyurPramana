"""Tests for CorpusManifest, checksum/path safety, atomic ingestion, and CLI.

Uses synthetic technical fixtures and temporary SQLite databases ONLY.
"""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.schemas.evidence import LicenceInfo, LicenceStatus, VerificationStatus  # noqa: E402
from app.schemas.manifest import (  # noqa: E402
    CorpusManifest,
    ManifestHashMismatchError,
    compute_manifest_hash,
)
from app.services.corpus_ingestion import (  # noqa: E402
    CorpusIngestor,
    CorpusParseError,
    FileChecksumMismatchError,
    UnsafeCorpusPathError,
)
from scripts.ingest_corpus import main as cli_main  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _build_signed_manifest_dict(
    *,
    corpus_version: str = "v0.0.1-test",
    files: list[dict],
    sources: list[dict] | None = None,
    editions: list[dict] | None = None,
    approval_status: str = "DRAFT",
    approved_by: str | None = None,
) -> dict:
    base = {
        "manifest_schema_version": "1.0",
        "corpus_version": corpus_version,
        "manifest_hash": "0" * 64,
        "created_at": datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc).isoformat(),
        "created_by": "fixture_builder",
        "approval_status": approval_status,
        "approved_by": approved_by,
        "sources": sources
        or [
            {
                "source_id": "FIXTURE_SRC",
                "source_title": "Synthetic Technical Fixture Source",
                "author": None,
            }
        ],
        "editions": editions
        or [
            {
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
                "language": "mixed",
                "licence": LicenceInfo(status=LicenceStatus.UNKNOWN).model_dump(mode="json"),
                "source_location": None,
                "edition_checksum": "a" * 64,
            }
        ],
        "files": files,
    }
    temp = CorpusManifest.model_validate(base)
    base["manifest_hash"] = compute_manifest_hash(temp)
    return base


def _write_json_fixture(corpus_dir: Path, name: str, records: list[dict]) -> tuple[Path, str]:
    path = corpus_dir / name
    content = json.dumps(records, ensure_ascii=False, indent=2).encode("utf-8")
    path.write_bytes(content)
    return path, _sha256_bytes(content)


def _write_csv_fixture(corpus_dir: Path, name: str, csv_text: str) -> tuple[Path, str]:
    path = corpus_dir / name
    content = csv_text.encode("utf-8")
    path.write_bytes(content)
    return path, _sha256_bytes(content)


def test_manifest_schema_rejects_unknown_fields_bad_refs_and_bad_sha() -> None:
    file_entry = {
        "relative_path": "data.json",
        "format": "json",
        "sha256": "b" * 64,
        "source_id": "FIXTURE_SRC",
        "edition_tag": "ED_A",
        "numbering_scheme": "SCHEME_1",
    }
    valid_dict = _build_signed_manifest_dict(files=[file_entry])
    manifest = CorpusManifest.model_validate(valid_dict)
    assert manifest.corpus_version == "v0.0.1-test"

    # Unknown field rejected
    bad_extra = dict(valid_dict, unexpected_field="nope")
    with pytest.raises(ValidationError):
        CorpusManifest.model_validate(bad_extra)

    # Invalid SHA-256 rejected
    bad_sha = dict(valid_dict)
    bad_sha["manifest_hash"] = "not-a-sha256"
    with pytest.raises(ValidationError):
        CorpusManifest.model_validate(bad_sha)

    # Missing source reference rejected
    bad_src_ref = dict(
        valid_dict,
        editions=[
            {
                "source_id": "MISSING_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
                "language": "sa",
                "licence": {"status": "UNKNOWN"},
                "edition_checksum": "a" * 64,
            }
        ],
    )
    with pytest.raises(ValidationError, match="unknown source_id"):
        CorpusManifest.model_validate(bad_src_ref)

    # Missing edition reference rejected
    bad_ed_ref = dict(valid_dict)
    bad_ed_ref["files"] = [dict(file_entry, edition_tag="MISSING_ED")]
    with pytest.raises(ValidationError, match="unknown edition"):
        CorpusManifest.model_validate(bad_ed_ref)

    # APPROVED manifest requires approved_by
    bad_approved = dict(valid_dict, approval_status="APPROVED", approved_by=None)
    with pytest.raises(ValidationError, match="approved_by"):
        CorpusManifest.model_validate(bad_approved)


def test_incorrect_manifest_hash_and_file_checksum_rejected(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    _, sha = _write_json_fixture(
        corpus_dir,
        "records.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "original_text": "अग्निः मूलम् ।",
            }
        ],
    )
    manifest_dict = _build_signed_manifest_dict(
        files=[
            {
                "relative_path": "records.json",
                "format": "json",
                "sha256": sha,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            }
        ]
    )

    # Tamper manifest_hash
    bad_manifest = dict(manifest_dict, manifest_hash="f" * 64)
    m_path = corpus_dir / "manifest_bad_hash.json"
    m_path.write_text(json.dumps(bad_manifest), encoding="utf-8")

    conn = get_connection(":memory:")
    init_db(conn)
    ingestor = CorpusIngestor(EvidenceRepository(conn))

    with pytest.raises(ManifestHashMismatchError):
        ingestor.ingest_manifest_file(m_path, corpus_dir)

    # Tamper file checksum
    bad_file_sha = _build_signed_manifest_dict(
        files=[
            {
                "relative_path": "records.json",
                "format": "json",
                "sha256": "c" * 64,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            }
        ]
    )
    m_path2 = corpus_dir / "manifest_bad_file.json"
    m_path2.write_text(json.dumps(bad_file_sha), encoding="utf-8")
    with pytest.raises(FileChecksumMismatchError):
        ingestor.ingest_manifest_file(m_path2, corpus_dir)
    conn.close()


def test_path_traversal_and_symlink_escape_rejected(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    outside_file = tmp_path / "outside.json"
    outside_bytes = b'[{"canonical_passage_ref":"X","source_locator":"L1","original_text":"test"}]'
    outside_file.write_bytes(outside_bytes)
    outside_sha = _sha256_bytes(outside_bytes)

    manifest_trav = _build_signed_manifest_dict(
        files=[
            {
                "relative_path": "../outside.json",
                "format": "json",
                "sha256": outside_sha,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            }
        ]
    )
    m_trav = corpus_dir / "manifest_trav.json"
    m_trav.write_text(json.dumps(manifest_trav), encoding="utf-8")

    conn = get_connection(":memory:")
    init_db(conn)
    ingestor = CorpusIngestor(EvidenceRepository(conn))

    with pytest.raises(UnsafeCorpusPathError):
        ingestor.ingest_manifest_file(m_trav, corpus_dir)

    # Symlink escape check (skip gracefully if Windows OS denies symlink creation)
    symlink_path = corpus_dir / "escape_link.json"
    try:
        symlink_path.symlink_to(outside_file)
    except OSError:
        conn.close()
        pytest.skip("OS environment does not permit creating symbolic links without elevation.")

    manifest_sym = _build_signed_manifest_dict(
        files=[
            {
                "relative_path": "escape_link.json",
                "format": "json",
                "sha256": outside_sha,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            }
        ]
    )
    m_sym = corpus_dir / "manifest_sym.json"
    m_sym.write_text(json.dumps(manifest_sym), encoding="utf-8")
    with pytest.raises(UnsafeCorpusPathError):
        ingestor.ingest_manifest_file(m_sym, corpus_dir)
    conn.close()


def test_valid_json_and_csv_ingestion_draft_only_and_no_corpus_activation(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    raw_sanskrit = "  अग्निः\u200d   मूलम् ।  "
    _, json_sha = _write_json_fixture(
        corpus_dir,
        "part1.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "language": "sa",
                "original_text": raw_sanskrit,
                "approved_translation": "Synthetic fixture one.",
                "evidence_tier": "T1",
            }
        ],
    )
    _, csv_sha = _write_csv_fixture(
        corpus_dir,
        "part2.csv",
        (
            "canonical_passage_ref,source_locator,language,original_text,approved_translation,evidence_tier\n"
            "FIXTURE:1:1:2,L002,sa-Latn,āyurvedaḥ śārīram,Synthetic fixture two.,T2\n"
        ),
    )

    manifest_dict = _build_signed_manifest_dict(
        files=[
            {
                "relative_path": "part1.json",
                "format": "json",
                "sha256": json_sha,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            },
            {
                "relative_path": "part2.csv",
                "format": "csv",
                "sha256": csv_sha,
                "source_id": "FIXTURE_SRC",
                "edition_tag": "ED_A",
                "numbering_scheme": "SCHEME_1",
            },
        ]
    )
    m_path = corpus_dir / "manifest.json"
    m_path.write_text(json.dumps(manifest_dict), encoding="utf-8")

    db_path = tmp_path / "ingest.db"
    conn = get_connection(db_path)
    init_db(conn)
    repo = EvidenceRepository(conn)
    ingestor = CorpusIngestor(repo)

    # Dry-run does not modify database
    dry = ingestor.ingest_manifest_file(m_path, corpus_dir, dry_run=True)
    assert dry.dry_run is True
    assert dry.records_validated == 2
    assert dry.records_inserted == 0
    assert conn.execute("SELECT COUNT(*) FROM evidence_records").fetchone()[0] == 0

    # Real ingestion
    report = ingestor.ingest_manifest_file(m_path, corpus_dir, ingested_by="test_runner")
    assert report.dry_run is False
    assert report.files_verified == 2
    assert report.records_inserted == 2
    assert report.verification_status == "DRAFT"
    assert report.corpus_activated is False

    # Verify verbatim original_text, DRAFT status, and inactive corpus_version
    rec1 = repo.get_by_evidence_id("FIXTURE_SRC__ED_A__SCHEME_1__L001__v0.0.1-test")
    rec2 = repo.get_by_evidence_id("FIXTURE_SRC__ED_A__SCHEME_1__L002__v0.0.1-test")
    assert rec1 is not None and rec1.original_text == raw_sanskrit
    assert rec1.verification_status == VerificationStatus.DRAFT
    assert rec2 is not None and rec2.verification_status == VerificationStatus.DRAFT

    cv = conn.execute(
        "SELECT is_active FROM corpus_versions WHERE version_id = 'v0.0.1-test'"
    ).fetchone()
    assert cv["is_active"] == 0
    conn.close()


def test_invalid_record_duplicate_and_whole_batch_rollback(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()

    # Case 1: Invalid record (attempts verification_status=APPROVED)
    _, bad_status_sha = _write_json_fixture(
        corpus_dir,
        "bad_status.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "original_text": "valid text",
                "verification_status": "APPROVED",
            }
        ],
    )
    m_bad = corpus_dir / "m_bad.json"
    m_bad.write_text(
        json.dumps(
            _build_signed_manifest_dict(
                files=[
                    {
                        "relative_path": "bad_status.json",
                        "format": "json",
                        "sha256": bad_status_sha,
                        "source_id": "FIXTURE_SRC",
                        "edition_tag": "ED_A",
                        "numbering_scheme": "SCHEME_1",
                    }
                ]
            )
        ),
        encoding="utf-8",
    )

    conn = get_connection(":memory:")
    init_db(conn)
    repo = EvidenceRepository(conn)
    ingestor = CorpusIngestor(repo)

    with pytest.raises(CorpusParseError, match="DRAFT"):
        ingestor.ingest_manifest_file(m_bad, corpus_dir)
    assert conn.execute("SELECT COUNT(*) FROM evidence_records").fetchone()[0] == 0

    # Case 2: Invalid evidence_id segment in row
    _, bad_id_sha = _write_json_fixture(
        corpus_dir,
        "bad_id.json",
        [
            {
                "evidence_id": "BAD__ID",
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "original_text": "valid text",
            }
        ],
    )
    m_bad_id = corpus_dir / "m_bad_id.json"
    m_bad_id.write_text(
        json.dumps(
            _build_signed_manifest_dict(
                files=[
                    {
                        "relative_path": "bad_id.json",
                        "format": "json",
                        "sha256": bad_id_sha,
                        "source_id": "FIXTURE_SRC",
                        "edition_tag": "ED_A",
                        "numbering_scheme": "SCHEME_1",
                    }
                ]
            )
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorpusParseError):
        ingestor.ingest_manifest_file(m_bad_id, corpus_dir)

    # Case 3: Duplicate evidence within batch
    _, dup_sha = _write_json_fixture(
        corpus_dir,
        "dup.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "original_text": "first",
            },
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L001",
                "original_text": "duplicate",
            },
        ],
    )
    m_dup = corpus_dir / "m_dup.json"
    m_dup.write_text(
        json.dumps(
            _build_signed_manifest_dict(
                files=[
                    {
                        "relative_path": "dup.json",
                        "format": "json",
                        "sha256": dup_sha,
                        "source_id": "FIXTURE_SRC",
                        "edition_tag": "ED_A",
                        "numbering_scheme": "SCHEME_1",
                    }
                ]
            )
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorpusParseError, match="Duplicate"):
        ingestor.ingest_manifest_file(m_dup, corpus_dir)

    # Case 4: Multi-file batch where second record fails at DB insert -> whole-batch rollback
    _, f1_sha = _write_json_fixture(
        corpus_dir,
        "good_first.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L010",
                "original_text": "first_should_rollback",
            },
            {
                "canonical_passage_ref": "FIXTURE:1:1:2",
                "source_locator": "L011",
                "original_text": "second_triggers_db_abort",
            },
        ],
    )
    m_rb = corpus_dir / "m_rb.json"
    m_rb.write_text(
        json.dumps(
            _build_signed_manifest_dict(
                files=[
                    {
                        "relative_path": "good_first.json",
                        "format": "json",
                        "sha256": f1_sha,
                        "source_id": "FIXTURE_SRC",
                        "edition_tag": "ED_A",
                        "numbering_scheme": "SCHEME_1",
                    }
                ]
            )
        ),
        encoding="utf-8",
    )
    with conn:
        conn.execute(
            """
            CREATE TRIGGER _abort_second_insert BEFORE INSERT ON evidence_records
            WHEN NEW.source_locator = 'L011'
            BEGIN
                SELECT RAISE(ABORT, 'simulated_mid_batch_db_failure');
            END;
            """
        )

    with pytest.raises(Exception, match="simulated_mid_batch_db_failure"):
        ingestor.ingest_manifest_file(m_rb, corpus_dir)

    # First record MUST be rolled back too (0 records, 0 corpus_versions, 0 sources)
    assert conn.execute("SELECT COUNT(*) FROM evidence_records").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM corpus_versions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0
    conn.close()


def test_cli_dry_run_and_ingest(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "corpus"
    corpus_dir.mkdir()
    _, sha = _write_json_fixture(
        corpus_dir,
        "cli.json",
        [
            {
                "canonical_passage_ref": "FIXTURE:1:1:1",
                "source_locator": "L_CLI_1",
                "original_text": "cli_fixture_text",
            }
        ],
    )
    m_path = corpus_dir / "manifest.json"
    m_path.write_text(
        json.dumps(
            _build_signed_manifest_dict(
                files=[
                    {
                        "relative_path": "cli.json",
                        "format": "json",
                        "sha256": sha,
                        "source_id": "FIXTURE_SRC",
                        "edition_tag": "ED_A",
                        "numbering_scheme": "SCHEME_1",
                    }
                ]
            )
        ),
        encoding="utf-8",
    )

    db_path = tmp_path / "cli_test.db"
    assert cli_main(["--manifest", str(m_path), "--db-path", str(db_path), "--dry-run"]) == 0
    assert not db_path.exists()

    assert cli_main(["--manifest", str(m_path), "--db-path", str(db_path)]) == 0
    assert db_path.exists()
