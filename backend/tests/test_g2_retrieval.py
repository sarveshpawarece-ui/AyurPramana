"""Tests for G2RetrievalService and read-only Vidyarthi retrieval API.

Uses synthetic technical fixtures and temporary/in-memory databases ONLY.
"""

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.v1.vidyarthi import get_db_connection  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
    VerificationStatus,
)
from app.schemas.retrieval import RetrievalStatus  # noqa: E402
from app.services.retrieval import G2RetrievalService  # noqa: E402


def _seed_test_db(db_path: str | Path = ":memory:") -> tuple[sqlite3.Connection, EvidenceRepository]:
    conn = get_connection(db_path)
    init_db(conn)
    repo = EvidenceRepository(conn)
    repo.register_corpus_version(
        version_id="TEST_CORPUS_001",
        manifest_hash="a" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    repo.register_source_and_edition(
        source_id="TEST_SOURCE_001",
        source_title="Synthetic Technical Test Source",
        author="test_author",
        edition_tag="TEST_EDITION_001",
        numbering_scheme="TEST_SCHEME_001",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )

    def _add(
        locator: str,
        *,
        tier: EvidenceTier,
        text: str,
        status: VerificationStatus = VerificationStatus.APPROVED,
        premises: list[str] | None = None,
    ) -> str:
        rec = repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref=f"TEST_CANONICAL:{locator}",
                source_id="TEST_SOURCE_001",
                source_title="Synthetic Technical Test Source",
                author="test_author",
                edition_tag="TEST_EDITION_001",
                numbering_scheme="TEST_SCHEME_001",
                source_locator=locator,
                corpus_version="TEST_CORPUS_001",
                language="mixed",
                original_text=text,
                approved_translation=f"Synthetic translation for {locator}.",
                evidence_tier=tier,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic_fixture",
                    source_checksum="b" * 64,
                    ingested_at=datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc),
                    ingested_by="test_ingester",
                ),
                supporting_premise_ids=premises or [],
            )
        )
        if status == VerificationStatus.APPROVED:
            repo.approve_record(
                rec.evidence_id,
                ApprovalRequest(
                    reviewer_id="test_reviewer",
                    reviewed_at=datetime(2026, 11, 28, 13, 0, tzinfo=timezone.utc),
                ),
            )
        elif status == VerificationStatus.EXPERT_REVIEWED:
            with conn:
                conn.execute(
                    "UPDATE evidence_records SET verification_status = 'EXPERT_REVIEWED' WHERE evidence_id = ?",
                    (rec.evidence_id,),
                )
        elif status == VerificationStatus.DEPRECATED:
            repo.deprecate_record(rec.evidence_id)
        return rec.evidence_id

    id_t1 = _add(
        "TEST_LOCATOR_T1",
        tier=EvidenceTier.T1,
        text="  SYNTHETIC TEST TEXT T1 — अग्निः मूलम् ।  ",
    )
    _add(
        "TEST_LOCATOR_T2",
        tier=EvidenceTier.T2,
        text="SYNTHETIC TEST TEXT T2 — commentary_marker",
    )
    _add(
        "TEST_LOCATOR_T3",
        tier=EvidenceTier.T3,
        text="SYNTHETIC TEST TEXT T3 — pharmacopoeia_marker",
    )
    _add(
        "TEST_LOCATOR_T4",
        tier=EvidenceTier.T4,
        text="SYNTHETIC TEST TEXT T4 — modern_marker",
    )
    _add(
        "TEST_LOCATOR_DRAFT",
        tier=EvidenceTier.T1,
        text="SYNTHETIC TEST TEXT DRAFT — excluded_marker",
        status=VerificationStatus.DRAFT,
    )
    _add(
        "TEST_LOCATOR_REVIEWED",
        tier=EvidenceTier.T1,
        text="SYNTHETIC TEST TEXT EXPERT_REVIEWED — excluded_marker",
        status=VerificationStatus.EXPERT_REVIEWED,
    )
    _add(
        "TEST_LOCATOR_DEPRECATED",
        tier=EvidenceTier.T1,
        text="SYNTHETIC TEST TEXT DEPRECATED — excluded_marker",
        status=VerificationStatus.DEPRECATED,
    )
    _add(
        "TEST_LOCATOR_T5",
        tier=EvidenceTier.T5,
        text="SYNTHETIC TEST TEXT T5 — inference_marker",
        status=VerificationStatus.APPROVED,
        premises=[id_t1],
    )
    return conn, repo


