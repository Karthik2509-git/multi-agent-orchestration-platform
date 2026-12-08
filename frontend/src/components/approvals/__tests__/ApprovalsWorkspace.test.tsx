import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/components/providers/Providers";
import { ApprovalsWorkspace } from "@/components/approvals/ApprovalsWorkspace";
import { useStudioStore } from "@/stores/studio-store";

describe("Increment 3 — ApprovalsWorkspace", () => {
  beforeEach(() => {
    useStudioStore.setState({
      sidebarCollapsed: false,
      sessionDialogOpen: false,
      rateLimit: null,
      traces: [],
      activeThreadId: "",
      localThreads: [
        {
          threadId: "thread-paused-101",
          scopeId: "default",
          lastTask: "Pause for review",
          lastStatus: "interrupted",
          source: "orchestration_response",
          updatedAt: "2026-11-28T10:00:00Z",
        },
      ],
    });
    vi.restoreAllMocks();
  });

  it("inspects a pending thread, validates JSON & confirms consequential decisions, and surfaces non-admin replay RBAC error", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/auth/session") {
        return new Response(
          JSON.stringify({
            authenticated: false,
            has_token: true,
            verification_status: "unverified",
            dev_binding_enabled: false,
            auth_mode_hint: "jwt",
            cookie_name: "orch_access_token",
            unverified_claims: {
              sub: "op-1",
              tenant_id: "default",
              roles: ["operator"],
              is_admin: false,
              exp: 1999999999,
              iss: null,
              jti_present: true,
            },
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/hitl/pending/thread-paused-101") {
        return new Response(
          JSON.stringify({
            thread_id: "thread-paused-101",
            has_pending_approval: true,
            request: {
              interrupt_id: "intr-900",
              thread_id: "thread-paused-101",
              action_type: "external_http_call",
              action_details: { url: "https://api.github.com/zen" },
              reason: "Sensitive HTTP tool requires approval",
              context_summary: "Inspecting GitHub Zen endpoint",
              level: "approve_action",
              available_decisions: ["approve", "reject", "modify", "take_over"],
              created_at: "2026-11-28T10:01:00Z",
            },
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/hitl/resume/thread-paused-101" && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}"));
        expect(body.decision).toBe("modify");
        expect(body.modified_action).toEqual({ url: "https://httpbin.org/get" });
        expect(body.interrupt_id).toBe("intr-900");
        return new Response(
          JSON.stringify({
            thread_id: "thread-paused-101",
            status: "completed",
            answer: "Resumed with modified URL.",
            agents_used: ["research"],
            execution_time_seconds: 0.45,
            pending_approval: null,
            metadata: { decision: "modify" },
          }),
          {
            status: 200,
            headers: {
              "content-type": "application/json",
              "x-execution-id": "exec-resume-1",
              "x-trace-id": "trace-resume-1",
            },
          },
        );
      }

      if (url === "/api/proxy/v1/orchestration/replay" && init?.method === "POST") {
        return new Response(
          JSON.stringify({ detail: "Forbidden: missing required permission 'orchestration:replay'." }),
          { status: 403, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <ApprovalsWorkspace />
      </Providers>,
    );

    // Non-admin unverified claim warning is surfaced
    await waitFor(() => {
      expect(screen.getByText(/Unverified token claims in cookie indicate non-admin role/i)).toBeInTheDocument();
    });

    // Empty prompt before selecting a thread
    expect(screen.getByText("No Thread ID Selected")).toBeInTheDocument();

    // Select local session thread pill -> inspects real pending endpoint
    fireEvent.click(screen.getByRole("button", { name: /thread-pause/i }));
    await waitFor(() => {
      expect(screen.getByText("Sensitive HTTP tool requires approval")).toBeInTheDocument();
    });

    // Switch decision to modify -> validate invalid JSON first
    fireEvent.change(screen.getByLabelText("Reviewer Decision"), { target: { value: "modify" } });
    fireEvent.change(screen.getByLabelText("Modified Action Parameters (JSON Object)"), {
      target: { value: "{bad-json" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Review & Submit \(modify\)/i }));
    expect(screen.getByRole("alert")).toHaveTextContent("Modified action parameters must be valid JSON.");

    // Provide valid JSON -> opens confirmation dialog -> confirm dispatches resume
    fireEvent.change(screen.getByLabelText("Modified Action Parameters (JSON Object)"), {
      target: { value: '{"url": "https://httpbin.org/get"}' },
    });
    fireEvent.click(screen.getByRole("button", { name: /Review & Submit \(modify\)/i }));
    expect(screen.getByText("Confirm HITL 'modify' Decision")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm modify" }));

    await waitFor(() => {
      expect(screen.getByText("Resumed with modified URL.")).toBeInTheDocument();
    });

    // Trigger Admin replay as operator -> surfaces authoritative 403 error
    fireEvent.change(screen.getByLabelText("Source Thread ID"), {
      target: { value: "thread-paused-101" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create Execution Fork" }));
    await waitFor(() => {
      expect(screen.getByText(/Replay Rejected \(HTTP 403\)/i)).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it("displays no-pending-approval state cleanly when thread has no active interrupt", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/session") {
        return new Response(
          JSON.stringify({
            authenticated: false,
            has_token: false,
            verification_status: "none",
            dev_binding_enabled: false,
            auth_mode_hint: "dev",
            cookie_name: "orch_access_token",
            unverified_claims: null,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      if (url === "/api/proxy/v1/hitl/pending/thread-clean-1") {
        return new Response(
          JSON.stringify({
            thread_id: "thread-clean-1",
            has_pending_approval: false,
            request: null,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <ApprovalsWorkspace />
      </Providers>,
    );

    fireEvent.change(screen.getByLabelText("Known thread ID to inspect"), {
      target: { value: "thread-clean-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Inspect Thread" }));

    await waitFor(() => {
      expect(screen.getByText("No Pending Approval")).toBeInTheDocument();
    });
  });
});
