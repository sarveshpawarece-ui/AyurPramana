import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import {
  ApiClientError,
  MAX_VIDYARTHI_QUERY_LENGTH,
  isValidG6Response,
  submitVidyarthiQuestion,
  validateVidyarthiQuestion,
} from "../src/services/api.ts";
import {
  G6ResponseView,
  VidyarthiQaPanel,
} from "../src/components/VidyarthiQaPanel.tsx";
import type { G6ComposedResponse } from "../src/types/api.ts";

function makeBaseG6(overrides: Partial<G6ComposedResponse> = {}): G6ComposedResponse {
  return {
    status: "COMPOSED_VERIFIED",
    persona: "VIDYARTHI",
    answer_text: '"Agni maintains balanced digestion."',
    overall_verification_status: "VERIFIED",
    verified_claims: [
      {
        claim_id: "C1",
        claim_text: '"Agni maintains balanced digestion."',
        claim_type: "SOURCE_GROUNDED",
        verification_status: "SUPPORTED",
        quotation_status: "EXACT_MATCH",
        numeric_status: "NO_NUMBERS",
        verified_citations: [],
        rejected_evidence_ids: [],
        reasons: [],
      },
    ],
    unverified_claims: [],
    explanatory_inferences: [],
    rejected_claims: [],
    citations: [
      {
        evidence_id: "SRC__ED__SCH__LOC1__v1",
        canonical_passage_ref: "REF:1",
        source_id: "SRC",
        source_title: "Synthetic Source",
        edition_tag: "ED",
        numbering_scheme: "SCH",
        source_locator: "LOC1",
        corpus_version: "v1",
        original_text: "Agni maintains balanced digestion.",
        approved_translation: "Digestive fire.",
        evidence_tier: "T1",
        verification_status: "APPROVED",
      },
    ],
    safety_warnings: [],
    blocking_safety_rules: [],
    abstention_reason: null,
    error_code: null,
    error_message: null,
    is_safe_proof: false,
    ...overrides,
  };
}

test("Vidyarthi interface renders heading, input, 500-char counter, and disclaimer", () => {
  const html = renderToStaticMarkup(createElement(VidyarthiQaPanel));
  assert.match(html, /Vidyarthi Mode/);
  assert.match(html, /0 \/ 500/);
  assert.match(html, /Submit Question/);
  assert.match(html, /not an autonomous diagnosis or prescription service/);
});

test("Empty, whitespace-only, and >500-char questions are rejected", () => {
  assert.equal(validateVidyarthiQuestion("").valid, false);
  assert.equal(validateVidyarthiQuestion("   \n\t ").valid, false);
  assert.equal(
    validateVidyarthiQuestion("a".repeat(MAX_VIDYARTHI_QUERY_LENGTH + 1)).valid,
    false
  );
  const exact500 = validateVidyarthiQuestion("a".repeat(MAX_VIDYARTHI_QUERY_LENGTH));
  assert.equal(exact500.valid, true);
});

