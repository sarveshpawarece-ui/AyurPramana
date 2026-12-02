# AyurPramana — Technical & Clinical Report

- **Project:** AyurPramana (*Team TECHHBUDDIES*, Team ID `TM-E6F401DBFE1`)
- **Competition:** AyushTech Innovate — National Open Ayurveda AI Challenge (Techfest 2026–27, IIT Bombay, Ministry of Ayush & AIIA)
- **Core Principle:** *Every claim carries its Pramana.*

---

## 1. Problem Addressed

General-purpose LLMs and unverified RAG chatbots frequently fabricate classical Sanskrit verses, conflate *Mūla* (primary *Saṃhitā*) with *Ṭīkā* (commentary), invent citations or dosages, and miss Ayurvedic contraindications (*Garbhiṇī*, *Bāla*, *Vṛddha*, *Viruddha Āhāra*, *Ṛtu*, and emergency red flags). As noted in published benchmarks, `AyurParam-2.9B` achieves 39.97% on BhashaBench-Ayur with a 2,048-token context window and cannot serve as a standalone source of clinical truth. AyurPramana demotes the LLM from oracle to constrained reader inside a deterministic, fail-closed verification pipeline.

---

## 2. Proposed Solution & Novelty

- **G0–G6 Fail-Closed Gate Architecture:** Strictly separates deterministic pre-retrieval red-flag triage (`G0`), server-enforced persona/scope policy (`G1`), governed hybrid retrieval (`G2`), closed-set constrained generation (`G3`), deterministic claim/citation verification (`G4`), Kleene three-valued clinical safety-rule evaluation (`G5`), and verified output composition (`G6`).
- **Edition-Scoped Pramana Identity & Schema V4:** Distinguishes canonical passage references from edition-specific locators, preserves `.ab` / interposed commentary / `.cd` structure, enforces two-person evidence approval (`reviewer_id != ingested_by` and `!= author`), maintains an append-only scholarly review trail (`scholar_review_cases`, `scholar_review_events`), and enforces `PUBLIC_DOMAIN` / `VERIFIED_OPEN` licensing directly in SQL.

---

## 3. System Architecture & G0–G6 Pipeline

- **Frontend (`frontend/`):** React 19 + TypeScript + Vite (`VidyarthiQaPanel`, health check, 1–500 char validation, strict `PipelineQARequest` contract). *Vaidya Copilot* and *Lokasvasthya Mode* are UI placeholder cards only.
- **Backend (`backend/`):** Python 3.12 + FastAPI + Pydantic v2 (`extra="forbid"`) + SQLite (`PRAGMA foreign_keys = ON`, WAL mode, FTS5, `SCHEMA_VERSION = 4`).
- **Pipeline Execution:** `POST /api/v1/vidyarthi/qa` runs `G0 -> G1 -> G2 -> G3 -> G4 -> G5 -> G6` sequentially. Any failure, missing safety configuration, empty retrieval, or unverified claim triggers fail-closed suppression (`answer_text = None` or HTTP `503 NOT_CONFIGURED`). **G7** audit persistence is not yet implemented.

---

## 4. Retrieval, AyurParam Adapter, Verification & Safety Governance

- **G2 Retrieval (`backend/app/services/retrieval.py`):**
  - *Lexical:* SQLite FTS5 (`evidence_fts`, `unicode61 remove_diacritics 2`) with Devanagari, IAST, and folded-Latin normalization and BM25 ranking.
  - *Semantic:* Provider-independent `EmbeddingAdapter` (`MockEmbeddingAdapter`, `HttpEmbeddingAdapter`) + IEEE-754 `float32` vectors in `evidence_embeddings` + standard-library cosine similarity + SHA-256 text checksum verification.
  - *Fusion & SQL Governance:* Deterministic Reciprocal Rank Fusion (`k = 60`, `w_lex = 1.0`, `w_sem = 1.0`), with `lexical_fallback` default and `strict_hybrid` mode. Both channels enforce `APPROVED`, `T1`–`T4`, `corpus_versions.is_active = 1`, and `licence_status IN ('PUBLIC_DOMAIN', 'VERIFIED_OPEN')` in SQL.
- **G3 AyurParam Adapter (`backend/app/services/ayurparam_adapter.py`, `generation.py`):**
  - `AyurParamHttpAdapter` connects over HTTPS (with localhost exception) to an OpenAI-compatible `/chat/completions` endpoint using `SecretStr` bearer auth, `temperature = 0.0`, `MODEL_MAX_CONTEXT_TOKENS = 2048` (`ConservativeCharTokenEstimator`), `MODEL_OUTPUT_TOKENS = 512`, and `\u003c`/`\u003e` escaping around `<EVIDENCE_DATA_ONLY>`.
  - `G3GenerationService` enforces strict JSON (`RawModelOutput`) and restricts `supporting_evidence_ids` to the G2 allow-list.
