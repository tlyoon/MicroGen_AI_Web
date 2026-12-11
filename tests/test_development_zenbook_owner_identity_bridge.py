"""Real Windows PowerShell transport tests with read-only, isolated identity fixtures."""
import base64
import os
from pathlib import Path
import socket
import subprocess
from types import SimpleNamespace

import pytest

from selenium_pipeline import development_zenbook_owner_executor_v1 as owner
from selenium_pipeline.development_five_gates_v1 import ContinuityHold


ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "scripts/Invoke-ZenbookOwnerScheduler.ps1"
SCHEDULER_BOUNDARY = "$s = New-Object -ComObject 'Schedule.Service'"
SESSION = "$session = [Diagnostics.Process]::GetCurrentProcess().SessionId"
ADMIN = ("([Security.Principal.WindowsPrincipal]::new($identity))"
         ".IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)")
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell required")


def replace_once(script, old, new):
    assert script.count(old) == 1
    return script.replace(old, new, 1)


def transport(script, sid=owner.OWNER_SID):
    bridge = owner.Scheduler(ROOT, sid)
    bridge.command[-1] = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return bridge


@pytest.fixture
def identity_source():
    before, separator, _ = BRIDGE.read_text(encoding="utf-8").partition(SCHEDULER_BOUNDARY)
    assert separator
    return before + "\nthrow 'IDENTITY_FIXTURE_OUTSIDE_READ_ONLY_BRANCH'\n"


@pytest.fixture
def probe_source(identity_source):
    # Keep the real machine-name read and token SID read. Supply controlled
    # profile, session, elevation, security descriptor and boot operands.
    script = replace_once(identity_source, "-ine 'ZENBOOK'", "-ine [Environment]::MachineName")
    script = replace_once(script, owner.OWNER_SID, owner.native.windows_sid())
    script = replace_once(script, SESSION, "$session = 1")
    script = replace_once(script, ADMIN, "$false")
    script = replace_once(script, "[Environment]::GetFolderPath('UserProfile')", "'C:\\Fixture\\Tést'")
    stubs = r"""
function Get-ItemProperty($LiteralPath) {
    Write-Progress -Activity 'Preparing modules for first use.'
    @{ProfileImagePath='C:\Fixture\Tést'}
}
function Get-Acl($LiteralPath) {
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetSecurityDescriptorSddlForm("O:${sid}D:AI(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;FA;;;${sid})")
    $acl
}
function Get-CimInstance($ClassName) {
    Write-Progress -Activity 'Reading native OS boot evidence.'
    @{LastBootUpTime=[datetime]::new(2026, 1, 1, 0, 0, 0, [DateTimeKind]::Utc)}
}
"""
    return replace_once(script, "if ($r.operation -eq 'identity') {", stubs + "\nif ($r.operation -eq 'identity') {")


@pytest.mark.parametrize("computername", [None, "UNRELATED-HOST"])
def test_encoded_identity_survives_missing_or_wrong_computername_and_progress(monkeypatch, probe_source, computername):
    if computername is None:
        monkeypatch.delenv("COMPUTERNAME", raising=False)
    else:
        monkeypatch.setenv("COMPUTERNAME", computername)
    sid = owner.native.windows_sid()
    old_machine = replace_once(probe_source, "$machine = [Environment]::MachineName", "$machine = $env:COMPUTERNAME")
    with pytest.raises(ContinuityHold, match="^ZENBOOK_NATIVE_MACHINE_MISMATCH$"):
        transport(old_machine, sid).call("identity", paths=["fixture only"])

    old_progress = replace_once(probe_source, "$ProgressPreference = 'SilentlyContinue'", "")
    legacy = transport(old_progress, sid)
    request = owner.record({"operation": "identity", "sid": sid, "paths": ["fixture only"]})
    noisy = subprocess.run(legacy.command, input=request, capture_output=True, timeout=12)
    assert noisy.returncode == 0, noisy.stderr
    assert b"CLIXML" in noisy.stderr and b'S="progress"' in noisy.stderr
    assert owner.native.strict_record(noisy.stdout)["sid"] == sid
    with pytest.raises(ContinuityHold, match="^ZENBOOK_SCHEDULER_IDENTITY_UNEXPECTED_STDERR$"):
        legacy.call("identity", paths=["fixture only"])

    observed = transport(probe_source, sid).call("identity", paths=["fixture only"])
    assert set(observed) == {"machine", "sid", "profile", "session", "boot"}
    assert observed["machine"].casefold() == socket.gethostname().casefold()
    assert observed["sid"] == sid and observed["session"] == 1
    assert observed["profile"] == r"C:\Fixture\Tést" and observed["boot"] > owner.post.WINDOWS_EPOCH


