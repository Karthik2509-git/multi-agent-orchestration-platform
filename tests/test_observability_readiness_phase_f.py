"""Phase F tests: Observability lifecycle, trace propagation, metrics, redaction, and readiness."""

import asyncio
import logging
from io import StringIO
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter

from src.app.core.config import Settings, get_settings
from src.app.core.logging import (
    CorrelationAndRedactionFilter,
    SanitizingFormatter,
    get_logger,
    reset_execution_id,
    set_execution_id,
)
from src.app.llm.providers.mock import MockLLMProvider
from src.app.main import create_app
from src.app.memory.working_memory import reset_checkpointer
from src.app.models.schemas.llm import LLMResponse, ToolCall
from src.app.observability import (
    get_telemetry_manager,
    init_telemetry,
    redact_sensitive_text,
    reset_metrics,
    shutdown_telemetry,
    trace_span,
)
from src.app.observability.redaction import sanitize_attributes, sanitize_error
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService
from src.app.services.mcp_service import reset_mcp_service
from src.app.services.orchestration_service import run_orchestrated_task
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.http_tool import SafeHTTPGetTool
from src.app.tools.registry import ToolRegistry


@pytest.fixture(autouse=True)
def _clean_phase_f_state():
    reset_checkpointer()
    reset_mcp_service()
    yield
    reset_checkpointer()
    reset_mcp_service()


def test_execution_and_trace_propagation_across_http_and_orchestration() -> None:
    """Verify consistent correlation/trace IDs and hierarchy across HTTP and orchestration."""
    settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        telemetry_enabled=True,
        telemetry_exporter="memory",
        auth_mode="dev",
        auth_dev_bypass_enabled=True,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    mock_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "data"}'),
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCall(id="c1", name="calculator", arguments={"expression": "6 * 7"})
                ],
                usage={"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
            ),
            LLMResponse(content="Computed 42."),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Final answer is 42."),
        ]
    )

    mgr = get_telemetry_manager()
    with patch("src.app.services.orchestration_service.get_llm_provider", return_value=mock_llm):
        with TestClient(app) as client:
            mgr.clear_in_memory_spans()
            resp = client.post(
                "/api/v1/orchestration/run",
                json={"task": "Multiply 6 by 7"},
                headers={"X-Execution-ID": "exec-corr-001"},
            )
            assert resp.status_code == status.HTTP_200_OK
            assert resp.headers.get("X-Execution-ID") == "exec-corr-001"
            trace_id_hdr = resp.headers.get("X-Trace-ID")
            assert trace_id_hdr and len(trace_id_hdr) == 32
            assert resp.json()["metadata"]["execution_id"] == "exec-corr-001"

            spans = mgr.get_in_memory_spans()
            roots = [s for s in spans if s.parent is None]
            assert len(roots) == 1
            root_trace = roots[0].context.trace_id
            assert format(root_trace, "032x") == trace_id_hdr

            orch_span = next(s for s in spans if s.name == "orchestration.run")
            assert orch_span.attributes.get("execution_id") == "exec-corr-001"
            assert orch_span.context.trace_id == root_trace

            for expected_name in (
                "supervisor.decide_route",
                "agent.execute",
                "llm.call",
                "tool.execute",
            ):
                matching = [s for s in spans if s.name == expected_name]
                assert matching, f"Missing expected span '{expected_name}'"
                assert all(s.context.trace_id == root_trace for s in matching)


