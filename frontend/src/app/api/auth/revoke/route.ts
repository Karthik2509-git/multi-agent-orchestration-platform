import { NextRequest, NextResponse } from "next/server";

import {
  forwardUpstreamResponse,
  getAuthCookieName,
  getFastApiBaseUrl,
  isTimeoutError,
  shouldUseSecureCookie,
  validateSameOrigin,
} from "@/lib/server/bff";

export async function POST(request: NextRequest) {
  if (!validateSameOrigin(request)) {
    return NextResponse.json({ detail: "Cross-origin revocation blocked." }, { status: 403 });
  }

  const cookieName = getAuthCookieName();
  const cookieToken = request.cookies.get(cookieName)?.value?.trim();

  const headers = new Headers();
  const incomingAuth = request.headers.get("authorization");
  if (incomingAuth) {
    headers.set("authorization", incomingAuth);
  } else if (cookieToken) {
    headers.set("authorization", `Bearer ${cookieToken}`);
  }

  let bodyText: string | undefined;
  try {
    const raw = await request.text();
    if (raw.trim()) {
      bodyText = raw;
      headers.set("content-type", "application/json");
    }
  } catch {
    bodyText = undefined;
  }

  let upstreamUrl: string;
  try {
    upstreamUrl = `${getFastApiBaseUrl()}/api/v1/auth/revoke`;
  } catch {
    return NextResponse.json({ detail: "Invalid backend URL configuration." }, { status: 500 });
  }

  try {
    const upstreamRes = await fetch(upstreamUrl, {
      method: "POST",
      headers,
      body: bodyText,
      signal: AbortSignal.timeout(10_000),
    });

    const res = await forwardUpstreamResponse(upstreamRes);

    let targetingSpecificJti = false;
    if (bodyText) {
      try {
        const parsedBody = JSON.parse(bodyText) as Record<string, unknown>;
        targetingSpecificJti =
          typeof parsedBody.jti === "string" && parsedBody.jti.trim().length > 0;
      } catch {
        targetingSpecificJti = false;
      }
    }

    // Clear the HTTPOnly cookie locally whenever self-revocation succeeds or token is already rejected
    if (upstreamRes.ok || upstreamRes.status === 401) {
      if (!targetingSpecificJti || upstreamRes.status === 401) {
        res.cookies.set({
          name: cookieName,
          value: "",
          httpOnly: true,
          sameSite: "lax",
          path: "/",
          maxAge: 0,
          secure: shouldUseSecureCookie(request),
        });
      }
    }
    return res;
  } catch (err) {
    if (isTimeoutError(err)) {
      return NextResponse.json(
        { detail: "Upstream token revocation timed out." },
        { status: 504 },
      );
    }
    return NextResponse.json(
      { detail: "Upstream revocation endpoint unavailable." },
      { status: 502 },
    );
  }
}