@pytest.mark.parametrize(("old", "new", "reason"), [
    ("$machine = [Environment]::MachineName", "$machine = 'UNRELATED-HOST'", "NATIVE_MACHINE_MISMATCH"),
    ("$session = 1", "$session = 0", "INTERACTIVE_SESSION_REQUIRED"),
    ("if ($false)", "if ($true)", "NON_ELEVATED_OWNER_REQUIRED"),
    (r"ProfileImagePath='C:\Fixture\Tést'", "ProfileImagePath='WRONG'",
     "OWNER_PROFILE_REGISTRATION_CHANGED"),
    ('"O:${sid}D:', '"O:SYD:', "LOCAL_PATH_OWNER_MISMATCH"),
    ('(A;OICIID;FA;;;BA)', '(A;OICIID;FA;;;BU)(A;OICIID;FA;;;BA)', "LOCAL_PATH_SHARED_WRITE"),
    ("    $acl\n}", "    throw 'fixture denied ACL read'\n}", "LOCAL_PATH_ACL_UNAVAILABLE"),
])
def test_identity_bridge_rejects_wrong_native_observations(probe_source, old, new, reason):
    bridge = transport(replace_once(probe_source, old, new), owner.native.windows_sid())
    with pytest.raises(ContinuityHold, match=f"^ZENBOOK_{reason}$"):
        bridge.call("identity", paths=["fixture only"])


def test_identity_bridge_rejects_wrong_request_sid(probe_source):
    with pytest.raises(ContinuityHold, match="^ZENBOOK_ENROLLED_SID_MISMATCH$"):
        transport(probe_source, "S-1-5-18").call("identity", paths=["fixture only"])


@pytest.mark.parametrize(("script", "reason"), [
    ("Write-Error 'genuine process error' -ErrorAction Stop", "FAILED"),
    ("Write-Error 'nonterminating error'; [Console]::WriteLine('{}'); exit 0", "UNEXPECTED_STDERR"),
    ("[Console]::WriteLine('{}'); [Console]::Error.WriteLine(' '); exit 0", "UNEXPECTED_STDERR"),
    ("[Console]::Error.WriteLine('ZENBOOK_ENROLLED_SID_MISMATCH extra'); exit 1", "FAILED"),
    ("[Console]::WriteLine('{}'); [Console]::Error.WriteLine('ZENBOOK_ENROLLED_SID_MISMATCH'); exit 1", "FAILED"),
    ("[Console]::WriteLine('{}'); exit 1", "FAILED"),
    ("[Console]::WriteLine('{}'); [Console]::WriteLine('{}'); exit 0", "INVALID_RECORD"),
    ('''[Console]::WriteLine('{"sid":1,"sid":2}'); exit 0''', "INVALID_RECORD"),
    ("[Console]::WriteLine('[]'); exit 0", "INVALID_RECORD"),
    ("[Console]::OpenStandardOutput().WriteByte(255); exit 0", "INVALID_RECORD"),
])
def test_scheduler_transport_rejects_genuine_errors_and_invalid_records(script, reason):
    # All bridge operations use this transport, including the post-start inventory.
    with pytest.raises(ContinuityHold, match=f"^ZENBOOK_SCHEDULER_INVENTORY_{reason}$"):
        transport(script).inventory()


def test_owner_identity_cli_returns_before_any_enrollment_effect(monkeypatch, capsysbinary):
    manifest = {"head": "a" * 40, "tree": "b" * 40, "files": {}}
    identity = {"machine": "ZENBOOK", "sid": owner.OWNER_SID, "profile": str(owner.OWNER_PROFILE),
                "session": 1, "boot": owner.post.WINDOWS_EPOCH + 1}
    # The stub exposes no Scheduler, journal, plan or mutation method.
    monkeypatch.setattr(owner, "LocalOwner", lambda *_: SimpleNamespace(identity=identity))
    monkeypatch.setattr(owner, "live_main", lambda: manifest["head"])
    assert owner.main(None, manifest, None, ["identity"]) == 0
    result = owner.native.strict_record(capsysbinary.readouterr().out)
    assert result == {"status": "ZENBOOK_OWNER_IDENTITY_VERIFIED", "identity": identity,
                      "main": manifest["head"], "tree": manifest["tree"],
                      "source_manifest_sha256": owner.sha(owner.record(manifest))}
    assert owner.main(None, manifest, None, ["identity", "--watch"]) == 2
    assert owner.native.strict_record(capsysbinary.readouterr().out)["reason"] == "ZENBOOK_IDENTITY_OPERANDS_INVALID"
