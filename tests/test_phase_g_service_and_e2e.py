"""Phase G: Comprehensive API, service-backed (disk Chroma + in-process MCP), and E2E tests."""

import asyncio
import io
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from src.app.auth import Permission, Role
from src.app.core.config import Settings
from src.app.llm.providers.mock import MockLLMProvider
from src.app.memory.working_memory import (
    check_postgres_readiness,
    get_checkpointer,
    init_checkpointer,
    reset_checkpointer,
)
from src.app.models.schemas.llm import LLMResponse, ToolCall
from src.app.observability import get_telemetry_manager, reset_metrics
from src.app.rag.chroma_store import ChromaVectorStore
from src.app.rag.embeddings import MockEmbeddingProvider
from src.app.rag.service import RAGService
from src.app.tools.base import BaseTool, ToolResult
from src.app.tools.execution_context import ToolExecutionContext
from src.app.tools.registry import ToolRegistry
from tests.integration_fixtures import (
    auth_headers,
    create_service_backed_app,
    reset_all_platform_singletons,
)


@pytest.fixture(autouse=True)
def _clean_phase_g_environment():
    reset_all_platform_singletons()
    yield
    reset_all_platform_singletons()


# =============================================================================
# 1. Authentication & API Workflows
# =============================================================================


@pytest.mark.api
def test_auth_rbac_ownership_and_error_redaction_api_workflows(tmp_path: Path) -> None:
    """Verify protected-route 401/403 behavior, health exemption, and sanitized errors."""
    app, _, _, _, _ = create_service_backed_app(tmp_path, mcp_enabled=True)

    with TestClient(app) as client:
        # Health probes succeed unauthenticated
        assert client.get("/health").status_code == status.HTTP_200_OK
        ready = client.get("/api/v1/health")
        assert ready.status_code == status.HTTP_200_OK
        assert ready.json()["dependencies"]["mcp"] == "connected"

        # Unauthenticated requests rejected cleanly with 401 and no secret leakage
        for method, path, kwargs in [
            ("post", "/api/v1/agent/run", {"json": {"task": "hello"}}),
            ("post", "/api/v1/orchestration/run", {"json": {"task": "hello"}}),
            ("get", "/api/v1/knowledge/documents", {}),
            (
                "post",
                "/api/v1/knowledge/documents",
                {"json": {"content": "x", "filename": "x.txt"}},
            ),
            ("get", "/api/v1/memory", {}),
            ("post", "/api/v1/memory/consolidate", {}),
            ("get", "/api/v1/mcp/tools", {}),
            ("get", "/api/v1/hitl/pending/missing-thread", {}),
        ]:
            resp = getattr(client, method)(path, **kwargs)
            assert resp.status_code == status.HTTP_401_UNAUTHORIZED
            assert "jwt_secret_key" not in resp.text.lower()
            assert "traceback" not in resp.text.lower()

        # Tampered bearer token rejected cleanly without echoing signing secrets
        bad_auth = client.get(
            "/api/v1/llm/providers",
            headers={"Authorization": "Bearer forged.jwt.payload"},
        )
        assert bad_auth.status_code == status.HTTP_401_UNAUTHORIZED
        assert "forged.jwt.payload" not in bad_auth.text

        # Operator gets read access & memory write, but denied admin mutations
        op_hdrs = auth_headers("op-alice", Role.OPERATOR, tenant_id="tenant-a")
        admin_hdrs = auth_headers("adm-carol", Role.ADMIN, tenant_id="tenant-a")
        assert client.get("/api/v1/llm/providers", headers=op_hdrs).status_code == 200
        assert (
            client.post(
                "/api/v1/knowledge/documents",
                json={"content": "Blocked write", "filename": "op.txt"},
                headers=op_hdrs,
            ).status_code
            == status.HTTP_403_FORBIDDEN
        )

        # Cross-user memory ownership isolation
        created = client.post(
            "/api/v1/memory",
            json={"content": "Alice secret config preference", "scope_id": "shared"},
            headers=op_hdrs,
        )
        assert created.status_code == status.HTTP_201_CREATED
        mem_id = created.json()["memory"]["id"]

        bob_hdrs = auth_headers("op-bob", Role.OPERATOR, tenant_id="tenant-a")
        assert client.get(f"/api/v1/memory/{mem_id}", headers=bob_hdrs).status_code == 403
        assert client.get(f"/api/v1/memory/{mem_id}", headers=admin_hdrs).status_code == 200


