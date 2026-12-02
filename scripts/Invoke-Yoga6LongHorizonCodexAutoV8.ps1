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
$runner='C:\Users\User\AppData\Roaming\npm\codex.cmd'
$python='C:\Users\User\miniforge3\python.exe'
$integrationRoot='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1'
$integrator=Join-Path $integrationRoot 'verified_git_integration_v1.py'
$integrationTest=Join-Path $integrationRoot 'test_verified_git_integration_v1.py'
$integrationState=Join-Path $integrationRoot 'verified_integration_receipts_v1.json'
$integratorHash='8D5FBDB1DE8440D891616A8D8841D3791333194FE122A085B42D1A36F7426BC4'
$integrationTestHash='1E9152ABEE98D6BE5C03D514E29BFC27BC3360D991ECD9F1BE17A024E5C3BC38'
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
function Refuse([string]$reason,[string]$providerSafetyLog) {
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
    $current=@{launches=[int]$j.launches;day=[string]$j.day;per_day=[int]$j.per_day;last_fingerprint=[string]$j.last_fingerprint;last=$j.last}
    if($j.PSObject.Properties.Name -contains 'test'){ $current.test=$j.test }
    if($j.PSObject.Properties.Name -contains 'quota'){ $current.quota=$j.quota }
    if($j.PSObject.Properties.Name -contains 'quota_history'){ $current.quota_history=@($j.quota_history) }
    if($j.PSObject.Properties.Name -contains 'owner_reset_retry'){ $current.owner_reset_retry=$j.owner_reset_retry }
    if($j.PSObject.Properties.Name -contains 'safety_stop'){ $current.safety_stop=$j.safety_stop }
    return $current
}
function LogExit([string]$path) {
    if(!(Test-Path $path)){throw 'Missing prior Codex launch receipt'}
    $content=Get-Content -LiteralPath $path
    $last=@($content|Where-Object {$_ -match '^EXIT=-?[0-9]+$'})
    if($last.Count -ne 1){throw 'Prior Codex outcome uncertain; never replay'}
    return [int]($last[0].Split('=')[1])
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
        $_.Name -eq 'codex.exe' -and $_.CommandLine -match 'longhorizon-outcome-dev-v7-20261201'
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
    if($ledger.launches -gt 0){
        $previous=Join-Path $root ('auto_'+$ledger.launches+'\launch_receipt.txt')
        $previousLog=Join-Path $root ('auto_'+$ledger.launches+'\codex_output.log')
        if(ProviderBlock $previousLog){
            Refuse 'Previous Codex run has an actual provider safety refusal; no further model launches' $previousLog
        }
        $priorExit=LogExit $previous
        if($priorExit -ne 0) {
            $quota=QuotaReset $previousLog $previous
            if($null -eq $quota){Refuse 'Previous Codex run failed for an unclassified reason; no automatic retry'}
        }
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
    $rollOutput=@(& $python -B -I $integrator --mode continue --repo $repo --state $integrationState)
    if($LASTEXITCODE -ne 0){Refuse ('Protected successor verification failed: '+($rollOutput -join ' '))}
    try {$roll=(($rollOutput -join [Environment]::NewLine)|ConvertFrom-Json -ErrorAction Stop)}
    catch {Refuse 'Unparseable protected successor controller evidence'}
    if($roll.status -notin @('PENDING_SOURCE_TEST','AWAITING_PROTECTED_MERGE',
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
        $wait=Summary 'AWAITING_PROTECTED_MERGE' ('Original verified draft is under protected review on '+$branch)
        if($ledger.last.state -ne $wait.state -or $ledger.last.note -ne $wait.note) {
            $ledger.last=$wait
            Persist $ledger
        }
        $wait|ConvertTo-Json -Compress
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
    $testPaths=@(
      'tests/test_development_academic_handoff_v6.py',
      'tests/test_development_outcome_engine_v6.py',
      'tests/test_development_outcome_router_v5.py',
      'tests/test_development_yoga6_longhorizon_v7.py',
      'tests/test_development_persistent_selenium_author_v1.py',
      'tests/test_development_continuity_executor_v71.py',
      'tests/test_development_continuity_daemon_v71.py'
    )
    $new=@(Get-ChildItem (Join-Path $repo 'tests') -Filter 'test_yoga6_v7_*.py' -File|Sort-Object Name)
    if($new.Count -eq 0){Refuse 'No new V7 fault/regression tests exist'}
    foreach($test in $new){$testPaths+=('tests/'+$test.Name)}
    foreach($test in $testPaths){if(!(Test-Path (Join-Path $repo $test))){Refuse ('Required test missing: '+$test)}}
    # A test reservation survives a model/runtime crash; never overwrite the
    # first attempt or guess its outcome. Reuse only a completed, SHA-verified
    # test log bound to exactly the same source fingerprint and test set.
    $num=[int]$ledger.launches+1
    $tag=([string]$num+'_'+$before.Substring(0,12))
    $testsRoot=Join-Path 'C:\Users\User' ('v7a_'+$tag)
    $qaLog=Join-Path $root ('auto_test_'+$tag+'.log')
    $pathsBytes=[Text.Encoding]::UTF8.GetBytes(($testPaths -join '|'))
    $hasher=[System.Security.Cryptography.SHA256]::Create()
    try {$pathsHash=[BitConverter]::ToString($hasher.ComputeHash($pathsBytes)).Replace('-','')} finally {$hasher.Dispose()}
    $reused=$false
    if($ledger.ContainsKey('test') -and $null -ne $ledger.test -and $ledger.test.source_fingerprint -eq $before) {
        if($ledger.test.stage -ne 'COMPLETE') {
            Refuse 'Previous testing was reserved but its result is uncertain; original test evidence requires reconciliation'
        }
        if($gitSourceFingerprint -and ($ledger.test.PSObject.Properties.Name -notcontains 'git_source_fingerprint' -or
           $ledger.test.git_source_fingerprint -cne $gitSourceFingerprint)) {
            Refuse 'Completed test evidence lacks the exact integration source fingerprint'
        }
        if($ledger.test.test_root -cne $testsRoot -or $ledger.test.test_log -cne $qaLog -or
           $ledger.test.test_paths_sha256 -cne $pathsHash -or !(Test-Path $qaLog -PathType Leaf) -or
           $ledger.test.log_sha256 -cne (Get-FileHash $qaLog -Algorithm SHA256).Hash) {
            Refuse 'Pinned completed test evidence no longer matches source or test set'
        }
        $code=[int]$ledger.test.exit_code
        $reused=$true
    }
    if(!$reused) {
        if(Test-Path $testsRoot){Refuse 'A prior test directory exists without an attested completed test result'}
        if(Test-Path $qaLog){Refuse 'A prior test log exists without an attested completed test result'}
        $ledger.test=@{stage='RESERVED';source_fingerprint=$before;test_root=$testsRoot;test_log=$qaLog;
                       git_source_fingerprint=$gitSourceFingerprint;test_paths_sha256=$pathsHash;time=(Stamp)}
        Persist $ledger
        Push-Location -LiteralPath $repo
        try {
            & $python -B -E -s -m pytest -q -o addopts= --disable-plugin-autoload -p no:cacheprovider --basetemp $testsRoot @testPaths *> $qaLog
            $code=$LASTEXITCODE
        } finally {Pop-Location}
        if((Fingerprint) -cne $before){Refuse 'Source changed while host independently tested it'}
        if(!(Test-Path -LiteralPath $qaLog -PathType Leaf)){Refuse 'Independent test log missing after execution'}
        $ledger=Read-State
        $ledger.test=@{stage='COMPLETE';source_fingerprint=$before;test_root=$testsRoot;test_log=$qaLog;
                       git_source_fingerprint=$gitSourceFingerprint;test_paths_sha256=$pathsHash;exit_code=[int]$code;
                       log_sha256=(Get-FileHash $qaLog -Algorithm SHA256).Hash;time=(Stamp)}
        Persist $ledger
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
    $today=Get-Date -Format yyyy-MM-dd
    if($ledger.day -ne $today){$ledger.day=$today;$ledger.per_day=0}
    if($ledger.launches -ge $maxTotal) {
        $reason='Finite lifetime model launch budget exhausted'
        if($ledger.last.state -ne 'BUDGET_EXHAUSTED' -or $ledger.last.note -ne $reason){
            $ledger.last=Summary 'BUDGET_EXHAUSTED' $reason
            Persist $ledger
        }
        (Summary 'BUDGET_EXHAUSTED' $reason)|ConvertTo-Json -Compress
        exit 0
    }
    if($ledger.per_day -ge $maxPerDay) {
        $reason='Daily model launch budget exhausted; no model launch permitted until next local date'
        if($ledger.last.state -ne 'DAILY_BUDGET_WAIT' -or $ledger.last.note -ne $reason){
            $ledger.last=Summary 'DAILY_BUDGET_WAIT' $reason
            Persist $ledger
        }
        (Summary 'DAILY_BUDGET_WAIT' $reason)|ConvertTo-Json -Compress
        exit 0
    }
    # A failing test permits one bounded engineering-repair session; never admit it as a pass.
    $workMode=if($code -eq 0){'NEXT_VERIFIED_MILESTONE'}else{'RECOVER_ACTUAL_WINDOWS_TEST_FAILURE'}
    $num=$ledger.launches+1
    $dir=Join-Path $root ('auto_'+$num)
    if(Test-Path $dir){Refuse 'Auto model output directory already exists'}
    New-Item -ItemType Directory -Path $dir|Out-Null
    $receipt=Join-Path $dir 'launch_receipt.txt'
    $log=Join-Path $dir 'codex_output.log'
    $last=Join-Path $dir 'last_message.md'
    $ledger.launches=$num
    $ledger.per_day=[int]$ledger.per_day+1
    $ledger.last_fingerprint=$before
    $ledger.last=@{state='LAUNCH_RESERVED';time=(Stamp);mode=$workMode;
                   source_fingerprint=$before;independent_test_exit=$code;test_log=$qaLog}
    Persist $ledger
    @('HOST=YOGA6','RUN='+$num,'MODEL=gpt-6.2-sol','EFFORT=xhigh','MODE='+$workMode,
      'SOURCE_FINGERPRINT='+$before,'SOURCE_BRANCH='+$branch,
      'INDEPENDENT_TEST_EXIT='+$code,'TEST_LOG='+$qaLog,'START='+(Stamp))|
      Set-Content -LiteralPath $receipt -Encoding UTF8
    $text=Get-Content -Raw -LiteralPath $prompt -Encoding UTF8
    # The permanent historical prompt refers to V8; this attested branch is
    # authoritative after any proven protected-merge rollover.
    $text+=([Environment]::NewLine+'ACTIVE VERIFIED BRANCH: '+$branch+
            '. Supersedes historical branch names in the earlier prompt. Do not modify any prior merged branch.')
    $text+=([Environment]::NewLine+'Host test result: '+$workMode+
            '. Inspect local test log '+$qaLog+' as evidence; do not treat tests as academic acceptance.')
    $ErrorActionPreference='Continue'
    $text | & $runner exec -m gpt-6.2-sol -c 'model_reasoning_effort="xhigh"' -c 'approval_policy="never"' -s workspace-write --cd $repo -o $last - *> $log
    $exit=$LASTEXITCODE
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
       [Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne $expectedOwner){Refuse 'Physical owner mismatch'}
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
