[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$Sha256
)

if ($PSCmdlet.ShouldProcess('MicroGen_AI_Web_Yoga6_DEV_Supervisor_v1', 'Remove disabled dedicated task')) {
    & (Join-Path $PSScriptRoot 'Install-Yoga6DevSupervisor.ps1') -Mode Remove -Manifest $Manifest -Sha256 $Sha256
}
