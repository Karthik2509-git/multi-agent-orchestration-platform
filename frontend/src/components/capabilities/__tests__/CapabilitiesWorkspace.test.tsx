import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/components/providers/Providers";
import { CapabilitiesWorkspace } from "@/components/capabilities/CapabilitiesWorkspace";
import { useStudioStore } from "@/stores/studio-store";

describe("Increment 3 — CapabilitiesWorkspace", () => {
  beforeEach(() => {
    useStudioStore.setState({ rateLimit: null, traces: [] });
    vi.restoreAllMocks();
  });

  it("renders disabled MCP state cleanly alongside live provider readiness and source-derived native tools", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/llm/providers") {
        return new Response(
          JSON.stringify({
            active_provider: "mock",
            providers: {
              mock: { configured: true, model: "mock-model" },
              openai: { configured: false, model: "gpt-4o-mini" },
            },
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/mcp/health") {
        return new Response(
          JSON.stringify({ enabled: false, servers: {} }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/mcp/tools") {
        return new Response(
          JSON.stringify({ servers: [] }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <CapabilitiesWorkspace />
      </Providers>,
    );

    await waitFor(() => {
      expect(screen.getByText("MCP Disabled")).toBeInTheDocument();
      expect(screen.getByText("MCP Subsystem Disabled")).toBeInTheDocument();
      expect(screen.getByText("active: mock")).toBeInTheDocument();
      expect(screen.getByText("Not Configured")).toBeInTheDocument();
    });

    expect(
      screen.getByText("Native Tool Inventory — Source-derived reference, not a live registry."),
    ).toBeInTheDocument();
    expect(screen.getByText("CalculatorTool")).toBeInTheDocument();
    expect(screen.getByText("SafeHTTPGetTool")).toBeInTheDocument();
    expect(screen.getByText("KnowledgeSearchTool")).toBeInTheDocument();
  });

  it("renders registered MCP server tools and surfaces provider API errors cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/llm/providers") {
        return new Response(
          JSON.stringify({ detail: "Forbidden: missing system:read" }),
          { status: 403, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/mcp/health") {
        return new Response(
          JSON.stringify({ enabled: true, servers: { local: "connected" } }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/mcp/tools") {
        return new Response(
          JSON.stringify({
            servers: [
              {
                name: "local",
                status: "connected",
                tools: [
                  {
                    name: "mcp.local.text_stats",
                    description: "Count lines and characters",
                    source: "mcp",
                    server: "local",
                    parameters: { type: "object", properties: { text: { type: "string" } } },
                  },
                ],
              },
            ],
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <CapabilitiesWorkspace />
      </Providers>,
    );

    await waitFor(() => {
      expect(screen.getByText("MCP Enabled")).toBeInTheDocument();
      expect(screen.getByText("mcp.local.text_stats")).toBeInTheDocument();
      expect(screen.getByText(/Failed to load provider status \(HTTP 403\)/i)).toBeInTheDocument();
    });
  });
});
