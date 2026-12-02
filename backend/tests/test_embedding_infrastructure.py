"""Tests for Task 11C embedding adapters, float32 SQLite storage, and schema v3 migration.

Uses synthetic fixtures, temporary/in-memory databases, and mocked httpx transports ONLY.
Never makes live network calls or imports authentic Ayurveda source material.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import (  # noqa: E402
    _DDL_V1,
    SCHEMA_VERSION,
    _migrate_v1_to_v2,
    get_schema_version,
    init_db,
)
from app.repositories.embedding_repo import (  # noqa: E402
    DuplicateEmbeddingError,
    EmbeddingRepository,
    EmbeddingStorageError,
    EmbeddingValidationError,
    pack_float32_vector,
    unpack_float32_vector,
)
from app.repositories.evidence_repo import EvidenceRepository  # noqa: E402
from app.schemas.evidence import (  # noqa: E402
    ApprovalRequest,
    EvidenceCreate,
    EvidenceTier,
    LicenceInfo,
    LicenceStatus,
    ProvenanceInfo,
)
from app.services.embedding_adapter import (  # noqa: E402
    EmbeddingAdapter,
    EmbeddingAuthenticationError,
    EmbeddingProviderUnavailableError,
    EmbeddingResponseError,
    EmbeddingTimeoutError,
    MockEmbeddingAdapter,
)
from app.services.http_embedding_adapter import HttpEmbeddingAdapter  # noqa: E402


def _seed_v3_evidence(
    db_path: str | Path = ":memory:",
) -> tuple[sqlite3.Connection, EvidenceRepository, EmbeddingRepository, str]:
    conn = get_connection(db_path)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)

    ev_repo.register_corpus_version(
        version_id="SYNTH_CORPUS_V1",
        manifest_hash="a" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="SYNTH_SRC",
        source_title="Synthetic Embedding Test Source",
        author="test_author",
        edition_tag="SYNTH_ED",
        numbering_scheme="SYNTH_NUM",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref="SYNTH_SRC:1.1",
            source_id="SYNTH_SRC",
            source_title="Synthetic Embedding Test Source",
            author="test_author",
            edition_tag="SYNTH_ED",
            numbering_scheme="SYNTH_NUM",
            source_locator="1.1",
            corpus_version="SYNTH_CORPUS_V1",
            language="en",
            original_text="SYNTHETIC PASSAGE TEXT FOR EMBEDDING",
            approved_translation="Synthetic translation for embedding.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="b" * 64,
                ingested_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                ingested_by="test_ingester",
            ),
        )
    )
    ev_repo.approve_record(
        rec.evidence_id,
        ApprovalRequest(
            reviewer_id="test_reviewer",
            reviewed_at=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc),
        ),
    )
    return conn, ev_repo, emb_repo, rec.evidence_id


# ---------------------------------------------------------------------------
# Adapter tests
# ---------------------------------------------------------------------------


def test_mock_embedding_adapter_determinism_dimension_and_validation() -> None:
    adapter: EmbeddingAdapter = MockEmbeddingAdapter(model_id="mock-emb-v1", dimension=8)
    assert adapter.model_id == "mock-emb-v1"
    assert adapter.dimension == 8

    q1 = adapter.embed_query("synthetic query text")
    q2 = adapter.embed_query("synthetic   query   text")
    assert len(q1) == 8
    assert q1 == q2
    assert all(math.isfinite(v) for v in q1)
    assert math.isclose(math.sqrt(sum(v * v for v in q1)), 1.0, rel_tol=1e-6)

    p_vecs = adapter.embed_passages(["synthetic query text", "another synthetic passage"])
    assert len(p_vecs) == 2
    assert p_vecs[0] == q1
    assert p_vecs[1] != q1
    assert all(len(v) == 8 and all(math.isfinite(x) for x in v) for v in p_vecs)

    # Invalid inputs rejected
    with pytest.raises(ValueError):
        adapter.embed_query("")
    with pytest.raises(ValueError):
        adapter.embed_query("   ")
    with pytest.raises(ValueError):
        adapter.embed_passages([])
    with pytest.raises(ValueError):
        adapter.embed_passages(["valid", "   "])


def test_http_embedding_adapter_request_parsing_and_endpoint_security() -> None:
    captured: dict[str, object] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("Authorization")
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"object": "embedding", "index": 1, "embedding": [0.3, 0.4, 0.5, 0.6]},
                    {"object": "embedding", "index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]},
                ],
                "model": "ext-emb-v1",
            },
        )

    transport = httpx.MockTransport(_handler)
    adapter = HttpEmbeddingAdapter(
        endpoint_url="https://embeddings.example.test/v1",
        model_id="ext-emb-v1",
        dimension=4,
        api_key=SecretStr("super-secret-emb-key"),
        timeout_seconds=5.0,
        transport=transport,
    )

    vecs = adapter.embed_passages(["first", "second"])
    assert captured["url"] == "https://embeddings.example.test/v1/embeddings"
    assert captured["auth"] == "Bearer super-secret-emb-key"
    assert captured["body"] == {"model": "ext-emb-v1", "input": ["first", "second"]}
    assert vecs == [[0.1, 0.2, 0.3, 0.4], [0.3, 0.4, 0.5, 0.6]]

    # Non-localhost HTTP rejected; localhost HTTP allowed
    with pytest.raises(ValueError, match="HTTPS"):
        HttpEmbeddingAdapter(
            endpoint_url="http://remote.example.test/v1",
            model_id="ext-emb-v1",
            dimension=4,
        )
    local_transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            json={"data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2, 0.3, 0.4]}]},
        )
    )
    local_adapter = HttpEmbeddingAdapter(
        endpoint_url="http://127.0.0.1:8080/v1",
        model_id="ext-emb-v1",
        dimension=4,
        transport=local_transport,
    )
    assert local_adapter.embed_query("local test") == [0.1, 0.2, 0.3, 0.4]


def test_http_embedding_adapter_rejects_bad_dimensions_nan_inf_and_errors() -> None:
    secret_val = "sk-do-not-leak-999"

    # Wrong dimension
    t_dim = httpx.MockTransport(
        lambda req: httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})
    )
    a_dim = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="m1",
        dimension=4,
        api_key=SecretStr(secret_val),
        transport=t_dim,
    )
    with pytest.raises(EmbeddingResponseError, match="dimension mismatch"):
        a_dim.embed_query("test")

    # NaN / Infinity (simulated via raw text JSON since standard JSON doesn't emit NaN cleanly, or string)
    t_nan = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            content=b'{"data":[{"index":0,"embedding":[0.1, NaN, 0.3, 0.4]}]}',
            headers={"Content-Type": "application/json"},
        )
    )
    a_nan = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="m1",
        dimension=4,
        transport=t_nan,
    )
    with pytest.raises(EmbeddingResponseError):
        a_nan.embed_query("test")

    # Timeout
    def _timeout_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    a_timeout = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="m1",
        dimension=4,
        api_key=SecretStr(secret_val),
        transport=httpx.MockTransport(_timeout_handler),
    )
    with pytest.raises(EmbeddingTimeoutError) as exc_t:
        a_timeout.embed_query("test")
    assert secret_val not in str(exc_t.value)

    # Connection error
    def _conn_handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=req)

    a_conn = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="m1",
        dimension=4,
        api_key=SecretStr(secret_val),
        transport=httpx.MockTransport(_conn_handler),
    )
    with pytest.raises(EmbeddingProviderUnavailableError) as exc_c:
        a_conn.embed_query("test")
    assert secret_val not in str(exc_c.value)

    # Auth error never leaks secret
    a_auth = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="m1",
        dimension=4,
        api_key=SecretStr(secret_val),
        transport=httpx.MockTransport(lambda req: httpx.Response(401, json={"error": "bad key"})),
    )
    with pytest.raises(EmbeddingAuthenticationError) as exc_a:
        a_auth.embed_query("test")
    assert secret_val not in str(exc_a.value)


# ---------------------------------------------------------------------------
# Storage tests
# ---------------------------------------------------------------------------


def test_embedding_storage_roundtrip_and_validation() -> None:
    conn, _ev, emb_repo, eid = _seed_v3_evidence()
    vec = [0.25, -0.5, 0.75, 0.125]
    checksum = "c" * 64

    saved = emb_repo.save_embedding(
        evidence_id=eid,
        corpus_version="SYNTH_CORPUS_V1",
        embedding_model_id="mock-emb-v1",
        dimension=4,
        vector=vec,
        text_checksum=checksum,
    )
    assert saved.evidence_id == eid
    assert len(saved.vector) == 4
    for a, b in zip(saved.vector, vec):
        assert math.isclose(a, b, rel_tol=1e-6)

    loaded = emb_repo.load_embedding(
        eid,
        expected_model_id="mock-emb-v1",
        expected_dimension=4,
        expected_corpus_version="SYNTH_CORPUS_V1",
        expected_checksum=checksum,
    )
    assert loaded is not None
    assert loaded.vector == saved.vector

    # Reject wrong dimension / NaN / Inf / corrupted BLOB
    with pytest.raises(EmbeddingValidationError):
        emb_repo.save_embedding(
            evidence_id=eid,
            corpus_version="SYNTH_CORPUS_V1",
            embedding_model_id="m2",
            dimension=4,
            vector=[0.1, 0.2],
            text_checksum=checksum,
        )
    with pytest.raises(EmbeddingValidationError):
        pack_float32_vector([0.1, float("nan"), 0.3, 0.4], 4)
    with pytest.raises(EmbeddingValidationError):
        pack_float32_vector([0.1, float("inf"), 0.3, 0.4], 4)
    with pytest.raises(EmbeddingValidationError):
        unpack_float32_vector(b"\x00\x01\x02", 4)

    # Wrong model returns None; wrong corpus_version or stale checksum raises EmbeddingValidationError
    assert (
        emb_repo.load_embedding(eid, expected_model_id="other-model", expected_dimension=4)
        is None
    )
    with pytest.raises(EmbeddingValidationError, match="corpus_version"):
        emb_repo.load_embedding(
            eid,
            expected_model_id="mock-emb-v1",
            expected_dimension=4,
            expected_corpus_version="OTHER_CORPUS",
        )
    with pytest.raises(EmbeddingValidationError, match="text_checksum"):
        emb_repo.load_embedding(
            eid,
            expected_model_id="mock-emb-v1",
            expected_dimension=4,
            expected_checksum="d" * 64,
        )

    # Corrupt BLOB in DB detected on load
    with conn:
        conn.execute(
            "UPDATE evidence_embeddings SET vector_blob = ? WHERE evidence_id = ?",
            (b"bad", eid),
        )
    with pytest.raises(EmbeddingValidationError, match="Corrupted vector_blob"):
        emb_repo.load_embedding(eid, expected_model_id="mock-emb-v1", expected_dimension=4)

    conn.close()


def test_embedding_uniqueness_and_foreign_key_cascade() -> None:
    conn, ev_repo, emb_repo, eid = _seed_v3_evidence()
    checksum = "e" * 64
    emb_repo.save_embedding(
        evidence_id=eid,
        corpus_version="SYNTH_CORPUS_V1",
        embedding_model_id="mock-emb-v1",
        dimension=4,
        vector=[0.1, 0.2, 0.3, 0.4],
        text_checksum=checksum,
    )

    # Duplicate (evidence_id, embedding_model_id) rejected by default
    with pytest.raises(DuplicateEmbeddingError):
        emb_repo.save_embedding(
            evidence_id=eid,
            corpus_version="SYNTH_CORPUS_V1",
            embedding_model_id="mock-emb-v1",
            dimension=4,
            vector=[0.2, 0.3, 0.4, 0.5],
            text_checksum=checksum,
        )

    # Explicit upsert updates cleanly
    updated = emb_repo.save_embedding(
        evidence_id=eid,
        corpus_version="SYNTH_CORPUS_V1",
        embedding_model_id="mock-emb-v1",
        dimension=4,
        vector=[0.2, 0.3, 0.4, 0.5],
        text_checksum=checksum,
        upsert=True,
    )
    assert math.isclose(updated.vector[0], 0.2, rel_tol=1e-6)

    # Deleting evidence record cascades to evidence_embeddings
    ev_repo.delete_record(eid)
    count = conn.execute(
        "SELECT COUNT(*) FROM evidence_embeddings WHERE evidence_id = ?",
        (eid,),
    ).fetchone()[0]
    assert count == 0

    # FK enforcement blocks orphan embedding insertion
    with pytest.raises(EmbeddingStorageError):
        emb_repo.save_embedding(
            evidence_id="NONEXISTENT_EID",
            corpus_version="SYNTH_CORPUS_V1",
            embedding_model_id="mock-emb-v1",
            dimension=4,
            vector=[0.1, 0.2, 0.3, 0.4],
            text_checksum=checksum,
        )
    conn.close()


# ---------------------------------------------------------------------------
# Migration & Config tests
# ---------------------------------------------------------------------------


def test_v2_to_v3_migration_preserves_records_and_is_idempotent(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_v2.db"
    conn = get_connection(db_file)
    conn.executescript(_DDL_V1)
    _migrate_v1_to_v2(conn)
    with conn:
        conn.execute("INSERT INTO schema_meta (key, value) VALUES ('schema_version', '2')")

    ev_repo = EvidenceRepository(conn)
    ev_repo.register_corpus_version(
        version_id="V2_CORPUS",
        manifest_hash="f" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_source_and_edition(
        source_id="V2_SRC",
        source_title="V2 Synthetic Source",
        author="v2_author",
        edition_tag="V2_ED",
        numbering_scheme="V2_NUM",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="f" * 64,
    )
    rec = ev_repo.insert_draft(
        EvidenceCreate(
            canonical_passage_ref="V2_SRC:1.1",
            source_id="V2_SRC",
            source_title="V2 Synthetic Source",
            author="v2_author",
            edition_tag="V2_ED",
            numbering_scheme="V2_NUM",
            source_locator="1.1",
            corpus_version="V2_CORPUS",
            language="en",
            original_text="V2 EXISTING RECORD",
            approved_translation="V2 existing translation.",
            evidence_tier=EvidenceTier.T1,
            licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
            provenance=ProvenanceInfo(
                extraction_method="synthetic_fixture",
                source_checksum="f" * 64,
                ingested_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                ingested_by="test_ingester",
            ),
        )
    )
    ev_repo.approve_record(
        rec.evidence_id,
        ApprovalRequest(
            reviewer_id="test_reviewer",
            reviewed_at=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc),
        ),
    )

    assert get_schema_version(conn) == 2

    # Migrate v2 -> latest schema
    assert init_db(conn) == SCHEMA_VERSION
    assert get_schema_version(conn) == SCHEMA_VERSION

    # Repeated migration is safe & idempotent
    assert init_db(conn) == SCHEMA_VERSION

    # Existing record & corpus state preserved
    loaded_rec = ev_repo.get_by_evidence_id(rec.evidence_id)
    assert loaded_rec is not None
    assert loaded_rec.original_text == "V2 EXISTING RECORD"
    assert loaded_rec.verification_status.value == "APPROVED"
    assert ev_repo.is_corpus_version_active("V2_CORPUS") is True

    tables = {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    assert "evidence_embeddings" in tables
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_embedding_config_safe_defaults() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.EMBEDDING_PROVIDER == "disabled"
    assert cfg.EMBEDDING_ENDPOINT_URL is None
    assert cfg.EMBEDDING_API_KEY is None
    assert cfg.MODEL_PROVIDER == "mock"
