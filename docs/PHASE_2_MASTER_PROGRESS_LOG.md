# AyurPramana — Phase 2 Master Progress Log

## Project Status

- **Project:** AyurPramana (*Team TECHHBUDDIES*)
- **Competition:** AyushTech Innovate — National Open Ayurveda AI Challenge (Techfest, IIT Bombay)
- **Current Phase:** Phase 2 (Working deadline: 3 December 2026; Official PS PDF: 1 December 2026 — confirm cutoff via `satwik@techfest.org`)
- **Current Task:** Master Phase 2 Safe Local Implementation
- **Overall Completion Status:** `IN_PROGRESS` (Engineering & tooling complete; blocked on external scholar/clinical/GPU inputs)
- **Last Verified Date:** 2026-12-02

### Official Deliverable Status (PS-01 to PS-04)

| ID | Deliverable | Status | Notes |
|---|---|---|---|
| **PS-01** | Open-source repository (MIT/Apache 2.0 + install/deploy docs) | `PARTIALLY_COMPLETE` | MIT `LICENSE`, `THIRD_PARTY_NOTICES.md`, `.gitignore`, `README.md`, 93 files staged; `backend/Dockerfile` + `docs/DEPLOYMENT_GUIDE.md` added; awaiting user commit & push |
| **PS-02** | Functional application integrating AyurParam + live hosted URL | `BLOCKED` | Vidyarthi UI & G0–G6 API implemented; blocked on live `bharatgenai/AyurParam` GPU endpoint, approved starter corpus (`0` rows), active G0/G5 rules (`0` rows), and cloud deploy |
| **PS-03** | Grounding & safety architecture documentation | `COMPLETE` *(Docs)* / `PARTIALLY_COMPLETE` *(Rules)* | Architecture documented in `docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md`; `0` active clinical rules in DB |
| **PS-04** | Technical & clinical impact report + evaluation metrics | `PARTIALLY_COMPLETE` | Reproducible `evaluate_phase2.py` harness + report structure ready; real-corpus & live-model metrics `NOT_MEASURED` |

### Blocking Dependencies

1. **External Scholarly & Licensing Approval:** BAMS/MD Ayurveda sign-off + `PUBLIC_DOMAIN`/`VERIFIED_OPEN` verification for starter corpus (11 Mādhavanidānam cases remain `PENDING_SCHOLAR_REVIEW`).
2. **Expert-Authored Clinical Safety Rules:** Approved 8-category G0 + G5 rules (`0` active rules → `/api/v1/vidyarthi/qa` returns `503 NOT_CONFIGURED`).
3. **Hosted `bharatgenai/AyurParam` GPU Endpoint:** OpenAI-compatible GPU host + inspection of uncached `modeling_parambharatgen.py` / `config_parambharatgen.py` + HF gated/hosting terms confirmation.
4. **Cloud Hosting & Git Push:** User/Team Leader `git commit` + `git push` to `origin/main` and deployment to Vercel/Netlify + Render/Railway/Fly.io.

---

## Task-by-Task Records

### `P2-0` — Master Requirement Traceability & Gap Audit
- **Official Ref:** PS-01..PS-04
- **Objective:** Verify workspace, 93 staged files, DB counts, tests, and official PS compliance.
- **Test Results:** Backend `118 passed, 1 skipped, 1 warning`; Frontend `6 passed, 0 failed`; `tsc --noEmit` `0` errors.
- **Final Decision:** `VERIFIED` (Read-only audit complete; external blockers identified).

### `P2-1` — Public Repository & MIT License Readiness
- **Official Ref:** PS-01
- **Objective:** Prepare `LICENSE` (MIT, `Team TECHHBUDDIES`), `THIRD_PARTY_NOTICES.md`, `.gitignore` (`*.bak*`), `README.md`, and stage 93 allowlisted files.
- **Licensing Status:** Project code MIT (`VERIFIED`); `bharatgenai/AyurParam` snapshot `b98a2c78` Apache-2.0 (`PARTIALLY_VERIFIED`; uncached files/hosted terms `UNRESOLVED`).
- **Final Decision:** `CONDITIONALLY_ACCEPTED` (93 files staged; awaiting user `git commit` & `git push`).

### `P2-2` — Authentic Starter Corpus & Scholarly Approval
- **Official Ref:** PS-02, PS-03
- **Status:** `BLOCKED`
- **Blocker:** Awaiting human scholar approval and edition/translation licensing clearance (`0` approved rows in `ayurpramana.db`).

### `P2-3` — Live AyurParam-2.9B Integration
- **Official Ref:** PS-02
- **Status:** `BLOCKED`
- **Blocker:** Local 16 GB CPU-only Windows 11 cannot run `float32` 2.9B inference; no hosted GPU endpoint configured (`MODEL_PROVIDER=mock`); `modeling_parambharatgen.py` not cached locally.

### `P2-4` — Clinical Safety Governance
- **Official Ref:** PS-03
- **Status:** `BLOCKED`
- **Blocker:** G0/G5 deterministic engines verified on synthetic fixtures, but `0` expert-approved clinical rules exist in `ayurpramana.db`.

### `P2-5` — Deployment Configuration & Hosting Docs (`P2-6` Prep)
- **Official Ref:** PS-01, PS-02
- **Objective:** Create `backend/Dockerfile`, `backend/.dockerignore`, and `docs/DEPLOYMENT_GUIDE.md` without altering staged files.
- **Status:** `VERIFIED` (Frontend production build `npm run build` succeeded in 1.68s; `93` staged files preserved).

### `P2-6` — Reproducible Phase 2 Evaluation Harness & Report (`P2-7` Prep)
- **Official Ref:** PS-04
- **Objective:** Create `backend/scripts/evaluate_phase2.py`, `backend/tests/test_evaluate_phase2.py`, and `docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md` without fabricating metrics.
- **Test Results:** Backend `119 passed, 1 skipped, 1 warning` (including `test_evaluate_phase2_synthetic_metrics_and_read_only`); Frontend `6 passed, 0 failed`; `tsc --noEmit` `0` errors.
- **Status:** `VERIFIED` (Synthetic harness verified; authentic corpus & live AyurParam metrics remain `NOT_MEASURED` / `BLOCKED` on external inputs).
