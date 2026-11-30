[CmdletBinding()]
param(
    [ValidateSet('Plan','Activate')][string]$Mode = 'Plan',
    [Parameter(Mandatory)][string]$LegacyManifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$LegacySha,
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Sha,
    [Parameter(Mandatory)][string]$ProofManifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ProofSha,
    [ValidateRange(0,2147483647)][int]$PullRequest = 0
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$oldRepo = Join-Path (Split-Path -Parent $repo) 'supervisor-dev'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$name = 'MicroGen_AI_Web_Yoga6_DEV_Supervisor_v1'
$remote = 'tlyoon/MicroGen_AI_Web'
if ($env:COMPUTERNAME -ine 'YOGA6' -or (Split-Path -Leaf $repo) -cne 'queue-replenishment-dev-v4') {
    throw 'Exact isolated Yoga6 V4 checkout required'
}

function Read-Pin([string]$Path, [string]$Hash) {
    if ($Path.Contains('"') -or (Resolve-Path -LiteralPath $Path).Path -cne $Path -or
        (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -ine $Hash) {
        throw 'Approval manifest path or SHA changed'
    }
    (Get-Content -Raw -LiteralPath $Path -Encoding UTF8 | ConvertFrom-Json).body
}

function Resolve-Sid([string]$Account) {
    if ($Account -match '^S-1-') { return $Account }
    ([Security.Principal.NTAccount]::new($Account)).Translate(
        [Security.Principal.SecurityIdentifier]).Value
}

function Read-GitHub([string]$Endpoint) {
    $output = & gh api $Endpoint
    if ($LASTEXITCODE -ne 0) { throw 'Authenticated GitHub read failed' }
    $output | ConvertFrom-Json
}

$old = Read-Pin $LegacyManifest $LegacySha
$new = Read-Pin $Manifest $Sha
$proof = Read-Pin $ProofManifest $ProofSha
if ($old.owner_sid -cne $sid -or $new.owner_sid -cne $sid -or $proof.owner_sid -cne $sid -or
    $new.proof -ne $false -or $proof.proof -ne $true -or $new.head -cne $proof.head -or
    $new.root -cne $repo -or $old.root -cne $oldRepo -or
    (Split-Path -Leaf $new.python) -ine 'python.exe') {
    throw 'Original native owner or exact V2 proof scope changed'
}

$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$launcher = Join-Path $oldRepo 'scripts\Invoke-Yoga6DevSupervisor.ps1'
$oldArgs = '-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $launcher +
    '" -Manifest "' + $LegacyManifest + '" -Sha256 ' + $LegacySha
$newArgs = '-B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v2 run "' +
    $Manifest + '" ' + $Sha

function Assert-Task($Task, [string]$Exe, [string]$Arguments, [string]$Directory) {
    $definition = $Task.Definition
    $principal = $definition.Principal
    $settings = $definition.Settings
    if ((Resolve-Sid $principal.UserId) -ine $sid -or $principal.LogonType -ne 3 -or
        $principal.RunLevel -ne 0 -or $definition.Actions.Count -ne 1 -or
        $definition.Triggers.Count -ne 2 -or $settings.MultipleInstances -ne 2 -or
        $settings.ExecutionTimeLimit -ne 'PT30M' -or $settings.WakeToRun -or
        -not $settings.StartWhenAvailable -or $settings.DisallowStartIfOnBatteries -or
        $settings.StopIfGoingOnBatteries -or $settings.RunOnlyIfNetworkAvailable) {
        throw 'Existing Scheduler owner or safety settings changed'
    }
    $action = $definition.Actions.Item(1)
    $logon = $definition.Triggers.Item(1)
    $timer = $definition.Triggers.Item(2)
    if ($action.Type -ne 0 -or $action.Path -ine $Exe -or $action.Arguments -cne $Arguments -or
        $action.WorkingDirectory -ine $Directory -or
        $logon.Type -ne 9 -or -not $logon.Enabled -or (Resolve-Sid $logon.UserId) -ine $sid -or
        $timer.Type -ne 1 -or -not $timer.Enabled -or $timer.Repetition.Interval -ne 'PT30M' -or
        $timer.Repetition.Duration -or $timer.Repetition.StopAtDurationEnd) {
        throw 'Existing Scheduler action or triggers changed'
    }
}

Push-Location -LiteralPath $repo
try {
    $migrate = @('-B','-E','-s','-m','selenium_pipeline.development_yoga6_dev_upgrade_v2',
        $Manifest,$Sha,$ProofManifest,$ProofSha,$LegacyManifest,$LegacySha)
    & $new.python @migrate
    if ($LASTEXITCODE -ne 0) { throw 'V2 migration preflight failed' }
    if ($Mode -eq 'Plan') { return }
    if ($PullRequest -le 0) { throw 'Approved exact-head GitHub PR is required' }
    $null = Read-GitHub 'user'
    $pr = Read-GitHub "repos/$remote/pulls/$PullRequest"
    $review = & gh pr view $PullRequest --repo $remote --json headRefOid,reviewDecision
    if ($LASTEXITCODE -ne 0) { throw 'GitHub PR review is unavailable' }
    $review = $review | ConvertFrom-Json
    if ($pr.base.ref -cne 'main' -or $pr.base.repo.full_name -cne $remote -or
        $pr.head.repo.full_name -cne $remote -or $pr.state -cne 'open' -or $pr.draft -or
        $pr.head.sha -cne $new.head -or $review.headRefOid -cne $new.head -or
        $review.reviewDecision -cne 'APPROVED') {
        throw 'GitHub review is absent or differs from the exact manifest head'
    }
    $runs = (Read-GitHub "repos/$remote/actions/workflows/microgen-reliability-tests.yml/runs?event=pull_request&head_sha=$($new.head)&per_page=10").workflow_runs
    $run = $runs | Select-Object -First 1
    if ($null -eq $run -or $run.event -cne 'pull_request' -or $run.head_sha -cne $new.head -or
        $run.status -cne 'completed' -or $run.conclusion -cne 'success' -or
        @($run.pull_requests | Where-Object { $_.number -eq $PullRequest -and $_.base.ref -ceq 'main' }).Count -ne 1) {
        throw 'Latest exact-head Windows reliability workflow is pending or failed'
    }
    $jobs = (Read-GitHub "repos/$remote/actions/runs/$($run.id)/attempts/$($run.run_attempt)/jobs").jobs
    foreach ($jobName in @('offline-regressions','Full offline suite (Windows, Python 3.12)')) {
        $matchesInRun = @($jobs | Where-Object { $_.name -ceq $jobName })
        if ($matchesInRun.Count -ne 1 -or $matchesInRun[0].head_sha -cne $new.head -or
            $matchesInRun[0].conclusion -cne 'success') {
            throw "Missing exact-head Windows CI job $jobName"
        }
    }
    $testRoom = Join-Path $new.state ('upgrade-tests-' + [Guid]::NewGuid().ToString('N').Substring(0,8))
    & $new.python -B -E -s -m pytest -q -o addopts= --disable-plugin-autoload -p no:cacheprovider `
        --basetemp $testRoom tests/test_development_yoga6_dev_supervisor_v1.py tests/test_development_yoga6_dev_supervisor_v2.py
    if ($LASTEXITCODE -ne 0) { throw 'Native Windows regression failed' }

    # Update the exact existing task. Retain its definition, SID, ACL and
    # triggers, including its original starting boundary.
    $service = New-Object -ComObject 'Schedule.Service'
    $service.Connect()
    $folder = $service.GetFolder('\')
    $task = $folder.GetTask($name)
    Assert-Task $task $ps $oldArgs $oldRepo
    if (-not $task.Enabled -or $task.GetInstances(0).Count -ne 0) {
        throw 'Original task must be enabled and idle for guarded cutover'
    }
    $security = $task.GetSecurityDescriptor(7)
    $original = $task.Xml
    $task.Enabled = $false
    try {
        if ($task.GetInstances(0).Count -ne 0) { throw 'Original invocation started during cutover' }
        & $new.python @migrate --apply
        if ($LASTEXITCODE -ne 0) { throw 'Original journal migration failed' }
        $definition = $task.Definition
        $definition.Settings.Enabled = $false
        $action = $definition.Actions.Item(1)
        $action.Path = $new.python
        $action.Arguments = $newArgs
        $action.WorkingDirectory = $repo
        # TASK_UPDATE | TASK_DONT_ADD_PRINCIPAL_ACE
        $updated = $folder.RegisterTaskDefinition($name, $definition, 20, $sid, $null, 3, $security)
        Assert-Task $updated $new.python $newArgs $repo
        if ($updated.GetSecurityDescriptor(7) -cne $security -or $updated.Enabled) {
            throw 'Native task ACL or disabled state differs'
        }
    } catch {
        $restored = $folder.RegisterTask($name, $original, 20, $sid, $null, 3, $security)
        Assert-Task $restored $ps $oldArgs $oldRepo
        throw
    }
    $updated.Enabled = $true
    @{ task = $name; head = $new.head; workflow = $run.id; ownerSid = $sid; enabled = $updated.Enabled } |
        ConvertTo-Json -Compress
} finally {
    Pop-Location
}
