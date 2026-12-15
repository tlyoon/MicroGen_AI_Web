"""Adversarial authority/migration tests and real query-only Windows fixtures.

Synthetic enrollments never call the production local-owner approval adapter.
They establish validator behavior, not live HP enrollment or independent QA.
"""
from contextlib import contextmanager
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import struct
import sys
from types import SimpleNamespace

import pytest

from selenium_pipeline import development_portable_owner_enrollment_v1 as enrollment
from selenium_pipeline import development_windows_owner_evidence_v1 as native
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.recovery_registry import lookup_mechanism


ROOT = Path(__file__).resolve().parents[1]
SID = "S-1-5-21-111-222-333-1001"
T = enrollment.EPOCH + 2000000000000000


@pytest.fixture
def observed():
    return {"machine": "HP", "profile": r"C:\Users\FixtureOwner",
            "boot": {"boot_id": "0213384d-681a-420d-af19-68ab183e1081", "firmware": 2,
                     "boot_time_100ns": T - 100000000, "method": "NtQuerySystemInformation:90:32+3:48"},
            "process": {"pid": 1234, "creation_100ns": T - 20, "image": r"C:\Users\FixtureOwner\Python312\python.exe",
                        "token": {"sid": SID, "session_id": 2, "authentication_id": "0000000001234567",
                                  "elevated": False, "appcontainer": False, "restricted": False, "primary": True,
                                  "interactive": True, "integrity_sid": "S-1-16-8192"}}}


@pytest.fixture
def binding():
    return {"main": "a" * 40, "tree": "b" * 40, "manifest_sha256": "c" * 64,
            "release_sha256": "d" * 64, "guard_sha256": "e" * 64}


@pytest.fixture
def proposal(observed, binding):
    return enrollment.build_proposal(observed, binding, created=T, nonce="1" * 64)


def validate(proposal, observed, binding, current=T + 10):
    return enrollment.check_proposal(proposal, observed, binding, current)


def test_no_machine_specific_owner_or_sid_in_portable_path(observed, binding):
    for machine, sid in (("HP", SID), ("FUTURE-AUTHORIZED-HOST", "S-1-5-21-444-555-666-1007"), ("ZENBOOK", SID)):
        observed["machine"] = machine
        observed["process"]["token"]["sid"] = sid
        proposal = enrollment.build_proposal(observed, binding, created=T, nonce="1" * 64)
        assert validate(proposal, observed, binding)["machine"] == machine
        assert proposal["scheduler_activation_authorized"] is False


@pytest.mark.parametrize(("path", "replacement"), [
    (("machine",), "OTHER-HOST"), (("profile",), r"C:\Users\Other"),
    (("boot", "boot_id"), "bf507a1a-e63d-45eb-9146-e7da4a14918f"),
    (("boot", "boot_time_100ns"), T - 99999999),
    (("process", "token", "sid"), "S-1-5-21-999-999-999-1001"),
    (("process", "token", "session_id"), 3),
    (("process", "token", "authentication_id"), "0000000009876543"),
    (("process", "token", "elevated"), True),
    (("process", "token", "restricted"), True),
    (("process", "token", "appcontainer"), True),
    (("process", "token", "interactive"), False),
    (("process", "token", "primary"), False),
    (("process", "token", "session_id"), 0),
    (("process", "token", "integrity_sid"), "S-1-16-12288"),
])
def test_host_token_boot_profile_mismatches_hold(proposal, observed, binding, path, replacement):
    value = observed
    for key in path[:-1]:
        value = value[key]
    value[path[-1]] = replacement
    with pytest.raises(ContinuityHold):
        validate(proposal, observed, binding)


@pytest.mark.parametrize("field", ["main", "tree", "manifest_sha256", "release_sha256", "guard_sha256"])
def test_exact_protected_source_must_match(proposal, observed, binding, field):
    binding[field] = "f" * len(binding[field])
    with pytest.raises(ContinuityHold, match="SOURCE_MISMATCH"):
        validate(proposal, observed, binding)


@pytest.mark.parametrize("when", [T - 1, T + enrollment.MAX_LIFETIME, T + enrollment.MAX_LIFETIME + 1])
def test_expired_replayed_or_clock_rollback_proposal_holds(proposal, observed, binding, when):
    with pytest.raises(ContinuityHold, match="STALE_OR_CLOCK_ROLLBACK"):
        validate(proposal, observed, binding, when)


@pytest.mark.parametrize(("field", "value"), [
    ("allowed_operations", ["start"]), ("scheduler_activation_authorized", True),
    ("model_sends_authorized", True), ("student_publication_authorized", True),
    ("home", r"G:\My Drive\owner-trust"), ("nonce", "invalid"), ("schema_version", True),
])
def test_scope_or_identity_cannot_be_supplied_as_authority(proposal, observed, binding, field, value):
    proposal[field] = value
    with pytest.raises(ContinuityHold):
        validate(proposal, observed, binding)


def approval_fixture(proposal, observed):
    digest = native.digest(enrollment.record(proposal))
    approval = {"proposal": proposal, "proposal_sha256": digest, "operation": "enroll_identity_readback_only",
                "approved_100ns": T + 1, "native_approval_process": copy.deepcopy(observed["process"])}
    active = {"proposal_sha256": digest, "sealed_sha256": "2" * 64, "nonce": proposal["nonce"]}
    intent = {"proposal_sha256": digest}
    observed["process"]["pid"] += 1
    observed["process"]["creation_100ns"] = T + 2
    return approval, active, enrollment.record(proposal), intent


def test_readback_requires_distinct_native_process_and_exact_approval(proposal, observed, binding):
    args = approval_fixture(proposal, observed)
    result = enrollment.validate_enrollment(*args, observed, binding, T + 10)
    assert result["status"] == "PORTABLE_MACHINE_LOCAL_OWNER_READBACK_VERIFIED"
    assert result["scheduler_activation_authorized"] is False and result["worker_start_proven"] is False
    observed["process"] = copy.deepcopy(args[0]["native_approval_process"])
    with pytest.raises(ContinuityHold, match="DISTINCT_READBACK_PROCESS"):
        enrollment.validate_enrollment(*args, observed, binding, T + 10)


