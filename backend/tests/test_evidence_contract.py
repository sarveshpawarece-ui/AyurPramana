"""Tests for Pydantic v2 Pramana evidence contract and identifier rules.

Uses synthetic technical test fixtures only — never authentic Ayurveda evidence.
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.schemas.evidence import (  # noqa: E402
    EvidenceCreate,
    EvidenceRecord,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
    build_evidence_id,
)


def _sample_provenance(ingested_by: str = "ingester_fixture_1") -> ProvenanceInfo:
    return ProvenanceInfo(
        extraction_method="synthetic_fixture_import",
        source_checksum="a1b2c3d4e5f60718",
        ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
        ingested_by=ingested_by,
    )


def _sample_create_kwargs(**overrides) -> dict:
    base = {
        "canonical_passage_ref": "FIXTURE_WORK:SEC_1:CH_1:V_1",
        "source_id": "FIXTURE_SRC",
        "source_title": "Synthetic Technical Fixture Source",
        "author": None,
        "edition_tag": "ED_FIXTURE_A",
        "numbering_scheme": "SCHEME_STD",
        "source_locator": "S01_C01_V001",
        "corpus_version": "v0.0.1-test",
        "language": "sa",
        "original_text": "  अग्निः\u200d मूलम् ।  ",
        "approved_translation": None,
        "evidence_tier": EvidenceTier.T1,
        "licence": LicenceInfo(status=LicenceStatus.PENDING_REVIEW),
        "source_location": None,
        "provenance": _sample_provenance(),
    }
    base.update(overrides)
    return base


def test_valid_draft_evidence_create_and_original_text_preserved() -> None:
    """Valid EvidenceCreate defaults to DRAFT, builds deterministic ID, and preserves original_text verbatim."""
    raw_text = "  अग्निः\u200d मूलम् ।  "
    record = EvidenceCreate(**_sample_create_kwargs(original_text=raw_text))

    assert record.verification_status == VerificationStatus.DRAFT
    assert record.evidence_id == "FIXTURE_SRC__ED_FIXTURE_A__SCHEME_STD__S01_C01_V001__v0.0.1-test"
    assert record.original_text == raw_text
    assert record.licence.status == LicenceStatus.PENDING_REVIEW


def test_missing_required_fields_rejected() -> None:
    """Missing required fields raise Pydantic ValidationError."""
    kwargs = _sample_create_kwargs()
    del kwargs["source_title"]
    with pytest.raises(ValidationError):
        EvidenceCreate(**kwargs)


def test_invalid_tier_and_status_rejected() -> None:
    """Invalid evidence_tier or verification_status values are rejected."""
    with pytest.raises(ValidationError):
        EvidenceCreate(**_sample_create_kwargs(evidence_tier="T99"))

    with pytest.raises(ValidationError):
        EvidenceCreate(**_sample_create_kwargs(verification_status="PUBLISHED"))


def test_ingestion_rejects_approved_status() -> None:
    """EvidenceCreate must never allow direct APPROVED ingestion."""
    with pytest.raises(ValidationError, match="DRAFT"):
        EvidenceCreate(**_sample_create_kwargs(verification_status=VerificationStatus.APPROVED))


def test_t5_requires_supporting_premise_ids() -> None:
    """T5 records without supporting_premise_ids must fail validation."""
    with pytest.raises(ValidationError, match="supporting_premise_ids"):
        EvidenceCreate(**_sample_create_kwargs(evidence_tier=EvidenceTier.T5, supporting_premise_ids=[]))

    t5 = EvidenceCreate(
        **_sample_create_kwargs(
            evidence_tier=EvidenceTier.T5,
            supporting_premise_ids=["FIXTURE_SRC__ED_FIXTURE_A__SCHEME_STD__S01_C01_V001__v0.0.1-test"],
        )
    )
    assert t5.evidence_tier == EvidenceTier.T5


def test_evidence_id_distinguishes_editions_schemes_and_versions() -> None:
    """Different editions, numbering schemes, and corpus versions produce distinct evidence_ids."""
    id_ed_a = build_evidence_id("FIXTURE_SRC", "ED_A", "SCHEME_1", "LOC_1", "v1.0.0")
    id_ed_b = build_evidence_id("FIXTURE_SRC", "ED_B", "SCHEME_1", "LOC_1", "v1.0.0")
    id_sch_2 = build_evidence_id("FIXTURE_SRC", "ED_A", "SCHEME_2", "LOC_1", "v1.0.0")
    id_v2 = build_evidence_id("FIXTURE_SRC", "ED_A", "SCHEME_1", "LOC_1", "v2.0.0")

    assert len({id_ed_a, id_ed_b, id_sch_2, id_v2}) == 4


def test_segment_rejects_double_underscore_and_mismatched_id() -> None:
    """Segments containing '__' and mismatched explicit evidence_id are rejected."""
    with pytest.raises(ValidationError, match="__"):
        EvidenceCreate(**_sample_create_kwargs(edition_tag="ED__BAD"))

    with pytest.raises(ValidationError, match="does not match"):
        EvidenceRecord(
            **_sample_create_kwargs(
                evidence_id="WRONG__ED_FIXTURE_A__SCHEME_STD__S01_C01_V001__v0.0.1-test"
            )
        )
