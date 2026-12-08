"use client";

import { useEffect, useRef, type RefObject } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Bot,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Database,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useStudioStore } from "@/stores/studio-store";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

export interface NavItem {
  href: string;
  label: string;
  shortLabel: string;
  description: string;
  icon: typeof Terminal;
  incrementLabel: string;
}

export const STUDIO_NAV_ITEMS: NavItem[] = [
  {
    href: "/workspace",
    label: "Command Workspace",
    shortLabel: "Workspace",
    description: "Multi-agent execution, direct agents & trace replay",
    icon: Terminal,
    incrementLabel: "Studio",
  },
  {
    href: "/approvals",
    label: "HITL Governance",
    shortLabel: "Approvals",
    description: "Known-thread approval inspection, resume & admin replay",
    icon: ShieldCheck,
    incrementLabel: "HITL",
  },
  {
    href: "/knowledge",
    label: "Knowledge & Memory",
    shortLabel: "Knowledge",
    description: "RAG corpus ingestion, retrieval & semantic memory",
    icon: Database,
    incrementLabel: "RAG",
  },
  {
    href: "/capabilities",
    label: "Capabilities",
    shortLabel: "Capabilities",
    description: "LLM provider status, MCP tools & native tool reference",
    icon: Cpu,
    incrementLabel: "Tools",
  },
  {
    href: "/telemetry",
    label: "Runtime Telemetry",
    shortLabel: "Telemetry",
    description: "Client-observed HTTP correlation & rate-limit telemetry",
    icon: Activity,
    incrementLabel: "Client",
  },
];

interface StudioSidebarProps {
  mobileOpen: boolean;
  onCloseMobile: () => void;
  mobileTriggerRef?: RefObject<HTMLButtonElement | null>;
}

export function StudioSidebar({
  mobileOpen,
  onCloseMobile,
  mobileTriggerRef,
}: StudioSidebarProps) {
  const pathname = usePathname();
  const collapsed = useStudioStore((s) => s.sidebarCollapsed);
  const toggleSidebar = useStudioStore((s) => s.toggleSidebar);
  const mobileCloseBtnRef = useRef<HTMLButtonElement>(null);
  const wasMobileOpenRef = useRef(false);

  useEffect(() => {
    if (!mobileOpen) {
      if (wasMobileOpenRef.current) {
        mobileTriggerRef?.current?.focus();
      }
      wasMobileOpenRef.current = false;
      return;
    }

    wasMobileOpenRef.current = true;
    mobileCloseBtnRef.current?.focus();

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseMobile();
      }
    }

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileOpen, onCloseMobile, mobileTriggerRef]);

  const renderLinks = (isCollapsed: boolean) => (
    <nav aria-label="Primary studio navigation" className="flex flex-col gap-1 px-2.5 py-3">
      {STUDIO_NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
        const linkContent = (
          <Link
            key={item.href}
            href={item.href}
            onClick={onCloseMobile}
            aria-current={active ? "page" : undefined}
            className={cn(
              "group relative flex items-center gap-3 rounded-lg px-2.5 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60",
              active
                ? "bg-[#161B24] text-[#F1F5F9] ring-1 ring-[#38BDF8]/30 shadow-[inset_0_1px_0_0_rgba(56,189,248,0.12)]"
                : "text-[#94A3B8] hover:bg-[#161B24]/70 hover:text-[#F1F5F9]",
              isCollapsed && "justify-center px-2",
            )}
          >
            {active ? (
              <span
                aria-hidden="true"
                className="absolute left-0 top-1.5 bottom-1.5 w-0.5 rounded-r bg-[#38BDF8]"
              />
            ) : null}
            <Icon
              className={cn(
                "h-4 w-4 shrink-0 transition-colors",
                active ? "text-[#38BDF8]" : "text-[#64748B] group-hover:text-[#94A3B8]",
              )}
            />
            {!isCollapsed ? (
              <span className="flex flex-1 items-center justify-between gap-2 truncate">
                <span className="truncate">{item.label}</span>
                <span
                  className={cn(
                    "rounded px-1.5 py-0.5 text-[10px] font-mono-tabular uppercase tracking-wider",
                    item.incrementLabel === "Live"
                      ? "bg-[#22C55E]/15 text-[#4ADE80]"
                      : "bg-[#1E2532] text-[#64748B]",
                  )}
                >
                  {item.incrementLabel}
                </span>
              </span>
            ) : null}
          </Link>
        );

        if (isCollapsed) {
          return (
            <Tooltip key={item.href}>
              <TooltipTrigger asChild>{linkContent}</TooltipTrigger>
              <TooltipContent side="right">
                <p className="font-medium">{item.label}</p>
                <p className="text-[11px] text-[#94A3B8]">{item.description}</p>
              </TooltipContent>
            </Tooltip>
          );
        }

        return linkContent;
      })}
    </nav>
  );

  return (
    <>
      {/* Desktop rail */}
      <aside
        className={cn(
          "hidden md:flex md:flex-col md:shrink-0 border-r border-slate-400/15 bg-[#0F131A]/95 backdrop-blur-md transition-[width] duration-200 motion-reduce:transition-none",
          collapsed ? "w-[68px]" : "w-[252px]",
        )}
      >
        <div
          className={cn(
            "flex h-14 items-center border-b border-slate-400/15 px-3",
            collapsed ? "justify-center" : "justify-between",
          )}
        >
          <Link
            href="/workspace"
            className="flex items-center gap-2.5 overflow-hidden rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
          >
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]">
              <Bot className="h-4 w-4" />
            </div>
            {!collapsed ? (
              <div className="min-w-0">
                <p className="truncate text-xs font-semibold tracking-wide text-[#F1F5F9]">
                  AETHER STUDIO
                </p>
                <p className="truncate text-[10px] font-mono-tabular uppercase tracking-widest text-[#64748B]">
                  Ops Control Plane
                </p>
              </div>
            ) : null}
          </Link>
        </div>

        <div className="flex-1 overflow-y-auto">{renderLinks(collapsed)}</div>

        <div className="border-t border-slate-400/15 p-2.5">
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label={collapsed ? "Expand navigation sidebar" : "Collapse navigation sidebar"}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-400/15 bg-[#161B24]/60 px-2.5 py-1.5 text-xs text-[#94A3B8] transition-colors hover:border-slate-400/30 hover:text-[#F1F5F9] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <>
                <ChevronLeft className="h-4 w-4" />
                <span>Collapse rail</span>
              </>
            )}
          </button>
        </div>
      </aside>

      {/* Mobile drawer overlay */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile navigation"
        >
          <div
            className="fixed inset-0 bg-black/70 backdrop-blur-sm"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex w-72 max-w-[85vw] flex-col border-r border-slate-400/20 bg-[#0F131A]">
            <div className="flex h-14 items-center justify-between border-b border-slate-400/15 px-4">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]">
                  <Bot className="h-4 w-4" />
                </div>
                <div>
                  <p className="text-xs font-semibold tracking-wide text-[#F1F5F9]">
                    AETHER STUDIO
                  </p>
                  <p className="text-[10px] font-mono-tabular uppercase tracking-widest text-[#64748B]">
                    Ops Control Plane
                  </p>
                </div>
              </div>
              <button
                ref={mobileCloseBtnRef}
                type="button"
                onClick={onCloseMobile}
                className="rounded-md px-2 py-1 text-xs text-[#94A3B8] hover:bg-[#1E2532] hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60"
              >
                Close
              </button>
            </div>
            <div className="flex-1 overflow-y-auto">{renderLinks(false)}</div>
          </aside>
        </div>
      ) : null}
    </>
  );
}