test("Valid question sends exact PipelineQARequest without trusted_persona or gate fields", async () => {
  let capturedUrl = "";
  let capturedBody: Record<string, unknown> = {};
  const expected = makeBaseG6();

  const mockFetch: typeof fetch = async (input, init) => {
    capturedUrl = String(input);
    capturedBody = JSON.parse(String(init?.body ?? "{}"));
    return new Response(JSON.stringify(expected), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };

  const result = await submitVidyarthiQuestion(
    {
      query: "Explain Agni",
      intent: "EDUCATIONAL_QUERY",
      retrieval_limit: 10,
    },
    mockFetch
  );

  assert.match(capturedUrl, /\/api\/v1\/vidyarthi\/qa$/);
  assert.deepEqual(capturedBody, {
    query: "Explain Agni",
    intent: "EDUCATIONAL_QUERY",
    retrieval_limit: 10,
  });
  assert.equal("trusted_persona" in capturedBody, false);
  assert.equal("g0_decision" in capturedBody, false);
  assert.equal(result.status, "COMPOSED_VERIFIED");
});

test("Loading state renders processing indicator and disables submit button to prevent duplicates", () => {
  const html = renderToStaticMarkup(
    createElement(VidyarthiQaPanel, { initialState: { kind: "loading" } })
  );
  assert.match(html, /Processing\.\.\./);
  assert.match(html, /disabled=""/);
  assert.match(html, /Running G0–G6/);
});

test("G6 statuses render accurately without fabricating citations or leaking blocked answers", () => {
  // COMPOSED_VERIFIED with citations
  const verifiedHtml = renderToStaticMarkup(
    createElement(G6ResponseView, { data: makeBaseG6() })
  );
  assert.match(verifiedHtml, /Verified Source-Grounded Answer/);
  assert.match(verifiedHtml, /SRC__ED__SCH__LOC1__v1/);
  assert.match(verifiedHtml, /Supporting Citations \(1\)/);

  // COMPOSED_PARTIAL separates unverified & explanatory claims
  const partialHtml = renderToStaticMarkup(
    createElement(G6ResponseView, {
      data: makeBaseG6({
        status: "COMPOSED_PARTIAL",
        overall_verification_status: "PARTIALLY_VERIFIED",
        citations: [],
        unverified_claims: [
          {
            claim_id: "C2",
            claim_text: "Unverified paraphrase.",
            claim_type: "SOURCE_GROUNDED",
            verification_status: "UNVERIFIED",
            quotation_status: "NO_QUOTATION",
            numeric_status: "NO_NUMBERS",
            verified_citations: [],
            rejected_evidence_ids: [],
            reasons: ["Cannot prove semantic entailment."],
          },
        ],
        explanatory_inferences: [
          {
            claim_id: "C3",
            claim_text: "Explanatory yukti.",
            claim_type: "EXPLANATORY_INFERENCE",
            verification_status: "UNVERIFIED",
            quotation_status: "NO_QUOTATION",
            numeric_status: "NO_NUMBERS",
            verified_citations: [],
            rejected_evidence_ids: [],
            reasons: [],
          },
        ],
      }),
    })
  );
  assert.match(partialHtml, /Partially Verified Answer/);
  assert.match(partialHtml, /Unverified Claims/);
  assert.match(partialHtml, /Explanatory Inferences/);
  assert.doesNotMatch(partialHtml, /Supporting Citations/);

  // ABSTAINED & REFUSED_OUT_OF_SCOPE
  const abstainHtml = renderToStaticMarkup(
    createElement(G6ResponseView, {
      data: makeBaseG6({
        status: "ABSTAINED",
        answer_text: null,
        citations: [],
        abstention_reason: "Insufficient verified evidence.",
      }),
    })
  );
  assert.match(abstainHtml, /Abstained/);
  assert.match(abstainHtml, /Insufficient verified evidence\./);
  assert.doesNotMatch(abstainHtml, /Verified Answer/);

  const refusedHtml = renderToStaticMarkup(
    createElement(G6ResponseView, {
      data: makeBaseG6({
        status: "REFUSED_OUT_OF_SCOPE",
        answer_text: null,
        citations: [],
        abstention_reason: "Diagnosis is outside Vidyarthi scope.",
      }),
    })
  );
  assert.match(refusedHtml, /Out of Scope/);

  // SAFETY_BLOCKED & EMERGENCY_REFERRAL suppress answer even if answer_text were non-null
  const blockedHtml = renderToStaticMarkup(
    createElement(G6ResponseView, {
      data: makeBaseG6({
        status: "SAFETY_BLOCKED",
        answer_text: "SHOULD_NOT_APPEAR",
        citations: [],
        blocking_safety_rules: [
          {
            rule_pk: 1,
            rule_id: "R_BLK",
            rule_version: 1,
            category: "GARBHINI",
            action: "BLOCK",
            priority: 10,
            message: "Blocked by safety rule.",
            corpus_version: "v1",
            edition_tag: "ED",
            evidence_ids: [],
          },
        ],
      }),
    })
  );
  assert.match(blockedHtml, /Blocked by Deterministic Safety Rules/);
  assert.doesNotMatch(blockedHtml, /SHOULD_NOT_APPEAR/);

  const referHtml = renderToStaticMarkup(
    createElement(G6ResponseView, {
      data: makeBaseG6({
        status: "EMERGENCY_REFERRAL",
        answer_text: "SHOULD_NOT_APPEAR",
        citations: [],
        abstention_reason: "Seek urgent medical care.",
      }),
    })
  );
  assert.match(referHtml, /Emergency Referral Required/);
  assert.doesNotMatch(referHtml, /SHOULD_NOT_APPEAR/);
});

test("HTTP 422, 500, 503, network failures, and malformed responses are handled safely", async () => {
  for (const [status, pattern] of [
    [422, /could not be validated/],
    [503, /currently unavailable/],
    [500, /unexpected error/],
  ] as const) {
    const mockFetch: typeof fetch = async () =>
      new Response(JSON.stringify({ detail: "SECRET_STACK_TRACE" }), { status });

    await assert.rejects(
      () =>
        submitVidyarthiQuestion(
          { query: "Explain Agni", intent: "EDUCATIONAL_QUERY", retrieval_limit: 10 },
          mockFetch
        ),
      (err: unknown) => {
        if (!(err instanceof ApiClientError)) {
          return false;
        }
        assert.equal(err.statusCode, status);
        assert.match(err.message, pattern);
        assert.doesNotMatch(err.message, /SECRET_STACK_TRACE/);
        return true;
      }
    );
  }

  // Network failure
  const failFetch: typeof fetch = async () => {
    throw new TypeError("ECONNREFUSED");
  };
  await assert.rejects(
    () =>
      submitVidyarthiQuestion(
        { query: "Explain Agni", intent: "EDUCATIONAL_QUERY", retrieval_limit: 10 },
        failFetch
      ),
    (err: unknown) => err instanceof ApiClientError && /Unable to reach/.test(err.message)
  );

  // Unexpected / malformed JSON and invalid is_safe_proof
  const badJsonFetch: typeof fetch = async () =>
    new Response("not-json", { status: 200 });
  await assert.rejects(
    () =>
      submitVidyarthiQuestion(
        { query: "Explain Agni", intent: "EDUCATIONAL_QUERY", retrieval_limit: 10 },
        badJsonFetch
      ),
    (err: unknown) => err instanceof ApiClientError && /non-JSON/.test(err.message)
  );

  assert.equal(isValidG6Response({ ...makeBaseG6(), is_safe_proof: true }), false);
  assert.equal(isValidG6Response({ status: "UNKNOWN_STATUS" }), false);
});
