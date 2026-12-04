"""Offline Windows tests for the installed V8 quota classifier.

Runs extracted PowerShell functions only. Never starts Codex or reads real quota.
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "Invoke-Yoga6LongHorizonCodexAutoV8.ps1"


def functions():
    text = SCRIPT.read_text(encoding="utf-8")
    return "function ProviderBlock(" + text.split("function ProviderBlock(", 1)[1].split("\ntry {", 1)[0]


def invoke(tmp_path, message, *, start="2026-12-01T23:20:13.0023962+08:00", split=False, safety=False):
    log = tmp_path / "provider.log"
    receipt = tmp_path / "launch_receipt.txt"
    log.write_text(message + "\n", encoding="utf-8")
    receipt.write_text(
        "HOST=YOGA6\nSTART=" + ("\n" if split else "") + start
        + "\nEXIT=1\nEND=2026-12-01T23:29:13.0708032+08:00\n", encoding="utf-8"
    )
    code = (
        "$ErrorActionPreference='Stop'\n"
        # GitHub's isolated PowerShell test host may not load Get-FileHash.
        # Keep the production function unchanged; provide the same SHA256
        # output with native .NET only inside the test harness.
        + "if(-not (Get-Command Get-FileHash -ErrorAction SilentlyContinue)) {\n"
        + "  function Get-FileHash {\n"
        + "    param([string]$LiteralPath,[string]$Algorithm='SHA256')\n"
        + "    if($Algorithm -ne 'SHA256'){throw 'Unexpected test hash algorithm'}\n"
        + "    $h=[Security.Cryptography.SHA256]::Create()\n"
        + "    try { $bytes=[IO.File]::ReadAllBytes($LiteralPath);"
        + "$digest=[BitConverter]::ToString($h.ComputeHash($bytes)).Replace('-','') }"
        + " finally {$h.Dispose()}\n"
        + "    [pscustomobject]@{Hash=$digest}\n"
        + "  }\n"
        + "}\n"
        + "$root=" + json.dumps(str(tmp_path)) + "\n"
        + functions() + "\n"
        + "$safety=ProviderBlock " + json.dumps(str(log)) + "\n"
        + "$quota=QuotaReset " + json.dumps(str(log)) + " " + json.dumps(str(receipt)) + "\n"
        + "if($null -eq $quota){'{\"found\":false,\"safety\":'+$safety.ToString().ToLowerInvariant()+'}'}"
        + "else{[pscustomobject]@{found=$true;safety=$safety;reset=$quota.retry_after.ToString('o');"
        + "sha=$quota.model_log_sha256;receipt_sha=$quota.model_receipt_sha256}|ConvertTo-Json -Compress}\n"
    )
    # The extracted native controller can exceed Windows' command-line limit.
    driver = tmp_path / "provider-quota.ps1"
    driver.write_text(code, encoding="utf-8-sig")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(driver)],
        capture_output=True, text=True, timeout=30,
    )
    return result


def parsed(result):
    assert result.returncode == 0, (result.stdout, result.stderr)
    return json.loads(result.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
@pytest.mark.parametrize("day_label", ["7th", "7"])
@pytest.mark.parametrize("split_receipt", [False, True])
def test_actual_provider_dated_reset_and_original_receipt(tmp_path, day_label, split_receipt):
    message = ("ERROR: You've hit your usage limit. Upgrade to Pro, "
               f"visit settings/usage to purchase more credits or try again at Dec {day_label}, 2026 10:36 AM.")
    observed = parsed(invoke(tmp_path, message, split=split_receipt))
    assert observed["found"] is True
    assert observed["safety"] is False
    assert observed["reset"].startswith("2026-12-07T10:36:00")
    assert len(observed["sha"]) == 64 and len(observed["receipt_sha"]) == 64


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_legacy_time_only_reset_does_not_forget_previous_receipt(tmp_path):
    observed = parsed(invoke(
        tmp_path, "ERROR: You've hit your usage limit; try again at 12:26 PM.",
        start="2026-12-01T10:16:15.1410255+08:00",
    ))
    assert observed["reset"].startswith("2026-12-01T12:26:00")


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_unclassified_failure_does_not_get_silently_retried(tmp_path):
    observed = parsed(invoke(tmp_path, "ERROR: Unclassified host failure"))
    assert observed["found"] is False


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_dated_reset_before_original_start_is_rejected(tmp_path):
    result = invoke(tmp_path,
        "ERROR: You've hit your usage limit; try again at Nov 30th, 2026 10:36 AM.")
    assert result.returncode != 0
    assert "not after original model request" in result.stderr


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_safety_refusal_remains_a_separate_terminal_class(tmp_path):
    observed = parsed(invoke(tmp_path, "ERROR: This content was flagged for possible cybersecurity risk"))
    assert observed["safety"] is True
    assert observed["found"] is False


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_native_provider_safety_stop_survives_log_rotation_and_restart(tmp_path):
    import hashlib

    original_log = tmp_path / "initial.log"
    original_log.write_text("ERROR: This content was flagged for possible cybersecurity risk\n", encoding="utf-8")
    refusal_sha = hashlib.sha256(original_log.read_bytes()).hexdigest().upper()
    (tmp_path / "initial.txt").write_text("EXIT=0\n", encoding="utf-8")
    driver = tmp_path / "safety-stop.ps1"
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("function Stamp")
    end = text.index("\ntry {", start)
    driver.write_text(r"""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=$PSScriptRoot