- **G4 Verification (`backend/app/services/verification.py`):** Verifies verbatim quotation match (`QuotationCheckStatus.EXACT_MATCH`), numeric/unit presence, and hydrates `VerifiedCitation` strictly from `EvidenceRepository`.
- **G5 Safety Governance (`backend/app/services/safety_rules.py`, `safety_rule_repo.py`):** Evaluates active rules using Kleene 3-valued logic (`REFER > BLOCK > WARN`). Rule activation requires an active `corpus_version`, `APPROVED` `T1`–`T4` evidence, and independent approval (`reviewer_id != author_id`). Note: `SafetyRuleCategory` currently covers 6 categories (`GARBHINI`, `BALA`, `VRIDDHA`, `VIRUDDHA_AHARA`, `RITU`, `RED_FLAG`); `Desha`, `Anupana`, herb-drug interactions, and `Rasaushadhi` quality are not yet in the enum.

---

## 5. Dataset & Source Lineage (Current State)

- **SQLite Database (`backend/data/ayurpramana.db`, `SCHEMA_VERSION = 4`):** Contains **0** approved `sources`, **0** `source_editions`, **0** `corpus_versions`, **0** `evidence_records`, **0** `scholar_review_cases`/`events`, and **0** `safety_rules`.
- **Draft Collation (`backend/corpus/collation/vidyarthi_initial_collation_worksheet.json`):** `236` draft entries (`96` *Mādhavanidānam*, `140` *Charaka Saṃhitā*). All `236` lack Sanskrit transcription, normalized `source_locator`, and `canonical_passage_ref` (verified read-only via `validate_corpus_drafts.py`).
- **Scholarly Review (`backend/corpus/collation/madhava_nidana_scholar_decisions.draft.json`):** `11` disputed *Mādhavanidānam* cases (`MN-VR-01`–`MN-VR-11`) remain `PENDING_SCHOLAR_REVIEW`.
- **Candidate Editions (`backend/corpus/vidyarthi_phase2_source_registry.json`):** `CHARAKA_SAMHITA` (`NSP_1941_YT`), `ASHTANGA_HRIDAYA` (`KUNTE_1880`), and `MADHAVA_NIDANA` (`NSP_1932_YT`) all remain `PENDING_REVIEW` for licensing.

---

## 6. Evaluation Methodology & Metrics Table

Reproducible evaluation tooling is implemented in [`backend/scripts/evaluate_phase2.py`](../backend/scripts/evaluate_phase2.py) (read-only SQLite access).

| Dimension / Metric | Measured on Authentic Approved Data | Measured on Synthetic Test Data | Status Category |
|---|---|---|---|
| **Backend Automated Suite** (`pytest backend/tests`) | N/A (software tests) | **127 passed, 1 skipped** (Windows symlink), **1 warning** (`httpx2`) | Synthetic software verification only |
| **Frontend Checks & Build** (`tsc`, `npm test`, `vite build`) | N/A (UI/client tests) | **0 TS errors; 6/6 tests passed; 31 modules built** | Synthetic software verification only |
| **Retrieval (`Recall@5`, `MRR`)** | `NOT_MEASURED` | Harness verified (`test_evaluate_phase2.py`) | **NOT_MEASURED** (0 approved records) |
| **Citation Precision & Verbatim Match Rate** | `NOT_MEASURED` | Harness verified (`QuotationCheckStatus.EXACT_MATCH`) | **NOT_MEASURED** (0 approved records) |
| **Claim Faithfulness & Unsupported Claims / 100** | `NOT_MEASURED` | N/A | **NOT_MEASURED** (no live AyurParam) |
| **Correct & False Abstention Rates** | `NOT_MEASURED` | Fail-closed `503` / `INSUFFICIENT_EVIDENCE` verified | **NOT_MEASURED** on authentic set |
| **Clinical Safety Catch & Red-Flag Recall** | `NOT_MEASURED` | Synthetic G0/G5 negative tests pass | **NOT_MEASURED** (0 active clinical rules) |
| **Latency (`p50` / `p95`) & BhashaBench-Ayur** | `NOT_MEASURED` | N/A | **NOT_MEASURED** (no live AyurParam GPU) |
| **Samprapti Top-3 Agreement & SUS Usability** | `NOT_MEASURED` | N/A | **NOT_APPLICABLE_YET** (Graph & UX study unbuilt) |

---

## 7. Deployment Feasibility & Honest Disclosures

- **Deployment:** Frontend (`frontend/dist/`) targets static hosts (Vercel/Netlify/Cloudflare Pages); backend (`backend/Dockerfile`) targets container platforms with a persistent `/app/data` SQLite volume. Docker CLI is not installed on the local development host, so neither Docker build/run nor live cloud deployment has been executed yet. Live `bharatgenai/AyurParam` inference requires an external GPU host (16–24 GB VRAM) over HTTPS and verification of Hugging Face gated-access terms.
- **Why Fail-Closed HTTP `503` Is Intentional:** Returning `503 NOT_CONFIGURED` on `/api/v1/vidyarthi/qa` when `0` clinical safety rules and `0` approved passages exist is a deliberate safety guarantee — AyurPramana refuses to emit ungrounded or unscreened medical text.
- **Explicit Disclosures:** `0` approved evidence records; `0` active safety rules; `236` incomplete draft entries; `11` pending scholarly cases; `3` editions pending licensing review; no verified live AyurParam inference; no verified hosted deployment; no authentic clinical evaluation.
