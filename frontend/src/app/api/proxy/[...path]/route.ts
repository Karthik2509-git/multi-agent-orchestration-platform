import { NextRequest, NextResponse } from "next/server";

import {
  buildUpstreamPath,
  forwardUpstreamResponse,
  getAuthCookieName,
  getFastApiBaseUrl,
  isTimeoutError,
  validateSameOrigin,
} from "@/lib/server/bff";

type RouteContext = {
  params: Promise<{ path: string[] }>;
};

async function handleProxy(request: NextRequest, context: RouteContext) {
  if (!validateSameOrigin(request)) {
    return NextResponse.json({ detail: "Cross-origin proxy request rejected." }, { status: 403 });
  }

  const { path } = await context.params;
  const upstreamPath = buildUpstreamPath(path);
  if (!upstreamPath) {
    return NextResponse.json({ detail: "Disallowed upstream API path." }, { status: 400 });
  }

  let baseUrl: string;
  try {
    baseUrl = getFastApiBaseUrl();
  } catch {
    return NextResponse.json({ detail: "Invalid backend URL configuration." }, { status: 500 });
  }

  const search = request.nextUrl.search || "";
  const upstreamUrl = `${baseUrl}${upstreamPath}${search}`;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType && request.method !== "GET" && request.method !== "HEAD") {
    headers.set("content-type", contentType);
  }
  const accept = request.headers.get("accept");
  if (accept) {
    headers.set("accept", accept);
  }
  const execId = request.headers.get("x-execution-id");
  if (execId) {
    headers.set("x-execution-id", execId);
  }

  const cookieName = getAuthCookieName();
  const cookieToken = request.cookies.get(cookieName)?.value?.trim();
  const authHeader = request.headers.get("authorization");
  if (authHeader) {
    headers.set("authorization", authHeader);
  } else if (cookieToken) {
    headers.set("authorization", `Bearer ${cookieToken}`);
  }

  const isLongRunning =
    upstreamPath.startsWith("/api/v1/orchestration/") ||
    upstreamPath.startsWith("/api/v1/agent/") ||
    upstreamPath.startsWith("/api/v1/hitl/resume") ||
    upstreamPath.startsWith("/api/v1/knowledge/documents") ||
    upstreamPath.startsWith("/api/v1/knowledge/query") ||
    upstreamPath.startsWith("/api/v1/memory/consolidate");

  const timeoutMs = isLongRunning ? 120_000 : 15_000;

  try {
    const hasBody = request.method !== "GET" && request.method !== "HEAD";
    const upstreamRes = await fetch(upstreamUrl, {
      method: request.method,
      headers,
      body: hasBody ? request.body : undefined,
      // @ts-expect-error Node fetch requires duplex='half' when forwarding a ReadableStream body
      duplex: hasBody ? "half" : undefined,
      signal: AbortSignal.timeout(timeoutMs),
    });

    return await forwardUpstreamResponse(upstreamRes);
  } catch (err) {
    const timedOut = isTimeoutError(err);
    return NextResponse.json(
      {
        detail: timedOut
          ? "Upstream FastAPI request timed out."
          : "Unable to reach FastAPI backend upstream.",
      },
      { status: timedOut ? 504 : 502 },
    );
  }
}

export const GET = handleProxy;
export const POST = handleProxy;
export const PUT = handleProxy;
export const PATCH = handleProxy;
export const DELETE = handleProxy;
