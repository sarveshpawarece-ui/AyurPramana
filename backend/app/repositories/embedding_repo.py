"""SQLite storage repository for validated float32 evidence embeddings.

Governance Invariant:
- This repository stores and validates vector representations only.
- It does NOT approve evidence, activate corpus versions, or perform semantic search.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from app.schemas.evidence import (
    EvidenceRecord,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
)
from app.services.embedding_adapter import validate_embedding_vector

_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class EmbeddingStorageError(Exception):
    """Base error for embedding storage and validation failures."""


class DuplicateEmbeddingError(EmbeddingStorageError):
    """Raised when an embedding already exists for (evidence_id, embedding_model_id)."""


class EmbeddingValidationError(EmbeddingStorageError):
    """Raised when stored or supplied embedding metadata, checksum, or BLOB is invalid or stale."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def compute_evidence_text_checksum(
    original_text: str,
    approved_translation: str | None = None,
) -> str:
    """Compute canonical SHA-256 hex digest covering original_text and approved_translation."""
    payload = f"{original_text}\n---\n{approved_translation or ''}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_text_checksum(checksum: str) -> str:
    """Validate a 64-character lowercase SHA-256 hex digest."""
    if not isinstance(checksum, str):
        raise EmbeddingValidationError("text_checksum must be a string.")
    cleaned = checksum.strip().lower()
    if not _SHA256_HEX_RE.match(cleaned):
        raise EmbeddingValidationError("text_checksum must be a 64-character SHA-256 hex digest.")
    return cleaned


def pack_float32_vector(vector: Sequence[float], expected_dimension: int) -> bytes:
    """Validate and pack a float vector into IEEE-754 little-endian float32 bytes."""
    try:
        validated = validate_embedding_vector(vector, expected_dimension)
    except Exception as exc:
        raise EmbeddingValidationError(str(exc)) from exc

    blob = struct.pack(f"<{expected_dimension}f", *validated)
    # Guard against float64 -> float32 overflow producing Inf.
    unpacked = struct.unpack(f"<{expected_dimension}f", blob)
    if any(math.isnan(v) or math.isinf(v) for v in unpacked):
        raise EmbeddingValidationError("Vector overflows float32 representation (NaN/Inf).")
    return blob


def unpack_float32_vector(blob: bytes, expected_dimension: int) -> list[float]:
    """Unpack IEEE-754 little-endian float32 bytes and verify length and finiteness."""
    if expected_dimension <= 0:
        raise EmbeddingValidationError("expected_dimension must be positive.")
    if not isinstance(blob, (bytes, bytearray, memoryview)):
        raise EmbeddingValidationError("vector_blob must be bytes-like.")
    raw_bytes = bytes(blob)
    expected_bytes = expected_dimension * 4
    if len(raw_bytes) != expected_bytes:
        raise EmbeddingValidationError(
            f"Corrupted vector_blob length: expected {expected_bytes} bytes, got {len(raw_bytes)}."
        )
    values = list(struct.unpack(f"<{expected_dimension}f", raw_bytes))
    if any(math.isnan(v) or math.isinf(v) for v in values):
        raise EmbeddingValidationError("Stored vector_blob contains NaN or infinite values.")
    return values


@dataclass(frozen=True)
class StoredEmbedding:
    """Validated embedding record loaded from SQLite."""

    evidence_id: str
    corpus_version: str
    embedding_model_id: str
    dimension: int
    vector: list[float]
    text_checksum: str
    created_at: str


@dataclass(frozen=True)
class GovernedEmbeddingCandidate:
    """Governed APPROVED T1-T4 evidence record paired with its validated float32 vector."""

    record: EvidenceRecord
    vector: list[float]


@dataclass(frozen=True)
class GovernedEmbeddingLoadResult:
    """Result of loading governed embeddings, including counts of skipped stale/invalid rows."""

    candidates: list[GovernedEmbeddingCandidate]
    total_rows_scanned: int
    skipped_stale_vectors: int
    skipped_invalid_vectors: int


