import { NextRequest, NextResponse } from "next/server";

const SAFE_SEGMENT_RE = /^[A-Za-z0-9._-]+$/;
const NULL_BODY_STATUSES = new Set([101, 204, 205, 304]);

export interface DecodedTokenClaims {
  sub?: string;
  tenant_id?: string;
  roles: string[];
  iss?: string;
  aud?: string | string[];
  exp?: number;
  nbf?: number;
  jti_present: boolean;
}

export function getFastApiBaseUrl(): string {
  const raw = (process.env.FASTAPI_INTERNAL_URL || "http://127.0.0.1:8000").trim();
  const normalized = raw.replace(/\/+$/, "");
  try {
    const parsed = new URL(normalized);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      throw new Error("Unsupported protocol");
    }
    return parsed.origin;
  } catch {
    throw new Error("Invalid FASTAPI_INTERNAL_URL configuration.");
  }
}

export function getAuthCookieName(): string {
  const name = (process.env.AUTH_COOKIE_NAME || "orch_access_token").trim();
  return name || "orch_access_token";
}

/**
 * UI-only authentication mode hint; never falls back to `"dev"` so unconfigured
 * production builds cannot accidentally label themselves as development mode.
 */
export function getStudioAuthHint(): string {
  const hint = (process.env.NEXT_PUBLIC_STUDIO_AUTH_HINT || "").trim().toLowerCase();
  if (hint === "dev" || hint === "jwt" || hint === "oidc") {
    return hint;
  }
  return "unknown";
}

/**
 * Development-only arbitrary pasted-token cookie binding.
 * Disabled by default in all environments and strictly prohibited in production.
 */
export function isDevTokenBindingEnabled(): boolean {
  if (process.env.NODE_ENV === "production") {
    return false;
  }
  return process.env.ALLOW_DEV_TOKEN_BINDING?.trim().toLowerCase() === "true";
}

/**
 * Determine whether the HTTPOnly cookie must carry the `Secure` attribute.
 * Production deployments always require `Secure`; local HTTP development allows `Secure=false`
 * only when running outside production on an `http:` URL.
 */
export function shouldUseSecureCookie(request: NextRequest): boolean {
  if (process.env.NODE_ENV === "production") {
    return true;
  }
  return request.nextUrl.protocol === "https:";
}

export function isMutatingMethod(method: string): boolean {
  return ["POST", "PUT", "PATCH", "DELETE"].includes(method.toUpperCase());
}

const SAFE_HOST_HEADER_RE = /^[A-Za-z0-9.\-[\]:]+$/;

function getAllowedOrigins(request: NextRequest): Set<string> {
  const configured = (process.env.STUDIO_ALLOWED_ORIGINS || "")
    .split(",")
    .map((entry) => entry.trim().toLowerCase())
    .filter(Boolean);

  if (configured.length > 0) {
    return new Set(configured);
  }

  const allowed = new Set<string>();
  const requestHost = request.headers.get("host")?.trim().toLowerCase();
  if (requestHost && SAFE_HOST_HEADER_RE.test(requestHost)) {
    allowed.add(`${request.nextUrl.protocol}//${requestHost}`);
  } else if (request.nextUrl.origin !== "null") {
    allowed.add(request.nextUrl.origin.toLowerCase());
  }

  return allowed;
}

/**
 * Enforce strict same-origin validation on state-changing BFF requests.
 * Rejects cross-site and subdomain same-site requests (`Sec-Fetch-Site`),
 * ignores spoofable `X-Forwarded-*` headers, and requires a valid `Origin` or `Referer`
 * matching the configured `STUDIO_ALLOWED_ORIGINS` or canonical request origin.
 */
export function validateSameOrigin(request: NextRequest): boolean {
  if (!isMutatingMethod(request.method)) {
    return true;
  }

  const fetchSite = request.headers.get("sec-fetch-site")?.trim().toLowerCase();
  if (fetchSite && fetchSite !== "same-origin" && fetchSite !== "none") {
    return false;
  }

  const allowedOrigins = getAllowedOrigins(request);
  if (allowedOrigins.size === 0) {
    return false;
  }

  const origin = request.headers.get("origin");
  if (origin) {
    try {
      const parsedOrigin = new URL(origin);
      return allowedOrigins.has(parsedOrigin.origin.toLowerCase());
    } catch {
      return false;
    }
  }

  const referer = request.headers.get("referer");
  if (referer) {
    try {
      const parsedReferer = new URL(referer);
      return allowedOrigins.has(parsedReferer.origin.toLowerCase());
    } catch {
      return false;
    }
  }

  // Reject mutating BFF requests that carry neither Origin nor Referer
  return false;
}

