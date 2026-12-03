[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if($env:COMPUTERNAME -cne 'YOGA6'){throw 'YOGA6_ONLY'}
if([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-21-3136185603-1853341429-1595714501-1001'){
  throw 'OWNER_IDENTITY_CHANGED'
}
$root='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\V12DriftRecovery_20261203'
$script=Join-Path $root 'Finalize-V12-AfterProtectedMerge.py'
$expected='FE31CA28E5DA030A9790F1BC335A839FCE7230266012F22496171D19BB2C3252'
$python='C:\Users\User\miniforge3\python.exe'
$task='MicroGen_AI_Web_Yoga6_V12_Drift_PostMerge_AutoFix'
if(!(Test-Path -LiteralPath $script -PathType Leaf) -or
  (Get-FileHash -LiteralPath $script -Algorithm SHA256).Hash -cne $expected){
  throw 'SOURCE_PINNED_RECOVERY_CHANGED'
}
$log=Join-Path $root 'v12_finalize_monitor.log'
$mutex=New-Object System.Threading.Mutex($false,'Local\MicroGenYoga6V12DriftPostMergeV1')
$owned=$false
try{
  try{$owned=$mutex.WaitOne(0)}catch [System.Threading.AbandonedMutexException]{$owned=$true}
  if(!$owned){Write-Output '{"status":"OTHER_FINISHER_ACTIVE"}';exit 0}
  $out=@(& $python -B -I $script 2>&1)
  $rc=$LASTEXITCODE
  $msg=($out -join ' ')
  Add-Content -LiteralPath $log -Value (('AT='+(Get-Date -Format o)+' EXIT='+$rc+' '+$msg)) -Encoding UTF8
  Write-Output $msg
  if($rc -ne 0){exit 2}
  $v=$msg|ConvertFrom-Json
  if($v.status -eq 'RECONCILED_AND_RESTARTED'){
    Disable-ScheduledTask -TaskName $task|Out-Null
  }
} finally {
  if($owned){$mutex.ReleaseMutex()}
  $mutex.Dispose()
}
