"""Normalized SQLite + external-content FTS5 schema and explicit schema versioning."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

SCHEMA_VERSION = 4


class SchemaVersionError(RuntimeError):
    """Raised when the database schema version is invalid or unsupported."""


class UnsupportedSchemaVersionError(SchemaVersionError):
    """Raised when a database has a newer schema version than this code supports."""


class MigrationBackupError(RuntimeError):
    """Raised when pre-migration WAL checkpoint, backup, or backup verification fails."""


_V1_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS schema_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sources (
        source_id TEXT PRIMARY KEY,
        source_title TEXT NOT NULL,
        author TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS source_editions (
        edition_id TEXT PRIMARY KEY,
        source_id TEXT NOT NULL REFERENCES sources(source_id) ON DELETE RESTRICT,
        edition_tag TEXT NOT NULL,
        numbering_scheme TEXT NOT NULL,
        licence_status TEXT NOT NULL CHECK (
            licence_status IN ('PUBLIC_DOMAIN', 'VERIFIED_OPEN', 'PENDING_REVIEW', 'UNKNOWN')
        ),
        licence_name TEXT,
        licence_notes TEXT,
        source_location TEXT,
        checksum TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (source_id, edition_tag, numbering_scheme)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS corpus_versions (
        version_id TEXT PRIMARY KEY,
        manifest_hash TEXT NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
        approved_by TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS evidence_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        evidence_id TEXT NOT NULL UNIQUE,
        canonical_passage_ref TEXT NOT NULL,
        edition_id TEXT NOT NULL REFERENCES source_editions(edition_id) ON DELETE RESTRICT,
        corpus_version TEXT NOT NULL REFERENCES corpus_versions(version_id) ON DELETE RESTRICT,
        source_locator TEXT NOT NULL,
        language TEXT NOT NULL,
        original_text TEXT NOT NULL,
        approved_translation TEXT,
        evidence_tier TEXT NOT NULL CHECK (evidence_tier IN ('T1', 'T2', 'T3', 'T4', 'T5')),
        verification_status TEXT NOT NULL CHECK (
            verification_status IN ('DRAFT', 'EXPERT_REVIEWED', 'APPROVED', 'DEPRECATED')
        ),
        provenance_json TEXT NOT NULL,
        supporting_premise_ids_json TEXT NOT NULL DEFAULT '[]',
        norm_devanagari TEXT NOT NULL DEFAULT '',
        norm_iast TEXT NOT NULL DEFAULT '',
        folded_latin TEXT NOT NULL DEFAULT '',
        norm_translation TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        UNIQUE (edition_id, source_locator, corpus_version)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_evidence_canonical_ref
        ON evidence_records (canonical_passage_ref)
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_evidence_status_tier_corpus
        ON evidence_records (verification_status, evidence_tier, corpus_version)
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS evidence_fts USING fts5(
        evidence_id UNINDEXED,
        norm_devanagari,
        norm_iast,
        folded_latin,
        norm_translation,
        content='evidence_records',
        content_rowid='id',
        tokenize='unicode61 remove_diacritics 2'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS evidence_records_ai AFTER INSERT ON evidence_records BEGIN
        INSERT INTO evidence_fts (
            rowid, evidence_id, norm_devanagari, norm_iast, folded_latin, norm_translation
        ) VALUES (
            new.id, new.evidence_id, new.norm_devanagari, new.norm_iast, new.folded_latin, new.norm_translation
        );
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS evidence_records_ad AFTER DELETE ON evidence_records BEGIN
        INSERT INTO evidence_fts (
            evidence_fts, rowid, evidence_id, norm_devanagari, norm_iast, folded_latin, norm_translation
        ) VALUES (
            'delete', old.id, old.evidence_id, old.norm_devanagari, old.norm_iast, old.folded_latin, old.norm_translation
        );
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS evidence_records_au AFTER UPDATE ON evidence_records BEGIN
        INSERT INTO evidence_fts (
            evidence_fts, rowid, evidence_id, norm_devanagari, norm_iast, folded_latin, norm_translation
        ) VALUES (
            'delete', old.id, old.evidence_id, old.norm_devanagari, old.norm_iast, old.folded_latin, old.norm_translation
        );
        INSERT INTO evidence_fts (
            rowid, evidence_id, norm_devanagari, norm_iast, folded_latin, norm_translation
        ) VALUES (
            new.id, new.evidence_id, new.norm_devanagari, new.norm_iast, new.folded_latin, new.norm_translation
        );
    END
    """,
)

