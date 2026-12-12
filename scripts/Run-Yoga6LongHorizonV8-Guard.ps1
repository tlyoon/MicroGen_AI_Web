# Stable, exact-hash native Task Scheduler entrypoint, YOGA6 ONLY.
# Owner SID and exact SHA-256 byte pins guard this scheduled task.
# Authenticode activation requires separate certificate provisioning and task migration.
$ErrorActionPreference='Stop'
if($env:COMPUTERNAME -cne 'YOGA6'){throw 'YOGA6_ONLY'}
if([Security.Principal.WindowsIdentity]::GetCurrent().User.Value -cne 'S-1-5-21-3136185603-1853341429-1595714501-1001'){throw 'WRONG_OWNER'}
$root='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\LongHorizonV7_20261201'
$runner=Join-Path $root 'Invoke-Yoga6LongHorizonCodexAutoV7.ps1'
$prompt=Join-Path $root 'CODEX_V7_CONTINUE_PROMPT.txt'
if(!(Test-Path -LiteralPath $runner -PathType Leaf) -or !(Test-Path -LiteralPath $prompt -PathType Leaf)){throw 'APPROVED_RUNNER_MISSING'}
if((Get-FileHash -LiteralPath $runner -Algorithm SHA256).Hash -cne 'B4A9DD45B67F45DFACCC50F10EC72C475A883BC349F58B5E4A2AEFF9453795F2'){throw 'APPROVED_RUNNER_BYTES_CHANGED'}
if((Get-FileHash -LiteralPath $prompt -Algorithm SHA256).Hash -cne 'F52EB8E986DF905E96A1236B5181F9181DEB95664864495BB6AE78C71049B2EE'){throw 'CONTINUATION_PROMPT_CHANGED'}
# Independent GitHub integration controller and tests are pinned too.
$integratorRoot='C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3\VerifiedGitIntegrationV1'
$integrator=Join-Path $integratorRoot 'verified_git_integration_v1.py'
$integrationTest=Join-Path $integratorRoot 'test_verified_git_integration_v1.py'
if(!(Test-Path -LiteralPath $integrator -PathType Leaf) -or
   !(Test-Path -LiteralPath $integrationTest -PathType Leaf) -or
   (Get-FileHash -LiteralPath $integrator -Algorithm SHA256).Hash -cne 'C8775E6B78EC5E65DE4DA1F658657520C92FE5420A9EECEFA69DF9D1663F2088' -or
   (Get-FileHash -LiteralPath $integrationTest -Algorithm SHA256).Hash -cne 'A2DD8D970F0931220C0A309AD0361760298FF3F7B105AD1432D30A5A71F456BD') {throw 'INTEGRATION_PACKAGE_CHANGED'}
& $runner -Mode Run
if(!$?){throw 'Bounded long-horizon controller returned failure'}
