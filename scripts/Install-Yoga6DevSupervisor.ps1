[CmdletBinding()]
param(
    [ValidateSet('DryRun','Install','Enable','Disable','Start','Status','Remove')]
    [string]$Mode = 'DryRun',
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Sha256
)

$ErrorActionPreference = 'Stop'
$name = 'MicroGen_AI_Web_Yoga6_DEV_Supervisor_v1'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$state = Join-Path (Split-Path -Parent $repo) 'y6dev'
if ($env:COMPUTERNAME -ine 'YOGA6' -or (Split-Path -Leaf $repo) -cne 'supervisor-dev' -or
    (Split-Path -Parent $Manifest) -ine (Join-Path $state 'manifests') -or
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Manifest).Hash -ine $Sha256) {
    throw 'Exact YOGA6 DEV manifest required'
}
$spec = (Get-Content -Raw -Encoding UTF8 -LiteralPath $Manifest | ConvertFrom-Json).body
if ($spec.root -ine $repo -or $spec.branch -cne 'work/yoga6-persistent-supervisor-v1' -or
    $spec.machine -cne 'YOGA6' -or $Manifest.Contains('"') -or $repo.Contains('"')) {
    throw 'DEV workspace scope changed'
}
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($spec.owner_sid -cne $sid) { throw 'Manifest belongs to a different Windows account' }
$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$launcher = Join-Path $PSScriptRoot 'Invoke-Yoga6DevSupervisor.ps1'
$arguments = '-NoProfile -NonInteractive -WindowStyle Hidden -File "' + $launcher +
    '" -Manifest "' + $Manifest + '" -Sha256 ' + $Sha256
$escape = [Security.SecurityElement]
$commandXml = $escape::Escape($ps)
$argsXml = $escape::Escape($arguments)
$repoXml = $escape::Escape($repo)
$start = (Get-Date).AddMinutes(2).ToString('yyyy-MM-ddTHH:mm:ss')
$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>YOGA6 isolated DEV code repair supervisor</Description><URI>\$name</URI></RegistrationInfo>
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>$sid</UserId></LogonTrigger>
    <TimeTrigger><Repetition><Interval>PT30M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition><StartBoundary>$start</StartBoundary><Enabled>true</Enabled></TimeTrigger>
  </Triggers>
  <Principals><Principal id="DevUser"><UserId>$sid</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <Enabled>false</Enabled>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
  </Settings>
  <Actions Context="DevUser"><Exec><Command>$commandXml</Command><Arguments>$argsXml</Arguments><WorkingDirectory>$repoXml</WorkingDirectory></Exec></Actions>
</Task>
"@

function Assert-Proof([switch]$WithCodex) {
    & $ps -NoProfile -NonInteractive -File $launcher -Manifest $Manifest -Sha256 $Sha256 -Mode CheckProof
    if ($LASTEXITCODE -ne 0) { throw 'Reviewed offline repair proof is required' }
    Push-Location -LiteralPath $repo
    $priorCodex = $env:YOGA6_DEV_TEST_CODEX
    try {
        if ($null -ne $spec.codex) { $env:YOGA6_DEV_TEST_CODEX = $spec.codex.path }
        $pytestBase = Join-Path $state "installer-pytest"
        & $spec.python -B -E -s -m pytest -q -o addopts= --disable-plugin-autoload -p no:cacheprovider --basetemp $pytestBase tests/test_development_yoga6_dev_supervisor_v1.py
        if ($LASTEXITCODE -ne 0) { throw 'Supervisor Windows regression tests failed' }
        if ($WithCodex -and $null -ne $spec.codex) {
            & $spec.python -B -E -s -m selenium_pipeline.development_yoga6_dev_supervisor_v1 probe-codex $Manifest $Sha256
            if ($LASTEXITCODE -ne 0) { throw 'Native ChatGPT login status probe failed for the approved Windows account' }
        }
    } finally {
        $env:YOGA6_DEV_TEST_CODEX = $priorCodex
        Pop-Location
    }
}

if ($Mode -eq 'DryRun') {
    $preview = Join-Path $state ('disabled-task-' + $Sha256.Substring(0,12) + '.xml')
    [IO.File]::WriteAllText($preview, $xml, [Text.Encoding]::Unicode)
    @{ task = $name; mode = $Mode; taskXml = $preview; userSid = $sid;
       sourceHead = $spec.head; manifest = $Manifest; sha256 = $Sha256; nativeWrites = 0 } |
        ConvertTo-Json -Compress
    exit 0
}