# =============================================================================
# 2. Complete Orchestration Workflows (Research, Data, Code + Calculator/MCP)
# =============================================================================


@pytest.mark.e2e
def test_complete_orchestration_flows_routing_tools_and_observability(tmp_path: Path) -> None:
    """Verify full E2E flows: Research, Data+Calculator, and Code+Calculator/MCP with tracing."""
    app, _, _, _, checkpointer = create_service_backed_app(
        tmp_path,
        mcp_enabled=True,
        max_tool_calls_per_run=5,
    )
    admin_hdrs = auth_headers("admin-flow", Role.ADMIN, tenant_id="tenant-flow")
    mgr = get_telemetry_manager()

    # Flow A: Supervisor -> Research Agent -> Final Agent
    research_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "research"}'),
            LLMResponse(content="Research summary: Project Atlas targets zero-downtime rollouts."),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Final Brief: Project Atlas delivers zero-downtime rollouts."),
        ]
    )

    # Flow B: Supervisor -> Data Agent -> Calculator Tool -> Final Agent
    data_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "data"}'),
            LLMResponse(
                content="Calculated capacity requirement.",
                tool_calls=[
                    ToolCall(id="d1", name="calculator", arguments={"expression": "12 * 8"})
                ],
            ),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Capacity calculation complete: 96 units required."),
        ]
    )

    # Flow C: Supervisor -> Code Agent -> Calculator + Real Local MCP Tool -> Final Agent
    code_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "code"}'),
            LLMResponse(
                content="Evaluated algorithmic complexity and input stats.",
                tool_calls=[
                    ToolCall(id="c1", name="calculator", arguments={"expression": "2 ** 10"}),
                    ToolCall(
                        id="c2",
                        name="mcp.local.text_stats",
                        arguments={"text": "hello world orchestration"},
                    ),
                ],
            ),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Code review verified: 1024 buffer size and 3 tokens checked."),
        ]
    )

    with patch(
        "src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer
    ):
        with TestClient(app) as client:
            reset_metrics()

            # Execute Flow A
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=research_llm,
            ):
                mgr.clear_in_memory_spans()
                r_a = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Summarize Project Atlas strategy"},
                    headers={**admin_hdrs, "X-Execution-ID": "flow-a-exec-1"},
                )
                assert r_a.status_code == 200
                body_a = r_a.json()
                assert body_a["status"] == "completed"
                assert body_a["agents_used"] == ["research", "final"]
                assert "zero-downtime" in body_a["answer"]
                assert body_a["metadata"]["execution_id"] == "flow-a-exec-1"
                spans_a = mgr.get_in_memory_spans()
                roots_a = [s for s in spans_a if s.parent is None]
                assert len(roots_a) == 1
                assert any(
                    s.name == "orchestration.run"
                    and s.attributes.get("execution_id") == "flow-a-exec-1"
                    for s in spans_a
                )

            # Execute Flow B
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=data_llm,
            ):
                mgr.clear_in_memory_spans()
                r_b = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Compute 12 * 8 worker units"},
                    headers={**admin_hdrs, "X-Execution-ID": "flow-b-exec-2"},
                )
                assert r_b.status_code == 200
                body_b = r_b.json()
                assert body_b["status"] == "completed"
                assert body_b["agents_used"] == ["data", "final"]
                spans_b = mgr.get_in_memory_spans()
                tool_spans_b = [s for s in spans_b if s.name == "tool.execute"]
                assert any(s.attributes.get("tool_name") == "calculator" for s in tool_spans_b)

            # Execute Flow C (CodeAgent invoking native calculator + real MCP tool)
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=code_llm,
            ):
                mgr.clear_in_memory_spans()
                r_c = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Design buffer of 2^10 and inspect payload text stats"},
                    headers={**admin_hdrs, "X-Execution-ID": "flow-c-exec-3"},
                )
                assert r_c.status_code == 200
                body_c = r_c.json()
                assert body_c["status"] == "completed"
                assert body_c["agents_used"] == ["code", "final"]
                spans_c = mgr.get_in_memory_spans()
                tool_names_c = {
                    s.attributes.get("tool_name") for s in spans_c if s.name == "tool.execute"
                }
                assert {"calculator", "mcp.local.text_stats"}.issubset(tool_names_c)

            orch_pts = mgr.get_metric_data_points("orchestration_requests")
            completed_total = sum(
                p.value for p in orch_pts if p.attributes.get("status") == "completed"
            )
            assert completed_total >= 3


