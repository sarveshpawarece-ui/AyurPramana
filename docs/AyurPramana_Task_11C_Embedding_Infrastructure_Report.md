# AyurPramana — Task 11C: Embedding Infrastructure Report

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

- [config.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/core/config.py)
- [schema.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/db/schema.py)
- [database.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/db/database.py)
- [model_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/model_adapter.py)
- [ayurparam_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/ayurparam_adapter.py)
- [model_factory.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/model_factory.py)
- [requirements.txt](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/requirements.txt)
- [test_safety_rules_db.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/tests/test_safety_rules_db.py)

---

## 3. Files Created and Modified

### Created
- [embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/embedding_adapter.py): Provider-independent `EmbeddingAdapter` protocol, error hierarchy, `validate_embedding_vector()`, and deterministic `MockEmbeddingAdapter`.
- [http_embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/http_embedding_adapter.py): OpenAI-compatible `HttpEmbeddingAdapter` using existing `httpx`.
- [embedding_repo.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/repositories/embedding_repo.py): `EmbeddingRepository`, `StoredEmbedding`, IEEE-754 `float32` packing/unpacking, and SHA-256 checksum validation.
- [test_embedding_infrastructure.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/tests/test_embedding_infrastructure.py): Synthetic unit tests for adapters, storage, migration, and config defaults.
- [AyurPramana_Task_11C_Embedding_Infrastructure_Report.md](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/docs/AyurPramana_Task_11C_Embedding_Infrastructure_Report.md): This completion report.

### Modified
- [schema.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/db/schema.py): Bumped `SCHEMA_VERSION` from `2` to `3`, added `_V3_DDL_STATEMENTS` (`evidence_embeddings` + `idx_evidence_embeddings_corpus_model`), `_migrate_v2_to_v3`, and fresh-init v3 creation.
- [config.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/core/config.py): Added disabled-by-default `EMBEDDING_*` settings without modifying `MODEL_*` settings.
- [test_safety_rules_db.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/tests/test_safety_rules_db.py): Updated hardcoded `== 2` schema version assertions in `test_fresh_v2_database_and_future_version_guard`, `test_v1_to_v2_migration_preserves_evidence_and_fts5_triggers`, and `test_init_db_transaction_ownership_and_savepoint_isolation` to reference `SCHEMA_VERSION`.

---

## 4. Adapter Architecture

`EmbeddingAdapter` ([embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/embedding_adapter.py)) defines a provider-independent `Protocol` exposing:
- `model_id` (`str` property)
- `dimension` (`int` property)
- `embed_query(text: str) -> list[float]`
- `embed_passages(texts: list[str]) -> list[list[float]]`

Both `MockEmbeddingAdapter` and `HttpEmbeddingAdapter` implement this protocol cleanly without coupling G2 or storage to any single provider.

---

## 5. Mock Adapter Limitations

