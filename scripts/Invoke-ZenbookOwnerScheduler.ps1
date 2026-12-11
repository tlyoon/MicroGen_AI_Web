$ErrorActionPreference = 'Stop'
if ($PSCommandPath) { throw 'Use the enrolled Zenbook owner guard' }
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false, $true)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false, $true)
$r = [Console]::In.ReadToEnd() | ConvertFrom-Json
$name = 'MicroGen_Zenbook_EngineeringSupervisor_v1'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $identity.User.Value
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
if ($env:COMPUTERNAME -ine 'ZENBOOK' -or $sid -cne 'S-1-5-21-4249466901-2053206008-1142694599-1001' -or
    $sid -cne $r.sid -or $session -le 0 -or
    ([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'ZENBOOK_ORDINARY_OWNER_REQUIRED'
}

function Write-Record($value) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $value -Depth 14 -Compress))
}

if ($r.operation -eq 'identity') {
    $registeredProfile = (Get-ItemProperty -LiteralPath (
        'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\' + $sid)).ProfileImagePath
    if ($registeredProfile -ine [Environment]::GetFolderPath('UserProfile')) {
        throw 'ZENBOOK_OWNER_PROFILE_REGISTRATION_CHANGED'
    }
    $trusted = @($sid, 'S-1-5-18', 'S-1-5-32-544')
    foreach ($path in $r.paths) {
        $acl = Get-Acl -LiteralPath $path
        if ($acl.GetOwner([Security.Principal.SecurityIdentifier]).Value -cne $sid) {
            throw 'ZENBOOK_LOCAL_PATH_OWNER_MISMATCH'
        }
        foreach ($ace in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
            if ($ace.AccessControlType -eq 'Allow' -and ([int]$ace.FileSystemRights -band 0xD0156) -and
                $ace.IdentityReference.Value -notin $trusted -and
                -not ($ace.IdentityReference.Value -eq 'S-1-3-0' -and
                      ($ace.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly))) {
                throw 'ZENBOOK_LOCAL_PATH_SHARED_WRITE'
            }
        }
    }
    $boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToFileTimeUtc()
    Write-Record @{sid=$sid; session=$session; machine=$env:COMPUTERNAME; boot=$boot;
                   profile=[Environment]::GetFolderPath('UserProfile')}
    exit
}

$s = New-Object -ComObject 'Schedule.Service'
$s.Connect()
$folder = $s.GetFolder('\')

function Read-Target {
    try {
        return $folder.GetTask($name)
    } catch {
        # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND) from this exact GetTask only.
        for ($e = $_.Exception; $null -ne $e; $e = $e.InnerException) {
            if ($e -is [Runtime.InteropServices.COMException] -and $e.HResult -eq -2147024894) {
                return $null
            }
        }
        throw
    }
}

function New-Definition {
    $d = $s.NewTask(0)
    $d.RegistrationInfo.URI = '\' + $name
    $d.Principal.UserId = $sid
    $d.Principal.LogonType = 3
    $d.Principal.RunLevel = 0
    $d.Settings.Enabled = $false
    $d.Settings.Hidden = $false
    $d.Settings.AllowDemandStart = $true
    $d.Settings.MultipleInstances = 2
    $d.Settings.RestartCount = 0
    $d.Settings.ExecutionTimeLimit = 'PT120S'
    $a = $d.Actions.Create(0)
    $a.Path = $r.action.execute
    $a.Arguments = $r.action.arguments
    $a.WorkingDirectory = $r.action.working_directory
    return $d
}

if ($r.operation -eq 'preview') {
    Write-Record @{xml=(New-Definition).XmlText}
    exit
}
$t = Read-Target
if ($r.operation -eq 'inventory') {
    if ($null -eq $t) {
        Write-Record @{absent=$true; path=('\' + $name)}
        exit
    }
    $instances = @(foreach ($i in $t.GetInstances(0)) {
        @{id=[string]$i.InstanceGuid; engine=[int]$i.EnginePID}
    })
    $processes = @(if ($instances.Count -eq 1 -and $instances[0].engine -gt 0) {
        $engine = $instances[0].engine
        foreach ($p in (Get-CimInstance Win32_Process -Filter "Name='python.exe' AND (ProcessId=$engine OR ParentProcessId=$engine)")) {
            $owner = Invoke-CimMethod -InputObject $p -MethodName GetOwnerSid
            if ($owner.ReturnValue -ne 0) { throw 'ZENBOOK_PROCESS_OWNER_READ_FAILED' }
            @{pid=[int]$p.ProcessId; parent_pid=[int]$p.ParentProcessId; session_id=[int]$p.SessionId;
              creation_100ns=$p.CreationDate.ToUniversalTime().ToFileTimeUtc(); sid=$owner.Sid;
              image=$p.ExecutablePath; command=$p.CommandLine}
        }
    })
    Write-Record @{absent=$false; path=[string]$t.Path; xml=[string]$t.Xml; enabled=[bool]$t.Enabled;
                   state=[int]$t.State; instances=$instances; processes=$processes;
                   last_task_result=[int]$t.LastTaskResult}
    exit
}

if ($r.operation -eq 'register_disabled') {
    if ($null -ne $t) { throw 'ZENBOOK_CREATE_REQUIRES_ABSENCE' }
    $d = New-Definition
    if ($d.XmlText -cne $r.preview_xml) { throw 'ZENBOOK_SCHEDULER_PREVIEW_CHANGED' }
    # TASK_CREATE only. The definition is already disabled and has no triggers.
    $null = $folder.RegisterTaskDefinition($name, $d, 2, $sid, $null, 3, $null)
} else {
    if ($null -eq $t -or $t.Xml -cne $r.xml -or [int]$t.State -ne $r.state -or
        [bool]$t.Enabled -ne $r.enabled) { throw 'ZENBOOK_SCHEDULER_OPERANDS_CHANGED' }
    $running = @($t.GetInstances(0))
    switch -CaseSensitive ($r.operation) {
        'enable' {
            if ($running.Count -ne 0 -or $t.Enabled) { throw 'ZENBOOK_ENABLE_REQUIRES_DISABLED' }
            $t.Enabled = $true
        }
        'start' {
            if ($running.Count -ne 0 -or [int]$t.State -ne 3) { throw 'ZENBOOK_START_REQUIRES_READY' }
            if ($r.ticket -cnotmatch '^[a-f0-9]{64}$') { throw 'ZENBOOK_START_TICKET_INVALID' }
            $null = $t.Run([string]$r.ticket)
        }
        'stop' {
            $p = $r.process
            if ($running.Count -ne 1 -or [guid]$running[0].InstanceGuid -ne [guid]$p.instance -or
                [int]$running[0].EnginePID -ne $p.engine) { throw 'ZENBOOK_STOP_INSTANCE_CHANGED' }
            $proc = Get-Process -Id $p.pid
            if ($proc.StartTime.ToUniversalTime().ToFileTimeUtc() -ne $p.creation_100ns -or
                $proc.SessionId -ne $p.session_id -or $proc.Path -ine $p.image) {
                throw 'ZENBOOK_STOP_PROCESS_CHANGED'
            }
            $running[0].Stop()
        }
        default { throw 'ZENBOOK_UNSUPPORTED_OPERATION' }
    }
}
Write-Record @{response='returned'}
