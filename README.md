# AyurPramana

> **Every claim carries its Pramana.**
>
> *Team TECHHBUDDIES (`TM-E6F401DBFE1`) — AyushTech Innovate: National Open Ayurveda AI Challenge (Techfest 2026–27, IIT Bombay, in collaboration with Ministry of Ayush & AIIA)*

## 1. Problem Statement & Project Purpose

General-purpose LLMs and naive RAG chatbots frequently fabricate classical Sanskrit verses, conflate *Mūla* (*Saṃhitā* root text) with *Ṭīkā* (commentary), omit edition provenance, and miss Ayurvedic contraindications (*Garbhiṇī*, *Bāla*, *Vṛddha*, *Viruddha Āhāra*, *Ṛtu*, and emergency red flags).

**AyurPramana** wraps **AyurParam-2.9B** (`bharatgenai/AyurParam`) inside a deterministic, fail-closed, source-grounded verification architecture so that every claim shown to a user carries verifiable classical provenance or triggers explicit abstention/refusal when verified evidence or safety rules are absent.

### Application Modules
1. **Vidyarthi Mode** *(MVP Priority — API & UI Implemented)* — Classical text retrieval, source-grounded Q&A, deterministic claim/citation verification, and fail-closed abstention.
2. **Vaidya Copilot** *(Planned Placeholder)* — Structured practitioner clinical intake, *Samprāpti* hypotheses, and dual-coded summaries (not yet implemented).
3. **Lokasvasthya Mode** *(Planned Placeholder)* — Non-clinical *Dinacharya*, *Ritucharya*, and public wellness education (not yet implemented).

---

## 2. Current Implementation Scope & Architecture

### Technology Stack
- **Frontend:** React 19, TypeScript (`~5.7.2`), Vite (`^6.2.0`) (`frontend/`)
- **Backend:** Python 3.12, FastAPI (`0.165.0`), Pydantic v2 (`2.14.4`), `pydantic-settings` (`2.16.3`), Uvicorn (`0.55.0`), `httpx` (`0.29.0`) (`backend/`)
- **Database:** SQLite (`PRAGMA foreign_keys = ON`, WAL mode) + FTS5 (`SCHEMA_VERSION = 4`)

### G0–G6 Fail-Closed Pipeline
1. **G0 Input Triage (`backend/app/services/triage.py`):** Evaluates 8 mandatory red-flag categories; returns `SCREENING_NOT_CONFIGURED` if any category lacks an active rule.
2. **G1 Scope & Persona Lock (`backend/app/services/scope_policy.py`):** Enforces `PersonaMode.VIDYARTHI` server-side (`extra="forbid"`); rejects out-of-scope clinical diagnosis/prescribing.
3. **G2 Governed Hybrid Retrieval (`backend/app/services/retrieval.py`):** SQLite FTS5 (`unicode61 remove_diacritics 2`) + Devanagari/IAST/folded-Latin normalization + `EmbeddingAdapter` (`evidence_embeddings` IEEE-754 `float32` cosine similarity + SHA-256 checksum) + Reciprocal Rank Fusion (`k = 60`). Enforces `APPROVED`, `T1`–`T4`, active `corpus_versions`, and `PUBLIC_DOMAIN` / `VERIFIED_OPEN` licensing directly in SQL.
4. **G3 Closed-Set Generation (`backend/app/services/generation.py`):** Provider-independent `ModelAdapter` (`MockModelAdapter` default; `AyurParamHttpAdapter` OpenAI-compatible HTTPS client with `SecretStr` auth and 2,048-token budget) restricted to retrieved `evidence_id`s.
5. **G4 Deterministic Claim & Citation Verification (`backend/app/services/verification.py`):** Exact-match quotation check, numeric guard, and citation hydration from `EvidenceRepository`.
6. **G5 Clinical Safety Rules (`backend/app/services/safety_rules.py`):** Kleene three-valued logic (`REFER > BLOCK > WARN`) over approved, active rules backed by `T1`–`T4` evidence.
7. **G6 Output Composition (`backend/app/services/composition.py`):** Suppresses `answer_text` (`None`) on any abstention, block, referral, or pipeline error.

