"""Repository for Pramana evidence storage, approval governance, and FTS5 retrieval.

SECURITY LIMITATION:
There is no user authentication or role-based access control (RBAC) system yet.
`reviewer_id` in `approve_record()` is caller-supplied and NOT cryptographically
authenticated. Real reviewer authorisation must be wired to an authenticated
identity and permission system in a future task.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from contextlib import nullcontext
from datetime import datetime, timezone

from app.schemas.evidence import (
    ApprovalRequest,
    EvidenceCreate,
    EvidenceRecord,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    PassageRole,
    ProvenanceInfo,
    SegmentPart,
    VerificationStatus,
)
from app.services.text_normalization import (
    fold_iast_to_latin,
    normalize_devanagari,
    normalize_for_search,
    sanitize_fts_query,
)


class DuplicateEvidenceError(ValueError):
    """Raised when attempting to insert a duplicate evidence_id or edition locator."""


class EvidenceNotFoundError(LookupError):
    """Raised when an expected evidence_id or parent reference does not exist."""


class ApprovalGovernanceError(ValueError):
    """Raised when an approval request violates two-person governance or lifecycle rules."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _edition_pk(source_id: str, edition_tag: str, numbering_scheme: str) -> str:
    return f"{source_id}__{edition_tag}__{numbering_scheme}"


