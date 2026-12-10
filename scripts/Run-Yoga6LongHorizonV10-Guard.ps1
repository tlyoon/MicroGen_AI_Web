[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('\A[a-fA-F0-9]{64}\z')][string]$SignerCertificateSha256)

$ErrorActionPreference = 'Stop'
# Treat unavailable/denied signing inspection as an unsigned source.
# Never invoke the underlying bootstrap when the security provider is absent.
try {
    $signature = Get-AuthenticodeSignature -LiteralPath $PSCommandPath -ErrorAction Stop
} catch {
    throw 'OWNER_AUTHENTICODE_REQUIRED'
}
if ($signature.Status -ne 'Valid' -or $null -eq $signature.SignerCertificate) {
    throw 'OWNER_AUTHENTICODE_REQUIRED'
}
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $signer = [BitConverter]::ToString($sha.ComputeHash($signature.SignerCertificate.RawData)).Replace('-', '')
} finally { $sha.Dispose() }
if ($signer -ine $SignerCertificateSha256) { throw 'OWNER_SIGNER_CHANGED' }

$bootstrap = Join-Path $PSScriptRoot 'Run-Yoga6LongHorizonV8-Guard.ps1'
$expected = '117961851C837D91C82E13E88E001785E716EBE852D23DBCF4C3FA54FCA24F91'
if (!(Test-Path -LiteralPath $bootstrap -PathType Leaf) -or
    (Get-FileHash -LiteralPath $bootstrap -Algorithm SHA256).Hash -cne $expected) {
    throw 'SIGNED_CONTINUATION_PACKAGE_CHANGED'
}
& $bootstrap
if (!$?) { throw 'Signed continuation bootstrap returned failure' }
