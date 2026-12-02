# AyurPramana — Phase 3 Scholarly Validation & Corpus Governance

## 1. Two-Person Scholarly Governance Architecture

AyurPramana enforces fail-closed scholarly governance in SQLite (`SCHEMA_VERSION = 4`) before any classical passage or corpus version can be served by the RAG pipeline (G2–G6):

1. **Draft Creation & Validation:** Collation drafts are validated offline via `backend/scripts/validate_corpus_drafts.py`, which reuses `validate_evidence_segment` and `build_evidence_id` in read-only mode without granting scholarly approval (`scholarly_approval_granted: false`).
2. **Two-Person Evidence Approval:** Evidence records cannot be approved by their own author/submitter, and corpus versions require non-empty, approved evidence records before activation.
3. **Fail-Closed Pipeline Behavior:** When no active corpus version exists (as in the current empty `backend/data/ayurpramana.db`), G2 returns empty retrieval and the QA endpoint fails closed (`503` or `INSUFFICIENT_EVIDENCE` depending on configuration), never fabricating citations or Sanskrit text.

---

## 2. Current Collation Worksheet Status

Target file inspected: `backend/corpus/collation/vidyarthi_initial_collation_worksheet.json`

Running `validate_corpus_drafts.py` in read-only mode produced:

- `read_only`: `true`
- `scholarly_approval_granted`: `false`
- `worksheet_status`: `"NOT_REVIEWED"`
- `total_records`: `236`
- `valid_format_count`: `0`
- `missing_sanskrit_count`: `236`
- `error_count`: `236`
- `warning_count`: `257`

### Identified Worksheet Issues Requiring Human Collation
1. **Empty Sanskrit Transcriptions (`236/236`):** All 236 entries have empty `sanskrit_transcription`, awaiting human transcription from verified editions.
2. **Invalid `source_locator` Format (`236/236`):** All 236 entries currently use human-readable strings such as `'verse 1'` through `'verse 140'`, which fail the `^[A-Za-z0-9._-]+$` constraint required by `validate_evidence_segment`.

---

## 3. Mādhavanidānam Validation Cases (`MN-VR-01` – `MN-VR-11`)

Source draft inspected: `backend/corpus/collation/madhava_nidana_scholar_decisions.draft.json`

All 11 cases (`MN-VR-01` through `MN-VR-11`) remain in `PENDING_SCHOLAR_REVIEW` status. None have been approved, adjudicated, or ingested into `scholar_review_cases` / `scholar_review_events`.

To support structured scholarly sign-off without mutating existing draft files, `backend/corpus/templates/madhava_nidana_scholar_review.template.json` provides `primary_reviewer`, `independent_reviewer`, and `adjudication` slots for all 11 cases while preserving `PENDING_SCHOLAR_REVIEW`.

`backend/corpus/templates/starter_corpus_verification.template.json` provides the sign-off checklist (`NOT_REVIEWED`) for starter corpus verification prior to ingestion.
