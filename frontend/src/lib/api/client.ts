import type { z } from "zod";
import { useStudioStore, type CapturedHttpTrace, type RateLimitSnapshot } from "@/stores/studio-store";

export interface ApiCallTelemetry {
  status: number;
  durationMs: number;
  executionId: string | null;
  traceId: string | null;
  rateLimit: RateLimitSnapshot | null;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly detail: string;
  readonly executionId: string | null;
  readonly traceId: string | null;
  readonly retryAfterSeconds: number | null;

  constructor(options: {
    message: string;
    status: number;
    detail: string;
    executionId?: string | null;
    traceId?: string | null;
    retryAfterSeconds?: number | null;
  }) {
    super(options.message);
    this.name = "ApiClientError";
    this.status = options.status;
    this.detail = options.detail;
    this.executionId = options.executionId ?? null;
    this.traceId = options.traceId ?? null;
    this.retryAfterSeconds = options.retryAfterSeconds ?? null;
  }
}

function parseOptionalInt(value: string | null): number | null {
  if (!value) {
    return null;
  }
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) ? parsed : null;
}

export function extractTelemetryHeaders(
  headers: Headers,
  status: number,
  durationMs: number,
): ApiCallTelemetry {
  const executionId = headers.get("x-execution-id");
  const traceId = headers.get("x-trace-id");
  const limit = parseOptionalInt(headers.get("x-ratelimit-limit"));
  const remaining = parseOptionalInt(headers.get("x-ratelimit-remaining"));
  const resetEpochSeconds = parseOptionalInt(headers.get("x-ratelimit-reset"));
  const retryAfterSeconds = parseOptionalInt(headers.get("retry-after"));

  const rateLimit =
    limit !== null || remaining !== null || resetEpochSeconds !== null || retryAfterSeconds !== null
      ? {
          limit,
          remaining,
          resetEpochSeconds,
          retryAfterSeconds,
          updatedAt: new Date().toISOString(),
        }
      : null;

  return {
    status,
    durationMs,
    executionId,
    traceId,
    rateLimit,
  };
}

