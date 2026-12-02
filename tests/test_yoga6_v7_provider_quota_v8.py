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
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code],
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