@pytest.mark.parametrize("fault", ["active_hash", "active_nonce", "original", "intent", "approval_operation",
                                  "approval_time", "approver_sid", "approver_image"])
def test_replayed_or_forged_approval_holds(proposal, observed, binding, fault):
    approval, active, original, intent = approval_fixture(proposal, observed)
    if fault == "active_hash": active["proposal_sha256"] = "3" * 64
    if fault == "active_nonce": active["nonce"] = "3" * 64
    if fault == "original": original += b" "
    if fault == "intent": intent = {}
    if fault == "approval_operation": approval["operation"] = "start"
    if fault == "approval_time": approval["approved_100ns"] = T - 1
    if fault == "approver_sid": approval["native_approval_process"]["token"]["sid"] = "S-1-5-18"
    if fault == "approver_image": approval["native_approval_process"]["image"] = "other.exe"
    with pytest.raises(ContinuityHold):
        enrollment.validate_enrollment(approval, active, original, intent, observed, binding, T + 10)


@pytest.mark.parametrize("raw", [b'{"a":1,"a":2}\n', b'{}\n{}\n', b'[]\n', b'{"a":NaN}\n', b'\xff', b'{}', b'{ "a": 1 }\n'])
def test_strict_transport_rejects_ambiguous_records(raw):
    with pytest.raises((ValueError, UnicodeError)):
        enrollment.strict(raw)


@pytest.mark.parametrize(("owner", "rows"), [
    ("S-1-5-18", [{"type": 0, "mask": native.WRITE, "sid": SID}]),
    (SID, []), (SID, [{"type": 0, "mask": 0x40000, "sid": "S-1-1-0"}]),
    (SID, [{"type": 0, "mask": 0x40, "sid": "S-1-5-32-545", "flags": 8}]),
    (SID, [{"type": 5, "mask": 0, "sid": SID}]),
    (SID, [{"type": 9, "mask": 0, "sid": SID}]),
    (SID, [{"type": 0, "mask": 0x10000000, "sid": "S-1-1-0"}]),
])
def test_invalid_owner_null_dacl_shared_inherited_or_conditional_acl_holds(owner, rows):
    with pytest.raises(ContinuityHold):
        native.validate_acl(owner, rows, SID)


def test_restrictive_owner_acl_passes_and_parent_delete_child_holds():
    rows = [{"type": 0, "mask": native.WRITE, "sid": sid} for sid in (SID, "S-1-5-18", "S-1-5-32-544")]
    native.validate_acl(SID, rows, SID)
    with pytest.raises(ContinuityHold, match="SHARED_WRITE"):
        native.validate_acl(SID, rows + [{"type": 0, "mask": 0x40, "sid": "S-1-1-0"}], SID, ancestor=True)


def migration_fixture():
    patch, qa = b"original independently preserved patch\n", b"original independent QA receipt\n"
    artifacts = {native.digest(patch): patch, native.digest(qa): qa}
    handoff = {"schema_version": 1, "repository": "tlyoon/MicroGen_AI_Web",
               "task": "hp-portable-owner-enrollment-20261212a", "base": "a" * 40,
               "candidate_ref": "refs/heads/reviewed-candidate", "candidate_commit": "b" * 40,
               "candidate_tree": "c" * 40, "patch_sha256": native.digest(patch),
               "independent_qa_sha256": native.digest(qa),
               "artifacts": [{"sha256": native.digest(patch), "size": len(patch), "purpose": "source_patch"},
                             {"sha256": native.digest(qa), "size": len(qa), "purpose": "independent_qa"}],
               "prior_unresolved_tasks": ["zenbook-native-codex-continuation-20261211a"]}
    return handoff, artifacts


def recover_handoff(handoff, artifacts, claim=None, commit=None):
    raw = enrollment.record(handoff)
    remote = claim if claim is not None else {"ref": enrollment.global_claim_ref(handoff["task"]),
                                              "object": {"type": "commit", "sha": handoff["base"]}}
    source = commit if commit is not None else {"sha": handoff["candidate_commit"], "tree": handoff["candidate_tree"], "base": handoff["base"]}
    return enrollment.verify_migration_handoff(raw, native.digest(raw), read_artifact=artifacts.__getitem__,
                                              read_claim=lambda _: remote, read_commit=lambda *_: source)


def test_migration_recovers_source_evidence_without_transfer_or_dispatch():
    handoff, artifacts = migration_fixture()
    result = recover_handoff(handoff, artifacts)
    assert result["status"] == "ORIGINAL_SOURCE_AND_EVIDENCE_RECOVERED_REVIEW_REQUIRED"
    assert result["owner_enrollment_transferred"] is False and result["dispatch_authorized"] is False
    assert result["claim"]["creation_or_worker_start_proven"] is False


@pytest.mark.parametrize("fault", ["missing_claim", "changed_claim", "missing_commit", "base_only",
                                  "changed_artifact", "unapproved_purpose", "duplicate_artifact", "same_task", "missing_qa"])
def test_migration_and_no_duplicate_claim_faults(fault):
    handoff, artifacts = migration_fixture()
    claim, commit = None, None
    if fault == "missing_claim": claim = {}
    if fault == "changed_claim": claim = {"ref": enrollment.global_claim_ref(handoff["task"]), "object": {"sha": "d" * 40}}
    if fault == "missing_commit": commit = {}
    if fault == "base_only": handoff["candidate_commit"] = handoff["base"]
    if fault == "changed_artifact": artifacts[handoff["patch_sha256"]] = b"replacement"
    if fault == "unapproved_purpose": handoff["artifacts"][0]["purpose"] = "owner_enrollment_trust_anchor"
    if fault == "duplicate_artifact": handoff["artifacts"].append(handoff["artifacts"][0])
    if fault == "same_task": handoff["prior_unresolved_tasks"].append(handoff["task"])
    if fault == "missing_qa": handoff["independent_qa_sha256"] = "d" * 64
    with pytest.raises(ContinuityHold):
        recover_handoff(handoff, artifacts, claim, commit)


