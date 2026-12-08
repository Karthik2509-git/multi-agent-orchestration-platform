"""CLI orchestrator for running Phase H performance benchmark scenarios."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Callable, Coroutine, Dict, List, Optional

from benchmarks.config.loader import BenchmarkConfig, load_benchmark_config
from benchmarks.reporting.metrics import (
    BenchmarkSuiteReport,
    ScenarioBenchmarkRecord,
    collect_environment_metadata,
    compare_against_baseline,
    export_csv,
    export_json,
    load_baseline,
    save_baseline,
)
from benchmarks.reporting.report_generator import generate_markdown_report
from benchmarks.reporting.visualization import generate_all_charts
from benchmarks.scenarios.agent_execution import run_agent_execution_benchmarks
from benchmarks.scenarios.concurrent_requests import run_concurrent_requests_benchmarks
from benchmarks.scenarios.failure_recovery import run_failure_recovery_benchmarks
from benchmarks.scenarios.orchestration import run_orchestration_benchmarks
from benchmarks.scenarios.rag_retrieval import run_rag_retrieval_benchmarks
from benchmarks.scenarios.tool_execution import run_tool_execution_benchmarks

SCENARIO_MAP: Dict[
    str,
    Callable[[BenchmarkConfig], Coroutine[object, object, List[ScenarioBenchmarkRecord]]],
] = {
    "agents": run_agent_execution_benchmarks,
    "orchestration": run_orchestration_benchmarks,
    "tools": run_tool_execution_benchmarks,
    "rag": run_rag_retrieval_benchmarks,
    "concurrent": run_concurrent_requests_benchmarks,
    "failure": run_failure_recovery_benchmarks,
}


async def run_suite(
    config: BenchmarkConfig,
    selected_scenarios: List[str],
    *,
    do_save_baseline: bool = False,
    do_compare_baseline: bool = False,
    generate_report: bool = True,
) -> tuple[BenchmarkSuiteReport, Path]:
    """Execute selected benchmark scenarios and emit artifacts into a unique run directory."""
    env = collect_environment_metadata(config)
    run_id = env["run_id"]

    all_records: List[ScenarioBenchmarkRecord] = []
    notes: List[str] = [
        "PostgreSQL working-memory checkpointer benchmark skipped on local offline host when "
        "Postgres daemon is unavailable (scenarios use MemorySaver).",
        "Docker container runtime benchmarks skipped when Docker daemon is unavailable.",
    ]
    if config.provider == "mock":
        notes.append(
            "MockLLMProvider active: reported latencies measure platform, graph, tool, RAG, "
            "validation, and serialization overhead rather than external LLM inference time."
        )

    for key in selected_scenarios:
        runner_fn = SCENARIO_MAP[key]
        recs = await runner_fn(config)
        all_records.extend(recs)

    report = BenchmarkSuiteReport(
        run_id=run_id,
        environment=env,
        config=config.to_safe_dict(),
        records=all_records,
        notes=notes,
    )

    if do_compare_baseline:
        baseline = load_baseline(config.paths.baseline_path)
        report.regression = compare_against_baseline(report, baseline, config.regression)

    run_dir = Path(config.paths.output_dir) / run_id
    json_path = export_json(report, run_dir / "results.json")
    export_csv(report, run_dir / "results.csv")
    charts = generate_all_charts(report, run_dir / "charts") if generate_report else []
    if generate_report:
        generate_markdown_report(report, run_dir / "summary.md", chart_paths=charts)

    if do_save_baseline:
        save_baseline(report, config.paths.baseline_path)

    return report, json_path.parent


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Multi-Agent Orchestration Platform Phase H benchmarks."
    )
    parser.add_argument("--config", type=str, default=None, help="Path to YAML benchmark config.")
    parser.add_argument("--all", action="store_true", help="Execute all benchmark scenarios.")
    parser.add_argument(
        "--scenario",
        action="append",
        choices=list(SCENARIO_MAP.keys()),
        help="Run specific scenario(s). Repeatable.",
    )
    parser.add_argument(
        "--provider",
        type=str,
        default=None,
        choices=["mock", "openrouter", "gemini", "groq", "openai"],
        help="LLM provider override (default: mock).",
    )
    parser.add_argument(
        "--allow-real-provider",
        action="store_true",
        help="Explicit opt-in flag required when selecting a real paid/external LLM provider.",
    )
    parser.add_argument("--iterations", type=int, default=None, help="Override iteration count.")
    parser.add_argument("--warmup", type=int, default=None, help="Override warmup count.")
    parser.add_argument(
        "--rag-sizes",
        type=str,
        default=None,
        help="Comma-separated RAG dataset sizes (e.g. 100,500,1000).",
    )
    parser.add_argument("--output-dir", type=str, default=None, help="Output directory override.")
    parser.add_argument("--baseline-path", type=str, default=None, help="Baseline JSON path.")
    parser.add_argument(
        "--save-baseline",
        action="store_true",
        help="Explicitly save this run as the regression baseline.",
    )
    parser.add_argument(
        "--compare-baseline",
        action="store_true",
        help="Compare run against baseline JSON thresholds.",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Generate Markdown summary report and SVG charts (enabled by default).",
    )
    parser.add_argument(
        "--no-report",
        action="store_true",
        help="Skip Markdown summary and SVG chart generation (still writes JSON/CSV).",
    )
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="Return non-zero exit code if baseline comparison reports WARN.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)
    rag_sizes = (
        [int(x.strip()) for x in args.rag_sizes.split(",") if x.strip()] if args.rag_sizes else None
    )

    config = load_benchmark_config(
        config_path=args.config,
        provider_override=args.provider,
        allow_real_provider=True if args.allow_real_provider else None,
        iterations_override=args.iterations,
        warmup_override=args.warmup,
        rag_sizes_override=rag_sizes,
        output_dir_override=args.output_dir,
        baseline_path_override=args.baseline_path,
    )

    if args.all or not args.scenario:
        selected = list(SCENARIO_MAP.keys())
    else:
        selected = list(dict.fromkeys(args.scenario))

    report, out_dir = asyncio.run(
        run_suite(
            config,
            selected,
            do_save_baseline=args.save_baseline,
            do_compare_baseline=args.compare_baseline,
            generate_report=not args.no_report,
        )
    )

    print(f"Benchmark Run ID: {report.run_id}")
    print(f"Artifacts saved to: {out_dir}")
    for rec in report.records:
        print(
            f"  [{rec.scenario}] {rec.case_name}: "
            f"p50={rec.latency.p50_ms:.2f}ms p95={rec.latency.p95_ms:.2f}ms "
            f"rps={rec.throughput_rps:.1f} err={rec.error_rate * 100:.1f}%"
        )

    if args.save_baseline:
        print(f"Saved baseline: {config.paths.baseline_path}")

    if report.regression:
        print(
            f"Baseline Comparison: {report.regression['overall_status']} "
            f"(warnings={report.regression['warning_count']})"
        )
        for w in report.regression["warnings"]:
            print(f"  WARN: {w}")
        if args.fail_on_regression and report.regression["overall_status"] == "WARN":
            return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
