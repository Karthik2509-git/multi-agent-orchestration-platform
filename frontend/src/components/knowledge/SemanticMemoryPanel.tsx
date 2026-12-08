"use client";

import { useState, type FormEvent } from "react";
import { Brain, Combine, Info, Plus, Search, Trash2 } from "lucide-react";
import { ApiClientError } from "@/lib/api/client";
import {
  useConsolidateMemories,
  useCreateMemory,
  useDeleteMemory,
  useMemoryList,
  useMemoryStats,
  useSearchMemories,
} from "@/lib/api/hooks";
import {
  MemoryCreateRequestSchema,
  MemorySearchRequestSchema,
  type MemoryConsolidationResponse,
  type MemoryRecord,
  type MemorySearchResponse,
  type MemoryType,
} from "@/lib/api/schemas";
import { formatTimestampTime } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";

const MEMORY_TYPES: MemoryType[] = [
  "domain_fact",
  "user_preference",
  "task_lesson",
  "successful_strategy",
  "task_summary",
];

export function SemanticMemoryPanel() {
  const [scopeFilter, setScopeFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState<MemoryType | "">("");
  const [limit, setLimit] = useState(20);
  const [offset, setOffset] = useState(0);

  const listQuery = useMemoryList({
    scopeId: scopeFilter.trim() || undefined,
    memoryType: typeFilter || undefined,
    limit,
    offset,
  });
  const statsQuery = useMemoryStats(scopeFilter.trim() || undefined);
  const createMutation = useCreateMemory();
  const deleteMutation = useDeleteMemory();
  const searchMutation = useSearchMemories();
  const consolidateMutation = useConsolidateMemories();

  // Create form state
  const [newContent, setNewContent] = useState("");
  const [newScopeId, setNewScopeId] = useState("default");
  const [newType, setNewType] = useState<MemoryType>("domain_fact");
  const [newImportance, setNewImportance] = useState("0.7");
  const [newSourceTaskId, setNewSourceTaskId] = useState("");
  const [newMetadataJson, setNewMetadataJson] = useState("");
  const [createValidationError, setCreateValidationError] = useState<string | null>(null);
  const [createSuccessMsg, setCreateSuccessMsg] = useState<string | null>(null);

  // Search form state
  const [searchQueryText, setSearchQueryText] = useState("");
  const [searchScopeId, setSearchScopeId] = useState("default");
  const [searchTopK, setSearchTopK] = useState(5);
  const [searchTypeFilter, setSearchTypeFilter] = useState<MemoryType | "">("");
  const [searchValidationError, setSearchValidationError] = useState<string | null>(null);
  const [searchResult, setSearchResult] = useState<MemorySearchResponse | null>(null);

  // Consolidation & delete confirmations
  const [consolidateScope, setConsolidateScope] = useState("default");
  const [confirmConsolidateOpen, setConfirmConsolidateOpen] = useState(false);
  const [consolidationResult, setConsolidationResult] =
    useState<MemoryConsolidationResponse | null>(null);
  const [memoryToDelete, setMemoryToDelete] = useState<MemoryRecord | null>(null);

  async function handleCreateSubmit(e: FormEvent) {
    e.preventDefault();
    setCreateValidationError(null);
    setCreateSuccessMsg(null);

    let parsedMeta: Record<string, unknown> | undefined;
    if (newMetadataJson.trim()) {
      try {
        const parsed = JSON.parse(newMetadataJson.trim());
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setCreateValidationError("Memory metadata must be a JSON object.");
          return;
        }
        parsedMeta = parsed as Record<string, unknown>;
      } catch {
        setCreateValidationError("Memory metadata must be valid JSON.");
        return;
      }
    }

    const parsedReq = MemoryCreateRequestSchema.safeParse({
      content: newContent.trim(),
      scope_id: newScopeId.trim() || "default",
      memory_type: newType,
      importance: Number(newImportance),
      source_task_id: newSourceTaskId.trim() || null,
      metadata: parsedMeta,
    });

    if (!parsedReq.success) {
      setCreateValidationError(
        parsedReq.error.issues[0]?.message ?? "Please review memory input fields.",
      );
      return;
    }

    try {
      const res = await createMutation.mutateAsync(parsedReq.data);
      setCreateSuccessMsg(`Stored memory record (${res.data.memory.id}).`);
      setNewContent("");
      setNewSourceTaskId("");
      setNewMetadataJson("");
    } catch {
      // Surfaced via createMutation.error
    }
  }

  async function handleSearchSubmit(e: FormEvent) {
    e.preventDefault();
    setSearchValidationError(null);
    const parsed = MemorySearchRequestSchema.safeParse({
      query: searchQueryText.trim(),
      scope_id: searchScopeId.trim() || "default",
      top_k: searchTopK,
      memory_type: searchTypeFilter || null,
    });
    if (!parsed.success) {
      setSearchValidationError(parsed.error.issues[0]?.message ?? "Enter a valid search query.");
      return;
    }
    try {
      const res = await searchMutation.mutateAsync(parsed.data);
      setSearchResult(res.data);
    } catch {
      // Surfaced via searchMutation.error
    }
  }

  async function handleConfirmDelete() {
    if (!memoryToDelete) return;
    try {
      await deleteMutation.mutateAsync({
        memoryId: memoryToDelete.id,
        scopeId: memoryToDelete.scope_id,
      });
      setMemoryToDelete(null);
    } catch {
      setMemoryToDelete(null);
    }
  }

  async function handleConfirmConsolidate() {
    try {
      const res = await consolidateMutation.mutateAsync(consolidateScope.trim() || "default");
      setConsolidationResult(res.data);
      setConfirmConsolidateOpen(false);
    } catch {
      setConfirmConsolidateOpen(false);
    }
  }

  const stats = statsQuery.data?.data;
  const memories = listQuery.data?.data.memories ?? [];
  const createError = createMutation.error instanceof ApiClientError ? createMutation.error : null;
  const listError = listQuery.error instanceof ApiClientError ? listQuery.error : null;
  const searchError = searchMutation.error instanceof ApiClientError ? searchMutation.error : null;
  const consolidateError =
    consolidateMutation.error instanceof ApiClientError ? consolidateMutation.error : null;
  const deleteError = deleteMutation.error instanceof ApiClientError ? deleteMutation.error : null;

  return (
    <div className="space-y-5">
      {/* Memory Stats + API Update Limitation Notice */}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Total Memories
          </span>
          <p className="mt-1 font-mono-tabular text-lg font-semibold text-[#F1F5F9]">
            {stats ? stats.total_memories : statsQuery.isLoading ? "..." : "—"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Storage Backend
          </span>
          <p className="mt-1 truncate font-mono-tabular text-sm font-medium text-[#38BDF8]">
            {stats ? stats.storage_backend : statsQuery.isLoading ? "..." : "—"}
          </p>
        </div>
        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">
            Active Types
          </span>
          <p className="mt-1 truncate font-mono-tabular text-xs text-[#CBD5E1]">
            {stats ? Object.keys(stats.memories_by_type).length : "—"} distinct types
          </p>
        </div>
        <div className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 px-4 py-3">
          <span className="text-[10px] uppercase tracking-wider text-[#64748B]">Scopes</span>
          <p className="mt-1 truncate font-mono-tabular text-xs text-[#CBD5E1]">
            {stats ? Object.keys(stats.scope_counts).join(", ") || "none" : "—"}
          </p>
        </div>
      </div>

      <div className="flex items-start gap-2 rounded-lg border border-slate-400/15 bg-[#161B24]/50 px-3 py-2 text-[11px] text-[#94A3B8]">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#38BDF8]" />
        <p className="leading-relaxed">
          FastAPI exposes create, paginated list, semantic search, consolidate, and delete for
          semantic memories (<code className="font-mono-tabular">/api/v1/memory*</code>). In-place
          edit/update (<code className="font-mono-tabular">PUT/PATCH</code>) is not exposed by the
          backend API.
        </p>
      </div>

      <div className="grid gap-5 xl:grid-cols-12 xl:items-start">
        {/* Left: Memory List with Pagination */}
        <section
          aria-label="Semantic memory records"
          className="min-w-0 rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-4 xl:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 pb-3">
            <div className="flex items-center gap-2">
              <Brain className="h-4 w-4 text-[#A78BFA]" />
              <h2 className="text-sm font-semibold text-[#F1F5F9]">Stored Memory Records</h2>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => void listQuery.refetch()}
              disabled={listQuery.isFetching}
            >
              Refresh
            </Button>
          </div>

          <div className="grid gap-2.5 sm:grid-cols-3">
            <div>
              <label htmlFor="memory-filter-scope" className="block text-[11px] text-[#94A3B8]">
                Scope Filter
              </label>
              <input
                id="memory-filter-scope"
                type="text"
                value={scopeFilter}
                onChange={(e) => {
                  setScopeFilter(e.target.value);
                  setOffset(0);
                }}
                placeholder="All scopes"
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
              />
            </div>

            <div>
              <label htmlFor="memory-filter-type" className="block text-[11px] text-[#94A3B8]">
                Type Filter
              </label>
              <select
                id="memory-filter-type"
                value={typeFilter}
                onChange={(e) => {
                  setTypeFilter(e.target.value as MemoryType | "");
                  setOffset(0);
                }}
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              >
                <option value="">All types</option>
                {MEMORY_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="memory-page-limit" className="block text-[11px] text-[#94A3B8]">
                Page Size (`limit`)
              </label>
              <select
                id="memory-page-limit"
                value={limit}
                onChange={(e) => {
                  setLimit(Number(e.target.value));
                  setOffset(0);
                }}
                className="mt-1 h-8 w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              >
                <option value={10}>10</option>
                <option value={20}>20</option>
                <option value={50}>50</option>
              </select>
            </div>
          </div>

          {listError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              Failed to load memories (HTTP {listError.status || "ERR"}): {listError.detail}
            </p>
          ) : null}

          {deleteError ? (
            <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
              Delete failed (HTTP {deleteError.status || "ERR"}): {deleteError.detail}
            </p>
          ) : null}

          {listQuery.isLoading ? (
            <p className="text-xs text-[#94A3B8]">Loading memories...</p>
          ) : memories.length === 0 ? (
            <div className="rounded-lg border border-dashed border-slate-400/20 bg-[#161B24]/40 p-5 text-center text-xs text-[#94A3B8]">
              No memory records returned for the current scope/type filter.
            </div>
          ) : (
            <ul className="max-h-[540px] space-y-2.5 overflow-y-auto pr-1">
              {memories.map((mem) => (
                <li
                  key={mem.id}
                  className="rounded-lg border border-slate-400/15 bg-[#161B24]/60 p-3 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="violet" className="font-mono-tabular">
                        {mem.memory_type}
                      </Badge>
                      <Badge variant="neutral" className="font-mono-tabular">
                        scope: {mem.scope_id}
                      </Badge>
                      <Badge variant="cyan" className="font-mono-tabular">
                        imp: {mem.importance.toFixed(2)}
                      </Badge>
                    </div>
                    <div className="flex items-center gap-1">
                      <CopyButton value={mem.id} label={`Copy memory ID ${mem.id}`} compact />
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setMemoryToDelete(mem)}
                        aria-label={`Delete memory ${mem.id}`}
                        className="h-7 px-2 text-[#94A3B8] hover:text-[#FCA5A5]"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  </div>

                  <p className="whitespace-pre-wrap break-words rounded border border-slate-400/10 bg-[#090B0F] p-2.5 text-xs text-[#F1F5F9]">
                    {mem.content}
                  </p>

                  <div className="flex flex-wrap items-center justify-between gap-2 font-mono-tabular text-[10px] text-[#64748B]">
                    <span className="break-all">id: {mem.id}</span>
                    <span>
                      created: {formatTimestampTime(mem.created_at)} · hits: {mem.access_count}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {/* Pagination Footer */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-400/15 pt-3 text-xs">
            <span className="font-mono-tabular text-[11px] text-[#94A3B8]">
              offset={offset} · returned={memories.length}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={offset === 0 || listQuery.isFetching}
                onClick={() => setOffset(Math.max(0, offset - limit))}
              >
                Previous
              </Button>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                disabled={memories.length < limit || listQuery.isFetching}
                onClick={() => setOffset(offset + limit)}
              >
                Next
              </Button>
            </div>
          </div>
        </section>

        {/* Right: Create, Semantic Search & Consolidation */}
        <div className="min-w-0 space-y-5 xl:col-span-5">
          {/* Create Memory */}
          <section
            aria-label="Create memory record"
            className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-3.5"
          >
            <div className="flex items-center gap-2 border-b border-slate-400/15 pb-3">
              <Plus className="h-4 w-4 text-[#38BDF8]" />
              <h2 className="text-sm font-semibold text-[#F1F5F9]">Store Memory</h2>
            </div>

            <form onSubmit={handleCreateSubmit} className="space-y-3" noValidate>
              <div className="space-y-1">
                <label htmlFor="memory-create-content" className="block text-xs text-[#CBD5E1]">
                  Content
                </label>
                <textarea
                  id="memory-create-content"
                  rows={3}
                  value={newContent}
                  onChange={(e) => setNewContent(e.target.value)}
                  placeholder="Fact, preference, or strategy to persist..."
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-2 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              <div className="grid gap-2.5 sm:grid-cols-3">
                <div className="space-y-1">
                  <label htmlFor="memory-create-scope" className="block text-[11px] text-[#94A3B8]">
                    Scope ID
                  </label>
                  <input
                    id="memory-create-scope"
                    type="text"
                    value={newScopeId}
                    onChange={(e) => setNewScopeId(e.target.value)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="memory-create-type" className="block text-[11px] text-[#94A3B8]">
                    Type
                  </label>
                  <select
                    id="memory-create-type"
                    value={newType}
                    onChange={(e) => setNewType(e.target.value as MemoryType)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  >
                    {MEMORY_TYPES.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="memory-create-importance"
                    className="block text-[11px] text-[#94A3B8]"
                  >
                    Importance (0–1)
                  </label>
                  <input
                    id="memory-create-importance"
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    value={newImportance}
                    onChange={(e) => setNewImportance(e.target.value)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
              </div>

              <div className="grid gap-2.5 sm:grid-cols-2">
                <div className="space-y-1">
                  <label htmlFor="memory-create-task-id" className="block text-[11px] text-[#94A3B8]">
                    Source Task ID (optional)
                  </label>
                  <input
                    id="memory-create-task-id"
                    type="text"
                    value={newSourceTaskId}
                    onChange={(e) => setNewSourceTaskId(e.target.value)}
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="memory-create-metadata" className="block text-[11px] text-[#94A3B8]">
                    Metadata JSON (optional)
                  </label>
                  <input
                    id="memory-create-metadata"
                    type="text"
                    value={newMetadataJson}
                    onChange={(e) => setNewMetadataJson(e.target.value)}
                    placeholder='{"source": "ops"}'
                    className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                  />
                </div>
              </div>

              {createValidationError ? (
                <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                  {createValidationError}
                </p>
              ) : null}

              {createError ? (
                <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                  Create failed (HTTP {createError.status || "ERR"}): {createError.detail}
                </p>
              ) : null}

              {createSuccessMsg ? (
                <p className="rounded-lg border border-[#22C55E]/30 bg-[#22C55E]/10 px-3 py-2 text-xs text-[#86EFAC] break-all">
                  {createSuccessMsg}
                </p>
              ) : null}

              <div className="flex justify-end">
                <Button type="submit" size="sm" disabled={createMutation.isPending}>
                  {createMutation.isPending ? "Saving Memory..." : "Create Memory"}
                </Button>
              </div>
            </form>
          </section>

          {/* Semantic Search */}
          <section
            aria-label="Semantic memory search"
            className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-3.5"
          >
            <div className="flex items-center gap-2 border-b border-slate-400/15 pb-3">
              <Search className="h-4 w-4 text-[#38BDF8]" />
              <h2 className="text-sm font-semibold text-[#F1F5F9]">Semantic Memory Search</h2>
            </div>

            <form onSubmit={handleSearchSubmit} className="space-y-3" noValidate>
              <div className="space-y-1">
                <label htmlFor="memory-search-query" className="block text-xs text-[#CBD5E1]">
                  Query
                </label>
                <input
                  id="memory-search-query"
                  type="text"
                  value={searchQueryText}
                  onChange={(e) => setSearchQueryText(e.target.value)}
                  placeholder="Semantic recall query..."
                  className="w-full rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 py-1.5 text-xs text-[#F1F5F9] placeholder:text-[#64748B] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              <div className="grid gap-2.5 sm:grid-cols-3">
                <input
                  id="memory-search-scope"
                  aria-label="Search scope ID"
                  type="text"
                  value={searchScopeId}
                  onChange={(e) => setSearchScopeId(e.target.value)}
                  placeholder="default"
                  className="rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                />
                <select
                  id="memory-search-type"
                  aria-label="Search memory type filter"
                  value={searchTypeFilter}
                  onChange={(e) => setSearchTypeFilter(e.target.value as MemoryType | "")}
                  className="rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                >
                  <option value="">Any type</option>
                  {MEMORY_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
                <input
                  id="memory-search-topk"
                  aria-label="Search top K"
                  type="number"
                  min={1}
                  max={50}
                  value={searchTopK}
                  onChange={(e) => setSearchTopK(Number(e.target.value) || 3)}
                  className="rounded-lg border border-slate-400/20 bg-[#090B0F] px-2.5 py-1.5 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
                />
              </div>

              {searchValidationError ? (
                <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                  {searchValidationError}
                </p>
              ) : null}

              {searchError ? (
                <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                  Search failed (HTTP {searchError.status || "ERR"}): {searchError.detail}
                </p>
              ) : null}

              <div className="flex justify-end">
                <Button type="submit" variant="secondary" size="sm" disabled={searchMutation.isPending}>
                  {searchMutation.isPending ? "Searching..." : "Search Memories"}
                </Button>
              </div>
            </form>

            {searchResult ? (
              <div className="space-y-2 border-t border-slate-400/15 pt-3">
                <p className="text-xs font-medium text-[#CBD5E1]">
                  Matches ({searchResult.count}) in scope <code className="font-mono-tabular">{searchResult.scope_id}</code>
                </p>
                {searchResult.results.length === 0 ? (
                  <p className="text-xs text-[#94A3B8]">No similar memories found.</p>
                ) : (
                  <ul className="max-h-56 space-y-2 overflow-y-auto pr-1">
                    {searchResult.results.map((item) => (
                      <li
                        key={item.memory.id}
                        className="rounded-md border border-slate-400/15 bg-[#161B24]/60 p-2.5 text-xs space-y-1"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-1.5 font-mono-tabular text-[10px]">
                          <Badge variant="violet">{item.memory.memory_type}</Badge>
                          <div className="flex items-center gap-1.5">
                            <Badge variant="cyan">score: {item.score.toFixed(3)}</Badge>
                            <Badge variant="emerald">sim: {item.similarity.toFixed(3)}</Badge>
                          </div>
                        </div>
                        <p className="whitespace-pre-wrap break-words text-[#F1F5F9]">
                          {item.memory.content}
                        </p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
          </section>

          {/* Consolidate Memories */}
          <section
            aria-label="Consolidate memories"
            className="rounded-xl border border-slate-400/15 bg-[#0F131A]/95 p-4 sm:p-5 space-y-3"
          >
            <div className="flex items-center gap-2">
              <Combine className="h-4 w-4 text-[#F59E0B]" />
              <h2 className="text-sm font-semibold text-[#F1F5F9]">Consolidate Scope</h2>
            </div>
            <p className="text-[11px] leading-relaxed text-[#94A3B8]">
              Removes expired records (`expires_at`) and merges near-duplicate memories above the
              server similarity threshold within the specified scope (`POST /api/v1/memory/consolidate`).
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="memory-consolidate-scope" className="sr-only">
                Scope ID to consolidate
              </label>
              <input
                id="memory-consolidate-scope"
                type="text"
                value={consolidateScope}
                onChange={(e) => setConsolidateScope(e.target.value)}
                placeholder="default"
                className="h-8 min-w-0 flex-1 rounded-lg border border-slate-400/20 bg-[#090B0F] px-3 font-mono-tabular text-xs text-[#F1F5F9] focus:border-[#38BDF8]/60 focus:outline-none"
              />
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setConfirmConsolidateOpen(true)}
                disabled={consolidateMutation.isPending}
              >
                Consolidate Memories
              </Button>
            </div>

            {consolidateError ? (
              <p role="alert" className="rounded-lg border border-[#EF4444]/35 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#FCA5A5]">
                Consolidation failed (HTTP {consolidateError.status || "ERR"}):{" "}
                {consolidateError.detail}
              </p>
            ) : null}

            {consolidationResult ? (
              <div className="grid grid-cols-3 gap-2 rounded-lg border border-[#22C55E]/25 bg-[#22C55E]/10 p-2.5 text-center font-mono-tabular text-xs">
                <div>
                  <span className="block text-[10px] text-[#94A3B8]">Expired</span>
                  <span className="font-semibold text-[#F1F5F9]">
                    {consolidationResult.expired_deleted}
                  </span>
                </div>
                <div>
                  <span className="block text-[10px] text-[#94A3B8]">Merged</span>
                  <span className="font-semibold text-[#F1F5F9]">
                    {consolidationResult.merged_count}
                  </span>
                </div>
                <div>
                  <span className="block text-[10px] text-[#94A3B8]">Remaining</span>
                  <span className="font-semibold text-[#86EFAC]">
                    {consolidationResult.remaining_count}
                  </span>
                </div>
              </div>
            ) : null}
          </section>
        </div>
      </div>

      {/* Delete Memory Confirmation */}
      <ConfirmDialog
        open={memoryToDelete !== null}
        onOpenChange={(open) => {
          if (!open) setMemoryToDelete(null);
        }}
        title="Delete Memory Record"
        description="Permanently deletes this semantic memory item from the backend store."
        detail={
          memoryToDelete ? `id: ${memoryToDelete.id}\nscope: ${memoryToDelete.scope_id}` : undefined
        }
        confirmLabel="Delete Memory"
        confirmVariant="destructive"
        isPending={deleteMutation.isPending}
        onConfirm={handleConfirmDelete}
      />

      {/* Consolidate Confirmation */}
      <ConfirmDialog
        open={confirmConsolidateOpen}
        onOpenChange={setConfirmConsolidateOpen}
        title="Confirm Memory Consolidation"
        description="Deletes expired records and merges duplicate memories within the target scope. Merged duplicates cannot be unmerged."
        detail={`scope_id: ${consolidateScope.trim() || "default"}`}
        confirmLabel="Run Consolidation"
        confirmVariant="default"
        isPending={consolidateMutation.isPending}
        onConfirm={handleConfirmConsolidate}
      />
    </div>
  );
}
