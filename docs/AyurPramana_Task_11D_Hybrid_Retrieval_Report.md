# AyurPramana — Task 11D: Hybrid Retrieval Report

## 1. Initial Git Status

```text
 M README.md
?? .gitignore
?? backend/
?? docs/
?? frontend/
```

---

## 2. Files Inspected

- [embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/embedding_adapter.py)
- [http_embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/http_embedding_adapter.py)
- [embedding_repo.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/repositories/embedding_repo.py)
- [schema.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/db/schema.py)
- [evidence_repo.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/repositories/evidence_repo.py)
- [retrieval.py (service)](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/retrieval.py)
- [retrieval.py (schemas)](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/schemas/retrieval.py)
- [config.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/core/config.py)
- [vidyarthi.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/api/v1/vidyarthi.py)
- [pipeline.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/pipeline.py)
- [main.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/main.py)

---

## 3. Files Created and Modified

### Created
- [embedding_factory.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/embedding_factory.py): Factory `create_embedding_adapter(settings)` returning `None` (`disabled`), `MockEmbeddingAdapter`, or `HttpEmbeddingAdapter`.
- [test_hybrid_retrieval.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/tests/test_hybrid_retrieval.py): Synthetic tests for cosine similarity, RRF, governance, metadata filtering, stale checksum detection, fallback/strict-hybrid policies, and API lifespan benchmark.
- [AyurPramana_Task_11D_Hybrid_Retrieval_Report.md](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/docs/AyurPramana_Task_11D_Hybrid_Retrieval_Report.md): This completion report.

### Modified
- [embedding_repo.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/repositories/embedding_repo.py): Added `compute_evidence_text_checksum()` and SQL-governed `load_governed_embeddings()`.
- [retrieval.py (schemas)](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/schemas/retrieval.py): Added `RetrievalMode`, `RetrievalDiagnostics`, optional channel rank/RRF fields on `RetrievedEvidenceCandidate`, and optional `diagnostics` on `RetrievalSearchResponse`.
- [retrieval.py (service)](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/retrieval.py): Implemented `cosine_similarity()`, `reciprocal_rank_fusion()`, governed dual-channel retrieval, and fallback/strict-hybrid handling in `G2RetrievalService`.
- [config.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/core/config.py): Added `RETRIEVAL_STRICT_HYBRID`, `RETRIEVAL_RRF_K`, `RETRIEVAL_LEXICAL_WEIGHT`, `RETRIEVAL_SEMANTIC_WEIGHT`, `RETRIEVAL_POOL_MULTIPLIER`, `RETRIEVAL_MIN_POOL_SIZE`, and `RETRIEVAL_MAX_POOL_SIZE`.
- [main.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/main.py): Instantiated `application.state.embedding_adapter` during lifespan.
- [vidyarthi.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/api/v1/vidyarthi.py): Passed `EmbeddingRepository(conn)`, `app.state.embedding_adapter`, and retrieval settings into `G2RetrievalService` for both `/retrieval/search` and `/qa`.

---

## 4. Hybrid Retrieval Architecture

`G2RetrievalService.search()` executes two governed channels in parallel logic:
1. **Semantic Channel:** Embeds the query via `EmbeddingAdapter`, validates query vector dimension/finiteness/non-zero norm, loads pre-filtered `APPROVED` `T1`–`T4` vectors from active corpus versions via `EmbeddingRepository.load_governed_embeddings()`, scores with standard-library `cosine_similarity()`, and retains up to `pool_limit = min(max(limit * 3, 30), 150)`.
2. **Lexical Channel:** Runs `EvidenceRepository.search_approved()` (SQLite FTS5 + BM25) with identical governance and metadata filters up to `pool_limit`.
3. **Fusion:** Combines channel rankings via `reciprocal_rank_fusion()` and slices to `validated.limit`.

---

## 5. Lexical Retrieval Implementation

Preserved `EvidenceRepository.search_approved()` and [text_normalization.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/text_normalization.py) behavior unchanged (Devanagari, IAST, folded-Latin normalization, BM25 ordering, SQL `APPROVED` + `T1`–`T4` + `cv.is_active = 1`, and Task 11B metadata filters).

---

## 6. Semantic Retrieval Implementation

`EmbeddingRepository.load_governed_embeddings()` joins `evidence_embeddings`, `evidence_records`, `corpus_versions`, `source_editions`, and `sources` in SQL, enforcing `ee.embedding_model_id = ?`, `ee.corpus_version = er.corpus_version`, `er.verification_status = 'APPROVED'`, `er.evidence_tier IN (...)` (`T1`–`T4`), `cv.is_active = 1`, and all metadata filters *before* any vector unpacking or similarity computation.

---

## 7. Cosine Similarity and Vector Validation

`cosine_similarity(vec_a, vec_b)` uses Python standard-library `math.sqrt` and `math.isfinite` (no NumPy):
- Rejects empty or unequal-dimension vectors.
- Rejects `NaN` and `Inf`.
- Rejects zero-norm vectors (`ValueError`) without dividing by zero.
- Corrupted/wrong-dimension/stale stored vectors are skipped and counted in `skipped_stale_vectors` / `skipped_invalid_vectors`.

---

## 8. RRF Formula, Parameters, and Tie-Breaking

$$\text{RRF}(d) = \frac{w_{\text{lex}}}{k + r_{\text{lex}}(d)} + \frac{w_{\text{sem}}}{k + r_{\text{sem}}(d)}$$