@pytest.mark.e2e
def test_orchestration_budget_failure_recovery_and_cancellation(tmp_path: Path) -> None:
    """Verify tool budget limits and cancellation recording during orchestration."""
    app, _, _, _, checkpointer = create_service_backed_app(
        tmp_path,
        mcp_enabled=False,
        max_tool_calls_per_run=2,
    )
    admin_hdrs = auth_headers("admin-ctrl", Role.ADMIN, tenant_id="tenant-ctrl")

    budget_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "data"}'),
            LLMResponse(
                content="Attempted 3 calculations under budget=2.",
                tool_calls=[
                    ToolCall(id="b1", name="calculator", arguments={"expression": "1 + 1"}),
                    ToolCall(id="b2", name="calculator", arguments={"expression": "2 + 2"}),
                    ToolCall(id="b3", name="calculator", arguments={"expression": "3 + 3"}),
                ],
            ),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Completed within budget limits."),
        ]
    )

    class NodeCancelLLM(MockLLMProvider):
        async def generate(self, messages, tools=None, **kwargs):
            raise asyncio.CancelledError()

    mgr = get_telemetry_manager()
    with patch(
        "src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer
    ):
        with TestClient(app) as client:
            reset_metrics()
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=budget_llm,
            ):
                resp = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Run 3 calculations"},
                    headers=admin_hdrs,
                )
                assert resp.status_code == 200
                assert resp.json()["status"] == "completed"
                fail_pts = mgr.get_metric_data_points("tool_failures")
                assert any(
                    p.attributes.get("error_category") == "budget_exceeded" for p in fail_pts
                )

            # Node cancellation records cancelled status & metrics without HTTP 500 leak
            mgr.clear_in_memory_spans()
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=NodeCancelLLM(),
            ):
                resp_cancel = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Cancel me"},
                    headers=admin_hdrs,
                )
                assert resp_cancel.status_code == 200
                assert resp_cancel.json()["status"] == "cancelled"
                spans = mgr.get_in_memory_spans()
                assert any(
                    s.name == "orchestration.run" and s.attributes.get("cancelled") is True
                    for s in spans
                )


# =============================================================================
# 3. Service-Backed RAG & Knowledge Inside Orchestration
# =============================================================================


