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
