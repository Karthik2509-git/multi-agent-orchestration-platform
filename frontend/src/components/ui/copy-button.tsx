"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

interface CopyButtonProps {
  value: string;
  label: string;
  compact?: boolean;
}

/** Shared clipboard copy button that copies the complete underlying value. */
export function CopyButton({ value, label, compact = false }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    if (typeof navigator === "undefined" || !navigator.clipboard) {
      return;
    }
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard write unavailable in restricted contexts
    }
  }

  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => void handleCopy()}
      aria-label={label}
      className={compact ? "h-7 px-2 text-[11px]" : "h-7 px-2.5 text-[11px]"}
    >
      {copied ? (
        <>
          <Check className="h-3 w-3 text-[#22C55E]" />
          {!compact ? "Copied" : null}
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" />
          {!compact ? "Copy" : null}
        </>
      )}
    </Button>
  );
}