class EvidenceRepository:
    """Transactional SQLite + external-content FTS5 repository for Pramana evidence."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _has_v4_passage_columns(self) -> bool:
        cols = {
            row[1] for row in self.conn.execute("PRAGMA table_info(evidence_records)").fetchall()
        }
        return "passage_role" in cols

    def register_corpus_version(
        self,
        *,
        version_id: str,
        manifest_hash: str,
        is_active: bool = True,
        approved_by: str | None = None,
        auto_commit: bool = True,
    ) -> None:
        """Register a corpus version if not already present."""
        tx = self.conn if auto_commit else nullcontext()
        with tx:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO corpus_versions (
                    version_id, manifest_hash, is_active, approved_by, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (version_id, manifest_hash, 1 if is_active else 0, approved_by, _utc_now_iso()),
            )

    def register_source_and_edition(
        self,
        *,
        source_id: str,
        source_title: str,
        author: str | None,
        edition_tag: str,
        numbering_scheme: str,
        licence: LicenceInfo,
        source_location: str | None,
        checksum: str,
        auto_commit: bool = True,
    ) -> str:
        """Register a source and edition (keeping source and edition identities separate)."""
        edition_id = _edition_pk(source_id, edition_tag, numbering_scheme)
        now = _utc_now_iso()
        tx = self.conn if auto_commit else nullcontext()
        with tx:
            self.conn.execute(
                """
                INSERT OR IGNORE INTO sources (source_id, source_title, author, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (source_id, source_title, author, now),
            )
            self.conn.execute(
                """
                INSERT OR IGNORE INTO source_editions (
                    edition_id, source_id, edition_tag, numbering_scheme,
                    licence_status, licence_name, licence_notes, source_location, checksum, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    edition_id,
                    source_id,
                    edition_tag,
                    numbering_scheme,
                    licence.status.value,
                    licence.name,
                    licence.notes,
                    source_location,
                    checksum,
                    now,
                ),
            )
        return edition_id

    def insert_draft(self, record: EvidenceCreate, *, auto_commit: bool = True) -> EvidenceRecord:
        """Validate and insert a new DRAFT evidence record and sync FTS5 transactionally."""
        validated = EvidenceCreate.model_validate(record)
        edition_id = _edition_pk(
            validated.source_id, validated.edition_tag, validated.numbering_scheme
        )

        # Ensure parent source_edition and corpus_version exist (or raise IntegrityError if missing).
        search_fields = normalize_for_search(
            validated.original_text,
            validated.approved_translation,
            validated.language,
        )
        now = _utc_now_iso()
        provenance_json = validated.provenance.model_dump_json()
        premises_json = json.dumps(validated.supporting_premise_ids)

        tx = self.conn if auto_commit else nullcontext()
        has_v4 = self._has_v4_passage_columns()
        try:
            with tx:
                if has_v4:
                    self.conn.execute(
                        """
                        INSERT INTO evidence_records (
                            evidence_id, canonical_passage_ref, edition_id, corpus_version,
                            source_locator, language, original_text, approved_translation,
                            evidence_tier, verification_status, provenance_json,
                            supporting_premise_ids_json, norm_devanagari, norm_iast,
                            folded_latin, norm_translation, created_at, updated_at,
                            passage_role, segment_part, parent_passage_ref,
                            sequence_order, bracket_local_locator, attributed_source
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            validated.evidence_id,
                            validated.canonical_passage_ref,
                            edition_id,
                            validated.corpus_version,
                            validated.source_locator,
                            validated.language,
                            validated.original_text,
                            validated.approved_translation,
                            validated.evidence_tier.value,
                            VerificationStatus.DRAFT.value,
                            provenance_json,
                            premises_json,
                            search_fields.norm_devanagari,
                            search_fields.norm_iast,
                            search_fields.folded_latin,
                            search_fields.norm_translation,
                            now,
                            now,
                            validated.passage_role.value if validated.passage_role else None,
                            validated.segment_part.value if validated.segment_part else None,
                            validated.parent_passage_ref,
                            validated.sequence_order,
                            validated.bracket_local_locator,
                            validated.attributed_source,
                        ),
                    )
                else:
                    self.conn.execute(
                        """
                        INSERT INTO evidence_records (
                            evidence_id, canonical_passage_ref, edition_id, corpus_version,
                            source_locator, language, original_text, approved_translation,
                            evidence_tier, verification_status, provenance_json,
                            supporting_premise_ids_json, norm_devanagari, norm_iast,
                            folded_latin, norm_translation, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            validated.evidence_id,
                            validated.canonical_passage_ref,
                            edition_id,
                            validated.corpus_version,
                            validated.source_locator,
                            validated.language,
                            validated.original_text,
                            validated.approved_translation,
                            validated.evidence_tier.value,
                            VerificationStatus.DRAFT.value,
                            provenance_json,
                            premises_json,
                            search_fields.norm_devanagari,
                            search_fields.norm_iast,
                            search_fields.folded_latin,
                            search_fields.norm_translation,
                            now,
                            now,
                        ),
                    )
        except sqlite3.IntegrityError as exc:
            msg = str(exc).lower()
            if "unique" in msg or "primary key" in msg:
                raise DuplicateEvidenceError(
                    f"Duplicate evidence_id or edition locator: {validated.evidence_id}"
                ) from exc
            raise

        stored = self.get_by_evidence_id(validated.evidence_id)
        if stored is None:  # pragma: no cover
            raise RuntimeError("Inserted record could not be read back.")
        return stored

    def approve_record(self, evidence_id: str, approval: ApprovalRequest) -> EvidenceRecord:
        """Promote a DRAFT or EXPERT_REVIEWED record to APPROVED with two-person check."""
        validated_approval = ApprovalRequest.model_validate(approval)
        existing = self.get_by_evidence_id(evidence_id)
        if existing is None:
            raise EvidenceNotFoundError(f"Evidence record not found: {evidence_id}")

        if existing.verification_status not in {
            VerificationStatus.DRAFT,
            VerificationStatus.EXPERT_REVIEWED,
        }:
            raise ApprovalGovernanceError(
                f"Cannot approve record in status {existing.verification_status.value}."
            )

        if validated_approval.reviewer_id == existing.provenance.ingested_by:
            raise ApprovalGovernanceError(
                "reviewer_id must differ from provenance.ingested_by (two-person review required)."
            )
        if existing.author is not None and validated_approval.reviewer_id == existing.author:
            raise ApprovalGovernanceError(
                "reviewer_id must differ from record author."
            )

        updated_provenance = existing.provenance.model_copy(
            update={
                "reviewer_id": validated_approval.reviewer_id,
                "reviewed_at": validated_approval.reviewed_at,
            }
        )

        with self.conn:
            self.conn.execute(
                """
                UPDATE evidence_records
                SET verification_status = ?, provenance_json = ?, updated_at = ?
                WHERE evidence_id = ?
                """,
                (
                    VerificationStatus.APPROVED.value,
                    updated_provenance.model_dump_json(),
                    _utc_now_iso(),
                    evidence_id,
                ),
            )

        updated = self.get_by_evidence_id(evidence_id)
        assert updated is not None
        return updated

    def deprecate_record(self, evidence_id: str) -> EvidenceRecord:
        """Mark an existing evidence record as DEPRECATED."""
        existing = self.get_by_evidence_id(evidence_id)
        if existing is None:
            raise EvidenceNotFoundError(f"Evidence record not found: {evidence_id}")

        with self.conn:
            self.conn.execute(
                """
                UPDATE evidence_records
                SET verification_status = ?, updated_at = ?
                WHERE evidence_id = ?
                """,
                (VerificationStatus.DEPRECATED.value, _utc_now_iso(), evidence_id),
            )
        updated = self.get_by_evidence_id(evidence_id)
        assert updated is not None
        return updated

    def update_record(
        self,
        evidence_id: str,
        *,
        original_text: str | None = None,
        approved_translation: str | None = None,
    ) -> EvidenceRecord:
        """Update text/translation and re-sync normalized FTS5 fields transactionally."""
        existing = self.get_by_evidence_id(evidence_id)
        if existing is None:
            raise EvidenceNotFoundError(f"Evidence record not found: {evidence_id}")

        new_original = existing.original_text if original_text is None else original_text
        if not new_original.strip():
            raise ValueError("original_text must contain non-whitespace content.")
        new_translation = (
            existing.approved_translation
            if approved_translation is None
            else approved_translation
        )

        search_fields = normalize_for_search(new_original, new_translation, existing.language)

        with self.conn:
            self.conn.execute(
                """
                UPDATE evidence_records
                SET original_text = ?,
                    approved_translation = ?,
                    norm_devanagari = ?,
                    norm_iast = ?,
                    folded_latin = ?,
                    norm_translation = ?,
                    updated_at = ?
                WHERE evidence_id = ?
                """,
                (
                    new_original,
                    new_translation,
                    search_fields.norm_devanagari,
                    search_fields.norm_iast,
                    search_fields.folded_latin,
                    search_fields.norm_translation,
                    _utc_now_iso(),
                    evidence_id,
                ),
            )
        updated = self.get_by_evidence_id(evidence_id)
        assert updated is not None
        return updated

    def delete_record(self, evidence_id: str) -> None:
        """Delete an evidence record and synchronize FTS5 via AFTER DELETE trigger."""
        with self.conn:
            cur = self.conn.execute(
                "DELETE FROM evidence_records WHERE evidence_id = ?",
                (evidence_id,),
            )
            if cur.rowcount == 0:
                raise EvidenceNotFoundError(f"Evidence record not found: {evidence_id}")

    def get_by_evidence_id(self, evidence_id: str) -> EvidenceRecord | None:
        """Exact lookup by edition-specific evidence_id."""
        v4_cols = (
            "er.passage_role, er.segment_part, er.parent_passage_ref, "
            "er.sequence_order, er.bracket_local_locator, er.attributed_source,"
            if self._has_v4_passage_columns()
            else ""
        )
        row = self.conn.execute(
            f"""
            SELECT
                er.evidence_id, er.canonical_passage_ref, er.corpus_version,
                er.source_locator, er.language, er.original_text,
                er.approved_translation, er.evidence_tier, er.verification_status,
                er.provenance_json, er.supporting_premise_ids_json,
                {v4_cols}
                se.source_id, se.edition_tag, se.numbering_scheme,
                se.licence_status, se.licence_name, se.licence_notes, se.source_location,
                s.source_title, s.author
            FROM evidence_records er
            JOIN source_editions se ON se.edition_id = er.edition_id
            JOIN sources s ON s.source_id = se.source_id
            WHERE er.evidence_id = ?
            """,
            (evidence_id,),
        ).fetchone()
        if row is None:
            return None
        return self._row_to_record(row)

    @staticmethod
    def _normalize_filter_values(values: Sequence[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned: list[str] = []
        seen: set[str] = set()
        for val in values:
            stripped = val.strip()
            if stripped and stripped not in seen:
                seen.add(stripped)
                cleaned.append(stripped)
        return cleaned

    @staticmethod
    def _escape_like_prefix(prefix: str) -> str:
        escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"{escaped}%"

    def search_approved(
        self,
        raw_query: str,
        *,
        corpus_version: str | None = None,
        evidence_tiers: Sequence[EvidenceTier] | None = None,
        source_ids: Sequence[str] | None = None,
        edition_tags: Sequence[str] | None = None,
        locator_prefix: str | None = None,
        languages: Sequence[str] | None = None,
        limit: int = 10,
    ) -> list[EvidenceRecord]:
        """Search APPROVED T1-T4 evidence in active corpus versions via FTS5.

        Excludes DRAFT, EXPERT_REVIEWED, DEPRECATED, T5, and inactive corpus records.
        """
        if not raw_query or not raw_query.strip():
            return []

        allowed_classical_tiers = (
            EvidenceTier.T1,
            EvidenceTier.T2,
            EvidenceTier.T3,
            EvidenceTier.T4,
        )
        if evidence_tiers is not None:
            filtered_tiers = [t for t in evidence_tiers if t in allowed_classical_tiers]
            if not filtered_tiers:
                return []
        else:
            filtered_tiers = list(allowed_classical_tiers)

        norm_source_ids = self._normalize_filter_values(source_ids)
        if norm_source_ids is not None and not norm_source_ids:
            return []
        norm_edition_tags = self._normalize_filter_values(edition_tags)
        if norm_edition_tags is not None and not norm_edition_tags:
            return []
        norm_languages = self._normalize_filter_values(languages)
        if norm_languages is not None and not norm_languages:
            return []
        norm_locator_prefix: str | None = None
        if locator_prefix is not None:
            norm_locator_prefix = locator_prefix.strip()
            if not norm_locator_prefix:
                return []

        # Apply query-time normalization matching ingestion normalization.
        deva_norm = normalize_devanagari(raw_query)
        folded = fold_iast_to_latin(raw_query)
        # Prefer folded Latin if Latin chars exist; otherwise use normalized Devanagari.
        normalized_query = folded if folded else deva_norm
        if deva_norm and folded and deva_norm != folded:
            normalized_query = f"{deva_norm} {folded}"

        fts_expr = sanitize_fts_query(normalized_query)
        if not fts_expr:
            return []

        tier_placeholders = ", ".join("?" for _ in filtered_tiers)
        v4_cols = (
            "er.passage_role, er.segment_part, er.parent_passage_ref, "
            "er.sequence_order, er.bracket_local_locator, er.attributed_source,"
            if self._has_v4_passage_columns()
            else ""
        )
        sql = f"""
            SELECT
                er.evidence_id, er.canonical_passage_ref, er.corpus_version,
                er.source_locator, er.language, er.original_text,
                er.approved_translation, er.evidence_tier, er.verification_status,
                er.provenance_json, er.supporting_premise_ids_json,
                {v4_cols}
                se.source_id, se.edition_tag, se.numbering_scheme,
                se.licence_status, se.licence_name, se.licence_notes, se.source_location,
                s.source_title, s.author
            FROM evidence_fts fts
            JOIN evidence_records er ON er.id = fts.rowid
            JOIN corpus_versions cv ON cv.version_id = er.corpus_version
            JOIN source_editions se ON se.edition_id = er.edition_id
            JOIN sources s ON s.source_id = se.source_id
            WHERE evidence_fts MATCH ?
              AND er.verification_status = 'APPROVED'
              AND er.evidence_tier IN ({tier_placeholders})
              AND cv.is_active = 1
              AND se.licence_status IN ('PUBLIC_DOMAIN', 'VERIFIED_OPEN')
        """
        params: list[object] = [fts_expr, *(t.value for t in filtered_tiers)]
        if corpus_version is not None:
            sql += " AND er.corpus_version = ?"
            params.append(corpus_version)
        if norm_source_ids is not None:
            src_placeholders = ", ".join("?" for _ in norm_source_ids)
            sql += f" AND se.source_id IN ({src_placeholders})"
            params.extend(norm_source_ids)
        if norm_edition_tags is not None:
            ed_placeholders = ", ".join("?" for _ in norm_edition_tags)
            sql += f" AND se.edition_tag IN ({ed_placeholders})"
            params.extend(norm_edition_tags)
        if norm_languages is not None:
            lang_placeholders = ", ".join("?" for _ in norm_languages)
            sql += f" AND er.language IN ({lang_placeholders})"
            params.extend(norm_languages)
        if norm_locator_prefix is not None:
            sql += " AND er.source_locator LIKE ? ESCAPE '\\'"
            params.append(self._escape_like_prefix(norm_locator_prefix))

        sql += " ORDER BY bm25(evidence_fts), er.evidence_id ASC LIMIT ?"
        params.append(limit)

        rows = self.conn.execute(sql, tuple(params)).fetchall()
        return [self._row_to_record(row) for row in rows]

    def activate_corpus_version(self, version_id: str, *, approved_by: str) -> None:
        """Activate a corpus version only if all APPROVED records have verified open/PD licences."""
        if not approved_by or not approved_by.strip():
            raise ApprovalGovernanceError("approved_by must not be empty.")
        exists = self.conn.execute(
            "SELECT version_id FROM corpus_versions WHERE version_id = ?",
            (version_id,),
        ).fetchone()
        if exists is None:
            raise EvidenceNotFoundError(f"Corpus version not found: {version_id}")

        approved_count = self.conn.execute(
            "SELECT COUNT(*) FROM evidence_records WHERE corpus_version = ? AND verification_status = 'APPROVED'",
            (version_id,),
        ).fetchone()[0]
        if approved_count == 0:
            raise ApprovalGovernanceError(
                f"Cannot activate corpus_version {version_id!r} without APPROVED evidence records."
            )

        unlicensed = self.conn.execute(
            """
            SELECT er.evidence_id, se.licence_status
            FROM evidence_records er
            JOIN source_editions se ON se.edition_id = er.edition_id
            WHERE er.corpus_version = ?
              AND er.verification_status = 'APPROVED'
              AND se.licence_status NOT IN ('PUBLIC_DOMAIN', 'VERIFIED_OPEN')
            LIMIT 1
            """,
            (version_id,),
        ).fetchone()
        if unlicensed is not None:
            raise ApprovalGovernanceError(
                f"Cannot activate corpus_version {version_id!r}: record {unlicensed['evidence_id']!r} "
                f"has unverified licence_status {unlicensed['licence_status']!r}."
            )

        with self.conn:
            self.conn.execute(
                "UPDATE corpus_versions SET is_active = 1, approved_by = ? WHERE version_id = ?",
                (approved_by.strip(), version_id),
            )

    def list_edition_passages(
        self,
        *,
        edition_id: str,
        corpus_version: str,
    ) -> list[EvidenceRecord]:
        """List passages in deterministic reading order for an edition and corpus version."""
        rows = self.conn.execute(
            """
            SELECT
                er.evidence_id, er.canonical_passage_ref, er.corpus_version,
                er.source_locator, er.language, er.original_text,
                er.approved_translation, er.evidence_tier, er.verification_status,
                er.provenance_json, er.supporting_premise_ids_json,
                er.passage_role, er.segment_part, er.parent_passage_ref,
                er.sequence_order, er.bracket_local_locator, er.attributed_source,
                se.source_id, se.edition_tag, se.numbering_scheme,
                se.licence_status, se.licence_name, se.licence_notes, se.source_location,
                s.source_title, s.author
            FROM evidence_records er
            JOIN source_editions se ON se.edition_id = er.edition_id
            JOIN sources s ON s.source_id = se.source_id
            WHERE er.edition_id = ?
              AND er.corpus_version = ?
            ORDER BY
                (er.sequence_order IS NULL) ASC,
                er.sequence_order ASC,
                er.id ASC
            """,
            (edition_id, corpus_version),
        ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def is_corpus_version_active(self, version_id: str) -> bool | None:
        """Return True if corpus version is active, False if inactive, or None if missing."""
        row = self.conn.execute(
            "SELECT is_active FROM corpus_versions WHERE version_id = ?",
            (version_id,),
        ).fetchone()
        if row is None:
            return None
        return bool(row["is_active"])

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> EvidenceRecord:
        provenance = ProvenanceInfo.model_validate_json(row["provenance_json"])
        premises = json.loads(row["supporting_premise_ids_json"])
        licence = LicenceInfo(
            status=LicenceStatus(row["licence_status"]),
            name=row["licence_name"],
            notes=row["licence_notes"],
        )
        return EvidenceRecord(
            evidence_id=row["evidence_id"],
            canonical_passage_ref=row["canonical_passage_ref"],
            source_id=row["source_id"],
            source_title=row["source_title"],
            author=row["author"],
            edition_tag=row["edition_tag"],
            numbering_scheme=row["numbering_scheme"],
            source_locator=row["source_locator"],
            corpus_version=row["corpus_version"],
            language=row["language"],
            original_text=row["original_text"],
            approved_translation=row["approved_translation"],
            evidence_tier=EvidenceTier(row["evidence_tier"]),
            verification_status=VerificationStatus(row["verification_status"]),
            licence=licence,
            source_location=row["source_location"],
            provenance=provenance,
            supporting_premise_ids=premises,
            passage_role=(
                PassageRole(row["passage_role"])
                if "passage_role" in row.keys() and row["passage_role"]
                else None
            ),
            segment_part=(
                SegmentPart(row["segment_part"])
                if "segment_part" in row.keys() and row["segment_part"]
                else None
            ),
            parent_passage_ref=row["parent_passage_ref"] if "parent_passage_ref" in row.keys() else None,
            sequence_order=row["sequence_order"] if "sequence_order" in row.keys() else None,
            bracket_local_locator=(
                row["bracket_local_locator"] if "bracket_local_locator" in row.keys() else None
            ),
            attributed_source=row["attributed_source"] if "attributed_source" in row.keys() else None,
        )
