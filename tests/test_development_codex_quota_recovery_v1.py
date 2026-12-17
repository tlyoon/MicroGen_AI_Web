"""Offline quota recovery protocol and one-resume faults; no Codex process."""
from dataclasses import asdict, replace
import copy
import io
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from selenium_pipeline import development_codex_quota_recovery_v1 as m
from selenium_pipeline import development_hp_bounded_launcher_v1 as launcher
from selenium_pipeline import development_windows_owner_evidence_v1 as native

NOW = 1900000000
SESSION = "11111111-2222-3333-4444-555555555555"


def response(primary=0, secondary=42):
    bucket = dict(limitId="codex", limitName=None, rateLimitReachedType=None,
        primary=dict(usedPercent=primary, windowDurationMins=300, resetsAt=NOW+1800),
        secondary=dict(usedPercent=secondary, windowDurationMins=10080, resetsAt=NOW+3600))
    return dict(id=6, result=dict(rateLimits=bucket, ordinaryUsageAllowed=True, spendControl=None))


def receipt(value=None, **kwargs):
    return m.budget_receipt(m.encode(response() if value is None else value), binding_sha256="a"*64,
        approval_sha256="b"*64, observed_at=NOW, now=NOW, **kwargs)


def test_returned_actual_allowance_is_typed_and_excludes_identifiers_or_credits():
    value = response()
    value["result"]["rateLimits"]["credits"] = {"balance": "private-fixture-balance", "accountId": "private-fixture-id"}
    value["result"]["rateLimitResetCredits"] = {"availableCount": 100}
    result = receipt(value)
    assert result.ordinary_usage_allowed and result.primary_used_percent == 0 and result.secondary_used_percent == 42
    assert result.expires_at == NOW+60
    assert "private-fixture" not in json.dumps(asdict(result))
    assert "account" not in json.dumps(asdict(result)).lower()


@pytest.mark.parametrize("fault", ["missing", "error", "wrong-id", "null", "unknown", "primary-null", "secondary-null", "bool-used", "nan-used", "negative", "over100", "reset-past", "bool-reset", "duration", "allowance-string", "bucket-conflict", "bucket-missing", "no-reached-state"])
def test_invalid_rate_limit_response_never_proves_allowance(fault):
    value = response()
    result, bucket = value["result"], value["result"]["rateLimits"]
    if fault == "missing": value = {}
    if fault == "error": value = dict(id=6, error=dict(code=1))
    if fault == "wrong-id": value["id"] = 0
    if fault == "null": value["result"] = None
    if fault == "unknown": result["unknownSpendPolicy"] = True
    if fault == "primary-null": bucket["primary"] = None
    if fault == "secondary-null": bucket["secondary"] = None
    if fault == "bool-used": bucket["primary"]["usedPercent"] = True
    if fault == "nan-used": bucket["primary"]["usedPercent"] = float("nan")
    if fault == "negative": bucket["primary"]["usedPercent"] = -1
    if fault == "over100": bucket["primary"]["usedPercent"] = 101
    if fault == "reset-past": bucket["primary"]["resetsAt"] = NOW
    if fault == "bool-reset": bucket["primary"]["resetsAt"] = True
    if fault == "duration": bucket["primary"]["windowDurationMins"] = 0
    if fault == "allowance-string": result["ordinaryUsageAllowed"] = "true"
    if fault == "bucket-conflict": result["rateLimitsByLimitId"] = {"codex": {**bucket, "limitName": "changed"}}
    if fault == "bucket-missing": result["rateLimitsByLimitId"] = {}
    if fault == "no-reached-state": del bucket["rateLimitReachedType"]
    with pytest.raises((ValueError, TypeError)):
        receipt(value)


@pytest.mark.parametrize("fault", ["primary-exhausted", "secondary-exhausted", "denied", "reached", "spend", "monthly"])
def test_exhaustion_or_spend_hold_cannot_be_cleared_by_clock_or_paid_credits(fault):
    value = response(100 if fault == "primary-exhausted" else 0, 100 if fault == "secondary-exhausted" else 42)
    value["result"]["rateLimits"]["credits"] = {"unlimited": True, "hasCredits": True}
    if fault == "denied": value["result"]["ordinaryUsageAllowed"] = False
    if fault == "reached": value["result"]["rateLimits"]["rateLimitReachedType"] = "workspace"
    if fault == "spend": value["result"]["spendControl"] = {"allowed": True}
    if fault == "monthly": value["result"]["effectiveMonthlyCreditLimit"] = 100
    assert receipt(value).ordinary_usage_allowed is False


