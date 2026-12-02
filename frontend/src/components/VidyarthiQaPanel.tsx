import { useState, type FormEvent } from "react";
import {
  ApiClientError,
  MAX_VIDYARTHI_QUERY_LENGTH,
  submitVidyarthiQuestion,
  validateVidyarthiQuestion,
} from "../services/api.ts";
import type {
  ClaimVerificationResult,
  G6ComposedResponse,
  G6CompositionStatus,
  VidyarthiIntent,
} from "../types/api.ts";

export type QaViewState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "result"; data: G6ComposedResponse }
  | { kind: "error"; message: string; statusCode?: number };

const STATUS_META: Record<
  G6CompositionStatus,
  { label: string; boxClass: string; summary: string }
> = {
  COMPOSED_VERIFIED: {
    label: "Verified Source-Grounded Answer",
    boxClass: "status-ok",
    summary: "All claims in this answer passed deterministic citation verification.",
  },
  COMPOSED_PARTIAL: {
    label: "Partially Verified Answer",
    boxClass: "status-warn",
    summary:
      "Only verified claims appear in the answer below. Unverified, explanatory, or rejected claims are listed separately.",
  },
  ABSTAINED: {
    label: "Abstained — Insufficient Verified Evidence",
    boxClass: "status-warn",
    summary:
      "Sufficient independently verified evidence was not available to compose an answer.",
  },
  REFUSED_OUT_OF_SCOPE: {
    label: "Out of Scope (Vidyarthi Mode)",
    boxClass: "status-warn",
    summary:
      "This request is outside the educational and classical source-comparison scope of Vidyarthi Mode.",
  },
  SAFETY_BLOCKED: {
    label: "Blocked by Deterministic Safety Rules",
    boxClass: "status-error",
    summary:
      "A deterministic safety rule blocked answer generation. No generated answer is displayed.",
  },
  EMERGENCY_REFERRAL: {
    label: "Emergency Referral Required",
    boxClass: "status-referral",
    summary:
      "Urgent safety or red-flag criteria were triggered. Seek qualified medical attention promptly.",
  },
  NOT_CONFIGURED: {
    label: "Safety Screening / Rules Not Configured",
    boxClass: "status-warn",
    summary:
      "Required safety screening or rule configuration is not active on the backend.",
  },
  PIPELINE_ERROR: {
    label: "Pipeline Error",
    boxClass: "status-error",
    summary: "The verification pipeline could not complete this request.",
  },
};

