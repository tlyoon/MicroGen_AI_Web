$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($PSCommandPath) { throw 'Use the protected portable owner composition' }
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false, $true)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false, $true)
$r = [Console]::In.ReadToEnd() | ConvertFrom-Json
$name = 'MicroGen_HP_Portable_EngineeringSupervisor_v1'
$path = '\' + $name
# A fresh COM connection uses the current local token, no remote host/password.
$s = New-Object -ComObject 'Schedule.Service'
$s.Connect()
function Write-Record($value) { [Console]::WriteLine((ConvertTo-Json -InputObject $value -Depth 20 -Compress)) }
if ($r.operation -ceq 'preview') {
    # Definition-only probe does not need task-folder access.
    $d = $s.NewTask(0)
    $d.XmlText = [string]$r.xml
    Write-Record @{xml=[string]$d.XmlText}
    exit
}
$folder = $s.GetFolder('\')
function Read-Target {
    # Enumerate hidden tasks too. Access/collection errors are never absence.
    $matches = @($folder.GetTasks(1) | Where-Object { $_.Path -ieq $path })
    if ($matches.Count -gt 1) { throw 'HP_SCHEDULER_AMBIGUOUS_TARGET' }
    if ($matches.Count -eq 1) {
        if ($matches[0].Path -cne $path) { throw 'HP_SCHEDULER_PATH_CASE_DRIFT' }
        return $matches[0]
    }
    return $null
}
function Inventory {
    $acl = [string]$folder.GetSecurityDescriptor(7)
    if (-not $acl) { throw 'HP_SCHEDULER_FOLDER_ACL_UNAVAILABLE' }
    $t = Read-Target
    if ($null -eq $t) { return @{path=$path; absent=$true; folder_sddl=$acl} }
    $instances = @(foreach ($i in $t.GetInstances(0)) {
        @{id=[string]$i.InstanceGuid; engine=[int]$i.EnginePID; action=[string]$i.CurrentAction}
    })
    return @{path=$path; absent=$false; folder_sddl=$acl; xml=[string]$t.Xml;
        sddl=[string]$t.GetSecurityDescriptor(7); enabled=[bool]$t.Enabled; state=[int]$t.State;
        instances=$instances; last_result=[int]$t.LastTaskResult}
}
switch -CaseSensitive ($r.operation) {
    'inventory' { Write-Record (Inventory); exit }
}
# These fixed effects are callable only by the future protected composition.
# The Python adapter requires its held native enrollment/approval/ACL guard.
# Repeat the native identity and exact operands at the COM boundary as well.
if ($r.operation -cnotin @('register_disabled','enable','start','stop')) { throw 'HP_SCHEDULER_OPERATION_INVALID' }
$p = $r.plan
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $identity.User.Value
$nativeProfile = [Environment]::GetFolderPath('UserProfile')
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
if ([Environment]::MachineName -ine 'HP' -or $p.owner.machine -ine 'HP' -or $sid -cne $p.owner.sid -or
    $nativeProfile -cne $p.owner.profile -or $session -le 0 -or $session -ne $p.owner.session_id -or
    ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'HP_SCHEDULER_NATIVE_OWNER_MISMATCH'
}
if ($p.task_name -cne $name -or $p.task_path -cne $path -or $p.nonce -cnotmatch '^[a-f0-9]{64}$' -or
    [DateTime]::UtcNow.ToFileTimeUtc() -ge $p.deadline_100ns) { throw 'HP_SCHEDULER_PLAN_INVALID' }
$portableHome = $nativeProfile + '\MAW_Portable_Engineering_v1'
$python = $portableHome + '\python\Python312\python.exe'
$recurring = $null -ne $p.source.windowless_sha256
if ($recurring) { $python = $portableHome + '\python\Python312\pythonw.exe' }
$arguments = '-I -B -S "' + $portableHome + '\owner-guard\Enter-PortableEngineeringSupervisor.py" --ticket ' + $p.nonce
if ($p.action.execute -cne $python -or $p.action.arguments -cne $arguments -or
    $p.action.working_directory -cne ($portableHome + '\source')) { throw 'HP_SCHEDULER_FIXED_ACTION_REQUIRED' }
$before = Inventory
if ($before.absent -ne $r.before.absent -or $before.path -cne $r.before.path -or
        $before.folder_sddl -cne $r.before.folder_sddl) { throw 'HP_SCHEDULER_ORIGINAL_INVENTORY_CHANGED' }
if (-not $before.absent) {
    if ($before.xml -cne $r.before.xml -or
        $before.sddl -cne $r.before.sddl -or $before.state -ne $r.before.state -or
        $before.enabled -ne $r.before.enabled -or $before.last_result -ne $r.before.last_result -or
        @($before.instances).Count -ne @($r.before.instances).Count) { throw 'HP_SCHEDULER_ORIGINAL_INVENTORY_CHANGED' }
    for ($index = 0; $index -lt @($before.instances).Count; $index++) {
        $a = $before.instances[$index]
        $b = $r.before.instances[$index]
        if ($a.id -cne $b.id -or $a.engine -ne $b.engine -or $a.action -cne $b.action) {
            throw 'HP_SCHEDULER_ORIGINAL_INSTANCE_CHANGED'
        }
    }
}
$t = Read-Target
switch -CaseSensitive ($r.operation) {
    'register_disabled' {
        if ($null -ne $t -or -not $before.absent) { throw 'HP_SCHEDULER_CREATE_ONLY_REQUIRES_ABSENCE' }
        $d = $s.NewTask(0)
        $d.XmlText = [string]$p.disabled_xml
        if ($recurring) {
            if ($d.Triggers.Count -ne 1 -or $d.Triggers.Item(1).Type -ne 1 -or
                $d.Triggers.Item(1).Repetition.Interval -notin @('PT15M','PT15M0S') -or
                $d.Triggers.Item(1).Repetition.Duration -or $d.Triggers.Item(1).Repetition.StopAtDurationEnd -or
                -not $d.Triggers.Item(1).Enabled -or -not $d.Settings.Hidden -or
                $d.Settings.ExecutionTimeLimit -notin @('PT14M','PT14M0S')) { throw 'HP_SCHEDULER_RECURRENCE_DRIFT' }
            $expectedBoundary = [DateTime]::FromFileTimeUtc([long]$p.created_100ns).AddSeconds(900)
            if (([DateTime]::Parse($d.Triggers.Item(1).StartBoundary).ToUniversalTime() - $expectedBoundary).Duration().TotalSeconds -ge 1) {
                throw 'HP_SCHEDULER_RECURRENCE_BOUNDARY_DRIFT'
            }
        } elseif ($d.Triggers.Count -ne 0 -or $d.Settings.ExecutionTimeLimit -notin @('PT120S','PT2M','PT2M0S')) {
            throw 'HP_SCHEDULER_ONESHOT_DRIFT'
        }
        if ($d.Principal.UserId -cne $sid -or $d.Principal.LogonType -ne 3 -or $d.Principal.RunLevel -ne 0 -or
            $d.Settings.Enabled -or $d.Actions.Count -ne 1 -or
            $d.Settings.MultipleInstances -ne 2 -or $d.Settings.RestartCount -ne 0 -or
            $d.Actions.Item(1).Type -ne 0 -or $d.Actions.Item(1).Path -cne $python -or
            $d.Actions.Item(1).Arguments -cne $arguments -or $d.Actions.Item(1).WorkingDirectory -cne ($portableHome + '\source')) {
            throw 'HP_SCHEDULER_DISABLED_DEFINITION_DRIFT'
        }
        # TASK_CREATE (2), never update/upsert. No password and no ACL change.
        $null = $folder.RegisterTaskDefinition($name, $d, 2, $sid, $null, 3, $null)
    }
    'enable' {
        if ($null -eq $t -or $before.enabled -or $before.state -ne 1 -or $before.instances.Count -ne 0) {
            throw 'HP_SCHEDULER_ENABLE_REQUIRES_DISABLED'
        }
        $t.Enabled = $true
    }
    'start' {
        if ($null -eq $t -or -not $before.enabled -or $before.state -ne 3 -or $before.instances.Count -ne 0) {
            throw 'HP_SCHEDULER_START_REQUIRES_READY'
        }
        $null = $t.Run($null)
    }
    'stop' {
        if ($null -eq $t -or $before.state -ne 4 -or $before.instances.Count -ne 1) { throw 'HP_SCHEDULER_STOP_REQUIRES_INSTANCE' }
        $instances = @($t.GetInstances(0))
        if ($instances.Count -ne 1 -or [string]$instances[0].InstanceGuid -cne $before.instances[0].id -or
            [int]$instances[0].EnginePID -ne $before.instances[0].engine) { throw 'HP_SCHEDULER_STOP_INSTANCE_CHANGED' }
        # Never terminate by PID. The held owner observer independently checks
        # the retained action handle before and after this exact instance Stop.
        $instances[0].Stop()
    }
}
Write-Record @{response='returned'}
