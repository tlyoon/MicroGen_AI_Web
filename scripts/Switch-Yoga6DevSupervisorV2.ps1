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

$old = Read-Pin $LegacyManifest $LegacySha
$new = Read-Pin $Manifest $Sha
$proof = Read-Pin $ProofManifest $ProofSha
if ($old.owner_sid -cne $sid -or $new.owner_sid -cne $sid -or $proof.owner_sid -cne $sid -or
    $new.proof -ne $false -or $proof.proof -ne $true -or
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
        $Manifest,$Sha,$ProofManifest,$ProofSha,$LegacyManifest,$LegacySha,'--require-scout')
    & $new.python @migrate
    if ($LASTEXITCODE -ne 0) { throw 'V2 migration preflight failed' }
    if ($Mode -eq 'Plan') { return }
    if ($PullRequest -le 0) { throw 'Approved exact-head GitHub PR is required' }
    $testRoom = Join-Path $new.state ('upgrade-tests-' + [Guid]::NewGuid().ToString('N').Substring(0,8))
    & $new.python -B -E -s -m pytest -q -o addopts= --disable-plugin-autoload -p no:cacheprovider `
        --basetemp $testRoom tests/test_development_yoga6_dev_supervisor_v1.py `
        tests/test_development_yoga6_dev_supervisor_v2.py tests/test_development_yoga6_dev_scout.py
    if ($LASTEXITCODE -ne 0) { throw 'Native Windows regression failed' }
    $gateOutput = & $new.python -B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v2 `
        verify-promotion $Manifest $Sha $PullRequest
    if ($LASTEXITCODE -ne 0) { throw 'Authenticated exact-head review or Windows CI is held' }
    $gate = $gateOutput | ConvertFrom-Json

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
    @{ task = $name; head = $new.head; workflow = $gate.workflow_run_id; ownerSid = $sid; enabled = $updated.Enabled } |
        ConvertTo-Json -Compress
} finally {
    Pop-Location
}