def test_duplicate_json_missing_bytes_and_expired_response_fail_closed():
    for raw in (b"", b"not json", b'{"id":6,"id":6,"result":{}}', b"x"*65537):
        with pytest.raises(ValueError):
            m.budget_receipt(raw, binding_sha256="a"*64, approval_sha256="b"*64, observed_at=NOW, now=NOW)
    with pytest.raises(ValueError, match="EXPIRED"):
        m.budget_receipt(m.encode(response()), binding_sha256="a"*64, approval_sha256="b"*64, observed_at=NOW, now=NOW+31)


def observed_0160_response():
    # Schema observed from real read-only RPC; identifiers and balances are
    # synthetic, timestamps relative to the fixture clock. No account data.
    value = response()
    result = value["result"]
    bucket = result["rateLimits"]
    bucket.update(normalModelSlug=None, credits={"hasCredits":False,"unlimited":False,"balance":"0"},
                  individualLimit=None, spendControlReached=False, planType="plus")
    result.update(rateLimitsByLimitId={"codex":copy.deepcopy(bucket)},
                  rateLimitResetCredits={"availableCount":0,"credits":[]},
                  accountId="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", rateLimitUpsell=None)
    return value


def test_observed_live_account_schema_admits_ordinary_allowance_without_identity():
    result = receipt(observed_0160_response())
    assert result.ordinary_usage_allowed and result.primary_used_percent == 0
    assert result.secondary_used_percent == 42 and result.spend_control == "NONE_OBSERVED"
    serialized = json.dumps(asdict(result))
    assert "aaaaaaaa-bbbb" not in serialized and "accountId" not in serialized


@pytest.mark.parametrize("fault", ["spend-reached", "individual-limit", "explicit-denial", "exhausted"])
def test_observed_live_schema_retains_actual_spend_and_allowance_denials(fault):
    value = observed_0160_response()
    result, bucket = value["result"], value["result"]["rateLimits"]
    if fault == "spend-reached": bucket["spendControlReached"] = True
    if fault == "individual-limit": bucket["individualLimit"] = {"unreviewed":True}
    if fault == "explicit-denial": result["ordinaryUsageAllowed"] = False
    if fault == "exhausted": bucket["primary"]["usedPercent"] = 100
    result["rateLimitsByLimitId"]["codex"] = copy.deepcopy(bucket)
    assert not receipt(value).ordinary_usage_allowed


@pytest.mark.parametrize("fault", ["missing-spend","null-spend","string-spend","missing-allowance","bad-account","unknown-upsell","extra-field","conflicting-bucket"])
def test_observed_live_schema_uncertainty_holds_before_resume(fault):
    value = observed_0160_response()
    result, bucket = value["result"], value["result"]["rateLimits"]
    if fault == "missing-spend": del bucket["spendControlReached"]
    if fault == "null-spend": bucket["spendControlReached"] = None
    if fault == "string-spend": bucket["spendControlReached"] = "false"
    if fault == "missing-allowance": del result["ordinaryUsageAllowed"]
    if fault == "bad-account": result["accountId"] = "not-a-uuid"
    if fault == "unknown-upsell": result["rateLimitUpsell"] = {"unknown":True}
    if fault == "extra-field": result["unknownSpendControl"] = False
    if fault != "conflicting-bucket": result["rateLimitsByLimitId"]["codex"] = copy.deepcopy(bucket)
    else: result["rateLimitsByLimitId"]["codex"]["spendControlReached"] = True
    with pytest.raises(ValueError): receipt(value)


class Transport:
    def __init__(self, raw=None): self.raw, self.calls = raw or m.encode(response()), []
    def exchange(self, executable, cwd, **kwargs):
        self.calls.append((executable, cwd, kwargs))
        return self.raw


