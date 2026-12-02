"""Pydantic v2 contract and deterministic SHA-256 hashing for corpus manifests."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from enum import Enum
from pathlib import PurePosixPath, PureWindowsPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.evidence import LicenceInfo, validate_evidence_segment

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ManifestHashMismatchError(ValueError):
    """Raised when a manifest's declared manifest_hash does not match its computed SHA-256."""


class ManifestApprovalStatus(str, Enum):
    """Governance status of a corpus manifest."""

    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    DEPRECATED = "DEPRECATED"


def _validate_sha256(value: str, field_name: str) -> str:
    if not _SHA256_RE.match(value):
        raise ValueError(f"{field_name} must be a 64-character hexadecimal SHA-256 digest.")
    return value.lower()


class ManifestSourceEntry(BaseModel):
    """Canonical source work declaration inside a corpus manifest."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., min_length=1)
    source_title: str = Field(..., min_length=1)
    author: str | None = None

    @field_validator("source_id")
    @classmethod
    def _valid_source_id(cls, value: str) -> str:
        return validate_evidence_segment(value, "source_id")

    @field_validator("source_title")
    @classmethod
    def _non_blank_title(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_title must not be blank whitespace.")
        return value.strip()

    @field_validator("author")
    @classmethod
    def _non_blank_author(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("author must not be blank whitespace; use None.")
        return value.strip() if value is not None else None


class ManifestEditionEntry(BaseModel):
    """Edition and numbering-scheme declaration linked to a ManifestSourceEntry."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(..., min_length=1)
    edition_tag: str = Field(..., min_length=1)
    numbering_scheme: str = Field(..., min_length=1)
    language: Literal["sa", "sa-Latn", "en", "hi", "mr", "mixed"]
    licence: LicenceInfo = Field(default_factory=LicenceInfo)
    source_location: str | None = None
    edition_checksum: str = Field(..., min_length=64, max_length=64)

    @field_validator("source_id", "edition_tag", "numbering_scheme")
    @classmethod
    def _valid_segments(cls, value: str, info) -> str:
        return validate_evidence_segment(value, info.field_name)

    @field_validator("source_location")
    @classmethod
    def _non_blank_location(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("source_location must not be blank whitespace; use None.")
        return value.strip() if value is not None else None

    @field_validator("edition_checksum")
    @classmethod
    def _valid_checksum(cls, value: str) -> str:
        return _validate_sha256(value, "edition_checksum")


class ManifestDataFileEntry(BaseModel):
    """Individual JSON or CSV data-file entry with its own SHA-256 checksum."""

    model_config = ConfigDict(extra="forbid")

    relative_path: str = Field(..., min_length=1)
    format: Literal["json", "csv"]
    sha256: str = Field(..., min_length=64, max_length=64)
    source_id: str = Field(..., min_length=1)
    edition_tag: str = Field(..., min_length=1)
    numbering_scheme: str = Field(..., min_length=1)

    @field_validator("relative_path")
    @classmethod
    def _valid_relative_path(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("relative_path must not be blank whitespace.")
        if PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute():
            raise ValueError("relative_path must be relative, not absolute.")
        return value.strip()

    @field_validator("sha256")
    @classmethod
    def _valid_sha(cls, value: str) -> str:
        return _validate_sha256(value, "sha256")

    @field_validator("source_id", "edition_tag", "numbering_scheme")
    @classmethod
    def _valid_segments(cls, value: str, info) -> str:
        return validate_evidence_segment(value, info.field_name)


class CorpusManifest(BaseModel):
    """Versioned corpus manifest separating sources, editions, and data files."""

    model_config = ConfigDict(extra="forbid")

    manifest_schema_version: Literal["1.0"] = "1.0"
    corpus_version: str = Field(..., min_length=1)
    manifest_hash: str = Field(..., min_length=64, max_length=64)
    created_at: datetime
    created_by: str = Field(..., min_length=1)
    approval_status: ManifestApprovalStatus = ManifestApprovalStatus.DRAFT
    approved_by: str | None = None
    sources: list[ManifestSourceEntry] = Field(..., min_length=1)
    editions: list[ManifestEditionEntry] = Field(..., min_length=1)
    files: list[ManifestDataFileEntry] = Field(..., min_length=1)

    @field_validator("corpus_version")
    @classmethod
    def _valid_corpus_version(cls, value: str) -> str:
        return validate_evidence_segment(value, "corpus_version")

    @field_validator("manifest_hash")
    @classmethod
    def _valid_manifest_hash(cls, value: str) -> str:
        return _validate_sha256(value, "manifest_hash")

    @field_validator("created_by")
    @classmethod
    def _non_blank_creator(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("created_by must not be blank whitespace.")
        return value.strip()

    @field_validator("approved_by")
    @classmethod
    def _non_blank_approver(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("approved_by must not be blank whitespace; use None.")
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def _validate_manifest_integrity(self) -> "CorpusManifest":
        if self.approval_status == ManifestApprovalStatus.APPROVED and not self.approved_by:
            raise ValueError("approved_by is required when approval_status is APPROVED.")

        source_ids = {s.source_id for s in self.sources}
        if len(source_ids) != len(self.sources):
            raise ValueError("Duplicate source_id entries in manifest sources.")

        edition_keys: set[tuple[str, str, str]] = set()
        for ed in self.editions:
            if ed.source_id not in source_ids:
                raise ValueError(
                    f"Edition references unknown source_id {ed.source_id!r}."
                )
            key = (ed.source_id, ed.edition_tag, ed.numbering_scheme)
            if key in edition_keys:
                raise ValueError(f"Duplicate edition entry for {key!r}.")
            edition_keys.add(key)

        seen_paths: set[str] = set()
        for f_entry in self.files:
            key = (f_entry.source_id, f_entry.edition_tag, f_entry.numbering_scheme)
            if key not in edition_keys:
                raise ValueError(
                    f"Data file {f_entry.relative_path!r} references unknown edition {key!r}."
                )
            if f_entry.relative_path in seen_paths:
                raise ValueError(f"Duplicate relative_path {f_entry.relative_path!r} in manifest files.")
            seen_paths.add(f_entry.relative_path)

        return self


def compute_manifest_hash(manifest: CorpusManifest) -> str:
    """Compute canonical SHA-256 over all CorpusManifest fields excluding manifest_hash.

    Serialization rules:
    - Model dumped in JSON-compatible mode excluding `manifest_hash`.
    - UTF-8 encoded, sorted keys, compact separators (',', ':') with no extra whitespace.
    """
    payload = manifest.model_dump(mode="json", exclude={"manifest_hash"})
    canonical_json = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def verify_manifest_hash(manifest: CorpusManifest) -> None:
    """Verify declared manifest_hash matches deterministic computed SHA-256."""
    computed = compute_manifest_hash(manifest)
    if computed != manifest.manifest_hash.lower():
        raise ManifestHashMismatchError(
            f"Manifest hash mismatch: declared={manifest.manifest_hash.lower()}, computed={computed}."
        )
