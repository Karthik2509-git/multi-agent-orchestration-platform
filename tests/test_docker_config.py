"""Static verification tests for Docker and Docker Compose hardening (Phase C)."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_dockerfile_hardening_invariants() -> None:
    """Verify multi-stage build, non-root UID 10001, ONNX cache, and graceful shutdown."""
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "AS builder" in dockerfile
    assert "AS runtime" in dockerfile
    assert "--gid 10001" in dockerfile
    assert "--uid 10001" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert "DefaultEmbeddingFunction" in dockerfile
    assert "STOPSIGNAL SIGTERM" in dockerfile
    assert "--timeout-graceful-shutdown" in dockerfile
    assert "HEALTHCHECK" in dockerfile


def test_dockerignore_excludes_sensitive_and_local_paths() -> None:
    """Verify .dockerignore blocks secrets, virtualenvs, tests, and local data."""
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    for expected in (".env", ".venv/", ".git/", "data/", "tests/", "scratch/"):
        assert expected in dockerignore


def test_docker_compose_security_and_persistence() -> None:
    """Verify Compose binds DB/Redis to loopback, enforces limits, and mounts persistent data."""
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]

    frontend = services["frontend"]
    assert frontend["ports"] == ["127.0.0.1:3001:3000"]

    backend = services["backend"]
    assert backend["init"] is True
    assert backend["stop_grace_period"] == "35s"
    assert "no-new-privileges:true" in backend["security_opt"]
    assert "chroma_data:/app/data" in backend["volumes"]
    assert backend["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert backend["depends_on"]["redis"]["condition"] == "service_healthy"
    assert "REDIS_PORT=6379" in backend["environment"]
    assert "REDIS_URL=${REDIS_URL:-redis://redis:6379/0}" in backend["environment"]

    # Loopback-only bindings for postgres and redis in local dev compose
    assert services["postgres"]["ports"] == ["127.0.0.1:5432:5432"]
    assert services["redis"]["ports"] == ["127.0.0.1:6380:6379"]
    assert "postgres_data:/var/lib/postgresql/data" in services["postgres"]["volumes"]
    assert "redis_data:/data" in services["redis"]["volumes"]


def test_docker_compose_prod_overlay_removes_db_and_redis_ports() -> None:
    """Verify production overlay enforces production env and drops internal host ports."""
    prod_text = (REPO_ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "APP_ENV=production" in prod_text
    assert "TELEMETRY_RECORD_PAYLOADS=false" in prod_text
    assert "ports: !reset []" in prod_text