def test_read_only_probe_intent_readback_and_restart_without_native_launch(tmp_path):
    exe, cwd, folder = tmp_path/"codex.exe", tmp_path/"source", tmp_path/"probe"
    exe.write_bytes(b"never executed fixture")
    cwd.mkdir(); folder.mkdir()
    transport = Transport()
    kwargs = dict(executable=exe, executable_sha256=m.sha(exe.read_bytes()), cwd=cwd, folder=folder,
        binding_sha256="a"*64, approval_sha256="b"*64, verify_authority=lambda: True, clock=lambda: NOW, transport=transport)
    result = m.read_budget(**kwargs)
    intent = m.read_record(folder/"probe.intent.json")
    assert intent["methods"] == [m.INITIALIZE, m.INITIALIZED, m.READ] and intent["model_requests"] == 0
    assert intent["argv"] == [str(exe), "app-server", "--listen", "stdio://"]
    assert m.read_record(folder/"budget.receipt.json") == asdict(result)
    with pytest.raises(ValueError, match="NO_REPLAY"): m.read_budget(**kwargs)
    assert len(transport.calls) == 1


@pytest.mark.parametrize("fault", ["hash", "authority", "overlap", "native-error", "missing-response"])
def test_probe_failure_keeps_original_intent_and_never_calls_model(tmp_path, fault):
    exe, cwd, folder = tmp_path/"codex.exe", tmp_path/"source", tmp_path/"probe"
    exe.write_bytes(b"never executed fixture"); cwd.mkdir(); folder.mkdir()
    transport = Transport()
    if fault == "missing-response": transport.raw = b""
    if fault == "native-error":
        def rejected(*_a, **_k): raise PermissionError("fixture denied")
        transport.exchange = rejected
    with pytest.raises((ValueError, OSError)):
        m.read_budget(executable=exe, executable_sha256="0"*64 if fault == "hash" else m.sha(exe.read_bytes()),
            cwd=cwd, folder=cwd if fault == "overlap" else folder, binding_sha256="a"*64,
            approval_sha256="b"*64, verify_authority=lambda: fault != "authority", clock=lambda: NOW, transport=transport)
    assert not (folder/"budget.receipt.json").exists()
    if fault in ("native-error", "missing-response"): assert (folder/"probe.intent.json").is_file()
    else: assert transport.calls == []


@pytest.mark.parametrize("fault", [None, "remote-control", "rate-update", "missing-response", "invalid-json", "rpc-error", "unexpected-request", "nonzero-exit", "trailing-request", "duplicate-response"])
def test_native_stdio_is_direct_headless_contained_and_has_only_read_only_methods(tmp_path, monkeypatch, fault):
    # All native APIs and Popen are replaced BEFORE invoking the native adapter.
    # No Codex executable or any other child can be created by this test.
    class Input(io.BytesIO):
        def close(self): self.saved = self.getvalue()
    wire = json.dumps(response()).encode() + b'\n'
    if fault == "remote-control":
        wire = m.encode(dict(method="remoteControl/status/changed", params={"status": "disconnected"}, emittedAtMs=int(time.time()*1000))).replace(b'\n',b' ') + b'\n' + wire
    if fault == "rate-update":
        wire = b'{"method":"account/rateLimits/updated","params":{"rateLimits":{}}}\n'+wire
    if fault == "trailing-request": wire += b'{"id":10,"method":"account/chatgptAuthTokens/refresh"}\n'
    if fault == "duplicate-response": wire += wire
    if fault == "missing-response": wire = b''
    if fault == "invalid-json": wire = b'not json\n'
    if fault == "rpc-error": wire = b'{"id":6,"error":{"code":1}}\n'
    if fault == "unexpected-request": wire = b'{"id":10,"method":"account/chatgptAuthTokens/refresh"}\n'
    class Child:
        _handle = 9
        stdin, stdout, stderr = Input(), io.BytesIO(b'{"id":0,"result":{}}\n'+wire), io.BytesIO()
        def wait(self, **_kwargs): return 1 if fault == "nonzero-exit" else 0
        def poll(self): return 0
    calls = []
    def popen(argv, **kwargs):
        calls.append((argv, kwargs)); return Child()
    def api(_dll, name, *_signature):
        if name == "CreateJobObjectW": return lambda *_: 7
        if name == "NtResumeProcess": return lambda *_: 0
        if name == "SetInformationJobObject":
            def contained(_job, _kind, ptr, _size):
                assert ptr._obj.basic.ActiveProcessLimit == 1 and ptr._obj.basic.LimitFlags == 0x2008
                return True
            return contained
        return lambda *_: True
    monkeypatch.setattr(native, "dll", lambda name: name)
    monkeypatch.setattr(native, "api", api)
    monkeypatch.setattr(subprocess, "Popen", popen)
    exe = tmp_path/"codex.exe"
    if fault in (None, "remote-control", "rate-update"):
        raw = m.NativeReadOnlyStdio().exchange(exe, tmp_path)
        assert json.loads(raw) == response()
    else:
        with pytest.raises(ValueError): m.NativeReadOnlyStdio().exchange(exe, tmp_path)
    assert calls[0][0] == [str(exe), "app-server", "--listen", "stdio://"]
    assert calls[0][1]["shell"] is False and calls[0][1]["creationflags"] & subprocess.CREATE_NO_WINDOW
    assert [json.loads(line) for line in Child.stdin.saved.splitlines()] == [m.INITIALIZE, m.INITIALIZED, m.READ]


