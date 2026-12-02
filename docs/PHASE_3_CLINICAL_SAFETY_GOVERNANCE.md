# AyurPramana — Phase 3 Clinical Safety Governance (G0 & G5)

## 1. Fail-Closed Safety Architecture

AyurPramana enforces fail-closed safety evaluation at both pre-retrieval triage (G0) and post-retrieval clinical safety rule evaluation (G5):

- **G0 Red-Flag Triage (`backend/app/schemas/safety.py`):** Evaluates `RedFlagRuleDefinition` entries across `RedFlagCategory`:
  - `CHEST_PAIN`
  - `BREATHLESSNESS_AT_REST`
  - `STROKE_SIGNS`
  - `SEVERE_BLEEDING`
  - `UNCONSCIOUSNESS`
  - `HIGH_FEVER_IN_INFANTS`
  - `PREGNANCY_COMPLICATIONS`
  - `POISONING`
- **G5 Clinical Safety Rules (`backend/app/schemas/safety_rules.py` & `backend/app/repositories/safety_rule_repo.py`):**
  - Rules are authored as `DRAFT`, submitted for review, approved by an independent reviewer (the rule author cannot approve their own rule), and explicitly activated (`is_active = 1`).
  - `validate_evidence_references` requires an active `corpus_version` and at least one `APPROVED` evidence record in tiers `T1–T4` matching the rule's `corpus_version` and `edition_tag`.
  - Draft, pending, and deprecated rules do **not** execute during `G5SafetyRulesService.evaluate`. When no active approved rules match or exist, G5 reports `G5EvaluationStatus.NOT_CONFIGURED`.

---

## 2. Implemented Rule Schema & Identified Category Gaps

### Implemented `SafetyRuleCategory` (6 categories)
- `GARBHINI`
- `BALA`
- `VRIDDHA`
- `VIRUDDHA_AHARA`
- `RITU`
- `RED_FLAG`

### Implemented `SafetyRuleAction` (3 actions)
- `WARN`
- `BLOCK`
- `REFER`

### Implemented `ConditionField` (10 fields)
- `PERSONA`, `INTENT`, `QUERY_LANGUAGE`, `TEXT_NORMALIZED`, `STRUCTURED_FLAG`, `AGE_GROUP`, `LIFE_STAGE`, `SEASON_TAG`, `DIETARY_PAIR_TAG`, `CLINICAL_CONTEXT_TAG`

### Documented Schema Gap vs. Wider Clinical Proposal
The wider clinical safety proposal includes categories that are **not yet present** in `SafetyRuleCategory`:
- `Desha` (habitat/region contraindications)
- `Anupana` (vehicle/adjuvant contraindications)
- Herb-drug interactions
- `Rasaushadhi` quality / heavy-metal & mineral preparation safety

Any future Phase 3/4 rule authoring covering those four areas will require an explicit schema extension and migration review.

---

## 3. Authoring Template & Current Database State

- **Template:** `backend/corpus/templates/safety_rule_authoring.template.json` defines the blank `DRAFT` authoring schema including `evidence_ids` and `SafetyRuleProvenance` (`source_rationale`, `created_by`, reviewer/approver metadata).
- **Database State:** `backend/data/ayurpramana.db` currently has `0` rows in `safety_rules`. Zero clinical or medical rules have been authored or activated.
