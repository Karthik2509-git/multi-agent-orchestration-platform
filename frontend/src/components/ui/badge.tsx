import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide transition-colors",
  {
    variants: {
      variant: {
        neutral: "border-slate-400/20 bg-[#161B24] text-[#94A3B8]",
        cyan: "border-[#38BDF8]/30 bg-[#38BDF8]/10 text-[#38BDF8]",
        emerald: "border-[#22C55E]/30 bg-[#22C55E]/10 text-[#4ADE80]",
        amber: "border-[#F59E0B]/35 bg-[#F59E0B]/10 text-[#FBBF24]",
        crimson: "border-[#EF4444]/35 bg-[#EF4444]/10 text-[#F87171]",
        violet: "border-[#A78BFA]/35 bg-[#A78BFA]/10 text-[#C4B5FD]",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant, className }))} {...props} />;
}