- Defaults: `k = 60`, `w_lex = 1.0`, `w_sem = 1.0` with 1-based channel ranks.
- Deduplicates by `evidence_id`; candidates appearing in one channel receive that channel's contribution only.
- Deterministic tie-breaking sort key: `(-rrf_score, tier_order, evidence_id)` where `T1=1, T2=2, T3=3, T4=4`.

---

## 9. Active Corpus and Metadata Governance

Both lexical and semantic SQL queries enforce `er.verification_status = 'APPROVED'`, `er.evidence_tier IN ('T1','T2','T3','T4')`, `cv.is_active = 1`, and `source_ids`, `edition_tags`, `languages`, and escaped `locator_prefix` (`LIKE ? ESCAPE '\'`) before ranking. G4 verification and G5 safety evaluation remain independent of G2 scores.

---

## 10. Checksum and Stale-Vector Handling

`compute_evidence_text_checksum(original_text, approved_translation)` computes a canonical UTF-8 SHA-256 over `f"{original_text}\n---\n{approved_translation or ''}"`. Any edit to either `original_text` or `approved_translation` invalidates the stored vector checksum; `load_governed_embeddings()` skips stale rows and records `skipped_stale_vectors`.

---

## 11. Fallback Behaviour

- **Default (`RETRIEVAL_STRICT_HYBRID = False`):** If the embedding provider is `disabled`, times out, fails auth, returns invalid/zero-norm query embeddings, or has no compatible stored vectors, G2 executes governed lexical FTS5 retrieval and returns `retrieval_mode = "lexical_fallback"` with a non-sensitive `fallback_reason`.
- **Strict Hybrid (`RETRIEVAL_STRICT_HYBRID = True`):** Any semantic unavailability returns `RetrievalStatus.RETRIEVAL_ERROR` with a safe diagnostic message and never fabricates results.
- **Distinction:** Zero eligible semantic matches when compatible vectors *do* exist is distinguished from provider outages (`LEXICAL_ONLY` / `INSUFFICIENT_EVIDENCE` without a fallback reason vs. `LEXICAL_FALLBACK`).

---

## 12. API and Pipeline Compatibility

- `POST /api/v1/vidyarthi/retrieval/search` preserves full request/response backward compatibility (all new candidate/response diagnostic fields are optional).
- `G0G6PipelineService` continues to enforce G0 triage, G1 scope, G3 closed-set generation, G4 claim verification, G5 deterministic safety, and G6 abstention without modification.

---

## 13. Synthetic Test Design

`test_hybrid_retrieval.py` uses a `ControlledTestEmbeddingAdapter` (explicitly mapped 4-D test vectors, not claimed to model real Ayurveda semantics), `httpx.MockTransport` for HTTP timeouts/401s, and in-memory/temporary SQLite databases covering RRF math, deduplication, tie-breaking, governance exclusions, stale checksums, metadata filters, fallback/strict-hybrid modes, and a 50-record lifespan benchmark.

---

## 14. Exact Test Results

1. **Targeted Suites (`test_hybrid_retrieval.py`, `test_embedding_infrastructure.py`, `test_g2_retrieval.py`, `test_normalization.py`, `test_pipeline.py`):**
   ```powershell
   .venv/Scripts/python.exe -m pytest backend/tests/test_hybrid_retrieval.py backend/tests/test_embedding_infrastructure.py backend/tests/test_g2_retrieval.py backend/tests/test_normalization.py backend/tests/test_pipeline.py -p no:cacheprovider -v
   ```
   **Result:** **32 passed**, 1 Starlette `httpx2` deprecation warning (in 44.10s).
2. **Full Backend Test Suite:**
   ```powershell
   .venv/Scripts/python.exe -m pytest backend/tests -p no:cacheprovider -q
   ```
   **Result:** **112 passed, 1 skipped**, 1 warning (in 31.83s).
3. **`git diff --check`:** Zero issues in created/modified files (only pre-existing trailing whitespace in `README.md` lines 3 and 15).

---

## 15. Performance Measurements and Limitations

- In `test_api_lifespan_and_synthetic_latency_benchmark`, a 50-record synthetic SQLite corpus with 16-D float32 embeddings completed end-to-end `TestClient` `/api/v1/vidyarthi/retrieval/search` well below the 2000 ms assertion threshold (full 5-test file ran in ~1s total).
- Limitation: Pure-Python in-process scan is designed for Phase 2 corpus sizes (hundreds to a few thousand passages) on Windows 11 / 16 GB RAM CPU-only hardware; it is not benchmarked for 100k+ vector corpora.

---

## 16. Development Database Integrity Confirmation

`backend/data/ayurpramana.db` remained byte-for-byte unchanged:
- `schema_meta`: `[('schema_version', '2')]`
- `sha256`: `634d3c071e62378197cb42c0713e5daeb9a1f6eab55d47d6fa84d60db1f3b6ed`

---

## 17. Confirmation That No Authentic Corpus Was Imported or Embedded

Confirmed: no authentic Ayurveda corpus material was imported, embedded, approved, or activated.

---

## 18. Final Git Status

```text
 M README.md
?? .gitignore
?? backend/
?? docs/
?? frontend/
```

---

## 19. Known Limitations and Unresolved Decisions

- Minimum semantic similarity threshold tuning is deferred to Task 11F evaluation once a real multilingual embedding model is chosen.
- Offline embedding indexing CLI for approved corpus versions is deferred to Task 11E.

---

## 20. Recommended Next Task

Proceed to **Task 11E / 11F**: Implement an idempotent offline embedding indexer CLI restricted strictly to `APPROVED` `T1`–`T4` records in active corpus versions, and run retrieval quality evaluation to tune similarity/RRF parameters.