def test_handoff_requires_independently_retained_digest():
    handoff, _ = migration_fixture()
    with pytest.raises(ContinuityHold, match="DIGEST_MISMATCH"):
        enrollment.verify_migration_handoff(enrollment.record(handoff), "e" * 64,
                                            read_artifact=None, read_claim=None, read_commit=None)


def test_claim_recovery_has_no_creation_or_retry_path():
    reads = []
    def reader(path):
        reads.append(path)
        raise OSError("uncertain read")
    with pytest.raises(OSError):
        enrollment.verify_claim_readback("hp-portable-owner-enrollment-20261212a", "a" * 40, reader=reader)
    assert len(reads) == 1


def fake_process(observed, *, terminal=None, start=None):
    # Unit-only binding; actual native object proof is tested below separately.
    from selenium_pipeline.development_retained_process_continuity_v1 import RetainedBinding
    retained = object.__new__(RetainedBinding)
    retained.start = start
    def verify(process, original):
        native.require(process.handle == 99 and start == original and start is not None,
                       "PORTABLE_ORIGINAL_RETAINED_HANDLE_REQUIRED")
        native.require(native.boot_identity() == start["boot"], "PORTABLE_PROCESS_BOOT_CHANGED")
        return {"fixture_only": True}
    retained.verify = verify
    return SimpleNamespace(pid=observed["pid"], handle=99, terminal=lambda _: terminal,
                           times=lambda: (observed["creation_100ns"], 0), _portable_binding=retained)


@pytest.mark.parametrize("fault", ["pid", "creation_100ns", "image", "token", "boot", "missing_terminal"])
def test_pid_reuse_missing_boot_or_terminal_cannot_be_inferred(monkeypatch, observed, fault):
    start = {**observed["process"], "boot": observed["boot"]}
    current = copy.deepcopy(observed["process"])
    terminal = {"pid": start["pid"], "creation_100ns": start["creation_100ns"], "exit_100ns": T + 1, "exit_code": 0}
    boot = observed["boot"]
    if fault == "pid": current["pid"] += 1
    if fault == "creation_100ns": current["creation_100ns"] += 1
    if fault == "image":
        current["image"] = "different.exe"
        terminal = None
    if fault == "token":
        current["token"]["session_id"] += 1
        terminal = None
    if fault == "boot": boot = None
    if fault == "missing_terminal": terminal["exit_100ns"] = 0
    monkeypatch.setattr(native, "boot_identity", lambda: boot)
    monkeypatch.setattr(native, "process_identity", lambda *_args, **_kwargs: current)
    with pytest.raises(ContinuityHold):
        native.bind_terminal(fake_process(current, terminal=terminal, start=start), start)


def test_running_handle_is_not_terminal_evidence(monkeypatch, observed):
    monkeypatch.setattr(native, "boot_identity", lambda: observed["boot"])
    monkeypatch.setattr(native, "process_identity", lambda *_args, **_kwargs: observed["process"])
    start = {**observed["process"], "boot": observed["boot"]}
    assert native.bind_terminal(fake_process(observed["process"], start=start), start)["status"] == "RUNNING_HANDLE_OBSERVED"


@pytest.mark.parametrize("fault", [None, "sid", "session_id", "authentication_id", "elevated", "restricted",
                                  "appcontainer", "primary", "interactive", "integrity_sid", "boot"])
def test_bound_worker_start_preserves_enrolled_native_authority(monkeypatch, observed, fault):
    owner = native.ordinary_owner(observed)
    start = copy.deepcopy({**observed["process"], "boot": observed["boot"]})
    if fault == "boot": owner["boot"] = None
    elif fault in ("sid", "authentication_id", "integrity_sid"): start["token"][fault] = "wrong"
    elif fault == "session_id": start["token"][fault] += 1
    elif fault is not None: start["token"][fault] = not start["token"][fault]
    monkeypatch.setattr(native, "retain_start", lambda *_: start)
    if fault is None:
        assert native.bind_start(None, owner, observed["boot"]) == start
    else:
        with pytest.raises(ContinuityHold):
            native.bind_start(None, owner, observed["boot"])


def test_registered_handler_invokes_normal_independent_readback():
    assert lookup_mechanism(enrollment.KIND, enrollment.SIGNATURE) == enrollment.MECHANISM
    calls = []
    adapter = SimpleNamespace(verify=lambda pr: calls.append(pr) or {"status": "fixture independent readback"})
    assert enrollment.recover(adapter, 771)["status"] == "fixture independent readback"
    assert calls == [771]


def test_interrupted_or_replayed_enrollment_cannot_overwrite(tmp_path):
    adapter = object.__new__(enrollment.LocalEnrollment)
    adapter.home = tmp_path
    (tmp_path / "state").mkdir()
    path = tmp_path / "state/approval-intent.json"
    path.write_bytes(b"original uncertain approval\n")
    with pytest.raises(FileExistsError):
        adapter.create("approval-intent.json", b"replacement", SID)
    assert path.read_bytes() == b"original uncertain approval\n"


def test_prepare_holds_existing_state_before_any_new_approval(monkeypatch, tmp_path, observed, binding):
    adapter = object.__new__(enrollment.LocalEnrollment)
    adapter.home = tmp_path
    (tmp_path / "state").mkdir()
    (tmp_path / "state/enrollment.sealed").write_bytes(b"existing")
    monkeypatch.setattr(adapter, "context", lambda *_: (observed, binding))
    monkeypatch.setattr(native, "console_approval", lambda *_: pytest.fail("approval forbidden"))
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        adapter.prepare(771)


