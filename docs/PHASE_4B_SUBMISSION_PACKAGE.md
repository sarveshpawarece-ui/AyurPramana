# AyurPramana — Phase 4B Submission Package & Official Requirement Alignment

- **Project:** AyurPramana (*Team TECHHBUDDIES*, Team ID `TM-E6F401DBFE1`)
- **Competition:** AyushTech Innovate — National Open Ayurveda AI Challenge (Techfest 2026–27, IIT Bombay, Ministry of Ayush & AIIA)
- **Package Date:** 2 December 2026

---

## 1. Official Competition Requirement Alignment

Categories used: `COMPLETE AND VERIFIED`, `IMPLEMENTED BUT NOT LIVE-VERIFIED`, `DOCUMENTED ONLY`, `PARTIALLY IMPLEMENTED`, `BLOCKED BY EXTERNAL APPROVAL`, `NOT IMPLEMENTED`.

| # | Official Requirement (PDF Ref) | Status | Evidence & Honest Scope |
|---|---|---|---|
| 1 | **Open-source repository** (PDF p. 2, p. 5) | `PARTIALLY IMPLEMENTED` | MIT `LICENSE`, `THIRD_PARTY_NOTICES.md`, `.gitignore`, `README.md` exist locally (`93` staged + `34` untracked/modified docs); **not yet committed or pushed to GitHub**. |
| 2 | **Installation & deployment documentation** (PDF p. 2) | `COMPLETE AND VERIFIED` (Docs) / `DOCUMENTED ONLY` (Docker) | `README.md`, `backend/Dockerfile`, `.dockerignore`, `docs/DEPLOYMENT_GUIDE.md` complete; Docker CLI not installed locally, so container build/run is unverified. |
| 3 | **Functional application & AyurParam integration** (PDF p. 2, p. 3, p. 5) | `PARTIALLY IMPLEMENTED` | React+FastAPI Vidyarthi UI/API + `AyurParamHttpAdapter` implemented & tested with mocks; `MODEL_PROVIDER=mock` default; **no live AyurParam GPU endpoint verified**. |
| 4 | **Grounding & safety architecture documentation** (PDF p. 2) | `COMPLETE AND VERIFIED` | `README.md`, `PHASE_2_TECHNICAL_CLINICAL_REPORT.md`, `PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md`, `PHASE_3_SCHOLARLY_VALIDATION.md` match implemented G0–G6 & Schema V4 code. |
| 5 | **Technical & clinical impact report** (PDF p. 2, p. 3) | `PARTIALLY IMPLEMENTED` | `docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md` & `evaluate_phase2.py` complete; authentic corpus & live AyurParam metrics remain **`NOT_MEASURED`**. |
| 6 | **Clinical accuracy & source traceability** (PDF p. 3) | `BLOCKED BY EXTERNAL APPROVAL` | G2 SQL governance & G4 verification implemented, but `backend/data/ayurpramana.db` has **`0` approved records** (`236` collation drafts empty, `11` Mādhavanidānam cases `PENDING_SCHOLAR_REVIEW`, `3` editions `PENDING_REVIEW`). |
| 7 | **Medical safety & guardrails** (PDF p. 4) | `PARTIALLY IMPLEMENTED` | G0/G5 fail-closed engines & `503` verified; **`0` active clinical rules** exist; 4 wider proposal categories (`Desha`, `Anupana`, herb-drug, `Rasaushadhi`) are not in `SafetyRuleCategory`. |
| 8 | **Usability & multilingual accessibility** (PDF p. 4) | `PARTIALLY IMPLEMENTED` | Devanagari/IAST/folded-Latin normalization implemented in backend; frontend UI is English-only; Hindi/Marathi/IndicTrans2/voice not implemented. |
| 9 | **Team eligibility & portal submission** (PDF p. 4, p. 5) | `IMPLEMENTED BUT NOT LIVE-VERIFIED` | Phase 1 proposal lists 4 members including BAMS student Rucha Pawar (`AYT-A6C6B2F704EE`); portal upload, NCISM proof, and 3 Dec cutoff time require Team Leader confirmation. |
| 10 | **Hosted application availability** (PDF p. 3) | `DOCUMENTED ONLY` | Deployment guide exists; **no live hosted URL** has been deployed or verified. |

---

## 2. Official Requirements vs. Additional Proposal Commitments

- **Implemented Core MVP (Official Scope):** Vidyarthi Mode UI/API, G0–G6 fail-closed pipeline, Schema V4 SQLite + FTS5 + embedding/RRF hybrid retrieval, two-person scholarly/evidence/safety-rule governance, `AyurParamHttpAdapter`, and `evaluate_phase2.py`.
- **Unimplemented Proposal Extensions (Future / Finale Scope):** `Vaidya Copilot` (UI placeholder only), `Lokasvasthya Mode` (UI placeholder only), NetworkX/Neo4j *Samprāpti* graph reasoner, `G7` audit log persistence, NAMASTE / ICD-11 TM2 / FHIR R4 export, `Desha`/`Anupana`/herb-drug/`Rasaushadhi` rules, Hindi/Marathi UI, IndicTrans2, voice ASR, and offline quantized Ollama/llama.cpp packaging.

---

## 3. Submission Document Index

- Entry point: [`README.md`](../README.md)
- License & third-party boundaries: [`LICENSE`](../LICENSE), [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)
- Technical & clinical report: [`docs/PHASE_2_TECHNICAL_CLINICAL_REPORT.md`](PHASE_2_TECHNICAL_CLINICAL_REPORT.md)
- Judge demo runbook & script: [`docs/LOCAL_TECHNICAL_DEMO_RUNBOOK.md`](LOCAL_TECHNICAL_DEMO_RUNBOOK.md), [`docs/PHASE_4B_DEMO_SCRIPT.md`](PHASE_4B_DEMO_SCRIPT.md)
- Deployment guide: [`docs/DEPLOYMENT_GUIDE.md`](DEPLOYMENT_GUIDE.md)
- Final submission checklist: [`docs/PHASE_4B_FINAL_SUBMISSION_CHECKLIST.md`](PHASE_4B_FINAL_SUBMISSION_CHECKLIST.md)
- Phase 3 governance & test records: [`docs/PHASE_3_MASTER_PROGRESS_LOG.md`](PHASE_3_MASTER_PROGRESS_LOG.md), [`docs/PHASE_3_SCHOLARLY_VALIDATION.md`](PHASE_3_SCHOLARLY_VALIDATION.md), [`docs/PHASE_3_LICENSING_REGISTER.md`](PHASE_3_LICENSING_REGISTER.md), [`docs/PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md`](PHASE_3_CLINICAL_SAFETY_GOVERNANCE.md), [`docs/PHASE_3_TEST_REPORT.md`](PHASE_3_TEST_REPORT.md)
