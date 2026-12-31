[CmdletBinding()]
param(
    [Parameter(Position=0, Mandatory=$true)]
    [string]$Preset,
    [Parameter(Position=1, Mandatory=$true)]
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,47}$')]
    [string]$Profile,
    [string]$Name = "",
    [string]$Domain = "",
    [string]$Theme = "",
    [ValidateRange(1024,65535)][int]$WebPort = 3000,
    [ValidateRange(1024,65535)][int]$ApiPort = 8000
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv/Scripts/python.exe'
$profileDir = Join-Path $root "frontend/stores/$Profile"

if (!(Test-Path -LiteralPath (Join-Path $profileDir 'store.json'))) {
    if (!$Name) { $Name = "$Preset Demo" }
    if (!$Domain) { $Domain = "$Profile.local.test" }
    $cliArgs = @(
        '-m', 'app.cli', 'onboard',
        '--preset', $Preset,
        '--profile', $Profile,
        '--name', $Name,
        '--domain', $Domain,
        '--contact', "support@$Domain",
        '--no-deploy'
    )
    if ($Theme) { $cliArgs += @('--theme', $Theme) }
    Push-Location $backend
    try {
        & $python @cliArgs
        if ($LASTEXITCODE) { throw "Failed to scaffold profile '$Profile' from preset '$Preset'." }
    } finally {
        Pop-Location
    }
}

& (Join-Path $PSScriptRoot 'preview.ps1') -Store $Profile -WebPort $WebPort -ApiPort $ApiPort