def test_g2_service_eligibility_t1_to_t4_and_exclusions() -> None:
    conn, repo = _seed_test_db()
    service = G2RetrievalService(repo)

    # All APPROVED T1-T4 eligible
    res_all = service.search({"query": "SYNTHETIC", "limit": 10})
    assert res_all.status == RetrievalStatus.RETRIEVED
    assert res_all.candidate_count == 4
    tiers = {c.evidence_tier for c in res_all.candidates}
    assert tiers == {EvidenceTier.T1, EvidenceTier.T2, EvidenceTier.T3, EvidenceTier.T4}

    # DRAFT, EXPERT_REVIEWED, DEPRECATED excluded
    assert service.search({"query": "excluded_marker"}).status == RetrievalStatus.INSUFFICIENT_EVIDENCE

    # T5 excluded even when APPROVED
    assert service.search({"query": "inference_marker"}).status == RetrievalStatus.INSUFFICIENT_EVIDENCE

    # Tier filter works (e.g., T1 only)
    res_t1 = service.search({"query": "SYNTHETIC", "evidence_tiers": ["T1"]})
    assert res_t1.status == RetrievalStatus.RETRIEVED
    assert res_t1.candidate_count == 1
    c = res_t1.candidates[0]
    assert c.evidence_id == "TEST_SOURCE_001__TEST_EDITION_001__TEST_SCHEME_001__TEST_LOCATOR_T1__TEST_CORPUS_001"
    assert c.canonical_passage_ref == "TEST_CANONICAL:TEST_LOCATOR_T1"
    assert c.original_text == "  SYNTHETIC TEST TEXT T1 — अग्निः मूलम् ।  "
    assert c.edition_tag == "TEST_EDITION_001"
    assert c.numbering_scheme == "TEST_SCHEME_001"
    conn.close()


def test_g2_service_limit_invalid_queries_and_db_error() -> None:
    conn, repo = _seed_test_db()
    service = G2RetrievalService(repo)

    # Limit respected
    res_lim = service.search({"query": "SYNTHETIC", "limit": 2})
    assert res_lim.status == RetrievalStatus.RETRIEVED
    assert res_lim.candidate_count == 2
    assert len(res_lim.candidates) == 2

    # Unrelated query -> INSUFFICIENT_EVIDENCE
    res_none = service.search({"query": "nonexistent_token_xyz"})
    assert res_none.status == RetrievalStatus.INSUFFICIENT_EVIDENCE
    assert res_none.candidate_count == 0

    # Empty / whitespace / punctuation-only / bad limit / bad tier -> INVALID_QUERY
    assert service.search({"query": ""}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "   "}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "। ॥ ..."}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "SYNTHETIC", "limit": 0}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "SYNTHETIC", "limit": 51}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "SYNTHETIC", "evidence_tiers": ["T5"]}).status == RetrievalStatus.INVALID_QUERY
    assert service.search({"query": "SYNTHETIC", "evidence_tiers": ["T99"]}).status == RetrievalStatus.INVALID_QUERY

    # DB failure -> RETRIEVAL_ERROR (never fake success)
    conn.close()
    res_err = service.search({"query": "SYNTHETIC"})
    assert res_err.status == RetrievalStatus.RETRIEVAL_ERROR
    assert res_err.candidate_count == 0


