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
  @($guard,'8DC62AFDB1DB694F77F552B919C2F9B6975FD53793FC8425E3465C0B39FDE7AD'),
  @($helper,'100867BEE837C01DEFFFD0F0F91DE5CC0D0F8D1315C3B26034F4DEECC0BE6BF3'),
  @($integrator,'B103E8C7479A9BD9D9336333AF2E9CA08630D0CB7687EC2109F848C08F3DF5CC')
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
  # BEGIN_V12_EVIDENCE_CYCLE
  $witness=Invoke-MicroGenNativeCapture { & $python -B -m selenium_pipeline.development_yoga6_controller_v12 }
  Add-Content -LiteralPath $log -Value ('EVIDENCE_CYCLE rc='+$witness.Exit+' '+($witness.Lines -join ' ')) -Encoding UTF8
  Write-Output $witness.Lines
  if($witness.Exit -ne 0){exit $witness.Exit}
  # END_V12_EVIDENCE_CYCLE
}finally{
  if($owned){$mutex.ReleaseMutex()}
  $mutex.Dispose()
  Pop-Location
}