`MockEmbeddingAdapter` uses `hashlib.sha256` in counter mode (never Python's built-in `hash()`) to produce deterministic, unit-normalized vectors of configured `dimension` and rejects empty/whitespace-only inputs. It is **strictly a technical offline test fixture** — it does not capture Sanskrit, IAST, or Ayurvedic semantics and must never be presented as a semantic Ayurveda model.

---

## 6. HTTP Adapter Design and Security

`HttpEmbeddingAdapter` ([http_embedding_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/http_embedding_adapter.py)) reuses `httpx` and follows [ayurparam_adapter.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/services/ayurparam_adapter.py) security conventions:
- Enforces `https://` for all non-localhost endpoints (`localhost`, `127.0.0.1`, `::1` allowed over `http://` for local dev).
- Accepts API keys via Pydantic `SecretStr` and never logs or interpolates credentials into exception messages.
- Maps timeouts, transport errors, HTTP 401/403, 429, 5xx, malformed JSON, count mismatches, duplicate/invalid indices, wrong dimensions, and `NaN`/`Inf` values to explicit `EmbeddingAdapterError` subclasses.

---

## 7. Schema v3 Design

Added `evidence_embeddings` in [schema.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/db/schema.py):
- Columns: `evidence_id`, `corpus_version`, `embedding_model_id`, `dimension CHECK (dimension > 0)`, `vector_blob`, `text_checksum CHECK (length(text_checksum) = 64)`, `created_at`.
- **Primary Key Choice:** `PRIMARY KEY (evidence_id, embedding_model_id)` prevents ambiguous duplicate vectors for the same evidence + model pair while allowing side-by-side storage during embedding model upgrades. `corpus_version` is stored explicitly with `REFERENCES corpus_versions(version_id) ON DELETE RESTRICT` for provenance.
- **Cascade:** `evidence_id REFERENCES evidence_records(evidence_id) ON DELETE CASCADE` ensures deleting an evidence record removes its embeddings when `PRAGMA foreign_keys = ON`.
- **Index:** `idx_evidence_embeddings_corpus_model ON evidence_embeddings (corpus_version, embedding_model_id)`.

---

## 8. Migration Test Results

`test_v2_to_v3_migration_preserves_records_and_is_idempotent` verified on a temporary SQLite database:
- Migrates schema v2 -> v3 cleanly via `init_db()`.
- Preserves existing `evidence_records`, approval status, and `corpus_versions.is_active` state.
- Re-running `init_db()` is idempotent and does not duplicate schema objects.
- `PRAGMA foreign_keys` remains enabled (`1`), and `ON DELETE CASCADE` deletes child embeddings when parent evidence is deleted.

---

## 9. Vector Serialization and Validation

`EmbeddingRepository` ([embedding_repo.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/repositories/embedding_repo.py)):
- Packs/unpacks IEEE-754 little-endian `float32` via `struct.pack(f"<{dim}f", ...)` / `struct.unpack(...)`.
- Rejects dimension mismatches, non-numeric/bool items, `NaN`, `Inf` (including float64->float32 overflow), corrupted `vector_blob` byte lengths (`!= dim * 4`), invalid SHA-256 `text_checksum`, mismatched `corpus_version`, and stale checksums.
- Rejects duplicate `(evidence_id, embedding_model_id)` insertions with `DuplicateEmbeddingError` unless `upsert=True` is explicitly passed.

---

## 10. Configuration Changes

Added safe, disabled-by-default fields in [config.py](file:///c:/Users/rutuj/OneDrive/Desktop/New%20folder/AyurPramana/backend/app/core/config.py):
- `EMBEDDING_PROVIDER = "disabled"`
- `EMBEDDING_MODEL_ID = "mock-embedding-dev"`
- `EMBEDDING_DIMENSION = 16`
- `EMBEDDING_ENDPOINT_URL = None`
- `EMBEDDING_API_KEY = None` (`SecretStr | None`)
- `EMBEDDING_TIMEOUT_SECONDS = 20.0`

Existing `MODEL_*` settings and AyurParam provider behavior were not modified.

---

## 11. Exact Test Results

1. **Targeted Embedding, G2, and Normalization Suites:**
   ```powershell
   .venv/Scripts/python.exe -m pytest backend/tests/test_embedding_infrastructure.py backend/tests/test_g2_retrieval.py backend/tests/test_normalization.py -p no:cacheprovider -v
   ```
   **Result:** **20 passed**, 1 Starlette `httpx2` deprecation warning (in 13.04s).
2. **Full Backend Test Suite:**
   ```powershell
   .venv/Scripts/python.exe -m pytest backend/tests -p no:cacheprovider -q
   ```
   **Result:** **107 passed, 1 skipped**, 1 warning (in 23.97s).
3. **`git diff --check`:** Zero whitespace/diff errors in created or modified files (only pre-existing trailing whitespace in `README.md` lines 3 and 15).

---

## 12. Confirmation That Development Database Was Unchanged

`backend/data/ayurpramana.db` was not migrated or modified:
- `schema_meta`: `[('schema_version', '2')]`
- `sha256`: `634d3c071e62378197cb42c0713e5daeb9a1f6eab55d47d6fa84d60db1f3b6ed` (byte-for-byte identical).

---

## 13. Confirmation That No Authentic Evidence Was Embedded or Approved

Confirmed: no authentic Ayurveda corpus material was imported, embedded, approved, or activated. All tests used synthetic fixtures and mocked `httpx.MockTransport` handlers.

---

## 14. Final Git Status

```text
 M README.md
?? .gitignore
?? backend/
?? docs/
?? frontend/
```

---

## 15. Known Limitations and Unresolved Decisions

- No semantic retrieval, similarity scoring, or Reciprocal Rank Fusion (RRF) is implemented yet (explicitly deferred).
- Production embedding model selection (local CPU ONNX vs. external/local HTTP `/embeddings` endpoint) remains to be finalized before indexing real approved passages.

---

## 16. Recommended Next Task

Proceed to **Task 11D**: Implement governed semantic retrieval and deterministic Reciprocal Rank Fusion (RRF) in G2 using `EmbeddingAdapter` and `EmbeddingRepository`, with strict active-corpus, `APPROVED`, and `T1`–`T4` pre-filtering and lexical-only fallback on embedding provider unavailability.
