# AyurPramana — Phase 3 Master Progress Log

- **Project:** AyurPramana (Team TECHHBUDDIES)
- **Scope:** Phase 3 — Scholarly Validation, Corpus Governance, Clinical Safety Governance, and Complete Testing
- **Repository Branch:** `main`
- **Database Schema Version:** `4` (`backend/data/ayurpramana.db`)

---

## 1. Phase 3 Objectives & Strict Guardrails

Phase 3 establishes the local governance, validation, templating, and verification infrastructure required before any classical Ayurveda corpus ingestion, scholarly adjudication, or clinical safety rule activation can take place:

- **No fabricated scholarly approvals:** All 11 Mādhavanidānam cases (`MN-VR-01` through `MN-VR-11`) remain `PENDING_SCHOLAR_REVIEW`.
- **No fabricated licensing approvals:** All 3 candidate classical source editions (`CHARAKA_SAMHITA` / `NSP_1941_YT`, `ASHTANGA_HRIDAYA` / `KUNTE_1880`, `MADHAVA_NIDANA` / `NSP_1932_YT`) remain `PENDING_REVIEW`.
- **No fabricated clinical safety rules:** Zero medical/clinical rules authored or activated in `backend/data/ayurpramana.db`.
- **No fabricated Sanskrit:** Zero placeholder or machine-generated Sanskrit inserted into collation drafts or the database.
- **Git & Database Preservation:** Existing 93 staged paths (`staged_sha256`: `b0f26debed4da3859d579e61f42720872388ee72cee012bebf526c13260d34c5`) and `backend/data/ayurpramana.db` (`SCHEMA_VERSION = 4`, `0` rows across governance/corpus tables) remain untouched.

---

## 2. Deliverables Created (11 New Files)

| # | File | Purpose | Status |
|---|---|---|---|
| 1 | `backend/scripts/validate_corpus_drafts.py` | Read-only collation worksheet validator reusing `validate_evidence_segment` and `build_evidence_id` | Implemented & verified |
| 2 | `backend/tests/test_phase3_governance_suite.py` | Negative & fail-closed Phase 3 governance test suite (4 tests) | Implemented & passing (4/4) |
| 3 | `backend/corpus/templates/source_edition_licensing_review.template.json` | Licensing verification template for the 3 candidate editions (`PENDING_REVIEW`) | Created |
| 4 | `backend/corpus/templates/safety_rule_authoring.template.json` | Blank authoring schema for G0/G5 clinical safety rules (`DRAFT`) | Created |
| 5 | `backend/corpus/templates/madhava_nidana_scholar_review.template.json` | Two-person review & adjudication template for `MN-VR-01`..`MN-VR-11` (`PENDING_SCHOLAR_REVIEW`) | Created |
| 6 | `backend/corpus/templates/starter_corpus_verification.template.json` | Starter corpus transcription & two-person verification checklist (`NOT_REVIEWED`) | Created |
| 7 | `docs/PHASE_3_MASTER_PROGRESS_LOG.md` | Master Phase 3 progress log (this file) | Created |
| 8 | `docs/PHASE_3_SCHOLARLY_VALIDATION.md` | Scholarly validation workflow, two-person governance, and Mādhavanidānam status | Created |
| 9 | `docs/PHASE_3_LICENSING_REGISTER.md` | Candidate edition licensing register and verification requirements | Created |
| 10 | `docs/PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md` | G0/G5 safety governance, schema capabilities, and identified category gaps | Created |
| 11 | `docs/PHASE_3_TEST_REPORT.md` | Complete Phase 3 verification results (validator, pytest, frontend, DB, Git) | Created |

---

## 3. Verification Summary

- **Collation Worksheet Validator (`validate_corpus_drafts.py`):** Ran read-only against `backend/corpus/collation/vidyarthi_initial_collation_worksheet.json` (`total_records: 236`, `worksheet_status: "NOT_REVIEWED"`, `scholarly_approval_granted: false`, `missing_sanskrit_count: 236`, `error_count: 236`, `warning_count: 257`, `valid_format_count: 0`).
- **Phase 3 Governance Suite (`test_phase3_governance_suite.py`):** `4 passed, 1 warning in 4.57s`.
- **Full Backend Test Suite (`pytest backend/tests`):** `123 passed, 1 skipped, 1 warning in 14.44s` (the 1 skipped test is `backend/tests/test_corpus_ingestion.py:247` due to Windows symlink privilege).
- **Frontend Verification:** `npx tsc --noEmit` (`0` errors), `npm test` (`6` passed, `0` failed), `npm run build` (`✓ 31 modules transformed`, `✓ built in 1.13s`).
- **SQLite Database (`backend/data/ayurpramana.db`):** `PRAGMA integrity_check` = `ok`, `PRAGMA foreign_key_check` = `[]`, `schema_meta` `schema_version` = `'4'`, `0` rows in `sources`, `source_editions`, `corpus_versions`, `evidence_records`, `scholar_review_cases`, `scholar_review_events`, and `safety_rules`.

---

## 4. Remaining External / Human Blockers (Out of Scope for Local Automation)

1. Legal/licensing sign-off on the 3 candidate classical source editions.
2. Human transcription of authentic Devanāgarī Sanskrit & IAST transliteration into collation worksheets (fixing `verse N` locators to match `^[A-Za-z0-9._-]+$`).
3. Two-person scholarly review and adjudication of `MN-VR-01` through `MN-VR-11`.
4. Clinician-authored G0/G5 safety rules backed by approved T1–T4 evidence IDs.
