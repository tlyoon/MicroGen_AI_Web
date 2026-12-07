[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if($env:COMPUTERNAME -cne 'YOGA6'){throw 'YOGA6_ONLY'}
if([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-21-3136185603-1853341429-1595714501-1001'){throw 'WRONG_OWNER'}
$root='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\LongHorizonV7_20261201'
$guard=Join-Path $root 'Run-Yoga6LongHorizonV12-Guard.ps1'
$helper=Join-Path $root 'Yoga6ProtectedMergeAutoV1.py'
$integrator='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1\verified_git_integration_v1.py'
$state='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1\verified_integration_receipts_v1.json'
$repo='C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\longhorizon-outcome-dev-v7-20261201'
$python='C:\Users\User\miniforge3\python.exe'
$log=Join-Path $root 'v12_autonomous_scheduler.log'
# BEGIN_NATIVE_CAPTURE_V1
function Invoke-MicroGenNativeCapture {
  param([scriptblock]$Call)
  $priorPreference=$ErrorActionPreference
  try {
    # Windows PowerShell 5.1 converts redirected child stderr to ErrorRecord.
    # Parent Stop would abort BEFORE log/exit receipt, so scope Continue here.
    $ErrorActionPreference='Continue'
    $messages=@(& $Call 2>&1)
    $exitCode=$LASTEXITCODE
  }finally{
    $ErrorActionPreference=$priorPreference
  }
  [pscustomobject]@{
    Lines=@($messages | ForEach-Object { [string]$_ })
    Exit=[int]$exitCode
  }
}
# END_NATIVE_CAPTURE_V1
$reconciledMain=$env:MICROGEN_YOGA6_RECONCILED_MAIN
if($reconciledMain -cnotmatch '\A[0-9a-f]{40}\z'){throw 'PROTECTED_NATIVE_BOOTSTRAP_REQUIRED'}
$checkout=Invoke-MicroGenNativeCapture { & git -C $repo rev-parse HEAD }
if($checkout.Exit -ne 0 -or ($checkout.Lines -join '') -cne $reconciledMain){
  throw 'OWNER_SOURCE_MOVED_AFTER_NATIVE_RECONCILIATION'
}
# Repository-wide v7.1+ universal code-integration contract applies to Yoga6
# as well as Dell/HP/other authorized Windows developer sessions.
# Do not dispatch/merge/start a successor from an unverified policy checkout.
if(!(Test-Path -LiteralPath (Join-Path $repo 'AGENTS.md') -PathType Leaf)){
  throw 'UNIVERSAL_DEVELOPMENT_CONTRACT_MISSING'
}
Push-Location -LiteralPath $repo
try {
  $policyProof=@(& $python -B -m selenium_pipeline.development_universal_integration_contract_v1 --check --repo $repo 2>&1)
  if($LASTEXITCODE -ne 0 -or ($policyProof -join '') -notmatch 'UNIVERSAL_CONTRACT_VERIFIED'){
    throw 'UNIVERSAL_DEVELOPMENT_CONTRACT_UNVERIFIED'
  }
}finally {Pop-Location}
foreach($pair in @(
  @($guard,'2BE3D984EC826829D80BF77465078CFEC590010D39C639D597E7706A16F615CA'),
  @($helper,'CCD03419AD63867944FA0264A4EA7AB784A2CF87A166611F035FBF6BC2AEEA75'),
  @($integrator,'F492935EC6EF3C329BB59E5642E737899A34C578C32FC3B08C62D702DDD0F28E')
)){
  if(!(Test-Path -LiteralPath $pair[0] -PathType Leaf) -or (Get-FileHash -LiteralPath $pair[0] -Algorithm SHA256).Hash -cne $pair[1]){
    throw 'OWNER_PINNED_V12_PACKAGE_CHANGED'
  }
}
# Task Scheduler has no WorkingDirectory. Repo module invocations must resolve
# even when Windows starts this script in C:\Windows\System32.
Push-Location -LiteralPath $repo
$mutex=New-Object System.Threading.Mutex($false,'Local\MicroGenAIWebYoga6AutonomousV12')
$owned=$false
try{
  try{$owned=$mutex.WaitOne(0)}catch [System.Threading.AbandonedMutexException]{$owned=$true}
  if(!$owned){Write-Output '{"status":"OTHER_CONTROLLER_RUNNING"}';exit 0}
  Add-Content -LiteralPath $log -Value ('START '+(Get-Date -Format o)) -Encoding UTF8
  $mergeWitness=Invoke-MicroGenNativeCapture { & $python -B -I $helper --repo $repo --state $state --integrator $integrator }
  $merge=@($mergeWitness.Lines)
  $mergeExit=$mergeWitness.Exit
  Add-Content -LiteralPath $log -Value (('MERGE rc='+$mergeExit+' ')+($merge -join ' ')) -Encoding UTF8
  if($mergeExit -ne 0 -or ($merge -join ' ') -match '"status"\s*:\s*"CI_SERVICE_UNAVAILABLE"'){
    Write-Output '{"status":"HELD","reason":"PROTECTED_INTEGRATION_UNAVAILABLE","action":"Check the merge log and allow the next scheduled cycle to re-observe the original state."}'
    exit 2
  }
  # The repo-wide PR inventory and contract verification must precede
  # another Codex or Selenium coding attempt on this native PC.
  # Behind/eligible PRs are reconciled through expected-head protected GitHub
  # update-branch, never by force-push or bypassing exact-head Windows CI.
  $resumeWitness=Invoke-MicroGenNativeCapture { & $python -B -m selenium_pipeline.development_session_bootstrap_v2 --check --repo $repo --state-dir $root --owner-state (Join-Path $root 'automatic_continuation_v1.json') --shared-state-dir 'G:\My Drive\Projects\working_codes\MicroGen_AI_Web_Development_Handoff_v2' --apply-pr-refresh }
  $resume=@($resumeWitness.Lines)
  $resumeExit=$resumeWitness.Exit
  if($resumeExit -ne 0){
    Add-Content -LiteralPath $log -Value ('UNIVERSAL_SESSION_BOOTSTRAP_HELD '+($resume -join ' ')) -Encoding UTF8
    Write-Output '{"status":"HELD","reason":"UNIVERSAL_SESSION_BOOTSTRAP_UNVERIFIED","action":"Check the bootstrap witness and allow the next scheduled cycle to retry discovery."}'
    exit 2
  }
  # Evidence-only anti-Zeno analysis of the ORIGINAL native owner record.
  # Repeated known transport holds stage a distinct engineering root cause;
  # no model request, code promotion or protected GitHub bypass is permitted.
  $zenoWitness=Invoke-MicroGenNativeCapture { & $python -B -m selenium_pipeline.development_zeno_governor_v1 --owner-observe --repo $repo --owner-ledger (Join-Path $root 'automatic_continuation_v1.json') --state-dir $root }
  $zeno=@($zenoWitness.Lines)
  $zenoExit=$zenoWitness.Exit
  Add-Content -LiteralPath $log -Value ('ZENO_GOVERNOR rc='+$zenoExit+' '+($zeno -join ' ')) -Encoding UTF8
  if($zenoExit -ne 0){throw 'ZENO_RECOVERY_EVIDENCE_HELD'}
  # The pinned guard delegates a certified settlement to the reviewed Codex selector.
  $continuationWitness=Invoke-MicroGenNativeCapture { & powershell.exe -NoProfile -NonInteractive -File $guard }
  $continuation=@($continuationWitness.Lines)
  $continuationExit=$continuationWitness.Exit
  Add-Content -LiteralPath $log -Value (('CONTINUATION rc='+$continuationExit+' ')+($continuation -join ' ')) -Encoding UTF8
  Write-Output (('MERGE='+($merge -join ' '))+' CONTINUATION='+($continuation -join ' '))
  if($continuationExit -ne 0){exit $continuationExit}
}finally{
  if($owned){$mutex.ReleaseMutex()}
  $mutex.Dispose()
  Pop-Location
}
