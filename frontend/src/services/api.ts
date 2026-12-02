import type {
  ApiErrorResponse,
  G6ComposedResponse,
  G6CompositionStatus,
  HealthResponse,
  VidyarthiQaRequest,
} from "../types/api.ts";

const DEFAULT_API_BASE_URL = "http://127.0.0.1:8000";
const HEALTH_TIMEOUT_MS = 5000;
const QA_TIMEOUT_MS = 25000;

export const MAX_VIDYARTHI_QUERY_LENGTH = 500;

const VALID_G6_STATUSES: ReadonlySet<G6CompositionStatus> = new Set([
  "COMPOSED_VERIFIED",
  "COMPOSED_PARTIAL",
  "ABSTAINED",
  "REFUSED_OUT_OF_SCOPE",
  "EMERGENCY_REFERRAL",
  "SAFETY_BLOCKED",
  "NOT_CONFIGURED",
  "PIPELINE_ERROR",
]);

export function getApiBaseUrl(): string {
  const envObj = (import.meta as unknown as { env?: Record<string, unknown> }).env;
  const configured = envObj?.VITE_API_BASE_URL;
  return typeof configured === "string" && configured.trim().length > 0
    ? configured.trim().replace(/\/+$/, "")
    : DEFAULT_API_BASE_URL;
}

export class ApiClientError extends Error {
  readonly statusCode?: number;

  constructor(message: string, statusCode?: number) {
    super(message);
    this.name = "ApiClientError";
    this.statusCode = statusCode;
  }
}

export type QueryValidationResult =
  | { valid: true; query: string }
  | { valid: false; error: string };

export function validateVidyarthiQuestion(rawQuery: string): QueryValidationResult {
  if (typeof rawQuery !== "string" || rawQuery.trim().length === 0) {
    return {
      valid: false,
      error: "Please enter a non-empty Ayurveda question before submitting.",
    };
  }
  if (rawQuery.length > MAX_VIDYARTHI_QUERY_LENGTH) {
    return {
      valid: false,
      error: `Question exceeds the ${MAX_VIDYARTHI_QUERY_LENGTH}-character limit.`,
    };
  }
  return { valid: true, query: rawQuery };
}

export function isValidG6Response(data: unknown): data is G6ComposedResponse {
  if (!data || typeof data !== "object") {
    return false;
  }
  const obj = data as Record<string, unknown>;
  if (
    typeof obj.status !== "string" ||
    !VALID_G6_STATUSES.has(obj.status as G6CompositionStatus)
  ) {
    return false;
  }
  if (obj.persona !== "VIDYARTHI" && obj.persona !== "VAIDYA") {
    return false;
  }
  if (obj.answer_text !== null && typeof obj.answer_text !== "string") {
    return false;
  }
  if (
    !Array.isArray(obj.verified_claims) ||
    !Array.isArray(obj.unverified_claims) ||
    !Array.isArray(obj.explanatory_inferences) ||
    !Array.isArray(obj.rejected_claims) ||
    !Array.isArray(obj.citations) ||
    !Array.isArray(obj.safety_warnings) ||
    !Array.isArray(obj.blocking_safety_rules)
  ) {
    return false;
  }
  if (obj.is_safe_proof !== false) {
    return false;
  }
  return true;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const baseUrl = getApiBaseUrl();
  const controller = new AbortController();
  const timeoutId = globalThis.setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);

  try {
    const response = await fetch(`${baseUrl}/api/v1/health`, {
      method: "GET",
      headers: { Accept: "application/json" },
      signal: controller.signal,
    });

    if (!response.ok) {
      let message = `Backend returned HTTP ${response.status}`;
      try {
        const errBody = (await response.json()) as Partial<ApiErrorResponse>;
        if (typeof errBody.detail === "string" && errBody.detail.length > 0) {
          message = `${message}: ${errBody.detail}`;
        }
      } catch {
        // Ignore JSON parse error on non-JSON error responses.
      }
      throw new ApiClientError(message, response.status);
    }

    const data = (await response.json()) as HealthResponse;
    if (
      typeof data?.app_name !== "string" ||
      typeof data?.status !== "string" ||
      typeof data?.version !== "string" ||
      typeof data?.environment !== "string"
    ) {
      throw new ApiClientError("Invalid health response format received from backend.");
    }

    return data;
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiClientError(
        "Backend request timed out. Please verify the API server is running."
      );
    }
    throw new ApiClientError(
      "Backend unreachable. Ensure the FastAPI server is running at " + baseUrl
    );
  } finally {
    globalThis.clearTimeout(timeoutId);
  }
}

export async function submitVidyarthiQuestion(
  request: VidyarthiQaRequest,
  fetchFn: typeof fetch = fetch
): Promise<G6ComposedResponse> {
  const validation = validateVidyarthiQuestion(request.query);
  if (!validation.valid) {
    throw new ApiClientError(validation.error, 422);
  }

  const baseUrl = getApiBaseUrl();
  const controller = new AbortController();
  const timeoutId = globalThis.setTimeout(() => controller.abort(), QA_TIMEOUT_MS);

  const safePayload: VidyarthiQaRequest = {
    query: validation.query,
    intent: request.intent,
    retrieval_limit: request.retrieval_limit,
    ...(request.evidence_tiers && request.evidence_tiers.length > 0
      ? { evidence_tiers: request.evidence_tiers }
      : {}),
  };

  try {
    const response = await fetchFn(`${baseUrl}/api/v1/vidyarthi/qa`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(safePayload),
      signal: controller.signal,
    });

    if (!response.ok) {
      if (response.status === 422) {
        throw new ApiClientError(
          "Your question could not be validated. Please check the length and formatting.",
          422
        );
      }
      if (response.status === 503) {
        throw new ApiClientError(
          "The Vidyarthi QA service or required clinical safety configuration is currently unavailable.",
          503
        );
      }
      if (response.status >= 500) {
        throw new ApiClientError(
          "The server encountered an unexpected error while processing your request.",
          response.status
        );
      }
      throw new ApiClientError(
        `Request could not be completed (HTTP ${response.status}).`,
        response.status
      );
    }

    let data: unknown;
    try {
      data = await response.json();
    } catch {
      throw new ApiClientError("Unexpected non-JSON response received from backend.");
    }

    if (!isValidG6Response(data)) {
      throw new ApiClientError("Unexpected response format received from the QA pipeline.");
    }

    return data;
  } catch (err) {
    if (err instanceof ApiClientError) {
      throw err;
    }
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new ApiClientError(
        "The QA request timed out. Please try again when the backend is ready."
      );
    }
    throw new ApiClientError(
      "Unable to reach the AyurPramana backend. Please verify the API server is running."
    );
  } finally {
    globalThis.clearTimeout(timeoutId);
  }
}