def test_single_agent_trace_and_metrics_hierarchy() -> None:
    """Verify /api/v1/agent/run emits agent.task parent span and single-agent metrics."""
    settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        telemetry_enabled=True,
        telemetry_exporter="memory",
        auth_mode="dev",
        auth_dev_bypass_enabled=True,
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    mock_llm = MockLLMProvider(
        responses=[
            LLMResponse(
                content=None,
                tool_calls=[
                    ToolCall(id="tc1", name="calculator", arguments={"expression": "2 + 3"})
                ],
            ),
            LLMResponse(content="Result is 5."),
        ]
    )

    mgr = get_telemetry_manager()
    with patch("src.app.services.agent_service.get_llm_provider", return_value=mock_llm):
        with TestClient(app) as client:
            mgr.clear_in_memory_spans()
            resp = client.post(
                "/api/v1/agent/run",
                json={"task": "Add 2 + 3"},
                headers={"X-Execution-ID": "agent-exec-99"},
            )
            assert resp.status_code == status.HTTP_200_OK
            assert resp.headers.get("X-Execution-ID") == "agent-exec-99"

            spans = mgr.get_in_memory_spans()
            agent_span = next(s for s in spans if s.name == "agent.task")
            assert agent_span.attributes.get("execution_id") == "agent-exec-99"
            tool_span = next(s for s in spans if s.name == "tool.execute")
            assert tool_span.context.trace_id == agent_span.context.trace_id
            assert tool_span.parent is not None
            assert tool_span.parent.span_id == agent_span.context.span_id

            agent_pts = mgr.get_metric_data_points("agent_executions")
            assert any(
                p.attributes.get("agent_name") == "tool_calling"
                and p.attributes.get("status") == "success"
                for p in agent_pts
            )


@pytest.mark.asyncio
async def test_cancellation_recorded_on_spans_and_metrics() -> None:
    """Verify asyncio.CancelledError sets span status/attributes and cancellation metrics."""
    init_telemetry(Settings(telemetry_enabled=True, telemetry_exporter="memory"))
    reset_metrics()
    mgr = get_telemetry_manager()
    mgr.clear_in_memory_spans()

    with pytest.raises(asyncio.CancelledError):
        async with trace_span("cancel.test"):
            raise asyncio.CancelledError()

    spans = mgr.get_in_memory_spans()
    assert len(spans) == 1
    assert spans[0].status.status_code.name == "ERROR"
    assert spans[0].attributes.get("error.type") == "CancelledError"
    assert spans[0].attributes.get("cancelled") is True

    class CancellingProvider(MockLLMProvider):
        async def generate(self, messages, tools=None, **kwargs):
            raise asyncio.CancelledError()

    mgr.clear_in_memory_spans()
    resp_node_cancel = await run_orchestrated_task(
        task="Trigger node cancel",
        settings=Settings(
            app_env="testing",
            checkpoint_backend="memory",
            memory_enabled=False,
            rag_enabled=False,
        ),
        provider=CancellingProvider(),
        checkpointer=MemorySaver(),
    )
    assert resp_node_cancel.status == "cancelled"

    # Also verify direct task cancellation raises asyncio.CancelledError and records metrics/span
    class SlowProvider(MockLLMProvider):
        async def generate(self, messages, tools=None, **kwargs):
            await asyncio.sleep(5)
            return LLMResponse(content='{"next_agent": "final"}')

    bg = asyncio.create_task(
        run_orchestrated_task(
            task="Trigger external cancel",
            settings=Settings(
                app_env="testing",
                checkpoint_backend="memory",
                memory_enabled=False,
                rag_enabled=False,
            ),
            provider=SlowProvider(),
            checkpointer=MemorySaver(),
        )
    )
    await asyncio.sleep(0.05)
    bg.cancel()
    with pytest.raises(asyncio.CancelledError):
        await bg

    req_pts = mgr.get_metric_data_points("orchestration_requests")
    assert any(p.attributes.get("status") == "cancelled" for p in req_pts)
    fail_pts = mgr.get_metric_data_points("orchestration_failures")
    assert any(p.attributes.get("error_category") == "cancelled" for p in fail_pts)
    shutdown_telemetry()


@pytest.mark.asyncio
async def test_tool_authorization_failure_and_rag_strategy_metrics() -> None:
    """Verify tool authorization_error and RAG retrieval strategies record exact metric labels."""
    init_telemetry(Settings(telemetry_enabled=True, telemetry_exporter="memory"))
    reset_metrics()
    mgr = get_telemetry_manager()

    registry = ToolRegistry()
    registry.register(SafeHTTPGetTool(allowed_domains=["example.com"]))
    ctx = ToolExecutionContext(enforce_permissions=True, user_permissions=["agent:run"])
    res = await registry.execute("http_get", {"url": "https://example.com"}, context=ctx)
    assert res.success is False
    assert res.error_category == "authorization_error"

    tool_fails = mgr.get_metric_data_points("tool_failures")
    assert any(
        p.attributes.get("tool_name") == "http_get"
        and p.attributes.get("error_category") == "authorization_error"
        for p in tool_fails
    )

    store = ChromaVectorStore(collection_name="phase_f_rag_metrics", ephemeral=True)
    rag = RAGService(
        vector_store=store,
        embedding_provider=MockEmbeddingProvider(dimension=16),
        settings=Settings(rag_enabled=True, rag_embedding_provider="mock"),
    )
    await rag.ingest_text("Observability telemetry verification doc.", filename="obs.txt")
    await rag.retrieve("telemetry", strategy="rrf")
    await rag.retrieve("telemetry", strategy="bm25")

    rag_pts = mgr.get_metric_data_points("rag_retrievals")
    strategies = {p.attributes.get("strategy") for p in rag_pts}
    assert {"rrf", "bm25"}.issubset(strategies)
    shutdown_telemetry()


