"use client";

import { useState } from "react";
import { motion } from "motion/react";
import { BookOpen, Brain, Database } from "lucide-react";
import { cn } from "@/lib/utils";
import { KnowledgeBasePanel } from "@/components/knowledge/KnowledgeBasePanel";
import { SemanticMemoryPanel } from "@/components/knowledge/SemanticMemoryPanel";

export function KnowledgeMemoryWorkspace() {
  const [section, setSection] = useState<"knowledge" | "memory">("knowledge");

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16 }}
      className="space-y-5"
    >
      <section className="rounded-xl border border-slate-400/15 bg-[#0F131A]/90 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-[#38BDF8]" />
              <h1 className="text-base font-semibold text-[#F1F5F9] sm:text-lg">
                Knowledge Base &amp; Semantic Memory
              </h1>
            </div>
            <p className="text-xs text-[#94A3B8]">
              Manage RAG documents, hybrid retrieval, grounded Q&amp;A citations, and persistent
              agent semantic memory records.
            </p>
          </div>

          <div
            role="tablist"
            aria-label="Knowledge and Memory sections"
            className="grid w-full grid-cols-2 rounded-xl border border-slate-400/15 bg-[#090B0F] p-1 sm:inline-flex sm:w-auto"
          >
            <button
              type="button"
              role="tab"
              id="tab-knowledge-corpus"
              aria-selected={section === "knowledge"}
              onClick={() => setSection("knowledge")}
              className={cn(
                "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors",
                section === "knowledge"
                  ? "bg-[#161B24] text-[#F1F5F9] ring-1 ring-[#38BDF8]/35"
                  : "text-[#94A3B8] hover:text-[#F1F5F9]",
              )}
            >
              <BookOpen className="h-3.5 w-3.5 text-[#38BDF8]" />
              Knowledge Base
            </button>

            <button
              type="button"
              role="tab"
              id="tab-semantic-memory"
              aria-selected={section === "memory"}
              onClick={() => setSection("memory")}
              className={cn(
                "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors",
                section === "memory"
                  ? "bg-[#161B24] text-[#F1F5F9] ring-1 ring-[#A78BFA]/35"
                  : "text-[#94A3B8] hover:text-[#F1F5F9]",
              )}
            >
              <Brain className="h-3.5 w-3.5 text-[#A78BFA]" />
              Semantic Memory
            </button>
          </div>
        </div>
      </section>

      {section === "knowledge" ? <KnowledgeBasePanel /> : <SemanticMemoryPanel />}
    </motion.div>
  );
}
