"use client";

import "@xyflow/react/dist/style.css";

import { useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  getViewportForBounds,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useReactFlowStoreApi,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { AlertCircle, CheckCircle2, CircleDashed, GitBranch, PauseCircle, Play } from "lucide-react";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";

export type StudioGraphNodeStatus =
  | "idle"
  | "visited"
  | "hub_active"
  | "paused"
  | "unvisited";

export interface StudioNodeData extends Record<string, unknown> {
  label: string;
  role: string;
  backendKey: string;
  state: StudioGraphNodeStatus;
  detailNote: string;
  hasLeftHandle?: boolean;
  hasRightHandle?: boolean;
  targetPosition?: Position;
  sourcePosition?: Position;
  compact?: boolean;
}

type StudioFlowNode = Node<StudioNodeData, "studioNode">;

const NODE_STYLE_MAP: Record<
  StudioGraphNodeStatus,
  { border: string; bg: string; badge: "neutral" | "emerald" | "cyan" | "amber"; tag: string }
> = {
  idle: {
    border: "border-slate-400/20",
    bg: "bg-[#161B24]/90",
    badge: "neutral",
    tag: "Idle",
  },
  visited: {
    border: "border-[#22C55E]/60",
    bg: "bg-[#22C55E]/10",
    badge: "emerald",
    tag: "Visited",
  },
  hub_active: {
    border: "border-[#38BDF8]/55",
    bg: "bg-[#38BDF8]/10",
    badge: "cyan",
    tag: "Coordinator",
  },
  paused: {
    border: "border-[#F59E0B]/70",
    bg: "bg-[#F59E0B]/10",
    badge: "amber",
    tag: "Paused (HITL)",
  },
  unvisited: {
    border: "border-slate-400/15 border-dashed",
    bg: "bg-[#0F131A]/85 opacity-70",
    badge: "neutral",
    tag: "Not Visited",
  },
};

function StudioGraphNode({ data, selected }: NodeProps<StudioFlowNode>) {
  const visual = NODE_STYLE_MAP[data.state];
  const targetPos = data.targetPosition ?? Position.Left;
  const sourcePos = data.sourcePosition ?? Position.Right;

  return (
    <div
      className={cn(
        data.compact
          ? "w-[140px] rounded-xl border px-2.5 py-2 text-left transition-colors shadow-sm"
          : "min-w-[146px] rounded-xl border px-3 py-2 text-left transition-colors shadow-sm",
        visual.border,
        visual.bg,
        selected && "ring-2 ring-[#38BDF8]/70",
      )}
    >
      {data.hasLeftHandle ? (
        <Handle
          type="target"
          position={targetPos}
          className="!h-2 !w-2 !border-slate-400/40 !bg-[#38BDF8]"
        />
      ) : null}

      <div
        className={cn(
          "flex justify-between gap-1",
          data.compact ? "flex-col items-start" : "items-center gap-2",
        )}
      >
        <span
          className={cn(
            "font-semibold tracking-tight text-[#F1F5F9]",
            data.compact ? "text-[11.5px] leading-tight" : "text-[13px]",
          )}
        >
          {data.label}
        </span>
        <Badge
          variant={visual.badge}
          className="shrink-0 whitespace-nowrap px-1.5 py-0 text-[8.5px] uppercase"
        >
          {visual.tag}
        </Badge>
      </div>
      <p
        className={cn(
          "mt-1 leading-snug text-[#CBD5E1]/85",
          data.compact ? "text-[10px]" : "text-[11px]",
        )}
      >
        {data.role}
      </p>

      {data.hasRightHandle ? (
        <Handle
          type="source"
          position={sourcePos}
          className="!h-2 !w-2 !border-slate-400/40 !bg-[#38BDF8]"
        />
      ) : null}
    </div>
  );
}

const NODE_TYPES = { studioNode: StudioGraphNode };
const DESKTOP_FIT_VIEW_OPTIONS = { padding: "8%" as const, includeHiddenNodes: true };
const COMPACT_FIT_VIEW_OPTIONS = { padding: "6%" as const, includeHiddenNodes: true };

function GraphViewportFitter({
  stateKey,
  compact,
  minZoom,
  maxZoom,
  canvasWidth,
  canvasHeight,
  userAdjustedRef,
}: {
  stateKey: string;
  compact: boolean;
  minZoom: number;
  maxZoom: number;
  canvasWidth: number;
  canvasHeight: number;
  userAdjustedRef: MutableRefObject<boolean>;
}) {
  const { viewportStore, nodesStore, optionsStore } = useReactFlowStoreApi();
  const nodesInitialized = useNodesInitialized({ includeHiddenNodes: true });

  useEffect(() => {
    if (canvasWidth <= 0 || canvasHeight <= 0 || userAdjustedRef.current) {
      return;
    }
    const rafId = window.requestAnimationFrame(() => {
      if (userAdjustedRef.current) {
        return;
      }
      const { nodeLookup } = nodesStore.getState();
      if (nodeLookup.size === 0) {
        return;
      }

      let minX = Number.POSITIVE_INFINITY;
      let minY = Number.POSITIVE_INFINITY;
      let maxX = Number.NEGATIVE_INFINITY;
      let maxY = Number.NEGATIVE_INFINITY;

      for (const internalNode of nodeLookup.values()) {
        const w = internalNode.measured?.width ?? internalNode.width ?? 0;
        const h = internalNode.measured?.height ?? internalNode.height ?? 0;
        if (w <= 0 || h <= 0) {
          return;
        }
        const x = internalNode.internals.positionAbsolute.x;
        const y = internalNode.internals.positionAbsolute.y;
        if (x < minX) minX = x;
        if (y < minY) minY = y;
        if (x + w > maxX) maxX = x + w;
        if (y + h > maxY) maxY = y + h;
      }

      if (!Number.isFinite(minX) || maxX <= minX || maxY <= minY) {
        return;
      }

      viewportStore.setState({ width: canvasWidth, height: canvasHeight });
      const padding = compact
        ? COMPACT_FIT_VIEW_OPTIONS.padding
        : DESKTOP_FIT_VIEW_OPTIONS.padding;
      const nextViewport = getViewportForBounds(
        { x: minX, y: minY, width: maxX - minX, height: maxY - minY },
        canvasWidth,
        canvasHeight,
        minZoom,
        maxZoom,
        padding,
      );
      const { panZoom } = optionsStore.getState();
      if (panZoom) {
        void panZoom.setViewport(nextViewport);
      }
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [
    nodesInitialized,
    stateKey,
    compact,
    minZoom,
    maxZoom,
    canvasWidth,
    canvasHeight,
    viewportStore,
    nodesStore,
    optionsStore,
    userAdjustedRef,
  ]);

  return null;
}

export interface ExecutionGraphProps {
  agentsUsed: string[];
  status: string | null;
  pendingApproval: Record<string, unknown> | null | undefined;
  isRunning: boolean;
  elapsedSeconds: number;
  hasRun: boolean;
}

export function ExecutionGraph({
  agentsUsed,
  status,
  pendingApproval,
  isRunning,
  elapsedSeconds,
  hasRun,
}: ExecutionGraphProps) {
  const [selectedNodeId, setSelectedNodeId] = useState<string>("supervisor");
  const canvasContainerRef = useRef<HTMLDivElement>(null);
  const userAdjustedRef = useRef<boolean>(false);
  const [isCompactLayout, setIsCompactLayout] = useState<boolean>(false);
  const [canvasSize, setCanvasSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 0,
  });

  useEffect(() => {
    const el = canvasContainerRef.current;
    if (!el) {
      return;
    }
    const syncLayout = () => {
      const width = Math.round(el.clientWidth);
      const height = Math.round(el.clientHeight);
      if (width > 0 && height > 0) {
        const nextCompact = width < 540;
        setIsCompactLayout((prevCompact) => {
          if (prevCompact !== nextCompact) {
            userAdjustedRef.current = false;
          }
          return nextCompact;
        });
        setCanvasSize((prev) =>
          prev.width === width && prev.height === height ? prev : { width, height },
        );
      }
    };
    syncLayout();
    if (typeof ResizeObserver === "undefined") {
      return;
    }
    const observer = new ResizeObserver(syncLayout);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const normalizedAgents = useMemo(
    () => new Set(agentsUsed.map((name) => name.trim().toLowerCase())),
    [agentsUsed],
  );
  const normalizedStatus = (status || "").trim().toLowerCase();
  const isInterrupted = normalizedStatus === "interrupted" || Boolean(pendingApproval);
  const isCompleted = hasRun && !isRunning && normalizedStatus === "completed";
  const isError = hasRun && !isRunning && normalizedStatus === "error";

  const nodes: StudioFlowNode[] = useMemo(() => {
    const specialistState = (agentKey: string): StudioGraphNodeStatus => {
      if (!hasRun) {
        return "idle";
      }
      return normalizedAgents.has(agentKey) ? "visited" : "unvisited";
    };

    const startState: StudioGraphNodeStatus = !hasRun ? "idle" : "visited";
    const supervisorState: StudioGraphNodeStatus = !hasRun ? "idle" : "hub_active";
    const finalState: StudioGraphNodeStatus = !hasRun
      ? "idle"
      : isInterrupted
        ? "paused"
        : normalizedAgents.has("final") || isCompleted
          ? "visited"
          : "unvisited";
    const endState: StudioGraphNodeStatus = !hasRun
      ? "idle"
      : isInterrupted
        ? "unvisited"
        : isCompleted || isError
          ? "visited"
          : "unvisited";

    const pos = (desktop: { x: number; y: number }, compact: { x: number; y: number }) =>
      isCompactLayout ? compact : desktop;

    return [
      {
        id: "start",
        type: "studioNode",
        position: pos({ x: 0, y: 102 }, { x: 0, y: 0 }),
        data: {
          label: "START",
          role: "Entry & memory pre-check",
          backendKey: "start",
          state: startState,
          detailNote: hasRun
            ? "Execution initialized (backend retrieves scope memory prior to supervisor routing)."
            : "Awaiting orchestration submission.",
          hasRightHandle: true,
          sourcePosition: Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "supervisor",
        type: "studioNode",
        position: pos({ x: 184, y: 102 }, { x: 184, y: 0 }),
        data: {
          label: "Supervisor",
          role: "Conditional router",
          backendKey: "supervisor",
          state: supervisorState,
          detailNote: hasRun
            ? "Evaluated specialist routing decisions. Exact routing rationale and step count are not returned by POST /api/v1/orchestration/run."
            : "Routes between specialists or proceeds to HITL approval_gate + Final Agent.",
          hasLeftHandle: true,
          hasRightHandle: true,
          targetPosition: Position.Left,
          sourcePosition: isCompactLayout ? Position.Bottom : Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "research",
        type: "studioNode",
        position: pos({ x: 410, y: 0 }, { x: 0, y: 98 }),
        data: {
          label: "Research Agent",
          role: "Web & knowledge synthesis",
          backendKey: "research",
          state: specialistState("research"),
          detailNote:
            specialistState("research") === "visited"
              ? "Present in response `agents_used`. Individual specialist output is not returned separately by the API."
              : hasRun
                ? "Not present in response `agents_used` for this run."
                : "Conditional specialist branch.",
          hasLeftHandle: true,
          hasRightHandle: true,
          targetPosition: isCompactLayout ? Position.Right : Position.Left,
          sourcePosition: Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "data",
        type: "studioNode",
        position: pos({ x: 410, y: 84 }, { x: 0, y: 186 }),
        data: {
          label: "Data Agent",
          role: "Quantitative analysis",
          backendKey: "data",
          state: specialistState("data"),
          detailNote:
            specialistState("data") === "visited"
              ? "Present in response `agents_used`. Individual specialist output is not returned separately by the API."
              : hasRun
                ? "Not present in response `agents_used` for this run."
                : "Conditional specialist branch.",
          hasLeftHandle: true,
          hasRightHandle: true,
          targetPosition: isCompactLayout ? Position.Right : Position.Left,
          sourcePosition: Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "code",
        type: "studioNode",
        position: pos({ x: 410, y: 168 }, { x: 0, y: 274 }),
        data: {
          label: "Code Agent",
          role: "Code & verification",
          backendKey: "code",
          state: specialistState("code"),
          detailNote:
            specialistState("code") === "visited"
              ? "Present in response `agents_used`. Individual specialist output is not returned separately by the API."
              : hasRun
                ? "Not present in response `agents_used` for this run."
                : "Conditional specialist branch.",
          hasLeftHandle: true,
          hasRightHandle: true,
          targetPosition: isCompactLayout ? Position.Right : Position.Left,
          sourcePosition: Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "final",
        type: "studioNode",
        position: pos({ x: 410, y: 256 }, { x: 184, y: 348 }),
        data: {
          label: "Final Agent",
          role: isInterrupted ? "Paused at HITL gate" : "Answer synthesis",
          backendKey: "final",
          state: finalState,
          detailNote: isInterrupted
            ? "Workflow paused at `approval_gate` before final synthesis. Inspect & resume this thread in the HITL panel."
            : finalState === "visited"
              ? "Synthesized final response via Final Agent."
              : "Synthesizes final answer after supervisor routes through approval_gate.",
          hasLeftHandle: true,
          hasRightHandle: true,
          targetPosition: isCompactLayout ? Position.Top : Position.Left,
          sourcePosition: isCompactLayout ? Position.Bottom : Position.Right,
          compact: isCompactLayout,
        },
      },
      {
        id: "end",
        type: "studioNode",
        position: pos({ x: 604, y: 256 }, { x: 184, y: 432 }),
        data: {
          label: "END",
          role: isError ? "Terminated (error)" : "Workflow exit",
          backendKey: "end",
          state: endState,
          detailNote: isInterrupted
            ? "Execution has not reached END while awaiting HITL decision."
            : hasRun
              ? `Terminal API status: ${status ?? "completed"}.`
              : "Terminal node after synthesis.",
          hasLeftHandle: true,
          targetPosition: isCompactLayout ? Position.Top : Position.Left,
          compact: isCompactLayout,
        },
      },
    ];
  }, [hasRun, normalizedAgents, isInterrupted, isCompleted, isError, status, isCompactLayout]);

  const edges: Edge[] = useMemo(() => {
    const buildEdge = (
      id: string,
      source: string,
      target: string,
      opts: {
        label?: string;
        active?: boolean;
        paused?: boolean;
        conditional?: boolean;
        type?: "default" | "smoothstep" | "straight";
      },
    ): Edge => {
      const stroke = opts.paused
        ? "#F59E0B"
        : opts.active
          ? "#22C55E"
          : "rgba(148, 163, 184, 0.28)";
      return {
        id,
        type: opts.type ?? "default",
        source,
        target,
        label: opts.label,
        labelStyle: {
          fill: opts.paused ? "#FBBF24" : opts.active ? "#86EFAC" : "#CBD5E1",
          fontSize: isCompactLayout ? 9 : 10,
          fontFamily: "var(--font-mono)",
        },
        labelBgStyle: { fill: "#090B0F", fillOpacity: 0.92 },
        labelBgPadding: [5, 2],
        labelBgBorderRadius: 4,
        style: {
          stroke,
          strokeWidth: opts.active || opts.paused ? 2 : 1.25,
          strokeDasharray: opts.conditional && !opts.active && !opts.paused ? "5 4" : undefined,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: stroke,
          width: 14,
          height: 14,
        },
      };
    };

    return [
      buildEdge("start-supervisor", "start", "supervisor", {
        label: "init",
        active: hasRun,
        type: "straight",
      }),
      buildEdge("supervisor-research", "supervisor", "research", {
        label: isCompactLayout ? "cond." : "conditional",
        active: normalizedAgents.has("research"),
        conditional: true,
        type: "smoothstep",
      }),
      buildEdge("research-supervisor", "research", "supervisor", {
        active: normalizedAgents.has("research"),
        conditional: true,
      }),
      buildEdge("supervisor-data", "supervisor", "data", {
        label: isCompactLayout ? "cond." : "conditional",
        active: normalizedAgents.has("data"),
        conditional: true,
        type: isCompactLayout ? "smoothstep" : "straight",
      }),
      buildEdge("data-supervisor", "data", "supervisor", {
        active: normalizedAgents.has("data"),
        conditional: true,
      }),
      buildEdge("supervisor-code", "supervisor", "code", {
        label: isCompactLayout ? "cond." : "conditional",
        active: normalizedAgents.has("code"),
        conditional: true,
        type: "smoothstep",
      }),
      buildEdge("code-supervisor", "code", "supervisor", {
        active: normalizedAgents.has("code"),
        conditional: true,
      }),
      buildEdge("supervisor-final", "supervisor", "final", {
        label: isInterrupted ? "HITL gate paused" : "approval_gate",
        active: hasRun && !isInterrupted,
        paused: isInterrupted,
        conditional: true,
        type: isCompactLayout ? "straight" : "smoothstep",
      }),
      buildEdge("final-end", "final", "end", {
        active: isCompleted || isError,
        type: "straight",
      }),
    ];
  }, [hasRun, normalizedAgents, isInterrupted, isCompleted, isError, isCompactLayout]);

  const selectedNode = nodes.find((n) => n.id === selectedNodeId) ?? nodes[1];
  const activeFitOptions = isCompactLayout ? COMPACT_FIT_VIEW_OPTIONS : DESKTOP_FIT_VIEW_OPTIONS;

  return (
    <section
      aria-label="Multi-agent post-execution topology graph"
      className="min-w-0 max-w-full rounded-xl border border-slate-400/15 bg-[#0F131A]/95 overflow-hidden"
    >
      {/* Header & Honest Disclosure */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-400/15 px-4 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <GitBranch className="h-4 w-4 shrink-0 text-[#38BDF8]" />
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-[#F1F5F9]">
              LangGraph Topology & Post-Execution Path
            </h3>
            <p className="text-[11px] text-[#94A3B8]">
              {isRunning
                ? "Request active — path reconstructs once backend returns agents_used."
                : "Post-execution reconstruction from backend agents_used, status & approval_gate."}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isRunning ? (
            <Badge variant="cyan" className="font-mono-tabular">
              <Play className="h-3 w-3" />
              Running · {elapsedSeconds.toFixed(1)}s
            </Badge>
          ) : isInterrupted ? (
            <Badge variant="amber">
              <PauseCircle className="h-3 w-3" />
              Paused (HITL Interrupt)
            </Badge>
          ) : isCompleted ? (
            <Badge variant="emerald">
              <CheckCircle2 className="h-3 w-3" />
              Reconstructed
            </Badge>
          ) : (
            <Badge variant="neutral">
              <CircleDashed className="h-3 w-3" />
              Standby
            </Badge>
          )}
        </div>
      </div>

      {isCompactLayout ? (
        <div className="flex items-center justify-between gap-2 border-b border-slate-400/10 bg-[#0B0E14] px-4 py-1.5 font-mono-tabular text-[10px] text-[#94A3B8]">
          <span>Compact mobile view</span>
          <span>Drag to pan · +/- to zoom</span>
        </div>
      ) : null}

      {/* XYFlow interactive canvas */}
      <div
        ref={canvasContainerRef}
        className="relative h-[490px] sm:h-[330px] xl:h-[340px] w-full bg-[#090B0F]"
      >
        <ReactFlowProvider key={isCompactLayout ? "compact" : "desktop"}>
          <GraphViewportFitter
            stateKey={`${hasRun}-${normalizedStatus}-${agentsUsed.join(",")}`}
            compact={isCompactLayout}
            minZoom={isCompactLayout ? 0.6 : 0.35}
            maxZoom={1.85}
            canvasWidth={canvasSize.width}
            canvasHeight={canvasSize.height}
            userAdjustedRef={userAdjustedRef}
          />
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            onNodeClick={(_, node) => setSelectedNodeId(node.id)}
            onMoveStart={(event) => {
              if (event) {
                userAdjustedRef.current = true;
              }
            }}
            fitView
            fitViewOptions={activeFitOptions}
            proOptions={{ hideAttribution: true }}
            nodesDraggable={false}
            nodesConnectable={false}
            elementsSelectable
            panOnDrag
            zoomOnPinch
            minZoom={isCompactLayout ? 0.6 : 0.35}
            maxZoom={1.85}
          >
            <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#1E2532" />
            <Controls
              showInteractive={false}
              onZoomIn={() => {
                userAdjustedRef.current = true;
              }}
              onZoomOut={() => {
                userAdjustedRef.current = true;
              }}
              onFitView={() => {
                userAdjustedRef.current = false;
              }}
            />
          </ReactFlow>
        </ReactFlowProvider>
      </div>

      {/* Accessible node selector + honest API boundary explanation */}
      <div className="border-t border-slate-400/15 bg-[#0F131A] px-4 py-3 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Select graph node details">
            {nodes.map((node) => (
              <button
                key={node.id}
                type="button"
                onClick={() => setSelectedNodeId(node.id)}
                className={cn(
                  "rounded-md border px-2 py-1 text-[11px] font-mono-tabular transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#38BDF8]/60",
                  selectedNodeId === node.id
                    ? "border-[#38BDF8]/50 bg-[#38BDF8]/15 text-[#7DD3FC]"
                    : "border-slate-400/15 bg-[#161B24] text-[#94A3B8] hover:text-[#F1F5F9]",
                )}
              >
                {node.data.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 text-[10px] text-[#94A3B8]">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#22C55E]" /> Visited
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#38BDF8]" /> Coordinator
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#F59E0B]" /> HITL Pause
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full border border-dashed border-slate-400/60" /> Conditional / Unvisited
            </span>
          </div>
        </div>

        <div className="flex items-start gap-2 rounded-lg border border-slate-400/10 bg-[#161B24]/70 px-3 py-2 text-xs">
          <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#94A3B8]" />
          <div className="min-w-0">
            <p className="font-medium text-[#CBD5E1]">
              {selectedNode.data.label} — {NODE_STYLE_MAP[selectedNode.data.state].tag}
            </p>
            <p className="text-[11px] text-[#94A3B8]">{selectedNode.data.detailNote}</p>
            <p className="mt-1 text-[10px] text-[#94A3B8]">
              Note: Intermediate agent outputs, hop ordering, and supervisor routing reasoning are not
              exposed by <code className="font-mono-tabular text-[#CBD5E1]">POST /api/v1/orchestration/run</code>.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
}
