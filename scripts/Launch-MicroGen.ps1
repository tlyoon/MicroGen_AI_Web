<#
.SYNOPSIS
Windows-portable launcher for MicroGen_AI_Web (MAW).

On first launch on any freshly git-pulled Windows PC, automatically searches
for an existing `microgen_ai` Python environment (or creates one), verifies and
installs any missing required libraries from `requirements-worker.txt`, checks
`%LOCALAPPDATA%\Microvid` credentials and working directories, and runs the
requested MAW module inside `microgen_ai`.

.EXAMPLE
.\scripts\Launch-MicroGen.ps1 -EnsureOnly

.EXAMPLE
.\scripts\Launch-MicroGen.ps1 -Doctor

.EXAMPLE
.\scripts\Launch-MicroGen.ps1 -Module selenium_pipeline.hybrid_runner -Arguments @("fleet-status", "--source-root", "G:\My Drive\Serway\Serway_22_27", "--chapters", "22-27")
#>
param(
    [switch]$EnsureOnly,
    [switch]$Doctor,
    [switch]$InstallSystemTools,
    [string]$Module = "selenium_pipeline.hybrid_runner",
    [string[]]$Arguments = @()
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path

# Locate any bootstrap Python on Windows (prefer existing microgen_ai, then py/python)
$BootstrapPy = $null
$Candidates = @(
    (Join-Path $env:USERPROFILE "miniforge3\envs\microgen_ai\python.exe"),
    (Join-Path $env:USERPROFILE "mambaforge\envs\microgen_ai\python.exe"),
    (Join-Path $env:USERPROFILE "miniconda3\envs\microgen_ai\python.exe"),
    (Join-Path $env:USERPROFILE "anaconda3\envs\microgen_ai\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Microvid\envs\microgen_ai\python.exe"),
    (Join-Path $env:LOCALAPPDATA "Microvid\envs\microgen_ai\Scripts\python.exe")
)
foreach ($c in $Candidates) {
    if (Test-Path $c) { $BootstrapPy = $c; break }
}
if (-not $BootstrapPy) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { $BootstrapPy = $cmd.Source }
}
if (-not $BootstrapPy) {
    $cmd = Get-Command py -ErrorAction SilentlyContinue
    if ($cmd) { $BootstrapPy = $cmd.Source }
}
if (-not $BootstrapPy) {
    throw "No Python interpreter found on this Windows PC. Install Miniforge3 or Python 3.11+ first."
}

Push-Location $RepoRoot
try {
    $bootArgs = @("-m", "selenium_pipeline.windows_bootstrap", "--repo", $RepoRoot)
    if ($InstallSystemTools) { $bootArgs += "--install-system-tools" }
    if ($EnsureOnly) {
        $bootArgs += "--ensure"
    } elseif ($Doctor) {
        $bootArgs += @("--run", "selenium_pipeline.runtime_doctor", "--", "--hybrid")
    } else {
        $bootArgs += @("--run", $Module, "--") + $Arguments
    }
    & $BootstrapPy @bootArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
