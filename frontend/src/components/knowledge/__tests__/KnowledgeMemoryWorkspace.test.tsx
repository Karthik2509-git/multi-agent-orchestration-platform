import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/components/providers/Providers";
import { KnowledgeMemoryWorkspace } from "@/components/knowledge/KnowledgeMemoryWorkspace";
import { useStudioStore } from "@/stores/studio-store";

describe("Increment 3 — KnowledgeMemoryWorkspace", () => {
  beforeEach(() => {
    useStudioStore.setState({ rateLimit: null, traces: [] });
    vi.restoreAllMocks();
  });

  it("validates & uploads multipart files, renders grounded RAG citations, and handles empty citations", async () => {
    let documents = [
      {
        document_id: "doc-1",
        filename: "runbook.md",
        source: "runbook.md",
        file_type: ".md",
        page_count: 1,
        chunk_count: 3,
        created_at: "2026-11-28T09:00:00Z",
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/knowledge/stats") {
        return new Response(
          JSON.stringify({
            total_chunks: documents.length * 3,
            total_documents: documents.length,
            embedding_provider: "local",
            embedding_dimension: 384,
            vector_store: "chroma",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/knowledge/documents" && (!init?.method || init.method === "GET")) {
        return new Response(
          JSON.stringify({ documents, total: documents.length }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/knowledge/documents/upload" && init?.method === "POST") {
        // Must send raw FormData without forcing application/json
        expect(init.body instanceof FormData).toBe(true);
        const headers = new Headers(init.headers);
        expect(headers.get("content-type")).toBeNull();
        documents = [
          ...documents,
          {
            document_id: "doc-2",
            filename: "notes.txt",
            source: "notes.txt",
            file_type: ".txt",
            page_count: 1,
            chunk_count: 2,
            created_at: "2026-11-28T09:05:00Z",
          },
        ];
        return new Response(
          JSON.stringify({
            document_id: "doc-2",
            filename: "notes.txt",
            message: "File 'notes.txt' successfully ingested and indexed.",
            created_at: "2026-11-28T09:05:00Z",
          }),
          { status: 201, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/knowledge/documents/doc-1" && init?.method === "DELETE") {
        documents = documents.filter((d) => d.document_id !== "doc-1");
        return new Response(
          JSON.stringify({
            document_id: "doc-1",
            chunks_deleted: 3,
            message: "Successfully deleted 3 chunks",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/knowledge/query" && init?.method === "POST") {
        const body = JSON.parse(String(init.body ?? "{}"));
        if (body.query.includes("empty")) {
          return new Response(
            JSON.stringify({
              query: body.query,
              answer: "No matching documents found.",
              citations: [],
              model: "mock-model",
            }),
            { status: 200, headers: { "content-type": "application/json" } },
          );
        }
        return new Response(
          JSON.stringify({
            query: body.query,
            answer: "The platform enforces SSRF domain allowlists.",
            citations: [
              {
                document_id: "doc-1",
                source: "runbook.md",
                page_number: 1,
                chunk_id: "chunk-9",
                score: 0.9123,
                snippet: "SafeHTTPGetTool checks DNS and domain allowlists.",
              },
            ],
            model: "mock-model",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <KnowledgeMemoryWorkspace />
      </Providers>,
    );

    await waitFor(() => {
      expect(screen.getByText("runbook.md")).toBeInTheDocument();
      expect(screen.getByText("384")).toBeInTheDocument();
    });

    // Reject unsupported extension on upload validation
    const fileInput = screen.getByLabelText("Choose knowledge document file") as HTMLInputElement;
    const badFile = new File(["binary"], "malware.exe", { type: "application/octet-stream" });
    fireEvent.change(fileInput, { target: { files: [badFile] } });
    expect(screen.getByRole("alert")).toHaveTextContent(/Unsupported file extension/i);

    // Stage & upload valid .txt file
    const goodFile = new File(["hello rag corpus"], "notes.txt", { type: "text/plain" });
    fireEvent.change(fileInput, { target: { files: [goodFile] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload Document" }));
    await waitFor(() => {
      expect(screen.getByText("notes.txt")).toBeInTheDocument();
    });

    // Confirm and delete doc-1
    fireEvent.click(screen.getByRole("button", { name: "Delete document runbook.md" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete Document" }));
    await waitFor(() => {
      expect(screen.queryByText("runbook.md")).not.toBeInTheDocument();
    });

    // Grounded RAG query with citations + empty citations
    fireEvent.click(screen.getByRole("button", { name: "RAG Q&A" }));
    fireEvent.change(screen.getByLabelText("Natural-Language Question"), {
      target: { value: "How does SSRF protection work?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Grounded Question" }));
    await waitFor(() => {
      expect(screen.getByText("The platform enforces SSRF domain allowlists.")).toBeInTheDocument();
      expect(screen.getByText(/SafeHTTPGetTool checks DNS/i)).toBeInTheDocument();
    });

    fireEvent.change(screen.getByLabelText("Natural-Language Question"), {
      target: { value: "Return empty citations case" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Grounded Question" }));
    await waitFor(() => {
      expect(
        screen.getByText("No source citations were returned by the backend for this query."),
      ).toBeInTheDocument();
    });
  });

  it("supports semantic memory pagination, creation, consolidation confirmation, and discloses absent update endpoint", async () => {
    const requestedUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);

      if (url.startsWith("/api/proxy/v1/knowledge/")) {
        return new Response(
          JSON.stringify(
            url.endsWith("stats")
              ? {
                  total_chunks: 0,
                  total_documents: 0,
                  embedding_provider: "local",
                  embedding_dimension: 384,
                  vector_store: "chroma",
                }
              : { documents: [], total: 0 },
          ),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url.startsWith("/api/proxy/v1/memory/stats")) {
        return new Response(
          JSON.stringify({
            total_memories: 25,
            memories_by_type: { domain_fact: 25 },
            scope_counts: { default: 25 },
            storage_backend: "chroma",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url.startsWith("/api/proxy/v1/memory?") && (!init?.method || init.method === "GET")) {
        const parsed = new URL(url, "http://localhost");
        const lim = Number(parsed.searchParams.get("limit") ?? "20");
        const off = Number(parsed.searchParams.get("offset") ?? "0");
        const pageItems = Array.from({ length: lim }, (_, i) => ({
          id: `mem-${off + i + 1}`,
          scope_id: "default",
          content: `Memory item #${off + i + 1}`,
          memory_type: "domain_fact",
          importance: 0.7,
          access_count: 1,
          created_at: "2026-11-28T09:00:00Z",
          updated_at: "2026-11-28T09:00:00Z",
          last_accessed_at: "2026-11-28T09:00:00Z",
          source_task_ids: [],
          metadata: {},
        }));
        return new Response(JSON.stringify({ count: pageItems.length, memories: pageItems }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }

      if (url.startsWith("/api/proxy/v1/memory/consolidate") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            scope_id: "default",
            expired_deleted: 2,
            merged_count: 3,
            remaining_count: 17,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <KnowledgeMemoryWorkspace />
      </Providers>,
    );

    fireEvent.click(screen.getByRole("tab", { name: /Semantic Memory/i }));

    await waitFor(() => {
      expect(screen.getByText("Memory item #1")).toBeInTheDocument();
    });
    expect(screen.getByText(/In-place edit\/update .* is not exposed/i)).toBeInTheDocument();

    // Pagination Next updates offset -> requests offset=20
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => {
      expect(screen.getByText("Memory item #21")).toBeInTheDocument();
    });
    expect(requestedUrls.some((u) => u.includes("offset=20"))).toBe(true);

    // Consolidate confirmation flow
    fireEvent.click(screen.getByRole("button", { name: "Consolidate Memories" }));
    expect(screen.getByText("Confirm Memory Consolidation")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Run Consolidation" }));
    await waitFor(() => {
      expect(screen.getByText("Merged")).toBeInTheDocument();
      expect(screen.getByText("Remaining")).toBeInTheDocument();
      expect(screen.getByText("17")).toBeInTheDocument();
    });
  });

  it("recovers cleanly from transient 500 ChromaDB first-boot initialization errors and allows manual retry on persistent errors", async () => {
    let docCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/knowledge/documents") {
        docCalls += 1;
        if (docCalls === 1) {
          return new Response(JSON.stringify({ detail: "Chroma cold init" }), {
            status: 500,
            headers: { "content-type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            documents: [
              {
                document_id: "doc-boot-1",
                filename: "recovered-guide.md",
                source: "recovered-guide.md",
                file_type: ".md",
                page_count: 1,
                chunk_count: 2,
                created_at: "2026-11-28T10:00:00Z",
              },
            ],
            total: 1,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      if (url === "/api/proxy/v1/knowledge/stats") {
        return new Response(
          JSON.stringify({
            total_chunks: 2,
            total_documents: 1,
            embedding_provider: "mock",
            embedding_dimension: 64,
            vector_store: "ChromaVectorStore",
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <KnowledgeMemoryWorkspace />
      </Providers>,
    );

    // Displays initialization state rather than empty corpus after first transient 500
    await waitFor(
      () => {
        expect(screen.getByText(/Initializing Knowledge Vector Store/i)).toBeInTheDocument();
      },
      { timeout: 2000 },
    );
    expect(
      screen.queryByText("No documents indexed in the knowledge base yet."),
    ).not.toBeInTheDocument();

    // Conservative bounded retry succeeds & displays recovered corpus
    await waitFor(
      () => {
        expect(screen.getByText("recovered-guide.md")).toBeInTheDocument();
      },
      { timeout: 3000 },
    );
    expect(docCalls).toBe(2);
  });

  it("shows persistent error and manual retry control without retrying 403 authorization failures", async () => {
    let forbiddenCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();

      if (url === "/api/proxy/v1/knowledge/documents") {
        forbiddenCalls += 1;
        return new Response(JSON.stringify({ detail: "Forbidden: missing knowledge:read" }), {
          status: 403,
          headers: { "content-type": "application/json" },
        });
      }

      if (url === "/api/proxy/v1/knowledge/stats") {
        return new Response(JSON.stringify({ detail: "Forbidden: missing knowledge:read" }), {
          status: 403,
          headers: { "content-type": "application/json" },
        });
      }

      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404 });
    });

    render(
      <Providers>
        <KnowledgeMemoryWorkspace />
      </Providers>,
    );

    await waitFor(() => {
      expect(screen.getByText(/Failed to load documents \(HTTP 403\)/i)).toBeInTheDocument();
    });
    // Non-transient 403 is never auto-retried, and empty-corpus placeholder is suppressed
    expect(forbiddenCalls).toBe(1);
    expect(
      screen.queryByText("No documents indexed in the knowledge base yet."),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry Documents" })).toBeInTheDocument();
  });
});
