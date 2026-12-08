"""Pure-Python self-contained SVG chart generation for Phase H benchmark results."""

from __future__ import annotations

import html
from pathlib import Path
from typing import List, Tuple

from benchmarks.reporting.metrics import BenchmarkSuiteReport, ScenarioBenchmarkRecord


def _escape(text: str) -> str:
    return html.escape(text, quote=True)


def _render_horizontal_bar_chart(
    title: str,
    subtitle: str,
    rows: List[Tuple[str, float, float]],
    unit: str,
) -> str:
    """Render a clean grouped p50/p95 horizontal bar SVG chart without external libraries."""
    width = 860
    left_pad = 270
    right_pad = 90
    top_pad = 72
    row_height = 38
    chart_height = top_pad + max(1, len(rows)) * row_height + 44
    bar_max_width = width - left_pad - right_pad

    max_val = max([max(a, b) for _, a, b in rows] + [1e-3])

    elements: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{chart_height}" '
        f'viewBox="0 0 {width} {chart_height}" font-family="Segoe UI, Arial, sans-serif">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="8"/>',
        f'<text x="24" y="30" fill="#f8fafc" font-size="16" font-weight="600">'
        f"{_escape(title)}</text>",
        f'<text x="24" y="50" fill="#94a3b8" font-size="12">{_escape(subtitle)}</text>',
        '<rect x="650" y="20" width="12" height="12" fill="#38bdf8" rx="2"/>',
        '<text x="668" y="30" fill="#cbd5e1" font-size="12">p50</text>',
        '<rect x="720" y="20" width="12" height="12" fill="#f59e0b" rx="2"/>',
        '<text x="738" y="30" fill="#cbd5e1" font-size="12">p95</text>',
    ]

    for idx, (label, val_p50, val_p95) in enumerate(rows):
        y = top_pad + idx * row_height
        w_p50 = max(2.0, (val_p50 / max_val) * bar_max_width)
        w_p95 = max(2.0, (val_p95 / max_val) * bar_max_width)

        short_label = label if len(label) <= 36 else f"{label[:33]}..."
        elements.append(
            f'<text x="24" y="{y + 18}" fill="#e2e8f0" font-size="12">{_escape(short_label)}</text>'
        )
        elements.append(
            f'<rect x="{left_pad}" y="{y + 3}" width="{w_p50:.1f}" '
            'height="12" fill="#38bdf8" rx="2"/>'
        )
        elements.append(
            f'<rect x="{left_pad}" y="{y + 18}" width="{w_p95:.1f}" '
            'height="12" fill="#f59e0b" rx="2"/>'
        )
        elements.append(
            f'<text x="{left_pad + max(w_p50, w_p95) + 8:.1f}" y="{y + 18}" fill="#cbd5e1" '
            f'font-size="11">{val_p50:.2f} / {val_p95:.2f} {unit}</text>'
        )

    elements.append("</svg>")
    return "\n".join(elements)


