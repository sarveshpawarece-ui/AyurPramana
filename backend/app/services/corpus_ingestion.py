"""Transactional, checksum-verified corpus ingestion service for AyurPramana."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from app.repositories.evidence_repo import EvidenceRepository
from app.schemas.evidence import (
    EvidenceCreate,
    EvidenceTier,
    ProvenanceInfo,
    VerificationStatus,
)
from app.schemas.manifest import (
    CorpusManifest,
    ManifestDataFileEntry,
    ManifestEditionEntry,
    ManifestSourceEntry,
    verify_manifest_hash,
)


class CorpusIngestionError(Exception):
    """Base error for corpus manifest and data-file ingestion failures."""


class UnsafeCorpusPathError(CorpusIngestionError):
    """Raised when a manifest file path escapes the corpus directory or is not a regular file."""


class FileChecksumMismatchError(CorpusIngestionError):
    """Raised when a corpus data file's SHA-256 does not match the manifest."""


class CorpusParseError(CorpusIngestionError):
    """Raised when a manifest or JSON/CSV data file cannot be parsed or validated."""


class IngestionReport(BaseModel):
    """Structured summary returned after dry-run validation or atomic ingestion."""

    corpus_version: str
    manifest_hash: str
    dry_run: bool
    files_verified: int
    records_validated: int
    records_inserted: int
    inserted_evidence_ids: list[str]
    verification_status: Literal["DRAFT"] = "DRAFT"
    corpus_activated: bool = False


def resolve_safe_corpus_file(corpus_dir: Path, relative_path: str) -> Path:
    """Resolve `relative_path` inside `corpus_dir`, rejecting traversal and symlink escapes."""
    try:
        base_dir = corpus_dir.resolve(strict=True)
    except OSError as exc:
        raise UnsafeCorpusPathError(f"Corpus directory does not exist: {corpus_dir}") from exc

    if not base_dir.is_dir():
        raise UnsafeCorpusPathError(f"Corpus path is not a directory: {corpus_dir}")

    rel = Path(relative_path)
    if rel.is_absolute():
        raise UnsafeCorpusPathError(f"Absolute paths are not allowed: {relative_path!r}")

    candidate = base_dir / rel
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise UnsafeCorpusPathError(f"Corpus data file not found: {relative_path!r}") from exc

    if not resolved.is_relative_to(base_dir):
        raise UnsafeCorpusPathError(
            f"Path traversal or symlink escape detected for {relative_path!r}."
        )

    if not resolved.is_file():
        raise UnsafeCorpusPathError(f"Target path is not a regular file: {relative_path!r}")

    return resolved


def compute_file_sha256(file_path: Path) -> str:
    """Compute lowercase hexadecimal SHA-256 checksum of a file."""
    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        while chunk := handle.read(65536):
            digest.update(chunk)
    return digest.hexdigest().lower()


def _parse_json_records(file_path: Path) -> list[dict[str, Any]]:
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CorpusParseError(f"Failed to parse JSON file {file_path.name}: {exc}") from exc

    if isinstance(raw, list):
        items = raw
    elif isinstance(raw, dict) and isinstance(raw.get("records"), list):
        items = raw["records"]
    else:
        raise CorpusParseError(
            f"JSON file {file_path.name} must contain a list of records or {{'records': [...]}}."
        )

    if not all(isinstance(item, dict) for item in items):
        raise CorpusParseError(f"All items in {file_path.name} must be JSON objects.")
    return items