def test_exact_passive_notifications_never_establish_allowance_or_create_rpc():
    protocol = m.ReadOnlyProtocol(clock=lambda: NOW)
    protocol.accept(b'{"id":0,"result":{}}', 0)
    assert protocol.accept(m.encode(dict(method="remoteControl/status/changed", params={"status": {"connected":False}}, emittedAtMs=NOW*1000)), 6) is None
    assert protocol.accept(m.encode(dict(method="account/rateLimits/updated", params={"rateLimits": {}})), 6) is None
    assert protocol.seen == {0}
    assert protocol.accept(m.encode(response()), 6) == m.encode(response())
    assert receipt().ordinary_usage_allowed
    assert [m.INITIALIZE["method"], m.INITIALIZED["method"], m.READ["method"]] == ["initialize", "initialized", "account/rateLimits/read"]


@pytest.mark.parametrize("fault", ["id", "null-id", "error", "result", "extra", "unknown-method", "missing-params", "params-list", "missing-time", "bool-time", "old-time", "future-time", "depth", "nodes", "string", "flood", "before-init", "decreasing-time", "duplicate-key"])
def test_passive_notification_adversaries_fail_closed(fault):
    protocol = m.ReadOnlyProtocol(clock=lambda: NOW)
    if fault != "before-init": protocol.accept(b'{"id":0,"result":{}}', 0)
    value = dict(method="remoteControl/status/changed", params={"status":"disconnected"}, emittedAtMs=NOW*1000)
    if fault in ("id", "null-id", "error", "result", "extra"): value[{"id":"id","null-id":"id","error":"error","result":"result","extra":"jsonrpc"}[fault]] = None if fault == "null-id" else 6
    if fault == "unknown-method": value["method"] = "remoteControl/approve"
    if fault == "missing-params": del value["params"]
    if fault == "params-list": value["params"] = []
    if fault == "missing-time": del value["emittedAtMs"]
    if fault == "bool-time": value["emittedAtMs"] = True
    if fault == "old-time": value["emittedAtMs"] -= 300001
    if fault == "future-time": value["emittedAtMs"] += 5001
    if fault == "depth":
        for _ in range(8): value["params"] = {"nested": value["params"]}
    if fault == "nodes": value["params"] = {str(i): list(range(32)) for i in range(8)}
    if fault == "string": value["params"] = {"x":"x"*2049}
    if fault == "flood":
        for _ in range(8): assert protocol.accept(m.encode(value), 6) is None
    if fault == "decreasing-time":
        protocol.accept(m.encode(value), 6)
        value["emittedAtMs"] -= 1
    raw = m.encode(value) if fault != "duplicate-key" else b'{"method":"remoteControl/status/changed","method":"remoteControl/status/changed","params":{},"emittedAtMs":1900000000000}'
    with pytest.raises(ValueError): protocol.accept(raw, 6)