def test_native_boot_and_profile_unavailability_fail_closed(monkeypatch):
    monkeypatch.setattr(native, "observe_current", lambda: (_ for _ in ()).throw(ContinuityHold("PORTABLE_KERNEL_BOOT_UNAVAILABLE")))
    adapter = object.__new__(enrollment.LocalEnrollment)
    with pytest.raises(ContinuityHold, match="BOOT_UNAVAILABLE"):
        adapter.context(771, None)


@pytest.mark.parametrize("missing", ["boot", "process"])
def test_absent_kernel_evidence_is_never_an_owner(observed, missing):
    observed[missing] = None
    with pytest.raises(ContinuityHold):
        native.ordinary_owner(observed)


def test_no_terminal_receipt_from_reopened_or_changed_handle(monkeypatch, observed):
    start = {**observed["process"], "boot": observed["boot"]}
    process = fake_process(observed["process"])
    with pytest.raises(ContinuityHold, match="ORIGINAL_RETAINED_HANDLE"):
        native.bind_terminal(process, start)
    process._portable_binding = (98, start)
    with pytest.raises(ContinuityHold, match="ORIGINAL_RETAINED_HANDLE"):
        native.bind_terminal(process, start)


def adapter_fixture(monkeypatch, tmp_path, observed, binding):
    # Test-only custody adapter: no production Windows ACL/DPAPI/console path.
    class FixtureEnrollment(enrollment.LocalEnrollment):
        def context(self, *_):
            return copy.deepcopy(observed), copy.deepcopy(binding)
        def read(self, name, *_):
            return (self.home / "state" / name).read_bytes()
        def create(self, name, raw, *_):
            with (self.home / "state" / name).open("xb") as stream:
                stream.write(raw)
    adapter = object.__new__(FixtureEnrollment)
    adapter.home, adapter.source, adapter.manifest = tmp_path, tmp_path / "source", {"head": binding["main"]}
    adapter.source_reader = lambda _: adapter.manifest
    (tmp_path / "state").mkdir()
    approvals = []
    monkeypatch.setattr(enrollment, "now", lambda: T + 10)
    monkeypatch.setattr(enrollment, "live_main", lambda: binding["main"])
    monkeypatch.setattr(native, "observe_current", lambda: copy.deepcopy(observed))
    monkeypatch.setattr(native, "console_approval", lambda digest: approvals.append(digest))
    def fixture_seal(raw, *, unprotect=False):
        if unprotect:
            assert raw.startswith(b"fixture-only:")
            return raw[len(b"fixture-only:"):]
        return b"fixture-only:" + raw
    monkeypatch.setattr(native, "protect_record", fixture_seal)
    return adapter, approvals


def test_normal_adapter_prepare_approve_distinct_readback_and_no_replay(monkeypatch, tmp_path, observed, binding):
    adapter, approvals = adapter_fixture(monkeypatch, tmp_path, observed, binding)
    prepared = adapter.prepare(771)
    assert not approvals and prepared["owner_approved"] is False
    approved = adapter.approve(771, prepared["proposal_sha256"])
    assert approvals == [prepared["proposal_sha256"]]
    assert approved["scheduler_activation_authorized"] is False
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        adapter.approve(771, prepared["proposal_sha256"])
    observed["process"]["pid"] += 1
    assert adapter.verify(771)["status"] == "PORTABLE_MACHINE_LOCAL_OWNER_READBACK_VERIFIED"
    assert len(approvals) == 1


def test_declined_or_crashed_approval_preserves_intent_and_cannot_retry(monkeypatch, tmp_path, observed, binding):
    adapter, _ = adapter_fixture(monkeypatch, tmp_path, observed, binding)
    prepared = adapter.prepare(771)
    def decline(_):
        raise ContinuityHold("PORTABLE_EXACT_LOCAL_APPROVAL_REQUIRED")
    monkeypatch.setattr(native, "console_approval", decline)
    with pytest.raises(ContinuityHold, match="EXACT_LOCAL_APPROVAL"):
        adapter.approve(771, prepared["proposal_sha256"])
    assert (tmp_path / "state/approval-intent.json").is_file()
    assert not (tmp_path / "state/enrollment.sealed").exists()
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        adapter.approve(771, prepared["proposal_sha256"])


def test_adapter_rejects_modified_seal_before_decryption(monkeypatch, tmp_path, observed, binding):
    adapter, _ = adapter_fixture(monkeypatch, tmp_path, observed, binding)
    prepared = adapter.prepare(771)
    adapter.approve(771, prepared["proposal_sha256"])
    (tmp_path / "state/enrollment.sealed").write_bytes(b"replacement")
    monkeypatch.setattr(native, "protect_record", lambda *_a, **_k: pytest.fail("must reject before decrypt"))
    with pytest.raises(ContinuityHold, match="LOCAL_SEAL_CHANGED"):
        adapter.verify(771)


def test_identity_drift_during_console_approval_leaves_no_enrollment(monkeypatch, tmp_path, observed, binding):
    adapter, _ = adapter_fixture(monkeypatch, tmp_path, observed, binding)
    prepared = adapter.prepare(771)
    def drift(_):
        observed["process"]["token"]["session_id"] += 1
    monkeypatch.setattr(native, "console_approval", drift)
    with pytest.raises(ContinuityHold):
        adapter.approve(771, prepared["proposal_sha256"])
    assert not (tmp_path / "state/enrollment.sealed").exists()


