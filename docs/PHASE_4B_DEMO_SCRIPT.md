# AyurPramana — Phase 4B Judge Demonstration Script

Use this script alongside [`docs/LOCAL_TECHNICAL_DEMO_RUNBOOK.md`](LOCAL_TECHNICAL_DEMO_RUNBOOK.md).

**Core rule:** Never pretend a verified Ayurvedic answer is available when the approved corpus and safety rules are empty.

---

## 1. Opening (30 Seconds)

> *"Hello, we are Team TECHHBUDDIES presenting **AyurPramana** — a verification-first Ayurveda intelligence framework built around IIT Bombay's **AyurParam-2.9B**, guided by one rule: **Every claim carries its Pramana.** Small domain models cannot act as standalone medical oracles, so we demote AyurParam to a constrained reader inside a deterministic **G0–G6 fail-closed pipeline**."*

## 2. Live Technical Walkthrough (90 Seconds)

1. **Connectivity & Health (`GET /api/v1/health` + `http://localhost:5173`):**
   - Show `200 OK` from FastAPI and the **Connected** status in the React + TypeScript Vidyarthi UI.
2. **Input Boundary Guard (Vidyarthi UI):**
   - Demonstrate empty-query rejection and the `500`-character limit.
3. **Governed Retrieval (`POST /api/v1/vidyarthi/retrieval/search`):**
   - Submit a query (e.g., `"Jvara"`) and show `200 OK` with `status: "INSUFFICIENT_EVIDENCE"` and `candidates: []`.
   - Explain: *"G2 enforces `APPROVED`, `T1–T4`, active corpus, and `PUBLIC_DOMAIN` / `VERIFIED_OPEN` licensing directly in SQL. With zero approved passages in the database, retrieval refuses to invent a verse."*
4. **Fail-Closed QA (`POST /api/v1/vidyarthi/qa`):**
   - Submit a valid Vidyarthi question in the UI and show the loading lock followed by **HTTP `503 NOT_CONFIGURED`**.
   - Explain: *"This `503` is intentional fail-closed safety. Because zero clinician-approved G0/G5 safety rules are active in our database yet, AyurPramana blocks generation rather than emitting unscreened medical text."*

## 3. Closing & Governance Roadmap (30 Seconds)

> *"Our engineering pipeline, Schema V4 two-person governance, `AyurParamHttpAdapter`, and 127 backend + 6 frontend tests are verified. Completing live Q&A requires three external non-code gates: (1) legal & two-person scholarly sign-off on the 236 collation drafts and 11 Mādhavanidānam cases, (2) clinician-authored G0/G5 safety rules, and (3) a hosted AyurParam-2.9B GPU endpoint."*
