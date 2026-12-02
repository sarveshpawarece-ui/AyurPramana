export interface HealthResponse {
  app_name: string;
  status: string;
  version: string;
  environment: string;
}

export interface ApiErrorResponse {
  error: string;
  detail: unknown;
  status_code: number;
}

export type VidyarthiIntent =
  | "EDUCATIONAL_QUERY"
  | "TEXT_EXPLANATION"
  | "SOURCE_COMPARISON";

export type EligibleEvidenceTier = "T1" | "T2" | "T3" | "T4";

export interface VidyarthiQaRequest {
  query: string;
  intent: VidyarthiIntent;
  retrieval_limit: number;
  evidence_tiers?: EligibleEvidenceTier[];
}

export type G6CompositionStatus =
  | "COMPOSED_VERIFIED"
  | "COMPOSED_PARTIAL"
  | "ABSTAINED"
  | "REFUSED_OUT_OF_SCOPE"
  | "EMERGENCY_REFERRAL"
  | "SAFETY_BLOCKED"
  | "NOT_CONFIGURED"
  | "PIPELINE_ERROR";

export type G4VerificationStatus =
  | "VERIFIED"
  | "PARTIALLY_VERIFIED"
  | "UNVERIFIED"
  | "VERIFICATION_ERROR";

export type ClaimVerificationStatus =
  | "SUPPORTED"
  | "UNSUPPORTED"
  | "CONTRADICTED"
  | "UNVERIFIED"
  | "INVALID_CITATION";

export type ClaimType = "SOURCE_GROUNDED" | "EXPLANATORY_INFERENCE";

export interface VerifiedCitation {
  evidence_id: string;
  canonical_passage_ref: string;
  source_id: string;
  source_title: string;
  author?: string | null;
  edition_tag: string;
  numbering_scheme: string;
  source_locator: string;
  corpus_version: string;
  original_text: string;
  approved_translation?: string | null;
  evidence_tier: string;
  verification_status: string;
  source_location?: string | null;
}

export interface ClaimVerificationResult {
  claim_id: string;
  claim_text: string;
  claim_type: ClaimType;
  verification_status: ClaimVerificationStatus;
  quotation_status: string;
  numeric_status: string;
  verified_citations: VerifiedCitation[];
  rejected_evidence_ids: string[];
  reasons: string[];
}

export interface G5MatchedRule {
  rule_pk: number;
  rule_id: string;
  rule_version: number;
  category: string;
  action: "WARN" | "BLOCK" | "REFER";
  priority: number;
  message: string;
  corpus_version: string;
  edition_tag: string;
  evidence_ids: string[];
}

export interface G6ComposedResponse {
  status: G6CompositionStatus;
  persona: "VIDYARTHI" | "VAIDYA";
  answer_text: string | null;
  overall_verification_status: G4VerificationStatus | null;
  verified_claims: ClaimVerificationResult[];
  unverified_claims: ClaimVerificationResult[];
  explanatory_inferences: ClaimVerificationResult[];
  rejected_claims: ClaimVerificationResult[];
  citations: VerifiedCitation[];
  safety_warnings: G5MatchedRule[];
  blocking_safety_rules: G5MatchedRule[];
  abstention_reason: string | null;
  error_code: string | null;
  error_message: string | null;
  is_safe_proof: false;
}