@pytest.mark.skipif(os.name != "nt", reason="Native Windows query-only fixture")
def test_real_native_process_start_exit_raw_streams_without_wmi(monkeypatch):
    def unavailable_bridge(*_a, **_k):
        raise AssertionError("No subprocess/CIM bridge is permitted for kernel evidence")
    monkeypatch.setattr(subprocess, "run", unavailable_bridge)
    code = "import sys;sys.stdout.buffer.write(b'native-fixture-start\\n');sys.stdout.flush();sys.stdin.buffer.read(1);sys.stderr.buffer.write(b'fixture-stderr\\n');sys.exit(7)"
    with subprocess.Popen([sys.executable, "-I", "-B", "-S", "-c", code],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            assert child.stdout.readline() == b"native-fixture-start\n"
            with native.kernel.open_process(child.pid) as process:
                boot = native.boot_identity()
                start = native.retain_start(process, boot)
                identity = {key: start[key] for key in ("pid", "creation_100ns", "image", "token")}
                assert identity["pid"] == child.pid and identity["creation_100ns"] > enrollment.EPOCH
                assert os.path.samefile(identity["image"], sys.executable)
                assert native.bind_terminal(process, start)["status"] == "RUNNING_HANDLE_OBSERVED"
                stdout, stderr = child.communicate(b"x", timeout=15)
                result = native.bind_terminal(process, start, wait_ms=1000)
                assert result["status"] == "EXITED_HANDLE_OBSERVED"
                assert result["terminal"]["exit_code"] == 7 and child.returncode == 7
                assert stdout == b"" and stderr == b"fixture-stderr\n"
                print("NATIVE_FIXTURE_RECEIPT=" + json.dumps({"start": start, "result": result,
                    "stdout_utf8": "native-fixture-start\n", "stderr_utf8": stderr.decode("utf8"),
                    "enrollment_or_activation_proven": False}, sort_keys=True))
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)


@pytest.mark.skipif(os.name != "nt", reason="Native Windows query-only fixture")
def test_actual_native_boot_raw_samples_and_environment_machine_not_authority(monkeypatch):
    boot = native.boot_identity()
    machine = native.machine_name()
    monkeypatch.setenv("COMPUTERNAME", "FORGED-HOST")
    assert native.machine_name() == machine
    current = native.boot_identity()
    assert all(current[k] == boot[k] for k in ("boot_id", "firmware", "method"))
    print("NATIVE_BOOT_RECEIPT=" + json.dumps({"machine": machine, "boot": boot}, sort_keys=True))


@pytest.mark.skipif(os.name != "nt", reason="Native Windows test-only nonsecret seal")
def test_actual_current_user_seal_tamper_and_raw_json_are_rejected():
    raw = b'{"fixture":"nonsecret test data; never an enrollment"}\n'
    try:
        sealed = native.protect_record(raw)
    except ContinuityHold as exc:
        # A sandbox cannot certify the actual owner's DPAPI. Preserve the
        # explicit unsupported authority boundary for independent native QA.
        print("NATIVE_SEAL_HELD=" + json.dumps({"reason": str(exc), "native_error": native.c.get_last_error()}))
        pytest.skip("Native current-user DPAPI unavailable; independent ordinary-owner fixture required")
    assert native.protect_record(sealed, unprotect=True) == raw
    tampered = sealed[:-1] + bytes([sealed[-1] ^ 1])
    for invalid in (raw, tampered):
        with pytest.raises(ContinuityHold, match="SEAL_UNAVAILABLE"):
            native.protect_record(invalid, unprotect=True)


@pytest.mark.skipif(os.name != "nt", reason="Read-only native ACL fixture")
def test_actual_file_handle_acl_is_queried_and_never_changed(tmp_path):
    path = tmp_path / "nonsecret-native-acl-fixture.txt"
    path.write_bytes(b"native fixture bytes\n")
    with native.kernel.open_process(os.getpid()) as process:
        sid = native.token_identity(process.handle)["sid"]
    try:
        with native.locked_path(path, sid) as (handle, info):
            assert native.read_handle(handle) == b"native fixture bytes\n"
            assert info["security"]["owner"] == sid
            print("NATIVE_ACL_FIXTURE=" + json.dumps({"status": "READ_ONLY_VERIFIED", "file_id": info["index"]}))
    except ContinuityHold as exc:
        assert str(exc) in {"PORTABLE_PATH_OWNER_MISMATCH", "PORTABLE_PATH_SHARED_WRITE",
                           "PORTABLE_ACL_READ_UNAVAILABLE", "PORTABLE_LOCAL_PATH_UNAVAILABLE"}
        print("NATIVE_ACL_FIXTURE=" + json.dumps({"status": "HELD_NATIVE_AUTHORITY", "reason": str(exc)}))


def test_bootstrap_rejects_unexpected_stderr(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("portable_bootstrap_fixture", ROOT / enrollment.GUARD)
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    monkeypatch.setattr(bootstrap, "ordinary_path", lambda _: SimpleNamespace(st_mode=0o040000))
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *_a, **_k: SimpleNamespace(stdout=b"a\nb\n", stderr=b"unexpected warning"))
    with pytest.raises(ValueError, match="UNEXPECTED_STDERR"):
        bootstrap.exact_source(tmp_path)


def test_no_cim_or_scheduler_mutation_in_portable_guard():
    files = (ROOT / enrollment.GUARD, Path(enrollment.__file__), Path(native.__file__))
    text = "\n".join(path.read_text("utf8") for path in files)
    for forbidden in ("Get-CimInstance", "Schedule.Service", "RegisterTaskDefinition", "SetSecurityInfo", "AdjustTokenPrivileges"):
        assert forbidden not in text


def test_protected_authority_ignores_inherited_github_host(monkeypatch):
    monkeypatch.setenv("GH_HOST", "untrusted.invalid")
    calls = []
    def output(argv, **_):
        calls.append(argv)
        return b'{"fixture":true}'
    monkeypatch.setattr(enrollment.legacy, "_output", output)
    assert enrollment.github("repos/tlyoon/MicroGen_AI_Web/branches/main") == {"fixture": True}
    assert calls[0][1:6] == ["api", "--hostname", "github.com", "--method", "GET"]
    with pytest.raises(ContinuityHold, match="OUTSIDE_PROJECT"):
        enrollment.github("repos/unrelated/project/branches/main")


