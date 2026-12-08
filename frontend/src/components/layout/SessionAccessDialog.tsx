"use client";

import { useState, type FormEvent } from "react";
import { KeyRound, LockKeyhole, LogOut, ShieldAlert, ShieldQuestion } from "lucide-react";
import {
  useBindSessionToken,
  useClearSessionCookie,
  useRevokeSessionToken,
  useSessionState,
} from "@/lib/api/hooks";
import { ApiClientError } from "@/lib/api/client";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface SessionAccessDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function SessionAccessDialog({ open, onOpenChange }: SessionAccessDialogProps) {
  const [tokenInput, setTokenInput] = useState("");
  const [feedback, setFeedback] = useState<{ tone: "cyan" | "emerald" | "crimson"; message: string } | null>(
    null,
  );

  const sessionQuery = useSessionState();
  const bindMutation = useBindSessionToken();
  const clearMutation = useClearSessionCookie();
  const revokeMutation = useRevokeSessionToken();

  const session = sessionQuery.data;
  const hasToken = Boolean(session?.has_token);
  const status = session?.verification_status ?? "none";
  const claims = session?.unverified_claims ?? null;
  const devBindingEnabled = Boolean(session?.dev_binding_enabled);

  async function handleBindToken(e: FormEvent) {
    e.preventDefault();
    setFeedback(null);
    const trimmed = tokenInput.trim();
    if (!trimmed) {
      setFeedback({ tone: "crimson", message: "Paste a JWT bearer token first." });
      return;
    }

    try {
      await bindMutation.mutateAsync({ token: trimmed });
      setTokenInput("");
      setFeedback({
        tone: "cyan",
        message:
          "Token stored inside HTTPOnly BFF cookie (unverified by BFF). FastAPI validates signature, expiry, revocation, and RBAC on every protected request.",
      });
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.detail : "Failed to bind session cookie.";
      setFeedback({ tone: "crimson", message: msg });
    }
  }

  async function handleClearCookie() {
    setFeedback(null);
    try {
      await clearMutation.mutateAsync();
      setFeedback({ tone: "emerald", message: "Local HTTPOnly session cookie cleared." });
    } catch (err) {
      const msg = err instanceof ApiClientError ? err.detail : "Failed to clear session cookie.";
      setFeedback({ tone: "crimson", message: msg });
    }
  }

  async function handleRevokeSession() {
    setFeedback(null);
    try {
      const res = await revokeMutation.mutateAsync({});
      setFeedback({
        tone: "emerald",
        message: `Token revoked upstream (TTL ${res.ttl_seconds}s) and HTTPOnly cookie cleared.`,
      });
    } catch (err) {
      const msg =
        err instanceof ApiClientError
          ? err.detail
          : "Upstream revocation failed (cookie cleared on BFF if already rejected).";
      setFeedback({ tone: "crimson", message: msg });
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-[#38BDF8]" />
            <DialogTitle>Operator Session & Access Context</DialogTitle>
          </div>
          <DialogDescription>
            FastAPI enforces authentication, JWT signature verification, and RBAC authoritatively on
            every API request. The Next.js BFF holds an HTTPOnly cookie without asserting
            cryptographic validity.
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-4">
          {/* Session cookie status summary */}
          <div className="rounded-lg border border-slate-400/15 bg-[#161B24] p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                {status === "unverified" ? (
                  <ShieldQuestion className="h-4 w-4 text-[#38BDF8]" />
                ) : (
                  <ShieldAlert className="h-4 w-4 text-[#F59E0B]" />
                )}
                <span className="text-sm font-medium text-[#F1F5F9]">
                  {status === "unverified"
                    ? "Cookie Token Present (Unverified by BFF)"
                    : status === "expired"
                      ? "Stored Cookie Token Expired / Malformed"
                      : "No Bearer Cookie Bound"}
                </span>
              </div>
              <Badge variant={status === "unverified" ? "cyan" : status === "expired" ? "crimson" : "amber"}>
                {session?.auth_mode_hint && session.auth_mode_hint !== "unknown"
                  ? `hint: ${session.auth_mode_hint}`
                  : "backend-verified per call"}
              </Badge>
            </div>

            {claims ? (
              <div className="mt-3 space-y-2 border-t border-slate-400/10 pt-3">
                <p className="text-[11px] text-[#94A3B8]">
                  Unverified payload preview decoded for display only — not proof of identity or
                  authorization until validated by FastAPI:
                </p>
                <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-xs">
                  <div>
                    <dt className="text-[#64748B]">Claimed Sub (unverified)</dt>
                    <dd className="font-mono-tabular text-[#F1F5F9]">{claims.sub ?? "unknown"}</dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Claimed Tenant (unverified)</dt>
                    <dd className="font-mono-tabular text-[#F1F5F9]">
                      {claims.tenant_id ?? "default"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Claimed Roles (unverified)</dt>
                    <dd className="font-mono-tabular text-[#F1F5F9]">
                      {claims.roles.length > 0
                        ? claims.roles.join(", ")
                        : claims.is_admin
                          ? "admin"
                          : "none"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[#64748B]">Revocation JTI</dt>
                    <dd className="font-mono-tabular text-[#F1F5F9]">
                      {claims.jti_present ? "Present (revocable)" : "Absent"}
                    </dd>
                  </div>
                </dl>
              </div>
            ) : (
              <p className="mt-2 text-xs text-[#94A3B8]">
                No valid HTTPOnly token cookie is stored. In local{" "}
                <code className="rounded bg-[#0F131A] px-1 py-0.5 font-mono-tabular text-[#CBD5E1]">
                  AUTH_MODE=dev
                </code>
                , FastAPI applies explicit dev bypass on protected routes; in JWT/OIDC environments,
                requests without a verified token fail closed with HTTP 401.
              </p>
            )}
          </div>

          {/* Development-only manual token bind section */}
          {devBindingEnabled ? (
            <form onSubmit={handleBindToken} className="space-y-2.5">
              <label htmlFor="studio-jwt-input" className="block text-xs font-medium text-[#CBD5E1]">
                Bind Local Development Bearer Token (HTTPOnly Cookie)
              </label>
              <textarea
                id="studio-jwt-input"
                rows={3}
                value={tokenInput}
                onChange={(e) => setTokenInput(e.target.value)}
                placeholder="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..."
                className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Button type="submit" disabled={bindMutation.isPending}>
                  {bindMutation.isPending ? "Binding Cookie..." : "Bind Dev Session Cookie"}
                </Button>
              </div>
            </form>
          ) : (
            <div className="flex items-start gap-2.5 rounded-lg border border-slate-400/15 bg-[#090B0F] p-3 text-xs text-[#94A3B8]">
              <LockKeyhole className="mt-0.5 h-4 w-4 shrink-0 text-[#64748B]" />
              <div>
                <p className="font-medium text-[#CBD5E1]">
                  Manual pasted-token binding is disabled
                </p>
                <p className="mt-0.5">
                  Arbitrary JWT pasting via BFF is prohibited in production and disabled by default
                  elsewhere unless{" "}
                  <code className="rounded bg-[#161B24] px-1 py-0.5 font-mono-tabular text-[#CBD5E1]">
                    ALLOW_DEV_TOKEN_BINDING=true
                  </code>{" "}
                  is explicitly enabled in non-production.
                </p>
              </div>
            </div>
          )}

          {/* Cookie cleanup & upstream revocation actions */}
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-400/15 pt-3">
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={handleClearCookie}
              disabled={!hasToken || clearMutation.isPending}
            >
              Clear Cookie
            </Button>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              onClick={handleRevokeSession}
              disabled={!hasToken || revokeMutation.isPending}
            >
              <LogOut className="h-3.5 w-3.5" />
              {revokeMutation.isPending ? "Revoking..." : "Revoke Upstream"}
            </Button>
          </div>

          {feedback ? (
            <p
              role="status"
              className={
                feedback.tone === "emerald"
                  ? "rounded-lg border border-[#22C55E]/30 bg-[#22C55E]/10 px-3 py-2 text-xs text-[#86EFAC]"
                  : feedback.tone === "cyan"
                    ? "rounded-lg border border-[#38BDF8]/30 bg-[#38BDF8]/10 px-3 py-2 text-xs text-[#7DD3FC]"
                    : "rounded-lg border border-[#EF4444]/30 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]"
              }
            >
              {feedback.message}
            </p>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