function ClaimList({
  title,
  claims,
  badgeClass,
}: {
  title: string;
  claims: ClaimVerificationResult[];
  badgeClass: string;
}) {
  if (claims.length === 0) {
    return null;
  }
  return (
    <div className="qa-subsection">
      <h4>{title}</h4>
      <ul className="qa-list">
        {claims.map((claim) => (
          <li key={claim.claim_id} className="qa-list-item">
            <div className="qa-item-head">
              <span className={`badge ${badgeClass}`}>{claim.verification_status}</span>
              <span className="muted-tag">{claim.claim_type}</span>
            </div>
            <p className="qa-claim-text">{claim.claim_text}</p>
            {claim.reasons.length > 0 && (
              <p className="qa-claim-reasons">{claim.reasons.join(" ")}</p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function G6ResponseView({ data }: { data: G6ComposedResponse }) {
  const meta = STATUS_META[data.status];
  const canShowAnswer =
    (data.status === "COMPOSED_VERIFIED" || data.status === "COMPOSED_PARTIAL") &&
    typeof data.answer_text === "string" &&
    data.answer_text.trim().length > 0;

  return (
    <div className={`qa-result status-box ${meta.boxClass}`}>
      <div className="status-title">
        <span className="dot" />
        <strong>{meta.label}</strong>
      </div>
      <p className="qa-status-summary">{meta.summary}</p>

      {data.blocking_safety_rules.length > 0 && (
        <div className="qa-subsection">
          <h4>Safety Action Details</h4>
          <ul className="qa-list">
            {data.blocking_safety_rules.map((rule) => (
              <li key={`${rule.rule_id}-${rule.rule_version}`} className="qa-list-item">
                <div className="qa-item-head">
                  <span className="badge badge-danger">{rule.action}</span>
                  <span className="muted-tag">
                    {rule.category} · {rule.rule_id} v{rule.rule_version}
                  </span>
                </div>
                <p className="qa-claim-text">{rule.message}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.safety_warnings.length > 0 && (
        <div className="qa-subsection">
          <h4>Safety Warnings</h4>
          <ul className="qa-list">
            {data.safety_warnings.map((warn) => (
              <li key={`${warn.rule_id}-${warn.rule_version}`} className="qa-list-item">
                <div className="qa-item-head">
                  <span className="badge badge-warn">{warn.action}</span>
                  <span className="muted-tag">
                    {warn.category} · {warn.rule_id} v{warn.rule_version}
                  </span>
                </div>
                <p className="qa-claim-text">{warn.message}</p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {canShowAnswer && (
        <div className="qa-answer-box">
          <h4>Verified Answer</h4>
          <p className="qa-answer-text">{data.answer_text}</p>
        </div>
      )}

      {!canShowAnswer && data.abstention_reason && (
        <p className="qa-abstention-reason">{data.abstention_reason}</p>
      )}

      {data.citations.length > 0 && (
        <div className="qa-subsection">
          <h4>Supporting Citations ({data.citations.length})</h4>
          <ul className="qa-list">
            {data.citations.map((cit) => (
              <li key={cit.evidence_id} className="qa-list-item">
                <div className="qa-item-head">
                  <span className="badge badge-priority">{cit.evidence_tier}</span>
                  <strong>{cit.source_title}</strong>
                  <span className="muted-tag">
                    {cit.edition_tag} · {cit.source_locator}
                  </span>
                </div>
                <blockquote className="qa-quote">{cit.original_text}</blockquote>
                {cit.approved_translation && (
                  <p className="qa-translation">
                    Translation: {cit.approved_translation}
                  </p>
                )}
                <p className="qa-evidence-id">
                  Evidence ID: <code>{cit.evidence_id}</code>
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      <ClaimList
        title="Unverified Claims (Not Included in Verified Answer)"
        claims={data.unverified_claims}
        badgeClass="badge-warn"
      />
      <ClaimList
        title="Explanatory Inferences (Separately Labelled)"
        claims={data.explanatory_inferences}
        badgeClass="badge-planned"
      />
      <ClaimList
        title="Rejected Claims"
        claims={data.rejected_claims}
        badgeClass="badge-danger"
      />

      <p className="qa-safe-note">
        Note: Absence of a safety-rule match (<code>is_safe_proof = false</code>) does
        not constitute clinical proof of safety.
      </p>
    </div>
  );
}

export function VidyarthiQaPanel({
  initialState = { kind: "idle" },
}: {
  initialState?: QaViewState;
}) {
  const [query, setQuery] = useState("");
  const [intent, setIntent] = useState<VidyarthiIntent>("EDUCATIONAL_QUERY");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [qaState, setQaState] = useState<QaViewState>(initialState);

  const isSubmitting = qaState.kind === "loading";
  const remainingChars = MAX_VIDYARTHI_QUERY_LENGTH - query.length;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (isSubmitting) {
      return;
    }

    const check = validateVidyarthiQuestion(query);
    if (!check.valid) {
      setValidationError(check.error);
      return;
    }

    setValidationError(null);
    setQaState({ kind: "loading" });

    try {
      const response = await submitVidyarthiQuestion({
        query: check.query,
        intent,
        retrieval_limit: 10,
      });
      setQaState({ kind: "result", data: response });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setQaState({
          kind: "error",
          message: err.message,
          statusCode: err.statusCode,
        });
      } else {
        setQaState({
          kind: "error",
          message: "Unexpected error while submitting your question.",
        });
      }
    }
  }

  return (
    <section className="qa-panel" aria-live="polite">
      <div className="qa-header">
        <div>
          <h2>Vidyarthi Mode — Source-Grounded Q&amp;A</h2>
          <p className="muted">
            Ask an academic Ayurveda question. Responses pass through G0–G6 evidence
            retrieval, claim verification, and deterministic safety gates.
          </p>
        </div>
        <span className="badge badge-priority">Educational Only</span>
      </div>

      <form className="qa-form" onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div className="qa-field">
          <label htmlFor="vidyarthi-intent">Query Type</label>
          <select
            id="vidyarthi-intent"
            value={intent}
            onChange={(e) => setIntent(e.target.value as VidyarthiIntent)}
            disabled={isSubmitting}
          >
            <option value="EDUCATIONAL_QUERY">Educational Query</option>
            <option value="TEXT_EXPLANATION">Classical Text Explanation</option>
            <option value="SOURCE_COMPARISON">Cross-Source Comparison</option>
          </select>
        </div>

        <div className="qa-field">
          <div className="qa-label-row">
            <label htmlFor="vidyarthi-question">Ayurveda Question</label>
            <span
              className={`qa-char-count ${remainingChars < 0 ? "qa-char-over" : ""}`}
            >
              {query.length} / {MAX_VIDYARTHI_QUERY_LENGTH}
            </span>
          </div>
          <textarea
            id="vidyarthi-question"
            rows={3}
            maxLength={MAX_VIDYARTHI_QUERY_LENGTH}
            placeholder="Example: Explain the classical concept of Agni with source citations."
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              if (validationError) {
                setValidationError(null);
              }
            }}
            disabled={isSubmitting}
          />
          {validationError && (
            <p className="qa-validation-error" role="alert">
              {validationError}
            </p>
          )}
        </div>

        <div className="qa-actions">
          <button type="submit" className="refresh-btn" disabled={isSubmitting}>
            {isSubmitting ? "Processing..." : "Submit Question"}
          </button>
        </div>
      </form>

      {qaState.kind === "loading" && (
        <div className="status-box status-loading qa-status-spacer">
          <span className="dot" />
          <span>Running G0–G6 retrieval, verification, and safety gates...</span>
        </div>
      )}

      {qaState.kind === "error" && (
        <div className="status-box status-error qa-status-spacer" role="alert">
          <div className="status-title">
            <span className="dot" />
            <strong>
              {qaState.statusCode === 503
                ? "Service or Safety Configuration Unavailable (HTTP 503)"
                : qaState.statusCode === 422
                  ? "Invalid Question Input (HTTP 422)"
                  : qaState.statusCode
                    ? `Backend Error (HTTP ${qaState.statusCode})`
                    : "Backend Unreachable"}
            </strong>
          </div>
          <p className="error-detail">{qaState.message}</p>
        </div>
      )}

      {qaState.kind === "result" && (
        <div className="qa-status-spacer">
          <G6ResponseView data={qaState.data} />
        </div>
      )}

      <aside className="qa-disclaimer">
        <strong>Educational &amp; Safety Notice:</strong> Vidyarthi Mode is intended for
        educational and academic use through a source-grounded verification pipeline. It
        may abstain when reliable evidence is insufficient, is not an autonomous
        diagnosis or prescription service, and displayed answers do not constitute proof
        of clinical safety.
      </aside>
    </section>
  );
}
