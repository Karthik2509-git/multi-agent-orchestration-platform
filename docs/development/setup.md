# Local Development Setup

This guide walks through configuring a local development environment for the Multi-Agent AI Orchestration Platform.

---

## 1. System Requirements

- **Python**: Version 3.11, 3.12, or 3.13 (Python 3.12 is recommended and used in the container image).
- **Git**: Modern version for version control.
- **Operating System**: Linux, macOS, or Windows (tested on both POSIX and Windows PowerShell environments).
- **Docker & Docker Compose**: Optional for local execution; required for containerized deployment.

---

## 2. Step-by-Step Installation

### Step 2.1 — Clone the Repository
```bash
git clone https://github.com/Karthik2509-git/multi-agent-orchestration-platform.git
cd multi-agent-orchestration-platform
```

### Step 2.2 — Create and Activate a Virtual Environment
```bash
# On Linux / macOS
python3 -m venv .venv
source .venv/bin/activate

# On Windows (PowerShell)
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### Step 2.3 — Install Dependencies
```bash
pip install --upgrade pip
pip install -r requirements-dev.txt
```

> **Note**: `requirements-dev.txt` installs all runtime production dependencies plus testing (`pytest`, `pytest-asyncio`, `anyio`) and code formatting tools (`ruff`).

---

## 3. Environment Configuration

Copy the template configuration file:
```bash
cp .env.example .env
```

### Zero-Cost Offline Development Mode (Recommended)
To run the platform completely offline without external API keys or network requests:
```ini
LLM_PROVIDER=mock
CHECKPOINT_BACKEND=memory
AUTH_MODE=dev
AUTH_DEV_BYPASS_ENABLED=true
RAG_EMBEDDING_PROVIDER=mock
RAG_PERSIST_DIRECTORY=./data/chroma
MEMORY_PERSIST_DIRECTORY=./data/chroma_memory
```
When `LLM_PROVIDER=mock`, the system routes all agent completions through `MockLLMProvider`, allowing complete testing of the supervisor, specialists, tool registry, memory, and RAG pipelines without billing or external network dependencies.

### Real Provider Configuration
If connecting to an external LLM provider, set `LLM_PROVIDER` and provide the corresponding API key:
Provider selection and credentials are configured exclusively via `.env` or process environment variables (`Settings` is cached with `@lru_cache`, so you must **restart the backend** after changing any variable). For real providers, `LLM_PROVIDER` and the corresponding `<PROVIDER>_API_KEY` are **mandatory** (missing keys fail with `503 Service Unavailable`; there is no automatic fallback to `mock`), while `<PROVIDER>_MODEL` is **optional** (defaults shown below):

- **OpenRouter** (access to free and commercial models):
- **OpenRouter** (access to free and commercial models; base URL `https://openrouter.ai/api/v1`):
  ```ini
  LLM_PROVIDER=openrouter
  OPENROUTER_API_KEY=your_openrouter_api_key
  OPENROUTER_MODEL=openrouter/free
  ```
- **Google Gemini**:
  ```ini
  LLM_PROVIDER=gemini
  GEMINI_API_KEY=your_gemini_api_key
  GEMINI_MODEL=gemini-2.5-flash
  ```
- **Groq** (ultra-low-latency LPU inference):
- **Groq** (ultra-low-latency LPU inference; base URL `https://api.groq.com/openai/v1`):
  ```ini
  LLM_PROVIDER=groq
  GROQ_API_KEY=your_groq_api_key
  GROQ_MODEL=llama-3.3-70b-versatile
  ```
- **OpenAI**:
  ```ini
  LLM_PROVIDER=openai
  OPENAI_API_KEY=your_openai_api_key
  OPENAI_MODEL=gpt-4o-mini
  ```

> **Note on RAG Embeddings:** `RAG_EMBEDDING_PROVIDER` (`local` | `mock` | `openai`) is independent of `LLM_PROVIDER`. You can run a real LLM while keeping `RAG_EMBEDDING_PROVIDER=mock` (64d) or switching to `RAG_EMBEDDING_PROVIDER=local` (384d offline ONNX `all-MiniLM-L6-v2`). If changing embedding providers, point `RAG_PERSIST_DIRECTORY` and `MEMORY_PERSIST_DIRECTORY` to clean folders (or delete/re-ingest existing Chroma collections) to prevent vector dimension mismatch errors.
>
> **Note on Docker Compose:** `docker-compose.yml` does not forward LLM or embedding variables automatically; add `env_file: .env` or explicit `environment:` mappings to `backend` and recreate the container.

---

## 4. Storage & Persistence Services

### PostgreSQL (Working Memory Checkpointer & Security Storage)
- When `CHECKPOINT_BACKEND=postgres`, the system connects to PostgreSQL via component settings or `DATABASE_URL` (`postgresql://postgres:...@localhost:5432/orchestrator_db`, normalizing `postgresql+asyncpg://`).
- For zero-dependency local testing, set `CHECKPOINT_BACKEND=memory` and `SECURITY_STORAGE_BACKEND=memory` (prohibited in `APP_ENV=production`).

### Chroma DB (Vector & Semantic Memory)
- Chroma vectors are stored on disk at `RAG_PERSIST_DIRECTORY` (`./data/chroma`) and `MEMORY_PERSIST_DIRECTORY` (`./data/chroma_memory`).
- The directories are automatically created on startup if they do not exist.

### Redis Status
- Redis 7 is configured in `docker-compose.yml` and backs shared JWT revocation and distributed rate limiting (`RedisSecurityStore`) when `SECURITY_STORAGE_BACKEND=auto` (in production) or `redis`.
- `/api/v1/health` reports `"redis": "non_critical"` for base process readiness, while `REVOCATION_FAIL_CLOSED` and `RATE_LIMIT_FAIL_CLOSED` control request behavior during Redis outages.

---

## 5. Running the Application

Launch the ASGI application using Uvicorn:
```bash
python -m uvicorn src.app.main:app --host 127.0.0.1 --port 8000 --reload
```

Once started:
- **Interactive OpenAPI Documentation**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
- **ReDoc Documentation**: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)
- **Liveness Check**: [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
- **Readiness Check**: [http://127.0.0.1:8000/api/v1/health](http://127.0.0.1:8000/api/v1/health)
- **Active LLM Provider Check (secret-free)**: `GET http://127.0.0.1:8000/api/v1/llm/providers`

### Restarting & Verifying Provider Changes
1. Stop the running Uvicorn process (`Ctrl+C` in its terminal, or on Windows PowerShell stop processes bound to port `8000`) so cached `get_settings()` and service singletons are cleared, then relaunch Uvicorn. Remember that shell environment variables override `.env`.
2. Query `GET /api/v1/llm/providers` (returns `active_provider`, per-provider `configured` booleans, and `model` without exposing keys) and `GET /api/v1/health` (`dependencies.llm_provider` should read `"configured (<provider>)"`).
