"""G2 hybrid retrieval service for Vidyarthi Mode.

Combines governed SQLite FTS5 lexical retrieval with optional governed semantic
retrieval and deterministic Reciprocal Rank Fusion (RRF).
G2 retrieves candidate APPROVED T1-T4 passages from active corpus versions;
it does NOT approve evidence, verify claims (G4), or perform clinical safety checks (G5).
"""

from __future__ import annotations

import logging
import math
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import ValidationError

from app.repositories.embedding_repo import EmbeddingRepository
from app.repositories.evidence_repo import EvidenceRepository
from app.schemas.evidence import EvidenceRecord, EvidenceTier
from app.schemas.retrieval import (
    RetrievalDiagnostics,
    RetrievalMode,
    RetrievalSearchRequest,
    RetrievalSearchResponse,
    RetrievalStatus,
    RetrievedEvidenceCandidate,
)
from app.services.embedding_adapter import (
    EmbeddingAdapter,
    EmbeddingAdapterError,
    EmbeddingAuthenticationError,
    EmbeddingProviderUnavailableError,
    EmbeddingRateLimitError,
    EmbeddingTimeoutError,
    validate_embedding_vector,
)
from app.services.text_normalization import (
    fold_iast_to_latin,
    normalize_devanagari,
    sanitize_fts_query,
)

logger = logging.getLogger("ayurpramana.g2")

_TIER_ORDER: dict[EvidenceTier, int] = {
    EvidenceTier.T1: 1,
    EvidenceTier.T2: 2,
    EvidenceTier.T3: 3,
    EvidenceTier.T4: 4,
    EvidenceTier.T5: 5,
}


def _normalize_query_for_display(raw_query: str) -> str:
    """Compute normalized lexical query string matching repository FTS5 preparation."""
    deva_norm = normalize_devanagari(raw_query)
    folded = fold_iast_to_latin(raw_query)
    combined = folded if folded else deva_norm
    if deva_norm and folded and deva_norm != folded:
        combined = f"{deva_norm} {folded}"
    return sanitize_fts_query(combined)


def cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> float:
    """Compute deterministic standard-library cosine similarity with strict validation."""
    if len(vec_a) == 0 or len(vec_a) != len(vec_b):
        raise ValueError("Vectors must be non-empty and have equal dimensions.")

    dot = 0.0
    norm_a_sq = 0.0
    norm_b_sq = 0.0
    for a, b in zip(vec_a, vec_b):
        if not (math.isfinite(a) and math.isfinite(b)):
            raise ValueError("Vectors must contain only finite values.")
        dot += a * b
        norm_a_sq += a * a
        norm_b_sq += b * b

    if norm_a_sq == 0.0 or norm_b_sq == 0.0:
        raise ValueError("Cannot compute cosine similarity for a zero-norm vector.")

    return dot / (math.sqrt(norm_a_sq) * math.sqrt(norm_b_sq))


@dataclass(frozen=True)
class FusedCandidate:
    """Internal fused retrieval entry preserving channel ranks and RRF score."""

    record: EvidenceRecord
    lexical_rank: int | None
    semantic_rank: int | None
    rrf_score: float


