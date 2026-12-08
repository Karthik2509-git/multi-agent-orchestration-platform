"use client";

import { motion } from "motion/react";
import {
  Cpu,
  Lock,
  Plug,
  RefreshCw,
  Server,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import { useLlmProviders, useMcpHealth, useMcpTools } from "@/lib/api/hooks";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface NativeToolSpec {
  name: string;
  className: string;
  purpose: string;
  inputs: string;
  security: string;
  limitations: string;
}

const NATIVE_TOOL_INVENTORY: NativeToolSpec[] = [
  {
    name: "calculator",
    className: "CalculatorTool",
    purpose: "Safely evaluates standard arithmetic expressions using Python AST parsing (+, -, *, /, //, %, **, parentheses).",
    inputs: "expression (string, required, max 300 chars)",
    security: "No eval()/exec() execution; only whitelisted AST numeric constants and arithmetic operators are permitted.",
    limitations: "Rejects exponents > 1000, large bases (left > 10000 with right > 100), variables, and division or modulo by zero.",
  },
  {
    name: "http_get",
    className: "SafeHTTPGetTool",
    purpose: "Executes HTTP GET requests against explicitly allowlisted external domains.",
    inputs: "url (string, required, http:// or https://)",
    security: "Requires 'tool:sensitive' permission; blocks embedded URL credentials, private/loopback/link-local/reserved IPs, IPv4-mapped IPv6, and DNS rebinding.",
    limitations: "GET only; restricted to ALLOWED_HTTP_DOMAINS (defaults: httpbin.org, api.github.com), bounded timeout (10s default) and payload ceiling (100 KB default).",
  },
  {
    name: "knowledge_search",
    className: "KnowledgeSearchTool",
    purpose: "Retrieves relevant document chunks from the RAG hybrid retriever during agent execution.",
    inputs: "query (string, required), top_k (int, default 5), strategy ('rrf' | 'weighted' | 'semantic' | 'bm25')",
    security: "Applies active ToolExecutionContext resource filters (tenant_id/owner_id) so non-admin queries remain scoped.",
    limitations: "Returns indexed document chunks only; retrieval quality depends on ingested RAG corpus and embedding provider.",
  },
];

export function CapabilitiesWorkspace() {
  const providersQuery = useLlmProviders();
  const mcpHealthQuery = useMcpHealth();
  const mcpToolsQuery = useMcpTools();

  const providersData = providersQuery.data?.data;
  const mcpHealth = mcpHealthQuery.data?.data;
  const mcpTools = mcpToolsQuery.data?.data;

  const providersError =
    providersQuery.error instanceof ApiClientError ? providersQuery.error : null;
  const mcpHealthError =
    mcpHealthQuery.error instanceof ApiClientError ? mcpHealthQuery.error : null;
  const mcpToolsError = mcpToolsQuery.error instanceof ApiClientError ? mcpToolsQuery.error : null;

  const isRefreshing =
    providersQuery.isFetching || mcpHealthQuery.isFetching || mcpToolsQuery.isFetching;

  function refreshAll() {
    void providersQuery.refetch();
    void mcpHealthQuery.refetch();
    void mcpToolsQuery.refetch();
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16 }}
      className="space-y-5"
    >
      {/* Workspace Header */}
      <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Cpu className="h-4 w-4 text-[#38BDF8]" />
              <h1 className="text-base font-semibold text-[#F1F5F9] sm:text-lg">
                Platform Capabilities, Providers &amp; Security Controls
              </h1>
            </div>
            <p className="text-xs text-[#94A3B8]">
              Inspect live read-only LLM provider readiness, Model Context Protocol (MCP) health and
              discovered tools, source-derived native tools, and enforced authorization controls.
            </p>
          </div>

          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={refreshAll}
            disabled={isRefreshing}
          >
            <RefreshCw
              className={
                isRefreshing
                  ? "h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                  : "h-3.5 w-3.5"
              }
            />
            Refresh Live Probes
          </Button>
        </div>
      </section>

      {/* Top Grid: MCP Ecosystem & LLM Providers */}
      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        {/* A. MCP Tool Ecosystem */}
        <section
          aria-label="MCP tool ecosystem"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
            <div className="flex items-center gap-2">
              <Plug className="h-4 w-4 text-[#38BDF8]" />
              <div>
                <h2 className="text-sm font-semibold text-[#F1F5F9]">MCP Tool Ecosystem</h2>
                <p className="font-mono-tabular text-[11px] text-[#64748B]">
                  GET /api/v1/mcp/health · GET /api/v1/mcp/tools
                </p>
              </div>
            </div>

            <Badge
              variant={
                mcpHealthError
                  ? "crimson"
                  : mcpHealth?.enabled
                    ? "emerald"
                    : mcpHealth
                      ? "amber"
                      : "neutral"
              }
            >
              {mcpHealthError
                ? "Error"
                : mcpHealth
                  ? mcpHealth.enabled
                    ? "MCP Enabled"
                    : "MCP Disabled"
                  : mcpHealthQuery.isLoading
                    ? "Checking..."
                    : "Unknown"}
            </Badge>
          </div>

          {mcpHealthError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              MCP health error (HTTP {mcpHealthError.status || "ERR"}): {mcpHealthError.detail}
            </p>
          ) : null}

          {mcpToolsError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              MCP tools error (HTTP {mcpToolsError.status || "ERR"}): {mcpToolsError.detail}
            </p>
          ) : null}

          {mcpHealth && !mcpHealth.enabled ? (
            <div className="rounded-lg border border-[#F59E0B]/30 bg-[#F59E0B]/10 p-3.5 text-xs text-[#FDE68A] space-y-1">
              <p className="font-semibold">MCP Subsystem Disabled</p>
              <p className="text-[#CBD5E1]">
                The backend returned <code className="font-mono-tabular">enabled: false</code> (default{" "}
                <code className="font-mono-tabular">MCP_ENABLED=false</code>). External/local MCP
                tool adapters are not injected into the runtime tool registry.
              </p>
            </div>
          ) : null}

          {/* MCP Server Health Map */}
          {mcpHealth && Object.keys(mcpHealth.servers).length > 0 ? (
            <div className="space-y-1.5">
              <span className="text-[11px] font-medium uppercase tracking-wider text-[#94A3B8]">
                Configured Server Health
              </span>
              <div className="grid gap-2 sm:grid-cols-2">
                {Object.entries(mcpHealth.servers).map(([serverName, state]) => (
                  <div
                    key={serverName}
                    className="flex items-center justify-between rounded-lg border border-slate-400/15 bg-[#161B24]/60 px-3 py-2 text-xs"
                  >
                    <span className="flex items-center gap-1.5 font-mono-tabular text-[#F1F5F9]">
                      <Server className="h-3.5 w-3.5 text-[#38BDF8]" />
                      {serverName}
                    </span>
                    <Badge
                      variant={
                        state.toLowerCase().includes("connected") ||
                        state.toLowerCase().includes("ok") ||
                        state.toLowerCase().includes("healthy")
                          ? "emerald"
                          : "amber"
                      }
                      className="font-mono-tabular"
                    >
                      {state}
                    </Badge>
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {/* Registered MCP Tools */}
          {mcpToolsQuery.isLoading ? (
            <p className="text-xs text-[#94A3B8]">Inspecting discovered MCP tools...</p>
          ) : mcpTools && mcpTools.servers.length > 0 ? (
            <div className="space-y-3">
              {mcpTools.servers.map((server) => (
                <div
                  key={server.name}
                  className="rounded-lg border border-slate-400/15 bg-[#161B24]/50 p-3 space-y-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono-tabular text-xs font-semibold text-[#F1F5F9]">
                      server: {server.name}
                    </span>
                    <Badge variant="neutral" className="font-mono-tabular">
                      {server.status} · {server.tools.length} tool(s)
                    </Badge>
                  </div>

                  {server.tools.length === 0 ? (
                    <p className="text-xs text-[#94A3B8]">No approved tools registered on this server.</p>
                  ) : (
                    <ul className="space-y-2">
                      {server.tools.map((tool) => (
                        <li
                          key={`${server.name}-${tool.name}`}
                          className="rounded-md border border-slate-400/15 bg-[#090B0F] p-3 space-y-1.5"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono-tabular text-xs font-semibold text-[#7DD3FC]">
                              {tool.name}
                            </span>
                            <div className="flex items-center gap-1.5 font-mono-tabular">
                              <Badge variant="cyan">{tool.source}</Badge>
                              <Badge variant="neutral">{tool.server}</Badge>
                            </div>
                          </div>
                          <p className="text-xs text-[#CBD5E1]">{tool.description}</p>
                          {tool.parameters ? (
                            <pre className="max-h-36 w-full overflow-auto whitespace-pre-wrap [overflow-wrap:anywhere] rounded border border-slate-400/10 bg-[#0F131A] p-2 font-mono-tabular text-[10px] text-[#94A3B8]">
                              {JSON.stringify(tool.parameters, null, 2)}
                            </pre>
                          ) : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-4 text-xs text-[#94A3B8]">
              No registered MCP tools returned by the backend. Direct MCP tool execution is only
              performed by backend agent loops, not arbitrary frontend invocation.
            </p>
          )}
        </section>

        {/* B. LLM Providers (Read-Only) */}
        <section
          aria-label="LLM provider readiness"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-[#F1F5F9]">LLM Providers (Read-Only)</h2>
              <p className="font-mono-tabular text-[11px] text-[#64748B]">
                GET /api/v1/llm/providers · Active selection &amp; readiness
              </p>
            </div>
            {providersData ? (
              <Badge variant="cyan" className="font-mono-tabular">
                active: {providersData.active_provider}
              </Badge>
            ) : null}
          </div>

          {providersError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              Failed to load provider status (HTTP {providersError.status || "ERR"}):{" "}
              {providersError.detail}
            </p>
          ) : providersQuery.isLoading ? (
            <p className="text-xs text-[#94A3B8]">Probing backend LLM provider status...</p>
          ) : providersData ? (
            <ul className="space-y-2">
              {Object.entries(providersData.providers).map(([name, info]) => {
                const isActive = name === providersData.active_provider;
                return (
                  <li
                    key={name}
                    className={
                      isActive
                        ? "rounded-lg border border-[#38BDF8]/40 bg-[#38BDF8]/5 p-3 space-y-1.5"
                        : "rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-1.5"
                    }
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono-tabular text-xs font-semibold text-[#F1F5F9]">
                          {name}
                        </span>
                        {isActive ? <Badge variant="cyan">Active</Badge> : null}
                      </div>
                      <Badge variant={info.configured ? "emerald" : "neutral"}>
                        {info.configured ? "Configured" : "Not Configured"}
                      </Badge>
                    </div>
                    <p className="font-mono-tabular text-[11px] text-[#94A3B8]">
                      model: <span className="text-[#CBD5E1]">{info.model ?? "default / unset"}</span>
                    </p>
                  </li>
                );
              })}
            </ul>
          ) : null}

          <p className="rounded-lg border border-slate-400/10 bg-[#161B24]/40 p-2.5 text-[11px] text-[#94A3B8]">
            Runtime provider switching is not exposed by the API; provider selection and API keys
            remain server-side environment configuration only.
          </p>
        </section>
      </div>

      {/* C. Native Tool Inventory (Static Reference) & D. Security Model */}
      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        <section
          aria-label="Native tool inventory reference"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
            <div className="flex items-center gap-2">
              <Wrench className="h-4 w-4 text-[#A78BFA]" />
              <div>
                <h2 className="text-sm font-semibold text-[#F1F5F9]">
                  Native Tool Inventory — Source-derived reference, not a live registry.
                </h2>
                <p className="text-[11px] text-[#64748B]">
                  Inspected from backend implementations (`src/app/tools/*`); native tools are not
                  listed by `/api/v1/mcp/tools`.
                </p>
              </div>
            </div>
            <Badge variant="violet">Static Source Reference</Badge>
          </div>

          <div className="space-y-3">
            {NATIVE_TOOL_INVENTORY.map((tool) => (
              <article
                key={tool.name}
                className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3.5 space-y-2 text-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono-tabular font-semibold text-[#F1F5F9]">
                    {tool.name}
                  </span>
                  <Badge variant="neutral" className="font-mono-tabular">
                    {tool.className}
                  </Badge>
                </div>
                <p className="text-[#CBD5E1]">{tool.purpose}</p>
                <dl className="grid gap-1.5 rounded-md border border-slate-400/10 bg-[#090B0F] p-2.5 text-[11px]">
                  <div>
                    <dt className="inline font-semibold text-[#94A3B8]">Inputs: </dt>
                    <dd className="inline font-mono-tabular text-[#CBD5E1]">{tool.inputs}</dd>
                  </div>
                  <div>
                    <dt className="inline font-semibold text-[#94A3B8]">Security: </dt>
                    <dd className="inline text-[#CBD5E1]">{tool.security}</dd>
                  </div>
                  <div>
                    <dt className="inline font-semibold text-[#94A3B8]">Limitations: </dt>
                    <dd className="inline text-[#94A3B8]">{tool.limitations}</dd>
                  </div>
                </dl>
              </article>
            ))}
          </div>
        </section>

        {/* D. Security & Access Controls */}
        <section
          aria-label="Security and access controls"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-3.5 xl:col-span-5"
        >
          <div className="flex items-center gap-2 border-b border-slate-400/15 pb-3">
            <Lock className="h-4 w-4 text-[#22C55E]" />
            <div>
              <h2 className="text-sm font-semibold text-[#F1F5F9]">
                Enforced Security &amp; Access Controls
              </h2>
              <p className="text-[11px] text-[#64748B]">
                Grounded strictly in backend auth, RBAC, and guardrail modules
              </p>
            </div>
          </div>

          <ul className="space-y-2.5 text-xs">
            <li className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-1">
              <div className="flex items-center gap-1.5 font-semibold text-[#F1F5F9]">
                <ShieldCheck className="h-3.5 w-3.5 text-[#38BDF8]" />
                Authentication Boundary
              </div>
              <p className="text-[#94A3B8] leading-relaxed">
                Supports <code className="font-mono-tabular text-[#CBD5E1]">jwt</code>,{" "}
                <code className="font-mono-tabular text-[#CBD5E1]">oidc</code>, or non-production{" "}
                <code className="font-mono-tabular text-[#CBD5E1]">dev</code> bypass. Browser
                tokens sit in an HTTPOnly cookie read only by the Next.js BFF proxy, which attaches
                the bearer token server-side and validates tokens on FastAPI.
              </p>
            </li>

            <li className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-1">
              <p className="font-semibold text-[#F1F5F9]">RBAC &amp; Resource Ownership</p>
              <p className="text-[#94A3B8] leading-relaxed">
                FastAPI defines <code className="font-mono-tabular text-[#CBD5E1]">admin</code> (all
                permissions) and <code className="font-mono-tabular text-[#CBD5E1]">operator</code>{" "}
                roles. High-impact capabilities (<code className="font-mono-tabular">orchestration:replay</code>,{" "}
                <code className="font-mono-tabular">knowledge:write</code>,{" "}
                <code className="font-mono-tabular">knowledge:delete</code>,{" "}
                <code className="font-mono-tabular">memory:consolidate</code>,{" "}
                <code className="font-mono-tabular">hitl:takeover</code>,{" "}
                <code className="font-mono-tabular">tool:sensitive</code>) require explicit grants.
                Threads, documents, and memories enforce owner/tenant isolation via{" "}
                <code className="font-mono-tabular">verify_resource_access</code>.
              </p>
            </li>

            <li className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-1">
              <p className="font-semibold text-[#F1F5F9]">Tool Guardrails &amp; SSRF Protection</p>
              <p className="text-[#94A3B8] leading-relaxed">
                <code className="font-mono-tabular text-[#CBD5E1]">ToolGuardrails</code> bounds tool
                inputs (64 KB payload, 10 KB string length) and outputs (1 MB).{" "}
                <code className="font-mono-tabular text-[#CBD5E1]">http_get</code> enforces domain
                allowlists, DNS resolution IP checks, and loopback/private IP blocking. MCP tools are
                filtered by <code className="font-mono-tabular">mcp_allowed_tools</code> and gated by{" "}
                <code className="font-mono-tabular">mcp:read</code>/<code className="font-mono-tabular">mcp:execute</code>.
              </p>
            </li>

            <li className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-1">
              <p className="font-semibold text-[#F1F5F9]">HITL Approval Gates</p>
              <p className="text-[#94A3B8] leading-relaxed">
                Explicit <code className="font-mono-tabular text-[#CBD5E1]">require_human_review</code>{" "}
                flags and backend <code className="font-mono-tabular">EscalationPolicy</code> gates
                pause LangGraph execution before finalizing sensitive actions until an authorized
                reviewer submits an inspection/resume decision.
              </p>
            </li>
          </ul>
        </section>
      </div>
    </motion.div>
  );
}
