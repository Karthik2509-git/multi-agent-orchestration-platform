# Infrastructure Verification Utilities

Reusable PowerShell verification entry point for Windows hosts:

```powershell
# Check executables, Python 3.12, Docker/Compose, PostgreSQL/Redis TCP ports, and secret-safe env keys
powershell -ExecutionPolicy Bypass -File scripts/verification/verify_infra.ps1

# Also probe a running API instance (/health and /api/v1/health)
powershell -ExecutionPolicy Bypass -File scripts/verification/verify_infra.ps1 -CheckLiveApi -ApiBaseUrl http://127.0.0.1:8000
```

Exit codes:
- `0`: All checks passed (`[PASS]`).
- `1`: One or more configuration/application checks failed (`[FAIL]`).
- `2`: Zero failures, but one or more infrastructure prerequisites are unavailable (`[BLOCKED]`).
