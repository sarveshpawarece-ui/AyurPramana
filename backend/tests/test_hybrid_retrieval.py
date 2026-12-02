"""Synthetic tests for Task 11D hybrid lexical + semantic retrieval, RRF, and fallback.

Uses controlled test-only vectors, temporary/in-memory SQLite databases, and mocked HTTP
transports ONLY. Never imports authentic Ayurveda corpus material or calls live providers.
"""

from __future__ import annotations

import math
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.api.v1.vidyarthi import get_db_connection  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.db.database import get_connection  # noqa: E402
from app.db.schema import init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.repositories.embedding_repo import (  # noqa: E402
    EmbeddingRepository,
    compute_evidence_text_checksum,
)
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
from app.schemas.retrieval import RetrievalMode, RetrievalStatus  # noqa: E402
from app.services.embedding_factory import create_embedding_adapter  # noqa: E402
from app.services.http_embedding_adapter import HttpEmbeddingAdapter  # noqa: E402
from app.services.retrieval import (  # noqa: E402
    G2RetrievalService,
    cosine_similarity,
    reciprocal_rank_fusion,
)


class ControlledTestEmbeddingAdapter:
    """Test-only adapter returning explicitly defined vectors for known synthetic inputs.

    Does NOT represent real semantic understanding.
    """

    def __init__(
        self,
        *,
        mapping: dict[str, list[float]],
        model_id: str = "ctrl-emb-v1",
        dimension: int = 4,
        exc_to_raise: Exception | None = None,
    ) -> None:
        self._mapping = mapping
        self._model_id = model_id
        self._dimension = dimension
        self._exc_to_raise = exc_to_raise

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_query(self, text: str) -> list[float]:
        if self._exc_to_raise is not None:
            raise self._exc_to_raise
        return list(self._mapping.get(text, [1.0, 0.0, 0.0, 0.0]))

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        if self._exc_to_raise is not None:
            raise self._exc_to_raise
        return [list(self._mapping.get(t, [1.0, 0.0, 0.0, 0.0])) for t in texts]


def _seed_hybrid_db() -> tuple[sqlite3.Connection, EvidenceRepository, EmbeddingRepository, dict[str, str]]:
    conn = get_connection(":memory:")
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)

    ev_repo.register_corpus_version(
        version_id="ACT_V1",
        manifest_hash="1" * 64,
        is_active=True,
        approved_by="qa_lead",
    )
    ev_repo.register_corpus_version(
        version_id="INACT_V0",
        manifest_hash="0" * 64,
        is_active=False,
        approved_by="qa_lead",
    )

    for src in ("SRC_A", "SRC_B"):
        for ed in ("ED_1", "ED_2"):
            ev_repo.register_source_and_edition(
                source_id=src,
                source_title=f"Synthetic {src}",
                author="test_author",
                edition_tag=ed,
                numbering_scheme="NUM_1",
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                source_location=None,
                checksum="a" * 64,
            )

    ids: dict[str, str] = {}

    def _add(
        key: str,
        *,
        src: str = "SRC_A",
        ed: str = "ED_1",
        corpus: str = "ACT_V1",
        loc: str,
        lang: str = "en",
        text: str,
        trans: str,
        tier: EvidenceTier = EvidenceTier.T1,
        status: VerificationStatus = VerificationStatus.APPROVED,
        premises: list[str] | None = None,
        vec: list[float] | None = None,
        model_id: str = "ctrl-emb-v1",
    ) -> str:
        rec = ev_repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref=f"{src}:{loc}",
                source_id=src,
                source_title=f"Synthetic {src}",
                author="test_author",
                edition_tag=ed,
                numbering_scheme="NUM_1",
                source_locator=loc,
                corpus_version=corpus,
                language=lang,
                original_text=text,
                approved_translation=trans,
                evidence_tier=tier,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic_fixture",
                    source_checksum="a" * 64,
                    ingested_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                    ingested_by="test_ingester",
                ),
                supporting_premise_ids=premises or [],
            )
        )
        if status == VerificationStatus.APPROVED:
            ev_repo.approve_record(
                rec.evidence_id,
                ApprovalRequest(
                    reviewer_id="test_reviewer",
                    reviewed_at=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc),
                ),
            )
        elif status == VerificationStatus.DEPRECATED:
            ev_repo.deprecate_record(rec.evidence_id)

        if vec is not None:
            emb_repo.save_embedding(
                evidence_id=rec.evidence_id,
                corpus_version=corpus,
                embedding_model_id=model_id,
                dimension=len(vec),
                vector=vec,
                text_checksum=compute_evidence_text_checksum(text, trans),
            )
        ids[key] = rec.evidence_id
        return rec.evidence_id

    # Both lexical + semantic match for query "HYBRID_TOKEN"
    _add(
        "both_1",
        loc="1.1",
        text="HYBRID_TOKEN अग्निः primary passage",
        trans="Translation with HYBRID_TOKEN.",
        tier=EvidenceTier.T2,
        vec=[0.9, 0.1, 0.0, 0.0],
    )
    # Lexical-only match (no embedding stored)
    _add(
        "lex_only",
        loc="1.2",
        src="SRC_B",
        ed="ED_2",
        lang="sa",
        text="HYBRID_TOKEN agniḥ lexical only",
        trans="Lexical only translation.",
        tier=EvidenceTier.T1,
        vec=None,
    )
    # Semantic-only match (no HYBRID_TOKEN in text, high cosine similarity)
    _add(
        "sem_only",
        loc="2.1",
        text="conceptual_only_passage",
        trans="No overlapping lexical token here.",
        tier=EvidenceTier.T1,
        vec=[1.0, 0.0, 0.0, 0.0],
    )
    # Excluded governance records with perfect semantic vector [1, 0, 0, 0]
    _add(
        "inactive",
        corpus="INACT_V0",
        loc="9.1",
        text="HYBRID_TOKEN inactive",
        trans="Inactive corpus.",
        vec=[1.0, 0.0, 0.0, 0.0],
    )
    _add(
        "draft",
        loc="9.2",
        text="HYBRID_TOKEN draft",
        trans="Draft record.",
        status=VerificationStatus.DRAFT,
        vec=[1.0, 0.0, 0.0, 0.0],
    )
    _add(
        "deprecated",
        loc="9.3",
        text="HYBRID_TOKEN deprecated",
        trans="Deprecated record.",
        status=VerificationStatus.DEPRECATED,
        vec=[1.0, 0.0, 0.0, 0.0],
    )
    _add(
        "t5",
        loc="9.4",
        text="HYBRID_TOKEN t5",
        trans="T5 record.",
        tier=EvidenceTier.T5,
        premises=[ids["both_1"]],
        vec=[1.0, 0.0, 0.0, 0.0],
    )
    return conn, ev_repo, emb_repo, ids