def test_structured_logging_correlation_and_sensitive_redaction() -> None:
    """Verify logs emit trace_id + execution_id and redact tokens, API keys, and DSN passwords."""
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    log_format = (
        "%(levelname)s | trace_id=%(trace_id)s | execution_id=%(execution_id)s | %(message)s"
    )
    handler.setFormatter(SanitizingFormatter(log_format))
    handler.addFilter(CorrelationAndRedactionFilter())

    test_logger = get_logger("phase_f.redaction_test")
    test_logger.setLevel(logging.INFO)
    test_logger.addHandler(handler)
    test_logger.propagate = False

    fake_jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJhbGljZSJ9.signaturepart"
    exec_token = set_execution_id("corr-log-777")
    try:
        test_logger.info(
            "Calling upstream with Authorization=Bearer %s key=sk-secretkey1234567890 db=postgresql://admin:MySecretPass!@db:5432/app",
            fake_jwt,
        )
        try:
            raise RuntimeError(f"Upstream failure for Bearer {fake_jwt} and sk-anotherkey987654321")
        except RuntimeError:
            test_logger.exception("Caught internal failure")
    finally:
        test_logger.removeHandler(handler)
        reset_execution_id(exec_token)

    output = stream.getvalue()
    assert "execution_id=corr-log-777" in output
    assert fake_jwt not in output
    assert "MySecretPass!" not in output
    assert "sk-secretkey1234567890" not in output
    assert "sk-anotherkey987654321" not in output
    assert "[REDACTED]" in output or "[REDACTED_JWT]" in output

    clean_attrs = sanitize_attributes(
        {
            "authorization": f"Bearer {fake_jwt}",
            "note": f"token {fake_jwt} with sk-abcdef123456789012",
            "prompt": "raw user secret prompt",
        }
    )
    assert "authorization" not in clean_attrs
    assert fake_jwt not in str(clean_attrs.get("note", ""))
    assert "prompt_chars" in clean_attrs
    assert "prompt" not in clean_attrs

    clean_err = sanitize_error(RuntimeError("postgresql://pg:Sup3rSecret@host:5432/db"))
    assert "Sup3rSecret" not in clean_err["error.message"]
    assert "Sup3rSecret" not in redact_sensitive_text("postgresql://pg:Sup3rSecret@host:5432/db")


def test_telemetry_repeated_cycles_duplicate_init_and_exporter_failure_isolation() -> None:
    """Verify idempotent init, flush on shutdown, repeated cycles, and failing exporter safety."""
    settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        telemetry_enabled=True,
        telemetry_exporter="memory",
        telemetry_service_name="cycle-test-service",
        auth_mode="dev",
        auth_dev_bypass_enabled=True,
    )
    mgr = init_telemetry(settings)
    first_exporter = mgr._in_memory_exporter
    # Duplicate init with identical config does not recreate or wipe active exporter
    init_telemetry(settings)
    assert mgr._in_memory_exporter is first_exporter

    # Repeated FastAPI lifespan cycles keep HTTP + child span tracing working cleanly
    for cycle in range(2):
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings
        mock_llm = MockLLMProvider(
            responses=[
                LLMResponse(content='{"next_agent": "final"}'),
                LLMResponse(content=f"Cycle {cycle} done."),
            ]
        )
        with patch(
            "src.app.services.orchestration_service.get_llm_provider", return_value=mock_llm
        ):
            with TestClient(app) as client:
                mgr.clear_in_memory_spans()
                resp = client.post("/api/v1/orchestration/run", json={"task": f"Cycle {cycle}"})
                assert resp.status_code == status.HTTP_200_OK
                spans = mgr.get_in_memory_spans()
                assert any(s.parent is None for s in spans)
                assert any(s.name == "orchestration.run" for s in spans)
        assert mgr.is_enabled is False

    # Failing exporter must never raise into request execution or shutdown
    class BrokenExporter(SpanExporter):
        def export(self, spans):
            raise RuntimeError("OTLP collector unreachable")

        def force_flush(self, timeout_millis=30000):
            raise RuntimeError("Flush error")

        def shutdown(self):
            raise RuntimeError("Shutdown error")

    from src.app.observability.telemetry import _SafeSpanExporter

    init_telemetry(settings)
    mgr._delegating_processor.set_delegate(SimpleSpanProcessor(_SafeSpanExporter(BrokenExporter())))
    tracer = mgr.get_tracer()
    with tracer.start_as_current_span("resilient.span"):
        pass
    shutdown_telemetry()
    assert mgr.is_enabled is False