/**
 * Restrict BFF proxy paths strictly to FastAPI '/health' or '/api/v1/*' paths.
 * Blocks path traversal ('..'), percent-encoded slashes, or SSRF scheme injection.
 */
export function buildUpstreamPath(segments: string[]): string | null {
  if (!segments.length) {
    return null;
  }
  const cleaned: string[] = [];
  for (const raw of segments) {
    const seg = raw.trim();
    if (!seg || seg === "." || seg === ".." || !SAFE_SEGMENT_RE.test(seg)) {
      return null;
    }
    cleaned.push(seg);
  }
  if (cleaned.length === 1 && cleaned[0] === "health") {
    return "/health";
  }
  if (cleaned[0] === "v1" && cleaned.length >= 2) {
    return `/api/${cleaned.join("/")}`;
  }
  return null;
}

/**
 * Decode non-secret JWT payload claims solely for unverified preview UI context.
 * Does NOT verify signatures or establish authentication; FastAPI validates every API call.
 */
export function decodeNonSensitiveClaims(token: string): DecodedTokenClaims | null {
  const parts = token.trim().split(".");
  if (parts.length !== 3 || parts.some((p) => !p.length)) {
    return null;
  }
  try {
    const payloadB64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = payloadB64.padEnd(Math.ceil(payloadB64.length / 4) * 4, "=");
    const json = Buffer.from(padded, "base64").toString("utf-8");
    const parsed = JSON.parse(json) as Record<string, unknown>;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }
    const rolesRaw = Array.isArray(parsed.roles)
      ? parsed.roles.map((r) => String(r).trim().toLowerCase()).filter(Boolean)
      : typeof parsed.role === "string"
        ? [parsed.role.trim().toLowerCase()]
        : [];

    return {
      sub: typeof parsed.sub === "string" ? parsed.sub : undefined,
      tenant_id:
        typeof parsed.tenant_id === "string"
          ? parsed.tenant_id
          : typeof parsed.org_id === "string"
            ? parsed.org_id
            : undefined,
      roles: Array.from(new Set(rolesRaw)),
      iss: typeof parsed.iss === "string" ? parsed.iss : undefined,
      aud:
        typeof parsed.aud === "string" || Array.isArray(parsed.aud)
          ? (parsed.aud as string | string[])
          : undefined,
      exp: typeof parsed.exp === "number" && Number.isFinite(parsed.exp) ? parsed.exp : undefined,
      nbf: typeof parsed.nbf === "number" && Number.isFinite(parsed.nbf) ? parsed.nbf : undefined,
      jti_present: typeof parsed.jti === "string" && parsed.jti.trim().length > 0,
    };
  } catch {
    return null;
  }
}

export const FORWARDED_RESPONSE_HEADERS = [
  "content-type",
  "x-execution-id",
  "x-trace-id",
  "x-ratelimit-limit",
  "x-ratelimit-remaining",
  "x-ratelimit-reset",
  "retry-after",
] as const;

export function isTimeoutError(err: unknown): boolean {
  return (
    (err instanceof DOMException && (err.name === "TimeoutError" || err.name === "AbortError")) ||
    (err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError"))
  );
}

/**
 * Forward FastAPI upstream status, safe headers, and body while handling
 * null-body statuses (101, 204, 205, 304) and empty payloads without throwing.
 */
export async function forwardUpstreamResponse(upstreamRes: Response): Promise<NextResponse> {
  const headers = new Headers();
  for (const h of FORWARDED_RESPONSE_HEADERS) {
    const val = upstreamRes.headers.get(h);
    if (val) {
      headers.set(h, val);
    }
  }

  if (NULL_BODY_STATUSES.has(upstreamRes.status)) {
    return new NextResponse(null, { status: upstreamRes.status, headers });
  }

  const payload = await upstreamRes.arrayBuffer();
  if (payload.byteLength === 0) {
    return new NextResponse(null, { status: upstreamRes.status, headers });
  }

  if (!headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  return new NextResponse(payload, { status: upstreamRes.status, headers });
}
