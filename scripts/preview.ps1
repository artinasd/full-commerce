[CmdletBinding()]
param(
    [Parameter(Position=0)]
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,47}$')]
    [string]$Store = 'ava',
    [ValidateRange(1024,65535)][int]$WebPort = 3000,
    [ValidateRange(1024,65535)][int]$ApiPort = 8000
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend '.venv/Scripts/python.exe'
if (!(Test-Path -LiteralPath (Join-Path $frontend "stores/$Store/store.json"))) {
    throw "Unknown store $Store. Choose ava, clothing, gadgets, hooshcard, mehr, retail or your own profile."
}
if (!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath (Join-Path $frontend 'node_modules/next/dist/bin/next'))) {
    throw 'Install the backend virtual environment and frontend dependencies first. See docs/store-profiles.md.'
}
if ($WebPort -eq $ApiPort) { throw 'Choose two different ports.' }
foreach ($port in @($ApiPort, $WebPort)) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $listener.Start() }
    catch { throw "Port $port is busy. Stop the previous preview or supply -WebPort and -ApiPort." }
    finally { $listener.Stop() }
}

# Keep the preview environment and database separate from the caller's store.
$settings = @{
    STORE_PROFILE = $Store
    STORE_DIRECTORY = (Join-Path $frontend 'stores')
    DATABASE_URL = "sqlite+aiosqlite:///./preview-$Store.db"
    ENVIRONMENT = 'development'
    FRONTEND_URL = "http://127.0.0.1:$WebPort"
    API_URL = "http://127.0.0.1:$ApiPort"
    API_INTERNAL_URL = "http://127.0.0.1:$ApiPort"
    RATE_SOURCE = 'manual'
    SMS_PROVIDER = 'mock'
    CRYPTO_VERIFIED_RELAY_ENABLED = 'false'
    PYTHONUTF8 = '1'
}
$previous = @{}
$api = $null
Push-Location $backend
try {
    foreach ($key in $settings.Keys) {
        $previous[$key] = [Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key, $settings[$key])
    }
    & $python -c "from app.core.config import get_settings; s=get_settings(); exit(0 if s.mock_payments and not (s.email_enabled or s.telegram_bot_token or s.bnpl_api_key) else 1)"
    if ($LASTEXITCODE) { throw 'Preview requires local demo settings. Check backend/.env and shell variables for connected payment, email or Telegram providers.' }
    & $python -m alembic upgrade head
    if ($LASTEXITCODE) { throw 'Preview migration failed.' }
    & $python -m app.cli seed
    if ($LASTEXITCODE) { throw 'Preview seed failed.' }
    $api = Start-Job -ArgumentList $backend,$python,$ApiPort -ScriptBlock {
        param($directory,$executable,$port)
        Set-Location $directory
        & $executable -m uvicorn app.main:app --host 127.0.0.1 --port $port
    }
    $ready = $false
    for ($attempt=0; $attempt -lt 60; $attempt++) {
        if ($api.State -in @('Completed','Failed','Stopped')) {
            Receive-Job $api
            break
        }
        try {
            $health = Invoke-RestMethod "$env:API_URL/healthz" -TimeoutSec 2
            if ($health.service -eq "$Store-api") { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if (!$ready) { throw 'The preview API failed to start.' }
    Set-Location $frontend
    Write-Host "Preview $Store at $env:FRONTEND_URL. Stop both servers with Ctrl+C."
    & node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p $WebPort
} finally {
    if ($api) {
        Stop-Job $api
        Remove-Job $api
    }
    foreach ($key in $previous.Keys) {
        [Environment]::SetEnvironmentVariable($key, $previous[$key])
    }
    Pop-Location
}