function createTraceId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `trace-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

const SENSITIVE_KEY_RE = /(token|secret|password|authorization|api_key|apikey|cookie)/i;

function summarizeRequestBody(body: unknown): string | null {
  if (body === undefined || body === null) {
    return null;
  }
  if (typeof FormData !== "undefined" && body instanceof FormData) {
    const entries: string[] = [];
    body.forEach((val, key) => {
      if (val instanceof File) {
        entries.push(`${key}=File(${val.name}, ${val.size}B)`);
      } else {
        entries.push(SENSITIVE_KEY_RE.test(key) ? `${key}=[REDACTED]` : `${key}=string`);
      }
    });
    return entries.length > 0 ? `multipart/form-data (${entries.join(", ")})` : "multipart/form-data";
  }
  if (typeof body === "object" && !Array.isArray(body)) {
    const keys = Object.keys(body as Record<string, unknown>).map((k) =>
      SENSITIVE_KEY_RE.test(k) ? `${k}[redacted]` : k,
    );
    return `application/json (keys: ${keys.join(", ") || "empty"})`;
  }
  return "application/json";
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
    body?: unknown;
    schema: z.ZodType<T>;
    headers?: Record<string, string>;
    signal?: AbortSignal;
  },
): Promise<{ data: T; telemetry: ApiCallTelemetry }> {
  const method = options.method ?? "GET";
  const startedAtMs = typeof performance !== "undefined" ? performance.now() : Date.now();
  const startedAtIso = new Date().toISOString();
  const isMultipart = typeof FormData !== "undefined" && options.body instanceof FormData;
  const requestSummary = summarizeRequestBody(options.body);

  const requestHeaders = new Headers(options.headers);
  requestHeaders.set("Accept", "application/json");
  if (options.body !== undefined && !isMultipart && method !== "GET") {
    requestHeaders.set("Content-Type", "application/json");
  }

  let fetchBody: BodyInit | undefined;
  if (options.body !== undefined && method !== "GET") {
    fetchBody = isMultipart ? (options.body as FormData) : JSON.stringify(options.body);
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: requestHeaders,
      body: fetchBody,
      credentials: "same-origin",
      cache: "no-store",
      signal: options.signal,
    });
  } catch (err) {
    const durationMs = Math.max(
      0,
      Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAtMs),
    );
    const completedAtIso = new Date().toISOString();
    const message = err instanceof Error ? err.message : "Network request failed";
    useStudioStore.getState().recordTrace({
      id: createTraceId(),
      method,
      path,
      status: 0,
      ok: false,
      durationMs,
      executionId: null,
      traceId: null,
      rateLimitLimit: null,
      rateLimitRemaining: null,
      rateLimitReset: null,
      retryAfterSeconds: null,
      timestamp: startedAtIso,
      startedAt: startedAtIso,
      completedAt: completedAtIso,
      requestSummary,
      responseContentType: null,
      errorMessage: message,
    });
    throw new ApiClientError({
      message,
      status: 0,
      detail: message,
    });
  }

  const durationMs = Math.max(
    0,
    Math.round((typeof performance !== "undefined" ? performance.now() : Date.now()) - startedAtMs),
  );
  const completedAtIso = new Date().toISOString();
  const telemetry = extractTelemetryHeaders(response.headers, response.status, durationMs);
  if (telemetry.rateLimit) {
    useStudioStore.getState().updateRateLimit(telemetry.rateLimit);
  }

  let rawPayload: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    rawPayload = await response.json().catch(() => null);
  } else {
    const text = await response.text().catch(() => "");
    rawPayload = text.length > 0 ? { detail: text } : null;
  }

  if (!response.ok) {
    const detail =
      rawPayload &&
      typeof rawPayload === "object" &&
      "detail" in rawPayload &&
      typeof rawPayload.detail === "string"
        ? rawPayload.detail
        : rawPayload &&
            typeof rawPayload === "object" &&
            "error" in rawPayload &&
            typeof rawPayload.error === "string"
          ? rawPayload.error
          : `Request failed with HTTP ${response.status}`;

    const errorTrace: CapturedHttpTrace = {
      id: createTraceId(),
      method,
      path,
      status: response.status,
      ok: false,
      durationMs,
      executionId: telemetry.executionId,
      traceId: telemetry.traceId,
      rateLimitLimit: telemetry.rateLimit?.limit ?? null,
      rateLimitRemaining: telemetry.rateLimit?.remaining ?? null,
      rateLimitReset: telemetry.rateLimit?.resetEpochSeconds ?? null,
      retryAfterSeconds: telemetry.rateLimit?.retryAfterSeconds ?? null,
      timestamp: startedAtIso,
      startedAt: startedAtIso,
      completedAt: completedAtIso,
      requestSummary,
      responseContentType: contentType || null,
      errorMessage: detail,
    };
    useStudioStore.getState().recordTrace(errorTrace);

    throw new ApiClientError({
      message: detail,
      status: response.status,
      detail,
      executionId: telemetry.executionId,
      traceId: telemetry.traceId,
      retryAfterSeconds: telemetry.rateLimit?.retryAfterSeconds ?? null,
    });
  }

  const parsed = options.schema.safeParse(rawPayload);
  if (!parsed.success) {
    const detail = `Response validation failed: ${parsed.error.issues[0]?.message ?? "Schema mismatch"}`;
    useStudioStore.getState().recordTrace({
      id: createTraceId(),
      method,
      path,
      status: response.status,
      ok: false,
      durationMs,
      executionId: telemetry.executionId,
      traceId: telemetry.traceId,
      rateLimitLimit: telemetry.rateLimit?.limit ?? null,
      rateLimitRemaining: telemetry.rateLimit?.remaining ?? null,
      rateLimitReset: telemetry.rateLimit?.resetEpochSeconds ?? null,
      retryAfterSeconds: telemetry.rateLimit?.retryAfterSeconds ?? null,
      timestamp: startedAtIso,
      startedAt: startedAtIso,
      completedAt: completedAtIso,
      requestSummary,
      responseContentType: contentType || null,
      errorMessage: detail,
    });
    throw new ApiClientError({
      message: detail,
      status: response.status,
      detail,
      executionId: telemetry.executionId,
      traceId: telemetry.traceId,
    });
  }

  useStudioStore.getState().recordTrace({
    id: createTraceId(),
    method,
    path,
    status: response.status,
    ok: true,
    durationMs,
    executionId: telemetry.executionId,
    traceId: telemetry.traceId,
    rateLimitLimit: telemetry.rateLimit?.limit ?? null,
    rateLimitRemaining: telemetry.rateLimit?.remaining ?? null,
    rateLimitReset: telemetry.rateLimit?.resetEpochSeconds ?? null,
    retryAfterSeconds: telemetry.rateLimit?.retryAfterSeconds ?? null,
    timestamp: startedAtIso,
    startedAt: startedAtIso,
    completedAt: completedAtIso,
    requestSummary,
    responseContentType: contentType || null,
  });

  return { data: parsed.data, telemetry };
}
