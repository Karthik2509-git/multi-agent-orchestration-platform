import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/components/providers/Providers";
import { OrchestrationStudio } from "@/components/workspace/OrchestrationStudio";
import { useStudioStore } from "@/stores/studio-store";

describe("Increment 2 — OrchestrationStudio", () => {
  beforeEach(() => {
    useStudioStore.setState({
      sidebarCollapsed: false,
      sessionDialogOpen: false,
      rateLimit: null,
      traces: [],
      activeThreadId: "",
      localThreads: [],
    });
    vi.restoreAllMocks();
  });

  it("validates composer input, runs orchestration, reconstructs visited graph nodes, and switches local threads", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/orchestration/run" && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}"));
        expect(body.task).toBe("Analyze cloud cost savings");
        expect(body.scope_id).toBe("finance");
        expect(body.require_human_review).toBe(false);

        return new Response(
          JSON.stringify({
            task: "Analyze cloud cost savings",
            answer: "Consolidated findings from Data and Research agents.",
            thread_id: "thread-orch-101",
            agents_used: ["research", "data"],
            status: "completed",
            execution_time_seconds: 1.42,
            memories_used: [{ id: "mem-1", content: "Prior Q3 target" }],
            pending_approval: null,
            metadata: { execution_id: "exec-99" },
          }),
          {
            status: 200,
            headers: {
              "content-type": "application/json",
              "x-execution-id": "exec-99",
              "x-trace-id": "trace-99",
            },
          },
        );
      }

      if (url.includes("/api/proxy/v1/hitl/pending/thread-orch-101")) {
        return new Response(
          JSON.stringify({
            thread_id: "thread-orch-101",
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
        <OrchestrationStudio />
      </Providers>,
    );

    // Validation blocks empty task without calling fetch
    fireEvent.click(screen.getByRole("button", { name: /Run Orchestration/i }));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();

    // Fill composer fields and submit
    fireEvent.change(screen.getByLabelText(/Task Instruction/i), {
      target: { value: "Analyze cloud cost savings" },
    });
    fireEvent.change(screen.getByLabelText(/Memory Scope ID/i), {
      target: { value: "finance" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Run Orchestration/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Consolidated findings from Data and Research agents\./i),
      ).toBeInTheDocument();
    });

    // Graph reconstruction reflects agents_used and discloses API limits
    expect(screen.getAllByText(/Research Agent/i).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/Data Agent/i).length).toBeGreaterThan(0);
    expect(
      screen.getByText(/Intermediate agent outputs, hop ordering, and supervisor routing reasoning/i),
    ).toBeInTheDocument();

    // Thread switcher records thread locally and HITL confirms no pending approval
    expect(screen.getByText(/Local Browser History Only/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText(/has no pending approval/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/X-Execution-ID: exec-99/i)).toBeInTheDocument();

    // Copy correlation headers button copies both correlation headers
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    fireEvent.click(screen.getByRole("button", { name: /Copy HTTP correlation headers/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(
        "X-Execution-ID: exec-99\nX-Trace-ID: trace-99",
      );
    });

    // Manual thread attachment remains accessible and syncs active thread
    fireEvent.change(screen.getByPlaceholderText(/Attach existing thread_id/i), {
      target: { value: "manual-thread-9000" },
    });
    fireEvent.click(screen.getByRole("button", { name: /^Attach$/i }));
    expect(useStudioStore.getState().activeThreadId).toBe("manual-thread-9000");
  });

  it("handles HITL interrupt detection and resumes workflow via real resume contract", async () => {
    let resumed = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/orchestration/run") {
        return new Response(
          JSON.stringify({
            task: "Deploy sensitive action",
            answer: "Workflow paused awaiting approval.",
            thread_id: "thread-hitl-202",
            agents_used: ["code"],
            status: "interrupted",
            execution_time_seconds: 0.45,
            memories_used: [],
            pending_approval: { interrupt_id: "int-55", reason: "Requires human approval" },
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/hitl/pending/thread-hitl-202") {
        return new Response(
          JSON.stringify({
            thread_id: "thread-hitl-202",
            has_pending_approval: !resumed,
            request: resumed
              ? null
              : {
                  interrupt_id: "int-55",
                  thread_id: "thread-hitl-202",
                  action_type: "workflow_execution",
                  action_details: { task: "Deploy sensitive action" },
                  reason: "Explicit human review requested",
                  context_summary: "Code agent finished draft",
                  level: "approve_action",
                  available_decisions: ["approve", "reject", "modify", "take_over"],
                  created_at: "2026-11-27T12:00:00Z",
                },
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/hitl/resume/thread-hitl-202" && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}"));
        expect(body.decision).toBe("approve");
        expect(body.feedback).toBe("Looks safe to execute");
        expect(body.interrupt_id).toBe("int-55");
        resumed = true;
        return new Response(
          JSON.stringify({
            thread_id: "thread-hitl-202",
            status: "completed",
            answer: "Approved and finalized by Final Agent.",
            agents_used: ["code", "final"],
            execution_time_seconds: 0.62,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <OrchestrationStudio />
      </Providers>,
    );

    fireEvent.change(screen.getByLabelText(/Task Instruction/i), {
      target: { value: "Deploy sensitive action" },
    });
    fireEvent.click(screen.getByLabelText(/Require human approval gate/i));
    fireEvent.click(screen.getByRole("button", { name: /Run Orchestration/i }));

    await waitFor(() => {
      expect(screen.getByText(/Explicit human review requested/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText(/Reviewer Feedback/i), {
      target: { value: "Looks safe to execute" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Submit Decision & Resume/i }));

    await waitFor(() => {
      expect(screen.getByText(/Approved and finalized by Final Agent\./i)).toBeInTheDocument();
    });
    expect(screen.getByText(/HITL Resumed/i)).toBeInTheDocument();
  });

  it("supports single-agent execution mode and renders rich tool call traces", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/agent/run") {
        return new Response(
          JSON.stringify({
            task: "Calculate (1000 / 8) + 42",
            answer: "The result is 167.",
            model: "mock-model",
            status: "completed",
            execution_time_seconds: 0.08,
            tool_calls: [
              {
                tool_name: "calculator",
                arguments: { expression: "(1000 / 8) + 42" },
                result: 167,
                success: true,
                error: null,
                duration_ms: 1.45,
              },
            ],
          }),
          {
            status: 200,
            headers: {
              "content-type": "application/json",
              "x-execution-id": "exec-agent-1",
            },
          },
        );
      }

      return new Response(JSON.stringify({ detail: "Unexpected route" }), { status: 404 });
    });

    render(
      <Providers>
        <OrchestrationStudio />
      </Providers>,
    );

    fireEvent.click(screen.getByRole("tab", { name: /Single-Agent Tool Run/i }));
    fireEvent.change(screen.getByLabelText(/Task Instruction/i), {
      target: { value: "Calculate (1000 / 8) + 42" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Run Agent/i }));

    await waitFor(() => {
      expect(screen.getByText(/The result is 167\./i)).toBeInTheDocument();
    });

    expect(screen.getAllByText(/model: mock-model/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/calculator/i)).toBeInTheDocument();
    expect(screen.getByText(/1\.45 ms/i)).toBeInTheDocument();
  });

  it("surfaces backend HTTP failure status cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "LLM provider unavailable" }), {
        status: 503,
        headers: { "content-type": "application/json" },
      }),
    );

    render(
      <Providers>
        <OrchestrationStudio />
      </Providers>,
    );

    fireEvent.change(screen.getByLabelText(/Task Instruction/i), {
      target: { value: "Failing task" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Run Orchestration/i }));

    await waitFor(() => {
      expect(screen.getByText(/Execution Failed \(HTTP 503\)/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/LLM provider unavailable/i)).toBeInTheDocument();
  });
});
