import type { ReactNode } from "react";
import { StudioShell } from "@/components/layout/StudioShell";

export default function StudioGroupLayout({ children }: { children: ReactNode }) {
  return <StudioShell>{children}</StudioShell>;
}