def _parse_csv_records(file_path: Path) -> list[dict[str, Any]]:
    try:
        with file_path.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise CorpusParseError(f"CSV file {file_path.name} is missing a header row.")
            rows: list[dict[str, Any]] = []
            for row in reader:
                if None in row:
                    raise CorpusParseError(
                        f"CSV file {file_path.name} has a row with extra unmapped columns."
                    )
                cleaned: dict[str, Any] = {}
                for k, v in row.items():
                    if v == "":
                        cleaned[k] = None
                    else:
                        cleaned[k] = v
                if isinstance(cleaned.get("supporting_premise_ids"), str):
                    raw_premises = cleaned["supporting_premise_ids"].strip()
                    if raw_premises.startswith("["):
                        cleaned["supporting_premise_ids"] = json.loads(raw_premises)
                    else:
                        cleaned["supporting_premise_ids"] = [
                            p.strip() for p in raw_premises.split(";") if p.strip()
                        ]
                elif cleaned.get("supporting_premise_ids") is None:
                    cleaned["supporting_premise_ids"] = []
                rows.append(cleaned)
            return rows
    except CorpusParseError:
        raise
    except (OSError, UnicodeDecodeError, csv.Error, json.JSONDecodeError) as exc:
        raise CorpusParseError(f"Failed to parse CSV file {file_path.name}: {exc}") from exc


