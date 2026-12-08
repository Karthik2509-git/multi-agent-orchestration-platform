"""High-resolution latency statistics, system telemetry, exports, and baseline comparisons."""

from __future__ import annotations

import csv
import ctypes
import json
import math
import os
import platform
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from uuid import uuid4

from benchmarks.config.loader import BenchmarkConfig, RegressionThresholds

SCHEMA_VERSION = "2.0.0"


@dataclass
class LatencyStats:
    """Distribution summary for latency measurements in milliseconds."""

    sample_count: int
    min_ms: float
    mean_ms: float
    p50_ms: float
    p90_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    p99_reliable: bool
    caveat: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _linear_percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Compute linear-interpolated percentile (0.0 <= q <= 100.0) on non-empty sorted values."""
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    rank = (n - 1) * (q / 100.0)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return sorted_vals[int(rank)]
    fraction = rank - low
    return sorted_vals[low] + (sorted_vals[high] - sorted_vals[low]) * fraction


def compute_latency_stats(samples_ms: Sequence[float]) -> LatencyStats:
    """Compute latency summary statistics from millisecond samples."""
    if not samples_ms:
        return LatencyStats(
            sample_count=0,
            min_ms=0.0,
            mean_ms=0.0,
            p50_ms=0.0,
            p90_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            max_ms=0.0,
            p99_reliable=False,
            caveat="No samples recorded.",
        )

    ordered = sorted(float(v) for v in samples_ms)
    n = len(ordered)
    mean_ms = sum(ordered) / n
    p99_reliable = n >= 100
    caveat: Optional[str] = None
    if n < 20:
        caveat = (
            f"Small sample size (N={n}): p95/p99 reflect near-max observed latency "
            "and carry high tail variance."
        )
    elif n < 100:
        caveat = (
            f"Moderate sample size (N={n}): p99 is interpolated near maximum; "
            "run >=100 iterations for stable tail percentiles."
        )

    return LatencyStats(
        sample_count=n,
        min_ms=round(ordered[0], 4),
        mean_ms=round(mean_ms, 4),
        p50_ms=round(_linear_percentile(ordered, 50.0), 4),
        p90_ms=round(_linear_percentile(ordered, 90.0), 4),
        p95_ms=round(_linear_percentile(ordered, 95.0), 4),
        p99_ms=round(_linear_percentile(ordered, 99.0), 4),
        max_ms=round(ordered[-1], 4),
        p99_reliable=p99_reliable,
        caveat=caveat,
    )


@dataclass
class ProcessMemorySnapshot:
    """OS-reported process and system memory snapshot in megabytes."""

    rss_mb: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    system_total_mb: Optional[float] = None
    system_available_mb: Optional[float] = None


def read_process_memory() -> ProcessMemorySnapshot:
    """Read current process RSS/peak RSS and system RAM without third-party dependencies."""
    rss_mb: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    sys_total_mb: Optional[float] = None
    sys_avail_mb: Optional[float] = None

    if sys.platform == "win32":
        try:

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", ctypes.c_uint32),
                    ("PageFaultCount", ctypes.c_uint32),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_uint32),
                    ("dwMemoryLoad", ctypes.c_uint32),
                    ("ullTotalPhys", ctypes.c_uint64),
                    ("ullAvailPhys", ctypes.c_uint64),
                    ("ullTotalPageFile", ctypes.c_uint64),
                    ("ullAvailPageFile", ctypes.c_uint64),
                    ("ullTotalVirtual", ctypes.c_uint64),
                    ("ullAvailVirtual", ctypes.c_uint64),
                    ("ullAvailExtendedVirtual", ctypes.c_uint64),
                ]

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            psapi = ctypes.windll.psapi  # type: ignore[attr-defined]

            kernel32.GetCurrentProcess.restype = ctypes.c_void_p
            psapi.GetProcessMemoryInfo.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_uint32,
            ]
            psapi.GetProcessMemoryInfo.restype = ctypes.c_int
            kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.c_void_p]
            kernel32.GlobalMemoryStatusEx.restype = ctypes.c_int

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            handle = kernel32.GetCurrentProcess()
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                rss_mb = round(counters.WorkingSetSize / (1024 * 1024), 2)
                peak_rss_mb = round(counters.PeakWorkingSetSize / (1024 * 1024), 2)

            mem_status = MEMORYSTATUSEX()
            mem_status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if kernel32.GlobalMemoryStatusEx(ctypes.byref(mem_status)):
                sys_total_mb = round(mem_status.ullTotalPhys / (1024 * 1024), 2)
                sys_avail_mb = round(mem_status.ullAvailPhys / (1024 * 1024), 2)
        except Exception:
            pass
    else:
        try:
            proc_status = Path("/proc/self/status")
            if proc_status.exists():
                for line in proc_status.read_text(encoding="utf-8").splitlines():
                    if line.startswith("VmRSS:"):
                        kb = int(line.split()[1])
                        rss_mb = round(kb / 1024.0, 2)
                    elif line.startswith("VmHWM:"):
                        kb = int(line.split()[1])
                        peak_rss_mb = round(kb / 1024.0, 2)
            meminfo = Path("/proc/meminfo")
            if meminfo.exists():
                for line in meminfo.read_text(encoding="utf-8").splitlines():
                    if line.startswith("MemTotal:"):
                        kb = int(line.split()[1])
                        sys_total_mb = round(kb / 1024.0, 2)
                    elif line.startswith("MemAvailable:"):
                        kb = int(line.split()[1])
                        sys_avail_mb = round(kb / 1024.0, 2)
        except Exception:
            pass

    return ProcessMemorySnapshot(
        rss_mb=rss_mb,
        peak_rss_mb=peak_rss_mb,
        system_total_mb=sys_total_mb,
        system_available_mb=sys_avail_mb,
    )


@dataclass
class TelemetrySample:
    """Elapsed wall time, CPU utilization, and memory usage for a benchmark block."""

    wall_time_ms: float
    cpu_time_ms: float
    cpu_pct_single_core: float
    cpu_pct_of_host: float
    rss_mb: Optional[float]
    peak_rss_mb: Optional[float]
    delta_rss_mb: Optional[float]


class ProcessTelemetrySampler:
    """Context helper sampling process CPU time and OS memory across a benchmark."""

    def __init__(self) -> None:
        self._start_wall: float = 0.0
        self._start_cpu: float = 0.0
        self._start_mem: ProcessMemorySnapshot = ProcessMemorySnapshot()
        self.cpu_count: int = max(1, os.cpu_count() or 1)

    def start(self) -> "ProcessTelemetrySampler":
        self._start_mem = read_process_memory()
        self._start_cpu = time.process_time()
        self._start_wall = time.perf_counter()
        return self

    def stop(self) -> TelemetrySample:
        end_wall = time.perf_counter()
        end_cpu = time.process_time()
        end_mem = read_process_memory()

        wall_s = max(1e-9, end_wall - self._start_wall)
        cpu_s = max(0.0, end_cpu - self._start_cpu)
        cpu_single = round((cpu_s / wall_s) * 100.0, 2)
        cpu_host = round((cpu_s / (wall_s * self.cpu_count)) * 100.0, 2)

        delta_rss: Optional[float] = None
        if self._start_mem.rss_mb is not None and end_mem.rss_mb is not None:
            delta_rss = round(end_mem.rss_mb - self._start_mem.rss_mb, 2)

        return TelemetrySample(
            wall_time_ms=round(wall_s * 1000.0, 4),
            cpu_time_ms=round(cpu_s * 1000.0, 4),
            cpu_pct_single_core=cpu_single,
            cpu_pct_of_host=cpu_host,
            rss_mb=end_mem.rss_mb,
            peak_rss_mb=end_mem.peak_rss_mb,
            delta_rss_mb=delta_rss,
        )


@dataclass
class ScenarioBenchmarkRecord:
    """Normalized benchmark output record across all Phase H scenarios."""

    scenario: str
    case_name: str
    category: str
    execution_mode: str
    iterations: int
    warmup_iterations: int
    success_count: int
    failure_count: int
    timeout_count: int
    error_rate: float
    timeout_rate: float
    throughput_rps: float
    wall_time_ms: float
    latency: LatencyStats
    provider_latency_ms: Optional[LatencyStats] = None
    orchestration_overhead_ms: Optional[float] = None
    cpu_pct_single_core: Optional[float] = None
    cpu_pct_of_host: Optional[float] = None
    rss_mb: Optional[float] = None
    peak_rss_mb: Optional[float] = None
    delta_rss_mb: Optional[float] = None
    token_usage: Optional[Dict[str, Any]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.scenario}::{self.case_name}"

    def to_dict(self) -> Dict[str, Any]:
        payload = asdict(self)
        payload["latency"] = self.latency.to_dict()
        if self.provider_latency_ms is not None:
            payload["provider_latency_ms"] = self.provider_latency_ms.to_dict()
        return payload

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ScenarioBenchmarkRecord":
        latency = LatencyStats(**data["latency"])
        prov = (
            LatencyStats(**data["provider_latency_ms"])
            if data.get("provider_latency_ms") is not None
            else None
        )
        return cls(
            scenario=data["scenario"],
            case_name=data["case_name"],
            category=data["category"],
            execution_mode=data["execution_mode"],
            iterations=int(data["iterations"]),
            warmup_iterations=int(data.get("warmup_iterations", 0)),
            success_count=int(data["success_count"]),
            failure_count=int(data["failure_count"]),
            timeout_count=int(data.get("timeout_count", 0)),
            error_rate=float(data["error_rate"]),
            timeout_rate=float(data.get("timeout_rate", 0.0)),
            throughput_rps=float(data["throughput_rps"]),
            wall_time_ms=float(data["wall_time_ms"]),
            latency=latency,
            provider_latency_ms=prov,
            orchestration_overhead_ms=data.get("orchestration_overhead_ms"),
            cpu_pct_single_core=data.get("cpu_pct_single_core"),
            cpu_pct_of_host=data.get("cpu_pct_of_host"),
            rss_mb=data.get("rss_mb"),
            peak_rss_mb=data.get("peak_rss_mb"),
            delta_rss_mb=data.get("delta_rss_mb"),
            token_usage=data.get("token_usage"),
            metadata=dict(data.get("metadata") or {}),
        )


def _run_git_cmd(args: List[str]) -> str:
    try:
        proc = subprocess.run(
            ["git", *args],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return "unknown"


def collect_environment_metadata(
    config: BenchmarkConfig,
    run_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Capture reproducibility metadata without exposing secrets or env credentials."""
    mem = read_process_memory()
    return {
        "run_id": run_id
        or f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:6]}",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_sha": _run_git_cmd(["rev-parse", "--short", "HEAD"]),
        "git_branch": _run_git_cmd(["rev-parse", "--abbrev-ref", "HEAD"]),
        "python_version": platform.python_version(),
        "os": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unknown",
        "cpu_logical_count": os.cpu_count() or 1,
        "system_total_ram_mb": mem.system_total_mb,
        "system_available_ram_mb": mem.system_available_mb,
        "provider": config.provider,
        "allow_real_provider": config.allow_real_provider,
        "embedding_provider": config.embedding_provider,
        "iterations": config.iterations,
        "warmup_iterations": config.warmup_iterations,
        "rag_dataset_sizes": list(config.rag.dataset_sizes),
        "concurrency_levels": list(config.concurrency.levels),
    }


