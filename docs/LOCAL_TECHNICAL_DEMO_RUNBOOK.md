# AyurPramana — Local Technical Demo Runbook

> **Readiness Notice:** AyurPramana is ready for a **controlled technical architecture and fail-closed safety demonstration** only. It is **not** ready for live Ayurveda Q&A or clinical use because `backend/data/ayurpramana.db` contains **0** approved evidence records, **0** active safety rules, and `MODEL_PROVIDER` defaults to `mock` (no live `AyurParam` GPU endpoint configured).

---

## A. Prerequisites

- **OS:** Windows 11 (64-bit, Windows PowerShell)
- **Python:** `3.12.x` (`3.12.10` in `.venv/` with `backend/requirements.txt` installed)
- **Node.js & npm:** Node.js `24.x`, npm `11.x` (`frontend/node_modules/` installed via `npm install`)
- **Environment:** Defaults work out of the box without `.env` files (`MODEL_PROVIDER=mock`, `EMBEDDING_PROVIDER=disabled`, `DATABASE_PATH=backend/data/ayurpramana.db`). Do not place secrets in `.env.example` or commit `.env`.
- **Database:** `backend/data/ayurpramana.db` (`SCHEMA_VERSION = 4`, `0` evidence/rule rows).

---

## B. Startup

1. **Terminal 1 — Start Backend** (from repo root `AyurPramana/`):
```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```
2. **Terminal 2 — Start Frontend**:
```powershell
cd frontend
npm run dev
```
- **Backend Health URL:** `http://127.0.0.1:8000/api/v1/health` (Swagger UI: `http://127.0.0.1:8000/docs`)
- **Frontend URL:** `http://localhost:5173`

---

## C. Judge-Ready Demonstration Sequence (12 Steps)

| Step | User Action | Expected Output | What the Judge Should Understand | What Must NOT Be Claimed |
|---|---|---|---|---|
| 1 | Start backend in Terminal 1 | Uvicorn listening on `127.0.0.1:8000` | FastAPI backend starts cleanly with Schema V4 SQLite | Do not claim live AyurParam GPU is running |
| 2 | Start frontend in Terminal 2 | Vite dev server listening on `localhost:5173` | React + TypeScript SPA compiles and serves cleanly | Do not claim Vaidya/Lokasvasthya modes are built |
| 3 | Open `http://127.0.0.1:8000/api/v1/health` | HTTP `200` JSON (`"status": "ok"`, `"version": "0.1.0"`) | Service health and configuration are active | — |
| 4 | Open `http://localhost:5173` | Top banner shows **Connected**; Vidyarthi panel active | Frontend-to-backend CORS and API wiring work | — |
| 5 | Submit an empty/whitespace query in Vidyarthi panel | Client-side validation rejects submission | Input boundary is enforced before network calls | — |
| 6 | Submit a query exceeding `500` characters | Counter/validation blocks submission | Request size and schema constraints (`extra="forbid"`) protect the pipeline | — |
| 7 | `POST /api/v1/vidyarthi/retrieval/search` with `{"query": "Jvara"}` (via `/docs` or PowerShell) | HTTP `200` with `"status": "INSUFFICIENT_EVIDENCE"`, `candidates: []` | G2 SQL retrieval enforces `APPROVED`, `T1–T4`, active corpus, and `PUBLIC_DOMAIN`/`VERIFIED_OPEN` | Do not claim classical texts are ingested yet |
| 8 | Inspect `INSUFFICIENT_EVIDENCE` payload | Zero fabricated verses or fallback web guesses | System refuses to invent passages when DB is empty | Do not claim Recall@5/MRR on authentic corpus |
| 9 | Submit a valid Vidyarthi QA query in the UI (`What is the scope of Vidyarthi mode?`) | Loading state disables duplicate submit; UI renders HTTP `503` error safely | `POST /api/v1/vidyarthi/qa` runs G0–G6 sequentially | Never present `503` as an unexpected crash |
| 10 | Inspect `503` detail (`Vidyarthi QA safety screening or rule catalogue is not configured.`) | `status_code: 503`, `answer_text` never shown | **Fail-closed safety by design:** zero active G0/G5 rules block generation | Never bypass G0/G5 to fake a "working" answer |
| 11 | Explain governance requirements | Point to `backend/corpus/templates/` & `validate_corpus_drafts.py` | Authentic answers require: (a) licensed & scholar-signed corpus, (b) clinician-authored G0/G5 rules, (c) live AyurParam endpoint | Do not claim scholarly or clinical sign-off is complete |
| 12 | Show automated verification & architecture | `pytest` (`127 passed, 1 skipped`), `npm test` (`6 passed`), `vite build` (`31` modules) | All deterministic gates, governance invariants, and UI contracts are verified on synthetic fixtures | Do not equate synthetic tests with clinical accuracy |

---

## D. Short Presentation Script (2 Minutes)

> *"AyurPramana is built on one principle: **Every claim carries its Pramana.** Small domain models like AyurParam-2.9B cannot be treated as standalone clinical oracles. So we built a deterministic, fail-closed **G0–G6 pipeline** around AyurParam: G0 red-flag triage, G1 server-enforced persona/scope lock, G2 SQL-governed hybrid retrieval over SQLite FTS5 and embeddings, G3 closed-set generation restricted to retrieved evidence IDs, G4 exact-match quotation and numeric verification, G5 three-valued safety-rule evaluation, and G6 verified output composition.*
>
> *Today, our engineering foundation, Schema V4 two-person governance, and 127 backend + 6 frontend tests are verified. At the same time, we are transparent about where external approvals stand: our database currently holds zero approved passages and zero active clinical safety rules, and `MODEL_PROVIDER` defaults to `mock`. Because AyurPramana is strictly fail-closed, querying Vidyarthi QA right now intentionally returns **HTTP 503 (`NOT_CONFIGURED`)** rather than hallucinating an unverified medical answer. Once our Ayurvedic lead completes two-person corpus/rule sign-off and a hosted AyurParam GPU endpoint is attached, the exact same pipeline serves verified, citation-backed answers."*

---

## E. Stopping the Application

Press `Ctrl + C` in Terminal 2 (frontend) and Terminal 1 (backend).