def _render_concurrency_chart(records: List[ScenarioBenchmarkRecord]) -> str:
    """Render throughput RPS and p95 latency bars across concurrency levels."""
    ordered = sorted(records, key=lambda r: int(r.metadata.get("concurrency", 0)))
    rows = [
        (
            f"Concurrency={r.metadata.get('concurrency', '?')} (n={r.iterations})",
            r.throughput_rps,
            r.latency.p95_ms,
        )
        for r in ordered
    ]

    width = 860
    left_pad = 240
    right_pad = 140
    top_pad = 72
    row_height = 42
    chart_height = top_pad + max(1, len(rows)) * row_height + 44
    bar_max_width = width - left_pad - right_pad

    max_rps = max([r[1] for r in rows] + [1.0])
    max_p95 = max([r[2] for r in rows] + [1.0])

    elements: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{chart_height}" '
        f'viewBox="0 0 {width} {chart_height}" font-family="Segoe UI, Arial, sans-serif">',
        '<rect width="100%" height="100%" fill="#0f172a" rx="8"/>',
        '<text x="24" y="30" fill="#f8fafc" font-size="16" font-weight="600">'
        "Concurrent API Throughput vs p95 Latency (MockLLM In-Process ASGI)</text>",
        '<text x="24" y="50" fill="#94a3b8" font-size="12">'
        "Top bar: Throughput (req/s); Bottom bar: p95 Latency (ms)</text>",
        '<rect x="610" y="20" width="12" height="12" fill="#34d399" rx="2"/>',
        '<text x="628" y="30" fill="#cbd5e1" font-size="12">RPS</text>',
        '<rect x="680" y="20" width="12" height="12" fill="#fb7185" rx="2"/>',
        '<text x="698" y="30" fill="#cbd5e1" font-size="12">p95 ms</text>',
    ]

    for idx, (label, rps, p95) in enumerate(rows):
        y = top_pad + idx * row_height
        w_rps = max(2.0, (rps / max_rps) * bar_max_width)
        w_p95 = max(2.0, (p95 / max_p95) * bar_max_width)
        elements.append(
            f'<text x="24" y="{y + 20}" fill="#e2e8f0" font-size="12">{_escape(label)}</text>'
        )
        elements.append(
            f'<rect x="{left_pad}" y="{y + 4}" width="{w_rps:.1f}" '
            'height="12" fill="#34d399" rx="2"/>'
        )
        elements.append(
            f'<rect x="{left_pad}" y="{y + 20}" width="{w_p95:.1f}" '
            'height="12" fill="#fb7185" rx="2"/>'
        )
        elements.append(
            f'<text x="{left_pad + w_rps + 8:.1f}" y="{y + 14}" fill="#a7f3d0" '
            f'font-size="11">{rps:.1f} req/s</text>'
        )
        elements.append(
            f'<text x="{left_pad + w_p95 + 8:.1f}" y="{y + 30}" fill="#fecdd3" '
            f'font-size="11">{p95:.2f} ms p95</text>'
        )

    elements.append("</svg>")
    return "\n".join(elements)


def generate_all_charts(report: BenchmarkSuiteReport, charts_dir: Path | str) -> List[Path]:
    """Generate self-contained SVG charts for executed scenarios."""
    out = Path(charts_dir)
    out.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []

    agent_and_orch = [
        r for r in report.records if r.scenario in {"agent_execution", "orchestration"}
    ]
    if agent_and_orch:
        svg = _render_horizontal_bar_chart(
            title="Agent & Orchestration Latency (MockLLM)",
            subtitle=f"Run {report.run_id} - p50 and p95 latency in milliseconds",
            rows=[
                (f"{r.scenario}: {r.case_name}", r.latency.p50_ms, r.latency.p95_ms)
                for r in agent_and_orch
            ],
            unit="ms",
        )
        p = out / "latency_agents_orchestration.svg"
        p.write_text(svg, encoding="utf-8")
        written.append(p)

    tool_records = [r for r in report.records if r.scenario == "tool_execution"]
    if tool_records:
        svg = _render_horizontal_bar_chart(
            title="Tool Execution Latency",
            subtitle=f"Run {report.run_id} - Native tools & in-process MCP tools",
            rows=[(r.case_name, r.latency.p50_ms, r.latency.p95_ms) for r in tool_records],
            unit="ms",
        )
        p = out / "latency_tools.svg"
        p.write_text(svg, encoding="utf-8")
        written.append(p)

    rag_records = [r for r in report.records if r.scenario == "rag_retrieval"]
    if rag_records:
        svg = _render_horizontal_bar_chart(
            title="RAG Indexing & Hybrid Retrieval Latency",
            subtitle=f"Run {report.run_id} - ChromaDB temporary isolated collections",
            rows=[(r.case_name, r.latency.p50_ms, r.latency.p95_ms) for r in rag_records],
            unit="ms",
        )
        p = out / "rag_scaling.svg"
        p.write_text(svg, encoding="utf-8")
        written.append(p)

    conc_records = [r for r in report.records if r.scenario == "concurrent_requests"]
    if conc_records:
        svg = _render_concurrency_chart(conc_records)
        p = out / "concurrency_scaling.svg"
        p.write_text(svg, encoding="utf-8")
        written.append(p)

    return written
