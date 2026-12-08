<#
.SYNOPSIS
    Phase I.1 reproducible infrastructure & environment verification utility.

.DESCRIPTION
    Verifies required executables, Python 3.12 availability, Docker/Compose config
    and daemon reachability, PostgreSQL 16 / Redis 7 TCP reachability, and secret-safe
    environment variable presence. Distinguishes application/config failures ([FAIL],
    exit 1) from unavailable local infrastructure ([BLOCKED], exit 2).
#>
[CmdletBinding()]
param(
    [string]$EnvFile = ".env",
    [string]$ApiBaseUrl = "http://127.0.0.1:8000",
    [switch]$CheckLiveApi
)

$ErrorActionPreference = "Continue"

$script:FailCount = 0
$script:BlockedCount = 0
$script:PassCount = 0

function Write-Result {
    param(
        [ValidateSet("PASS", "FAIL", "BLOCKED", "INFO")]
        [string]$Status,
        [string]$Check,
        [string]$Detail
    )
    switch ($Status) {
        "PASS" { $script:PassCount++ }
        "FAIL" { $script:FailCount++ }
        "BLOCKED" { $script:BlockedCount++ }
    }
    Write-Output ("[{0,-7}] {1}: {2}" -f $Status, $Check, $Detail)
}

function Test-TcpPort {
    param([string]$TargetHost, [int]$Port, [int]$TimeoutMs = 1500)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $async = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $wait = $async.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if (-not $wait) { return $false }
        $client.EndConnect($async)
        return $true
    }
    catch {
        return $false
    }
    finally {
        $client.Close()
    }
}

Write-Output "=== Multi-Agent Platform Infrastructure Verification ==="

# 1. Required executables
foreach ($exe in @("git", "docker")) {
    $cmd = Get-Command $exe -ErrorAction SilentlyContinue
    if ($cmd) {
        Write-Result -Status "PASS" -Check "Executable '$exe'" -Detail $cmd.Source
    }
    else {
        Write-Result -Status "FAIL" -Check "Executable '$exe'" -Detail "Not found on PATH"
    }
}

# 2. Python 3.12 runtime check (target runtime)
$py312 = & py -3.12 --version 2>$null
if ($LASTEXITCODE -eq 0 -and $py312 -match "3\.12\.") {
    Write-Result -Status "PASS" -Check "Python 3.12" -Detail $py312.Trim()
}
else {
    $fallbackPy = & .venv\Scripts\python.exe --version 2>$null
    Write-Result -Status "BLOCKED" -Check "Python 3.12" -Detail "Python 3.12 not installed (active .venv: $fallbackPy)"
}

# 3. Docker Compose CLI & configuration validation
$composeVer = & docker compose version 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Result -Status "PASS" -Check "Docker Compose CLI" -Detail $composeVer.Trim()
    & docker compose config --quiet 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Result -Status "PASS" -Check "Compose config (dev)" -Detail "docker-compose.yml valid"
    }
    else {
        Write-Result -Status "FAIL" -Check "Compose config (dev)" -Detail "docker compose config --quiet failed"
    }

    & docker compose -f docker-compose.yml -f docker-compose.prod.yml config --quiet 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Result -Status "PASS" -Check "Compose config (prod)" -Detail "docker-compose.prod.yml overlay valid"
    }
    else {
        Write-Result -Status "FAIL" -Check "Compose config (prod)" -Detail "Prod compose overlay invalid"
    }
}
else {
    Write-Result -Status "FAIL" -Check "Docker Compose CLI" -Detail "docker compose command unavailable"
}

# 4. Docker daemon availability
$null = & docker info 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Result -Status "PASS" -Check "Docker Engine" -Detail "Daemon reachable"
}
else {
    Write-Result -Status "BLOCKED" -Check "Docker Engine" -Detail "Docker Desktop daemon is offline"
}

# 5. PostgreSQL 16 & Redis 7 reachability
if (Test-TcpPort -TargetHost "127.0.0.1" -Port 5432) {
    Write-Result -Status "PASS" -Check "PostgreSQL TCP 5432" -Detail "Accepting connections on 127.0.0.1:5432"
}
else {
    Write-Result -Status "BLOCKED" -Check "PostgreSQL TCP 5432" -Detail "127.0.0.1:5432 unreachable"
}

if (Test-TcpPort -TargetHost "127.0.0.1" -Port 6379) {
    Write-Result -Status "PASS" -Check "Redis TCP 6379" -Detail "Accepting connections on 127.0.0.1:6379 (non_critical)"
}
else {
    Write-Result -Status "BLOCKED" -Check "Redis TCP 6379" -Detail "127.0.0.1:6379 unreachable (non_critical in readiness)"
}

# 6. Secret-safe environment variable inspection (NEVER prints values)
$envMap = @{}
if (Test-Path $EnvFile) {
    Get-Content $EnvFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
            $idx = $line.IndexOf("=")
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim().Trim('"').Trim("'")
            $envMap[$k] = $v
        }
    }
    Write-Result -Status "PASS" -Check "Env file '$EnvFile'" -Detail "Present (values redacted)"
}
else {
    Write-Result -Status "BLOCKED" -Check "Env file '$EnvFile'" -Detail "File not found (copy .env.example to .env before live startup)"
}

$requiredKeys = @("APP_ENV", "AUTH_MODE", "CHECKPOINT_BACKEND", "POSTGRES_PASSWORD", "LLM_PROVIDER")
foreach ($key in $requiredKeys) {
    $rawVal = if ($envMap.ContainsKey($key)) { $envMap[$key] } else { [Environment]::GetEnvironmentVariable($key) }
    if ([string]::IsNullOrWhiteSpace($rawVal)) {
        Write-Result -Status "BLOCKED" -Check "Env key '$key'" -Detail "MISSING"
    }
    elseif ($rawVal -in @("changeme_in_production", "postgres_dev_password")) {
        Write-Result -Status "INFO" -Check "Env key '$key'" -Detail "SET (development default placeholder)"
    }
    else {
        Write-Result -Status "PASS" -Check "Env key '$key'" -Detail "SET (value hidden)"
    }
}

# 7. Optional live API health check
if ($CheckLiveApi) {
    foreach ($path in @("/health", "/api/v1/health")) {
        try {
            $resp = Invoke-WebRequest -Uri "$ApiBaseUrl$path" -TimeoutSec 5 -UseBasicParsing
            if ($resp.StatusCode -eq 200) {
                Write-Result -Status "PASS" -Check "API $path" -Detail "HTTP 200"
            }
            else {
                Write-Result -Status "FAIL" -Check "API $path" -Detail "HTTP $($resp.StatusCode)"
            }
        }
        catch {
            Write-Result -Status "BLOCKED" -Check "API $path" -Detail "Endpoint unreachable at $ApiBaseUrl$path"
        }
    }
}

Write-Output ""
Write-Output "Summary: PASS=$($script:PassCount) FAIL=$($script:FailCount) BLOCKED=$($script:BlockedCount)"

if ($script:FailCount -gt 0) { exit 1 }
if ($script:BlockedCount -gt 0) { exit 2 }
exit 0
