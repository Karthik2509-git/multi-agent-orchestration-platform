import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  buildUpstreamPath,
  decodeNonSensitiveClaims,
  forwardUpstreamResponse,
  getStudioAuthHint,
  isDevTokenBindingEnabled,
  isMutatingMethod,
  shouldUseSecureCookie,
  validateSameOrigin,
} from "@/lib/server/bff";

function encodeBase64Url(obj: Record<string, unknown>): string {
  return Buffer.from(JSON.stringify(obj), "utf8").toString("base64url");
}

describe("BFF server security helpers", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("allows only FastAPI /health and /v1/* proxy paths and blocks traversal", () => {
    expect(buildUpstreamPath(["health"])).toBe("/health");
    expect(buildUpstreamPath(["v1", "health"])).toBe("/api/v1/health");
    expect(buildUpstreamPath(["v1", "orchestration", "run"])).toBe("/api/v1/orchestration/run");

    expect(buildUpstreamPath([])).toBeNull();
    expect(buildUpstreamPath(["docs"])).toBeNull();
    expect(buildUpstreamPath(["openapi.json"])).toBeNull();
    expect(buildUpstreamPath(["v1", "..", "admin"])).toBeNull();
    expect(buildUpstreamPath(["v1", "a/b"])).toBeNull();
    expect(buildUpstreamPath(["v2", "health"])).toBeNull();
  });

  it("identifies mutating HTTP methods correctly", () => {
    expect(isMutatingMethod("GET")).toBe(false);
    expect(isMutatingMethod("HEAD")).toBe(false);
    expect(isMutatingMethod("OPTIONS")).toBe(false);
    expect(isMutatingMethod("POST")).toBe(true);
    expect(isMutatingMethod("PUT")).toBe(true);
    expect(isMutatingMethod("PATCH")).toBe(true);
    expect(isMutatingMethod("DELETE")).toBe(true);
  });

  it("enforces strict same-origin validation without trusting X-Forwarded-Host or empty origins", () => {
    const validOriginReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "sec-fetch-site": "same-origin",
      },
    });
    expect(validateSameOrigin(validOriginReq)).toBe(true);

    const validRefererReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        referer: "http://localhost:3000/workspace",
        host: "localhost:3000",
      },
    });
    expect(validateSameOrigin(validRefererReq)).toBe(true);

    const crossOriginReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://evil.example",
        host: "localhost:3000",
      },
    });
    expect(validateSameOrigin(crossOriginReq)).toBe(false);

    const crossRefererReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        referer: "https://evil.example/attack.html",
        host: "localhost:3000",
      },
    });
    expect(validateSameOrigin(crossRefererReq)).toBe(false);

    const sameSiteSubdomainReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "sec-fetch-site": "same-site",
      },
    });
    expect(validateSameOrigin(sameSiteSubdomainReq)).toBe(false);

    const spoofedForwardedHostReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://evil.example",
        "x-forwarded-host": "evil.example",
        host: "localhost:3000",
      },
    });
    expect(validateSameOrigin(spoofedForwardedHostReq)).toBe(false);

    const missingOriginAndRefererReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        host: "localhost:3000",
      },
    });
    expect(validateSameOrigin(missingOriginAndRefererReq)).toBe(false);

    const loopbackOriginReq = new NextRequest("http://127.0.0.1:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://127.0.0.1:3000",
        host: "127.0.0.1:3000",
      },
    });
    expect(validateSameOrigin(loopbackOriginReq)).toBe(true);

    vi.stubEnv("STUDIO_ALLOWED_ORIGINS", "https://studio.internal.example");
    const allowlistedOriginReq = new NextRequest("http://127.0.0.1:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "https://studio.internal.example",
        host: "127.0.0.1:3000",
      },
    });
    expect(validateSameOrigin(allowlistedOriginReq)).toBe(true);
  });

  it("decodes non-sensitive JWT claims for display only", () => {
    const header = encodeBase64Url({ alg: "HS256", typ: "JWT" });
    const payload = encodeBase64Url({
      sub: "operator-1",
      tenant_id: "tenant-alpha",
      roles: ["operator", "admin"],
      exp: Math.floor(Date.now() / 1000) + 3600,
      iss: "http://auth.local",
      jti: "jti-12345",
    });
    const fakeJwt = `${header}.${payload}.signature_part`;

    const claims = decodeNonSensitiveClaims(fakeJwt);
    expect(claims).toEqual({
      sub: "operator-1",
      tenant_id: "tenant-alpha",
      roles: ["operator", "admin"],
      aud: undefined,
      exp: expect.any(Number),
      nbf: undefined,
      iss: "http://auth.local",
      jti_present: true,
    });

    expect(decodeNonSensitiveClaims("not-a-jwt")).toBeNull();
  });

  it("enforces Secure cookies in production regardless of spoofed X-Forwarded-Proto", () => {
    vi.stubEnv("NODE_ENV", "production");
    const httpBehindProxy = new NextRequest("http://127.0.0.1:3000/api/auth/session", {
      method: "POST",
      headers: {
        "x-forwarded-proto": "http",
      },
    });
    expect(shouldUseSecureCookie(httpBehindProxy)).toBe(true);

    vi.stubEnv("NODE_ENV", "development");
    const devHttpReq = new NextRequest("http://127.0.0.1:3000/api/auth/session", {
      method: "POST",
      headers: {
        "x-forwarded-proto": "https",
      },
    });
    expect(shouldUseSecureCookie(devHttpReq)).toBe(false);
  });

  it("disables pasted-token dev binding by default and in production, and avoids implicit dev hint", () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("ALLOW_DEV_TOKEN_BINDING", "");
    expect(isDevTokenBindingEnabled()).toBe(false);

    vi.stubEnv("ALLOW_DEV_TOKEN_BINDING", "true");
    expect(isDevTokenBindingEnabled()).toBe(true);

    vi.stubEnv("NODE_ENV", "production");
    expect(isDevTokenBindingEnabled()).toBe(false);

    vi.stubEnv("NEXT_PUBLIC_STUDIO_AUTH_HINT", "");
    expect(getStudioAuthHint()).toBe("unknown");
  });

  it("forwards HTTP 204/304 and empty responses without throwing ArrayBuffer null-body errors", async () => {
    const res204 = await forwardUpstreamResponse(
      new Response(null, {
        status: 204,
        headers: { "x-execution-id": "exec-204" },
      }),
    );
    expect(res204.status).toBe(204);
    expect(res204.headers.get("x-execution-id")).toBe("exec-204");
    expect(res204.headers.get("content-type")).toBeNull();

    const res304 = await forwardUpstreamResponse(new Response(null, { status: 304 }));
    expect(res304.status).toBe(304);

    const resEmpty200 = await forwardUpstreamResponse(new Response("", { status: 200 }));
    expect(resEmpty200.status).toBe(200);
    expect(await resEmpty200.text()).toBe("");
  });
});