def test_vidyarthi_api_endpoint_openapi_and_read_only_db(tmp_path: Path) -> None:
    db_file = tmp_path / "vidyarthi_ro.db"
    conn, _ = _seed_test_db(db_file)
    conn.close()

    def _override_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_connection] = _override_db
    try:
        client = TestClient(app)

        # OpenAPI includes the new endpoint
        openapi = client.get("/openapi.json").json()
        assert "/api/v1/vidyarthi/retrieval/search" in openapi["paths"]

        # Snapshot DB state before API calls
        check_conn = get_connection(db_file)
        before_rows = [
            dict(r)
            for r in check_conn.execute(
                "SELECT evidence_id, original_text, verification_status, updated_at FROM evidence_records ORDER BY id"
            ).fetchall()
        ]
        check_conn.close()

        # Valid search -> 200 RETRIEVED
        r_ok = client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "अग्निः", "limit": 5},
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["status"] == "RETRIEVED"
        assert body["candidate_count"] == 1
        assert body["candidates"][0]["evidence_id"] == (
            "TEST_SOURCE_001__TEST_EDITION_001__TEST_SCHEME_001__TEST_LOCATOR_T1__TEST_CORPUS_001"
        )

        # No-result search -> 200 INSUFFICIENT_EVIDENCE
        r_empty = client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "unmatched_term_999"},
        )
        assert r_empty.status_code == 200
        assert r_empty.json()["status"] == "INSUFFICIENT_EVIDENCE"
        assert r_empty.json()["candidate_count"] == 0

        # Invalid requests -> 422
        assert client.post("/api/v1/vidyarthi/retrieval/search", json={"query": "   "}).status_code == 422
        assert client.post("/api/v1/vidyarthi/retrieval/search", json={"query": "। ॥"}).status_code == 422
        assert client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "SYNTHETIC", "evidence_tiers": ["T5"]},
        ).status_code == 422
        assert client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "SYNTHETIC", "limit": 100},
        ).status_code == 422

        # Verify DB is completely unchanged (read-only)
        check_conn2 = get_connection(db_file)
        after_rows = [
            dict(r)
            for r in check_conn2.execute(
                "SELECT evidence_id, original_text, verification_status, updated_at FROM evidence_records ORDER BY id"
            ).fetchall()
        ]
        check_conn2.close()
        assert before_rows == after_rows
    finally:
        app.dependency_overrides.clear()


def test_vidyarthi_api_db_failure_returns_500() -> None:
    def _broken_db():
        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        # Intentionally uninitialized DB without evidence_fts/evidence_records
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_connection] = _broken_db
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "SYNTHETIC"},
        )
        assert resp.status_code == 500
        err = resp.json()
        assert err["status_code"] == 500
        assert "traceback" not in str(err).lower()
    finally:
        app.dependency_overrides.clear()


def _seed_governance_and_filter_db(
    db_path: str | Path = ":memory:",
) -> tuple[sqlite3.Connection, EvidenceRepository]:
    """Seed multi-source, multi-edition, multi-corpus synthetic fixtures."""
    conn = get_connection(db_path)
    init_db(conn)
    repo = EvidenceRepository(conn)

    repo.register_corpus_version(
        version_id="ACTIVE_CORPUS_V1",
        manifest_hash="1" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    repo.register_corpus_version(
        version_id="INACTIVE_CORPUS_V0",
        manifest_hash="0" * 64,
        is_active=False,
        approved_by="qa_lead",
    )

    for src, title in (
        ("SRC_ALPHA", "Synthetic Source Alpha"),
        ("SRC_BETA", "Synthetic Source Beta"),
        ("SRC_GAMMA", "Synthetic Source Gamma"),
    ):
        for ed in ("ED_ONE", "ED_TWO"):
            repo.register_source_and_edition(
                source_id=src,
                source_title=title,
                author="synthetic_author",
                edition_tag=ed,
                numbering_scheme="NUM_STD",
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                source_location=None,
                checksum="c" * 64,
            )

    def _insert(
        *,
        source_id: str,
        edition_tag: str,
        corpus_version: str,
        locator: str,
        language: str,
        text: str,
        tier: EvidenceTier = EvidenceTier.T1,
        status: VerificationStatus = VerificationStatus.APPROVED,
    ) -> str:
        rec = repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref=f"{source_id}:{locator}",
                source_id=source_id,
                source_title=f"Synthetic {source_id}",
                author="synthetic_author",
                edition_tag=edition_tag,
                numbering_scheme="NUM_STD",
                source_locator=locator,
                corpus_version=corpus_version,
                language=language,
                original_text=text,
                approved_translation=f"Synthetic translation {locator}",
                evidence_tier=tier,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic_fixture",
                    source_checksum="c" * 64,
                    ingested_at=datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
                    ingested_by="test_ingester",
                ),
            )
        )
        if status == VerificationStatus.APPROVED:
            repo.approve_record(
                rec.evidence_id,
                ApprovalRequest(
                    reviewer_id="test_reviewer",
                    reviewed_at=datetime(2026, 12, 1, 11, 0, tzinfo=timezone.utc),
                ),
            )
        return rec.evidence_id

    # Active approved records across sources, editions, languages, locators
    _insert(
        source_id="SRC_ALPHA",
        edition_tag="ED_ONE",
        corpus_version="ACTIVE_CORPUS_V1",
        locator="CH1.10",
        language="sa",
        text="HYBRID_KEY अग्निः दीपनम्",
    )
    _insert(
        source_id="SRC_ALPHA",
        edition_tag="ED_TWO",
        corpus_version="ACTIVE_CORPUS_V1",
        locator="CH1.20",
        language="sa-Latn",
        text="HYBRID_KEY agniḥ pācana",
    )
    _insert(
        source_id="SRC_BETA",
        edition_tag="ED_ONE",
        corpus_version="ACTIVE_CORPUS_V1",
        locator="CH2.10",
        language="en",
        text="HYBRID_KEY digestive fire marker",
    )
    _insert(
        source_id="SRC_GAMMA",
        edition_tag="ED_TWO",
        corpus_version="ACTIVE_CORPUS_V1",
        locator="CH1_SPECIAL",
        language="sa",
        text="HYBRID_KEY special underscore locator",
    )

    # Inactive corpus record (APPROVED, T1, matching query & filters, must be excluded)
    _insert(
        source_id="SRC_ALPHA",
        edition_tag="ED_ONE",
        corpus_version="INACTIVE_CORPUS_V0",
        locator="CH1.99",
        language="sa",
        text="HYBRID_KEY inactive_corpus_marker",
    )
    return conn, repo


