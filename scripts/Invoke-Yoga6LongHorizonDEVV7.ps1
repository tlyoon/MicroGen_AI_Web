[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Manifest,
    [Parameter(Mandatory)][string]$ManifestSignature,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ManifestSha256,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$SignerCertificateSha256
)

$ErrorActionPreference = 'Stop'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($env:COMPUTERNAME -ine 'YOGA6') { throw 'Physical YOGA6 is required' }
$bios = Get-ItemProperty -LiteralPath 'HKLM:\HARDWARE\DESCRIPTION\System\BIOS'
if ($bios.SystemManufacturer -ine 'LENOVO' -or $bios.SystemFamily -notlike 'Yoga 6 *') {
    throw 'Lenovo Yoga 6 firmware identity required'
}

function Assert-LocalPath([string]$Path) {
    if ($Path -notmatch '^[A-Za-z]:\\' -or [IO.Path]::GetFullPath($Path) -ine $Path) {
        throw 'An absolute canonical local path is required'
    }
    $item = Get-Item -LiteralPath $Path
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Redirected DEV path' }
        if ($item -is [IO.FileInfo]) { $item = $item.Directory }
        else { $item = $item.Parent }
    }
}

function Get-CertificateSha256($Certificate) {
    $hash = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($hash.ComputeHash($Certificate.RawData))).Replace('-', '') }
    finally { $hash.Dispose() }
}

function Assert-Hash([string]$Path, [string]$Expected) {
    Assert-LocalPath $Path
    if ($Expected -notmatch '^[a-fA-F0-9]{64}$' -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash -ine $Expected) {
        throw ('Pinned DEV bytes changed: ' + [IO.Path]::GetFileName($Path))
    }
}

function Resolve-DevBranch($Spec) {
    if ($Spec.PSObject.Properties.Name -cnotcontains 'branch') {
        return 'work/yoga6-outcome-longhorizon-v7'
    }
    if ($Spec.branch -isnot [string] -or
        $Spec.branch -cnotmatch '\Awork/yoga6-outcome-longhorizon-v(?:[89]|[1-9][0-9]{1,2})\z') {
        throw 'Unsupported Yoga6 continuation branch'
    }
    return $Spec.branch
}

function Assert-DevCheckoutIndex([string]$Git, [string[]]$GitArguments) {
    # Local configuration is outside the signed Git tree. Read keys without
    # following includes before running any index or working-tree checks.
    $localKeys = & $Git @GitArguments config --local --no-includes --name-only --list
    if ($LASTEXITCODE -ne 0) { throw 'DEV Git checkout configuration requires review' }
    $worktreeKeys = @()
    if ($localKeys -icontains 'extensions.worktreeconfig') {
        $worktreeKeys = & $Git @GitArguments config --worktree --no-includes --name-only --list
        if ($LASTEXITCODE -ne 0) { throw 'DEV Git checkout configuration requires review' }
    }
    if (@((@($localKeys) + @($worktreeKeys)) | Where-Object {
        $_ -match '^(include\.|includeif\.|filter\.|core\.(worktree|fsmonitor|attributesfile|ignorestat|trustctime|checkstat)$)'
    }).Count) { throw 'DEV Git checkout configuration requires review' }
    $tracked = & $Git @GitArguments ls-files -v --full-name
    if ($LASTEXITCODE -ne 0 -or !$tracked -or @($tracked | Where-Object { $_ -cnotmatch '^H ' }).Count) {
        throw 'DEV Git index can hide checkout changes'
    }
    # Omitting exclude rules includes ignored files. Native execution may
    # read checkout modules and pytest configuration regardless of Git ignore rules.
    $untracked = & $Git @GitArguments ls-files --others --full-name -- `
        ':(icase,glob)**/*.py' ':(icase,glob)**/*.pyw' ':(icase,glob)**/*.pyd' `
        ':(icase,glob)**/*.dll' ':(icase,glob)**/*.pyc' `
        ':(exclude,icase,glob)**/__pycache__/*.cpython-*.pyc' `
        ':(icase,glob)**/pytest.ini' ':(icase,glob)**/.pytest.ini' `
        ':(icase,glob)**/pytest.toml' ':(icase,glob)**/.pytest.toml' `
        ':(icase,glob)**/pyproject.toml' ':(icase,glob)**/setup.cfg' ':(icase,glob)**/tox.ini'
    if ($LASTEXITCODE -ne 0 -or $untracked) { throw 'Untracked DEV executable inputs or Git check failed' }
}