$repo=$root
$prompt=$PSCommandPath
$statePath=Join-Path $root 'ledger.json'
$initial=Join-Path $root 'initial.txt'
$initialLog=Join-Path $root 'initial.log'
$integrator=$PSCommandPath
# Keep the isolated CI test independent of optional PowerShell cmdlet autoload.
# This is test-fixture-only; real SHA256 byte hashing is still performed.
function Get-FileHash {
    param([Parameter(Mandatory)][string]$LiteralPath, [string]$Algorithm='SHA256')
    if($Algorithm -cne 'SHA256'){throw 'Unsupported hash algorithm in test fixture'}
    $hasher=[Security.Cryptography.SHA256]::Create()
    try {
        $bytes=[IO.File]::ReadAllBytes($LiteralPath)
        $digest=[BitConverter]::ToString($hasher.ComputeHash($bytes)).Replace('-','')
        return [pscustomobject]@{Hash=$digest}
    } finally { $hasher.Dispose() }
}
$integratorHash=(Get-FileHash -LiteralPath $integrator).Hash
$integrationState=$statePath
$python='Invoke-OfflineIntegrationProbe'
$Mode='Run'
$maxTotal=64
$OwnerConfirmedReset=$false
function Get-CimInstance {}
function Invoke-OfflineIntegrationProbe { [Console]::WriteLine('SOURCE_DISPATCH_REACHED'); exit 0 }
""" + text[start:end] + "\nInvoke-ContinuationCycle\n", encoding="utf-8")
    argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(driver)]
    first = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    assert first.returncode == 2, (first.stdout, first.stderr)
    original_log.write_text("A subsequent log rotation contains no refusal.\n", encoding="utf-8")
    second = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    assert second.returncode == 2, (second.stdout, second.stderr)
    assert "SOURCE_DISPATCH_REACHED" not in second.stdout
    state = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    assert state["safety_stop"]["log_sha256"] == refusal_sha
    assert state["safety_stop"]["launches"] == state["launches"] == 0


def test_native_runner_checks_protected_mainline_branch_before_model_or_quota():
    text = SCRIPT.read_text(encoding="utf-8")
    assert text.count("--mode continue --repo") == 1
    assert text.index("--mode continue --repo") < text.index("$currentBranch=")
    assert "Unexpected protected successor controller outcome" in text
    assert "ACTIVE VERIFIED BRANCH:" in text
    assert "$maxPerDay=10" in text
    assert "$maxTotal=64" in text


def test_stored_runner_guard_pins_exact_source_and_integrator():
    import hashlib
    root = SCRIPT.resolve().parents[1]
    guard = (root / "scripts" / "Run-Yoga6LongHorizonV8-Guard.ps1").read_text(encoding="utf-8")
    integrator = root / "scripts" / "verified_git_integration_v1.py"
    for source in (SCRIPT, integrator):
        # Git for Windows may check out CRLF; source-pinned host bytes use LF.
        canonical = source.read_bytes().replace(b"\r\n", b"\n")
        digest = hashlib.sha256(canonical).hexdigest().upper()
        assert digest in guard, f"untrusted source: {source.name}"

def test_owner_confirmed_reset_one_distinct_session():
    """Original provider refusal persists; owner retry must reserve a fresh call."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "[switch]$OwnerConfirmedReset" in text
    assert "Owner reset permit only authorizes one manually initiated distinct session" in text
    assert "$ledger.launches -ne 9" in text
    assert "if($permit.for_launch -ne [int]$ledger.launches" in text
    assert "OWNER_EXPLICITLY_CONFIRMED_PROVIDER_RESET_20261202" in text
    assert "log_sha256=$quota.model_log_sha256" in text
    assert "receipt_sha256=$quota.model_receipt_sha256" in text
    assert "approved_at=(Stamp)" in text
    assert "if(!$oneShot)" in text
    assert "$ledger.launches=$num" in text
    assert text.index("if(!$oneShot)") < text.index("$ledger.launches=$num")
    assert "$maxPerDay=10" in text and "$maxTotal=64" in text