# No task enumeration, overwrite or access to any other task path.
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder = $service.GetFolder('\')
$task = $null
try { $task = $folder.GetTask($name) }
catch {
    $cause = $_.Exception
    while ($cause.InnerException) { $cause = $cause.InnerException }
    # Task Scheduler returns FILE_NOT_FOUND or PATH_NOT_FOUND for an absent task.
    if ($cause.HResult -notin @(-2147024894, -2147024893)) { throw }
}
if ($Mode -eq 'Install') {
    if ($null -ne $task) { throw 'Dedicated task already exists. Refusing replacement.' }
    Assert-Proof
    $task = $folder.RegisterTask($name, $xml, 2, $sid, $null, 3, $null)
}
if ($null -eq $task) { throw 'Dedicated DEV task does not exist' }

$definition = $task.Definition
$principal = $definition.Principal
$owner = $principal.UserId
if ($owner -notmatch '^S-1-') {
    $owner = ([Security.Principal.NTAccount]::new($owner)).Translate(
        [Security.Principal.SecurityIdentifier]).Value
}
$action = $definition.Actions.Item(1)
if ($owner -ine $sid -or $principal.LogonType -ne 3 -or $principal.RunLevel -ne 0 -or
    $definition.Actions.Count -ne 1 -or $action.Type -ne 0 -or
    $action.Path -ine $ps -or $action.Arguments -cne $arguments -or $action.WorkingDirectory -ine $repo -or
    $definition.Triggers.Count -ne 2 -or -not $definition.Settings.StartWhenAvailable -or
    $definition.Settings.WakeToRun -or $definition.Settings.MultipleInstances -ne 2 -or
    $definition.Settings.ExecutionTimeLimit -ne 'PT30M' -or
    $definition.Settings.DisallowStartIfOnBatteries -or $definition.Settings.StopIfGoingOnBatteries) {
    throw 'Dedicated native task identity or safety settings differ. No mutation performed.'
}
$logon = $definition.Triggers.Item(1)
$logonOwner = $logon.UserId
# Task Scheduler canonicalizes an SID in a LogonTrigger into DOMAIN\Account.
# Resolve it back to the current token SID before enforcing identity.
if ($logonOwner -notmatch '^S-1-') {
    $logonOwner = ([Security.Principal.NTAccount]::new($logonOwner)).Translate(
        [Security.Principal.SecurityIdentifier]).Value
}
$time = $definition.Triggers.Item(2)
if ($logon.Type -ne 9 -or -not $logon.Enabled -or $logonOwner -ine $sid -or
    $time.Type -ne 1 -or -not $time.Enabled -or $time.Repetition.Interval -ne 'PT30M' -or
    $time.Repetition.Duration -or $time.Repetition.StopAtDurationEnd) {
    throw 'Dedicated native task triggers differ. No mutation performed.'
}
switch ($Mode) {
    'Enable' { Assert-Proof -WithCodex; $task.Enabled = $true }
    'Disable' { $task.Enabled = $false }
    'Start' {
        Assert-Proof -WithCodex
        if (-not $task.Enabled -or $task.GetInstances(0).Count -ne 0) { throw 'Task must be enabled and idle' }
        $running = $task.Run($null)
        @{ task = $name; instance = $running.InstanceGuid; startRequested = $true } | ConvertTo-Json -Compress
    }
    'Remove' {
        if ($task.Enabled -or $task.GetInstances(0).Count -ne 0) { throw 'Disable the task and allow its current job to finish before removal' }
        $folder.DeleteTask($name, 0)
        @{ task = $name; removed = $true; checkpointPreserved = $true } | ConvertTo-Json -Compress
        exit 0
    }
}
@{ task = $name; mode = $Mode; enabled = $task.Enabled; nativeState = $task.State;
   lastRunTime = $task.LastRunTime; lastTaskResult = $task.LastTaskResult;
   nextRunTime = $task.NextRunTime; command = $action.Path; arguments = $action.Arguments;
   ownerSid = $owner; sourceHead = $spec.head } | ConvertTo-Json -Compress
