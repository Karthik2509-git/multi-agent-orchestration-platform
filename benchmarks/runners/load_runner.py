"""Dedicated concurrent load runner CLI targeting FastAPI ASGI or a live server."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import List, Optional

from benchmarks.config.loader import load_benchmark_config
from benchmarks.reporting.metrics import (
    BenchmarkSuiteReport,
    collect_environment_metadata,
    compare_against_baseline,
    export_csv,
    export_json,
    load_baseline,
)
from benchmarks.reporting.report_generator import generate_markdown_report
from benchmarks.reporting.visualization import generate_all_charts
from benchmarks.scenarios.concurrent_requests import run_concurrent_requests_benchmarks


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Phase H concurrent API load tests.")
    parser.add_argument("--config", type=str, default=None, help="Path to YAML benchmark config.")
    parser.add_argument(
        "--concurrency",
        type=str,
        default="5",
        help="Comma-separated concurrency levels (e.g. '1,5,10,25').",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=50,
        help="Total requests per concurrency level (bounded by max_requests_cap).",
    )
    parser.add_argument(
        "--endpoint",
        type=str,
        default="/api/v1/orchestration/run",
        help="Target FastAPI endpoint path.",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        default=None,
        help="Optional live server base URL (e.g. http://127.0.0.1:8000). Defaults to ASGI.",
    )
    parser.add_argument(
        "--auth-token",
        type=str,
        default=None,
        help="Optional JWT token when targeting an external --base-url.",
    )
    parser.add_argument("--timeout", type=float, default=None, help="Per-request timeout seconds.")
    parser.add_argument("--output-dir", type=str, default=None, help="Output directory override.")
    parser.add_argument("--baseline-path", type=str, default=None, help="Baseline JSON path.")
    parser.add_argument("--compare-baseline", action="store_true", help="Compare against baseline.")
    parser.add_argument("--no-report", action="store_true", help="Skip Markdown/SVG generation.")
    return parser.parse_args(argv)


async def _run_load(args: argparse.Namespace) -> tuple[BenchmarkSuiteReport, Path]:
    config = load_benchmark_config(
        config_path=args.config,
        output_dir_override=args.output_dir,
        baseline_path_override=args.baseline_path,
    )
    if args.timeout is not None:
        config.concurrency.timeout_seconds = float(args.timeout)

    levels = [max(1, int(x.strip())) for x in args.concurrency.split(",") if x.strip()]
    capped_requests = min(config.concurrency.max_requests_cap, max(1, int(args.requests)))

    records = await run_concurrent_requests_benchmarks(
        config,
        endpoint=args.endpoint,
        base_url=args.base_url,
        auth_token=args.auth_token,
        concurrency_override=levels,
        requests_override=capped_requests,
    )

    env = collect_environment_metadata(config)
    env["concurrency_levels"] = levels
    report = BenchmarkSuiteReport(
        run_id=env["run_id"],
        environment=env,
        config=config.to_safe_dict(),
        records=records,
        notes=[
            f"Load run capped at max_requests_cap={config.concurrency.max_requests_cap}.",
            f"Target: {args.base_url or 'in-process FastAPI ASGI (MockLLM)'} {args.endpoint}",
        ],
    )

    if args.compare_baseline:
        baseline = load_baseline(config.paths.baseline_path)
        report.regression = compare_against_baseline(report, baseline, config.regression)

    run_dir = Path(config.paths.output_dir) / report.run_id
    export_json(report, run_dir / "results.json")
    export_csv(report, run_dir / "results.csv")
    if not args.no_report:
        charts = generate_all_charts(report, run_dir / "charts")
        generate_markdown_report(report, run_dir / "summary.md", chart_paths=charts)

    return report, run_dir


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)
    report, run_dir = asyncio.run(_run_load(args))
    print(f"Load Run ID: {report.run_id}")
    print(f"Artifacts saved to: {run_dir}")
    for rec in report.records:
        print(
            f"  [c={rec.metadata.get('concurrency')}] n={rec.iterations} "
            f"rps={rec.throughput_rps:.1f} p50={rec.latency.p50_ms:.2f}ms "
            f"p95={rec.latency.p95_ms:.2f}ms err={rec.error_rate * 100:.1f}%"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
