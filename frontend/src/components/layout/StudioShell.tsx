"use client";

import { useCallback, useRef, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { StudioSidebar, STUDIO_NAV_ITEMS } from "@/components/layout/StudioSidebar";
import { TopStatusBar } from "@/components/layout/TopStatusBar";
import { SessionAccessDialog } from "@/components/layout/SessionAccessDialog";
import { useStudioStore } from "@/stores/studio-store";

export function StudioShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const mobileNavTriggerRef = useRef<HTMLButtonElement>(null);
  const sessionDialogOpen = useStudioStore((s) => s.sessionDialogOpen);
  const setSessionDialogOpen = useStudioStore((s) => s.setSessionDialogOpen);

  const handleCloseMobileNav = useCallback(() => setMobileNavOpen(false), []);

  const currentNav =
    STUDIO_NAV_ITEMS.find(
      (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
    ) ?? STUDIO_NAV_ITEMS[0];

  return (
    <div className="flex min-h-screen bg-[#090B0F] text-[#F1F5F9]">
      <StudioSidebar
        mobileOpen={mobileNavOpen}
        onCloseMobile={handleCloseMobileNav}
        mobileTriggerRef={mobileNavTriggerRef}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <TopStatusBar
          pageTitle={currentNav.label}
          pageSubtitle={currentNav.description}
          onOpenMobileNav={() => setMobileNavOpen(true)}
          mobileNavTriggerRef={mobileNavTriggerRef}
        />

        <main className="studio-grid-bg flex-1 overflow-x-hidden px-4 py-5 sm:px-6 lg:px-8">
          <div className="mx-auto w-full max-w-[1440px]">{children}</div>
        </main>
      </div>

      <SessionAccessDialog open={sessionDialogOpen} onOpenChange={setSessionDialogOpen} />
    </div>
  );
}
