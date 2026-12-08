import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/components/providers/Providers";
import { StudioShell } from "@/components/layout/StudioShell";
import { RouteShellFrame } from "@/components/layout/WorkspaceShellFrame";
import { useStudioStore } from "@/stores/studio-store";

vi.mock("next/navigation", () => ({
  usePathname: () => "/workspace",
}));

describe("StudioShell, HealthPopover, and unverified SessionAccessDialog", () => {
  beforeEach(() => {
    useStudioStore.setState({
      sidebarCollapsed: false,
      sessionDialogOpen: false,
      rateLimit: null,
      traces: [],
    });
    vi.restoreAllMocks();
  });

  it("renders navigation, closes HealthPopover on Escape, and clearly marks cookie claims unverified", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url.includes("/api/proxy/v1/health")) {
        return new Response(
          JSON.stringify({
            status: "healthy",
            app_name: "Multi-Agent Orchestration Platform",
            version: "1.0.0",
            environment: "development",
            dependencies: {
              checkpointer: "ok (memory)",
              llm_provider: "ok (mock)",
            },
            timestamp: "2026-11-27T10:20:00Z",
          }),
          {
            status: 200,
            headers: {
              "content-type": "application/json",
              "x-execution-id": "exec-health-1",
              "x-ratelimit-limit": "120",
              "x-ratelimit-remaining": "119",
            },
          },
        );
      }

      if (url.includes("/api/auth/session")) {
        return new Response(
          JSON.stringify({
            authenticated: false,
            has_token: true,
            verification_status: "unverified",
            dev_binding_enabled: false,
            auth_mode_hint: "jwt",
            cookie_name: "orch_access_token",
            unverified_claims: {
              sub: "claimed-op",
              tenant_id: "tenant-1",
              roles: ["operator"],
              is_admin: false,
              exp: 1999999999,
              iss: "https://issuer.local",
              jti_present: true,
            },
          }),
          {
            status: 200,
            headers: { "content-type": "application/json" },
          },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <StudioShell>
          <RouteShellFrame
            eyebrow="Command Workspace"
            title="Multi-Agent Execution"
            summary="Shell verification"
            targetIncrement="Increment 2 Ready"
            plannedEndpoints={["POST /api/v1/orchestration/run"]}
          />
        </StudioShell>
      </Providers>,
    );

    expect(screen.getByRole("link", { name: /Command Workspace/i })).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Backend health status: Healthy/i })).toBeInTheDocument();
    });

    // HealthPopover opens and closes on Escape while restoring focus
    const healthBtn = screen.getByRole("button", { name: /Backend health status: Healthy/i });
    fireEvent.click(healthBtn);
    expect(screen.getByRole("dialog", { name: /Backend readiness and dependency details/i })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: /Backend readiness and dependency details/i })).not.toBeInTheDocument();
    expect(document.activeElement).toBe(healthBtn);

    // Mobile drawer opens and closes cleanly on Escape
    const mobileBtn = screen.getByRole("button", { name: /Open navigation menu/i });
    fireEvent.click(mobileBtn);
    expect(screen.getByRole("dialog", { name: /Mobile navigation/i })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: /Mobile navigation/i })).not.toBeInTheDocument();
    expect(document.activeElement).toBe(mobileBtn);

    // Session dialog shows unverified cookie notice + disabled dev-binding notice
    fireEvent.click(screen.getByRole("button", { name: /Open operator session and access dialog/i }));
    await waitFor(() => {
      expect(screen.getByText(/Cookie Token Present \(Unverified by BFF\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Manual pasted-token binding is disabled/i)).toBeInTheDocument();
  });
});
