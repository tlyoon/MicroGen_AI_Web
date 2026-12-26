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

        $PsExe = "powershell.exe"
        $FinishCmd = "`"$PsExe`" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action StartFinishWorker -CampaignId `"$CampaignId`""
        $SupervisorCmd = "`"$PsExe`" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Action Tick -CampaignId `"$CampaignId`" -CampaignFile `"$CampaignFile`""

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
        Write-Host "Removed scheduled tasks: $FinishTaskName, $SupervisorTaskName"
        exit 0
    }
}