def reciprocal_rank_fusion(
    lexical_records: Sequence[EvidenceRecord],
    semantic_records: Sequence[EvidenceRecord],
    *,
    k: int = 60,
    w_lex: float = 1.0,
    w_sem: float = 1.0,
    limit: int = 10,
) -> list[FusedCandidate]:
    """Deterministically fuse lexical and semantic rankings via RRF."""
    if k <= 0:
        raise ValueError("RRF k must be positive.")

    entries: dict[str, dict[str, object]] = {}

    for rank, rec in enumerate(lexical_records, start=1):
        slot = entries.setdefault(
            rec.evidence_id,
            {"record": rec, "lexical_rank": None, "semantic_rank": None, "score": 0.0},
        )
        if slot["lexical_rank"] is None:
            slot["lexical_rank"] = rank
            slot["score"] = float(slot["score"]) + (w_lex / (k + rank))

    for rank, rec in enumerate(semantic_records, start=1):
        slot = entries.setdefault(
            rec.evidence_id,
            {"record": rec, "lexical_rank": None, "semantic_rank": None, "score": 0.0},
        )
        if slot["semantic_rank"] is None:
            slot["semantic_rank"] = rank
            slot["score"] = float(slot["score"]) + (w_sem / (k + rank))

    fused = [
        FusedCandidate(
            record=slot["record"],  # type: ignore[arg-type]
            lexical_rank=slot["lexical_rank"],  # type: ignore[arg-type]
            semantic_rank=slot["semantic_rank"],  # type: ignore[arg-type]
            rrf_score=float(slot["score"]),
        )
        for slot in entries.values()
    ]

    fused.sort(
        key=lambda item: (
            -item.rrf_score,
            _TIER_ORDER.get(item.record.evidence_tier, 99),
            item.record.evidence_id,
        )
    )
    return fused[:limit]


def _to_candidate(
    record: EvidenceRecord,
    *,
    lexical_rank: int | None = None,
    semantic_rank: int | None = None,
    rrf_score: float | None = None,
) -> RetrievedEvidenceCandidate:
    """Project an EvidenceRecord onto the read-only student-facing candidate schema."""
    return RetrievedEvidenceCandidate(
        evidence_id=record.evidence_id,
        canonical_passage_ref=record.canonical_passage_ref,
        source_id=record.source_id,
        source_title=record.source_title,
        author=record.author,
        edition_tag=record.edition_tag,
        numbering_scheme=record.numbering_scheme,
        source_locator=record.source_locator,
        corpus_version=record.corpus_version,
        language=record.language,
        original_text=record.original_text,
        approved_translation=record.approved_translation,
        evidence_tier=record.evidence_tier,
        verification_status=record.verification_status,
        licence=record.licence,
        source_location=record.source_location,
        lexical_rank=lexical_rank,
        semantic_rank=semantic_rank,
        rrf_score=rrf_score,
    )


def _safe_semantic_failure_reason(exc: Exception) -> str:
    if isinstance(exc, EmbeddingTimeoutError):
        return "Semantic retrieval unavailable: embedding request timed out."
    if isinstance(exc, EmbeddingAuthenticationError):
        return "Semantic retrieval unavailable: embedding authentication failed."
    if isinstance(exc, EmbeddingRateLimitError):
        return "Semantic retrieval unavailable: embedding provider rate-limited."
    if isinstance(exc, EmbeddingProviderUnavailableError):
        return "Semantic retrieval unavailable: embedding provider unreachable."
    return "Semantic retrieval unavailable: invalid query embedding."