def test_native_guard_matches_exact_test_package():
    import hashlib
    root = SCRIPT.resolve().parents[1]
    guard = (root / "scripts" / "Run-Yoga6LongHorizonV8-Guard.ps1").read_text(encoding="utf-8")
    integrity_test = root / "tests" / "test_yoga6_v7_verified_git_integration.py"
    raw = integrity_test.read_bytes()
    variants = (raw, raw.replace(b"\r\n", b"\n"),
                raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert any(hashlib.sha256(v).hexdigest().upper() in guard for v in variants)


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
@pytest.mark.parametrize(("scenario", "state"), [
    ("Check", "READY_TO_ASSESS"),
    ("Active", "ACTIVE_CODEX"),
    ("Refusal", "HELD"),
    ("Uncertain", "HELD"),
    ("Ready", "SOURCE_CONTINUATION"),
    ("Draft", "AWAITING_PROTECTED_MERGE"),
])
def test_native_source_dispatch_waits_for_owner_and_provider_outcome(tmp_path, scenario, state):
    text = SCRIPT.read_text(encoding="utf-8")
    start = text.index("    if(!(Test-Path $repo -PathType Container)")
    end = text.index("    # Proven source integration", start)
    driver = tmp_path / "dispatch.ps1"
    driver.write_text("""param([string]$scenario)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$repo=$PSScriptRoot
$prompt=$PSCommandPath
$integrator=$PSCommandPath
$integrationState=$PSCommandPath
# GitHub's minimal PowerShell test host has no Get-FileHash cmdlet.
# Emulate its exact SHA256 contract ONLY within this isolated test driver.
if(-not (Get-Command Get-FileHash -ErrorAction SilentlyContinue)) {
    function Get-FileHash {
        param([string]$LiteralPath, [string]$Algorithm='SHA256')
        if($Algorithm -ne 'SHA256') { throw 'Unexpected test hash algorithm' }
        $hash=[Security.Cryptography.SHA256]::Create()
        try {
            $bytes=[IO.File]::ReadAllBytes($LiteralPath)
            $digest=[BitConverter]::ToString($hash.ComputeHash($bytes)).Replace('-','')
        } finally { $hash.Dispose() }
        [pscustomobject]@{Hash=$digest}
    }
}
$integratorHash=(Get-FileHash -LiteralPath $integrator -Algorithm SHA256).Hash
$root=$PSScriptRoot
$initial='initial'
$initialLog='initial.log'
$python='Invoke-OfflineIntegrationProbe'
$Mode=if($scenario -eq 'Check'){'Check'}else{'Run'}
$OwnerConfirmedReset=$false
function Refuse($reason) { 'HELD'; exit 2 }
function Summary($name,$note) { @{state=$name} }
function ProviderBlock($path) { $scenario -eq 'Refusal' -and $path -ne $initialLog }
function Read-State { @{launches=1;last=@{state='MODEL_COMPLETED'}} }
function Persist($record) {
    if($scenario -eq 'Draft' -and $record.last.state -ne 'AWAITING_PROTECTED_MERGE') {
        throw 'Did not persist the protected review boundary'
    }
}
function LogExit($path) {
    if($scenario -eq 'Uncertain' -and $path -ne $initial){throw 'Prior Codex outcome uncertain'}
    return 0
}
function Get-CimInstance {
    if($scenario -eq 'Active'){
        [pscustomobject]@{Name='codex.exe'; CommandLine='longhorizon-outcome-dev-v7-20261201'}
    }
}
function Invoke-OfflineIntegrationProbe {
    if($scenario -eq 'Draft') {
        $global:LASTEXITCODE=0
        '{"status":"AWAITING_PROTECTED_MERGE","branch":"work/yoga6-outcome-longhorizon-v10"}'
        return
    }
    [Console]::WriteLine('SOURCE_CONTINUATION'); exit 0
}
function git {
    $global:LASTEXITCODE=0
    if($args -contains 'branch') {'work/yoga6-outcome-longhorizon-v10'}
}
$baseline='original'
try {
""" + text[start:end] + """} catch { 'HELD'; exit 2 }
""", encoding="utf-8")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(driver), scenario],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == (2 if state == "HELD" else 0), (result.stdout, result.stderr)
    output = result.stdout.strip()
    assert (json.loads(output)["state"] if output.startswith("{") else output) == state


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_native_supervisor_dispatches_next_cycle_under_same_lease():
    source = SCRIPT.read_text(encoding="utf-8")
    parsed = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", r"""