_DDL_V1 = ";\n".join(stmt.strip() for stmt in _V1_DDL_STATEMENTS) + ";"

_V2_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS safety_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rule_id TEXT NOT NULL,
        rule_version INTEGER NOT NULL CHECK (rule_version >= 1),
        supersedes_rule_pk INTEGER REFERENCES safety_rules(id) ON DELETE RESTRICT,
        category TEXT NOT NULL CHECK (
            category IN ('GARBHINI', 'BALA', 'VRIDDHA', 'VIRUDDHA_AHARA', 'RITU', 'RED_FLAG')
        ),
        condition_json TEXT NOT NULL,
        action TEXT NOT NULL CHECK (action IN ('WARN', 'BLOCK', 'REFER')),
        message TEXT NOT NULL,
        priority INTEGER NOT NULL DEFAULT 100 CHECK (priority >= 0),
        edition_tag TEXT NOT NULL,
        corpus_version TEXT NOT NULL REFERENCES corpus_versions(version_id) ON DELETE RESTRICT,
        provenance_json TEXT NOT NULL,
        author_id TEXT NOT NULL,
        reviewer_id TEXT,
        approval_status TEXT NOT NULL DEFAULT 'DRAFT' CHECK (
            approval_status IN ('DRAFT', 'EXPERT_REVIEWED', 'APPROVED', 'DEPRECATED')
        ),
        enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
        is_active INTEGER NOT NULL DEFAULT 0 CHECK (is_active IN (0, 1)),
        is_synthetic_test_only INTEGER NOT NULL DEFAULT 0 CHECK (is_synthetic_test_only IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        approved_at TEXT,
        deprecated_at TEXT,
        UNIQUE (rule_id, rule_version),
        CHECK (
            is_active = 0
            OR (approval_status = 'APPROVED' AND enabled = 1 AND is_synthetic_test_only = 0)
        ),
        CHECK (
            approval_status != 'APPROVED'
            OR (
                reviewer_id IS NOT NULL
                AND reviewer_id != author_id
                AND approved_at IS NOT NULL
                AND is_synthetic_test_only = 0
            )
        )
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_safety_rules_single_active
        ON safety_rules (rule_id)
        WHERE is_active = 1
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_safety_rules_cat_status
        ON safety_rules (category, approval_status, is_active)
    """,
    """
    CREATE TABLE IF NOT EXISTS safety_rule_evidence (
        rule_pk INTEGER NOT NULL REFERENCES safety_rules(id) ON DELETE CASCADE,
        evidence_id TEXT NOT NULL REFERENCES evidence_records(evidence_id) ON DELETE RESTRICT,
        attached_at TEXT NOT NULL,
        PRIMARY KEY (rule_pk, evidence_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_safety_rule_evidence_eid
        ON safety_rule_evidence (evidence_id)
    """,
)


def _migrate_v1_to_v2(conn: sqlite3.Connection) -> None:
    """Additive schema migration from version 1 to version 2 without executescript()."""
    for stmt in _V2_DDL_STATEMENTS:
        conn.execute(stmt)


_V3_DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS evidence_embeddings (
        evidence_id TEXT NOT NULL REFERENCES evidence_records(evidence_id) ON DELETE CASCADE,
        corpus_version TEXT NOT NULL REFERENCES corpus_versions(version_id) ON DELETE RESTRICT,
        embedding_model_id TEXT NOT NULL,
        dimension INTEGER NOT NULL CHECK (dimension > 0),
        vector_blob BLOB NOT NULL,
        text_checksum TEXT NOT NULL CHECK (length(text_checksum) = 64),
        created_at TEXT NOT NULL,
        PRIMARY KEY (evidence_id, embedding_model_id)
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_evidence_embeddings_corpus_model
        ON evidence_embeddings (corpus_version, embedding_model_id)
    """,
)


def _migrate_v2_to_v3(conn: sqlite3.Connection) -> None:
    """Additive schema migration from version 2 to version 3 for evidence_embeddings."""
    for stmt in _V3_DDL_STATEMENTS:
        conn.execute(stmt)


_V4_DDL_STATEMENTS: tuple[str, ...] = (
    """
    ALTER TABLE evidence_records ADD COLUMN passage_role TEXT DEFAULT NULL
        CHECK (passage_role IS NULL OR passage_role IN (
            'MULA_VERSE', 'MULA_HALF_VERSE', 'MULA_PROSE', 'COMMENTARY',
            'QUOTATION', 'CROSS_REFERENCE', 'EDITORIAL_MATERIAL', 'UNCERTAIN'
        ))
    """,
    """
    ALTER TABLE evidence_records ADD COLUMN segment_part TEXT DEFAULT NULL
        CHECK (segment_part IS NULL OR segment_part IN ('FULL', 'AB', 'CD', 'PROSE', 'OTHER'))
    """,
    """
    ALTER TABLE evidence_records ADD COLUMN parent_passage_ref TEXT DEFAULT NULL
    """,
    """
    ALTER TABLE evidence_records ADD COLUMN sequence_order INTEGER DEFAULT NULL
        CHECK (sequence_order IS NULL OR sequence_order >= 0)
    """,
    """
    ALTER TABLE evidence_records ADD COLUMN bracket_local_locator TEXT DEFAULT NULL
    """,
    """
    ALTER TABLE evidence_records ADD COLUMN attributed_source TEXT DEFAULT NULL
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_id_edition_composite
        ON evidence_records (evidence_id, edition_id)
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_evidence_edition_corpus_seq
        ON evidence_records (edition_id, corpus_version, sequence_order)
        WHERE sequence_order IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_evidence_parent_seq
        ON evidence_records (edition_id, parent_passage_ref, sequence_order)
    """,
    """
    CREATE TABLE IF NOT EXISTS scholar_review_cases (
        case_id TEXT PRIMARY KEY,
        package_id TEXT NOT NULL,
        edition_id TEXT NOT NULL REFERENCES source_editions(edition_id) ON DELETE RESTRICT,
        chapter_number INTEGER,
        printed_page TEXT,
        archive_leaf INTEGER,
        target_evidence_id TEXT,
        active_review_cycle INTEGER NOT NULL DEFAULT 1 CHECK (active_review_cycle >= 1),
        current_review_status TEXT NOT NULL DEFAULT 'PENDING_SCHOLAR_REVIEW' CHECK (
            current_review_status IN (
                'PENDING_SCHOLAR_REVIEW', 'PRIMARY_REVIEW_COMPLETE',
                'INDEPENDENT_REVIEW_COMPLETE', 'HUMAN_REVIEW_AGREED',
                'REVIEW_DISAGREEMENT', 'PENDING_ADJUDICATION',
                'ADJUDICATED', 'UNCERTAIN_REQUIRES_FURTHER_RESEARCH'
            )
        ),
        final_classification TEXT CHECK (
            final_classification IS NULL OR final_classification IN (
                'MULA_VERSE', 'MULA_HALF_VERSE', 'MULA_PROSE', 'COMMENTARY',
                'QUOTATION', 'CROSS_REFERENCE', 'EDITORIAL_MATERIAL',
                'UNCERTAIN_REQUIRES_FURTHER_RESEARCH'
            )
        ),
        final_canonical_locator TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (target_evidence_id, edition_id)
            REFERENCES evidence_records(evidence_id, edition_id) ON DELETE RESTRICT,
        CHECK (
            (current_review_status IN (
                'HUMAN_REVIEW_AGREED', 'ADJUDICATED', 'UNCERTAIN_REQUIRES_FURTHER_RESEARCH'
             ) AND final_classification IS NOT NULL)
            OR (current_review_status NOT IN (
                'HUMAN_REVIEW_AGREED', 'ADJUDICATED', 'UNCERTAIN_REQUIRES_FURTHER_RESEARCH'
             ) AND final_classification IS NULL AND final_canonical_locator IS NULL)
        )
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scholar_review_events (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        case_id TEXT NOT NULL REFERENCES scholar_review_cases(case_id) ON DELETE RESTRICT,
        review_cycle INTEGER NOT NULL CHECK (review_cycle >= 1),
        event_type TEXT NOT NULL CHECK (event_type IN ('REVIEW', 'ESCALATION')),
        reviewer_role TEXT CHECK (
            reviewer_role IS NULL OR reviewer_role IN ('PRIMARY', 'INDEPENDENT', 'ADJUDICATOR')
        ),
        actor_role TEXT NOT NULL CHECK (
            actor_role IN ('PRIMARY', 'INDEPENDENT', 'ADJUDICATOR', 'COORDINATOR')
        ),
        actor_id TEXT NOT NULL CHECK (length(trim(actor_id)) > 0),
        qualification TEXT,
        review_date TEXT,
        identity_verification_mode TEXT NOT NULL DEFAULT 'UNAUTHENTICATED_RECORD'
            CHECK (identity_verification_mode IN ('UNAUTHENTICATED_RECORD')),
        supersedes_event_id INTEGER REFERENCES scholar_review_events(event_id) ON DELETE RESTRICT,
        supersession_type TEXT DEFAULT NULL CHECK (
            supersession_type IS NULL OR supersession_type IN (
                'SELF_CORRECTION', 'ROLE_REASSIGNMENT', 'REOPEN_CORRECTION'
            )
        ),
        reassigned_by TEXT DEFAULT NULL,
        reassignment_reason TEXT DEFAULT NULL,
        is_provisional INTEGER NOT NULL DEFAULT 1 CHECK (is_provisional IN (0, 1)),
        classification_decision TEXT CHECK (
            classification_decision IS NULL OR classification_decision IN (
                'MULA_VERSE', 'MULA_HALF_VERSE', 'MULA_PROSE', 'COMMENTARY',
                'QUOTATION', 'CROSS_REFERENCE', 'EDITORIAL_MATERIAL',
                'UNCERTAIN_REQUIRES_FURTHER_RESEARCH'
            )
        ),
        canonical_locator_decision TEXT,
        written_rationale TEXT NOT NULL CHECK (length(trim(written_rationale)) > 0),
        supporting_references_json TEXT NOT NULL DEFAULT '[]',
        created_at TEXT NOT NULL,
        CHECK (
            (supersedes_event_id IS NULL AND supersession_type IS NULL)
            OR (supersedes_event_id IS NOT NULL AND supersession_type IS NOT NULL)
        ),
        CHECK (
            (supersession_type = 'ROLE_REASSIGNMENT'
             AND reassigned_by IS NOT NULL AND length(trim(reassigned_by)) > 0
             AND reassignment_reason IS NOT NULL AND length(trim(reassignment_reason)) > 0)
            OR (supersession_type IS DISTINCT FROM 'ROLE_REASSIGNMENT'
                AND reassigned_by IS NULL AND reassignment_reason IS NULL)
        ),
        CHECK (
            (event_type = 'REVIEW' AND reviewer_role IS NOT NULL AND actor_role = reviewer_role
             AND classification_decision IS NOT NULL)
            OR (event_type = 'ESCALATION' AND reviewer_role IS NULL
                AND actor_role IN ('PRIMARY', 'INDEPENDENT', 'COORDINATOR')
                AND classification_decision IS NULL AND canonical_locator_decision IS NULL
                AND is_provisional = 0 AND supersedes_event_id IS NULL)
        )
    )
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_review_events_cycle_initial
        ON scholar_review_events (case_id, review_cycle, event_type, COALESCE(reviewer_role, ''))
        WHERE supersedes_event_id IS NULL
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_review_events_linear_chain
        ON scholar_review_events (supersedes_event_id)
        WHERE supersedes_event_id IS NOT NULL
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_review_events_case_cycle
        ON scholar_review_events (case_id, review_cycle, event_id)
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_review_events_no_update
    BEFORE UPDATE ON scholar_review_events BEGIN
        SELECT RAISE(ABORT, 'scholar_review_events is append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_review_events_no_delete
    BEFORE DELETE ON scholar_review_events BEGIN
        SELECT RAISE(ABORT, 'scholar_review_events is append-only');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_review_cases_valid_cycle_increment
    BEFORE UPDATE OF active_review_cycle ON scholar_review_cases BEGIN
        SELECT RAISE(ABORT, 'active_review_cycle may only increment by 1 from a completed case')
        WHERE NEW.active_review_cycle != OLD.active_review_cycle + 1
           OR OLD.current_review_status NOT IN ('HUMAN_REVIEW_AGREED', 'ADJUDICATED');
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_review_events_enforce_supersession
    BEFORE INSERT ON scholar_review_events BEGIN
        SELECT RAISE(ABORT, 'review_cycle must match scholar_review_cases.active_review_cycle')
        WHERE NEW.review_cycle != (
            SELECT active_review_cycle FROM scholar_review_cases WHERE case_id = NEW.case_id
        );

        SELECT RAISE(ABORT, 'supersedes_event_id must reference same case, REVIEW event_type, and reviewer_role')
        WHERE NEW.supersedes_event_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM scholar_review_events p
            WHERE p.event_id = NEW.supersedes_event_id
              AND p.case_id = NEW.case_id
              AND p.event_type = 'REVIEW'
              AND NEW.event_type = 'REVIEW'
              AND p.reviewer_role = NEW.reviewer_role
        );

        SELECT RAISE(ABORT, 'SELF_CORRECTION requires same review_cycle and same actor_id')
        WHERE NEW.supersession_type = 'SELF_CORRECTION' AND NOT EXISTS (
            SELECT 1 FROM scholar_review_events p
            WHERE p.event_id = NEW.supersedes_event_id
              AND p.review_cycle = NEW.review_cycle
              AND p.actor_id = NEW.actor_id
        );

        SELECT RAISE(ABORT, 'ROLE_REASSIGNMENT requires same review_cycle and different actor_id')
        WHERE NEW.supersession_type = 'ROLE_REASSIGNMENT' AND NOT EXISTS (
            SELECT 1 FROM scholar_review_events p
            WHERE p.event_id = NEW.supersedes_event_id
              AND p.review_cycle = NEW.review_cycle
              AND p.actor_id != NEW.actor_id
        );

        SELECT RAISE(ABORT, 'REOPEN_CORRECTION requires prior cycle, same actor_id, and PRIMARY/INDEPENDENT role')
        WHERE NEW.supersession_type = 'REOPEN_CORRECTION' AND (
            NEW.reviewer_role NOT IN ('PRIMARY', 'INDEPENDENT')
            OR NOT EXISTS (
                SELECT 1 FROM scholar_review_events p
                WHERE p.event_id = NEW.supersedes_event_id
                  AND p.review_cycle < NEW.review_cycle
                  AND p.actor_id = NEW.actor_id
            )
        );
    END
    """,
)


def _migrate_v3_to_v4(conn: sqlite3.Connection) -> None:
    """Additive schema migration from version 3 to version 4 for passage structure and scholarly review."""
    for stmt in _V4_DDL_STATEMENTS:
        conn.execute(stmt)


# Explicit migration registry for schema upgrades (version -> callable(conn)).
MIGRATIONS: dict[int, Callable[[sqlite3.Connection], None]] = {
    2: _migrate_v1_to_v2,
    3: _migrate_v2_to_v3,
    4: _migrate_v3_to_v4,
}


def get_schema_version(conn: sqlite3.Connection) -> int | None:
    """Return current integer schema_version from schema_meta, or None if uninitialized."""
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_meta'"
    ).fetchone()
    if row is None:
        return None

    meta_row = conn.execute(
        "SELECT value FROM schema_meta WHERE key = 'schema_version'"
    ).fetchone()
    if meta_row is None:
        return None
    try:
        return int(meta_row["value"])
    except (TypeError, ValueError) as exc:
        raise SchemaVersionError(f"Corrupt schema_version value: {meta_row['value']!r}") from exc


def _run_with_tx_ownership(conn: sqlite3.Connection, fn: Callable[[], None]) -> None:
    """Execute DDL/migration work in an owned transaction or a caller-preserving savepoint."""
    if conn.in_transaction:
        conn.execute("SAVEPOINT ayurpramana_init_db")
        try:
            fn()
            conn.execute("RELEASE SAVEPOINT ayurpramana_init_db")
        except Exception:
            conn.execute("ROLLBACK TO SAVEPOINT ayurpramana_init_db")
            conn.execute("RELEASE SAVEPOINT ayurpramana_init_db")
            raise
        return

    conn.execute("BEGIN")
    try:
        fn()
        conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise


def _next_unique_backup_path(db_path: Path, target_version: int) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = db_path.parent / f"{db_path.name}.pre_v{target_version}.{stamp}.bak"
    if not base.exists():
        return base
    for idx in range(1, 1000):
        candidate = db_path.parent / f"{db_path.name}.pre_v{target_version}.{stamp}.{idx}.bak"
        if not candidate.exists():
            return candidate
    raise MigrationBackupError("Could not allocate a unique pre-migration backup filename.")


def create_pre_migration_backup(conn: sqlite3.Connection, db_path: Path, target_version: int) -> Path:
    """Checkpoint WAL, create a non-overwriting SQLite backup, and verify backup integrity."""
    try:
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    except sqlite3.Error as exc:
        raise MigrationBackupError(
            f"WAL checkpoint failed before migration: {type(exc).__name__}."
        ) from exc

    if row is not None and len(row) >= 1 and row[0] != 0:
        raise MigrationBackupError(
            "Database has active connections; WAL checkpoint returned busy."
        )

    backup_path = _next_unique_backup_path(db_path, target_version)
    dst_conn: sqlite3.Connection | None = None
    try:
        # Reserve filename exclusively before opening sqlite3 connection
        with backup_path.open("xb"):
            pass
        dst_conn = sqlite3.connect(str(backup_path), timeout=10.0)
        conn.backup(dst_conn)
        dst_conn.close()
        dst_conn = None

        verify_conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
        try:
            check = verify_conn.execute("PRAGMA integrity_check").fetchone()
        finally:
            verify_conn.close()

        if check is None or check[0] != "ok":
            raise MigrationBackupError("Pre-migration backup failed PRAGMA integrity_check.")
    except MigrationBackupError:
        raise
    except Exception as exc:
        if dst_conn is not None:
            dst_conn.close()
        raise MigrationBackupError(
            f"Failed to create pre-migration backup: {type(exc).__name__}."
        ) from exc

    return backup_path


def init_db(conn: sqlite3.Connection) -> int:
    """Initialize or migrate the SQLite database safely and return schema version."""
    conn.execute("PRAGMA foreign_keys = ON")
    current_version = get_schema_version(conn)

    if current_version is None:
        def _init_fresh() -> None:
            for stmt in _V1_DDL_STATEMENTS:
                conn.execute(stmt)
            _migrate_v1_to_v2(conn)
            _migrate_v2_to_v3(conn)
            _migrate_v3_to_v4(conn)
            conn.execute(
                "INSERT INTO schema_meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )

        _run_with_tx_ownership(conn, _init_fresh)
        return SCHEMA_VERSION

    if current_version == SCHEMA_VERSION:
        return current_version

    if current_version > SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"Database schema version {current_version} is newer than supported version {SCHEMA_VERSION}."
        )

    # For file-backed databases, create a verified non-overwriting backup before migrating.
    if not conn.in_transaction:
        db_list = conn.execute("PRAGMA database_list").fetchall()
        main_file = next((row[2] for row in db_list if row[1] == "main"), "")
        if main_file:
            create_pre_migration_backup(conn, Path(main_file), SCHEMA_VERSION)

    def _run_migrations() -> None:
        for target_version in range(current_version + 1, SCHEMA_VERSION + 1):
            migration = MIGRATIONS.get(target_version)
            if migration is None:
                raise SchemaVersionError(
                    f"Missing migration step from version {target_version - 1} to {target_version}."
                )
            migration(conn)
            conn.execute(
                "UPDATE schema_meta SET value = ? WHERE key = 'schema_version'",
                (str(target_version),),
            )

    _run_with_tx_ownership(conn, _run_migrations)
    return SCHEMA_VERSION