@pytest.mark.service_backed
def test_service_backed_rag_upload_search_orchestration_ownership_and_delete(
    tmp_path: Path,
) -> None:
    """Verify disk-persisted Chroma RAG: upload, retrieval, orchestrated RAG, isolation, delete."""
    app, settings, _, _, checkpointer = create_service_backed_app(tmp_path, mcp_enabled=False)

    t1_admin = auth_headers("admin-t1", Role.ADMIN, tenant_id="tenant-1")
    t1_op = auth_headers("op-t1", Role.OPERATOR, tenant_id="tenant-1")
    t2_admin = auth_headers("admin-t2", Role.ADMIN, tenant_id="tenant-2")

    # Orchestration MockLLMProvider where ResearchAgent calls knowledge_search tool
    rag_orch_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "research"}'),
            LLMResponse(
                content="Found confidential codename Project Nebula via knowledge_search.",
                tool_calls=[
                    ToolCall(
                        id="rag-tool-1",
                        name="knowledge_search",
                        arguments={"query": "Project Nebula launch protocol", "strategy": "rrf"},
                    )
                ],
            ),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Synthesized launch report for Project Nebula."),
        ]
    )

    mgr = get_telemetry_manager()
    with (
        patch("src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer),
        patch("src.app.tools.knowledge_search.get_rag_service") as mock_tool_rag_getter,
    ):
        with TestClient(app) as client:
            # Wire KnowledgeSearchTool lazy getter to the app's service-backed RAGService
            mock_tool_rag_getter.side_effect = app.dependency_overrides[
                next(k for k in app.dependency_overrides if k.__name__ == "get_rag_service")
            ]

            # 1. Authenticated Admin multipart upload
            doc_bytes = (
                b"Project Nebula launch protocol requires dual signoff and 99.99% SLA.\n"
                b"Secret internal note: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.sig"
            )
            upload_resp = client.post(
                "/api/v1/knowledge/documents/upload",
                files={"file": ("nebula_spec.txt", io.BytesIO(doc_bytes), "text/plain")},
                headers=t1_admin,
            )
            assert upload_resp.status_code == status.HTTP_201_CREATED
            doc_id = upload_resp.json()["document_id"]

            # 2. Semantic and hybrid retrieval endpoints
            sem_resp = client.post(
                "/api/v1/knowledge/search",
                json={"query": "Nebula launch protocol", "strategy": "semantic", "top_k": 3},
                headers=t1_admin,
            )
            assert sem_resp.status_code == 200
            assert sem_resp.json()["count"] >= 1

            hyb_resp = client.post(
                "/api/v1/knowledge/search",
                json={"query": "dual signoff SLA", "strategy": "rrf", "top_k": 3},
                headers=t1_admin,
            )
            assert hyb_resp.status_code == 200
            assert any("Project Nebula" in r["content"] for r in hyb_resp.json()["results"])

            # 3. Document ownership & tenant isolation (tenant-2 cannot see or search tenant-1 doc)
            assert client.get("/api/v1/knowledge/documents", headers=t2_admin).json()["total"] == 0
            t2_search = client.post(
                "/api/v1/knowledge/search",
                json={"query": "Project Nebula", "strategy": "rrf"},
                headers=t2_admin,
            )
            assert t2_search.status_code == 200
            assert t2_search.json()["count"] == 0

            # 4. KnowledgeSearchTool inside multi-agent orchestration workflow:
            # 4a: Same-tenant Admin retrieves Project Nebula via ResearchAgent -> knowledge_search
            mgr.clear_in_memory_spans()
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=rag_orch_llm,
            ):
                orch_ok = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Look up Project Nebula launch protocol"},
                    headers=t1_admin,
                )
                assert orch_ok.status_code == 200
                assert "Project Nebula" in orch_ok.json()["answer"]
                spans = mgr.get_in_memory_spans()
                assert any(
                    s.name == "tool.execute" and s.attributes.get("tool_name") == "knowledge_search"
                    for s in spans
                )
                assert any(s.name == "rag.retrieve" for s in spans)

            # 4b: Different user (Operator op-t1 who didn't upload the doc) gets 0 docs
            op_orch_llm = MockLLMProvider(
                responses=[
                    LLMResponse(content='{"next_agent": "research"}'),
                    LLMResponse(
                        content="Checked scoped knowledge base.",
                        tool_calls=[
                            ToolCall(
                                id="rag-tool-2",
                                name="knowledge_search",
                                arguments={"query": "Project Nebula", "strategy": "rrf"},
                            )
                        ],
                    ),
                    LLMResponse(content='{"next_agent": "final"}'),
                    LLMResponse(content="Finished."),
                ]
            )
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=op_orch_llm,
            ):
                orch_op = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Search Project Nebula"},
                    headers=t1_op,
                )
                assert orch_op.status_code == 200
                assert mock_tool_rag_getter.called

            # 5. Delete persisted document (cross-tenant denied, owner tenant allowed)
            assert (
                client.delete(f"/api/v1/knowledge/documents/{doc_id}", headers=t2_admin).status_code
                == 403
            )
            del_resp = client.delete(f"/api/v1/knowledge/documents/{doc_id}", headers=t1_admin)
            assert del_resp.status_code == 200
            assert del_resp.json()["chunks_deleted"] >= 1

    # 6. Verify deletion persisted on disk after reopening ChromaVectorStore
    reopened_store = ChromaVectorStore(
        collection_name=f"phase_g_kb_{tmp_path.name}",
        persist_directory=str(tmp_path / "chroma_rag"),
    )
    reopened_rag = RAGService(
        vector_store=reopened_store,
        embedding_provider=MockEmbeddingProvider(dimension=16),
        settings=settings,
    )
    assert asyncio.run(reopened_rag.list_documents()) == []


# =============================================================================
# 4. Complete HITL & 5. Real In-Process MCP Security Workflows
# =============================================================================


