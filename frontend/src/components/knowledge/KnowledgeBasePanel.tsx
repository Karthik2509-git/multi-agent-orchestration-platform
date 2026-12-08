"use client";

import { useRef, useState, type DragEvent, type FormEvent } from "react";
import {
  BookOpen,
  FileText,
  FileUp,
  Search,
  Sparkles,
  Trash2,
} from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import {
  useDeleteKnowledgeDocument,
  useIngestKnowledgeText,
  useKnowledgeDocuments,
  useKnowledgeStats,
  useQueryKnowledge,
  useSearchKnowledge,
  useUploadKnowledgeFile,
} from "@/lib/api/hooks";
import {
  KNOWLEDGE_UPLOAD_EXTENSIONS,
  KNOWLEDGE_UPLOAD_MAX_BYTES,
  KnowledgeQueryRequestSchema,
  KnowledgeSearchRequestSchema,
  type DocumentListItem,
  type KnowledgeQueryResponse,
  type KnowledgeSearchResponse,
} from "@/lib/api/schemas";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

function formatCreatedAt(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) {
    return "—";
  }
  return formatTimestampTime(value);
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1_000_000) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1_000_000).toFixed(2)} MB`;
}

export function KnowledgeBasePanel() {
  const docsQuery = useKnowledgeDocuments();
  // Wait for initial documents query to settle before querying stats so fresh ChromaDB
  // persistence directories do not race two concurrent PersistentClient initializations.
  const statsQuery = useKnowledgeStats({ enabled: !docsQuery.isLoading });
  const uploadMutation = useUploadKnowledgeFile();
  const textIngestMutation = useIngestKnowledgeText();
  const deleteMutation = useDeleteKnowledgeDocument();
  const searchMutation = useSearchKnowledge();
  const queryMutation = useQueryKnowledge();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [ingestMode, setIngestMode] = useState<"file" | "text">("file");
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadValidationError, setUploadValidationError] = useState<string | null>(null);
  const [ingestNotice, setIngestNotice] = useState<string | null>(null);

  const [rawFilename, setRawFilename] = useState("notes.md");
  const [rawContent, setRawContent] = useState("");
  const [rawMetadataJson, setRawMetadataJson] = useState("");

  const [docFilter, setDocFilter] = useState("");
  const [docToDelete, setDocToDelete] = useState<DocumentListItem | null>(null);

  const [retrievalTab, setRetrievalTab] = useState<"search" | "query">("search");
  const [searchQueryText, setSearchQueryText] = useState("");
  const [searchTopK, setSearchTopK] = useState(5);
  const [searchStrategy, setSearchStrategy] = useState<"rrf" | "weighted" | "semantic" | "bm25">(
    "rrf",
  );
  const [searchResult, setSearchResult] = useState<KnowledgeSearchResponse | null>(null);

  const [ragQuestion, setRagQuestion] = useState("");
  const [ragTopK, setRagTopK] = useState(5);
  const [ragSystemPrompt, setRagSystemPrompt] = useState("");
  const [ragResult, setRagResult] = useState<KnowledgeQueryResponse | null>(null);
  const [retrievalValidationError, setRetrievalValidationError] = useState<string | null>(null);

  function validateAndStageFile(file: File | null) {
    setUploadValidationError(null);
    setIngestNotice(null);
    if (!file) {
      setSelectedFile(null);
      return;
    }
    const lowerName = file.name.toLowerCase();
    const hasAllowedExt = KNOWLEDGE_UPLOAD_EXTENSIONS.some((ext) => lowerName.endsWith(ext));
    if (!hasAllowedExt) {
      setSelectedFile(null);
      setUploadValidationError(
        `Unsupported file extension for '${file.name}'. Allowed: ${KNOWLEDGE_UPLOAD_EXTENSIONS.join(", ")}.`,
      );
      return;
    }
    if (file.size === 0) {
      setSelectedFile(null);
      setUploadValidationError("Selected file is empty (0 bytes).");
      return;
    }
    if (file.size > KNOWLEDGE_UPLOAD_MAX_BYTES) {
      setSelectedFile(null);
      setUploadValidationError(
        `File exceeds maximum backend upload limit of ${formatBytes(KNOWLEDGE_UPLOAD_MAX_BYTES)} (10,000,000 bytes).`,
      );
      return;
    }
    setSelectedFile(file);
  }

  function handleDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragActive(false);
    const file = e.dataTransfer.files?.[0] ?? null;
    validateAndStageFile(file);
  }

  async function handleUploadSubmit(e: FormEvent) {
    e.preventDefault();
    setUploadValidationError(null);
    setIngestNotice(null);
    if (!selectedFile) {
      setUploadValidationError("Choose or drop a supported file to upload.");
      return;
    }
    try {
      const res = await uploadMutation.mutateAsync(selectedFile);
      setIngestNotice(`${res.data.message} (document_id: ${res.data.document_id})`);
      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    } catch {
      // Error rendered from uploadMutation.error
    }
  }

  async function handleTextIngestSubmit(e: FormEvent) {
    e.preventDefault();
    setUploadValidationError(null);
    setIngestNotice(null);
    const trimmedContent = rawContent.trim();
    if (!trimmedContent) {
      setUploadValidationError("Document content cannot be empty.");
      return;
    }
    let parsedMetadata: Record<string, unknown> | undefined;
    if (rawMetadataJson.trim()) {
      try {
        const parsed = JSON.parse(rawMetadataJson.trim());
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setUploadValidationError("Document metadata must be a JSON object.");
          return;
        }
        parsedMetadata = parsed as Record<string, unknown>;
      } catch {
        setUploadValidationError("Document metadata must be valid JSON.");
        return;
      }
    }
    try {
      const res = await textIngestMutation.mutateAsync({
        filename: rawFilename.trim() || "document.txt",
        content: trimmedContent,
        metadata: parsedMetadata,
      });
      setIngestNotice(`${res.data.message} (document_id: ${res.data.document_id})`);
      setRawContent("");
      setRawMetadataJson("");
    } catch {
      // Error rendered via textIngestMutation.error
    }
  }

  async function handleConfirmDelete() {
    if (!docToDelete) {
      return;
    }
    try {
      await deleteMutation.mutateAsync(docToDelete.document_id);
      setDocToDelete(null);
    } catch {
      setDocToDelete(null);
    }
  }

  async function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    setRetrievalValidationError(null);
    const parsed = KnowledgeSearchRequestSchema.safeParse({
      query: searchQueryText.trim(),
      top_k: searchTopK,
      strategy: searchStrategy,
    });
    if (!parsed.success) {
      setRetrievalValidationError(parsed.error.issues[0]?.message ?? "Enter a valid search query.");
      return;
    }
    try {
      const res = await searchMutation.mutateAsync(parsed.data);
      setSearchResult(res.data);
    } catch {
      // Surfaced via searchMutation.error
    }
  }

  async function handleRagQuerySubmit(e: FormEvent) {
    e.preventDefault();
    setRetrievalValidationError(null);
    const parsed = KnowledgeQueryRequestSchema.safeParse({
      query: ragQuestion.trim(),
      top_k: ragTopK,
      system_prompt: ragSystemPrompt.trim() || null,
    });
    if (!parsed.success) {
      setRetrievalValidationError(parsed.error.issues[0]?.message ?? "Enter a valid question.");
      return;
    }
    try {
      const res = await queryMutation.mutateAsync(parsed.data);
      setRagResult(res.data);
    } catch {
      // Surfaced via queryMutation.error
    }
  }

  const stats = statsQuery.data?.data;
  const allDocs = docsQuery.data?.data.documents ?? [];
  const normalizedFilter = docFilter.trim().toLowerCase();
  const filteredDocs = normalizedFilter
    ? allDocs.filter(
        (d) =>
          d.filename.toLowerCase().includes(normalizedFilter) ||
          d.document_id.toLowerCase().includes(normalizedFilter) ||
          d.file_type.toLowerCase().includes(normalizedFilter) ||
          d.source.toLowerCase().includes(normalizedFilter),
      )
    : allDocs;

  const ingestError =
    uploadMutation.error instanceof ApiClientError
      ? uploadMutation.error
      : textIngestMutation.error instanceof ApiClientError
        ? textIngestMutation.error
        : null;
  const statsError = statsQuery.error instanceof ApiClientError ? statsQuery.error : null;
  const docsError = docsQuery.error instanceof ApiClientError ? docsQuery.error : null;
  const deleteError = deleteMutation.error instanceof ApiClientError ? deleteMutation.error : null;
  const retrievalError =
    retrievalTab === "search"
      ? searchMutation.error instanceof ApiClientError
        ? searchMutation.error
        : null
      : queryMutation.error instanceof ApiClientError
        ? queryMutation.error
        : null;

  const isInitializingStore =
    (docsQuery.isLoading && docsQuery.failureCount > 0) ||
    (statsQuery.isLoading && statsQuery.failureCount > 0);
  const initAttemptCount = Math.max(docsQuery.failureCount, statsQuery.failureCount);

  function retryKnowledgeQueries() {
    void docsQuery.refetch();
    void statsQuery.refetch();
  }

  return (
    <div className="space-y-5">
      {isInitializingStore ? (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#38BDF8]/30 bg-[#38BDF8]/10 px-4 py-3 text-xs text-[#CBD5E1]"
        >
          <span>
            Initializing Knowledge Vector Store — awaiting cold backend storage startup (bounded
            attempt {initAttemptCount}/2). Existing corpus data is unaffected.
          </span>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            onClick={retryKnowledgeQueries}
            disabled={docsQuery.isFetching || statsQuery.isFetching}
          >
            Retry Now
          </Button>
        </div>
      ) : null}

      {/* Real Knowledge Statistics Bar */}
      <section aria-label="Knowledge base statistics" className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        {statsError ? (
          <div className="sm:col-span-2 lg:col-span-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#EF4444]/35 bg-[#EF4444]/10 p-3 text-xs text-[#FCA5A5]">
            <span>
              Failed to load knowledge stats (HTTP {statsError.status || "ERR"}): {statsError.detail}
            </span>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={retryKnowledgeQueries}
              disabled={statsQuery.isFetching || docsQuery.isFetching}
            >
              Retry Connection
            </Button>
          </div>
        ) : (
          <>
            <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
              <span className="text-[10px] uppercase tracking-wider text-[#64748B]">Documents</span>
              <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#F1F5F9]">
                {stats ? stats.total_documents : statsQuery.isLoading ? "..." : "—"}
              </p>
            </div>
            <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
              <span className="text-[10px] uppercase tracking-wider text-[#64748B]">Indexed Chunks</span>
              <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#38BDF8]">
                {stats ? stats.total_chunks : statsQuery.isLoading ? "..." : "—"}
              </p>
            </div>
            <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
              <span className="text-[10px] uppercase tracking-wider text-[#64748B]">Vector Store</span>
              <p className="mt-1 truncate font-mono-tabular text-sm font-medium text-[#F1F5F9]">
                {stats ? stats.vector_store : statsQuery.isLoading ? "..." : "—"}
              </p>
            </div>
            <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
              <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
                Embedding Provider
              </span>
              <p className="mt-1 truncate font-mono-tabular text-sm font-medium text-[#F1F5F9]">
                {stats ? stats.embedding_provider : statsQuery.isLoading ? "..." : "—"}
              </p>
            </div>
            <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
              <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
                Embedding Dim
              </span>
              <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#CBD5E1]">
                {stats ? stats.embedding_dimension : statsQuery.isLoading ? "..." : "—"}
              </p>
            </div>
          </>
        )}
      </section>

      {/* Main Split: Upload/Documents (left) & Search/Query (right) */}
      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        {/* Ingestion & Corpus Management */}
        <div className="min-w-0 space-y-5 xl:col-span-6">
          <section
            aria-label="Document ingestion"
            className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
              <div>
                <h2 className="text-sm font-semibold text-[#F1F5F9]">Ingest Knowledge</h2>
                <p className="text-[11px] text-[#64748B]">
                  Upload supported files (max 10 MB / 10,000,000 B) or submit raw text/markdown.
                </p>
              </div>
              <div className="inline-flex rounded-lg border border-slate-400/15 bg-[#090B0F] p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setIngestMode("file");
                    setUploadValidationError(null);
                  }}
                  className={
                    ingestMode === "file"
                      ? "rounded-md bg-[#161B24] px-2.5 py-1 font-medium text-[#F1F5F9]"
                      : "px-2.5 py-1 text-[#94A3B8] hover:text-[#F1F5F9]"
                  }
                >
                  File Upload
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setIngestMode("text");
                    setUploadValidationError(null);
                  }}
                  className={
                    ingestMode === "text"
                      ? "rounded-md bg-[#161B24] px-2.5 py-1 font-medium text-[#F1F5F9]"
                      : "px-2.5 py-1 text-[#94A3B8] hover:text-[#F1F5F9]"
                  }
                >
                  Raw Text
                </button>
              </div>
            </div>

            {ingestMode === "file" ? (
              <form onSubmit={handleUploadSubmit} className="space-y-3">
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={handleDrop}
                  className={
                    dragActive
                      ? "rounded-lg border-2 border-dashed border-[#38BDF8] bg-[#38BDF8]/10 p-5 text-center transition-colors"
                      : "rounded-lg border border-dashed border-slate-400/25 bg-[#090B0F] p-5 text-center transition-colors hover:border-slate-400/40"
                  }
                >
                  <FileUp className="mx-auto h-6 w-6 text-[#38BDF8]" />
                  <p className="mt-2 text-xs font-medium text-[#F1F5F9]">
                    Drag &amp; drop a file here, or choose from disk
                  </p>
                  <p className="mt-1 font-mono-tabular text-[11px] text-[#64748B]">
                    Supported: .txt, .md, .markdown, .pdf, .json, .csv · Max 10 MB (10,000,000 B)
                  </p>
                  <input
                    ref={fileInputRef}
                    id="knowledge-file-input"
                    type="file"
                    aria-label="Choose knowledge document file"
                    accept={KNOWLEDGE_UPLOAD_EXTENSIONS.join(",")}
                    onChange={(e) => validateAndStageFile(e.target.files?.[0] ?? null)}
                    className="sr-only"
                  />
                  <div className="mt-3 flex flex-wrap justify-center gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      onClick={() => fileInputRef.current?.click()}
                    >
                      Select File
                    </Button>
                    {selectedFile ? (
                      <Button
                        type="submit"
                        size="sm"
                        disabled={uploadMutation.isPending}
                      >
                        {uploadMutation.isPending ? "Uploading & Indexing..." : "Upload Document"}
                      </Button>
                    ) : null}
                  </div>
                  {selectedFile ? (
                    <p className="mt-2 font-mono-tabular text-[11px] text-[#7DD3FC]">
                      Ready: {selectedFile.name} ({formatBytes(selectedFile.size)})
                    </p>
                  ) : null}
                </div>
              </form>
            ) : (
              <form onSubmit={handleTextIngestSubmit} className="space-y-3">
                <div className="space-y-1">
                  <label htmlFor="knowledge-raw-filename" className="block text-xs text-[#CBD5E1]">
                    Filename / Label
                  </label>
                  <input
                    id="knowledge-raw-filename"
                    type="text"
                    value={rawFilename}
                    onChange={(e) => setRawFilename(e.target.value)}
                    placeholder="architecture-notes.md"
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="knowledge-raw-content" className="block text-xs text-[#CBD5E1]">
                    Content
                  </label>
                  <textarea
                    id="knowledge-raw-content"
                    rows={4}
                    value={rawContent}
                    onChange={(e) => setRawContent(e.target.value)}
                    placeholder="Paste plain text or Markdown content to chunk and index..."
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="knowledge-raw-metadata" className="block text-[11px] text-[#94A3B8]">
                    Custom Metadata JSON (optional)
                  </label>
                  <input
                    id="knowledge-raw-metadata"
                    type="text"
                    value={rawMetadataJson}
                    onChange={(e) => setRawMetadataJson(e.target.value)}
                    placeholder='{"topic": "runbook"}'
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="flex justify-end">
                  <Button type="submit" size="sm" disabled={textIngestMutation.isPending}>
                    {textIngestMutation.isPending ? "Ingesting Text..." : "Ingest Text"}
                  </Button>
                </div>
              </form>
            )}

            {uploadValidationError ? (
              <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                {uploadValidationError}
              </p>
            ) : null}

            {ingestError ? (
              <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5] break-words">
                Ingestion failed (HTTP {ingestError.status || "ERR"}): {ingestError.detail}
              </p>
            ) : null}

            {ingestNotice ? (
              <p className="rounded-lg border border-[#22C55E]/30 bg-[#22C55E]/10 px-3 py-2 text-xs text-[#86EFAC] break-all">
                {ingestNotice}
              </p>
            ) : null}
          </section>

          {/* Indexed Documents List */}
          <section
            aria-label="Indexed documents list"
            className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-3.5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-[#38BDF8]" />
                <h2 className="text-sm font-semibold text-[#F1F5F9]">
                  Indexed Corpus ({docsQuery.data?.data.total ?? 0})
                </h2>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void docsQuery.refetch()}
                disabled={docsQuery.isFetching}
              >
                Refresh
              </Button>
            </div>

            <div>
              <label htmlFor="knowledge-doc-filter" className="sr-only">
                Filter documents
              </label>
              <input
                id="knowledge-doc-filter"
                type="text"
                value={docFilter}
                onChange={(e) => setDocFilter(e.target.value)}
                placeholder="Filter retrieved documents by filename, ID, or type..."
                className="h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
              />
            </div>

            {docsError ? (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2.5 text-xs text-[#FCA5A5]"
              >
                <span className="min-w-0 break-words">
                  Failed to load documents (HTTP {docsError.status || "ERR"}): {docsError.detail}
                </span>
                <Button
                  type="button"
                  variant="secondary"
                  size="sm"
                  onClick={retryKnowledgeQueries}
                  disabled={docsQuery.isFetching}
                >
                  Retry Documents
                </Button>
              </div>
            ) : null}

            {deleteError ? (
              <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                Delete failed (HTTP {deleteError.status || "ERR"}): {deleteError.detail}
              </p>
            ) : null}

            {docsQuery.isLoading ? (
              <p className="text-xs text-[#94A3B8]">
                {docsQuery.failureCount > 0
                  ? "Initializing Chroma vector store and loading indexed documents..."
                  : "Loading indexed documents..."}
              </p>
            ) : docsError ? null : filteredDocs.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-5 text-center text-xs text-[#94A3B8]">
                {allDocs.length === 0
                  ? "No documents indexed in the knowledge base yet."
                  : "No retrieved documents match the active filter."}
              </div>
            ) : (
              <ul className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
                {filteredDocs.map((doc) => (
                  <li
                    key={doc.document_id}
                    className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-2"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs font-semibold text-[#F1F5F9]">
                          {doc.filename}
                        </p>
                        <p className="break-all font-mono-tabular text-[11px] text-[#64748B]">
                          ID: {doc.document_id}
                        </p>
                      </div>
                      <div className="flex items-center gap-1">
                        <CopyButton
                          value={doc.document_id}
                          label={`Copy document ID ${doc.document_id}`}
                          compact
                        />
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => setDocToDelete(doc)}
                          aria-label={`Delete document ${doc.filename}`}
                          className="h-7 px-2 text-[#94A3B8] hover:text-[#FCA5A5]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 font-mono-tabular text-[10px]">
                      <Badge variant="neutral">{doc.file_type}</Badge>
                      <Badge variant="cyan">{doc.chunk_count} chunks</Badge>
                      {doc.page_count !== null && doc.page_count !== undefined ? (
                        <Badge variant="neutral">{doc.page_count} pages</Badge>
                      ) : null}
                      {formatCreatedAt(doc.created_at) !== "—" ? (
                        <span className="text-[#64748B]">
                          {formatCreatedAt(doc.created_at)}
                        </span>
                      ) : null}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        {/* Right Column: Knowledge Search & Grounded RAG Query */}
        <section
          aria-label="Knowledge retrieval and grounded Q&A"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
            <div className="flex items-center gap-2">
              <BookOpen className="h-4 w-4 text-[#A78BFA]" />
              <div>
                <h2 className="text-sm font-semibold text-[#F1F5F9]">
                  Retrieval &amp; Grounded Question Answering
                </h2>
                <p className="text-[11px] text-[#64748B]">
                  Choose chunk search (`POST /knowledge/search`) or cited RAG answer (`POST /knowledge/query`).
                </p>
              </div>
            </div>

            <div className="inline-flex rounded-lg border border-slate-400/15 bg-[#090B0F] p-0.5 text-xs">
              <button
                type="button"
                onClick={() => {
                  setRetrievalTab("search");
                  setRetrievalValidationError(null);
                }}
                className={
                  retrievalTab === "search"
                    ? "rounded-md bg-[#161B24] px-2.5 py-1 font-medium text-[#F1F5F9]"
                    : "px-2.5 py-1 text-[#94A3B8] hover:text-[#F1F5F9]"
                }
              >
                Chunk Search
              </button>
              <button
                type="button"
                onClick={() => {
                  setRetrievalTab("query");
                  setRetrievalValidationError(null);
                }}
                className={
                  retrievalTab === "query"
                    ? "rounded-md bg-[#161B24] px-2.5 py-1 font-medium text-[#F1F5F9]"
                    : "px-2.5 py-1 text-[#94A3B8] hover:text-[#F1F5F9]"
                }
              >
                RAG Q&amp;A
              </button>
            </div>
          </div>

          {retrievalTab === "search" ? (
            <form onSubmit={handleSearchSubmit} className="space-y-3">
              <div className="space-y-1">
                <label htmlFor="knowledge-search-input" className="block text-xs text-[#CBD5E1]">
                  Search Query
                </label>
                <input
                  id="knowledge-search-input"
                  type="text"
                  value={searchQueryText}
                  onChange={(e) => setSearchQueryText(e.target.value)}
                  placeholder="Keywords or semantic concept across indexed documents..."
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <label htmlFor="knowledge-search-strategy" className="block text-[11px] text-[#94A3B8]">
                    Retrieval Strategy
                  </label>
                  <select
                    id="knowledge-search-strategy"
                    value={searchStrategy}
                    onChange={(e) =>
                      setSearchStrategy(e.target.value as "rrf" | "weighted" | "semantic" | "bm25")
                    }
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  >
                    <option value="rrf">rrf (Reciprocal Rank Fusion)</option>
                    <option value="weighted">weighted</option>
                    <option value="semantic">semantic (Dense Embeddings)</option>
                    <option value="bm25">bm25 (Lexical)</option>
                  </select>
                </div>

                <div className="space-y-1">
                  <label htmlFor="knowledge-search-topk" className="block text-[11px] text-[#94A3B8]">
                    Top K (1–50)
                  </label>
                  <input
                    id="knowledge-search-topk"
                    type="number"
                    min={1}
                    max={50}
                    value={searchTopK}
                    onChange={(e) => setSearchTopK(Number(e.target.value) || 5)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
              </div>

              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={searchMutation.isPending}>
                  <Search className="h-3.5 w-3.5" />
                  {searchMutation.isPending ? "Searching..." : "Search Knowledge"}
                </Button>
              </div>
            </form>
          ) : (
            <form onSubmit={handleRagQuerySubmit} className="space-y-3">
              <div className="space-y-1">
                <label htmlFor="knowledge-rag-question" className="block text-xs text-[#CBD5E1]">
                  Natural-Language Question
                </label>
                <textarea
                  id="knowledge-rag-question"
                  rows={3}
                  value={ragQuestion}
                  onChange={(e) => setRagQuestion(e.target.value)}
                  placeholder="Ask a question grounded in your indexed documents..."
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1">
                  <label htmlFor="knowledge-rag-topk" className="block text-[11px] text-[#94A3B8]">
                    Context Chunks Top K (1–20)
                  </label>
                  <input
                    id="knowledge-rag-topk"
                    type="number"
                    min={1}
                    max={20}
                    value={ragTopK}
                    onChange={(e) => setRagTopK(Number(e.target.value) || 5)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="knowledge-rag-system-prompt" className="block text-[11px] text-[#94A3B8]">
                    System Prompt Override (optional)
                  </label>
                  <input
                    id="knowledge-rag-system-prompt"
                    type="text"
                    value={ragSystemPrompt}
                    onChange={(e) => setRagSystemPrompt(e.target.value)}
                    placeholder="Optional synthesizer instructions..."
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
              </div>

              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={queryMutation.isPending}>
                  <Sparkles className="h-3.5 w-3.5" />
                  {queryMutation.isPending ? "Querying RAG..." : "Ask Grounded Question"}
                </Button>
              </div>
            </form>
          )}

          {retrievalValidationError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              {retrievalValidationError}
            </p>
          ) : null}

          {retrievalError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5] break-words">
              Request failed (HTTP {retrievalError.status || "ERR"}): {retrievalError.detail}
            </p>
          ) : null}

          {/* Search Results */}
          {retrievalTab === "search" && searchResult ? (
            <div aria-label="Knowledge search results" className="space-y-3 border-t border-slate-400/15 pt-4">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-[#CBD5E1]">
                  Retrieved Chunks ({searchResult.count})
                </span>
                <CopyButton
                  value={JSON.stringify(searchResult, null, 2)}
                  label="Copy search results JSON"
                  compact
                />
              </div>

              {searchResult.results.length === 0 ? (
                <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-4 text-xs text-[#94A3B8]">
                  No chunks matched the query.
                </p>
              ) : (
                <ul className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
                  {searchResult.results.map((hit) => (
                    <li
                      key={hit.chunk_id}
                      className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-2"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                        <span className="font-medium text-[#F1F5F9]">{hit.source}</span>
                        <div className="flex items-center gap-1.5 font-mono-tabular">
                          <Badge variant="cyan">score: {hit.score.toFixed(4)}</Badge>
                          <Badge variant="neutral">{hit.source_type}</Badge>
                        </div>
                      </div>
                      <p className="whitespace-pre-wrap break-words rounded border border-slate-400/10 bg-[#090B0F] p-2.5 text-xs text-[#CBD5E1]">
                        {hit.content}
                      </p>
                      <p className="break-all font-mono-tabular text-[10px] text-[#64748B]">
                        chunk_id: {hit.chunk_id} · doc_id: {hit.document_id}
                        {hit.page_number !== null && hit.page_number !== undefined
                          ? ` · page: ${hit.page_number}`
                          : ""}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}

          {/* Grounded RAG Query Answer + Verified Citations */}
          {retrievalTab === "query" && ragResult ? (
            <div aria-label="Grounded RAG answer and citations" className="space-y-3.5 border-t border-slate-400/15 pt-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                    Grounded Answer
                  </span>
                  {ragResult.model ? (
                    <Badge variant="violet" className="font-mono-tabular">
                      model: {ragResult.model}
                    </Badge>
                  ) : null}
                </div>
                <CopyButton value={ragResult.answer} label="Copy RAG answer" compact />
              </div>

              <div className="max-h-60 overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-slate-400/15 bg-[#090B0F] p-3 text-xs leading-relaxed text-[#F1F5F9]">
                {ragResult.answer}
              </div>

              <div className="space-y-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Verified Source Citations ({ragResult.citations.length})
                </h3>
                {ragResult.citations.length === 0 ? (
                  <p className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-3 text-xs text-[#94A3B8]">
                    No source citations were returned by the backend for this query.
                  </p>
                ) : (
                  <ul className="max-h-64 space-y-2 overflow-y-auto pr-1">
                    {ragResult.citations.map((cit) => (
                      <li
                        key={cit.chunk_id}
                        className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-2.5 space-y-1.5"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <span className="font-medium text-[#7DD3FC]">{cit.source}</span>
                          <Badge variant="emerald" className="font-mono-tabular">
                            score: {cit.score.toFixed(4)}
                          </Badge>
                        </div>
                        <p className="whitespace-pre-wrap break-words text-xs text-[#CBD5E1]">
                          {cit.snippet}
                        </p>
                        <p className="break-all font-mono-tabular text-[10px] text-[#64748B]">
                          doc_id: {cit.document_id} · chunk_id: {cit.chunk_id}
                          {cit.page_number !== null && cit.page_number !== undefined
                            ? ` · page: ${cit.page_number}`
                            : ""}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
          ) : null}
        </section>
      </div>

      {/* Delete Confirmation Modal */}
      <ConfirmDialog
        open={docToDelete !== null}
        onOpenChange={(open) => {
          if (!open) setDocToDelete(null);
        }}
        title="Delete Indexed Document"
        description="Removes all vector chunks and document metadata from the knowledge base."
        detail={
          docToDelete
            ? `${docToDelete.filename} (${docToDelete.document_id}, ${docToDelete.chunk_count} chunks)`
            : undefined
        }
        confirmLabel="Delete Document"
        confirmVariant="destructive"
        isPending={deleteMutation.isPending}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}
