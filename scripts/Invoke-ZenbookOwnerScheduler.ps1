$ErrorActionPreference = 'Stop'
# EncodedCommand serializes progress to stderr, including first-use module loading.
$ProgressPreference = 'SilentlyContinue'
if ($PSCommandPath) { throw 'Use the enrolled Zenbook owner guard' }
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false, $true)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false, $true)
function Deny-Owner($reason) {
    [Console]::Error.WriteLine($reason)
    exit 1
}

$r = [Console]::In.ReadToEnd() | ConvertFrom-Json
$name = 'MicroGen_Zenbook_EngineeringSupervisor_v1'
$machine = [Environment]::MachineName
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$sid = $identity.User.Value
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
if ($machine -ine 'ZENBOOK') { Deny-Owner 'ZENBOOK_NATIVE_MACHINE_MISMATCH' }
if ($sid -cne 'S-1-5-21-4249466901-2053206008-1142694599-1001' -or $sid -cne $r.sid) {
    Deny-Owner 'ZENBOOK_ENROLLED_SID_MISMATCH'
}
if ($session -le 0) { Deny-Owner 'ZENBOOK_INTERACTIVE_SESSION_REQUIRED' }
if (([Security.Principal.WindowsPrincipal]::new($identity)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Deny-Owner 'ZENBOOK_NON_ELEVATED_OWNER_REQUIRED'
}

function Write-Record($value) {
    [Console]::WriteLine((ConvertTo-Json -InputObject $value -Depth 14 -Compress))
}

if ($r.operation -eq 'identity') {
    $profilePath = [Environment]::GetFolderPath('UserProfile')
    try {
        $registeredProfile = (Get-ItemProperty -LiteralPath (
            'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\' + $sid)).ProfileImagePath
    } catch {
        Deny-Owner 'ZENBOOK_OWNER_PROFILE_REGISTRATION_UNAVAILABLE'
    }
    if (-not $profilePath -or $registeredProfile -ine $profilePath) {
        Deny-Owner 'ZENBOOK_OWNER_PROFILE_REGISTRATION_CHANGED'
    }

    $trusted = @($sid, 'S-1-5-18', 'S-1-5-32-544')
    foreach ($path in $r.paths) {
        try {
            $acl = Get-Acl -LiteralPath $path
            $pathOwner = $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value
            $rules = $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])
        } catch {
            Deny-Owner 'ZENBOOK_LOCAL_PATH_ACL_UNAVAILABLE'
        }
        if ($pathOwner -cne $sid) { Deny-Owner 'ZENBOOK_LOCAL_PATH_OWNER_MISMATCH' }
        foreach ($ace in $rules) {
            if ($ace.AccessControlType -eq 'Allow' -and ([int]$ace.FileSystemRights -band 0xD0156) -and
                $ace.IdentityReference.Value -notin $trusted -and
                -not ($ace.IdentityReference.Value -eq 'S-1-3-0' -and
                      ($ace.PropagationFlags -band [Security.AccessControl.PropagationFlags]::InheritOnly))) {
                Deny-Owner 'ZENBOOK_LOCAL_PATH_SHARED_WRITE'
            }
        }
    }
    try {
        $boot = (Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToFileTimeUtc()
    } catch {
        Deny-Owner 'ZENBOOK_NATIVE_BOOT_READ_UNAVAILABLE'
    }
    Write-Record @{sid=$sid; session=$session; machine=$machine; boot=$boot; profile=$profilePath}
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