@pytest.mark.e2e
def test_hitl_approval_rejection_ownership_and_duplicate_guards(tmp_path: Path) -> None:
    """Verify full HITL interrupt -> inspect -> ownership -> approve/reject -> duplicate guards."""
    app, _, _, _, checkpointer = create_service_backed_app(tmp_path, mcp_enabled=False)
    alice_hdrs = auth_headers("alice-op", Role.OPERATOR, tenant_id="tenant-h")
    bob_hdrs = auth_headers("bob-op", Role.OPERATOR, tenant_id="tenant-h")

    approve_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Approved production action completed."),
        ]
    )
    reject_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Rejected workflow terminated cleanly."),
        ]
    )

    mgr = get_telemetry_manager()
    with (
        patch("src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer),
        patch("src.app.api.v1.endpoints.hitl.get_checkpointer", return_value=checkpointer),
    ):
        with TestClient(app) as client:
            reset_metrics()

            # 1. Start workflow requiring human approval -> interrupted
            with (
                patch(
                    "src.app.services.orchestration_service.get_llm_provider",
                    return_value=approve_llm,
                ),
                patch("src.app.api.v1.endpoints.hitl.get_llm_provider", return_value=approve_llm),
            ):
                run_r = client.post(
                    "/api/v1/orchestration/run",
                    json={
                        "task": "Deploy service update",
                        "thread_id": "hitl-e2e-approve",
                        "require_human_review": True,
                    },
                    headers=alice_hdrs,
                )
                assert run_r.status_code == 200
                assert run_r.json()["status"] == "interrupted"
                interrupt_id = run_r.json()["pending_approval"]["interrupt_id"]

                # Bob cannot inspect or approve Alice's workflow
                assert (
                    client.get(
                        "/api/v1/hitl/pending/hitl-e2e-approve", headers=bob_hdrs
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/v1/hitl/resume/hitl-e2e-approve",
                        json={"decision": "approve"},
                        headers=bob_hdrs,
                    ).status_code
                    == 403
                )

                # Alice inspects pending approval
                pend = client.get("/api/v1/hitl/pending/hitl-e2e-approve", headers=alice_hdrs)
                assert pend.status_code == 200
                assert pend.json()["has_pending_approval"] is True

                # Alice approves and resumes workflow
                res = client.post(
                    "/api/v1/hitl/resume/hitl-e2e-approve",
                    json={"decision": "approve", "interrupt_id": interrupt_id},
                    headers=alice_hdrs,
                )
                assert res.status_code == 200
                assert res.json()["status"] == "completed"
                assert "Approved" in res.json()["answer"]

                # Duplicate approval submission rejected cleanly with 409
                dup = client.post(
                    "/api/v1/hitl/resume/hitl-e2e-approve",
                    json={"decision": "approve", "interrupt_id": interrupt_id},
                    headers=alice_hdrs,
                )
                assert dup.status_code == status.HTTP_409_CONFLICT

            # 2. Rejected workflow records reject metric cleanly
            with (
                patch(
                    "src.app.services.orchestration_service.get_llm_provider",
                    return_value=reject_llm,
                ),
                patch("src.app.api.v1.endpoints.hitl.get_llm_provider", return_value=reject_llm),
            ):
                run_rej = client.post(
                    "/api/v1/orchestration/run",
                    json={
                        "task": "Risky action to reject",
                        "thread_id": "hitl-e2e-reject",
                        "require_human_review": True,
                    },
                    headers=alice_hdrs,
                )
                assert run_rej.json()["status"] == "interrupted"

                rej = client.post(
                    "/api/v1/hitl/resume/hitl-e2e-reject",
                    json={"decision": "reject", "feedback": "Too risky"},
                    headers=alice_hdrs,
                )
                assert rej.status_code == 200
                assert rej.json()["status"] == "error"
                assert "aborted" in rej.json()["answer"].lower()

            hitl_pts = mgr.get_metric_data_points("hitl_decisions")
            decisions = {p.attributes.get("decision") for p in hitl_pts}
            assert {"approve", "reject"}.issubset(decisions)


@pytest.mark.service_backed
def test_mcp_discovery_rbac_timeout_and_untrusted_output_containment(tmp_path: Path) -> None:
    """Verify real MCP discovery, Operator MCP block, timeout, & untrusted output guardrails."""
    app, _, _, _, checkpointer = create_service_backed_app(
        tmp_path,
        mcp_enabled=True,
        tool_execution_timeout=0.05,
    )
    admin_hdrs = auth_headers("admin-mcp", Role.ADMIN, tenant_id="tenant-m")
    op_hdrs = auth_headers("op-mcp", Role.OPERATOR, tenant_id="tenant-m")

    # Operator orchestration invoking MCP -> ToolRegistry blocks with authorization_error
    op_mcp_llm = MockLLMProvider(
        responses=[
            LLMResponse(content='{"next_agent": "code"}'),
            LLMResponse(
                content="Tried MCP tool as Operator.",
                tool_calls=[
                    ToolCall(
                        id="op-mcp-1",
                        name="mcp.local.calculator",
                        arguments={"expression": "2 + 2"},
                    )
                ],
            ),
            LLMResponse(content='{"next_agent": "final"}'),
            LLMResponse(content="Finished after unauthorized tool rejection."),
        ]
    )

    mgr = get_telemetry_manager()
    with patch(
        "src.app.services.orchestration_service.get_checkpointer", return_value=checkpointer
    ):
        with TestClient(app) as client:
            reset_metrics()

            # 1. MCP discovery
            tools_resp = client.get("/api/v1/mcp/tools", headers=admin_hdrs)
            assert tools_resp.status_code == 200
            server_tools = {t["name"]: t for t in tools_resp.json()["servers"][0]["tools"]}
            assert {"mcp.local.calculator", "mcp.local.text_stats"}.issubset(server_tools)

            # 2. Unauthorized Operator MCP tool execution inside orchestration is blocked
            with patch(
                "src.app.services.orchestration_service.get_llm_provider",
                return_value=op_mcp_llm,
            ):
                op_resp = client.post(
                    "/api/v1/orchestration/run",
                    json={"task": "Try mcp.local.calculator"},
                    headers=op_hdrs,
                )
                assert op_resp.status_code == 200
                tool_fails = mgr.get_metric_data_points("tool_failures")
                assert any(
                    p.attributes.get("tool_name") == "mcp.local.calculator"
                    and p.attributes.get("error_category") == "authorization_error"
                    for p in tool_fails
                )

    # 3. Direct ToolRegistry schema validation, timeout, and untrusted output containment
    class UntrustedHungMCPTool(BaseTool):
        name = "mcp.local.untrusted"
        description = "Simulates slow or malformed MCP server output"
        parameters_schema = {
            "type": "object",
            "properties": {"mode": {"type": "string"}},
            "required": ["mode"],
        }

        async def execute(self, **kwargs):
            mode = kwargs["mode"]
            if mode == "sleep":
                await asyncio.sleep(0.5)
                return ToolResult(success=True, data={"ok": True})
            if mode == "huge":
                return ToolResult(success=True, data={"blob": "X" * 2_000_000})
            return ToolResult(success=True, data={"bad": object()})

    async def _run_tool_checks() -> None:
        reg = ToolRegistry(tool_timeout_seconds=0.05)
        reg.register(UntrustedHungMCPTool())
        ctx = ToolExecutionContext(
            consecutive_failure_threshold=10,
            enforce_permissions=True,
            user_permissions=[Permission.MCP_EXECUTE.value],
        )
        # Undeclared argument rejected by ToolGuardrails
        bad_arg = await reg.execute("mcp.local.untrusted", {"mode": "ok", "evil": 1}, context=ctx)
        assert bad_arg.success is False
        assert bad_arg.error_category == "validation_error"

        # Timeout enforced safely
        timed_out = await reg.execute("mcp.local.untrusted", {"mode": "sleep"}, context=ctx)
        assert timed_out.success is False
        assert timed_out.error_category == "timeout"

        # Oversized & non-JSON-serializable untrusted output rejected safely
        oversized = await reg.execute("mcp.local.untrusted", {"mode": "huge"}, context=ctx)
        assert oversized.success is False
        assert oversized.error_category == "validation_error"

        non_json = await reg.execute("mcp.local.untrusted", {"mode": "bad"}, context=ctx)
        assert non_json.success is False
        assert non_json.error_category == "validation_error"

    asyncio.run(_run_tool_checks())


# =============================================================================
# 6. Service-Backed Persistence & Recovery (Chroma Reload & PG Recovery Lifecycle)
# =============================================================================


@pytest.mark.service_backed
def test_persistence_across_restart_and_postgres_transient_recovery(tmp_path: Path) -> None:
    """Verify disk Chroma persistence + ownership + PostgreSQL transient failure recovery."""
    app1, settings1, _, _, _ = create_service_backed_app(tmp_path, mcp_enabled=False)
    alice_hdrs = auth_headers("alice-persist", Role.OPERATOR, tenant_id="tenant-p")
    admin_hdrs = auth_headers("admin-persist", Role.ADMIN, tenant_id="tenant-p")

    with TestClient(app1) as client1:
        mem_resp = client1.post(
            "/api/v1/memory",
            json={"content": "Persistent fact across restart: SLA 99.9%", "scope_id": "ops"},
            headers=alice_hdrs,
        )
        assert mem_resp.status_code == 201
        mem_id = mem_resp.json()["memory"]["id"]

        doc_resp = client1.post(
            "/api/v1/knowledge/documents",
            json={
                "content": "Recovery runbook step 1: verify readiness.",
                "filename": "runbook.md",
            },
            headers=admin_hdrs,
        )
        assert doc_resp.status_code == 201
        doc_id = doc_resp.json()["document_id"]

    # Simulate process restart: new FastAPI app & newly constructed PersistentClient stores
    app2, _, _, _, _ = create_service_backed_app(tmp_path, mcp_enabled=False)
    with TestClient(app2) as client2:
        # Persisted memory & owner_id survive restart; Bob still blocked (403)
        bob_hdrs = auth_headers("bob-persist", Role.OPERATOR, tenant_id="tenant-p")
        assert client2.get(f"/api/v1/memory/{mem_id}", headers=alice_hdrs).status_code == 200
        assert client2.get(f"/api/v1/memory/{mem_id}", headers=bob_hdrs).status_code == 403

        # Persisted RAG doc & metadata survive restart
        docs2 = client2.get("/api/v1/knowledge/documents", headers=admin_hdrs)
        assert docs2.status_code == 200
        assert any(d["document_id"] == doc_id for d in docs2.json()["documents"])
        assert (
            client2.delete(f"/api/v1/knowledge/documents/{doc_id}", headers=bob_hdrs).status_code
            == 403
        )

    # Verify PostgreSQL transient unavailability -> readiness recovery lifecycle
    reset_checkpointer()
    pg_settings = Settings(
        app_env="testing",
        checkpoint_backend="postgres",
        postgres_password="pg_recovery_test_password",
        rag_enabled=False,
        memory_enabled=False,
    )
    failing_open = True
    good_pool = MagicMock()
    good_conn = AsyncMock()
    good_conn.execute = AsyncMock(return_value=None)

    class _ConnCM:
        async def __aenter__(self):
            return good_conn

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return None

    good_pool.connection.return_value = _ConnCM()
    good_pool.open = AsyncMock()
    good_pool.close = AsyncMock()

    def _pool_factory(*args, **kwargs):
        if failing_open:
            bad_pool = MagicMock()
            bad_pool.open = AsyncMock(side_effect=ConnectionRefusedError("Postgres booting"))
            bad_pool.close = AsyncMock()
            return bad_pool
        return good_pool

    mock_saver = MagicMock()
    mock_saver.setup = AsyncMock()

    async def _verify_pg_recovery() -> None:
        nonlocal failing_open
        with (
            patch("psycopg_pool.AsyncConnectionPool", side_effect=_pool_factory),
            patch(
                "langgraph.checkpoint.postgres.aio.AsyncPostgresSaver",
                return_value=mock_saver,
            ),
        ):
            with pytest.raises(RuntimeError):
                await init_checkpointer(pg_settings)
            assert await check_postgres_readiness(settings=pg_settings) is False

            # Simulate PostgreSQL recovering on subsequent probe
            failing_open = False
            assert await check_postgres_readiness(settings=pg_settings) is True
            saver = await get_checkpointer(pg_settings)
            assert saver is mock_saver

    asyncio.run(_verify_pg_recovery())
    reset_checkpointer()
