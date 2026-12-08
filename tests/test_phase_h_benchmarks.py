"""Unit and offline smoke integration tests for the Phase H benchmarking framework."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from benchmarks.config.loader import (
    BenchmarkConfig,
    RegressionThresholds,
    load_benchmark_config,
)
from benchmarks.reporting.metrics import (
    BenchmarkSuiteReport,
    ProcessTelemetrySampler,
    ScenarioBenchmarkRecord,
    collect_environment_metadata,
    compare_against_baseline,
    compute_latency_stats,
    export_csv,
    export_json,
    load_baseline,
    read_process_memory,
    save_baseline,
)
from benchmarks.reporting.report_generator import generate_markdown_report
from benchmarks.reporting.visualization import generate_all_charts
from benchmarks.runners.benchmark_runner import main as benchmark_main
from benchmarks.runners.load_runner import main as load_main
from benchmarks.scenarios.common import InstrumentedLLMProvider
from benchmarks.scenarios.failure_recovery import run_failure_recovery_benchmarks
from benchmarks.scenarios.rag_retrieval import run_rag_retrieval_benchmarks
from benchmarks.scenarios.tool_execution import run_tool_execution_benchmarks
from src.app.llm.providers.mock import MockLLMProvider
from src.app.models.schemas.llm import LLMResponse


@pytest.mark.unit
@pytest.mark.benchmark
def test_latency_stats_percentiles_and_small_sample_caveats() -> None:
    """Verify percentile math, empty handling, and small-sample p99 caveat flags."""
    empty = compute_latency_stats([])
    assert empty.sample_count == 0
    assert empty.p99_reliable is False
    assert empty.caveat is not None

    small = compute_latency_stats([10.0, 20.0, 30.0, 40.0, 50.0])
    assert small.sample_count == 5
    assert small.min_ms == 10.0
    assert small.p50_ms == 30.0
    assert small.max_ms == 50.0
    assert small.p99_reliable is False
    assert small.caveat is not None and "Small sample size" in small.caveat

    large = compute_latency_stats([float(i) for i in range(1, 101)])
    assert large.sample_count == 100
    assert large.p99_reliable is True
    assert large.caveat is None
    assert 49.0 <= large.p50_ms <= 51.0
    assert 94.0 <= large.p95_ms <= 96.5
    assert 98.5 <= large.p99_ms <= 100.0


@pytest.mark.unit
@pytest.mark.benchmark
def test_config_blocks_real_provider_without_explicit_opt_in() -> None:
    """Ensure external/paid LLM providers cannot run implicitly without --allow-real-provider."""
    with pytest.raises(ValueError, match="allow_real_provider"):
        load_benchmark_config(provider_override="openrouter")

    cfg = load_benchmark_config(provider_override="mock", iterations_override=5)
    assert cfg.provider == "mock"
    assert cfg.allow_real_provider is False
    assert cfg.iterations == 5


@pytest.mark.unit
@pytest.mark.benchmark
def test_telemetry_and_environment_metadata_redacts_secrets() -> None:
    """Confirm CPU/memory sampling runs without third-party deps and metadata never leaks keys."""
    sampler = ProcessTelemetrySampler().start()
    _ = sum(i * i for i in range(5000))
    tel = sampler.stop()
    assert tel.wall_time_ms > 0.0
    assert tel.cpu_pct_single_core >= 0.0

    mem = read_process_memory()
    if os.name == "nt":
        assert mem.rss_mb is not None and mem.rss_mb > 0

    cfg = load_benchmark_config()
    with patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-secret-do-not-expose"}):
        meta = collect_environment_metadata(cfg)
    serialized = json.dumps(meta)
    assert "sk-secret-do-not-expose" not in serialized
    assert "run_id" in meta
    assert "python_version" in meta


@pytest.mark.unit
@pytest.mark.benchmark
def test_regression_comparison_thresholds_and_noise_guard() -> None:
    """Verify baseline regression comparator detects true regressions and ignores tiny noise."""

    def _make_report(
        run_id: str, p50: float, p95: float, rps: float, err: float
    ) -> BenchmarkSuiteReport:
        stats = compute_latency_stats([p50] * 18 + [p95] * 2)
        stats.p50_ms = p50
        stats.p95_ms = p95
        stats.mean_ms = p50
        return BenchmarkSuiteReport(
            run_id=run_id,
            environment={"provider": "mock"},
            config={},
            records=[
                ScenarioBenchmarkRecord(
                    scenario="orchestration",
                    case_name="workflow_1_research",
                    category="orchestration",
                    execution_mode="mock-llm",
                    iterations=20,
                    warmup_iterations=2,
                    success_count=int(20 * (1 - err)),
                    failure_count=int(20 * err),
                    timeout_count=0,
                    error_rate=err,
                    timeout_rate=0.0,
                    throughput_rps=rps,
                    wall_time_ms=1000.0,
                    latency=stats,
                )
            ],
        )

    thresholds = RegressionThresholds(
        p50_regression_pct=15.0,
        p95_regression_pct=20.0,
        throughput_drop_pct=15.0,
        max_error_rate_increase=0.02,
        min_absolute_delta_ms=1.0,
    )
    baseline = _make_report("base", p50=10.0, p95=15.0, rps=100.0, err=0.0)

    # Within tolerances -> PASS
    healthy = _make_report("ok", p50=11.0, p95=17.0, rps=92.0, err=0.0)
    res_ok = compare_against_baseline(healthy, baseline, thresholds)
    assert res_ok["overall_status"] == "PASS"

    # Sub-millisecond jitter on ultra-fast ops -> filtered by min_absolute_delta_ms -> PASS
    tiny_base = _make_report("tiny_b", p50=0.2, p95=0.4, rps=500.0, err=0.0)
    tiny_cur = _make_report("tiny_c", p50=0.5, p95=0.8, rps=250.0, err=0.0)
    assert compare_against_baseline(tiny_cur, tiny_base, thresholds)["overall_status"] == "PASS"

    # Real regression on latency, throughput, and error rate -> WARN
    regressed = _make_report("bad", p50=14.0, p95=24.0, rps=60.0, err=0.10)
    res_bad = compare_against_baseline(regressed, baseline, thresholds)
    assert res_bad["overall_status"] == "WARN"
    assert res_bad["warning_count"] == 1
    assert len(res_bad["comparisons"][0]["reasons"]) >= 3


@pytest.mark.unit
@pytest.mark.benchmark
def test_json_csv_svg_markdown_exports_and_baseline_persistence(tmp_path: Path) -> None:
    """Validate JSON, CSV, SVG chart generation, Markdown report, and baseline persistence."""
    report = BenchmarkSuiteReport(
        run_id="run-export-test",
        environment={"provider": "mock", "os": "Windows", "python_version": "3.12"},
        config={},
        records=[
            ScenarioBenchmarkRecord(
                scenario="orchestration",
                case_name="workflow_1_research",
                category="orchestration",
                execution_mode="mock-llm",
                iterations=5,
                warmup_iterations=1,
                success_count=5,
                failure_count=0,
                timeout_count=0,
                error_rate=0.0,
                timeout_rate=0.0,
                throughput_rps=45.0,
                wall_time_ms=110.0,
                latency=compute_latency_stats([18.0, 20.0, 21.0, 22.0, 25.0]),
                metadata={"breakdown_ms": {"supervisor": 5.0, "research": 8.0, "final": 7.0}},
            ),
            ScenarioBenchmarkRecord(
                scenario="concurrent_requests",
                case_name="c5_api_v1_orchestration_run",
                category="concurrency",
                execution_mode="mock-llm-inprocess-asgi",
                iterations=10,
                warmup_iterations=0,
                success_count=10,
                failure_count=0,
                timeout_count=0,
                error_rate=0.0,
                timeout_rate=0.0,
                throughput_rps=120.0,
                wall_time_ms=83.0,
                latency=compute_latency_stats([10.0, 12.0, 15.0]),
                metadata={"concurrency": 5},
            ),
        ],
    )

    json_file = export_json(report, tmp_path / "results.json")
    csv_file = export_csv(report, tmp_path / "results.csv")
    charts = generate_all_charts(report, tmp_path / "charts")
    md_file = generate_markdown_report(report, tmp_path / "summary.md", chart_paths=charts)

    assert json_file.exists()
    assert csv_file.exists() and "workflow_1_research" in csv_file.read_text(encoding="utf-8")
    assert len(charts) == 2
    assert all("<svg" in c.read_text(encoding="utf-8") for c in charts)
    md_text = md_file.read_text(encoding="utf-8")
    assert "workflow_1_research" in md_text
    assert "Per-node breakdown" in md_text

    baseline_file = tmp_path / "baseline.json"
    save_baseline(report, baseline_file)
    loaded = load_baseline(baseline_file)
    assert loaded.run_id == "run-export-test"
    assert len(loaded.records) == 2


@pytest.mark.unit
@pytest.mark.benchmark
async def test_instrumented_provider_never_fabricates_tokens() -> None:
    """Confirm token_usage stays None unless genuine token counts are returned by provider."""
    no_tok_provider = InstrumentedLLMProvider(
        MockLLMProvider(
            handler=lambda m, t: LLMResponse(content="hi", model="mock", finish_reason="stop")
        )
    )
    await no_tok_provider.generate([{"role": "user", "content": "test"}])
    lats, usage, calls = no_tok_provider.drain_metrics()
    assert calls == 1 and len(lats) == 1
    assert usage is None


@pytest.mark.performance
@pytest.mark.benchmark
async def test_tool_rag_and_failure_scenarios_smoke() -> None:
    """Execute real offline tool, small Chroma RAG, and failure/cancellation scenarios."""
    cfg = BenchmarkConfig(
        provider="mock",
        iterations=2,
        warmup_iterations=0,
        probe_local_onnx=False,
    )
    cfg.rag.dataset_sizes = [8]
    cfg.rag.top_k_values = [3]
    cfg.rag.queries_per_size = 3
    cfg.failure_recovery.iterations = 2
    cfg.failure_recovery.slow_llm_delay_seconds = 0.02
    cfg.failure_recovery.timeout_seconds = 0.02

    tool_recs = await run_tool_execution_benchmarks(cfg)
    tool_map = {r.case_name: r for r in tool_recs}
    assert tool_map["calculator"].success_count == 2
    assert tool_map["http_get_local_server"].success_count == 2
    # SSRF loopback blocking must remain strictly enforced!
    assert tool_map["http_get_ssrf_blocked"].success_count == 2
    assert tool_map["mcp_local_calculator"].success_count == 2

    rag_recs = await run_rag_retrieval_benchmarks(cfg)
    assert any(r.case_name == "ingest_8_docs" and r.success_count == 8 for r in rag_recs)
    assert any(r.case_name == "hybrid_rrf_8_top3" and r.success_count == 3 for r in rag_recs)

    fail_recs = await run_failure_recovery_benchmarks(cfg)
    fail_map = {r.case_name: r for r in fail_recs}
    assert fail_map["tool_timeout_enforcement"].success_count == 2
    assert fail_map["mcp_unavailable_failure"].success_count == 2
    assert fail_map["orchestration_cancellation_propagation"].success_count == 2
    assert fail_map["orchestration_cancellation_propagation"].metadata[
        "execution_id_clean_after_cancel"
    ]


@pytest.mark.load
@pytest.mark.benchmark
def test_cli_runners_end_to_end_smoke(tmp_path: Path) -> None:
    """Verify benchmark_runner and load_runner CLI workflows and baseline non-overwriting."""
    out_dir = tmp_path / "runs"
    baseline_path = tmp_path / "baseline.json"

    rc1 = benchmark_main(
        [
            "--all",
            "--iterations",
            "2",
            "--warmup",
            "0",
            "--rag-sizes",
            "8",
            "--output-dir",
            str(out_dir),
            "--baseline-path",
            str(baseline_path),
            "--save-baseline",
        ]
    )
    assert rc1 == 0
    assert baseline_path.exists()

    rc2 = load_main(
        [
            "--concurrency",
            "2",
            "--requests",
            "4",
            "--output-dir",
            str(out_dir),
            "--baseline-path",
            str(baseline_path),
            "--compare-baseline",
        ]
    )
    assert rc2 == 0
    # Verify two run folders created with expected files
    run_dirs = [p for p in out_dir.iterdir() if p.is_dir()]
    assert len(run_dirs) == 2
    for d in run_dirs:
        assert (d / "results.json").exists()
        assert (d / "results.csv").exists()
        assert (d / "summary.md").exists()