@pytest.mark.parametrize("malformed", [False, True])
def test_real_native_stdio_standin_reproduces_dec17_notification_without_provider(tmp_path, monkeypatch, malformed):
    # Real Windows suspended process, job containment and JSONL pipes. Replace
    # only the executable with a harmless native Python protocol stand-in.
    original = subprocess.Popen
    payload = json.dumps(response())
    code = ("import sys,json,time; "
            "a=json.loads(sys.stdin.readline()); assert a['method']=='initialize'; "
            "print(json.dumps({'id':0,'result':{}}),flush=True); "
            "b=json.loads(sys.stdin.readline()); c=json.loads(sys.stdin.readline()); "
            "assert b=={'method':'initialized','params':{}} and c=={'id':6,'method':'account/rateLimits/read'}; "
            "n={'method':'remoteControl/status/changed','params':{'status':'disconnected'},'emittedAtMs':int(time.time()*1000)}; "
            + ("n['id']=99; " if malformed else "") +
            "print(json.dumps(n),flush=True); print(" + repr(payload) + ",flush=True); sys.stdin.read()")
    launches = []
    def standin(argv, **kwargs):
        assert argv == [str(tmp_path/"codex.exe"), "app-server", "--listen", "stdio://"]
        assert kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW and kwargs["creationflags"] & 4
        launches.append(argv)
        return original([sys.executable, "-I", "-B", "-c", code], **kwargs)
    monkeypatch.setattr(subprocess, "Popen", standin)
    if malformed:
        with pytest.raises(ValueError, match="UNEXPECTED_RPC"):
            m.NativeReadOnlyStdio().exchange(tmp_path/"codex.exe", tmp_path)
    else:
        assert json.loads(m.NativeReadOnlyStdio().exchange(tmp_path/"codex.exe", tmp_path)) == response()
    assert len(launches) == 1


class Ports:
    mock_effects = True
    def __init__(self, root):
        self.source = root/"source"; self.source.mkdir()
        self.exe = root/"codex.exe"; self.exe.write_bytes(b"never executed fixture")
        self.argv = [str(self.exe), "exec", "resume", SESSION, "--cd", str(self.source)]
        self.original = dict(task="fixture-quota-original", session=SESSION, owner_pc="HP", base="a"*40,
            source_sha256="b"*64, patch_sha256="c"*64, terminal_sha256="d"*64,
            approval_sha256="e"*64, policy_hashes={"contract": "f"*64},
            claim_ref="refs/heads/microgen-task-claims/fixture-quota-original", claim_sha="a"*40,
            terminal_reason="CODEX_USAGE_LIMIT", exit_code=1, definite_terminal=True,
            resume_argv_sha256=m.sha(m.encode(self.argv)), executable_sha256=m.sha(self.exe.read_bytes()))
        self.effects, self.fault, self.saved, self.clock, self.observations = [], None, None, NOW, 0
    def verify_original(self, original): return self.fault != "original" and original == self.original
    def verify_authority(self, original): return self.fault != "authority"
    def verify_state_root(self, root, original): return self.fault != "state-custody"
    def worktree(self, original): return self.source
    def now(self): return self.clock
    def resume_argv(self, original): return self.argv
    def reconcile(self, original):
        self.observations += 1
        snapshot = dict(binding_sha256=m.sha(m.encode(original)), source_sha256=original["source_sha256"],
            current_main_sha=original["base"], source_head_sha=original["base"],
            policy_hashes=original["policy_hashes"], claim_ref=original["claim_ref"], claim_sha=original["claim_sha"],
            session=original["session"], terminal_sha256=original["terminal_sha256"], uncertain_effect=False, worker_state="TERMINAL")
        if self.fault in ("source", "policy", "claim", "session", "terminal", "uncertain", "active", "unknown"):
            key, value = {"source": ("source_sha256", "0"*64), "policy": ("policy_hashes", {}), "claim": ("claim_sha", "0"*40),
                "session": ("session", "changed"), "terminal": ("terminal_sha256", "0"*64), "uncertain": ("uncertain_effect", True),
                "active": ("worker_state", "ACTIVE"), "unknown": ("worker_state", "UNKNOWN")}[self.fault]
            snapshot[key] = value
        if self.fault == "prelaunch-drift" and self.observations > 1: snapshot["source_sha256"] = "0"*64
        if self.fault == "main": snapshot["current_main_sha"] = "0"*40
        if self.fault == "head": snapshot["source_head_sha"] = "0"*40
        return snapshot
    def read_budget(self, original):
        self.effects.append("read-only-budget")
        result = m.budget_receipt(m.encode(response(100 if self.fault == "exhausted" else 0)),
            binding_sha256=m.sha(m.encode(original)), approval_sha256=original["approval_sha256"], observed_at=NOW, now=NOW)
        if self.fault == "missing-budget": return None
        if self.fault == "expired": self.clock = NOW+61
        return result
    def verify_budget(self, receipt, original): return self.fault != "unverified-budget"
    def launch_resume(self, original, argv, key):
        self.effects.append("resume-fixture-only")
        assert list(self.journal.glob("*.resume.intent.json"))  # Intent precedes launch.
        if self.fault == "launch-uncertain": raise TimeoutError("fixture uncertain")
        self.saved = dict(intent_sha256=key, session=original["session"], task=original["task"], claim_ref=original["claim_ref"],
                          state="ACTIVE", pid=123, creation_100ns=123456)
    def original_resume(self, original, key):
        self.effects.append("read-original-resume")
        return self.saved
    def verify_resume(self, value, original, key): return value is not None and self.fault != "unverified-start"