def test_readiness_checks_mcp_llm_and_health_auth_policy() -> None:
    """Verify /health and /api/v1/health auth exemption and MCP/LLM/Redis readiness reporting."""
    # Unauthenticated health endpoints succeed even in strict JWT mode
    jwt_settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        llm_provider="mock",
        auth_mode="jwt",
        jwt_secret_key="secret-with-at-least-32-characters-for-tests!",
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: jwt_settings
    with TestClient(app) as client:
        assert client.get("/health").status_code == status.HTTP_200_OK
        r_ready = client.get("/api/v1/health")
        assert r_ready.status_code == status.HTTP_200_OK
        deps = r_ready.json()["dependencies"]
        assert deps["llm_provider"] == "ready (mock)"
        assert deps["mcp"] == "disabled"
        assert deps["redis"] == "non_critical"

    # Production readiness fails 503 if active LLM provider is missing credentials
    prod_missing_llm = Settings(
        _env_file=None,
        app_env="production",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        llm_provider="openai",
        openai_api_key="",
        auth_mode="jwt",
        jwt_secret_key="secret-with-at-least-32-characters-for-prod!!",
    )
    app_prod = create_app()
    app_prod.dependency_overrides[get_settings] = lambda: prod_missing_llm
    with TestClient(app_prod) as client:
        assert client.get("/health").status_code == status.HTTP_200_OK
        r_prod_ready = client.get("/api/v1/health")
        assert r_prod_ready.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert r_prod_ready.json()["status"] == "unhealthy"
        assert r_prod_ready.json()["dependencies"]["llm_provider"] == "unconfigured (openai)"

    # MCP enabled & initialized -> 200; MCP enabled & uninitialized/disconnected -> 503
    reset_mcp_service()
    mcp_settings = Settings(
        app_env="testing",
        checkpoint_backend="memory",
        memory_enabled=False,
        rag_enabled=False,
        llm_provider="mock",
        mcp_enabled=True,
        mcp_local_server_enabled=True,
        auth_mode="dev",
        auth_dev_bypass_enabled=True,
    )
    app_mcp = create_app()
    app_mcp.dependency_overrides[get_settings] = lambda: mcp_settings
    with TestClient(app_mcp) as client:
        ok_resp = client.get("/api/v1/health")
        assert ok_resp.status_code == status.HTTP_200_OK
        assert ok_resp.json()["dependencies"]["mcp"] == "connected"

    # After TestClient exit (or uninitialized MCP), MCP reports uninitialized -> 503
    reset_mcp_service()
    mock_uninit_mcp = MagicMock()
    mock_uninit_mcp._is_initialized = False
    mock_uninit_mcp.get_health.return_value = MagicMock(servers={})
    mock_uninit_mcp.initialize = AsyncMock()
    mock_uninit_mcp.shutdown = AsyncMock()
    with patch("src.app.services.mcp_service.get_mcp_service", return_value=mock_uninit_mcp):
        with TestClient(app_mcp) as client:
            bad_mcp_resp = client.get("/api/v1/health")
            assert bad_mcp_resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
            assert bad_mcp_resp.json()["dependencies"]["mcp"] == "uninitialized"
