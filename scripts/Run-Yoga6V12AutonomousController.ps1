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
  @($guard,'A3DBC05B9B12522AD859DEEFBF4F054B0DA33AC2A37BD591F85357BABB1F4BE6'),
  @($helper,'CCD03419AD63867944FA0264A4EA7AB784A2CF87A166611F035FBF6BC2AEEA75'),
  @($integrator,'67B6F5E758B76A685C1A67B267CF6153FA8F33D0EC318237009FA45FB9E6FD6C')
)){
  if(!(Test-Path -LiteralPath $pair[0] -PathType Leaf) -or (Get-FileHash -LiteralPath $pair[0] -Algorithm SHA256).Hash -cne $pair[1]){
    throw 'OWNER_PINNED_V12_PACKAGE_CHANGED'
  }
}
$mutex=New-Object System.Threading.Mutex($false,'Local\MicroGenAIWebYoga6AutonomousV12')
$owned=$false
try{
  try{$owned=$mutex.WaitOne(0)}catch [System.Threading.AbandonedMutexException]{$owned=$true}
  if(!$owned){Write-Output '{"status":"OTHER_CONTROLLER_RUNNING"}';exit 0}
  Add-Content -LiteralPath $log -Value ('START '+(Get-Date -Format o)) -Encoding UTF8
  $merge=@(& $python -B -I $helper --repo $repo --state $state --integrator $integrator 2>&1)
  $mergeExit=$LASTEXITCODE
  Add-Content -LiteralPath $log -Value (('MERGE rc='+$mergeExit+' ')+($merge -join ' ')) -Encoding UTF8
  # Do not bypass a merge hold: the original, independently guarded controller
  # decides whether code authoring has an eligible task.
  $continuation=@(& powershell.exe -NoProfile -NonInteractive -File $guard 2>&1)
  $continuationExit=$LASTEXITCODE
  Add-Content -LiteralPath $log -Value (('CONTINUATION rc='+$continuationExit+' ')+($continuation -join ' ')) -Encoding UTF8
  Write-Output (('MERGE='+($merge -join ' '))+' CONTINUATION='+($continuation -join ' '))
  if($continuationExit -ne 0){exit $continuationExit}
}finally{
  if($owned){$mutex.ReleaseMutex()}
  $mutex.Dispose()
}
