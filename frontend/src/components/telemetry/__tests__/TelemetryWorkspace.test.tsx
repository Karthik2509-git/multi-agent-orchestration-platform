import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";
import { apiRequest } from "@/lib/api/client";
import { TelemetryWorkspace } from "@/components/telemetry/TelemetryWorkspace";
import { useStudioStore } from "@/stores/studio-store";

describe("Increment 3 — TelemetryWorkspace & client redaction", () => {
  beforeEach(() => {
    useStudioStore.setState({ rateLimit: null, traces: [] });
    vi.restoreAllMocks();
  });

  it("captures non-sensitive request telemetry while redacting sensitive payload keys, filters records, and clears history", async () => {
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ status: "ok" }), {
          status: 200,
          headers: {
            "content-type": "application/json",
            "x-execution-id": "exec-ok-1",
            "x-trace-id": "trace-ok-1",
            "x-ratelimit-limit": "120",
            "x-ratelimit-remaining": "118",
          },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Unauthorized" }), {
          status: 401,
          headers: {
            "content-type": "application/json",
            "x-trace-id": "trace-err-2",
            "retry-after": "30",
          },
        }),
      );

    await apiRequest("/api/proxy/v1/health", {
      method: "GET",
      schema: z.object({ status: z.string() }),
    });

    await expect(
      apiRequest("/api/auth/session", {
        method: "POST",
        body: { token: "super-secret-jwt-value", api_key: "sk-123", scope_id: "default" },
        schema: z.object({ status: z.string() }),
      }),
    ).rejects.toThrow();

    render(<TelemetryWorkspace />);

    // Mandatory disclosure present
    expect(
      screen.getByText(
        "These metrics describe requests observed by this browser session. Server-side OpenTelemetry metrics and spans are not exposed through the current backend API.",
      ),
    ).toBeInTheDocument();

    // Summary aggregation
    expect(screen.getByText("Client Total Requests")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();

    // Ensure sensitive values NEVER appear in store or DOM
    const traces = useStudioStore.getState().traces;
    expect(JSON.stringify(traces)).not.toContain("super-secret-jwt-value");
    expect(JSON.stringify(traces)).not.toContain("sk-123");
    const postTrace = traces.find((t) => t.method === "POST");
    expect(postTrace?.requestSummary).toContain("token[redacted]");
    expect(postTrace?.requestSummary).toContain("api_key[redacted]");
    expect(postTrace?.requestSummary).toContain("scope_id");

    // Select failing POST trace to verify details + Retry-After + Error Detail
    fireEvent.click(screen.getByText("/api/auth/session").closest("button")!);
    expect(screen.getByText("Unauthorized")).toBeInTheDocument();
    expect(screen.getByText(/retry-after: 30s/i)).toBeInTheDocument();

    // Filter by GET method
    fireEvent.change(screen.getByLabelText("Method"), { target: { value: "GET" } });
    expect(screen.queryByText("/api/auth/session")).not.toBeInTheDocument();
    expect(screen.getAllByText(/\/api\/proxy\/v1\/health/i).length).toBeGreaterThan(0);

    // Clear history shows empty state
    fireEvent.click(screen.getByRole("button", { name: "Clear Local History" }));
    expect(screen.getByText("No Client Requests Captured Yet")).toBeInTheDocument();
  });
});