@pytest.fixture
def recovery(tmp_path):
    ports = Ports(tmp_path)
    journal = tmp_path/"journal"; journal.mkdir(); ports.journal = journal
    return m.QuotaResumeRecovery(journal, ports), ports


def test_same_session_returned_allowance_resumes_once_then_reads_original_on_restart(recovery):
    recovery, ports = recovery
    first = recovery.run(ports.original)
    assert first["status"] == "RESUME_ACTIVE" and not first["independent_acceptance"] and first["model_requests"] == 0
    assert ports.effects == ["read-only-budget", "resume-fixture-only", "read-original-resume"]
    ports.clock += 1000  # Expiry never launches another process.
    for _ in range(2): assert recovery.run(ports.original)["reconciled"] is True
    assert ports.effects.count("read-only-budget") == ports.effects.count("resume-fixture-only") == 1
    assert not any("claim" in effect for effect in ports.effects)
    ports.saved.update(state="TERMINAL", exit_code=1, terminal_sha256="9"*64)
    assert recovery.run(ports.original)["status"] == "RESUME_TERMINAL"
    assert ports.effects.count("resume-fixture-only") == 1


@pytest.mark.parametrize("fault", ["original", "authority", "state-custody", "source", "policy", "claim", "session", "terminal", "uncertain", "active", "unknown", "exhausted", "missing-budget", "expired", "unverified-budget", "prelaunch-drift", "main", "head"])
def test_bad_original_active_worker_drift_or_allowance_holds_before_resume_intent(recovery, fault):
    recovery, ports = recovery
    ports.fault = fault
    result = recovery.run(ports.original)
    assert result["status"] == "HELD" and result["model_requests"] == 0
    assert "resume-fixture-only" not in ports.effects and not list(ports.journal.glob("*.resume.intent.json"))


@pytest.mark.parametrize("fault", ["launch-uncertain", "unverified-start"])
def test_uncertain_launch_or_missing_start_is_never_replayed_after_restart(recovery, fault):
    recovery, ports = recovery
    ports.fault = fault
    first = recovery.run(ports.original)
    assert first["status"] == "HELD" and first["model_requests"] is None
    before = list(ports.effects)
    ports.fault = None
    second = recovery.run(ports.original)
    assert ports.effects.count("resume-fixture-only") == 1 and ports.effects.count("read-only-budget") == 1
    assert ports.effects[:len(before)] == before
    assert second["status"] == ("HELD" if fault == "launch-uncertain" else "RESUME_ACTIVE")


def test_original_identity_change_cannot_create_new_resume_for_same_task_session(recovery):
    recovery, ports = recovery
    assert recovery.run(ports.original)["status"] == "RESUME_ACTIVE"
    changed = copy.deepcopy(ports.original); changed["source_sha256"] = "0"*64
    assert recovery.run(changed)["status"] == "HELD"
    assert ports.effects.count("resume-fixture-only") == 1


def test_source_state_overlap_rejected_before_lock_or_any_journal(recovery):
    _, ports = recovery
    result = m.QuotaResumeRecovery(ports.source, ports).run(ports.original)
    assert result["status"] == "HELD" and list(ports.source.iterdir()) == [] and ports.effects == []


def test_existing_launcher_needs_explicit_new_native_ports_and_stays_disabled(tmp_path):
    class ExistingPorts: mock_effects = False
    value = launcher.BoundedLauncher(tmp_path, ExistingPorts()).recover_quota({})
    assert value["status"] == "HELD" and value["model_requests"] == 0
    assert launcher.capability_status()["quota_recovery_provisioned"] is False