@pytest.mark.parametrize("fault", [None, "ref", "object", "ancestry"])
def test_concrete_github_source_recovery_requires_exact_ref_object_and_ancestry(monkeypatch, fault):
    def read(path):
        if "/git/ref/" in path:
            return {"ref": "refs/heads/candidate", "object": {"type": "commit", "sha": "d" * 40 if fault == "ref" else "b" * 40}}
        if "/git/commits/" in path:
            return {"sha": "b" * 40, "tree": {"sha": None if fault == "object" else "c" * 40}}
        assert "/compare/" in path
        return {"status": "behind" if fault == "ancestry" else "ahead", "merge_base_commit": {"sha": "a" * 40}}
    monkeypatch.setattr(enrollment, "github", read)
    if fault is None:
        assert enrollment.github_candidate_proof("refs/heads/candidate", "b" * 40, "a" * 40) == {
            "sha": "b" * 40, "tree": "c" * 40, "base": "a" * 40}
    else:
        with pytest.raises(ContinuityHold):
            enrollment.github_candidate_proof("refs/heads/candidate", "b" * 40, "a" * 40)


@pytest.mark.parametrize("fault", ["native_status", "boot_length", "guid", "firmware", "clock_status", "clock_length", "boot_time"])
def test_native_boot_abi_denied_truncated_or_ambiguous_data_holds(monkeypatch, fault):
    def query(kind, buffer, size, returned):
        native.c.cast(returned, native.c.POINTER(native.w.ULONG))[0] = size
        if kind == 90:
            raw = bytearray(32)
            raw[:16] = bytes(16) if fault == "guid" else native.uuid.UUID("0213384d-681a-420d-af19-68ab183e1081").bytes_le
            struct.pack_into("<I", raw, 16, 0 if fault == "firmware" else 2)
            native.c.memmove(buffer, bytes(raw), 32)
            if fault == "boot_length": native.c.cast(returned, native.c.POINTER(native.w.ULONG))[0] = 24
            return -1 if fault == "native_status" else 0
        assert kind == 3
        native.c.memmove(buffer, struct.pack("<qq", 0 if fault == "boot_time" else T - 100, T), 16)
        if fault == "clock_length": native.c.cast(returned, native.c.POINTER(native.w.ULONG))[0] = 24
        return -1 if fault == "clock_status" else 0
    monkeypatch.setattr(native, "dll", lambda _: None)
    monkeypatch.setattr(native, "api", lambda *_: query)
    with pytest.raises(ContinuityHold, match="PORTABLE_KERNEL_BOOT"):
        native.boot_identity()


@pytest.mark.skipif(os.name != "nt", reason="Native console redirection fixture")
def test_actual_redirected_console_cannot_supply_owner_approval():
    code = ("import sys;sys.path.insert(0," + repr(str(ROOT)) + ");"
            "from selenium_pipeline.development_windows_owner_evidence_v1 import console_approval;"
            "console_approval('a'*64)")
    result = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", code],
                            input=b"APPROVE PORTABLE OWNER READBACK " + b"a" * 64 + b"\n",
                            capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode != 0 and b"PORTABLE_NATIVE_CONSOLE_APPROVAL_REQUIRED" in result.stderr
    assert not result.stdout
    print("NATIVE_CONSOLE_REDIRECTION_RECEIPT=" + json.dumps({"exit_code": result.returncode,
        "stdout_sha256": native.digest(result.stdout), "stderr_utf8": result.stderr.decode("utf8")}, sort_keys=True))


def shifted_sample(value, delta):
    value = copy.deepcopy(value)
    raw = bytearray.fromhex(value["class3_hex"])
    boot, current = struct.unpack_from("<qq", raw)
    struct.pack_into("<qq", raw, 0, boot + delta, current + delta)
    value["class3_hex"] = raw.hex()
    value["boot"]["boot_time_100ns"] += delta
    return value


@pytest.mark.parametrize("delta", [33405, -33405, 3600 * 10000000, -3600 * 10000000])
def test_real_retained_object_certifies_observed_bias_delta_without_clock_change(monkeypatch, delta):
    if native.machine_name() != "HP":
        pytest.skip("HP-only bias recovery authorization")
    from selenium_pipeline import development_retained_process_continuity_v1 as continuity
    incident = json.loads((ROOT / "tests/fixtures/hp_independent_qa_20261212/retained_boot_incident.json").read_bytes())
    assert incident["post_failure_boot_time_100ns"] - incident["start_boot_time_100ns"] == 33405
    assert incident["post_failure_sample_is_failed_terminal_sample"] is False
    assert incident["terminal_status"] == "UNCERTAIN" and not incident["old_lost_handle_continuity_recoverable"]
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import sys;print('ready',flush=True);sys.stdin.buffer.read(1);sys.exit(7)"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        assert child.stdout.readline() == b"ready\r\n"
        with native.kernel.open_process(child.pid) as process:
            start = native.retain_start(process, native.boot_identity())
            original = continuity.sample
            # Fault injection at the sample boundary, with real retained object,
            # token, image, controller, wait and exit APIs. No system clock edit.
            monkeypatch.setattr(continuity, "sample", lambda: shifted_sample(original(), delta))
            running = native.bind_terminal(process, start)
            assert running["status"] == "RUNNING_HANDLE_OBSERVED"
            assert running["continuity"]["same_child_object"] is True
            assert running["continuity"]["start"]["sample"]["boot"] == start["boot"]
            assert running["continuity"]["end"]["boot"] != start["boot"]
            child.communicate(b"x", timeout=15)
            terminal = native.bind_terminal(process, start)
            assert terminal["terminal"]["exit_code"] == child.returncode == 7
            assert terminal["continuity"]["same_live_controller_object"] is True
            print("NATIVE_RETAINED_BIAS_FIXTURE=" + json.dumps(terminal, sort_keys=True))
            # Persistent proposals still reject exactly the same drift.
            monkeypatch.undo()
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=10)


