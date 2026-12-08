import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";

import {
  decodeNonSensitiveClaims,
  getAuthCookieName,
  getStudioAuthHint,
  isDevTokenBindingEnabled,
  shouldUseSecureCookie,
  validateSameOrigin,
} from "@/lib/server/bff";

const SessionBindSchema = z.object({
  token: z.string().trim().min(10, "JWT token is required."),
});

function buildClearedCookieOptions(request: NextRequest, cookieName: string) {
  return {
    name: cookieName,
    value: "",
    httpOnly: true,
    sameSite: "lax" as const,
    path: "/",
    maxAge: 0,
    secure: shouldUseSecureCookie(request),
  };
}

export async function GET(request: NextRequest) {
  const cookieName = getAuthCookieName();
  const rawToken = request.cookies.get(cookieName)?.value?.trim();
  const authModeHint = getStudioAuthHint();
  const devBindingEnabled = isDevTokenBindingEnabled();

  if (!rawToken) {
    return NextResponse.json({
      authenticated: false,
      has_token: false,
      verification_status: "none",
      dev_binding_enabled: devBindingEnabled,
      auth_mode_hint: authModeHint,
      cookie_name: cookieName,
      unverified_claims: null,
    });
  }

  const claims = decodeNonSensitiveClaims(rawToken);
  if (!claims) {
    return NextResponse.json({
      authenticated: false,
      has_token: true,
      verification_status: "expired",
      dev_binding_enabled: devBindingEnabled,
      auth_mode_hint: authModeHint,
      cookie_name: cookieName,
      unverified_claims: null,
    });
  }

  const nowEpoch = Math.floor(Date.now() / 1000);
  const expired = typeof claims.exp === "number" && claims.exp <= nowEpoch;

  return NextResponse.json({
    authenticated: false,
    has_token: true,
    verification_status: expired ? "expired" : "unverified",
    dev_binding_enabled: devBindingEnabled,
    auth_mode_hint: authModeHint,
    cookie_name: cookieName,
    unverified_claims: {
      sub: claims.sub ?? "unknown",
      tenant_id: claims.tenant_id ?? "default",
      roles: claims.roles,
      is_admin: claims.roles.includes("admin"),
      exp: claims.exp ?? null,
      iss: claims.iss ?? null,
      jti_present: claims.jti_present,
    },
  });
}

export async function POST(request: NextRequest) {
  if (!validateSameOrigin(request)) {
    return NextResponse.json({ detail: "Cross-origin session mutation blocked." }, { status: 403 });
  }

  if (!isDevTokenBindingEnabled()) {
    return NextResponse.json(
      {
        detail:
          "Development pasted-token binding is disabled. Set ALLOW_DEV_TOKEN_BINDING=true in non-production environments to bind a local token.",
      },
      { status: 403 },
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "Invalid JSON payload." }, { status: 400 });
  }

  const parsed = SessionBindSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { detail: parsed.error.issues[0]?.message || "Invalid token payload." },
      { status: 422 },
    );
  }

  const token = parsed.data.token;
  const claims = decodeNonSensitiveClaims(token);
  if (!claims) {
    return NextResponse.json(
      { detail: "Token is not a structurally valid three-part JWT." },
      { status: 400 },
    );
  }

  const nowEpoch = Math.floor(Date.now() / 1000);
  if (typeof claims.exp === "number" && claims.exp <= nowEpoch) {
    return NextResponse.json(
      { detail: "Expired JWT tokens cannot be bound to an active studio session." },
      { status: 400 },
    );
  }
  if (typeof claims.nbf === "number" && claims.nbf > nowEpoch) {
    return NextResponse.json(
      { detail: "Token is not valid yet (`nbf` is in the future)." },
      { status: 400 },
    );
  }

  const cookieName = getAuthCookieName();
  const maxAge =
    typeof claims.exp === "number" && claims.exp > nowEpoch ? claims.exp - nowEpoch : 3600;

  const response = NextResponse.json({
    authenticated: false,
    has_token: true,
    verification_status: "unverified",
    dev_binding_enabled: true,
    auth_mode_hint: getStudioAuthHint(),
    cookie_name: cookieName,
    unverified_claims: {
      sub: claims.sub ?? "unknown",
      tenant_id: claims.tenant_id ?? "default",
      roles: claims.roles,
      is_admin: claims.roles.includes("admin"),
      exp: claims.exp ?? null,
      iss: claims.iss ?? null,
      jti_present: claims.jti_present,
    },
  });

  response.cookies.set({
    name: cookieName,
    value: token,
    httpOnly: true,
    sameSite: "lax",
    path: "/",
    maxAge,
    secure: shouldUseSecureCookie(request),
  });

  return response;
}

export async function DELETE(request: NextRequest) {
  if (!validateSameOrigin(request)) {
    return NextResponse.json({ detail: "Cross-origin session mutation blocked." }, { status: 403 });
  }
  const cookieName = getAuthCookieName();
  const response = NextResponse.json({
    authenticated: false,
    has_token: false,
    verification_status: "none",
    dev_binding_enabled: isDevTokenBindingEnabled(),
    auth_mode_hint: getStudioAuthHint(),
    cookie_name: cookieName,
    unverified_claims: null,
  });
  response.cookies.set(buildClearedCookieOptions(request, cookieName));
  return response;
}