param($launcher)
$source=[IO.File]::ReadAllText($env:YOGA6_TEST_LAUNCHER)
$tokens=$null
$errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$errors)
if($errors.Count){throw ($errors|Out-String)}
$loop=$ast.Find({param($node) $node -is [System.Management.Automation.Language.DoWhileStatementAst]},$true)
if($null -eq $loop){throw 'Source continuation has no same-invocation supervisor loop'}
$Mode='Run'
$OwnerConfirmedReset=$true
$script:cycles=0
function Invoke-ContinuationCycle {
    $script:cycles++
    [Console]::WriteLine(('cycle {0} permit {1}' -f $script:cycles,$OwnerConfirmedReset))
    if($script:cycles -eq 2){exit 0}
}
& ([scriptblock]::Create($loop.Extent.Text))
"""],
        env={**__import__("os").environ, "YOGA6_TEST_LAUNCHER": str(SCRIPT)},
        capture_output=True, text=True, timeout=30,
    )
    assert parsed.returncode == 0, (parsed.stdout, parsed.stderr)
    assert parsed.stdout.splitlines() == ["cycle 1 permit True", "cycle 2 permit False"]
    cycle = source.split("function Invoke-ContinuationCycle", 1)[1]
    assert "if($exit -ne 0){exit 2}" in cycle


def test_native_guard_does_not_require_unprovisioned_signer_argument():
    # The actual Yoga6 Task Scheduler invokes the guard without an argument,
    # and the authorized owner currently has no signing cert available.
    # Preserve the pre-existing owner SID / SHA byte pins, fail closed on drift.
    guard=(SCRIPT.resolve().parents[1] / "scripts" / "Run-Yoga6LongHorizonV8-Guard.ps1").read_text(encoding="utf-8")
    assert "OWNER_AUTHENTICODE_REQUIRED" not in guard
    assert "SignerCertificateSha256" not in guard
    assert "YOGA6_ONLY" in guard and "WRONG_OWNER" in guard
    assert "APPROVED_RUNNER_BYTES_CHANGED" in guard
    assert "INTEGRATION_PACKAGE_CHANGED" in guard


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="PowerShell Windows native test")
def test_signed_successor_guard_holds_unsigned_source_before_dispatch():
    guard = SCRIPT.with_name("Run-Yoga6LongHorizonV10-Guard.ps1")
    assert guard.is_file(), "The bounded model launcher needs an owner-signed entrypoint"
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(guard),
         "-SignerCertificateSha256", "A" * 64], capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0 and "OWNER_AUTHENTICODE_REQUIRED" in result.stderr


def test_signed_successor_guard_attests_exact_controller_bootstrap():
    import hashlib

    guard = SCRIPT.with_name("Run-Yoga6LongHorizonV10-Guard.ps1").read_text(encoding="utf-8")
    bootstrap = SCRIPT.with_name("Run-Yoga6LongHorizonV8-Guard.ps1").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(bootstrap).hexdigest().upper() in guard
    assert guard.index("Get-AuthenticodeSignature") < guard.index("Get-FileHash") < guard.index("& $bootstrap")