class EmbeddingRepository:
    """CRUD and integrity checks for the evidence_embeddings table (schema v3+)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def save_embedding(
        self,
        *,
        evidence_id: str,
        corpus_version: str,
        embedding_model_id: str,
        dimension: int,
        vector: Sequence[float],
        text_checksum: str,
        upsert: bool = False,
    ) -> StoredEmbedding:
        """Validate and persist a float32 embedding for an existing evidence record."""
        if not evidence_id or not evidence_id.strip():
            raise EmbeddingValidationError("evidence_id must not be empty.")
        if not corpus_version or not corpus_version.strip():
            raise EmbeddingValidationError("corpus_version must not be empty.")
        if not embedding_model_id or not embedding_model_id.strip():
            raise EmbeddingValidationError("embedding_model_id must not be empty.")
        if dimension <= 0:
            raise EmbeddingValidationError("dimension must be positive.")

        eid = evidence_id.strip()
        cv = corpus_version.strip()
        model_id = embedding_model_id.strip()
        checksum = validate_text_checksum(text_checksum)
        blob = pack_float32_vector(vector, dimension)
        unpacked_vec = unpack_float32_vector(blob, dimension)
        now = _utc_now_iso()

        sql = (
            """
            INSERT INTO evidence_embeddings (
                evidence_id, corpus_version, embedding_model_id,
                dimension, vector_blob, text_checksum, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(evidence_id, embedding_model_id) DO UPDATE SET
                corpus_version = excluded.corpus_version,
                dimension = excluded.dimension,
                vector_blob = excluded.vector_blob,
                text_checksum = excluded.text_checksum,
                created_at = excluded.created_at
            """
            if upsert
            else """
            INSERT INTO evidence_embeddings (
                evidence_id, corpus_version, embedding_model_id,
                dimension, vector_blob, text_checksum, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """
        )

        try:
            with self.conn:
                self.conn.execute(sql, (eid, cv, model_id, dimension, blob, checksum, now))
        except sqlite3.IntegrityError as exc:
            msg = str(exc).lower()
            if "unique" in msg or "primary key" in msg:
                raise DuplicateEmbeddingError(
                    f"Embedding already exists for ({eid}, {model_id})."
                ) from exc
            raise EmbeddingStorageError(
                f"Failed to store embedding due to integrity constraint: {type(exc).__name__}."
            ) from exc

        return StoredEmbedding(
            evidence_id=eid,
            corpus_version=cv,
            embedding_model_id=model_id,
            dimension=dimension,
            vector=unpacked_vec,
            text_checksum=checksum,
            created_at=now,
        )

    def load_embedding(
        self,
        evidence_id: str,
        *,
        expected_model_id: str,
        expected_dimension: int,
        expected_corpus_version: str | None = None,
        expected_checksum: str | None = None,
    ) -> StoredEmbedding | None:
        """Load an embedding and strictly verify model, dimension, corpus version, checksum, and BLOB."""
        row = self.conn.execute(
            """
            SELECT evidence_id, corpus_version, embedding_model_id,
                   dimension, vector_blob, text_checksum, created_at
            FROM evidence_embeddings
            WHERE evidence_id = ? AND embedding_model_id = ?
            """,
            (evidence_id, expected_model_id),
        ).fetchone()
        if row is None:
            return None

        if row["embedding_model_id"] != expected_model_id:
            raise EmbeddingValidationError("Stored embedding_model_id mismatch.")
        if row["dimension"] != expected_dimension:
            raise EmbeddingValidationError(
                f"Stored dimension mismatch: expected {expected_dimension}, got {row['dimension']}."
            )
        if expected_corpus_version is not None and row["corpus_version"] != expected_corpus_version:
            raise EmbeddingValidationError(
                f"Stored corpus_version mismatch: expected {expected_corpus_version}, got {row['corpus_version']}."
            )
        if expected_checksum is not None:
            expected_clean = validate_text_checksum(expected_checksum)
            if row["text_checksum"] != expected_clean:
                raise EmbeddingValidationError("Stored embedding text_checksum is stale or mismatched.")

        vector = unpack_float32_vector(row["vector_blob"], expected_dimension)
        return StoredEmbedding(
            evidence_id=row["evidence_id"],
            corpus_version=row["corpus_version"],
            embedding_model_id=row["embedding_model_id"],
            dimension=row["dimension"],
            vector=vector,
            text_checksum=row["text_checksum"],
            created_at=row["created_at"],
        )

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

    @staticmethod
    def _row_to_evidence_record(row: sqlite3.Row) -> EvidenceRecord:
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
        )

    def load_governed_embeddings(
        self,
        *,
        embedding_model_id: str,
        expected_dimension: int,
        evidence_tiers: Sequence[EvidenceTier] | None = None,
        source_ids: Sequence[str] | None = None,
        edition_tags: Sequence[str] | None = None,
        locator_prefix: str | None = None,
        languages: Sequence[str] | None = None,
    ) -> GovernedEmbeddingLoadResult:
        """Load APPROVED T1-T4 embeddings from active corpus versions matching metadata filters."""
        allowed_classical_tiers = (
            EvidenceTier.T1,
            EvidenceTier.T2,
            EvidenceTier.T3,
            EvidenceTier.T4,
        )
        if evidence_tiers is not None:
            filtered_tiers = [t for t in evidence_tiers if t in allowed_classical_tiers]
            if not filtered_tiers:
                return GovernedEmbeddingLoadResult([], 0, 0, 0)
        else:
            filtered_tiers = list(allowed_classical_tiers)

        norm_source_ids = self._normalize_filter_values(source_ids)
        if norm_source_ids is not None and not norm_source_ids:
            return GovernedEmbeddingLoadResult([], 0, 0, 0)
        norm_edition_tags = self._normalize_filter_values(edition_tags)
        if norm_edition_tags is not None and not norm_edition_tags:
            return GovernedEmbeddingLoadResult([], 0, 0, 0)
        norm_languages = self._normalize_filter_values(languages)
        if norm_languages is not None and not norm_languages:
            return GovernedEmbeddingLoadResult([], 0, 0, 0)
        norm_locator_prefix: str | None = None
        if locator_prefix is not None:
            norm_locator_prefix = locator_prefix.strip()
            if not norm_locator_prefix:
                return GovernedEmbeddingLoadResult([], 0, 0, 0)

        tier_placeholders = ", ".join("?" for _ in filtered_tiers)
        sql = f"""
            SELECT
                ee.dimension AS emb_dimension,
                ee.vector_blob AS emb_blob,
                ee.text_checksum AS emb_checksum,
                er.evidence_id, er.canonical_passage_ref, er.corpus_version,
                er.source_locator, er.language, er.original_text,
                er.approved_translation, er.evidence_tier, er.verification_status,
                er.provenance_json, er.supporting_premise_ids_json,
                se.source_id, se.edition_tag, se.numbering_scheme,
                se.licence_status, se.licence_name, se.licence_notes, se.source_location,
                s.source_title, s.author
            FROM evidence_embeddings ee
            JOIN evidence_records er ON er.evidence_id = ee.evidence_id
            JOIN corpus_versions cv ON cv.version_id = er.corpus_version
            JOIN source_editions se ON se.edition_id = er.edition_id
            JOIN sources s ON s.source_id = se.source_id
            WHERE ee.embedding_model_id = ?
              AND ee.corpus_version = er.corpus_version
              AND er.verification_status = 'APPROVED'
              AND er.evidence_tier IN ({tier_placeholders})
              AND cv.is_active = 1
              AND se.licence_status IN ('PUBLIC_DOMAIN', 'VERIFIED_OPEN')
        """
        params: list[object] = [embedding_model_id, *(t.value for t in filtered_tiers)]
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

        rows = self.conn.execute(sql, tuple(params)).fetchall()
        candidates: list[GovernedEmbeddingCandidate] = []
        skipped_stale = 0
        skipped_invalid = 0

        for row in rows:
            if row["emb_dimension"] != expected_dimension:
                skipped_invalid += 1
                continue
            expected_checksum = compute_evidence_text_checksum(
                row["original_text"], row["approved_translation"]
            )
            if row["emb_checksum"] != expected_checksum:
                skipped_stale += 1
                continue
            try:
                vector = unpack_float32_vector(row["emb_blob"], expected_dimension)
            except EmbeddingValidationError:
                skipped_invalid += 1
                continue
            record = self._row_to_evidence_record(row)
            candidates.append(GovernedEmbeddingCandidate(record=record, vector=vector))

        return GovernedEmbeddingLoadResult(
            candidates=candidates,
            total_rows_scanned=len(rows),
            skipped_stale_vectors=skipped_stale,
            skipped_invalid_vectors=skipped_invalid,
        )
