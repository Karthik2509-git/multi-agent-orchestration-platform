import type { Metadata } from "next";
import type { ReactNode } from "react";
import { Providers } from "@/components/providers/Providers";
import "./globals.css";

export const metadata: Metadata = {
  title: "Multi-Agent AI Operations Studio",
  description:
    "Operator control plane for LangGraph multi-agent orchestration, HITL governance, RAG knowledge, MCP capabilities, and runtime telemetry.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen bg-[#090B0F] text-[#F1F5F9] antialiased selection:bg-[#38BDF8]/25 selection:text-white">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