def test_cosine_similarity_validation_and_math() -> None:
    assert math.isclose(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0, rel_tol=1e-9)
    assert math.isclose(cosine_similarity([1.0, 0.0], [0.0, 1.0]), 0.0, abs_tol=1e-9)
    with pytest.raises(ValueError, match="equal dimensions"):
        cosine_similarity([1.0, 0.0], [1.0])
    with pytest.raises(ValueError, match="zero-norm"):
        cosine_similarity([0.0, 0.0], [1.0, 0.0])
    with pytest.raises(ValueError, match="finite"):
        cosine_similarity([float("nan"), 0.0], [1.0, 0.0])


def test_rrf_deduplication_math_and_deterministic_tie_breaking() -> None:
    conn, ev_repo, _emb_repo, ids = _seed_hybrid_db()
    r_both = ev_repo.get_by_evidence_id(ids["both_1"])
    r_lex = ev_repo.get_by_evidence_id(ids["lex_only"])
    r_sem = ev_repo.get_by_evidence_id(ids["sem_only"])
    assert r_both and r_lex and r_sem

    # both_1 appears in both rank 1 and rank 2 -> highest fused RRF score
    fused = reciprocal_rank_fusion(
        [r_both, r_lex],
        [r_sem, r_both],
        k=60,
        w_lex=1.0,
        w_sem=1.0,
        limit=10,
    )
    assert [f.record.evidence_id for f in fused] == [
        ids["both_1"],
        ids["sem_only"],  # T1 beats T1? sem_only is rank 1 (1/61), lex_only is rank 2 (1/62)
        ids["lex_only"],
    ]
    assert math.isclose(fused[0].rrf_score, (1.0 / 61) + (1.0 / 62), rel_tol=1e-12)
    assert fused[0].lexical_rank == 1
    assert fused[0].semantic_rank == 2

    # Equal score tie-breaking: sem_only (T1) vs both_1 (T2) when each is rank 1 in one channel
    tied = reciprocal_rank_fusion([r_both], [r_sem], k=60, limit=10)
    assert [t.record.evidence_id for t in tied] == [ids["sem_only"], ids["both_1"]]

    # Limit applied after fusion
    limited = reciprocal_rank_fusion([r_both, r_lex], [r_sem, r_both], k=60, limit=2)
    assert len(limited) == 2
    conn.close()


