"""Markdown report generator for Phase H performance benchmarks."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from benchmarks.reporting.metrics import BenchmarkSuiteReport, ScenarioBenchmarkRecord


def _fmt_num(val: Optional[float], suffix: str = "") -> str:
    if val is None:
        return "n/a"
    return f"{val:.2f}{suffix}"


def _derive_bottleneck_observations(records: List[ScenarioBenchmarkRecord]) -> List[str]:
    """Derive objective, measurement-backed bottleneck observations from suite records."""
    observations: List[str] = []

    agents = [r for r in records if r.scenario == "agent_execution"]
    orch = [r for r in records if r.scenario == "orchestration"]
    if agents and orch:
        tool_agent = next((a for a in agents if a.case_name == "tool_calling_agent"), agents[0])
        multi_chain = max(orch, key=lambda r: r.latency.p50_ms)
        if tool_agent.latency.p50_ms > 0:
            ratio = multi_chain.latency.p50_ms / tool_agent.latency.p50_ms
            observations.append(
                f"Multi-specialist orchestration (`{multi_chain.case_name}`) has p50="
                f"{multi_chain.latency.p50_ms:.2f} ms vs single-agent `{tool_agent.case_name}` "
                f"p50={tool_agent.latency.p50_ms:.2f} ms ({ratio:.1f}x framework overhead "
                "under MockLLM due to sequential graph hops, checkpointer serialization, "
                "and multiple Supervisor routing calls)."
            )

    rag_index = [r for r in records if r.scenario == "rag_retrieval" and "ingest" in r.case_name]
    rag_query = [r for r in records if r.scenario == "rag_retrieval" and "hybrid" in r.case_name]
    if rag_index:
        largest_ingest = max(rag_index, key=lambda r: r.latency.p50_ms)
        observations.append(
            f"RAG document indexing (`{largest_ingest.case_name}`) is substantially heavier "
            f"than retrieval (p50={largest_ingest.latency.p50_ms:.2f} ms) because Chroma "
            "persistent writes and chunking happen on ingest."
        )
    if rag_query:
        slowest_query = max(rag_query, key=lambda r: r.latency.p50_ms)
        observations.append(
            f"Peak hybrid RAG retrieval latency observed was `{slowest_query.case_name}` "
            f"(p50={slowest_query.latency.p50_ms:.2f} ms, "
            f"p95={slowest_query.latency.p95_ms:.2f} ms)."
        )

    conc = [r for r in records if r.scenario == "concurrent_requests"]
    if len(conc) >= 2:
        ordered = sorted(conc, key=lambda r: int(r.metadata.get("concurrency", 0)))
        peak_tp = max(ordered, key=lambda r: r.throughput_rps)
        highest_c = ordered[-1]
        observations.append(
            f"Under in-process ASGI concurrency (`MockLLM`), peak throughput reached "
            f"{peak_tp.throughput_rps:.1f} req/s at concurrency="
            f"{peak_tp.metadata.get('concurrency')}, while concurrency="
            f"{highest_c.metadata.get('concurrency')} yielded "
            f"p95={highest_c.latency.p95_ms:.2f} ms "
            f"and {highest_c.error_rate * 100:.1f}% error rate."
        )

    if not observations:
        observations.append(
            "Run the full suite (`--all`) to generate cross-scenario bottleneck analysis."
        )

    return observations


def generate_markdown_report(
    report: BenchmarkSuiteReport,
    destination: Path | str,
    chart_paths: Optional[List[Path]] = None,
) -> Path:
    """Render a comprehensive Markdown performance summary report."""
    env = report.environment
    lines: List[str] = [
        "# Multi-Agent Platform Performance Benchmark Report",
        "",
        f"- **Run ID:** `{report.run_id}`",
        f"- **Timestamp (UTC):** `{env.get('timestamp_utc', 'unknown')}`",
        f"- **Git:** `{env.get('git_branch', 'unknown')}` @ `{env.get('git_sha', 'unknown')}`",
        f"- **Host:** `{env.get('os', 'unknown')} {env.get('os_release', '')}` / "
        f"Python `{env.get('python_version', 'unknown')}` / "
        f"`{env.get('cpu_logical_count', '?')}` logical CPUs / "
        f"RAM `{_fmt_num(env.get('system_total_ram_mb'), ' MB')}`",
        f"- **LLM Provider:** `{env.get('provider', 'mock')}` "
        f"(allow_real_provider=`{env.get('allow_real_provider', False)}`)",
        f"- **Embedding Provider:** `{env.get('embedding_provider', 'mock')}`",
        "",
        "> **Measurement Scope:** Benchmarks running `MockLLMProvider` measure platform, graph, "
        "tool, validation, serialization, and memory/persistence overhead rather than external "
        "LLM inference latency. Small sample sizes (`N < 100`) carry explicit tail caveats.",
        "",
    ]

    if report.notes:
        lines.append("## Execution Notes & Unreachable Services")
        lines.append("")
        for note in report.notes:
            lines.append(f"- {note}")
        lines.append("")

    lines.extend(
        [
            "## Summary Results",
            "",
            "| Scenario | Case | Mode | N | p50 (ms) | p95 (ms) | p99 (ms) "
            "| Mean (ms) | Throughput (req/s) | Error % | RSS (MB) |",
            "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )

    for rec in report.records:
        lines.append(
            f"| `{rec.scenario}` | `{rec.case_name}` | `{rec.execution_mode}` | "
            f"{rec.iterations} | {rec.latency.p50_ms:.2f} | {rec.latency.p95_ms:.2f} | "
            f"{rec.latency.p99_ms:.2f} | {rec.latency.mean_ms:.2f} | "
            f"{rec.throughput_rps:.2f} | {rec.error_rate * 100:.1f}% | "
            f"{_fmt_num(rec.rss_mb)} |"
        )

    lines.extend(["", "## Scenario Breakdown & Telemetry", ""])

    by_scenario: dict[str, List[ScenarioBenchmarkRecord]] = {}
    for rec in report.records:
        by_scenario.setdefault(rec.scenario, []).append(rec)

    for scenario_name, recs in by_scenario.items():
        lines.append(f"### `{scenario_name}`")
        lines.append("")
        for rec in recs:
            extras = []
            if rec.orchestration_overhead_ms is not None:
                extras.append(f"overhead={rec.orchestration_overhead_ms:.2f}ms")
            if rec.provider_latency_ms is not None:
                extras.append(f"provider_p50={rec.provider_latency_ms.p50_ms:.2f}ms")
            if rec.cpu_pct_single_core is not None:
                extras.append(f"cpu_1core={rec.cpu_pct_single_core:.1f}%")
            if rec.token_usage:
                extras.append(f"tokens={rec.token_usage}")
            if rec.metadata:
                compact_meta = ", ".join(
                    f"{k}={v}" for k, v in rec.metadata.items() if k != "breakdown_ms"
                )
                if compact_meta:
                    extras.append(compact_meta)
            lines.append(
                f"- **`{rec.case_name}`**: min={rec.latency.min_ms:.2f}ms, "
                f"p50={rec.latency.p50_ms:.2f}ms, p95={rec.latency.p95_ms:.2f}ms, "
                f"max={rec.latency.max_ms:.2f}ms | {', '.join(extras)}"
            )
            breakdown = rec.metadata.get("breakdown_ms")
            if isinstance(breakdown, dict) and breakdown:
                parts = ", ".join(f"{k}={v:.2f}ms" for k, v in breakdown.items())
                lines.append(f"  - Per-node breakdown (mean): {parts}")
            if rec.latency.caveat:
                lines.append(f"  - *Caveat:* {rec.latency.caveat}")
        lines.append("")

    lines.extend(["## Observed Bottlenecks", ""])
    for obs in _derive_bottleneck_observations(report.records):
        lines.append(f"- {obs}")
    lines.append("")

    if report.regression:
        reg = report.regression
        lines.extend(
            [
                "## Regression Comparison",
                "",
                f"- **Baseline Run ID:** `{reg.get('baseline_run_id')}`",
                f"- **Overall Verdict:** **{reg.get('overall_status')}** "
                f"(warnings: {reg.get('warning_count', 0)})",
                "",
                "| Benchmark Key | Status | Baseline p50 | Current p50 | p50 Delta "
                "| Baseline p95 | Current p95 | p95 Delta | Throughput Delta |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for item in reg.get("comparisons", []):
            p50_d = (
                f"{item['p50_delta_pct']:+.1f}%" if item.get("p50_delta_pct") is not None else "n/a"
            )
            p95_d = (
                f"{item['p95_delta_pct']:+.1f}%" if item.get("p95_delta_pct") is not None else "n/a"
            )
            tp_d = (
                f"{item['throughput_delta_pct']:+.1f}%"
                if item.get("throughput_delta_pct") is not None
                else "n/a"
            )
            b50 = _fmt_num(item.get("baseline_p50_ms"), "ms")
            c50 = _fmt_num(item.get("current_p50_ms"), "ms")
            b95 = _fmt_num(item.get("baseline_p95_ms"), "ms")
            c95 = _fmt_num(item.get("current_p95_ms"), "ms")
            lines.append(
                f"| `{item['key']}` | **{item['status']}** | {b50} | {c50} | {p50_d} | "
                f"{b95} | {c95} | {p95_d} | {tp_d} |"
            )
        lines.append("")

    if chart_paths:
        lines.extend(["## Charts", ""])
        for chart in chart_paths:
            lines.append(f"- `{chart.name}`")
        lines.append("")

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
