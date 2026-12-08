# ==============================================================================
# Multi-Agent Orchestration Platform - Production Dockerfile
# Python Baseline: 3.12-slim (multi-stage, non-root UID 10001)
# ==============================================================================

FROM python:3.12-slim AS builder

ARG PRELOAD_ONNX_MODEL=true

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /build

# Create isolated virtual environment and install runtime dependencies
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt

# Pre-warm Chroma's local ONNX embedding model (all-MiniLM-L6-v2) so runtime
# containers start reproducibly even without outbound internet access.
RUN mkdir -p /opt/chroma-cache/.cache \
    && if [ "$PRELOAD_ONNX_MODEL" = "true" ]; then \
        HOME=/opt/chroma-cache /opt/venv/bin/python -c \
        "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction; ef = DefaultEmbeddingFunction(); ef(['warmup'])"; \
    fi


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH="/app" \
    PATH="/opt/venv/bin:$PATH" \
    HOME="/home/appuser" \
    PORT=8000

WORKDIR /app

# Install curl for container health checks and create deterministic non-root user (UID/GID 10001)
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 appuser \
    && useradd --uid 10001 --gid 10001 --create-home --home-dir /home/appuser --shell /bin/bash appuser

# Copy virtual environment and pre-warmed ONNX cache from builder
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chown=10001:10001 /opt/chroma-cache/.cache /home/appuser/.cache

# Copy application source
COPY --chown=10001:10001 src/ /app/src/

# Pre-create persistent data directories for Chroma RAG and long-term memory
RUN mkdir -p /app/data/chroma /app/data/chroma_memory \
    && chown -R 10001:10001 /app

# Drop root privileges
USER 10001:10001

EXPOSE 8000

STOPSIGNAL SIGTERM

# Container healthcheck against the FastAPI liveness endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Start Uvicorn ASGI server with proxy headers and graceful shutdown timeout
CMD ["python", "-m", "uvicorn", "src.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--timeout-graceful-shutdown", "30"]
