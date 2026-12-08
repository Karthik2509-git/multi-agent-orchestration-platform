"""YAML configuration loader and validator for Phase H benchmarks."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "benchmark_config.yaml"
SUPPORTED_PROVIDERS = {"mock", "openrouter", "gemini", "groq", "openai"}
REAL_PROVIDERS = {"openrouter", "gemini", "groq", "openai"}
SUPPORTED_EMBEDDING_PROVIDERS = {"mock", "local"}


@dataclass
class RAGBenchmarkConfig:
    dataset_sizes: List[int] = field(default_factory=lambda: [100, 500, 1000])
    top_k_values: List[int] = field(default_factory=lambda: [3, 5, 10])
    queries_per_size: int = 10


@dataclass
class ConcurrencyBenchmarkConfig:
    levels: List[int] = field(default_factory=lambda: [1, 5, 10, 25])
    requests_per_level: int = 25
    max_requests_cap: int = 200
    timeout_seconds: float = 10.0


@dataclass
class FailureBenchmarkConfig:
    slow_llm_delay_seconds: float = 0.12
    timeout_seconds: float = 0.04
    iterations: int = 5


@dataclass
class RegressionThresholds:
    p50_regression_pct: float = 15.0
    p95_regression_pct: float = 20.0
    throughput_drop_pct: float = 15.0
    max_error_rate_increase: float = 0.02
    min_absolute_delta_ms: float = 1.0


@dataclass
class BenchmarkPaths:
    output_dir: str = "benchmarks/results/local"
    baseline_path: str = "benchmarks/results/phase_h_baseline.json"


@dataclass
class BenchmarkConfig:
    """Validated benchmark configuration."""

    provider: str = "mock"
    allow_real_provider: bool = False
    embedding_provider: str = "mock"
    probe_local_onnx: bool = True
    iterations: int = 15
    warmup_iterations: int = 3
    mock_simulated_latency_ms: float = 0.0
    real_providers: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    rag: RAGBenchmarkConfig = field(default_factory=RAGBenchmarkConfig)
    concurrency: ConcurrencyBenchmarkConfig = field(default_factory=ConcurrencyBenchmarkConfig)
    failure_recovery: FailureBenchmarkConfig = field(default_factory=FailureBenchmarkConfig)
    regression: RegressionThresholds = field(default_factory=RegressionThresholds)
    paths: BenchmarkPaths = field(default_factory=BenchmarkPaths)

    def validate(self) -> None:
        """Validate safety guards and numeric constraints."""
        if self.provider not in SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unsupported provider '{self.provider}'. Allowed: {sorted(SUPPORTED_PROVIDERS)}"
            )
        if self.provider in REAL_PROVIDERS and not self.allow_real_provider:
            raise ValueError(
                f"Real provider '{self.provider}' requires allow_real_provider=True "
                "and explicit CLI opt-in (--allow-real-provider)."
            )
        if self.embedding_provider not in SUPPORTED_EMBEDDING_PROVIDERS:
            raise ValueError(
                f"Unsupported embedding_provider '{self.embedding_provider}'. "
                f"Allowed: {sorted(SUPPORTED_EMBEDDING_PROVIDERS)}"
            )
        if self.iterations < 1:
            raise ValueError("iterations must be >= 1")
        if self.warmup_iterations < 0:
            raise ValueError("warmup_iterations must be >= 0")
        if self.concurrency.max_requests_cap < 1:
            raise ValueError("concurrency.max_requests_cap must be >= 1")
        if any(level < 1 for level in self.concurrency.levels):
            raise ValueError("All concurrency levels must be >= 1")
        if any(size < 1 for size in self.rag.dataset_sizes):
            raise ValueError("All RAG dataset sizes must be >= 1")
        if self.rag.queries_per_size < 1:
            raise ValueError("rag.queries_per_size must be >= 1")

    def to_safe_dict(self) -> Dict[str, Any]:
        """Serialize configuration cleanly without secrets."""
        return {
            "provider": self.provider,
            "allow_real_provider": self.allow_real_provider,
            "embedding_provider": self.embedding_provider,
            "probe_local_onnx": self.probe_local_onnx,
            "iterations": self.iterations,
            "warmup_iterations": self.warmup_iterations,
            "mock_simulated_latency_ms": self.mock_simulated_latency_ms,
            "rag": {
                "dataset_sizes": list(self.rag.dataset_sizes),
                "top_k_values": list(self.rag.top_k_values),
                "queries_per_size": self.rag.queries_per_size,
            },
            "concurrency": {
                "levels": list(self.concurrency.levels),
                "requests_per_level": self.concurrency.requests_per_level,
                "max_requests_cap": self.concurrency.max_requests_cap,
                "timeout_seconds": self.concurrency.timeout_seconds,
            },
            "failure_recovery": {
                "slow_llm_delay_seconds": self.failure_recovery.slow_llm_delay_seconds,
                "timeout_seconds": self.failure_recovery.timeout_seconds,
                "iterations": self.failure_recovery.iterations,
            },
            "regression": {
                "p50_regression_pct": self.regression.p50_regression_pct,
                "p95_regression_pct": self.regression.p95_regression_pct,
                "throughput_drop_pct": self.regression.throughput_drop_pct,
                "max_error_rate_increase": self.regression.max_error_rate_increase,
                "min_absolute_delta_ms": self.regression.min_absolute_delta_ms,
            },
            "paths": {
                "output_dir": self.paths.output_dir,
                "baseline_path": self.paths.baseline_path,
            },
        }


def load_benchmark_config(
    config_path: Optional[Path | str] = None,
    *,
    provider_override: Optional[str] = None,
    allow_real_provider: Optional[bool] = None,
    iterations_override: Optional[int] = None,
    warmup_override: Optional[int] = None,
    rag_sizes_override: Optional[List[int]] = None,
    output_dir_override: Optional[str] = None,
    baseline_path_override: Optional[str] = None,
) -> BenchmarkConfig:
    """Load YAML benchmark configuration with optional CLI overrides."""
    path = Path(config_path) if config_path else DEFAULT_CONFIG_PATH
    raw: Dict[str, Any] = {}
    if path.exists():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            raw = loaded

    mock_cfg = raw.get("mock_provider") or {}
    rag_cfg = raw.get("rag") or {}
    conc_cfg = raw.get("concurrency") or {}
    fail_cfg = raw.get("failure_recovery") or {}
    reg_cfg = raw.get("regression") or {}
    paths_cfg = raw.get("paths") or {}

    config = BenchmarkConfig(
        provider=str(provider_override or raw.get("provider", "mock")).lower(),
        allow_real_provider=(
            bool(allow_real_provider)
            if allow_real_provider is not None
            else bool(raw.get("allow_real_provider", False))
        ),
        embedding_provider=str(raw.get("embedding_provider", "mock")).lower(),
        probe_local_onnx=bool(raw.get("probe_local_onnx", True)),
        iterations=(
            int(iterations_override)
            if iterations_override is not None
            else int(raw.get("iterations", 15))
        ),
        warmup_iterations=(
            int(warmup_override)
            if warmup_override is not None
            else int(raw.get("warmup_iterations", 3))
        ),
        mock_simulated_latency_ms=float(mock_cfg.get("simulated_latency_ms", 0.0)),
        real_providers=dict(raw.get("real_providers") or {}),
        rag=RAGBenchmarkConfig(
            dataset_sizes=list(
                rag_sizes_override or rag_cfg.get("dataset_sizes", [100, 500, 1000])
            ),
            top_k_values=list(rag_cfg.get("top_k_values", [3, 5, 10])),
            queries_per_size=int(rag_cfg.get("queries_per_size", 10)),
        ),
        concurrency=ConcurrencyBenchmarkConfig(
            levels=list(conc_cfg.get("levels", [1, 5, 10, 25])),
            requests_per_level=int(conc_cfg.get("requests_per_level", 25)),
            max_requests_cap=int(conc_cfg.get("max_requests_cap", 200)),
            timeout_seconds=float(conc_cfg.get("timeout_seconds", 10.0)),
        ),
        failure_recovery=FailureBenchmarkConfig(
            slow_llm_delay_seconds=float(fail_cfg.get("slow_llm_delay_seconds", 0.12)),
            timeout_seconds=float(fail_cfg.get("timeout_seconds", 0.04)),
            iterations=int(fail_cfg.get("iterations", 5)),
        ),
        regression=RegressionThresholds(
            p50_regression_pct=float(reg_cfg.get("p50_regression_pct", 15.0)),
            p95_regression_pct=float(reg_cfg.get("p95_regression_pct", 20.0)),
            throughput_drop_pct=float(reg_cfg.get("throughput_drop_pct", 15.0)),
            max_error_rate_increase=float(reg_cfg.get("max_error_rate_increase", 0.02)),
            min_absolute_delta_ms=float(reg_cfg.get("min_absolute_delta_ms", 1.0)),
        ),
        paths=BenchmarkPaths(
            output_dir=str(
                output_dir_override or paths_cfg.get("output_dir", "benchmarks/results/local")
            ),
            baseline_path=str(
                baseline_path_override
                or paths_cfg.get("baseline_path", "benchmarks/results/phase_h_baseline.json")
            ),
        ),
    )
    config.validate()
    return config