*(Unimplemented components: **G7** audit persistence, user auth/RBAC, **Vaidya Copilot**, **Lokasvasthya Mode**, and NetworkX **Samprāpti** graph reasoning.)*

---

## 3. Project Directory Structure

```text
AyurPramana/
├── backend/
│   ├── app/
│   │   ├── api/v1/          # health.py, vidyarthi.py, router.py
│   │   ├── core/            # config.py (Pydantic Settings)
│   │   ├── db/              # database.py, schema.py (SCHEMA_VERSION = 4)
│   │   ├── repositories/    # evidence_repo.py, embedding_repo.py, safety_rule_repo.py, scholar_review_repo.py
│   │   ├── schemas/         # Pydantic v2 contracts (extra="forbid")
│   │   └── services/        # G0-G6 pipeline, adapters, normalization, corpus ingestion
│   ├── corpus/              # Draft collation worksheets, templates, registry (PENDING_REVIEW)
│   ├── scripts/             # ingest_corpus.py, evaluate_phase2.py, validate_corpus_drafts.py
│   ├── tests/               # pytest suite (isolated in-memory / temp SQLite)
│   ├── Dockerfile           # Non-root Python 3.12 container definition
│   ├── .dockerignore
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/                 # App.tsx, VidyarthiQaPanel.tsx, api.ts, types/api.ts
│   ├── tests/               # vidyarthi_qa.test.ts
│   ├── .env.example
│   └── package.json
├── docs/                    # Technical-clinical report, demo runbook, deployment & Phase 3/4B docs
├── LICENSE                  # MIT License (Copyright (c) 2026 Team TECHHBUDDIES)
└── THIRD_PARTY_NOTICES.md   # Dependency, AyurParam, and classical source licensing boundaries
```

---

## 4. Installation, Startup & Endpoints

### Prerequisites
- **Python:** `3.12.x` (`.venv/` in repo root with `backend/requirements.txt`)
- **Node.js & npm:** Node.js `24.x`, npm `11.x` (`frontend/node_modules/` via `npm install`)

### Environment Setup
Copy example templates (`.env` files are gitignored; never commit real keys):
```powershell
Copy-Item backend\.env.example backend\.env
Copy-Item frontend\.env.example frontend\.env
```
Key backend settings (`backend/app/core/config.py`): `MODEL_PROVIDER` (`"mock"` default, or `"ayurparam_http"`), `MODEL_ID`, `MODEL_ENDPOINT_URL`, `MODEL_API_KEY` (`SecretStr`), `MODEL_MAX_CONTEXT_TOKENS` (`2048`), `MODEL_OUTPUT_TOKENS` (`512`), `EMBEDDING_PROVIDER` (`"disabled"` default), `DATABASE_PATH` (`backend/data/ayurpramana.db`), `CORS_ORIGINS`.

Frontend setting (`frontend/.env.example`): `VITE_API_BASE_URL=http://127.0.0.1:8000`.

### Local Startup (Windows PowerShell)
```powershell
# Terminal 1 — Backend (from repo root)
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000

# Terminal 2 — Frontend
cd frontend
npm install
npm run dev
```

### Health Check & Endpoints
- `GET http://127.0.0.1:8000/api/v1/health` → `200 OK` (`{"app_name":"AyurPramana","status":"ok","version":"0.1.0","environment":"development"}`)
- `POST /api/v1/vidyarthi/retrieval/search` → Read-only G2 search (`INSUFFICIENT_EVIDENCE` when corpus is empty)
- `POST /api/v1/vidyarthi/qa` → Full `G0`–`G6` pipeline (`503 NOT_CONFIGURED` when G0/G5 rules or approved evidence are absent)

