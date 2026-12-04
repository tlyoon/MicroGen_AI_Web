[CmdletBinding()]
param([ValidateSet('Check','Run')][string]$Mode='Check', [switch]$OwnerConfirmedReset)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
# Dedicated, owner-authorized MicroGen_AI_Web V7 code-authoring continuation.
# NEVER retries provider security refusal; NEVER touches installed V1/old DEV tasks.
$repo='C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\longhorizon-outcome-dev-v7-20261201'
$root='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\LongHorizonV7_20261201'
$prompt=Join-Path $root 'CODEX_V7_CONTINUE_PROMPT.txt'
$initial=Join-Path $root 'codex_run_0729\launch_receipt.txt'
$initialLog=Join-Path $root 'codex_run_0729\codex_output.log'
$statePath=Join-Path $root 'automatic_continuation_v1.json'
$baseline='c935aafd38ee6494b35ad733aa4d0144b86178c3'
$branch='work/yoga6-outcome-longhorizon-v8'
$expectedOwner='S-1-5-21-3136185603-1853341429-1595714501-1001'
$maxTotal=64
$maxPerDay=10
$ownerCIReceiptPrefixSHA='7C7EF94ABDCDCC9FD31A234E7A2856F05DE7EB4095989A088C997A6ED45009BC'
$runner='C:\Users\User\AppData\Roaming\npm\codex.cmd'
$python='C:\Users\User\miniforge3\python.exe'
$integrationRoot='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1'
$integrator=Join-Path $integrationRoot 'verified_git_integration_v1.py'
$integrationTest=Join-Path $integrationRoot 'test_verified_git_integration_v1.py'
$integrationState=Join-Path $integrationRoot 'verified_integration_receipts_v1.json'
$integratorHash='788A6850431E3508A1F5BD6BBD5CE8056CD4D3E22F552D479FCCA670ECA4DD71'
$integrationTestHash='027DA1632565C840E98CA8A8A0B228744E639CA3737FD71A88211F285452E2A9'
$mutex=New-Object System.Threading.Mutex($false,'Local\MicroGen_AI_Web_Yoga6_Codex_LongHorizon_v7')
$owns=$false
function Stamp { Get-Date -Format o }
function Summary([string]$name,[string]$note) {
    [pscustomobject]@{time=(Stamp);state=$name;note=$note}
}
function Persist([object]$data) {
    $tmp=$statePath+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
    [IO.File]::WriteAllText($tmp,(ConvertTo-Json $data -Depth 10)+[Environment]::NewLine,[Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $statePath -Force
}
function Refuse([string]$reason,[string]$providerSafetyLog,[string]$settlementHandoff) {
    $s=Summary 'HELD' $reason
    if($Mode -eq 'Run') {
        $record=(Read-State)
        if($providerSafetyLog -and !$record.ContainsKey('safety_stop')) {
            $digest=$null
            try {$digest=(Get-FileHash -LiteralPath $providerSafetyLog -Algorithm SHA256 -ErrorAction Stop).Hash}
            catch { $digest=$null } # Preserve the stop even if the transcript became unreadable.
            $record.safety_stop=@{time=(Stamp);reason=$reason;launches=$record.launches;
                                  log=$providerSafetyLog;log_sha256=$digest}
        }
        if($settlementHandoff) {
            $s | Add-Member -NotePropertyName settlement_handoff -NotePropertyValue $settlementHandoff
            if($record.last.PSObject.Properties.Name -contains 'settlement_handoff' -and
               $record.last.settlement_handoff -ceq $settlementHandoff){
                $record.last | ConvertTo-Json -Compress
                exit 2
            }
        }
        $record.last=$s
        Persist $record
    }
    $s|ConvertTo-Json -Compress
    exit 2
}
function Read-State {
    if(!(Test-Path $statePath)){return @{launches=0;day='';per_day=0;last_fingerprint='';last=@{state='NEW'} }}
    $j=Get-Content -Raw -LiteralPath $statePath|ConvertFrom-Json
    if($j.launches -isnot [int] -and $j.launches -isnot [long]){throw 'Untrusted model-launch ledger'}
    if($j.launches -lt 0 -or $j.launches -gt $maxTotal){throw 'Model-launch quota ledger corrupted'}
    if($j.per_day -isnot [int] -and $j.per_day -isnot [long]){throw 'Untrusted daily model-launch ledger'}
    if($j.per_day -lt 0 -or $j.per_day -gt 10 -or $j.per_day -gt $j.launches){throw 'Daily launch ledger corrupted'}
    $current=@{launches=[int]$j.launches;day=[string]$j.day;per_day=[int]$j.per_day;last_fingerprint=[string]$j.last_fingerprint;last=$j.last}
    if($j.PSObject.Properties.Name -contains 'test'){ $current.test=$j.test }
    if($j.PSObject.Properties.Name -contains 'quota'){ $current.quota=$j.quota }
    if($j.PSObject.Properties.Name -contains 'quota_history'){ $current.quota_history=@($j.quota_history) }
    if($j.PSObject.Properties.Name -contains 'owner_reset_retry'){ $current.owner_reset_retry=$j.owner_reset_retry }
    if($j.PSObject.Properties.Name -contains 'safety_stop'){ $current.safety_stop=$j.safety_stop }
    if($j.PSObject.Properties.Name -contains 'owner_ci_launch'){ $current.owner_ci_launch=$j.owner_ci_launch }
    if($j.PSObject.Properties.Name -contains 'owner_ci_outcome'){ $current.owner_ci_outcome=$j.owner_ci_outcome }
    if($j.PSObject.Properties.Name -contains 'owner_ci_14'){ $current.owner_ci_14=$j.owner_ci_14 }
    if($j.PSObject.Properties.Name -contains 'owner_ci_14_outcome'){ $current.owner_ci_14_outcome=$j.owner_ci_14_outcome }
    if($j.PSObject.Properties.Name -contains 'ci_author_history'){ $current.ci_author_history=@($j.ci_author_history) }
    if($j.PSObject.Properties.Name -contains 'successor_history'){ $current.successor_history=@($j.successor_history) }
    if($j.PSObject.Properties.Name -contains 'transport_history'){ $current.transport_history=@($j.transport_history) }
    return $current
}
function LogExit([string]$path) {
    if(!(Test-Path $path)){throw 'Missing prior Codex launch receipt'}
    $content=Get-Content -LiteralPath $path
    $last=@($content|Where-Object {$_ -match '^EXIT=-?[0-9]+$'})
    if($last.Count -ne 1){throw 'Prior Codex outcome uncertain; never replay'}
    return [int]($last[0].Split('=')[1])
}
function Reconcile-OwnerCILaunch([hashtable]$ledger,[string]$sidecar) {
    $receipt=Join-Path $sidecar 'launch_receipt.txt'
    $log=Join-Path $sidecar 'codex_output.log'
    if(ProviderBlock $log){Refuse 'Independent CI recovery has an actual provider safety refusal; no further launches' $log}
    if(!(Test-Path -LiteralPath $statePath -PathType Leaf) -or
       !(Test-Path -LiteralPath $receipt -PathType Leaf)) {
        throw 'Missing original native ledger or distinct owner CI launch receipt'
    }
    if($ledger.launches -lt 12){throw 'Native model-launch ledger predates the distinct owner recovery'}
    $bytes=[IO.File]::ReadAllBytes($receipt)
    # Freeze the original 580-byte START record. The launcher may only append
    # its terminal outcome. Native launch numbering remains unchanged.
    if($bytes.Length -lt 580){throw 'Owner CI launch reservation truncated'}
    $hasher=[Security.Cryptography.SHA256]::Create()
    try {$hash=[BitConverter]::ToString($hasher.ComputeHash($bytes,0,580)).Replace('-','')}
    finally {$hasher.Dispose()}
    if($hash -cne $ownerCIReceiptPrefixSHA){throw 'Original owner CI launch reservation changed'}
    if($ledger.ContainsKey('owner_ci_launch')){
        $original=$ledger.owner_ci_launch
        if($original.receipt_prefix_sha256 -cne $hash -or $original.native_launches -ne 12 -or
           $original.local_day -cne '2026-12-03' -or $original.charged -ne 1) {
            throw 'Reconciled owner CI launch evidence changed'
        }
    }else{
        if($ledger.launches -ne 12 -or
           (Get-FileHash -LiteralPath $statePath -Algorithm SHA256).Hash -cne 'F869C2B36567CE50111583F2AE81E89B714F46A9CE5930265ED7BBB14C9F7BAF') {
            throw 'Independent owner reservation does not pair with the original native ledger'
        }
        $ledger.owner_ci_launch=@{receipt_prefix_sha256=$hash;native_launches=12;local_day='2026-12-03';charged=1}
        if($Mode -eq 'Run'){Persist $ledger}
    }
    $tail=[Text.Encoding]::UTF8.GetString($bytes,580,$bytes.Length-580)
    if(!$tail.Trim()){
        if($ledger.ContainsKey('owner_ci_outcome')){throw 'Original owner CI launch outcome was removed'}
        return $false
    }
    $terminal=[regex]::Match($tail,'\A\s*(?:LAUNCH_EXCEPTION=[A-Za-z0-9_.]+\r?\n\s*)?EXIT=(?<exit>-?\d+)\r?\nEND=(?<end>\d{4}-\d{2}-\d{2}T[^\r\n]+)\s*\z')
    if(!$terminal.Success -or !(Test-Path -LiteralPath $log -PathType Leaf)){
        if($ledger.ContainsKey('owner_ci_outcome')){throw 'Original owner CI outcome bytes changed'}
        return $false
    }
    $end=[datetimeoffset]::Parse($terminal.Groups['end'].Value,[Globalization.CultureInfo]::InvariantCulture)
    if($end -lt [datetimeoffset]::Parse('2026-12-03T07:27:25.8684232+08:00')){throw 'Owner CI outcome predates its reservation'}
    $exit=[int]$terminal.Groups['exit'].Value
    $receiptHash=(Get-FileHash -LiteralPath $receipt -Algorithm SHA256).Hash
    $logHash=(Get-FileHash -LiteralPath $log -Algorithm SHA256).Hash
    if($ledger.ContainsKey('owner_ci_outcome')){
        $settled=$ledger.owner_ci_outcome
        if($settled.receipt_sha256 -cne $receiptHash -or $settled.log_sha256 -cne $logHash -or $settled.exit -ne $exit) {
            throw 'Original terminal owner CI outcome changed'
        }
    }else{
        $ledger.owner_ci_outcome=@{receipt_sha256=$receiptHash;log_sha256=$logHash;exit=$exit;end=$end.ToString('o')}
        if($Mode -eq 'Run'){Persist $ledger}
    }
    if($exit -eq 0){return $true}
    $witness=Join-Path $sidecar 'terminal_owner_reconciliation.txt'
    return ($exit -eq 1 -and
        $receiptHash -ceq '26430CF67AA04394121987D0FA861124EEC9256DA88A200C836D82FE8396AE96' -and
        $logHash -ceq 'E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855' -and
        (Test-Path -LiteralPath $witness -PathType Leaf) -and
        (Get-FileHash -LiteralPath $witness -Algorithm SHA256).Hash -ceq 'C77ACEE94C9458466CB430F3B318FC528D7BC55F68FA1BB3DBD0B89B48EC92BD')
}
function Reconcile-OwnerSession14([hashtable]$ledger,[string]$sidecar) {
    $path=Join-Path $sidecar 'launch_receipt.json'
    $command=Join-Path $sidecar 'cmd_provenance.json'
    if(!$ledger.ContainsKey('owner_ci_launch') -or !(Test-Path -LiteralPath $path -PathType Leaf) -or
       !(Test-Path -LiteralPath $command -PathType Leaf) -or
       (Get-FileHash -LiteralPath $command -Algorithm SHA256).Hash -cne 'B36E23BA0BB42AFAFB609B174772E4CD4C326FC21E295E5CBC98383C73C83020') {
        throw 'Original session 14 launch evidence is missing or changed'
    }
    $launch=Get-Content -Raw -LiteralPath $path | ConvertFrom-Json
    $fields=@('session','lane','start_local','host','repo','branch','base','model','reasoning_effort','approval_policy',
              'sandbox','prompt_sha256','original_model_launches','prior_sidecar_launches','charged_lifetime_launches',
              'charged_daily_launches','independent_test_log_sha256','source_manifest_sha256','source_count',
              'previous_model_sha256','resume_only_no_model_replay','model_pid')
    $values=@(foreach($field in $fields){[string]$launch.$field})
    $hasher=[Security.Cryptography.SHA256]::Create()
    try {$pin=[BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes(($values -join '|')))).Replace('-','')}
    finally {$hasher.Dispose()}
    if($pin -cne 'DA9129D1291F5CECD3315D5AA8A6D3C0C58D0D2D8C94FE3C9E71C282F5B87D8C'){
        throw 'Original session 14 reservation identity changed'
    }
    if($ledger.ContainsKey('owner_ci_14')){
        $prior=$ledger.owner_ci_14
        if($prior.reservation_sha256 -cne $pin -or $prior.local_day -cne '2026-12-03' -or $prior.charged -ne 1) {
            throw 'Reconciled session 14 charge changed'
        }
    }else{
        if($ledger.launches -ne 12){throw 'Session 14 does not pair with the original twelve native launches'}
        $ledger.owner_ci_14=@{reservation_sha256=$pin;local_day='2026-12-03';charged=1}
        if($Mode -eq 'Run'){Persist $ledger}
    }
    foreach($name in @('stdout.log','stderr.log')){
        $log=Join-Path $sidecar $name
        if(ProviderBlock $log){Refuse 'Session 14 provider safety refusal; no further model launches' $log}
    }
    $properties=$launch.PSObject.Properties.Name
    $complete=($properties -contains 'cli_exit' -and $launch.cli_exit -is [int] -and $launch.cli_exit -eq 0 -and
        ($launch.state -ceq 'MODEL_EXITED' -or
          ($launch.state -ceq 'LAUNCH_WRAPPER_EXCEPTION_UNCERTAIN' -and
           $properties -contains 'wrapper_exception_type' -and $launch.wrapper_exception_type -ceq 'SystemExit')))
    if(!$complete){
        if($ledger.ContainsKey('owner_ci_14_outcome')){throw 'Original session 14 terminal evidence changed'}
        return $false
    }
    if($properties -notcontains 'end_local' -or [datetimeoffset]$launch.end_local -lt [datetimeoffset]$launch.start_local){
        throw 'Session 14 completion time is invalid'
    }
    foreach($pair in @(@('stdout.log','stdout_sha256'),@('stderr.log','stderr_sha256'),@('last_message.md','last_message_sha256'))){
        $log=Join-Path $sidecar $pair[0]
        $key=$pair[1]
        if($properties -notcontains $key -or !(Test-Path -LiteralPath $log -PathType Leaf) -or
           (Get-FileHash -LiteralPath $log -Algorithm SHA256).Hash -cne $launch.$key){
            throw 'Session 14 terminal model evidence absent or changed'
        }
    }
    $terminal=(Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
    if($ledger.ContainsKey('owner_ci_14_outcome')){
        if($ledger.owner_ci_14_outcome.receipt_sha256 -cne $terminal){throw 'Original session 14 terminal receipt changed'}
    }else{
        $ledger.owner_ci_14_outcome=@{receipt_sha256=$terminal;exit=0;end=$launch.end_local}
        if($Mode -eq 'Run'){Persist $ledger}
    }
    return $true
}
function Combined-LaunchBudget([hashtable]$ledger,[string]$today) {
    $daily=if($ledger.day -ceq $today){[int]$ledger.per_day}else{0}
    $lifetime=[int]$ledger.launches
    if($ledger.ContainsKey('owner_ci_launch')){
        $lifetime++
        if($ledger.owner_ci_launch.local_day -ceq $today){$daily++}
    }
    if($ledger.ContainsKey('owner_ci_14')){
        $lifetime++
        if($ledger.owner_ci_14.local_day -ceq $today){$daily++}
    }
    if($daily -gt $maxPerDay -or $lifetime -gt $maxTotal){throw 'Combined native and owner quota ledger corrupted'}
    return @{daily=$daily;lifetime=$lifetime}
}
function Test-SuccessorReservation([hashtable]$ledger,[string]$taskId,[string]$taskBranch) {
    if($ledger.ContainsKey('successor_history')) {
        $reserved=@($ledger.successor_history | Where-Object {$_.id -ceq $taskId -or $_.branch -ceq $taskBranch})
        if($reserved.Count -gt 0){return $true}
    }
    # Existing host runs preceded successor IDs. A charge on this branch is
    # still consumed even when its recorded outcome is uncertain.
    for($number=1; $number -le $ledger.launches; $number++) {
        $original=Join-Path $root ('auto_'+$number+'\launch_receipt.txt')
        if(!(Test-Path -LiteralPath $original -PathType Leaf)){throw 'Original authoring reservation receipt missing'}
        $lines=Get-Content -LiteralPath $original
        if($lines -ccontains 'MODE=NEXT_VERIFIED_MILESTONE' -and $lines -ccontains ('SOURCE_BRANCH='+$taskBranch)) {
            return $true
        }
    }
    return $false
}
function Fingerprint {
    $names=@(& git -C $repo ls-files --modified --others --exclude-standard)
    if($LASTEXITCODE -ne 0){throw 'Git source listing failed'}
    $relevant=@($names|Where-Object {$_ -match '^(selenium_pipeline|scripts|tests|development_specs)/' -and $_ -match '\.(py|ps1|json|md)$'}|Sort-Object -Unique)
    $source=@($relevant|Where-Object {$_ -match '^(selenium_pipeline|scripts)/' -and $_ -match '\.(py|ps1|json)$'})
    if($source.Count -eq 0) {
        # A verified local feature commit leaves no dirty source, but is real
        # source progress. Compare its changed files to the pinned V6 base.
        # This does not admit an unchanged baseline checkout or unrelated edits.
        $committedHead=(& git -C $repo rev-parse HEAD|Out-String).Trim()
        if($LASTEXITCODE -ne 0 -or $committedHead -ceq $baseline){
            throw 'No source implementation advancement observed'
        }
        & git -C $repo merge-base --is-ancestor $baseline $committedHead
        if($LASTEXITCODE -ne 0){throw 'Current commit is not based on the verified source'}
        $committed=@(& git -C $repo diff --name-only $baseline $committedHead --)
        if($LASTEXITCODE -ne 0){throw 'Committed source change listing failed'}
        $relevant=@($committed|Where-Object {$_ -match '^(selenium_pipeline|scripts|tests|development_specs)/' -and $_ -match '\.(py|ps1|json|md)$'}|Sort-Object -Unique)
        $source=@($relevant|Where-Object {$_ -match '^(selenium_pipeline|scripts)/' -and $_ -match '\.(py|ps1|json)$'})
        if($source.Count -eq 0){throw 'Committed source contains no eligible implementation change'}
    }
    $s=@()
    foreach($name in $relevant) {
        $file=Join-Path $repo ($name.Replace('/','\'))
        if(!(Test-Path -LiteralPath $file -PathType Leaf)){throw 'Changed source file missing'}
        $s+=($name+':'+(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash)
    }
    $head=(& git -C $repo rev-parse HEAD|Out-String).Trim()
    $s+=('HEAD:'+ $head)
    $bytes=[Text.Encoding]::UTF8.GetBytes(($s -join '|'))
    $sha=[System.Security.Cryptography.SHA256]::Create()
    try {return [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-','')} finally {$sha.Dispose()}
}
function ProviderBlock([string]$path) {
    if(!(Test-Path -LiteralPath $path -PathType Leaf)){return $false}
    # Errors in model/provider output are terminal. A single, specifically
    # verified test-fixture echo is not a model/provider refusal.
    $actualErrors=@(Select-String -LiteralPath $path -Pattern '(?i)^\s*(?:ERROR:|Error:|fatal:).*?(?:cybersecurity risk|not permitted by OpenAI safety policies|Daybreak access)' -ErrorAction Stop)
    if($actualErrors.Count -eq 0){return $false}
    $known=Join-Path $root 'auto_2\codex_output.log'
    if($actualErrors.Count -eq 1 -and
       [IO.Path]::GetFullPath($path) -ceq [IO.Path]::GetFullPath($known) -and
       (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ceq 'C567DE04FAF9FB233B30805E3F4AC888B53B413DCE1C80903F1E5F5FCAC12AEF' -and
       $actualErrors[0].LineNumber -eq 3568 -and
       $actualErrors[0].Line -ceq 'ERROR: This content was flagged for possible cybersecurity risk') {
        $around=@(Get-Content -LiteralPath $path -TotalCount 3570 |Select-Object -Last 4)
        if($around.Count -eq 4 -and
           $around[0] -ceq 'actual_refusal.log' -and
           $around[1] -ceq 'ERROR: This content was flagged for possible cybersecurity risk' -and
           $around[2] -ceq 'quoted.log') {
            return $false
        }
    }
    # Never classify unknown refusal text or a different transcript as a fixture.
    return $true
}
function ConfirmedTransportTimeout([string]$log,[string]$receipt,[int]$number) {
    # Classify only. Never replay an uncertain prior model request.
    if(!(Test-Path -LiteralPath $log -PathType Leaf) -or
       !(Test-Path -LiteralPath $receipt -PathType Leaf)){return $false}
    $lines=@(Get-Content -LiteralPath $receipt -ErrorAction Stop)
    foreach($needed in @('HOST=YOGA6',('RUN='+$number),'MODEL=gpt-6.2-sol','EXIT=1')) {
        if(@($lines|Where-Object {$_ -ceq $needed}).Count -ne 1){return $false}
    }
    if(@($lines|Where-Object {$_ -match '^EXIT=-?[0-9]+$'}).Count -ne 1 -or
       @($lines|Where-Object {$_ -match '^END='}).Count -ne 1){return $false}
    $start=@($lines|Where-Object {$_ -match '^START='})
    $end=@($lines|Where-Object {$_ -match '^END='})
    if($start.Count -ne 1){return $false}
    $startTime=[datetimeoffset]::MinValue
    $endTime=[datetimeoffset]::MinValue
    if(![datetimeoffset]::TryParse(($start[0] -split '=',2)[1],[ref]$startTime) -or
       ![datetimeoffset]::TryParse(($end[0] -split '=',2)[1],[ref]$endTime) -or
       $endTime -lt $startTime){return $false}
    $tail=(@(Get-Content -LiteralPath $log -Tail 48 -ErrorAction Stop) -join [Environment]::NewLine)
    if($tail -cnotmatch '(?m)^ERROR: Reconnecting[.][.][.] 5/5\r?$' -or
       $tail -cnotmatch '(?m)^ERROR: workspace routing discovery timed out\r?$'){return $false}
    if($tail -match '(?i)(cybersecurity risk|not permitted by OpenAI safety policies|daybreak access|you.ve hit your usage limit)'){
        return $false
    }
    return $true
}

function Write-TransportSettlementHold([object]$proof,[string]$reason) {
    $payload=[ordered]@{schema_version=1;status='HELD';owner='YOGA6';reason=$reason;
        source_settlement=$proof;provider_sends=0;
        next_action='Select an independent task for the authorized principal from reviewed exact main. Verify budget and acquire a unique global claim before dispatch.'}
    $bytes=[Text.Encoding]::UTF8.GetBytes((ConvertTo-Json $payload -Compress -Depth 8))
    $sha=[Security.Cryptography.SHA256]::Create()
    try {$digest=[BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-','').ToLowerInvariant()}
    finally {$sha.Dispose()}
    $name='transport_dispatch_hold_'+$digest+'.json'
    if($Mode -eq 'Run') {
        $path=Join-Path $root $name
        if(!(Test-Path -LiteralPath $path)) {
            $temp=$path+'.'+[guid]::NewGuid().ToString('N')+'.tmp'
            $stream=[IO.File]::Open($temp,[IO.FileMode]::CreateNew,[IO.FileAccess]::Write,[IO.FileShare]::None)
            try {$stream.Write($bytes,0,$bytes.Length);$stream.Flush($true)}
            finally {$stream.Dispose()}
            [IO.File]::Move($temp,$path)
        }
        if(((Get-Item -LiteralPath $path).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
           (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $digest){
            Refuse 'Run 13 immutable settlement handoff changed'
        }
    }
    Refuse $reason '' $name
}

function Resolve-CleanTransport([hashtable]$ledger,[bool]$ownerCISettled,[bool]$owner14Settled) {
    if($ledger.launches -ne 13){Refuse 'Clean-source settlement is only registered for original run 13'}
    if(!(Test-Path -LiteralPath $integrator -PathType Leaf) -or
       (Get-FileHash -LiteralPath $integrator -Algorithm SHA256).Hash -cne $integratorHash) {
        Refuse 'Pinned clean transport settlement verifier changed'
    }
    $raw=@(& $python -B -I $integrator --mode attest-clean-transport --repo $repo --state $integrationState --owner-root $root)
    $code=$LASTEXITCODE
    try {$proof=($raw -join [Environment]::NewLine)|ConvertFrom-Json -ErrorAction Stop}
    catch {Refuse 'Clean transport settlement verifier returned unreadable evidence'}
    if($code -ne 0){
        if($proof.PSObject.Properties.Name -contains 'reason'){
            Refuse ('Clean transport settlement held: '+[string]$proof.reason)
        }
        Refuse 'Clean transport settlement verifier failed without an evidenced reason'
    }
    if($proof.status -cne 'CERTIFIED_RUN13_SOURCE_SETTLEMENT' -or $proof.historical_model_exit -ne 1 -or
       $proof.legacy_task_id -cnotmatch '\A[0-9a-f]{64}\z' -or $proof.main_sha -cnotmatch '\A[0-9a-f]{40}\z'){
        Refuse 'Unverified clean transport settlement outcome'
    }
    if(!$ownerCISettled -or !$owner14Settled){
        Write-TransportSettlementHold $proof 'Original independent owner model outcome pending, failed or uncertain'
    }
    $budget=Combined-LaunchBudget $ledger (Get-Date -Format yyyy-MM-dd)
    if($budget.lifetime -ge $maxTotal){Write-TransportSettlementHold $proof 'Finite lifetime model launch budget exhausted'}
    if($budget.daily -ge $maxPerDay){Write-TransportSettlementHold $proof 'Daily model launch budget exhausted'}
    # The native rollover selector only emits the original PR700 author slot.
    # The independently reviewed Selenium catalog belongs to a different runner.
    if(Test-SuccessorReservation $ledger $proof.legacy_task_id $proof.branch){
        Write-TransportSettlementHold $proof 'Original rollover already charged. No distinct reviewed Yoga6 Codex task is authorized'
    }
    Write-TransportSettlementHold $proof 'No distinct reviewed Yoga6 Codex task is authorized for this protected source'
}

function QuotaReset([string]$log,[string]$receipt) {
    if(!(Test-Path -LiteralPath $log -PathType Leaf)){return $null}
    if(!(Test-Path -LiteralPath $receipt -PathType Leaf)){return $null}
    $tail=(Get-Content -LiteralPath $log -Tail 30 -ErrorAction Stop) -join [Environment]::NewLine
    # Recognize only the original provider's usage-limit text, never security refusals.
    # Its newer response includes an ordinal calendar date (e.g. Dec 7th, 2026).
    $dated='(?is)ERROR:\s*.{0,50}hit your usage limit.{0,500}?try again at (?<month>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(?<day>\d{1,2})(?:st|nd|rd|th)?,?\s+(?<year>\d{4})\s+(?<clock>\d{1,2}:\d{2}\s+[AP]M)'
    $match=[regex]::Match($tail,$dated)
    $hasDate=$match.Success
    if(!$hasDate){
        $legacy='(?is)ERROR:\s*.{0,50}hit your usage limit.{0,360}?try again at (?<clock>\d{1,2}:\d{2}\s+[AP]M)'
        $match=[regex]::Match($tail,$legacy)
    }
    if(!$match.Success){return $null}
    $receiptLines=@(Get-Content -LiteralPath $receipt -ErrorAction Stop)
    $start=@()
    for($index=0;$index -lt $receiptLines.Count;$index++){
        $line=[string]$receiptLines[$index]
        if($line -match '^START=(.+)$'){
            $start+=($Matches[1])
        } elseif($line -ceq 'START=' -and $index+1 -lt $receiptLines.Count){
            $start+=([string]$receiptLines[$index+1])
        }
    }
    if($start.Count -ne 1 -or $start[0] -notmatch '^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?[+-]\d{2}:\d{2}$'){
        throw 'Original model start time is not authenticated'
    }
    $rawStart=$start[0]
    $begin=[datetimeoffset]::Parse($rawStart,[Globalization.CultureInfo]::InvariantCulture)
    if($hasDate){
        $calendar=$match.Groups['month'].Value+' '+$match.Groups['day'].Value+' '+$match.Groups['year'].Value+' '+$match.Groups['clock'].Value
        $retry=[datetime]::ParseExact($calendar,'MMM d yyyy h:mm tt',[Globalization.CultureInfo]::InvariantCulture)
        # A dated provider hint must never be guessed into a different day.
        if($retry -le $begin.DateTime){throw 'Provider reset date is not after original model request'}
    }else{
        $localDate=$begin.ToString('yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
        $retry=[datetime]::ParseExact(($localDate+' '+$match.Groups['clock'].Value),'yyyy-MM-dd h:mm tt',[Globalization.CultureInfo]::InvariantCulture)
        if($retry -le $begin.DateTime){$retry=$retry.AddDays(1)}
    }
    return @{retry_after=$retry;model_log_sha256=(Get-FileHash -LiteralPath $log -Algorithm SHA256).Hash;
             model_receipt_sha256=(Get-FileHash -LiteralPath $receipt -Algorithm SHA256).Hash}
}
function Invoke-ContinuationCycle {
    if(!(Test-Path $repo -PathType Container) -or !(Test-Path $prompt -PathType Leaf)){Refuse 'Source or approved continuation prompt missing'}
    $running=@(Get-CimInstance Win32_Process|Where-Object {
        $_.Name -eq 'codex.exe' -and $_.CommandLine -match 'longhorizon-outcome-dev-v7-20261201|microgen-yoga6-ci-recovery-v11-20261203|VerifiedGitIntegrationV1[\\/]c[0-9a-f]{12}'
    })
    if($running.Count -gt 0){
        (Summary 'ACTIVE_CODEX' 'Current source-development worker active; no duplicate launch')|ConvertTo-Json -Compress
        exit 0
    }
    $ledger=Read-State
    if($ledger.ContainsKey('safety_stop')) {
        (Summary 'HELD' 'Durable provider safety refusal; automatic continuation is stopped')|ConvertTo-Json -Compress
        exit 2
    }
    if(ProviderBlock $initialLog){Refuse 'Provider cybersecurity refusal; no model replay allowed' $initialLog}
    if((LogExit $initial) -ne 0){Refuse 'Initial Codex run failed; no automatic retry'}
    # Owner approval is valid only for this single specific prior provider
    # quota hint. It does not assert provider acceptance, erase the prior
    # refusal, or authorize replay of any original model reservation.
    if($OwnerConfirmedReset -and ($Mode -ne 'Run' -or $ledger.launches -ne 9)) {
        Refuse 'Owner reset permit only authorizes one manually initiated distinct session after original run 9'
    }
    $quota=$null
    $transport=$false
    $cleanTransport=$false
    if($ledger.launches -gt 0){
        $previous=Join-Path $root ('auto_'+$ledger.launches+'\launch_receipt.txt')
        $previousLog=Join-Path $root ('auto_'+$ledger.launches+'\codex_output.log')
        if(ProviderBlock $previousLog){
            Refuse 'Previous Codex run has an actual provider safety refusal; no further model launches' $previousLog
        }
        try {$priorExit=LogExit $previous}catch{
            if($ledger.launches -ne 13){throw}
            Refuse $_.Exception.Message
        }
        # The certified cutover cannot fall back to a quota or dirty-source
        # recovery if the original transcript/receipt is replaced or missing.
        if($ledger.launches -eq 13) {
            $archive=Join-Path (Split-Path -Parent $root) 'Session13_FailedTransport_Recovery_20261204\pr723_cutover_receipt.json'
            $cutoverRecorded=(Test-Path -LiteralPath $archive) -or
                ($ledger.last.PSObject.Properties.Name -contains 'settlement_handoff')
            if(!$cutoverRecorded){
                $priorPreference=$ErrorActionPreference
                try {
                    $ErrorActionPreference='Continue'
                    $null=& git -C $repo merge-base --is-ancestor da975c0205cf75e692f5794ecb3743d6599d6eae HEAD 2>&1
                    $cutoverRecorded=$LASTEXITCODE -eq 0
                }finally {$ErrorActionPreference=$priorPreference}
            }
            if($cutoverRecorded -and ($priorExit -ne 1 -or !(ConfirmedTransportTimeout $previousLog $previous 13))){
                Refuse 'Original run 13 transport outcome changed after its protected cutover'
            }
        }
        if($priorExit -ne 0) {
            $quota=QuotaReset $previousLog $previous
            if($null -eq $quota) {
                if(!(ConfirmedTransportTimeout $previousLog $previous $ledger.launches)){
                    Refuse 'Previous Codex run failed for an unclassified reason; no automatic retry'
                }
                $changes=@(& git -C $repo --no-optional-locks status --porcelain=v1 --untracked-files=all)
                if($LASTEXITCODE -ne 0){Refuse 'Transport timeout source status unavailable'}
                $logHash=(Get-FileHash -LiteralPath $previousLog -Algorithm SHA256).Hash
                $receiptHash=(Get-FileHash -LiteralPath $previous -Algorithm SHA256).Hash
                $cleanTransport=$changes.Count -eq 0
                if(!$cleanTransport -and $ledger.launches -eq 13 -and $cutoverRecorded){
                    Refuse 'Run 13 cutover already recorded. Dirty source requires independent reconciliation'
                }
                $transport=!$cleanTransport
                if(!$ledger.ContainsKey('transport_history')){$ledger.transport_history=@()}
                $old=@($ledger.transport_history|Where-Object {$_.launch -eq $ledger.launches})
                if($old.Count -gt 1 -or ($old.Count -eq 1 -and
                   ($old[0].log_sha256 -cne $logHash -or
                    $old[0].receipt_sha256 -cne $receiptHash))){
                    Refuse 'Original terminal transport evidence changed'
                }
                if($transport -and $old.Count -eq 0 -and $Mode -eq 'Run'){
                    $ledger.transport_history+=@{launch=$ledger.launches;classified='WORKSPACE_ROUTING_TIMEOUT';
                        log_sha256=$logHash;receipt_sha256=$receiptHash;time=(Stamp)}
                    Persist $ledger
                }
            }
        }
    }
    $ownerCISettled=$true
    $sidecar=Join-Path $root 'owner_ci_recovery_13_20261203'
    if((Test-Path -LiteralPath $sidecar) -or $ledger.ContainsKey('owner_ci_launch') -or
       ($ledger.launches -ge 12 -and $root -like '*\LongHorizonV7_20261201')){
        $ownerCISettled=Reconcile-OwnerCILaunch $ledger $sidecar
    }
    $owner14Settled=$true
    $owner14=Join-Path $root 'owner_codex_14_20261203'
    if((Test-Path -LiteralPath $owner14) -or $ledger.ContainsKey('owner_ci_14') -or
       ($ledger.launches -ge 12 -and $root -like '*\LongHorizonV7_20261201')) {
        $owner14Settled=Reconcile-OwnerSession14 $ledger $owner14
    }
    if($cleanTransport){
        Resolve-CleanTransport $ledger $ownerCISettled $owner14Settled
        return
    }
    if($Mode -eq 'Check'){
        $s=Summary 'READY_TO_ASSESS' ('Launches='+$ledger.launches)
        $s|ConvertTo-Json -Compress;exit 0
    }
    # Only the idle owner with a reconciled provider outcome can switch source.
    if(!(Test-Path -LiteralPath $integrator -PathType Leaf) -or
       (Get-FileHash -LiteralPath $integrator -Algorithm SHA256).Hash -cne $integratorHash) {
        Refuse 'Pinned branch-continuation integration package changed'
    }
    $rollOutput=@(& $python -B -I $integrator --mode continue --repo $repo --state $integrationState --ci-recovery)
    if($LASTEXITCODE -ne 0){Refuse ('Protected successor verification failed: '+($rollOutput -join ' '))}
    try {$roll=(($rollOutput -join [Environment]::NewLine)|ConvertFrom-Json -ErrorAction Stop)}
    catch {Refuse 'Unparseable protected successor controller evidence'}
    if($roll.status -notin @('PENDING_SOURCE_TEST','AWAITING_PROTECTED_MERGE',
                            'AWAITING_PROTECTED_CI','CI_EVIDENCE_UNAVAILABLE','CI_SERVICE_UNAVAILABLE','CI_REPAIR_AUTHOR',
                            'CI_QA_ACTIVE','CI_QA_HELD',
                            'CI_FIX_READY_FOR_OWNER_UPDATE','CI_REPAIR_EXHAUSTED',
                            'AWAITING_DISTINCT_TESTED_SOURCE','ROLLED_OVER','SUCCESSOR_BASE_REFRESHED') -or
       [string]$roll.branch -notmatch '^work/yoga6-outcome-longhorizon-v(?:[8-9]|[1-9][0-9]{1,2})$') {
        Refuse 'Unexpected protected successor controller outcome'
    }
    $branch=[string]$roll.branch
    $gitSourceFingerprint=''
    if($roll.status -eq 'PENDING_SOURCE_TEST') {
        $gitSourceFingerprint=[string]$roll.source_fingerprint
        if($gitSourceFingerprint -cnotmatch '\A[0-9a-f]{64}\z'){Refuse 'Exact integration source fingerprint missing'}
    }
    $currentBranch=(& git -C $repo branch --show-current|Out-String).Trim()
    if($LASTEXITCODE -ne 0 -or $currentBranch -cne $branch){Refuse 'Source branch not isolated'}
    & git -C $repo merge-base --is-ancestor $baseline HEAD
    if($LASTEXITCODE -ne 0){Refuse 'Verified base not ancestor of current revision'}
    if($roll.status -eq 'AWAITING_PROTECTED_MERGE') {
        $wait=Summary 'AWAITING_PROTECTED_MERGE' ('Exact-head Windows CI passed; protected review on '+$branch)
        if($ledger.last.state -ne $wait.state -or $ledger.last.note -ne $wait.note) {
            $ledger.last=$wait
            Persist $ledger
        }
        $wait|ConvertTo-Json -Compress
        exit 0
    }
    if($roll.status -in @('AWAITING_PROTECTED_CI','CI_EVIDENCE_UNAVAILABLE','CI_SERVICE_UNAVAILABLE','CI_FIX_READY_FOR_OWNER_UPDATE',
                         'CI_REPAIR_EXHAUSTED','CI_QA_ACTIVE','CI_QA_HELD')) {
        Write-Output (ConvertTo-Json $roll -Compress -Depth 8)
        exit 0
    }
    if($null -ne $quota){
        $quotaReceipt=@{launches=[int]$ledger.launches;log_sha256=$quota.model_log_sha256;
                        receipt_sha256=$quota.model_receipt_sha256;retry_after=$quota.retry_after.ToString('o')}
        # Keep all original usage-limit evidence append-only. The first
        # historical quota receipt must never be overwritten by a later run.
        if($ledger.ContainsKey('quota')) {
            if(!$ledger.ContainsKey('quota_history')){$ledger.quota_history=@($ledger.quota)}
            $seen=@($ledger.quota_history | Where-Object {$_.launches -eq $quotaReceipt.launches})
            if($seen.Count -gt 1){Refuse 'Ambiguous repeated usage-limit evidence'}
            if($seen.Count -eq 1) {
                if($seen[0].log_sha256 -cne $quotaReceipt.log_sha256 -or
                   $seen[0].receipt_sha256 -cne $quotaReceipt.receipt_sha256 -or
                   $seen[0].retry_after -cne $quotaReceipt.retry_after) {
                    Refuse 'Original usage-limit evidence changed since the first hold'
                }
            } else {
                if($quotaReceipt.launches -le [int]$ledger.quota_history[-1].launches) {
                    Refuse 'Historical provider quota entries not append-only'
                }
                $ledger.quota_history+= $quotaReceipt
            }
            Persist $ledger
        } else {
            $ledger.quota=$quotaReceipt
            Persist $ledger
        }
        if((Get-Date) -lt $quota.retry_after) {
            $oneShot=$false
            if($ledger.ContainsKey('owner_reset_retry')) {
                $permit=$ledger.owner_reset_retry
                if($permit.for_launch -ne [int]$ledger.launches -or
                   $permit.log_sha256 -cne $quota.model_log_sha256 -or
                   $permit.receipt_sha256 -cne $quota.model_receipt_sha256 -or
                   $permit.previous_provider_hint -cne $quota.retry_after.ToString('o') -or
                   $permit.approval_note -cne 'OWNER_EXPLICITLY_CONFIRMED_PROVIDER_RESET_20261202') {
                    Refuse 'Owner retry approval is not attested to the original quota evidence'
                }
                $oneShot=$true
            } elseif($OwnerConfirmedReset) {
                # Preserve the immutable provider refusal AND a separately
                # attributable owner authorization. This authorizes one
                # fresh request only; the local daily and lifetime limits
                # are still enforced below at reservation time.
                $ledger.owner_reset_retry=@{
                    for_launch=[int]$ledger.launches
                    log_sha256=$quota.model_log_sha256
                    receipt_sha256=$quota.model_receipt_sha256
                    previous_provider_hint=$quota.retry_after.ToString('o')
                    approved_at=(Stamp)
                    approval_note='OWNER_EXPLICITLY_CONFIRMED_PROVIDER_RESET_20261202'
                }
                Persist $ledger
                $oneShot=$true
            }
            if(!$oneShot) {
                $existing=$ledger.last
                $label='Temporary provider usage cap: re-assess at or after '+$quota.retry_after.ToString('o')
                if($existing.state -ne 'QUOTA_WAIT' -or $existing.note -ne $label) {
                    $ledger.last=Summary 'QUOTA_WAIT' $label
                    Persist $ledger
                }
                (Summary 'QUOTA_WAIT' $label)|ConvertTo-Json -Compress
                exit 0
            }
            # Never rewrite original failure; reserve a distinct launch
            # AFTER the independent source regression and budget checks.
        }
        # The previous reservation remains charged and its receipt is
        # immutable. After the provider hint, a NEW source fingerprint
        # must still pass independent tests before a distinct next task.
    }
    # Proven source integration is separate from provider launch quotas.
    $ciAuthor=$roll.status -eq 'CI_REPAIR_AUTHOR'
    $launchRepo=$repo
    $launchBranch=$branch
    $successorId=''
    if($ciAuthor){
        $before=[string]$roll.token
        $launchRepo=[string]$roll.worktree
        $launchBranch=[string]$roll.repair_branch
        if($before -cnotmatch '\A[0-9a-f]{64}\z' -or
           $launchBranch -cnotmatch '\Awork/yoga6-(?:ci-[0-9a-f]{16}|v11-ci-followup-recovery-20261203)\z' -or
           !(Test-Path -LiteralPath $launchRepo -PathType Container)){
            Refuse 'Unverified isolated CI authoring reservation'
        }
        if($ledger.ContainsKey('ci_author_history')){
            if(@($ledger.ci_author_history|Where-Object {$_.token -ceq $before}).Count){
                Write-Output (ConvertTo-Json (Summary 'CI_REPAIR_EXHAUSTED' 'Original CI authoring reservation already charged') -Compress)
                exit 0
            }
        }
        $code=1
        $qaLog=''
        if($roll.PSObject.Properties.Name -contains 'test_log'){$qaLog=[string]$roll.test_log}
    }else{
        if($roll.status -ne 'PENDING_SOURCE_TEST') {
            if($roll.PSObject.Properties.Name -notcontains 'next_task'){
                Write-Output (ConvertTo-Json $roll -Compress -Depth 8)
                exit 0
            }
            $task=$roll.next_task
            $successorId=[string]$task.id
            $base=(& git -C $repo rev-parse HEAD|Out-String).Trim()
            if($LASTEXITCODE -ne 0 -or $task.kind -cne 'AUTHOR_AFTER_VERIFIED_ROLLOVER' -or
               $task.branch -cne $branch -or $successorId -cnotmatch '\A[0-9a-f]{64}\z' -or
               $base -cnotmatch '\A[0-9a-f]{40}\z' -or $task.base -cne $base){
                Refuse 'Verified successor authoring task or exact base changed'
            }
            if(Test-SuccessorReservation $ledger $successorId $branch){
                Write-Output (ConvertTo-Json (Summary 'SUCCESSOR_ALREADY_RESERVED' $successorId) -Compress)
                exit 0
            }
        }
        # Nothing is copied into the source tree while a Codex process is active.
        if(!(Test-Path -LiteralPath $integrator -PathType Leaf) -or
           !(Test-Path -LiteralPath $integrationTest -PathType Leaf) -or
           (Get-FileHash -LiteralPath $integrator -Algorithm SHA256).Hash -cne $integratorHash -or
           (Get-FileHash -LiteralPath $integrationTest -Algorithm SHA256).Hash -cne $integrationTestHash) {
            Refuse 'Pinned verified-Git integration source missing or changed'
        }
        # Continue already reconciled any prior integration with the deployed package.
        # The worktree can carry reviewed replacements whose own tests run below.
        try {$before=Fingerprint}catch{Refuse ('No trustworthy new source progress: '+$_.Exception.Message)}
        if($ledger.last_fingerprint -eq $before){Refuse 'Source fingerprint unchanged since previous model continuation'}
        $scope='native-'+([string]([int]$ledger.launches+1))+'-'+$before
        $qaArgs=@('--mode','qa','--repo',$repo,'--state',$integrationState,'--qa-scope',$scope)
        if($gitSourceFingerprint){$qaArgs+=@('--fingerprint',$gitSourceFingerprint)}
        $qaOutput=@(& $python -B -I $integrator @qaArgs)
        if($LASTEXITCODE -ne 0){Refuse ('Independent Windows QA unavailable: '+($qaOutput -join ' '))}
        try {$qa=(($qaOutput -join [Environment]::NewLine)|ConvertFrom-Json -ErrorAction Stop)}
        catch {Refuse 'Unparseable independent Windows QA receipt'}
        if($qa.status -notin @('PASSED','PYTEST_FAILED')) {
            Write-Output (ConvertTo-Json $qa -Compress -Depth 8)
            exit 0
        }
        $code=[int]$qa.exit
        $qaLog=[string]$qa.test_log
        if(($qa.status -eq 'PASSED') -ne ($code -eq 0) -or
           !(Test-Path -LiteralPath $qaLog -PathType Leaf) -or
           (Get-FileHash -LiteralPath $qaLog -Algorithm SHA256).Hash -ine $qa.test_sha) {
            Refuse 'Independent Windows QA exit or log provenance changed'
        }
        if((Fingerprint) -cne $before){Refuse 'Source changed after independent testing'}
        # No newly generated source can reach GitHub before the exact independent
        # Windows test, source-change attestation, Git tree and draft PR review.
        if($code -eq 0 -and $roll.status -eq 'PENDING_SOURCE_TEST') {
            $testSHA=((Get-FileHash -LiteralPath $qaLog -Algorithm SHA256).Hash).ToLowerInvariant()
            $admission=@(& $python -B -I $integrator --mode admit --repo $repo --state $integrationState --test-log $qaLog --test-sha $testSHA --fingerprint $gitSourceFingerprint)
            if($LASTEXITCODE -ne 0){Refuse ('Verified source GitHub integration HELD: '+($admission -join ' '))}
            try {$integrated=(($admission -join [Environment]::NewLine)|ConvertFrom-Json -ErrorAction Stop)}
            catch {Refuse 'Unparseable verified source integration evidence'}
            if($integrated.status -ne 'INTEGRATED'){Refuse 'Tested candidate did not reach its verified draft'}
            Write-Output (ConvertTo-Json $integrated -Compress)
            return # The supervisor immediately checks the original draft and protected rollover.
        }
    }
    if(!$ownerCISettled -or !$owner14Settled){Refuse 'Independent owner CI model outcome is pending, failed, or uncertain; no further launch'}
    $today=Get-Date -Format yyyy-MM-dd
    $budget=Combined-LaunchBudget $ledger $today
    if($ledger.day -ne $today){$ledger.day=$today;$ledger.per_day=0}
    if($budget.lifetime -ge $maxTotal) {
        $reason='Finite lifetime model launch budget exhausted'
        if($ledger.last.state -ne 'BUDGET_EXHAUSTED' -or $ledger.last.note -ne $reason){
            $ledger.last=Summary 'BUDGET_EXHAUSTED' $reason
            Persist $ledger
        }
        (Summary 'BUDGET_EXHAUSTED' $reason)|ConvertTo-Json -Compress
        exit 0
    }
    if($budget.daily -ge $maxPerDay) {
        $reason='Daily model launch budget exhausted; no model launch permitted until next local date'
        if($ledger.last.state -ne 'DAILY_BUDGET_WAIT' -or $ledger.last.note -ne $reason){
            $ledger.last=Summary 'DAILY_BUDGET_WAIT' $reason
            Persist $ledger
        }
        (Summary 'DAILY_BUDGET_WAIT' $reason)|ConvertTo-Json -Compress
        exit 0
    }
    # A failing test permits one bounded engineering-repair session; never admit it as a pass.
    $workMode=if($ciAuthor){'REPAIR_EXACT_HEAD_WINDOWS_CI'}elseif($code -eq 0){'NEXT_VERIFIED_MILESTONE'}else{'RECOVER_ACTUAL_WINDOWS_TEST_FAILURE'}
    $num=$ledger.launches+1
    $dir=Join-Path $root ('auto_'+$num)
    if(Test-Path $dir){Refuse 'Auto model output directory already exists'}
    $receipt=Join-Path $dir 'launch_receipt.txt'
    $log=Join-Path $dir 'codex_output.log'
    $last=Join-Path $dir 'last_message.md'
    $ledger.launches=$num
    $ledger.per_day=[int]$ledger.per_day+1
    $ledger.last_fingerprint=$before
    $ledger.last=@{state='LAUNCH_RESERVED';time=(Stamp);mode=$workMode;
                   source_fingerprint=$before;independent_test_exit=$code;test_log=$qaLog}
    if($ciAuthor){
        if(!$ledger.ContainsKey('ci_author_history')){$ledger.ci_author_history=@()}
        $ledger.ci_author_history+=@{token=$before;native_launch=$num;worktree=$launchRepo;branch=$launchBranch;time=(Stamp)}
    }
    if($successorId){
        if(!$ledger.ContainsKey('successor_history')){$ledger.successor_history=@()}
        $ledger.successor_history+=@{id=$successorId;branch=$launchBranch;native_launch=$num;time=(Stamp)}
    }
    Persist $ledger
    New-Item -ItemType Directory -Path $dir|Out-Null
    @('HOST=YOGA6',('RUN='+$num),'MODEL=gpt-6.2-sol','EFFORT=xhigh',('MODE='+$workMode),
      ('COMBINED_LIFETIME_CHARGED='+($budget.lifetime+1)),('COMBINED_LOCAL_DAY_CHARGED='+($budget.daily+1)),
      ('SOURCE_FINGERPRINT='+$before),('SOURCE_BRANCH='+$launchBranch),('SUCCESSOR_TASK_ID='+$successorId),
      ('INDEPENDENT_TEST_EXIT='+$code),('TEST_LOG='+$qaLog),('START='+(Stamp)))|
      Set-Content -LiteralPath $receipt -Encoding UTF8
    $text=Get-Content -Raw -LiteralPath $prompt -Encoding UTF8
    # The permanent historical prompt refers to V8; this attested branch is
    # authoritative after any proven protected-merge rollover.
    $text+=([Environment]::NewLine+'ACTIVE VERIFIED BRANCH: '+$launchBranch+
            '. Supersedes historical branch names in the earlier prompt. Do not modify any prior merged branch.')
    if($ciAuthor){
        $text+=([Environment]::NewLine+'Repair only the verified Windows CI failure in this isolated worktree. '+
                 'Leave source edits uncommitted for independent Yoga6 testing. No GitHub writes or provider requests. '+
                 'GitHub evidence: '+(ConvertTo-Json $roll.failure -Compress -Depth 6))
    }
    if($transport){
        $text+=([Environment]::NewLine+
            'This is a DISTINCT recovery task after a confirmed Codex workspace-routing timeout. '+
            'Do NOT replay the failed prompt or reissue its external operations. '+
            'Preserve and inspect the previous session source diff and its failed tests. '+
            'Repair only independently observed failures; do not commit, merge, or change provider budgets.')
    }
    $text+=([Environment]::NewLine+'Host test result: '+$workMode+
            '. Inspect local test log '+$qaLog+' as evidence; do not treat tests as academic acceptance.')
    try {
        $priorErrorAction=$ErrorActionPreference
        $ErrorActionPreference='Continue'
        $text | & $runner exec -m gpt-6.2-sol -c 'model_reasoning_effort="xhigh"' -c 'approval_policy="never"' -s workspace-write --cd $launchRepo -o $last - *> $log
        $exit=$LASTEXITCODE
    } finally {$ErrorActionPreference=$priorErrorAction}
    Add-Content -LiteralPath $receipt -Value ('EXIT='+$exit)
    Add-Content -LiteralPath $receipt -Value ('END='+(Stamp))
    if(ProviderBlock $log){Refuse 'Current Codex run has an actual provider safety refusal; no further model launches' $log}
    $ledger=Read-State
    $ledger.last=@{state=$(if($exit -eq 0){'MODEL_COMPLETED'}else{'MODEL_FAILED_HOLD'});
                   time=(Stamp);mode=$workMode;source_fingerprint=$before;
                   independent_test_exit=$code;model_exit=$exit;log=$log}
    Persist $ledger
    Write-Output (ConvertTo-Json $ledger.last -Compress)
    if($exit -ne 0){exit 2}
}
try {
    try {$owns=$mutex.WaitOne(0)}catch [System.Threading.AbandonedMutexException]{$owns=$true}
    if(!$owns){Write-Output '{"state":"OTHER_OWNER_RUNNING"}';exit 0}
    if($env:COMPUTERNAME -cne 'YOGA6' -or
       [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne $expectedOwner){throw 'Physical owner mismatch'}
    do {
        Invoke-ContinuationCycle
        $OwnerConfirmedReset=$false
    } while($Mode -eq 'Run')
}
catch {
    $message=$_.Exception.Message
    Write-Output (ConvertTo-Json (Summary 'HELD' $message) -Compress)
    exit 2
}
finally {
    if($owns){$mutex.ReleaseMutex()}
    $mutex.Dispose()
}