def test_hybrid_retrieval_governance_metadata_and_stale_checksum() -> None:
    conn, ev_repo, emb_repo, ids = _seed_hybrid_db()
    adapter = ControlledTestEmbeddingAdapter(mapping={"HYBRID_TOKEN": [1.0, 0.0, 0.0, 0.0]})
    service = G2RetrievalService(
        ev_repo,
        embedding_repo=emb_repo,
        embedding_adapter=adapter,
    )

    res = service.search({"query": "HYBRID_TOKEN", "limit": 10})
    assert res.status == RetrievalStatus.RETRIEVED
    assert res.diagnostics is not None
    assert res.diagnostics.retrieval_mode == RetrievalMode.HYBRID
    returned_ids = {c.evidence_id for c in res.candidates}
    assert returned_ids == {ids["both_1"], ids["lex_only"], ids["sem_only"]}
    # Inactive, DRAFT, DEPRECATED, T5 excluded from both channels
    assert ids["inactive"] not in returned_ids
    assert ids["draft"] not in returned_ids
    assert ids["deprecated"] not in returned_ids
    assert ids["t5"] not in returned_ids
    # Candidate in both channels deduplicated and has both ranks populated
    both_cand = next(c for c in res.candidates if c.evidence_id == ids["both_1"])
    assert both_cand.lexical_rank is not None
    assert both_cand.semantic_rank is not None
    assert both_cand.rrf_score is not None

    # Metadata filters apply to semantic channel too (SRC_B excludes SRC_A semantic-only)
    res_src_b = service.search({"query": "HYBRID_TOKEN", "source_ids": ["SRC_B"]})
    assert res_src_b.status == RetrievalStatus.RETRIEVED
    assert [c.evidence_id for c in res_src_b.candidates] == [ids["lex_only"]]
    assert res_src_b.diagnostics is not None
    assert res_src_b.diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK

    # Semantic-only query (no lexical match) retrieves sem_only via SEMANTIC_ONLY
    res_sem = service.search({"query": "unmatched_lexical_query"})
    assert res_sem.status == RetrievalStatus.RETRIEVED
    assert res_sem.diagnostics is not None
    assert res_sem.diagnostics.retrieval_mode == RetrievalMode.SEMANTIC_ONLY
    assert ids["sem_only"] in {c.evidence_id for c in res_sem.candidates}

    # Stale checksum detected when approved_translation changes
    ev_repo.update_record(ids["sem_only"], approved_translation="Modified approved translation.")
    res_stale = service.search({"query": "unmatched_lexical_query"})
    assert res_stale.diagnostics is not None
    assert res_stale.diagnostics.skipped_stale_vectors >= 1
    assert ids["sem_only"] not in {c.evidence_id for c in res_stale.candidates}
    conn.close()


def test_fallback_policies_and_strict_hybrid_mode() -> None:
    conn, ev_repo, emb_repo, ids = _seed_hybrid_db()

    # 1. Disabled embedding provider -> lexical_fallback
    svc_disabled = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=None)
    r_dis = svc_disabled.search({"query": "HYBRID_TOKEN"})
    assert r_dis.status == RetrievalStatus.RETRIEVED
    assert r_dis.diagnostics is not None
    assert r_dis.diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK
    assert "disabled" in (r_dis.diagnostics.fallback_reason or "").lower()
    assert {c.evidence_id for c in r_dis.candidates} == {ids["both_1"], ids["lex_only"]}

    # 2. HTTP timeout -> lexical_fallback (and strict_hybrid -> RETRIEVAL_ERROR)
    def _timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=req)

    http_timeout = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="ctrl-emb-v1",
        dimension=4,
        api_key=SecretStr("secret-key-never-leak"),
        transport=httpx.MockTransport(_timeout),
    )
    svc_timeout = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=http_timeout)
    r_to = svc_timeout.search({"query": "HYBRID_TOKEN"})
    assert r_to.status == RetrievalStatus.RETRIEVED
    assert r_to.diagnostics is not None
    assert r_to.diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK
    assert "timed out" in (r_to.diagnostics.fallback_reason or "").lower()

    svc_strict = G2RetrievalService(
        ev_repo, embedding_repo=emb_repo, embedding_adapter=http_timeout, strict_hybrid=True
    )
    r_strict = svc_strict.search({"query": "HYBRID_TOKEN"})
    assert r_strict.status == RetrievalStatus.RETRIEVAL_ERROR
    assert "secret-key-never-leak" not in r_strict.message

    # 3. HTTP auth failure -> lexical_fallback without leaking secret
    http_auth = HttpEmbeddingAdapter(
        endpoint_url="https://emb.example.test/v1",
        model_id="ctrl-emb-v1",
        dimension=4,
        api_key=SecretStr("secret-key-never-leak"),
        transport=httpx.MockTransport(lambda req: httpx.Response(401, json={"error": "denied"})),
    )
    svc_auth = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=http_auth)
    r_auth = svc_auth.search({"query": "HYBRID_TOKEN"})
    assert r_auth.status == RetrievalStatus.RETRIEVED
    assert r_auth.diagnostics is not None
    assert r_auth.diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK
    assert "secret-key-never-leak" not in (r_auth.diagnostics.fallback_reason or "")

    # 4. Wrong-dimension or zero-norm query embedding -> lexical_fallback
    bad_dim = ControlledTestEmbeddingAdapter(mapping={"HYBRID_TOKEN": [1.0, 0.0]}, dimension=4)
    svc_baddim = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=bad_dim)
    assert svc_baddim.search({"query": "HYBRID_TOKEN"}).diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK

    zero_vec = ControlledTestEmbeddingAdapter(mapping={"HYBRID_TOKEN": [0.0, 0.0, 0.0, 0.0]}, dimension=4)
    svc_zero = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=zero_vec)
    assert svc_zero.search({"query": "HYBRID_TOKEN"}).diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK

    # 5. Incompatible model_id (no stored vectors for that model) -> lexical_fallback
    other_model = ControlledTestEmbeddingAdapter(mapping={"HYBRID_TOKEN": [1.0, 0.0, 0.0, 0.0]}, model_id="other-model")
    svc_other = G2RetrievalService(ev_repo, embedding_repo=emb_repo, embedding_adapter=other_model)
    r_other = svc_other.search({"query": "HYBRID_TOKEN"})
    assert r_other.diagnostics is not None
    assert r_other.diagnostics.retrieval_mode == RetrievalMode.LEXICAL_FALLBACK
    assert "no compatible stored embeddings" in (r_other.diagnostics.fallback_reason or "").lower()
    conn.close()


