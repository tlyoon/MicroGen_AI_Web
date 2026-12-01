[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Sha256,
    [ValidateSet('Run','CheckProof')][string]$Mode = 'Run',
    [switch]$Proof
)

$ErrorActionPreference = 'Stop'
if ($env:COMPUTERNAME -ine 'YOGA6') { throw 'YOGA6 is required' }
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$state = Join-Path (Split-Path -Parent $repo) 'y6dev'
if ((Split-Path -Leaf $repo) -cne 'supervisor-dev' -or
    (Split-Path -Parent $Manifest) -ine (Join-Path $state 'manifests') -or
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Manifest).Hash -ine $Sha256) {
    throw 'Exact isolated DEV approval manifest required'
}
$spec = (Get-Content -Raw -Encoding UTF8 -LiteralPath $Manifest | ConvertFrom-Json).body
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($spec.root -ine $repo -or $spec.machine -cne 'YOGA6' -or
    $spec.branch -cne 'work/yoga6-persistent-supervisor-v1' -or
    $spec.owner_sid -cne $sid -or
    (Split-Path -Leaf $spec.python) -ine 'python.exe') { throw 'DEV manifest scope changed' }
foreach ($source in $spec.runtime.PSObject.Properties) {
    if ($source.Name -cnotmatch '^(selenium_pipeline|scripts|tests)/[A-Za-z0-9_.-]+$' -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $repo $source.Name)).Hash -ine $source.Value) {
        throw "Approved runtime source changed ($($source.Name))"
    }
}
$module = 'selenium_pipeline.development_yoga6_dev_supervisor_v1'
$modeArgs = @('run')
if ($Mode -eq 'CheckProof') { $modeArgs = @('check-proof') }
$runArgs = @('-B','-E','-s','-m',$module) + $modeArgs + @($Manifest,$Sha256)
if ($Proof) { $runArgs += '--proof' }
Push-Location -LiteralPath $repo
try {
    if ($Mode -eq 'CheckProof') {
        & $spec.python @runArgs
        exit $LASTEXITCODE
    }
    $log = Join-Path $state 'native-latest.log'
    if ($Proof) { $log = Join-Path $state 'proof-latest.log' }
    $pendingLog = $log + '.' + $PID + '.tmp'
    try {
        # Keep the latest invocation log. Claim, worker and test evidence is
        # stored separately in the immutable per-attempt directories.
        $ErrorActionPreference = 'Continue'
        try {
            & $spec.python @runArgs *> $pendingLog
            $code = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = 'Stop'
        }
        Move-Item -LiteralPath $pendingLog -Destination $log -Force
        Get-Content -LiteralPath $log
        exit $code
    } finally {
        if (Test-Path -LiteralPath $pendingLog) { Remove-Item -LiteralPath $pendingLog }
    }
} finally {
    Pop-Location
}
