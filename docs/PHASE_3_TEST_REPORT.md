# AyurPramana — Phase 3 Test & Verification Report

## 1. Collation Worksheet Validator (Read-Only)

Command:
```powershell
$env:PYTHONDONTWRITEBYTECODE="1"; .\.venv\Scripts\python.exe backend\scripts\validate_corpus_drafts.py --worksheet backend\corpus\collation\vidyarthi_initial_collation_worksheet.json
```

Observed output summary:
- Exit code: `0`
- `read_only`: `true`
- `scholarly_approval_granted`: `false`
- `worksheet_status`: `"NOT_REVIEWED"`
- `total_records`: `236`
- `valid_format_count`: `0`
- `missing_sanskrit_count`: `236`
- `error_count`: `236` (all `INVALID_LOCATOR`, e.g. `'verse 1'` failing `^[A-Za-z0-9._-]+$`)
- `warning_count`: `257` (includes `MISSING_SANSKRIT_TRANSCRIPTION` for empty `sanskrit_transcription` fields)

---

## 2. Phase 3 Governance Test Suite

Command:
```powershell
$env:PYTHONDONTWRITEBYTECODE="1"; .\.venv\Scripts\python.exe -m pytest backend\tests\test_phase3_governance_suite.py -p no:cacheprovider -v
```

Observed result: **`4 passed, 1 warning in 4.57s`**
1. `test_validator_catches_missing_sanskrit_duplicates_bad_locators_and_broken_parents` — `PASSED`
2. `test_negative_governance_two_person_and_corpus_activation` — `PASSED`
3. `test_negative_safety_rules_and_fail_closed_g0_g5_g6` — `PASSED`
4. `test_api_503_and_insufficient_evidence_end_to_end` — `PASSED`

Warning: `StarletteDeprecationWarning` (`httpx` / `httpx2` with `starlette.testclient`).

---

## 3. Full Backend Test Suite

Command:
```powershell
$env:PYTHONDONTWRITEBYTECODE="1"; .\.venv\Scripts\python.exe -m pytest backend\tests -p no:cacheprovider -rs -q
```

Observed result: **`123 passed, 1 skipped, 1 warning in 14.44s`**
- Skipped: `backend\tests\test_corpus_ingestion.py:247` (`OS environment does not permit creating symbolic links without elevation.`)
- Warning: `StarletteDeprecationWarning` (`httpx` / `httpx2` with `starlette.testclient`).

---

## 4. Frontend Type-Check, Tests, and Production Build

Commands (inside `frontend/`):
- `npx tsc --noEmit` — `0` errors
- `npm test` — **`6` passed, `0` failed** (`56.9442ms`)
- `npm run build` (`tsc -b && vite build`) — **succeeded** (`✓ 31 modules transformed`, `✓ built in 1.13s`, producing `dist/index.html`, `dist/assets/index-BRMyZSbx.css`, `dist/assets/index-yZwrBNUy.js`)

---

## 5. SQLite Database Integrity Check (Read-Only)

Target: `backend/data/ayurpramana.db`
- `PRAGMA integrity_check`: `ok`
- `PRAGMA foreign_key_check`: `[]`
- `schema_meta`: `('schema_version', '4')`
- Row counts: `sources: 0`, `source_editions: 0`, `corpus_versions: 0`, `evidence_records: 0`, `scholar_review_cases: 0`, `scholar_review_events: 0`, `safety_rules: 0`.
