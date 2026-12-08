"use client";

import type { RefObject } from "react";
import { KeyRound, Menu, ShieldQuestion, Zap } from "lucide-react";
import { useBackendHealth, useSessionState } from "@/lib/api/hooks";
import { useStudioStore } from "@/stores/studio-store";
import { HealthPopover } from "@/components/layout/HealthPopover";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface TopStatusBarProps {
  pageTitle: string;
  pageSubtitle: string;
  onOpenMobileNav: () => void;
  mobileNavTriggerRef: RefObject<HTMLButtonElement | null>;
}

export function TopStatusBar({
  pageTitle,
  pageSubtitle,
  onOpenMobileNav,
  mobileNavTriggerRef,
}: TopStatusBarProps) {
  const healthQuery = useBackendHealth();
  const sessionQuery = useSessionState();
  const rateLimit = useStudioStore((s) => s.rateLimit);
  const setSessionDialogOpen = useStudioStore((s) => s.setSessionDialogOpen);

  const session = sessionQuery.data;
  const status = session?.verification_status ?? "none";
  const principalLabel =
    status === "unverified"
      ? `Cookie: ${session?.unverified_claims?.sub ?? "Present (Unverified)"}`
      : status === "expired"
        ? "Cookie Expired"
        : session?.auth_mode_hint && session.auth_mode_hint !== "unknown"
          ? `Mode: ${session.auth_mode_hint}`
          : "No Cookie Token";

  return (
    <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-2 sm:gap-3 border-b border-slate-400/15 bg-[#090B0F]/90 px-3 sm:px-4 backdrop-blur-md">
      <div className="flex min-w-0 items-center gap-2 sm:gap-3">
        <button
          ref={mobileNavTriggerRef}
          type="button"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-400/20 bg-[#161B24] text-[#CBD5E1] hover:bg-[#1E2532] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60 md:hidden"
        >
          <Menu className="h-4 w-4" />
        </button>

        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <h1 className="truncate text-sm font-semibold tracking-tight text-[#F1F5F9]">
              {pageTitle}
            </h1>
            {healthQuery.data?.app_name ? (
              <Badge variant="cyan" className="hidden xl:inline-flex font-mono-tabular">
                {healthQuery.data.app_name}
              </Badge>
            ) : null}
          </div>
          <p className="hidden truncate text-[11px] text-[#94A3B8] sm:block">{pageSubtitle}</p>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
        {/* Live rate limit headroom badge (shown once headers arrive) */}
        {rateLimit && rateLimit.remaining !== null ? (
          <div
            title="Captured from X-RateLimit-Remaining / X-RateLimit-Limit"
            className="hidden lg:flex items-center gap-1.5 rounded-lg border border-slate-400/15 bg-[#161B24] px-2.5 py-1 text-[11px] font-mono-tabular text-[#94A3B8]"
          >
            <Zap className="h-3 w-3 text-[#38BDF8]" />
            <span>
              Quota {rateLimit.remaining}
              {rateLimit.limit !== null ? `/${rateLimit.limit}` : ""}
            </span>
          </div>
        ) : null}

        {/* Auth session trigger */}
        <Button
          type="button"
          variant="secondary"
          size="sm"
          onClick={() => setSessionDialogOpen(true)}
          aria-label="Open operator session and access dialog"
        >
          {status === "unverified" ? (
            <ShieldQuestion className="h-3.5 w-3.5 text-[#38BDF8]" />
          ) : (
            <KeyRound className="h-3.5 w-3.5 text-[#94A3B8]" />
          )}
          <span className="max-w-[150px] truncate font-mono-tabular">{principalLabel}</span>
          {status === "unverified" && session?.unverified_claims?.tenant_id ? (
            <span className="hidden sm:inline rounded bg-[#0F131A] px-1.5 py-0.5 font-mono-tabular text-[10px] text-[#64748B]">
              {session.unverified_claims.tenant_id}
            </span>
          ) : null}
        </Button>

        {/* Health popover */}
        <HealthPopover
          health={healthQuery.data}
          isLoading={healthQuery.isLoading}
          isFetching={healthQuery.isFetching}
          error={healthQuery.error}
          onRefresh={() => void healthQuery.refetch()}
        />
      </div>
    </header>
  );
}