class CorpusIngestor:
    """Validates manifests, verifies checksums, and atomically ingests DRAFT records."""

    def __init__(self, repo: EvidenceRepository) -> None:
        self.repo = repo

    def load_manifest(self, manifest_path: Path) -> CorpusManifest:
        """Load and validate a CorpusManifest JSON file and verify its manifest_hash."""
        try:
            raw_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CorpusParseError(f"Failed to read manifest {manifest_path}: {exc}") from exc

        try:
            manifest = CorpusManifest.model_validate(raw_data)
        except ValidationError as exc:
            raise CorpusParseError(f"Invalid manifest schema: {exc}") from exc

        verify_manifest_hash(manifest)
        return manifest

    def ingest_manifest_file(
        self,
        manifest_path: Path,
        corpus_dir: Path | None = None,
        *,
        ingested_by: str = "corpus_ingestor",
        dry_run: bool = False,
    ) -> IngestionReport:
        """Validate manifest, verify file checksums, parse records, and ingest atomically as DRAFT."""
        manifest = self.load_manifest(manifest_path)
        base_dir = corpus_dir if corpus_dir is not None else manifest_path.parent

        sources_by_id: dict[str, ManifestSourceEntry] = {
            s.source_id: s for s in manifest.sources
        }
        editions_by_key: dict[tuple[str, str, str], ManifestEditionEntry] = {
            (e.source_id, e.edition_tag, e.numbering_scheme): e for e in manifest.editions
        }

        # Step 1: Verify every file path and SHA-256 checksum BEFORE parsing any record.
        verified_files: list[tuple[ManifestDataFileEntry, Path]] = []
        for f_entry in manifest.files:
            resolved = resolve_safe_corpus_file(base_dir, f_entry.relative_path)
            actual_sha = compute_file_sha256(resolved)
            if actual_sha != f_entry.sha256.lower():
                raise FileChecksumMismatchError(
                    f"Checksum mismatch for {f_entry.relative_path!r}: "
                    f"expected={f_entry.sha256.lower()}, actual={actual_sha}."
                )
            verified_files.append((f_entry, resolved))

        # Step 2: Parse and validate every record using EvidenceCreate (DRAFT-only).
        validated_records: list[EvidenceCreate] = []
        seen_ids: set[str] = set()
        now = datetime.now(timezone.utc)

        for f_entry, resolved_path in verified_files:
            raw_rows = (
                _parse_json_records(resolved_path)
                if f_entry.format == "json"
                else _parse_csv_records(resolved_path)
            )
            source_entry = sources_by_id[f_entry.source_id]
            edition_entry = editions_by_key[
                (f_entry.source_id, f_entry.edition_tag, f_entry.numbering_scheme)
            ]

            for idx, row in enumerate(raw_rows, start=1):
                record = self._build_evidence_create(
                    row=row,
                    row_index=idx,
                    file_entry=f_entry,
                    source_entry=source_entry,
                    edition_entry=edition_entry,
                    corpus_version=manifest.corpus_version,
                    ingested_by=ingested_by,
                    ingested_at=now,
                )
                assert record.evidence_id is not None
                if record.evidence_id in seen_ids:
                    raise CorpusParseError(
                        f"Duplicate evidence_id {record.evidence_id!r} within manifest batch "
                        f"({f_entry.relative_path} row {idx})."
                    )
                seen_ids.add(record.evidence_id)
                validated_records.append(record)

        if dry_run:
            for record in validated_records:
                assert record.evidence_id is not None
                if self.repo.get_by_evidence_id(record.evidence_id) is not None:
                    raise CorpusParseError(
                        f"Dry-run conflict: evidence_id {record.evidence_id!r} already exists in database."
                    )
            return IngestionReport(
                corpus_version=manifest.corpus_version,
                manifest_hash=manifest.manifest_hash,
                dry_run=True,
                files_verified=len(verified_files),
                records_validated=len(validated_records),
                records_inserted=0,
                inserted_evidence_ids=[],
                verification_status="DRAFT",
                corpus_activated=False,
            )

        # Step 3: Atomic database transaction — never activates corpus, always inserts as DRAFT.
        inserted_ids: list[str] = []
        with self.repo.conn:
            self.repo.register_corpus_version(
                version_id=manifest.corpus_version,
                manifest_hash=manifest.manifest_hash,
                is_active=False,
                approved_by=None,
                auto_commit=False,
            )
            for edition in manifest.editions:
                source = sources_by_id[edition.source_id]
                self.repo.register_source_and_edition(
                    source_id=source.source_id,
                    source_title=source.source_title,
                    author=source.author,
                    edition_tag=edition.edition_tag,
                    numbering_scheme=edition.numbering_scheme,
                    licence=edition.licence,
                    source_location=edition.source_location,
                    checksum=edition.edition_checksum,
                    auto_commit=False,
                )
            for record in validated_records:
                stored = self.repo.insert_draft(record, auto_commit=False)
                inserted_ids.append(stored.evidence_id)

        return IngestionReport(
            corpus_version=manifest.corpus_version,
            manifest_hash=manifest.manifest_hash,
            dry_run=False,
            files_verified=len(verified_files),
            records_validated=len(validated_records),
            records_inserted=len(inserted_ids),
            inserted_evidence_ids=inserted_ids,
            verification_status="DRAFT",
            corpus_activated=False,
        )

    @staticmethod
    def _build_evidence_create(
        *,
        row: dict[str, Any],
        row_index: int,
        file_entry: ManifestDataFileEntry,
        source_entry: ManifestSourceEntry,
        edition_entry: ManifestEditionEntry,
        corpus_version: str,
        ingested_by: str,
        ingested_at: datetime,
    ) -> EvidenceCreate:
        status_raw = row.get("verification_status", VerificationStatus.DRAFT.value)
        try:
            payload = {
                "evidence_id": row.get("evidence_id"),
                "canonical_passage_ref": row.get("canonical_passage_ref"),
                "source_id": file_entry.source_id,
                "source_title": source_entry.source_title,
                "author": source_entry.author,
                "edition_tag": file_entry.edition_tag,
                "numbering_scheme": file_entry.numbering_scheme,
                "source_locator": row.get("source_locator"),
                "corpus_version": corpus_version,
                "language": row.get("language") or edition_entry.language,
                "original_text": row.get("original_text"),
                "approved_translation": row.get("approved_translation"),
                "evidence_tier": row.get("evidence_tier", EvidenceTier.T1.value),
                "verification_status": status_raw,
                "licence": edition_entry.licence,
                "source_location": row.get("source_location") or edition_entry.source_location,
                "provenance": ProvenanceInfo(
                    extraction_method=f"manifest_{file_entry.format}_import",
                    source_checksum=file_entry.sha256,
                    ingested_at=ingested_at,
                    ingested_by=ingested_by,
                ),
                "supporting_premise_ids": row.get("supporting_premise_ids") or [],
            }
            return EvidenceCreate.model_validate(payload)
        except ValidationError as exc:
            raise CorpusParseError(
                f"Invalid evidence record in {file_entry.relative_path} row {row_index}: {exc}"
            ) from exc