def test_g2_inactive_corpus_and_orphan_corpus_excluded() -> None:
    conn, repo = _seed_governance_and_filter_db()
    service = G2RetrievalService(repo)

    # Inactive corpus record must never appear even when query & filters match
    res_inactive = service.search(
        {
            "query": "inactive_corpus_marker",
            "source_ids": ["SRC_ALPHA"],
            "edition_tags": ["ED_ONE"],
            "languages": ["sa"],
            "locator_prefix": "CH1",
        }
    )
    assert res_inactive.status == RetrievalStatus.INSUFFICIENT_EVIDENCE
    assert res_inactive.candidate_count == 0

    # Simulate an orphan / invalid corpus_version row (FK bypassed) -> must be excluded by JOIN
    with conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            """
            INSERT INTO evidence_records (
                evidence_id, canonical_passage_ref, edition_id, corpus_version,
                source_locator, language, original_text, approved_translation,
                evidence_tier, verification_status, provenance_json,
                supporting_premise_ids_json, norm_devanagari, norm_iast,
                folded_latin, norm_translation, created_at, updated_at
            )
            SELECT
                'ORPHAN_EID_001', 'ORPHAN:1', edition_id, 'MISSING_CORPUS_VERSION',
                'CH1.77', 'sa', 'HYBRID_KEY orphan_corpus_marker', 'Orphan translation',
                'T1', 'APPROVED', provenance_json,
                '[]', '', 'hybrid_key orphan_corpus_marker',
                'hybrid_key orphan_corpus_marker', 'orphan translation', created_at, updated_at
            FROM evidence_records LIMIT 1
            """
        )
        conn.execute("PRAGMA foreign_keys = ON")

    res_orphan = service.search({"query": "orphan_corpus_marker"})
    assert res_orphan.status == RetrievalStatus.INSUFFICIENT_EVIDENCE
    assert res_orphan.candidate_count == 0
    conn.close()


