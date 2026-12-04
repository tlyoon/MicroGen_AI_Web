"""Independent native PowerShell regression for clean, protected-merged transport settlement.

Never starts Codex, touches real owner data, makes GitHub writes or bypasses CI.
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]
RUNNER=ROOT/"scripts"/"Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
MERGE="da975c0205cf75e692f5794ecb3743d6599d6eae"

def function_source(diagnose=False):
    src=RUNNER.read_text("utf8")
    start=src.index("function ConfirmedMergedTransportSettlement(")
    stop=src.index("function QuotaReset(",start)
    function=src[start:stop]
    if diagnose:
        # Instrument the isolated test harness only; preserve actual production predicates.
        tagged=[]
        for number,line in enumerate(function.splitlines(),1):
            if "}catch {return $false}" in line:
                line=line.replace("}catch {return $false}",
                    "}catch {Write-Host ('CI_RECOVERY_EXCEPTION: '+$_.Exception.Message);return $false}")
            elif "return $false" in line:
                line=line.replace("return $false",
                    f"Write-Host 'CI_RECOVERY_DIAG_LINE_{number}';return $false")
            tagged.append(line)
        function="\n".join(tagged)+"\n"
    return function

def setup_case(tmp_path):
    owner=tmp_path/"LongHorizonV7_20261201"
    owner.mkdir()
    case=tmp_path/"Session13_FailedTransport_Recovery_20261204"
    case.mkdir()
    origin=case/"original_session_13"
    origin.mkdir()
    archive_receipt=origin/"launch_receipt.txt"
    archive_log=origin/"codex_output.log"
    archive_receipt.write_text("HOST=YOGA6\nRUN=13\nEXIT=1\n",encoding="utf8")
    archive_log.write_text("ERROR: Reconnecting... 5/5\nERROR: workspace routing discovery timed out\n",encoding="utf8")
    receipt=owner/"receipt.txt"
    log=owner/"log.txt"
    receipt.write_bytes(archive_receipt.read_bytes())
    log.write_bytes(archive_log.read_bytes())
    patch=case/"session13_uncommitted.patch"
    patch.write_bytes(b"archived exact source diff for session13\n")
    archive={
        "model_exit":1,
        "model_error":"workspace routing discovery timed out",
        "head":"10f8658633a6255912db68dea2a85a94931b3dbe",
        "patch_sha256":hashlib.sha256(patch.read_bytes()).hexdigest().upper()
    }
    cutover={
        "status":"PR723_MERGED_YOGA6_NATIVE_CUTOVER",
        "source_pr":"b8d882801e6974d8eafd5bba41dd95031d874637",
        "protected_main":MERGE,
        "codex_launches_before_new_task":13,
        "no_replay_of_previous_codex_request":True,
        "integrator":{"status":"SUCCESSOR_BASE_REFRESHED"}
    }
    (case/"recovery_receipt.json").write_text(json.dumps(archive),encoding="utf8")
    (case/"pr723_cutover_receipt.json").write_text(json.dumps(cutover),encoding="utf8")
    repo=tmp_path/"repo"
    repo.mkdir()
    return owner,repo,receipt,log,case

def run_case(tmp_path, *, native_launch=13, dirty=False, ancestor=True,
             branch="work/yoga6-outcome-longhorizon-v12", diagnose=False):
    owner,repo,receipt,log,case=setup_case(tmp_path)
    # The test replaces *only* the Git command with a synthetic read-only stub;
    # the source function, date/bytes/path handling execute in native PowerShell.
    # Production uses the real Git executable, verified via independent QA.
    code=(
        "$ErrorActionPreference='Stop'\nSet-StrictMode -Version Latest\n"
        +"$global:LASTEXITCODE=0\n"
        +"function Get-FileHash { throw 'CI simulates unavailable PowerShell hash cmdlet' }\n"
        +"function git {\n"
        +"param([Parameter(ValueFromRemainingArguments=$true)][string[]]$a)\n"
        +"$global:LASTEXITCODE=0\n"
        +"$argsText=($a -join ' ')\n"
        +"if($argsText -match 'status --porcelain'){"
        +("$global:LASTEXITCODE=0; ' M sample.py'\n" if dirty else "$global:LASTEXITCODE=0; return\n")
        +"} elseif($argsText -match 'branch --show-current'){"
        +"$global:LASTEXITCODE=0;"+json.dumps(branch)+"\n"
        +"} elseif($argsText -match 'merge-base --is-ancestor'){"
        +("$global:LASTEXITCODE=0\n" if ancestor else "$global:LASTEXITCODE=1\n")
        +"}else{throw ('Unexpected git invocation '+$argsText)}\n"
        +"}\n"
        +function_source(diagnose=diagnose)
        +"$v=ConfirmedMergedTransportSettlement "
        + json.dumps(str(repo))+" "+json.dumps(str(owner))+" "
        +json.dumps(str(receipt))+" "+json.dumps(str(log))+" "
        +str(native_launch)+"\n"
        +"if($v){'SETTLED'}else{'HELD'}\n"
    )
    p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",code],
                     capture_output=True,text=True,timeout=30)
    assert p.returncode==0,(p.stdout,p.stderr)
    return p.stdout.strip() if diagnose else p.stdout.strip().splitlines()[-1]

@pytest.mark.skipif(sys.platform!="win32",reason="Windows PowerShell native regression")
def test_clean_protected_merged_repair_allows_only_distinct_successor(tmp_path):
    diagnostic=run_case(tmp_path,diagnose=True)
    assert diagnostic.splitlines()[-1]=="SETTLED", diagnostic

@pytest.mark.skipif(sys.platform!="win32",reason="Windows PowerShell native regression")
@pytest.mark.parametrize("kind",["wrong_launch","dirty","wrong_branch","not_descendant"])
def test_unsupported_source_provenance_remains_held(tmp_path,kind):
    options={
        "wrong_launch":{"native_launch":14},
        "dirty":{"dirty":True},
        "wrong_branch":{"branch":"main"},
        "not_descendant":{"ancestor":False},
    }
    assert run_case(tmp_path,**options[kind])=="HELD"

@pytest.mark.skipif(sys.platform!="win32",reason="Windows PowerShell native regression")
@pytest.mark.parametrize("tamper",["patch","original_log","original_receipt","cutover_pr",
                                  "cutover_status","archive_model"])
def test_altered_evidence_cannot_clear_old_failure(tmp_path,tamper):
    owner,repo,receipt,log,case=setup_case(tmp_path)
    if tamper=="patch":
        (case/"session13_uncommitted.patch").write_bytes(b"changed")
    elif tamper=="original_log":
        (case/"original_session_13"/"codex_output.log").write_text("changed")
    elif tamper=="original_receipt":
        (case/"original_session_13"/"launch_receipt.txt").write_text("changed")
    elif tamper=="cutover_pr":
        p=case/"pr723_cutover_receipt.json"
        a=json.loads(p.read_text("utf8"))
        a["source_pr"]="f"*40
        p.write_text(json.dumps(a),encoding="utf8")
    elif tamper=="cutover_status":
        p=case/"pr723_cutover_receipt.json"
        a=json.loads(p.read_text("utf8"))
        a["status"]="WAITING_FOR_PROTECTED_PR723"
        p.write_text(json.dumps(a),encoding="utf8")
    elif tamper=="archive_model":
        p=case/"recovery_receipt.json"
        a=json.loads(p.read_text("utf8"))
        a["model_exit"]=0
        p.write_text(json.dumps(a),encoding="utf8")
    # Use a compact manual call to isolate source/proof enforcement.
    code=(
        "$ErrorActionPreference='Stop'\nSet-StrictMode -Version Latest\n"
        +"$global:LASTEXITCODE=0\n"
        +"function Get-FileHash { throw 'CI simulates unavailable PowerShell hash cmdlet' }\n"
        +"function git {param([Parameter(ValueFromRemainingArguments=$true)][string[]]$a)"
        +"$global:LASTEXITCODE=0;if(($a -join ' ') -match 'branch --show-current')"
        +"{'work/yoga6-outcome-longhorizon-v12'} }\n"
        +function_source()
        +"$v=ConfirmedMergedTransportSettlement "
        + json.dumps(str(repo))+" "+json.dumps(str(owner))+" "
        +json.dumps(str(receipt))+" "+json.dumps(str(log))+" 13\n"
        +"if($v){'SETTLED'}else{'HELD'}\n"
    )
    p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",code],
                     capture_output=True,text=True,timeout=30)
    assert p.returncode==0,(p.stdout,p.stderr)
    assert p.stdout.strip().splitlines()[-1]=="HELD"

def test_new_clean_settlement_still_requires_independent_successor_and_qa():
    src=RUNNER.read_text("utf8")
    assert "ConfirmedMergedTransportSettlement $repo $root $previous $previousLog $ledger.launches" in src
    assert "Merged transport repair lacks an independently verified distinct successor task" in src
    assert "AUTHOR_AFTER_VERIFIED_ROLLOVER" in src
    assert "$roll.next_task.base -cne $settledBase" in src
    assert "DO NOT replay session 13" in src
    assert "Independent Windows QA unavailable" in src
    assert "Test-SuccessorReservation" in src
    assert "Combined-LaunchBudget" in src
    assert "Previous Codex run failed for an unclassified reason; no automatic retry" in src
    assert "ProviderBlock $previousLog" in src