@dataclass
class BenchmarkSuiteReport:
    """Complete Phase H benchmark suite output."""

    run_id: str
    environment: Dict[str, Any]
    config: Dict[str, Any]
    records: List[ScenarioBenchmarkRecord]
    notes: List[str] = field(default_factory=list)
    regression: Optional[Dict[str, Any]] = None
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "environment": self.environment,
            "config": self.config,
            "notes": self.notes,
            "regression": self.regression,
            "records": [r.to_dict() for r in self.records],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BenchmarkSuiteReport":
        return cls(
            schema_version=str(data.get("schema_version", SCHEMA_VERSION)),
            run_id=str(data.get("run_id", "unknown")),
            environment=dict(data.get("environment") or {}),
            config=dict(data.get("config") or {}),
            notes=list(data.get("notes") or []),
            regression=data.get("regression"),
            records=[ScenarioBenchmarkRecord.from_dict(r) for r in data.get("records", [])],
        )


def export_json(report: BenchmarkSuiteReport, destination: Path | str) -> Path:
    """Write benchmark suite report to JSON."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def export_csv(report: BenchmarkSuiteReport, destination: Path | str) -> Path:
    """Write flattened benchmark metrics to CSV."""
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "run_id",
        "scenario",
        "case_name",
        "category",
        "execution_mode",
        "iterations",
        "success_count",
        "failure_count",
        "timeout_count",
        "error_rate",
        "timeout_rate",
        "throughput_rps",
        "wall_time_ms",
        "min_ms",
        "mean_ms",
        "p50_ms",
        "p90_ms",
        "p95_ms",
        "p99_ms",
        "max_ms",
        "p99_reliable",
        "provider_p50_ms",
        "orchestration_overhead_ms",
        "cpu_pct_single_core",
        "cpu_pct_of_host",
        "rss_mb",
        "peak_rss_mb",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for rec in report.records:
            writer.writerow(
                {
                    "run_id": report.run_id,
                    "scenario": rec.scenario,
                    "case_name": rec.case_name,
                    "category": rec.category,
                    "execution_mode": rec.execution_mode,
                    "iterations": rec.iterations,
                    "success_count": rec.success_count,
                    "failure_count": rec.failure_count,
                    "timeout_count": rec.timeout_count,
                    "error_rate": rec.error_rate,
                    "timeout_rate": rec.timeout_rate,
                    "throughput_rps": rec.throughput_rps,
                    "wall_time_ms": rec.wall_time_ms,
                    "min_ms": rec.latency.min_ms,
                    "mean_ms": rec.latency.mean_ms,
                    "p50_ms": rec.latency.p50_ms,
                    "p90_ms": rec.latency.p90_ms,
                    "p95_ms": rec.latency.p95_ms,
                    "p99_ms": rec.latency.p99_ms,
                    "max_ms": rec.latency.max_ms,
                    "p99_reliable": rec.latency.p99_reliable,
                    "provider_p50_ms": (
                        rec.provider_latency_ms.p50_ms if rec.provider_latency_ms else ""
                    ),
                    "orchestration_overhead_ms": (
                        rec.orchestration_overhead_ms
                        if rec.orchestration_overhead_ms is not None
                        else ""
                    ),
                    "cpu_pct_single_core": (
                        rec.cpu_pct_single_core if rec.cpu_pct_single_core is not None else ""
                    ),
                    "cpu_pct_of_host": (
                        rec.cpu_pct_of_host if rec.cpu_pct_of_host is not None else ""
                    ),
                    "rss_mb": rec.rss_mb if rec.rss_mb is not None else "",
                    "peak_rss_mb": rec.peak_rss_mb if rec.peak_rss_mb is not None else "",
                }
            )
    return path


def save_baseline(report: BenchmarkSuiteReport, baseline_path: Path | str) -> Path:
    """Explicitly save a baseline file when requested by the operator."""
    return export_json(report, baseline_path)


def load_baseline(baseline_path: Path | str) -> BenchmarkSuiteReport:
    """Load an existing baseline JSON report."""
    path = Path(baseline_path)
    if not path.exists():
        raise FileNotFoundError(f"Benchmark baseline file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    return BenchmarkSuiteReport.from_dict(data)


def compare_against_baseline(
    current: BenchmarkSuiteReport,
    baseline: BenchmarkSuiteReport,
    thresholds: RegressionThresholds,
) -> Dict[str, Any]:
    """Compare current run metrics against baseline thresholds with noise guards."""
    baseline_map = {rec.key: rec for rec in baseline.records}
    comparisons: List[Dict[str, Any]] = []
    warnings: List[str] = []

    for rec in current.records:
        base = baseline_map.get(rec.key)
        if base is None:
            comparisons.append(
                {
                    "key": rec.key,
                    "status": "NEW",
                    "p50_delta_pct": None,
                    "p95_delta_pct": None,
                    "throughput_delta_pct": None,
                    "error_rate_delta": None,
                    "reasons": ["Not present in baseline"],
                }
            )
            continue

        reasons: List[str] = []

        p50_diff_ms = rec.latency.p50_ms - base.latency.p50_ms
        p50_pct = (
            ((rec.latency.p50_ms - base.latency.p50_ms) / base.latency.p50_ms) * 100.0
            if base.latency.p50_ms > 0
            else 0.0
        )
        if (
            p50_pct > thresholds.p50_regression_pct
            and p50_diff_ms >= thresholds.min_absolute_delta_ms
        ):
            reasons.append(
                f"p50 regressed +{p50_pct:.1f}% (+{p50_diff_ms:.2f}ms > "
                f"{thresholds.p50_regression_pct:.1f}%)"
            )

        p95_diff_ms = rec.latency.p95_ms - base.latency.p95_ms
        p95_pct = (
            ((rec.latency.p95_ms - base.latency.p95_ms) / base.latency.p95_ms) * 100.0
            if base.latency.p95_ms > 0
            else 0.0
        )
        if (
            p95_pct > thresholds.p95_regression_pct
            and p95_diff_ms >= thresholds.min_absolute_delta_ms
        ):
            reasons.append(
                f"p95 regressed +{p95_pct:.1f}% (+{p95_diff_ms:.2f}ms > "
                f"{thresholds.p95_regression_pct:.1f}%)"
            )

        tp_pct = (
            ((rec.throughput_rps - base.throughput_rps) / base.throughput_rps) * 100.0
            if base.throughput_rps > 0
            else 0.0
        )
        # Apply noise floor only when baseline & current average latency are sub-millisecond
        if (
            tp_pct < -thresholds.throughput_drop_pct
            and max(rec.latency.mean_ms, base.latency.mean_ms) >= thresholds.min_absolute_delta_ms
        ):
            reasons.append(
                f"throughput dropped {tp_pct:.1f}% (limit -{thresholds.throughput_drop_pct:.1f}%)"
            )

        err_delta = rec.error_rate - base.error_rate
        if err_delta > thresholds.max_error_rate_increase:
            reasons.append(
                f"error_rate increased +{err_delta:.3f} "
                f"(limit +{thresholds.max_error_rate_increase:.3f})"
            )

        status = "WARN" if reasons else "PASS"
        if reasons:
            warnings.append(f"{rec.key}: {'; '.join(reasons)}")

        comparisons.append(
            {
                "key": rec.key,
                "status": status,
                "baseline_p50_ms": base.latency.p50_ms,
                "current_p50_ms": rec.latency.p50_ms,
                "p50_delta_pct": round(p50_pct, 2),
                "baseline_p95_ms": base.latency.p95_ms,
                "current_p95_ms": rec.latency.p95_ms,
                "p95_delta_pct": round(p95_pct, 2),
                "baseline_throughput_rps": base.throughput_rps,
                "current_throughput_rps": rec.throughput_rps,
                "throughput_delta_pct": round(tp_pct, 2),
                "error_rate_delta": round(err_delta, 4),
                "reasons": reasons,
            }
        )

    return {
        "baseline_run_id": baseline.run_id,
        "overall_status": "WARN" if warnings else "PASS",
        "warning_count": len(warnings),
        "warnings": warnings,
        "comparisons": comparisons,
    }