def test_api_lifespan_and_synthetic_latency_benchmark(tmp_path: Path) -> None:
    db_file = tmp_path / "hybrid_bench.db"
    conn = get_connection(db_file)
    init_db(conn)
    ev_repo = EvidenceRepository(conn)
    emb_repo = EmbeddingRepository(conn)
    ev_repo.register_corpus_version(
        version_id="BENCH_V1",
        manifest_hash="a" * 64,
        is_active=True,
        approved_by="qa",
    )
    ev_repo.register_source_and_edition(
        source_id="BENCH_SRC",
        source_title="Bench Source",
        author="auth",
        edition_tag="ED1",
        numbering_scheme="NUM1",
        licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
        source_location=None,
        checksum="b" * 64,
    )

    # Seed 50 synthetic records with 16-d embeddings for a small local benchmark
    adapter = create_embedding_adapter(Settings(_env_file=None, EMBEDDING_PROVIDER="mock", EMBEDDING_DIMENSION=16))
    assert adapter is not None
    for idx in range(50):
        txt = f"BENCH_TERM_{idx} synthetic passage"
        trans = f"Bench translation {idx}"
        rec = ev_repo.insert_draft(
            EvidenceCreate(
                canonical_passage_ref=f"BENCH:{idx}",
                source_id="BENCH_SRC",
                source_title="Bench Source",
                author="auth",
                edition_tag="ED1",
                numbering_scheme="NUM1",
                source_locator=f"1.{idx}",
                corpus_version="BENCH_V1",
                language="en",
                original_text=txt,
                approved_translation=trans,
                evidence_tier=EvidenceTier.T1,
                licence=LicenceInfo(status=LicenceStatus.PUBLIC_DOMAIN),
                provenance=ProvenanceInfo(
                    extraction_method="synthetic",
                    source_checksum="b" * 64,
                    ingested_at=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                    ingested_by="qa",
                ),
            )
        )
        ev_repo.approve_record(
            rec.evidence_id,
            ApprovalRequest(reviewer_id="rev", reviewed_at=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc)),
        )
        emb_repo.save_embedding(
            evidence_id=rec.evidence_id,
            corpus_version="BENCH_V1",
            embedding_model_id=adapter.model_id,
            dimension=adapter.dimension,
            vector=adapter.embed_query(txt),
            text_checksum=compute_evidence_text_checksum(txt, trans),
        )
    conn.close()

    test_app = create_app(Settings(_env_file=None, EMBEDDING_PROVIDER="mock", EMBEDDING_DIMENSION=16))

    def _override_db():
        c = get_connection(db_file)
        try:
            yield c
        finally:
            c.close()

    test_app.dependency_overrides[get_db_connection] = _override_db
    try:
        with TestClient(test_app) as client:
            t0 = time.perf_counter()
            resp = client.post(
                "/api/v1/vidyarthi/retrieval/search",
                json={"query": "BENCH_TERM_5", "limit": 5},
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] == "RETRIEVED"
            assert body["diagnostics"]["retrieval_mode"] == "hybrid"
            assert elapsed_ms < 2000.0
    finally:
        test_app.dependency_overrides.clear()
