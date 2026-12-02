# AyurPramana — Phase 3 Classical Source & Edition Licensing Register

## 1. Policy

No classical Ayurveda text or edition may be ingested into `backend/data/ayurpramana.db` or activated for RAG retrieval until its copyright/public-domain status, scan provenance, and attribution requirements have been independently verified and signed off.

All candidate editions currently remain `PENDING_REVIEW`.

---

## 2. Candidate Source Editions Register

Inspected from `backend/corpus/vidyarthi_phase2_source_registry.json`:

| Source ID | Edition ID | Title | Edition Name | Publication Year | Publisher | Editor | Licensing Status |
|---|---|---|---|---:|---|---|---|
| `CHARAKA_SAMHITA` | `NSP_1941_YT` | Charaka Samhita | Third Edition | 1941 | Nirnaya Sagar Press | Vaidya Jadavji Trikamji Acharya | `PENDING_REVIEW` |
| `ASHTANGA_HRIDAYA` | `KUNTE_1880` | Ashtanga Hridaya | — | 1880 | — | Anna Moreswar Kunte | `PENDING_REVIEW` |
| `MADHAVA_NIDANA` | `NSP_1932_YT` | Madhava Nidana | — | 1932 | Nirnaya Sagar Press | Vaidya Jadavji Trikamji Acharya | `PENDING_REVIEW` |

---

## 3. Required Verification Fields

The structured review template at `backend/corpus/templates/source_edition_licensing_review.template.json` requires the following fields before any status transition from `PENDING_REVIEW`:

- `jurisdiction`
- `copyright_expiration_basis`
- `repository_or_scan_provenance`
- `attribution_requirements`
- `redistribution_allowed`
- `reviewer_name` and `reviewer_role`
- `review_date_utc`
- `supporting_documents`

---

## 4. Database State

`backend/data/ayurpramana.db` currently contains `0` rows in `sources` and `0` rows in `source_editions`.
