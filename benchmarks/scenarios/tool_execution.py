"""Scenario C: Individual native, RAG, and MCP tool execution benchmarks."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, List
from unittest.mock import patch

import httpx

from benchmarks.config.loader import BenchmarkConfig
from benchmarks.reporting.metrics import ScenarioBenchmarkRecord
from benchmarks.scenarios.common import (
    build_benchmark_settings,
    release_chroma_handles,
    run_timed_case,
)
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService
from src.app.services.mcp_service import MCPService
from src.app.tools.calculator import CalculatorTool
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.guardrails import ToolGuardrails
from src.app.tools.http_tool import SafeHTTPGetTool
from src.app.tools.knowledge_search import KnowledgeSearchTool
from src.app.tools.registry import ToolRegistry


class _BenchHandler(BaseHTTPRequestHandler):
    """Minimal local HTTP server handler for deterministic HTTP tool benchmarking."""

    def do_GET(self) -> None:  # noqa: N802
        body = json.dumps({"status": "ok", "service": "benchmark-local-http"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _start_local_http_server() -> tuple[ThreadingHTTPServer, threading.Thread, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _BenchHandler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, port


async def run_tool_execution_benchmarks(config: BenchmarkConfig) -> List[ScenarioBenchmarkRecord]:
    """Benchmark Calculator, KnowledgeSearch, SafeHTTPGet, MCP tools, and guardrails."""
    records: List[ScenarioBenchmarkRecord] = []

    with tempfile.TemporaryDirectory(prefix="phase_h_tools_", ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        settings = build_benchmark_settings(tmp_path, mcp_enabled=True)
        guardrails = ToolGuardrails(
            max_input_size_bytes=settings.tool_max_input_size_bytes,
            max_output_size_bytes=settings.tool_max_output_size_bytes,
        )
        registry = ToolRegistry(
            guardrails=guardrails,
            tool_timeout_seconds=settings.tool_execution_timeout,
        )
        calc = CalculatorTool()
        http_tool = SafeHTTPGetTool(
            allowed_domains=["benchmark.example.com"],
            timeout=5.0,
            max_size_bytes=settings.tool_http_max_size_bytes,
        )

        # Seed isolated ChromaDB for KnowledgeSearchTool
        rag_dir = tmp_path / "chroma_tool_rag"
        vector_store = ChromaVectorStore(
            collection_name="bench_tool_kb",
            persist_directory=str(rag_dir),
        )
        rag_service = RAGService(
            vector_store=vector_store,
            embedding_provider=MockEmbeddingProvider(dimension=32),
            settings=settings,
        )
        for idx in range(50):
            await rag_service.ingest_text(
                content=f"Benchmark knowledge chunk {idx}: hybrid search uses BM25 and vector RRF.",
                filename=f"tool-kb-{idx}.txt",
                metadata={"source": "tool-bench"},
            )
        kb_tool = KnowledgeSearchTool(rag_service=rag_service)

        mcp_service = MCPService(settings)
        await mcp_service.initialize()
        server, thread, port = _start_local_http_server()

        try:
            registry.register(calc)
            registry.register(http_tool)
            registry.register(kb_tool)
            mcp_service.register_tools_into(registry)

            # 1. CalculatorTool
            async def _run_calc() -> bool:
                res = await registry.execute(
                    "calculator",
                    {"expression": "(128 * 32) / 4 + 19"},
                    context=ToolExecutionContext(max_tool_calls=5),
                )
                return res.success

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="calculator",
                    category="tool",
                    execution_mode="native-tool",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_calc,
                )
            )

            # 2. KnowledgeSearchTool (real ChromaDB + BM25 hybrid retrieval)
            async def _run_kb() -> bool:
                res = await registry.execute(
                    "knowledge_search",
                    {"query": "BM25 hybrid search RRF", "top_k": 5},
                    context=ToolExecutionContext(max_tool_calls=5),
                )
                return res.success

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="knowledge_search",
                    category="tool",
                    execution_mode="local-service",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_kb,
                )
            )

            # 3. SafeHTTPGetTool against controlled local HTTP test server without weakening
            # SSRF checks inside SafeHTTPGetTool: DNS resolves benchmark.example.com to a public
            # benchmark placeholder IP so _validate_ip runs cleanly, and benchmark transport maps
            # only that test IP connection to 127.0.0.1:<port>.
            real_getaddrinfo = socket.getaddrinfo
            real_async_client = httpx.AsyncClient

            def _bench_getaddrinfo(host: str, p: Any, *args: Any, **kwargs: Any) -> Any:
                if host == "benchmark.example.com":
                    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", int(p)))]
                return real_getaddrinfo(host, p, *args, **kwargs)

            class _LocalRoutedAsyncClient(httpx.AsyncClient):
                def stream(self, method: str, url: Any, *args: Any, **kwargs: Any) -> Any:
                    rewritten = str(url).replace("93.184.216.34", "127.0.0.1")
                    return super().stream(method, rewritten, *args, **kwargs)

            with (
                patch("socket.getaddrinfo", side_effect=_bench_getaddrinfo),
                patch("src.app.tools.http_tool.httpx.AsyncClient", new=_LocalRoutedAsyncClient),
            ):

                async def _run_http() -> bool:
                    res = await registry.execute(
                        "http_get",
                        {"url": f"http://benchmark.example.com:{port}/health"},
                        context=ToolExecutionContext(max_tool_calls=5),
                    )
                    return res.success

                records.append(
                    await run_timed_case(
                        scenario="tool_execution",
                        case_name="http_get_local_server",
                        category="tool",
                        execution_mode="local-test-server",
                        iterations=config.iterations,
                        warmup_iterations=config.warmup_iterations,
                        fn=_run_http,
                    )
                )

            # 4. SSRF loopback block verification (unpatched SafeHTTPGetTool)
            ssrf_tool = SafeHTTPGetTool(allowed_domains=["127.0.0.1"], timeout=2.0)

            async def _run_ssrf_block() -> bool:
                res = await ssrf_tool.execute(url=f"http://127.0.0.1:{port}/health")
                return (not res.success) and ("Forbidden IP" in (res.error or ""))

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="http_get_ssrf_blocked",
                    category="tool",
                    execution_mode="security-guardrail",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_ssrf_block,
                )
            )

            # 5. In-process MCP tool: mcp.local.calculator
            async def _run_mcp_calc() -> bool:
                res = await registry.execute(
                    "mcp.local.calculator",
                    {"expression": "42 + 58"},
                    context=ToolExecutionContext(max_tool_calls=5),
                )
                return res.success

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="mcp_local_calculator",
                    category="tool",
                    execution_mode="local-service",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_mcp_calc,
                )
            )

            # 6. In-process MCP tool: mcp.local.text_stats
            sample_text = "Multi-agent orchestration benchmarks verify throughput and latency."

            async def _run_mcp_text() -> bool:
                res = await registry.execute(
                    "mcp.local.text_stats",
                    {"text": sample_text},
                    context=ToolExecutionContext(max_tool_calls=5),
                )
                return res.success

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="mcp_local_text_stats",
                    category="tool",
                    execution_mode="local-service",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_mcp_text,
                )
            )

            # 7. Tool guardrail rejection overhead (oversized payload blocked cleanly)
            oversized_payload = "x" * (settings.tool_max_input_size_bytes + 512)

            async def _run_guardrail_reject() -> bool:
                res = await registry.execute(
                    "calculator",
                    {"expression": oversized_payload},
                    context=ToolExecutionContext(max_tool_calls=5),
                )
                return not res.success

            records.append(
                await run_timed_case(
                    scenario="tool_execution",
                    case_name="guardrail_oversized_rejection",
                    category="tool",
                    execution_mode="security-guardrail",
                    iterations=config.iterations,
                    warmup_iterations=config.warmup_iterations,
                    fn=_run_guardrail_reject,
                )
            )
            _ = real_async_client  # keep reference intact
        finally:
            await mcp_service.shutdown()
            server.shutdown()
            server.server_close()
            thread.join(timeout=2.0)
            release_chroma_handles(vector_store)

    return records