@pytest.mark.parametrize("fault", ["guid", "firmware", "method", "qpc", "interrupt_100ns", "unbiased_100ns", "tick_ms",
                                  "frequency", "raw", "wrong_handle", "wrong_anchor", "pid", "creation", "token", "image",
                                  "tampered_start", "lost_binding", "closed_binding", "copied_process"])
def test_native_retained_continuity_adverse_evidence_holds(monkeypatch, fault):
    from selenium_pipeline import development_retained_process_continuity_v1 as continuity
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time;time.sleep(30)"],
                             creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with native.kernel.open_process(child.pid) as process:
            start = native.retain_start(process, native.boot_identity())
            retained = process._portable_binding
            original_sample = continuity.sample
            def adverse():
                value = original_sample()
                if fault in ("guid", "firmware", "method"):
                    if fault == "guid":
                        value["boot"]["boot_id"] = "0213384d-681a-420d-af19-68ab183e1081"
                        raw = bytearray.fromhex(value["class90_hex"])
                        raw[:16] = native.uuid.UUID(value["boot"]["boot_id"]).bytes_le
                        value["class90_hex"] = raw.hex()
                    elif fault == "firmware":
                        value["boot"]["firmware"] = 1 if value["boot"]["firmware"] == 2 else 2
                        raw = bytearray.fromhex(value["class90_hex"])
                        struct.pack_into("<I", raw, 16, value["boot"]["firmware"])
                        value["class90_hex"] = raw.hex()
                    else: value["boot"]["method"] = "changed"
                if fault in ("qpc", "interrupt_100ns", "unbiased_100ns", "tick_ms"):
                    value[fault] = retained.first[fault] - 1
                if fault == "frequency": value["qpc_frequency"] += 1
                if fault == "raw": value["class3_hex"] = "00"
                return value
            monkeypatch.setattr(continuity, "sample", adverse)
            if fault == "wrong_handle": process.handle = retained.current
            if fault == "wrong_anchor": retained.anchor = retained.controller
            if fault == "pid": process.pid += 1
            if fault == "creation": start["creation_100ns"] += 1
            if fault == "tampered_start": start["boot"]["boot_time_100ns"] += 33405
            if fault == "lost_binding": process._portable_binding = None
            if fault == "closed_binding": retained.close()
            if fault == "copied_process": process = native.kernel.Process(process.kernel, process.handle, process.pid);process._portable_binding = retained
            if fault in ("token", "image"):
                identity = native.process_identity
                def altered(p, **kw):
                    result = identity(p, **kw)
                    if p is process:
                        if fault == "token": result["token"]["session_id"] += 1
                        else: result["image"] = "wrong.exe"
                    return result
                monkeypatch.setattr(native, "process_identity", altered)
            with pytest.raises((ContinuityHold, ValueError)):
                native.bind_terminal(process, start)
            retained.close()
    finally:
        child.kill()
        child.wait(timeout=10)


def test_reopened_pid_cannot_restore_original_native_binding():
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time;time.sleep(30)"],
                             creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        with native.kernel.open_process(child.pid) as process:
            start = native.retain_start(process, native.boot_identity())
        with native.kernel.open_process(child.pid) as reopened:
            # Same PID and creation, no original live binding: also the reboot/
            # controller-loss case even when a loader GUID and uptime recur.
            with pytest.raises(ContinuityHold, match="ORIGINAL_RETAINED_HANDLE"):
                native.bind_terminal(reopened, start)
    finally:
        child.kill()
        child.wait(timeout=10)


def test_hp_volume_root_exception_never_applies_to_controlled_or_shared_paths():
    root_rows = [{"type": 0, "flags": 8, "mask": native.WRITE, "sid": "S-1-5-11"},
                 {"type": 0, "flags": 0, "mask": 0x1200a9, "sid": "S-1-5-32-545"}]
    native.validate_acl(native.TRUSTED_INSTALLER, root_rows, SID, ancestor=True, hp_volume_root=True)
    for extra in (0x40, 0x10000, 0x40000, 0x80000, 0x40000000):
        with pytest.raises(ContinuityHold):
            native.validate_acl(native.TRUSTED_INSTALLER, root_rows + [
                {"type": 0, "flags": 0, "mask": extra, "sid": "S-1-1-0"}], SID, ancestor=True, hp_volume_root=True)
    with pytest.raises(ContinuityHold):
        native.validate_acl(native.TRUSTED_INSTALLER, root_rows, SID, ancestor=True)
    with pytest.raises(ContinuityHold):
        native.validate_acl(SID, root_rows, SID)
    with pytest.raises(ContinuityHold, match="VOLUME_ROOT_SCOPE"):
        with native.locked_path(ROOT, SID, directory=True, ancestor=True, hp_volume_root=True):
            pytest.fail("Non-root scope cannot be admitted")


def test_actual_hp_volume_root_readonly_native_acl():
    if native.machine_name() != "HP":
        pytest.skip("HP-only volume root authorization")
    with native.kernel.open_process(os.getpid()) as process:
        sid = native.token_identity(process.handle)["sid"]
    with native.locked_path(Path("C:/"), sid, directory=True, ancestor=True, hp_volume_root=True) as (_, info):
        assert info["security"]["owner"] == native.TRUSTED_INSTALLER
        print("NATIVE_HP_ROOT_ACL=" + json.dumps(info, sort_keys=True))


