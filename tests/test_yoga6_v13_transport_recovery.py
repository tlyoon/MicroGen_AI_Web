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


@pytest.mark.skipif(sys.platform != "win32", reason="Requires native Windows PowerShell")
@pytest.mark.parametrize("case, expected", [
    ("reserved", "WAIT_FRESH_APPROVED_TASK"),
    ("daily", "CODEX_DAILY_QUOTA_EXHAUSTED"),
    ("owner14", "Original independent owner model outcome pending"),
    ("missing_ci", "Missing original two independent Windows"),
    ("no_task", "WAIT_FRESH_APPROVED_TASK"),
])
def test_native_clean_settlement_records_precise_hold_without_any_replay(tmp_path, case, expected):
    owner = tmp_path / "LongHorizonV7_20261201"
    owner.mkdir()
    (owner / "codex_run_0729").mkdir()
    (owner / "codex_run_0729" / "launch_receipt.txt").write_text("EXIT=0\n", encoding="utf8")
    prompt = owner / "CODEX_V7_CONTINUE_PROMPT.txt"
    prompt.write_text("guarded prompt", encoding="utf8")
    for number in range(1, 14):
        path = owner / f"auto_{number}"
        path.mkdir()
        text = ""
        if number == 13:
            text = ("HOST=YOGA6\nRUN=13\nMODEL=gpt-6.2-sol\n"
                    "START=2026-12-03T23:55:35+08:00\nEXIT=1\nEND=2026-12-04T01:17:05+08:00\n")
            if case != "no_task":
                text += "MODE=NEXT_VERIFIED_MILESTONE\nSOURCE_BRANCH=work/yoga6-outcome-longhorizon-v12\n"
            (path / "codex_output.log").write_text(LOG, encoding="utf8")
        (path / "launch_receipt.txt").write_text(text, encoding="utf8")
    originals = {path: path.read_bytes() for path in (owner / "auto_13").iterdir()}
    state = owner / "automatic_continuation_v1.json"
    state.write_text(json.dumps({"launches": 13, "day": "", "per_day": 0,
                                 "last_fingerprint": "old", "last": {"state": "HELD"}}), encoding="utf8")
    proof = {"status": "CERTIFIED_RUN13_SOURCE_SETTLEMENT", "historical_model_exit": 1,
             "main_sha": "b" * 40, "legacy_task_id": "c" * 64,
             "branch": "work/yoga6-outcome-longhorizon-v12"}
    verifier = tmp_path / "fake_integrator.py"
    response = proof if case != "missing_ci" else {
        "status": "INTEGRATION_HELD", "reason": "Missing original two independent Windows regression jobs"}
    verifier.write_text(f"import sys\nassert '--mode' in sys.argv and 'attest-clean-transport' in sys.argv\n"
                        f"print({json.dumps(response)!r})\nraise SystemExit({2 if case == 'missing_ci' else 0})\n",
                        encoding="utf8")
    src = SCRIPT.read_text("utf8")
    functions = src[src.index("function Stamp"):src.index("try {\n    try {$owns=")]

    def ps_path(path):
        return "'" + str(path).replace("'", "''") + "'"

    harness = tmp_path / "invoke.ps1"
    wait = case in {"reserved", "no_task"}
    selector_report = json.dumps({"status": "WAIT_FRESH_APPROVED_TASK" if wait else "HELD",
                                 "reason": expected})
    budget = ("$today=Get-Date -Format yyyy-MM-dd\n"
              "$j=Get-Content -Raw $statePath | ConvertFrom-Json\n"
              "$j.day=$today;$j.per_day=10;$j|ConvertTo-Json -Compress|Set-Content $statePath -Encoding UTF8\n"
              if case == "daily" else "")
    harness.write_text(
        "$ErrorActionPreference='Stop'\nSet-StrictMode -Version Latest\n$Mode='Run'\n"
        f"$root={ps_path(owner)}\n$repo={ps_path(tmp_path)}\n$prompt={ps_path(prompt)}\n"
        f"$statePath={ps_path(state)}\n$integrator={ps_path(verifier)}\n"
        f"$python={ps_path(sys.executable)}\n$integrationState='fixture'\n"
        f"$integratorHash='{hashlib.sha256(verifier.read_bytes()).hexdigest().upper()}'\n"
        "$maxTotal=64\n$maxPerDay=10\n$OwnerConfirmedReset=$false\n"
        "$initial=Join-Path $root 'codex_run_0729/launch_receipt.txt'\n"
        "$initialLog=Join-Path $root 'codex_run_0729/codex_output.log'\n"
        "function Get-CimInstance {}\n"
        # The host suite may disable PowerShell module autoloading in earlier
        # tests. Supply the exact SHA256 operation inside this isolated fixture;
        # the production controller still uses its native Get-FileHash guard.
        "function Get-FileHash { param([string]$LiteralPath,[string]$Algorithm='SHA256')\n"
        "if($Algorithm -ne 'SHA256'){throw 'UNSUPPORTED_FIXTURE_HASH'}\n"
        "$sha=[Security.Cryptography.SHA256]::Create()\n"
        "try{$bytes=[IO.File]::ReadAllBytes($LiteralPath);"
        "$hex=[BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-','')}\n"
        "finally{$sha.Dispose()}\n"
        "[pscustomobject]@{Hash=$hex}\n}\n"
        "function git { if($args -contains 'status' -or $args -contains 'merge-base') {"
        "$global:LASTEXITCODE=0;return};throw 'Unexpected Git operation' }\n"
        "function ForbiddenModel {throw 'MODEL REPLAY ATTEMPT'}\n$runner='ForbiddenModel'\n"
        + functions + "\nfunction Reconcile-OwnerCILaunch {return $true}\n"
        + ("function Reconcile-OwnerSession14 {return $false}\n" if case == "owner14" else
           "function Reconcile-OwnerSession14 {return $true}\n")
        + f"function Invoke-ReviewedCodexCycle {{Write-Output '{selector_report}';exit {0 if wait else 2}}}\n"
        + budget + "Invoke-ContinuationCycle\nthrow 'Unexpected continuation'\n", encoding="utf8")

    def run():
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(harness)],
                              capture_output=True, text=True, encoding="utf8", timeout=40)
        assert proc.returncode == (0 if wait else 2), (proc.stdout, proc.stderr)
        last = json.loads(proc.stdout)
        if case == "owner14":
            assert last["state"] == "HELD" and expected in last["note"]
        else:
            assert last["status"] == ("WAIT_FRESH_APPROVED_TASK" if wait else "HELD")
            assert expected in last["reason"]
        return last

    original_ledger = state.read_bytes()
    last = run()
    assert not (owner / "auto_14").exists()
    assert {path: path.read_bytes() for path in originals} == originals
    assert json.loads(state.read_text(encoding="utf-8-sig"))["launches"] == 13
    if case == "owner14":
        handoff = owner / last["settlement_handoff"]
        raw = handoff.read_bytes()
        assert hashlib.sha256(raw).hexdigest() in handoff.name
        assert json.loads(raw)["provider_sends"] == 0
        assert run() == last
    elif case != "daily":
        assert state.read_bytes() == original_ledger
