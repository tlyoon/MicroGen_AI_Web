[CmdletBinding()]
param([ValidateSet('Check','Run')][string]$Mode = 'Check')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# Source-grounded local recovery ONLY. Never calls Codex, Gemini, browser or GitHub writes.
$repo = 'C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\queue-replenishment-dev-v4'
$root = 'C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\QueueReplenishmentV4_20261130'
$journal = Join-Path $root 'offline-recovery'
$expectedSid = 'S-1-5-21-3136185603-1853341429-1595714501-1001'
$version = 'YOGA6_OFFLINE_DEV_RECOVERY_V1'
if ($env:COMPUTERNAME -cne 'YOGA6' -or
    [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne $expectedSid) {
    throw 'Physical host or interactive Windows owner changed; recovery held'
}
$lock = New-Object System.Threading.Mutex($false, 'Local\MicroGenAIWebYoga6OfflineDevRecoveryV1')
$owned = $false

function Fail([string]$Reason) {
    throw ('DEV_RECOVERY_HELD_' + $Reason)
}
function Invoke-Python([string[]]$PythonArgs) {
    $result = & 'C:\Users\User\miniforge3\python.exe' @PythonArgs 2>&1
    if ($LASTEXITCODE -ne 0) { throw ('PYTHON_EXIT_' + $LASTEXITCODE + ': ' + ($result | Out-String)) }
    return $result
}
function Write-AtomicJson([string]$Path, [object]$Object) {
    $tmp = $Path + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    $json = $Object | ConvertTo-Json -Depth 18
    [IO.File]::WriteAllText($tmp, $json + [Environment]::NewLine, [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}
try {
    try { $owned = $lock.WaitOne(0) }
    catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not $owned) { Fail 'OTHER_OWNER_ACTIVE' }

    if (-not (Test-Path -LiteralPath $repo -PathType Container)) { Fail 'REPO_MISSING' }
    $branch = (& git -C $repo branch --show-current | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $branch -cne 'work/yoga6-queue-replenishment-v4') {
        Fail 'BRANCH_CHANGED'
    }
    $head = (& git -C $repo rev-parse HEAD | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $head -notmatch '^[a-f0-9]{40}$') { Fail 'HEAD_UNKNOWN' }
    $changes = @(& git -C $repo status --porcelain=v1 --untracked-files=all |
                 Where-Object { $_ })
    if ($LASTEXITCODE -ne 0) { Fail 'GIT_STATUS_FAILED' }

    $status = [ordered]@{
        contract=$version; time=(Get-Date -Format o); host='YOGA6';
        branch=$branch; head=$head; mode=$Mode;
        provider='NO_CODEX_NO_GEMINI_NO_BROWSER';
        student_publication_authorized=$false;
        academic_acceptance='UNKNOWN'; changes=$changes.Count;
        state='INITIALIZED'; dispatches=@(); next_task=$null
    }
    if ($changes.Count -ne 0) {
        $status.state='REVIEW_HOLD_UNCOMMITTED_SOURCE'
        if ($Mode -eq 'Check') { $status | ConvertTo-Json -Depth 10; exit 0 }
        New-Item -ItemType Directory -Force -Path $journal | Out-Null
        Write-AtomicJson (Join-Path $journal 'latest.json') $status
        $status | ConvertTo-Json -Depth 10
        exit 0
    }
    if ($Mode -eq 'Check') {
        $status.state='ELIGIBLE_FOR_PROVIDER_FREE_PROOF'
        $status | ConvertTo-Json -Depth 10
        exit 0
    }

    New-Item -ItemType Directory -Force -Path $journal | Out-Null
    Push-Location -LiteralPath $repo
    try {
        $verify = 'from selenium_pipeline.recovery_registry import load_registry, lookup_mechanism; ' +
            'assert lookup_mechanism("yoga6_dev_code_supervisor","YOGA6_DEV_CATALOG_EXHAUSTED_AT_CURRENT_HEAD")==' +
            '"SCOUT_CURRENT_SOURCE_PROVE_RED_AND_ADVANCE_ONE_LEASED_QUEUE"; print(len(load_registry()["entries"]))'
        $checked = Invoke-Python -PythonArgs @('-B','-E','-s','-c',$verify)
        $status.registry_entries=[int]($checked | Select-Object -Last 1)
        $stateDir = Join-Path (Split-Path $repo -Parent) ('y6v2-offline-auto-' + $head.Substring(0,12))
        $pinPath = Join-Path $stateDir 'offline-pin.json'
        if (-not (Test-Path -LiteralPath $pinPath)) {
            $prepared = Invoke-Python -PythonArgs @('-B','-E','-s','-m',
                'selenium_pipeline.development_yoga6_dev_supervisor_v2',
                'prepare', $stateDir, $head, '--proof')
            $pin = $prepared | Out-String | ConvertFrom-Json
            New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
            Write-AtomicJson $pinPath $pin
        }
        $pin = Get-Content -Raw -LiteralPath $pinPath | ConvertFrom-Json
        if ($pin.manifest -notlike ($stateDir + '\manifest-*') -or
            $pin.sha256 -notmatch '^[a-f0-9]{64}$' -or
            -not (Test-Path -LiteralPath $pin.manifest)) { Fail 'MANIFEST_PIN_INVALID' }
        $manifestHash = (Get-FileHash -LiteralPath $pin.manifest -Algorithm SHA256).Hash
        if ($manifestHash -ine $pin.sha256) { Fail 'MANIFEST_HASH_CHANGED' }
        $spec = (Get-Content -Raw -LiteralPath $pin.manifest | ConvertFrom-Json).body
        if ($spec.head -cne $head -or $spec.source_head -cne $head -or
            $spec.branch -cne $branch -or $spec.codex -ne $null -or
            -not $spec.proof -or $spec.owner_sid -cne $expectedSid) {
            Fail 'NOT_OFFLINE_EXACT_SOURCE_PROOF'
        }

        $resultText = Invoke-Python -PythonArgs @('-B','-E','-s','-m',
            'selenium_pipeline.development_yoga6_dev_supervisor_v2',
            'run', $pin.manifest, $pin.sha256)
        $result = $resultText | Out-String | ConvertFrom-Json
        if ($result.student_publication_authorized -ne $false -or
            $result.academic_acceptance -cne 'UNKNOWN' -or
            $result.source_head -cne $head) { Fail 'UNVERIFIED_ACADEMIC_OR_SOURCE_STATE' }
        $status.state=$result.stop
        $status.next_task=$result.next_task
        $status.dispatches=@($result.dispatches)
        $status.manifest_sha256=$pin.sha256
        $status.offline_journal=$stateDir
    }
    finally { Pop-Location }
    Write-AtomicJson (Join-Path $journal 'latest.json') $status
    $status | ConvertTo-Json -Depth 12
}
catch {
    $errorStatus = [ordered]@{
        contract=$version; time=(Get-Date -Format o);
        host='YOGA6'; provider='NO_CODEX_NO_GEMINI_NO_BROWSER';
        student_publication_authorized=$false; academic_acceptance='UNKNOWN';
        state='RECOVERY_HELD'; error=$_.Exception.Message
    }
    if ($Mode -eq 'Run') {
        New-Item -ItemType Directory -Force -Path $journal | Out-Null
        Write-AtomicJson (Join-Path $journal 'latest.json') $errorStatus
    }
    $errorStatus | ConvertTo-Json -Depth 8
    exit 2
}
finally {
    if ($owned) { $lock.ReleaseMutex() }
    $lock.Dispose()
}