class G2RetrievalService:
    """Read-only governed G2 retrieval service supporting lexical and hybrid RRF."""

    def __init__(
        self,
        repo: EvidenceRepository,
        *,
        embedding_repo: EmbeddingRepository | None = None,
        embedding_adapter: EmbeddingAdapter | None = None,
        strict_hybrid: bool = False,
        rrf_k: int = 60,
        lexical_weight: float = 1.0,
        semantic_weight: float = 1.0,
        pool_multiplier: int = 3,
        min_pool_size: int = 30,
        max_pool_size: int = 150,
    ) -> None:
        self.repo = repo
        self.embedding_repo = embedding_repo
        self.embedding_adapter = embedding_adapter
        self._strict_hybrid = strict_hybrid
        self._rrf_k = rrf_k
        self._lexical_weight = lexical_weight
        self._semantic_weight = semantic_weight
        self._pool_multiplier = pool_multiplier
        self._min_pool_size = min_pool_size
        self._max_pool_size = max_pool_size

    def _pool_limit(self, requested_limit: int) -> int:
        return min(max(requested_limit * self._pool_multiplier, self._min_pool_size), self._max_pool_size)

    def search(self, request: RetrievalSearchRequest | dict) -> RetrievalSearchResponse:
        """Validate query, run governed lexical/semantic retrieval + RRF, and return G2 status."""
        try:
            validated = (
                request
                if isinstance(request, RetrievalSearchRequest)
                else RetrievalSearchRequest.model_validate(request)
            )
        except ValidationError as exc:
            raw_q = request.get("query", "") if isinstance(request, dict) else ""
            return RetrievalSearchResponse(
                status=RetrievalStatus.INVALID_QUERY,
                query=str(raw_q),
                normalized_query="",
                candidate_count=0,
                candidates=[],
                message=f"Invalid retrieval query: {exc.errors()[0].get('msg', 'validation failed')}",
            )

        normalized = _normalize_query_for_display(validated.query)
        if not normalized:
            return RetrievalSearchResponse(
                status=RetrievalStatus.INVALID_QUERY,
                query=validated.query,
                normalized_query="",
                candidate_count=0,
                candidates=[],
                message="Query contains no searchable lexical tokens after punctuation removal.",
            )

        requested_tiers: list[EvidenceTier] | None = (
            [EvidenceTier(t.value) for t in validated.evidence_tiers]
            if validated.evidence_tiers is not None
            else None
        )

        pool_limit = self._pool_limit(validated.limit)
        semantic_records: list[EvidenceRecord] = []
        fallback_reason: str | None = None
        skipped_stale = 0
        skipped_invalid = 0
        semantic_ran = False

        # --- Semantic Channel ---
        if self.embedding_adapter is None or self.embedding_repo is None:
            fallback_reason = "Embedding provider is disabled."
        else:
            try:
                raw_q_vec = self.embedding_adapter.embed_query(validated.query)
                q_vec = validate_embedding_vector(raw_q_vec, self.embedding_adapter.dimension)
                # Ensure non-zero norm query vector
                if math.sqrt(sum(v * v for v in q_vec)) == 0.0:
                    raise ValueError("Query embedding has zero norm.")
            except (EmbeddingAdapterError, ValueError) as exc:
                logger.warning("G2 semantic query embedding failed: %s", type(exc).__name__)
                fallback_reason = _safe_semantic_failure_reason(exc)
            else:
                try:
                    load_res = self.embedding_repo.load_governed_embeddings(
                        embedding_model_id=self.embedding_adapter.model_id,
                        expected_dimension=self.embedding_adapter.dimension,
                        evidence_tiers=requested_tiers,
                        source_ids=validated.source_ids,
                        edition_tags=validated.edition_tags,
                        locator_prefix=validated.locator_prefix,
                        languages=validated.languages,
                    )
                except (sqlite3.Error, Exception) as exc:
                    logger.error("G2 semantic storage error: %s", type(exc).__name__)
                    return RetrievalSearchResponse(
                        status=RetrievalStatus.RETRIEVAL_ERROR,
                        query=validated.query,
                        normalized_query=normalized,
                        candidate_count=0,
                        candidates=[],
                        message="Evidence retrieval failed due to an internal storage error.",
                    )

                skipped_stale = load_res.skipped_stale_vectors
                skipped_invalid = load_res.skipped_invalid_vectors

                if not load_res.candidates:
                    if load_res.total_rows_scanned > 0:
                        fallback_reason = "Stored embeddings were stale or invalid."
                    else:
                        fallback_reason = "No compatible stored embeddings available for eligible evidence."
                else:
                    scored: list[tuple[float, EvidenceRecord]] = []
                    for cand in load_res.candidates:
                        try:
                            sim = cosine_similarity(q_vec, cand.vector)
                        except ValueError:
                            skipped_invalid += 1
                            continue
                        scored.append((sim, cand.record))

                    if not scored:
                        fallback_reason = "Stored embeddings were stale or invalid."
                    else:
                        scored.sort(
                            key=lambda pair: (
                                -pair[0],
                                _TIER_ORDER.get(pair[1].evidence_tier, 99),
                                pair[1].evidence_id,
                            )
                        )
                        semantic_records = [rec for _, rec in scored[:pool_limit]]
                        semantic_ran = True

        if fallback_reason is not None and self._strict_hybrid:
            return RetrievalSearchResponse(
                status=RetrievalStatus.RETRIEVAL_ERROR,
                query=validated.query,
                normalized_query=normalized,
                candidate_count=0,
                candidates=[],
                message=fallback_reason,
                diagnostics=RetrievalDiagnostics(
                    retrieval_mode=RetrievalMode.LEXICAL_FALLBACK,
                    fallback_reason=fallback_reason,
                    skipped_stale_vectors=skipped_stale,
                    skipped_invalid_vectors=skipped_invalid,
                ),
            )

        # --- Lexical Channel ---
        lex_limit = pool_limit if semantic_ran else validated.limit
        try:
            lexical_records = self.repo.search_approved(
                validated.query,
                evidence_tiers=requested_tiers,
                source_ids=validated.source_ids,
                edition_tags=validated.edition_tags,
                locator_prefix=validated.locator_prefix,
                languages=validated.languages,
                limit=lex_limit,
            )
        except (sqlite3.Error, Exception) as exc:
            logger.error("G2 lexical retrieval storage error: %s", type(exc).__name__)
            return RetrievalSearchResponse(
                status=RetrievalStatus.RETRIEVAL_ERROR,
                query=validated.query,
                normalized_query=normalized,
                candidate_count=0,
                candidates=[],
                message="Evidence retrieval failed due to an internal storage error.",
            )

        # --- Fusion & Diagnostics ---
        if semantic_ran:
            fused = reciprocal_rank_fusion(
                lexical_records,
                semantic_records,
                k=self._rrf_k,
                w_lex=self._lexical_weight,
                w_sem=self._semantic_weight,
                limit=validated.limit,
            )
            candidates = [
                _to_candidate(
                    item.record,
                    lexical_rank=item.lexical_rank,
                    semantic_rank=item.semantic_rank,
                    rrf_score=item.rrf_score,
                )
                for item in fused
            ]
            if lexical_records and semantic_records:
                mode = RetrievalMode.HYBRID
            elif semantic_records:
                mode = RetrievalMode.SEMANTIC_ONLY
            elif lexical_records:
                mode = RetrievalMode.LEXICAL_ONLY
            else:
                mode = RetrievalMode.HYBRID
        else:
            candidates = [
                _to_candidate(rec, lexical_rank=idx)
                for idx, rec in enumerate(lexical_records[: validated.limit], start=1)
            ]
            mode = RetrievalMode.LEXICAL_FALLBACK

        diagnostics = RetrievalDiagnostics(
            retrieval_mode=mode,
            lexical_candidate_count=len(lexical_records),
            semantic_candidate_count=len(semantic_records),
            fused_candidate_count=len(candidates),
            fallback_reason=fallback_reason,
            skipped_stale_vectors=skipped_stale,
            skipped_invalid_vectors=skipped_invalid,
        )

        if not candidates:
            return RetrievalSearchResponse(
                status=RetrievalStatus.INSUFFICIENT_EVIDENCE,
                query=validated.query,
                normalized_query=normalized,
                candidate_count=0,
                candidates=[],
                message="No approved T1-T4 evidence candidates matched the query.",
                diagnostics=diagnostics,
            )

        return RetrievalSearchResponse(
            status=RetrievalStatus.RETRIEVED,
            query=validated.query,
            normalized_query=normalized,
            candidate_count=len(candidates),
            candidates=candidates,
            message=f"Retrieved {len(candidates)} approved evidence candidate(s).",
            diagnostics=diagnostics,
        )