$auth = Get-AuthenticodeSignature -LiteralPath $PSCommandPath
if ($auth.Status -ne 'Valid' -or (Get-CertificateSha256 $auth.SignerCertificate) -ine $SignerCertificateSha256) {
    throw 'Owner-approved Authenticode launcher signature required'
}
Assert-Hash $Manifest $ManifestSha256
Assert-LocalPath $ManifestSignature
if ((Get-Item -LiteralPath $Manifest).Length -gt 240000 -or
    (Get-Item -LiteralPath $ManifestSignature).Length -gt 64000) { throw 'Oversized DEV approval' }
Add-Type -AssemblyName System.Security
$manifestBytes = [IO.File]::ReadAllBytes($Manifest)
$sha = [Security.Cryptography.SHA256]::Create()
try { $observed = ([BitConverter]::ToString($sha.ComputeHash($manifestBytes))).Replace('-', '') }
finally { $sha.Dispose() }
if ($observed -ine $ManifestSha256) { throw 'DEV approval changed during intake' }
$cms = [Security.Cryptography.Pkcs.SignedCms]::new(
    [Security.Cryptography.Pkcs.ContentInfo]::new($manifestBytes), $true)
$cms.Decode([IO.File]::ReadAllBytes($ManifestSignature))
$cms.CheckSignature($true)
if ($cms.SignerInfos.Count -ne 1 -or
    (Get-CertificateSha256 $cms.SignerInfos[0].Certificate) -ine $SignerCertificateSha256) {
    throw 'Original detached owner approval signature required'
}
$spec = ([Text.Encoding]::UTF8.GetString($manifestBytes).TrimStart([char]0xFEFF) | ConvertFrom-Json)
$branch = Resolve-DevBranch $spec
$repo = Split-Path -Parent $PSScriptRoot
$runs = 'C:\Users\User\AppData\Local\BrilliantContentGenerator\runs'
if ($repo -ine $spec.repo -or $spec.owner_sid -cne $sid -or $spec.version -ne 7 -or
    $spec.head -cnotmatch '^[a-f0-9]{40}$' -or
    -not $repo.StartsWith($runs + '\', [StringComparison]::OrdinalIgnoreCase) -or
    -not ([string]$spec.state).StartsWith($runs + '\', [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Signed DEV owner, checkout or state scope differs'
}
Assert-LocalPath $repo
Assert-LocalPath (Split-Path -Parent $spec.state)
if (Test-Path -LiteralPath $spec.state) { Assert-LocalPath $spec.state }
Assert-Hash $PSCommandPath $spec.launcher_sha256
Assert-Hash $spec.git $spec.git_sha256
Assert-Hash $spec.python $spec.python_sha256
if ((Split-Path -Leaf $spec.git) -ine 'git.exe' -or (Split-Path -Leaf $spec.python) -ine 'python.exe') {
    throw 'Pinned Windows Git and Python executables are required'
}
$runtimeNames = @($spec.runtime.PSObject.Properties.Name)
foreach ($bootstrap in @('__init__.py', 'development_yoga6_longhorizon_v7.py', 'recovery_registry_v1.json')) {
    if ($runtimeNames -cnotcontains $bootstrap) { throw 'Signed DEV bootstrap pin is missing' }
}
foreach ($pin in $spec.runtime.PSObject.Properties) {
    if ($pin.Name -cnotmatch '^[a-z0-9_]+\.(py|json)$') { throw 'Unsupported runtime file path' }
    Assert-Hash (Join-Path $repo ('selenium_pipeline\' + $pin.Name)) $pin.Value
}
Assert-Hash (Join-Path $repo 'development_specs\yoga6_longhorizon_requirements_v7.json') $spec.requirements_sha256
$recoveryRegistry = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $repo 'selenium_pipeline\recovery_registry_v1.json') |
    ConvertFrom-Json
$indexGuard = @($recoveryRegistry.entries | Where-Object {
    $_.enabled -eq $true -and $_.match_type -ceq 'yoga6_dev_code_supervisor' -and
    $_.signature -ceq 'V7_NATIVE_GIT_INDEX_VISIBILITY' -and
    $_.mechanism -ceq 'CHECK_TRACKED_INDEX_VISIBILITY_BEFORE_NATIVE_EXECUTION'
})
if ($indexGuard.Count -ne 1) { throw 'Missing registered DEV Git index guard' }
$inputGuard = @($recoveryRegistry.entries | Where-Object {
    $_.enabled -eq $true -and $_.match_type -ceq 'yoga6_dev_code_supervisor' -and
    $_.signature -ceq 'V7_NATIVE_UNTRACKED_EXECUTABLE_INPUT' -and
    $_.mechanism -ceq 'CHECK_GIT_TRACKING_OF_NATIVE_EXECUTABLE_INPUTS'
})
if ($inputGuard.Count -ne 1) { throw 'Missing registered DEV executable input guard' }
$configGuard = @($recoveryRegistry.entries | Where-Object {
    $_.enabled -eq $true -and $_.match_type -ceq 'yoga6_dev_code_supervisor' -and
    $_.signature -ceq 'V7_NATIVE_GIT_LOCAL_CONFIGURATION' -and
    $_.mechanism -ceq 'ATTEST_GIT_CONFIGURATION_BEFORE_CHECKOUT_VERIFICATION'
})
if ($configGuard.Count -ne 1) { throw 'Missing registered DEV Git configuration guard' }

# A scheduled owner runs this script in its own limited process. Strip inherited
# Git/Python overrides and the offline fault injection variables before dispatch.
Get-ChildItem Env: | Where-Object Name -Match '^(GIT_|PYTHON|PYTEST_|MICROGEN_V7)' | ForEach-Object {
    Remove-Item -LiteralPath ('Env:' + $_.Name)
}
$env:PATH = (Split-Path -Parent $spec.git) + ';' + $env:PATH
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = 'NUL'
$env:GIT_TERMINAL_PROMPT = '0'
$env:GIT_NO_REPLACE_OBJECTS = '1'
$env:PYTHONNOUSERSITE = '1'
$gitArgs = @('-c', ('safe.directory=' + $repo.Replace('\','/')), '-C', $repo)
Assert-DevCheckoutIndex $spec.git $gitArgs
$actual = & $spec.git @gitArgs rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $actual -cne $spec.head) { throw 'Exact DEV HEAD required' }
$actual = & $spec.git @gitArgs symbolic-ref --short HEAD
if ($LASTEXITCODE -ne 0 -or $actual -cne $branch) { throw 'Exact signed Yoga6 development branch is required' }
$actual = & $spec.git @gitArgs status --porcelain=v1 --untracked-files=all --ignore-submodules=none
if ($LASTEXITCODE -ne 0 -or $actual -or (Test-Path -LiteralPath (Join-Path $repo 'git.exe'))) {
    throw 'Native DEV requires a clean approved candidate'
}
# Python owns the machine mutex for its whole dispatch lifetime, including
# when this launcher process exits before the controller does.
Push-Location -LiteralPath $repo
try {
    $env:PYTHONPYCACHEPREFIX = Join-Path $spec.state ('bytecode-' + [guid]::NewGuid().ToString('N'))
    $argsForWorker = @('-B', '-s', '-m', 'selenium_pipeline.development_yoga6_longhorizon_v7',
                       '--manifest', $Manifest, '--sha256', $ManifestSha256.ToLowerInvariant())
    & $spec.python @argsForWorker
    $workerExit = $LASTEXITCODE
    if ($workerExit -eq 3) { exit 0 }
    # Provider refusal uses exit 4. Keep it visible to the host scheduler.
    exit $workerExit
} finally { Pop-Location }
