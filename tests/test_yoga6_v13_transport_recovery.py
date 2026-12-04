"""Fail-closed classification of a terminal Codex network transport failure.

A known timeout permits only a distinct, independently QA-gated source-repair
task. Unknown, safety, quota or incomplete outcomes remain held. No models,
network providers, or GitHub writes are used by these tests.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts"/"Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
REGISTRY=ROOT/"selenium_pipeline"/"recovery_registry_v1.json"
INTEGRATOR=ROOT/"scripts"/"verified_git_integration_v1.py"

def source_function():
    script=SCRIPT.read_text("utf8")
    start=script.index("function ConfirmedTransportTimeout(")
    end=script.index("function QuotaReset(", start)
    return script[start:end]

def simulate(tmp_path, transcript, *, receipt=None, run=13):
    log=tmp_path/"codex_output.log"
    token=tmp_path/"launch_receipt.txt"
    log.write_text(transcript,encoding="utf8")
    if receipt is None:
        receipt=(
           "HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\n"
           "START=2026-12-03T23:55:35.3117752+08:00\n"
           "EXIT=1\nEND=2026-12-04T01:17:05.4774484+08:00\n")
    token.write_text(receipt,encoding="utf8")
    code=(
        "$ErrorActionPreference='Stop'\nSet-StrictMode -Version Latest\n"
        + source_function() + "\n"
        + "$value=ConfirmedTransportTimeout "
        + json.dumps(str(log))+" "+json.dumps(str(token))+f" {run}\n"
        + "if($value){'CONFIRMED'}else{'HELD'}\n"
    )
    proc=subprocess.run(
        ["powershell.exe","-NoProfile","-NonInteractive","-Command",code],
        capture_output=True,text=True,timeout=30)
    assert proc.returncode==0, (proc.stdout,proc.stderr)
    return proc.stdout.strip().splitlines()[-1]

LOG=(
 "Earlier source modifications were not validated.\n"
 "2026-12-03T17:09:47Z ERROR codex_models_manager::manager: "
 "failed to refresh available models: request timed out\n"
 "ERROR: Reconnecting... 1/5\nERROR: Reconnecting... 2/5\n"
 "ERROR: Reconnecting... 3/5\nERROR: Reconnecting... 4/5\n"
 "ERROR: Reconnecting... 5/5\n"
 "ERROR: workspace routing discovery timed out\n"
 "tokens used\n124,576\n"
)

@pytest.mark.skipif(sys.platform!="win32",reason="Requires native Windows PowerShell")
def test_known_terminal_transport_is_not_an_unclassified_failure(tmp_path):
    assert simulate(tmp_path,LOG)=="CONFIRMED"

@pytest.mark.skipif(sys.platform!="win32",reason="Requires native Windows PowerShell")
@pytest.mark.parametrize("message",[
    "ERROR: Unclassified host failure",
    "ERROR: Reconnecting... 4/5\nERROR: workspace routing discovery timed out",
    "ERROR: Reconnecting... 5/5\nERROR: Something else",
    LOG+"\nERROR: This content was flagged for possible cybersecurity risk\n",
    LOG+"\nERROR: You've hit your usage limit\n",
])
def test_unknown_or_safety_failures_never_become_transport(message,tmp_path):
    assert simulate(tmp_path,message)=="HELD"

@pytest.mark.skipif(sys.platform!="win32",reason="Requires native Windows PowerShell")
@pytest.mark.parametrize("receipt,run",[
    ("HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\nSTART=2026-12-03T23:55:35+08:00\nEND=2026-12-04T01:17:05+08:00\n",13),
    ("HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\nSTART=2026-12-03T23:55:35+08:00\nEXIT=1\nEND=2026-12-04T01:17:05+08:00\n",14),
    ("HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\nSTART=2026-12-04T01:17:05+08:00\nEXIT=1\nEND=2026-12-03T23:55:35+08:00\n",13),
    ("HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\nSTART=2026-12-03T23:55:35+08:00\nEXIT=1\nEXIT=1\nEND=2026-12-04T01:17:05+08:00\n",13),
])
def test_mismatched_or_incomplete_receipt_cannot_replay(receipt,run,tmp_path):
    assert simulate(tmp_path,LOG,receipt=receipt,run=run)=="HELD"

def test_distinct_repair_never_bypasses_budget_provider_or_safety():
    script=SCRIPT.read_text("utf8")
    assert "$maxPerDay=10" in script and "$maxTotal=64" in script
    assert "if(ProviderBlock $previousLog)" in script
    assert "if(!(ConfirmedTransportTimeout $previousLog $previous $ledger.launches))" in script
    assert "Previous Codex run failed for an unclassified reason; no automatic retry" in script
    assert "Do NOT replay the failed prompt" in script
    assert "transport_history" in script and "log_sha256" in script and "receipt_sha256" in script
    assert "Independent Windows QA unavailable" in script
    assert "RECOVER_ACTUAL_WINDOWS_TEST_FAILURE" in script
    assert "OwnerConfirmedReset" in script

def test_registry_rule_is_enabled_and_sha_pinned():
    doc=json.loads(REGISTRY.read_text("utf8"))
    rules=[r for r in doc["entries"] if r["id"]=="YOGA6_V13_NETWORK_TIMEOUT_DISTINCT_RECOVERY_20261204"]
    assert len(rules)==1
    assert rules[0]["enabled"] and "distinct" in rules[0]["retry_policy"].lower()
    sha=hashlib.sha256(REGISTRY.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert f'CI_REGISTRY_SHA = "{sha}"' in INTEGRATOR.read_text("utf8")
