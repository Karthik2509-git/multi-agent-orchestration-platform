import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as revokePost } from "@/app/api/auth/revoke/route";
import { DELETE as sessionDelete, GET as sessionGet, POST as sessionPost } from "@/app/api/auth/session/route";
import { GET as proxyGet } from "@/app/api/proxy/[...path]/route";

function buildJwt(claims: Record<string, unknown>): string {
  const header = Buffer.from(JSON.stringify({ alg: "HS256", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(claims)).toString("base64url");
  return `${header}.${payload}.unsigned_test_sig`;
}

describe("BFF route handlers security & error handling", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("rejects arbitrary pasted token binding by default and in production", async () => {
    const validToken = buildJwt({
      sub: "dev-user",
      exp: Math.floor(Date.now() / 1000) + 600,
    });

    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("ALLOW_DEV_TOKEN_BINDING", "false");

    const disabledReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ token: validToken }),
    });
    const disabledRes = await sessionPost(disabledReq);
    expect(disabledRes.status).toBe(403);

    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("ALLOW_DEV_TOKEN_BINDING", "true");
    const prodReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ token: validToken }),
    });
    const prodRes = await sessionPost(prodReq);
    expect(prodRes.status).toBe(403);
  });

  it("rejects expired tokens during dev binding and never reports authenticated: true for unverified cookies", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("ALLOW_DEV_TOKEN_BINDING", "true");

    const expiredJwt = buildJwt({
      sub: "expired-op",
      exp: Math.floor(Date.now() / 1000) - 60,
    });
    const expiredReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ token: expiredJwt }),
    });
    const expiredRes = await sessionPost(expiredReq);
    expect(expiredRes.status).toBe(400);

    const activeJwt = buildJwt({
      sub: "local-op",
      tenant_id: "tenant-1",
      roles: ["operator"],
      jti: "jti-1",
      exp: Math.floor(Date.now() / 1000) + 600,
    });
    const bindReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
        "content-type": "application/json",
      },
      body: JSON.stringify({ token: activeJwt }),
    });
    const bindRes = await sessionPost(bindReq);
    expect(bindRes.status).toBe(200);

    const bindJson = await bindRes.json();
    expect(bindJson.authenticated).toBe(false);
    expect(bindJson.has_token).toBe(true);
    expect(bindJson.verification_status).toBe("unverified");
    expect(bindJson.unverified_claims.sub).toBe("local-op");

    const getReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "GET",
      headers: {
        cookie: `orch_access_token=${activeJwt}`,
      },
    });
    const getRes = await sessionGet(getReq);
    const getJson = await getRes.json();
    expect(getJson.authenticated).toBe(false);
    expect(getJson.has_token).toBe(true);
    expect(getJson.verification_status).toBe("unverified");
    expect(JSON.stringify(getJson)).not.toContain(activeJwt);

    const delReq = new NextRequest("http://localhost:3000/api/auth/session", {
      method: "DELETE",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
      },
    });
    const delRes = await sessionDelete(delReq);
    expect(delRes.status).toBe(200);
    const delJson = await delRes.json();
    expect(delJson.has_token).toBe(false);
    expect(delJson.verification_status).toBe("none");
  });

  it("maps proxy and revoke upstream timeouts to 504 and handles 204 responses", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new DOMException("Timed out", "TimeoutError"));
    const revokeReq = new NextRequest("http://localhost:3000/api/auth/revoke", {
      method: "POST",
      headers: {
        origin: "http://localhost:3000",
        host: "localhost:3000",
      },
      body: "{}",
    });
    const revokeRes = await revokePost(revokeReq);
    expect(revokeRes.status).toBe(504);

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(null, { status: 204, headers: { "x-trace-id": "tr-204" } }),
    );
    const proxyReq = new NextRequest("http://localhost:3000/api/proxy/v1/health", {
      method: "GET",
    });
    const proxyRes = await proxyGet(proxyReq, {
      params: Promise.resolve({ path: ["v1", "health"] }),
    });
    expect(proxyRes.status).toBe(204);
    expect(proxyRes.headers.get("x-trace-id")).toBe("tr-204");
  });
});