def test_g2_metadata_filters_and_semantics() -> None:
    conn, repo = _seed_governance_and_filter_db()
    service = G2RetrievalService(repo)

    # source_ids OR semantics within list
    res_src = service.search({"query": "HYBRID_KEY", "source_ids": ["SRC_ALPHA", "SRC_BETA"]})
    assert res_src.status == RetrievalStatus.RETRIEVED
    assert {c.source_id for c in res_src.candidates} == {"SRC_ALPHA", "SRC_BETA"}
    assert res_src.candidate_count == 3

    # edition_tags filter
    res_ed = service.search({"query": "HYBRID_KEY", "edition_tags": ["ED_ONE"]})
    assert res_ed.status == RetrievalStatus.RETRIEVED
    assert {c.edition_tag for c in res_ed.candidates} == {"ED_ONE"}
    assert res_ed.candidate_count == 2

    # languages filter
    res_lang = service.search({"query": "HYBRID_KEY", "languages": ["sa-Latn", "en"]})
    assert res_lang.status == RetrievalStatus.RETRIEVED
    assert {c.language for c in res_lang.candidates} == {"sa-Latn", "en"}
    assert res_lang.candidate_count == 2

    # locator_prefix filter
    res_loc = service.search({"query": "HYBRID_KEY", "locator_prefix": "CH1."})
    assert res_loc.status == RetrievalStatus.RETRIEVED
    assert {c.source_locator for c in res_loc.candidates} == {"CH1.10", "CH1.20"}

    # Combined AND semantics across multiple filters
    res_combo = service.search(
        {
            "query": "HYBRID_KEY",
            "source_ids": ["SRC_ALPHA"],
            "edition_tags": ["ED_TWO"],
            "languages": ["sa-Latn"],
            "locator_prefix": "CH1.",
        }
    )
    assert res_combo.status == RetrievalStatus.RETRIEVED
    assert res_combo.candidate_count == 1
    assert res_combo.candidates[0].source_locator == "CH1.20"

    # Wildcard escaping: '%' and '_' in locator_prefix must NOT act as SQL wildcards
    res_under = service.search({"query": "HYBRID_KEY", "locator_prefix": "CH1_"})
    assert res_under.status == RetrievalStatus.RETRIEVED
    assert [c.source_locator for c in res_under.candidates] == ["CH1_SPECIAL"]

    res_bare_pct = service.search({"query": "HYBRID_KEY", "locator_prefix": "%"})
    assert res_bare_pct.status == RetrievalStatus.INSUFFICIENT_EVIDENCE

    res_pct_prefix = service.search({"query": "HYBRID_KEY", "locator_prefix": "CH1%"})
    assert res_pct_prefix.status == RetrievalStatus.INSUFFICIENT_EVIDENCE

    # IAST & folded-Latin regression
    assert service.search({"query": "agniḥ"}).status == RetrievalStatus.RETRIEVED
    assert service.search({"query": "agnih"}).status == RetrievalStatus.RETRIEVED
    assert service.search({"query": "अग्निः"}).status == RetrievalStatus.RETRIEVED

    # Invalid / empty filter lists & blank values -> INVALID_QUERY
    for bad_payload in (
        {"query": "HYBRID_KEY", "source_ids": []},
        {"query": "HYBRID_KEY", "edition_tags": []},
        {"query": "HYBRID_KEY", "languages": []},
        {"query": "HYBRID_KEY", "source_ids": ["   "]},
        {"query": "HYBRID_KEY", "locator_prefix": "   "},
    ):
        assert service.search(bad_payload).status == RetrievalStatus.INVALID_QUERY

    # Empty repo-level filter list also fails closed
    assert repo.search_approved("HYBRID_KEY", source_ids=[]) == []
    assert repo.search_approved("HYBRID_KEY", locator_prefix="   ") == []
    conn.close()


def test_g2_empty_corpus_returns_insufficient_evidence() -> None:
    conn = get_connection(":memory:")
    init_db(conn)
    repo = EvidenceRepository(conn)
    service = G2RetrievalService(repo)

    res = service.search({"query": "SYNTHETIC"})
    assert res.status == RetrievalStatus.INSUFFICIENT_EVIDENCE
    assert res.candidate_count == 0
    assert res.candidates == []
    conn.close()


def test_vidyarthi_api_metadata_filters_and_validation(tmp_path: Path) -> None:
    db_file = tmp_path / "vidyarthi_filters.db"
    conn, _ = _seed_governance_and_filter_db(db_file)
    conn.close()

    def _override_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db_connection] = _override_db
    try:
        client = TestClient(app)

        # Valid filtered search
        resp = client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={
                "query": "HYBRID_KEY",
                "source_ids": ["SRC_ALPHA"],
                "edition_tags": ["ED_ONE"],
                "languages": ["sa"],
                "locator_prefix": "CH1",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "RETRIEVED"
        assert body["candidate_count"] == 1
        assert body["candidates"][0]["source_id"] == "SRC_ALPHA"
        assert body["candidates"][0]["edition_tag"] == "ED_ONE"

        # Invalid empty filter list -> 422
        bad = client.post(
            "/api/v1/vidyarthi/retrieval/search",
            json={"query": "HYBRID_KEY", "source_ids": []},
        )
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()
