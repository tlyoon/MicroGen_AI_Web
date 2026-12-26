<#
.SYNOPSIS
Windows Task Scheduler manager and launcher for the detached MAW Python finish
worker and the provider-free Antigravity campaign auto-resume supervisor.

No Administrator privileges are required. Both tasks invoke
.\scripts\Launch-MicroGen.ps1 so the portable microgen_ai environment is
resolved automatically on any Windows PC.

.EXAMPLE
.\scripts\Watch-MicroGenCampaign.ps1 -Action InstallTask -CampaignId "serway22" -SourceRoot "G:\My Drive\Serway\Serway_22_27" -Chapters "22-27"

.EXAMPLE
.\scripts\Watch-MicroGenCampaign.ps1 -Action Status -CampaignId "serway22"

.EXAMPLE
.\scripts\Watch-MicroGenCampaign.ps1 -Action UninstallTask -CampaignId "serway22"
#>
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("InstallTask", "UninstallTask", "Tick", "Status", "StartFinishWorker")]
    [string]$Action,
    [string]$CampaignId = "default",
    [string]$CampaignFile = "",
    [int]$IntervalMinutes = 10,
    [int]$FinishWorkerIntervalMinutes = 5,
    [string]$SourceRoot = "",
    [string]$Chapters = "",
    [string]$Skip = "",
    [switch]$ReleaseOnQuota
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Launcher = Join-Path $PSScriptRoot "Launch-MicroGen.ps1"
$Slug = ($CampaignId -replace "[^A-Za-z0-9]+", "_").Trim("_")
if (-not $Slug) { $Slug = "default" }

$FinishTaskName = "MicroGen-FinishWorker-$Slug"
$SupervisorTaskName = "MicroGen-CampaignSupervisor-$Slug"

if (-not $CampaignFile) {
    $CampaignFile = Join-Path $env:LOCALAPPDATA "Microvid\work\campaigns\$Slug.campaign.json"
}

switch ($Action) {
    "StartFinishWorker" {
        & $Launcher -Module "selenium_pipeline.hybrid_finish_worker" -Arguments @("spawn")
        exit $LASTEXITCODE
    }
    "Tick" {
        & $Launcher -Module "selenium_pipeline.antigravity_campaign_supervisor" -Arguments @("tick", "--campaign-file", $CampaignFile)
        exit $LASTEXITCODE
    }
    "Status" {
        & $Launcher -Module "selenium_pipeline.antigravity_campaign_supervisor" -Arguments @("status", "--campaign-file", $CampaignFile)
        exit $LASTEXITCODE
    }
    "InstallTask" {
        if ($SourceRoot) {
            $initArgs = @("init", "--campaign-id", $CampaignId, "--campaign-file", $CampaignFile, "--source-root", $SourceRoot)
            if ($Chapters) { $initArgs += @("--chapters", $Chapters) }
            if ($Skip) { $initArgs += @("--skip", $Skip) }
            if ($ReleaseOnQuota) { $initArgs += "--release-on-quota" }
            & $Launcher -Module "selenium_pipeline.antigravity_campaign_supervisor" -Arguments $initArgs
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } elseif (-not (Test-Path $CampaignFile)) {
            throw "Campaign file not found ($CampaignFile). Provide -SourceRoot to initialize it first."
        }

        $CampaignDir = Split-Path -Parent $CampaignFile
        if (-not (Test-Path $CampaignDir)) { New-Item -ItemType Directory -Path $CampaignDir -Force | Out-Null }

        # Keep schtasks /TR well below Windows' 261-character limit via tiny wrapper scripts,
        # and launch through windowless wscript.exe VBScript shims (SW_HIDE = 0) so no console flashes.
        $FinishWrapper = Join-Path $CampaignDir "fw_$Slug.ps1"
        $SupervisorWrapper = Join-Path $CampaignDir "sup_$Slug.ps1"
        $EscWatch = $PSCommandPath.Replace("'", "''")
        $EscCampaignId = $CampaignId.Replace("'", "''")
        $EscCampaignFile = $CampaignFile.Replace("'", "''")
        Set-Content -Path $FinishWrapper -Encoding UTF8 -Value "& '$EscWatch' -Action StartFinishWorker -CampaignId '$EscCampaignId'"
        Set-Content -Path $SupervisorWrapper -Encoding UTF8 -Value "& '$EscWatch' -Action Tick -CampaignId '$EscCampaignId' -CampaignFile '$EscCampaignFile'"

        $FinishVbs = Join-Path $CampaignDir "fw_$Slug.vbs"
        $SupervisorVbs = Join-Path $CampaignDir "sup_$Slug.vbs"
        $VbsTemplate = 'CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File ""{0}""", 0, True'
        Set-Content -Path $FinishVbs -Encoding Unicode -Value ($VbsTemplate -f $FinishWrapper.Replace('"', '""'))
        Set-Content -Path $SupervisorVbs -Encoding Unicode -Value ($VbsTemplate -f $SupervisorWrapper.Replace('"', '""'))

        $FinishCmd = "wscript.exe //B //NoLogo `"$FinishVbs`""
        $SupervisorCmd = "wscript.exe //B //NoLogo `"$SupervisorVbs`""

        & schtasks.exe /Create /F /SC MINUTE /MO $FinishWorkerIntervalMinutes /TN $FinishTaskName /TR $FinishCmd
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

        & schtasks.exe /Create /F /SC MINUTE /MO $IntervalMinutes /TN $SupervisorTaskName /TR $SupervisorCmd
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

        Write-Host "Installed scheduled tasks: $FinishTaskName (every ${FinishWorkerIntervalMinutes}m), $SupervisorTaskName (every ${IntervalMinutes}m)"
        exit 0
    }
    "UninstallTask" {
        & schtasks.exe /Delete /F /TN $FinishTaskName | Out-Null
        & schtasks.exe /Delete /F /TN $SupervisorTaskName | Out-Null
        $CampaignDir = Split-Path -Parent $CampaignFile
        foreach ($w in @("fw_$Slug.ps1", "sup_$Slug.ps1", "fw_$Slug.vbs", "sup_$Slug.vbs")) {
            $wp = Join-Path $CampaignDir $w
            if (Test-Path $wp) { Remove-Item -Path $wp -Force -ErrorAction SilentlyContinue }
        }
        Write-Host "Removed scheduled tasks: $FinishTaskName, $SupervisorTaskName"
        exit 0
    }
}