def test_independent_native_timer_probe_brackets_raw_windows_samples():
    from selenium_pipeline import development_retained_process_continuity_v1 as continuity
    # A separate isolated implementation imports no project code. It reads only
    # the fixed Windows APIs; the native values are retained in stdout.
    probe = r'''
import ctypes as c, json
from ctypes import wintypes as w
k=c.WinDLL('kernel32',winmode=0x800)
n=c.WinDLL('ntdll',winmode=0x800)
r=c.WinDLL('api-ms-win-core-realtime-l1-1-2',winmode=0x800)
counter=c.c_longlong();frequency=c.c_longlong();interrupt=c.c_ulonglong();unbiased=c.c_ulonglong()
k.QueryPerformanceCounter.argtypes=[c.POINTER(c.c_longlong)];k.QueryPerformanceCounter.restype=w.BOOL
k.QueryPerformanceFrequency.argtypes=[c.POINTER(c.c_longlong)];k.QueryPerformanceFrequency.restype=w.BOOL
assert k.QueryPerformanceCounter(c.byref(counter)) and k.QueryPerformanceFrequency(c.byref(frequency))
r.QueryInterruptTimePrecise.argtypes=[c.POINTER(c.c_ulonglong)];r.QueryInterruptTimePrecise.restype=None
r.QueryUnbiasedInterruptTimePrecise.argtypes=[c.POINTER(c.c_ulonglong)];r.QueryUnbiasedInterruptTimePrecise.restype=None
r.QueryInterruptTimePrecise(c.byref(interrupt));r.QueryUnbiasedInterruptTimePrecise(c.byref(unbiased))
k.GetTickCount64.argtypes=[];k.GetTickCount64.restype=c.c_ulonglong
n.NtQuerySystemInformation.argtypes=[c.c_int,c.c_void_p,w.ULONG,c.POINTER(w.ULONG)];n.NtQuerySystemInformation.restype=c.c_long
raw={}
for kind,size in [(90,32),(3,48)]:
    data=c.create_string_buffer(size);length=w.ULONG()
    assert n.NtQuerySystemInformation(kind,data,size,c.byref(length))==0 and length.value==size
    raw[str(kind)]=data.raw.hex()
print(json.dumps(dict(qpc=counter.value,qpc_frequency=frequency.value,interrupt_100ns=interrupt.value,
    unbiased_100ns=unbiased.value,tick_ms=k.GetTickCount64(),raw=raw)))
'''
    before = continuity.sample()
    result = subprocess.run([sys.executable, "-I", "-B", "-S", "-c", probe], capture_output=True,
                            timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    after = continuity.sample()
    assert result.returncode == 0 and not result.stderr
    independent = json.loads(result.stdout)
    assert independent["qpc_frequency"] == before["qpc_frequency"] == after["qpc_frequency"]
    for key in ("qpc", "interrupt_100ns", "unbiased_100ns", "tick_ms"):
        assert before[key] <= independent[key] <= after[key]
    assert len(bytes.fromhex(independent["raw"]["90"])) == 32
    assert len(bytes.fromhex(independent["raw"]["3"])) == 48
    print("NATIVE_SEPARATE_TIMER_PROBE=" + json.dumps({"before": before, "independent": independent, "after": after}, sort_keys=True))


def standing_approval(observed, binding):
    p = enrollment.build_proposal(observed, binding, created=T, nonce="1"*64, standing=True)
    approval, active, original, intent = approval_fixture(p, observed)
    approval["operation"] = "enroll_standing_identity_readback_only"
    return p, approval, active, original, intent


def test_standing_grant_readback_survives_legacy_two_hour_expiry(observed, binding):
    p, *args = standing_approval(observed, binding)
    assert p["expires_100ns"]-T == enrollment.STANDING_MAX_LIFETIME
    assert p["allowed_operations"] == ["identity_readback"]
    assert not p["scheduler_activation_authorized"] and not p["model_sends_authorized"]
    for i in (1, 9, 96, 1000, 2800):
        current = T + i*900*10000000
        v = enrollment.validate_enrollment(*args, observed, binding, current)
        lease = enrollment.lease_expiry(p, v, current)
        assert current < lease <= min(p["expires_100ns"], current+enrollment.MAX_LIFETIME)
    current = p["expires_100ns"]-1
    v = enrollment.validate_enrollment(*args, observed, binding, current)
    assert enrollment.lease_expiry(p, v, current) == p["expires_100ns"]
    with pytest.raises(ContinuityHold,match="STALE_OR_CLOCK_ROLLBACK"):
        enrollment.validate_enrollment(*args, observed, binding, p["expires_100ns"])


@pytest.mark.parametrize("fault", ["source","session","boot","sid","scope","old-approval","expiry","lease-hash"])
def test_standing_grant_rejects_expansion_or_changed_authority(observed,binding,fault):
    p, *args = standing_approval(observed,binding)
    current=T+enrollment.MAX_LIFETIME+10
    if fault=="source": binding["main"]="f"*40
    if fault=="session": observed["process"]["token"]["session_id"]+=1
    if fault=="boot": observed["boot"]["boot_time_100ns"]+=1
    if fault=="sid": observed["process"]["token"]["sid"]="S-1-5-21-11-22-33-1009"
    if fault=="scope": args[0]["proposal"]["model_sends_authorized"]=True
    if fault=="old-approval": args[0]["operation"]="enroll_identity_readback_only"
    if fault=="expiry": args[0]["proposal"]["expires_100ns"]+=1
    if fault=="lease-hash":
        v=enrollment.validate_enrollment(*args,observed,binding,current)
        v["proposal_sha256"]="f"*64
        with pytest.raises(ContinuityHold,match="VERIFIED_GRANT_REQUIRED"):
            enrollment.lease_expiry(p,v,current)
        return
    with pytest.raises(ContinuityHold):
        enrollment.validate_enrollment(*args,observed,binding,current)


def test_standing_revocation_marker_holds_even_if_malformed(tmp_path):
    enrollment.require_not_revoked(tmp_path)
    (tmp_path/enrollment.REVOCATION).write_bytes(b"invalid")
    with pytest.raises(ContinuityHold,match="GRANT_REVOKED"):
        enrollment.require_not_revoked(tmp_path)


def test_standing_grant_requires_registered_policy(monkeypatch,observed,binding):
    monkeypatch.setattr(enrollment,"lookup_mechanism",lambda *a:None)
    with pytest.raises(ContinuityHold,match="STANDING_GRANT_NOT_REGISTERED"):
        enrollment.build_proposal(observed,binding,created=T,nonce="1"*64,standing=True)