---

## 5. Testing & Production Build Commands

```powershell
# Backend tests (uses isolated in-memory / temporary SQLite DBs)
$env:PYTHONDONTWRITEBYTECODE="1"
.\.venv\Scripts\python.exe -m pytest backend\tests -p no:cacheprovider -rs -q

# Frontend TypeScript check, unit tests, and production build
cd frontend
npx tsc --noEmit
npm test
npm run build
```

**Verified Baseline (2 December 2026):**
- Backend suite: **127 passed, 1 skipped** (`test_corpus_ingestion.py:247` Windows symlink permission), **1 warning** (`httpx2` Starlette deprecation).
- Frontend: **`0` TypeScript errors**, **6 passed, 0 failed**, Vite production build succeeded (`31` modules transformed → `frontend/dist/`).

*All automated tests use synthetic fixtures and mocked transports; passing tests verify software logic only, not clinical accuracy or live AyurParam inference.*

---

## 6. Actual Runtime Limitations (Honest Disclosure)

> **Engineering Prototype Notice:** AyurPramana is an engineering prototype, **not** a clinically validated medical device.

- **Zero Approved Evidence:** `backend/data/ayurpramana.db` (`SCHEMA_VERSION = 4`) contains **0** approved evidence records, **0** sources/editions, and **0** embeddings. Draft collation (`236` entries) and `11` Mādhavanidānam cases remain `PENDING_SCHOLAR_REVIEW` / `PENDING_REVIEW`.
- **Zero Active Clinical Safety Rules:** `safety_rules` has **0** rows; `POST /api/v1/vidyarthi/qa` intentionally fails closed with **HTTP `503 NOT_CONFIGURED`**.
- **No Live AyurParam Endpoint:** Default uses `MODEL_PROVIDER=mock`; no live `bharatgenai/AyurParam` GPU endpoint or hosted app URL is provisioned/verified yet.

---

## 7. Key Documentation Links

- **Technical & Clinical Report:** [`docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md`](docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md)
- **Judge & Local Demo Runbook:** [`docs/LOCAL_TECHNICAL_DEMO_RUNBOOK.md`](docs/LOCAL_TECHNICAL_DEMO_RUNBOOK.md)
- **Presentation Demo Script:** [`docs/PHASE_4B_DEMO_SCRIPT.md`](docs/PHASE_4B_DEMO_SCRIPT.md)
- **Deployment Guide:** [`docs/DEPLOYMENT_GUIDE.md`](docs/DEPLOYMENT_GUIDE.md)
- **Submission Package & Checklist:** [`docs/PHASE_4B_SUBMISSION_PACKAGE.md`](docs/PHASE_4B_SUBMISSION_PACKAGE.md), [`docs/PHASE_4B_FINAL_SUBMISSION_CHECKLIST.md`](docs/PHASE_4B_FINAL_SUBMISSION_CHECKLIST.md)
- **Phase 3 Governance & Validation Docs:** [`docs/PHASE_3_MASTER_PROGRESS_LOG.md`](docs/PHASE_3_MASTER_PROGRESS_LOG.md), [`docs/PHASE_3_SCHOLARLY_VALIDATION.md`](docs/PHASE_3_SCHOLARLY_VALIDATION.md), [`docs/PHASE_3_LICENSING_REGISTER.md`](docs/PHASE_3_LICENSING_REGISTER.md), [`docs/PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md`](docs/PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md)

---

## 8. License & Third-Party Notices

- Project-authored code and documentation are licensed under the **MIT License** ([`LICENSE`](LICENSE), `Copyright (c) 2026 Team TECHHBUDDIES`). *(Note: Phase 1 proposal initially mentioned Apache 2.0; MIT is used in the repository and is equally permitted under competition Rule 4.)*
- See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) for dependency disclosures, `bharatgenai/AyurParam` licensing notes, and classical source/dataset restrictions.
