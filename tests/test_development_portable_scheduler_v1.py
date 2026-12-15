"""Independent provider-free policy, fault injection and native read-only QA.

Fixture ports cannot enroll or activate production. Native tests never call
RegisterTask[Definition], enable, Run or Stop on an actual Scheduler object.
"""
import base64
import copy
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from selenium_pipeline import development_portable_scheduler_v1 as m
from selenium_pipeline import development_zenbook_windows_observer_v1 as kernel
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.recovery_registry import lookup_mechanism
from tests.hp_ci_fixture_support_v1 import scheduler_observations

ROOT = Path(__file__).resolve().parents[1]
T = m.EPOCH + 20000000000000000
SID = "S-1-5-21-1-2-3-1001"


@pytest.fixture
def context():
    return {"owner": {"machine": "HP", "profile": r"C:\Users\FixtureOwner", "sid": SID, "session_id": 3,
                "authentication_id": "000000001234abcd", "boot": {"id": "fixture-boot", "time": T-100}},
            "source": {"main": "a"*40, "tree": "b"*40, "manifest_sha256": "c"*64, "release_sha256": "d"*64,
                "guard_sha256": "e"*64, "interpreter": r"C:\Users\FixtureOwner\MAW_Portable_Engineering_v1\python\Python312\python.exe",
                "interpreter_sha256": "f"*64, "files": {name: "1"*64 for name in (m.RUNNER, m.BRIDGE, m.MODULE)}},
            "enrollment_sha256": "2"*64, "verified_100ns": T, "expires_100ns": T+600*m.SECOND}


def absent():
    return {"path": m.TASK_PATH, "absent": True, "folder_sddl": "fixture-owner-only-folder"}


class FakeScheduler:
    def __init__(self, plan):
        self.plan, self.snapshot, self.calls = plan, absent(), []
        self.fault = None
    def inventory(self):
        if self.fault == "inventory":
            raise ContinuityHold("inventory denied")
        return copy.deepcopy(self.snapshot)
    def effect(self, operation, plan, before):
        self.calls.append(operation)
        if self.fault == "before_effect":
            raise TimeoutError("uncertain original effect")
        if operation == "register_disabled":
            self.snapshot = {**absent(), "absent": False, "xml": plan["disabled_xml"], "sddl": "fixture-owner-only-task",
                             "enabled": False, "state": 1, "instances": [], "last_result": 0}
        elif operation == "enable":
            self.snapshot.update(xml=plan["disabled_xml"].replace("<Enabled>false", "<Enabled>true"), enabled=True, state=3)
        elif operation == "start":
            self.snapshot.update(state=4, instances=[{"id": "{00000000-0000-0000-0000-000000000001}", "engine": 999,
                                                     "action": plan["action"]["execute"]}])
        elif operation == "stop":
            self.snapshot.update(state=3, instances=[])
        if self.fault == "after_effect":
            raise TimeoutError("response lost after effect")


class FixturePorts:
    def __init__(self, context):
        self.context, self.approvals = copy.deepcopy(context), []
        self.retained = True
        self.fault = None
    @contextmanager
    def locked_context(self):
        yield copy.deepcopy(self.context)
    def check_acl(self, *_):
        if self.fault == "acl":
            raise ContinuityHold("ACL ambiguous")
    def console(self, operation, digest):
        self.approvals.append((operation, digest))
        if self.fault == "decline":
            raise ContinuityHold("declined")
        if self.fault == "drift":
            self.context["owner"]["session_id"] += 1
    def witness_start(self, plan, intent, snap):
        native = {"pid": 123, "creation_100ns": T+2, "image": plan["action"]["execute"], "owner": plan["owner"],
                  "boot": plan["owner"]["boot"], "engine_link": 999}
        return {"instance": snap["instances"][0], "native": native,
                "loaded": {"plan_sha256": m.digest(m.record(plan)), "nonce": plan["nonce"], "source": plan["source"],
                           "action": plan["action"], "pid": 123, "creation_100ns": T+2}}
    def require_retained(self, start):
        if not self.retained:
            raise ContinuityHold("original retained handle lost")
    def witness_terminal(self, start):
        self.require_retained(start)
        return {"status": "RETAINED_HANDLE_EXITED", "start": start,
                "terminal": {"pid": 123, "creation_100ns": T+2, "exit_100ns": T+3, "exit_code": 7}}


@pytest.fixture
def lane(tmp_path, context):
    action = m.action_for(context, "3"*64)
    plan = m.make_plan(context, absent(), m.compile_xml(SID, action), created=T, deadline=T+120*m.SECOND, nonce="3"*64)
    journal = m.Journal(tmp_path)
    journal.write("plan", plan)
    scheduler, ports = FakeScheduler(plan), FixturePorts(context)
    return m.Activation(plan, scheduler, journal, ports, clock=lambda: T+1), scheduler, ports


def registered(lane):
    activation, scheduler, ports = lane
    activation.execute("register_disabled")
    return activation, scheduler, ports


def started(lane):
    a, s, p = registered(lane)
    a.execute("enable")
    a.execute("start")
    return a, s, p


def test_normal_four_effects_each_exact_approval_intent_and_readback(lane):
    a, s, p = started(lane)
    result = a.execute("stop")
    assert s.calls == list(m.OPERATIONS)
    assert p.approvals == [(op, a.sha) for op in m.OPERATIONS]
    assert result["process"]["terminal"]["exit_code"] == 7
    assert a.journal.read("register_disabled.verified")["snapshot"]["xml"] == a.plan["disabled_xml"]
    for op in m.OPERATIONS:
        assert a.journal.read(op+".intent")["plan_sha256"] == a.sha
        assert a.journal.read(op+".approved")["operation"] == op
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        a.execute("start")


@pytest.mark.parametrize("fault", ["before_effect", "after_effect"])
def test_uncertain_registration_reconciles_original_never_replays(lane, fault):
    a, s, p = lane
    s.fault = fault
    with pytest.raises(ContinuityHold, match="UNCERTAIN_EFFECT"):
        a.execute("register_disabled")
    assert a.journal.read("register_disabled.error")["status"] == "UNCERTAIN_NO_REPLAY"
    s.fault = None
    if fault == "after_effect":
        assert m.recover(a, "register_disabled")["operation"] == "register_disabled"
        a.execute("enable")
    else:
        with pytest.raises(ContinuityHold, match="UNOBSERVED"):
            m.recover(a, "register_disabled")
    assert s.calls.count("register_disabled") == 1


@pytest.mark.parametrize("fault", ["decline", "drift"])
def test_intent_precedes_console_and_decline_or_drift_blocks_effect(lane, fault):
    a, s, p = lane
    original = p.console
    def console(op, sha):
        assert a.journal.read(op+".intent") is not None
        assert not s.calls
        original(op, sha)
    p.console, p.fault = console, fault
    with pytest.raises(ContinuityHold):
        a.execute("register_disabled")
    assert not s.calls and a.journal.read("register_disabled.approved") is None
    p.fault = None
    p.context = copy.deepcopy({**p.context, "owner": a.plan["owner"]})
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        a.execute("register_disabled")
    with pytest.raises(ContinuityHold, match="ORIGINAL_APPROVAL"):
        a.reconcile("register_disabled")


@pytest.mark.parametrize("field", ["machine", "profile", "sid", "session_id", "authentication_id", "boot"])
def test_owner_drift_and_wrong_host_do_not_substitute_zenbook_or_sandbox(lane, field):
    a, s, p = lane
    p.context["owner"][field] = {"wrong": True} if field == "boot" else (4 if field == "session_id" else "wrong")
    with pytest.raises((ContinuityHold, KeyError)):
        a.execute("register_disabled")
    assert not s.calls and not p.approvals


@pytest.mark.parametrize("field", ["main", "tree", "manifest_sha256", "release_sha256", "guard_sha256", "interpreter_sha256", "files"])
def test_exact_source_drift_fails_before_effect(lane, field):
    a, s, p = lane
    p.context["source"][field] = {} if field == "files" else "9"*len(p.context["source"][field])
    with pytest.raises(ContinuityHold):
        a.execute("register_disabled")
    assert not s.calls


@pytest.mark.parametrize("delta", [-1, 31*m.SECOND, 121*m.SECOND, 601*m.SECOND])
def test_future_stale_or_expired_evidence_holds(lane, delta):
    a, s, _ = lane
    a.clock = lambda: T+delta
    with pytest.raises(ContinuityHold):
        a.execute("register_disabled")
    assert not s.calls


@pytest.mark.parametrize("fault", ["inventory", "acl", "folder", "existing"])
def test_inventory_acl_or_existing_task_never_means_safe_absence(lane, fault):
    a, s, p = lane
    if fault == "inventory": s.fault = "inventory"
    if fault == "acl": p.fault = "acl"
    if fault == "folder": s.snapshot["folder_sddl"] = "changed"
    if fault == "existing": s.effect("register_disabled", a.plan, s.snapshot); s.calls.clear()
    with pytest.raises(ContinuityHold):
        a.execute("register_disabled")
    assert not s.calls


@pytest.mark.parametrize("old,new", [("InteractiveToken", "Password"), ("LeastPrivilege", "HighestAvailable"),
    ("IgnoreNew", "Parallel"), ("<Triggers />", "<Triggers><BootTrigger /></Triggers>"),
    ("<Enabled>false", "<Enabled>true"), ("PT120S", "PT0S"), ("<Hidden>false", "<Hidden>true"),
    ("<Priority>7", "<Priority>10"), ("<Exec>", "<Exec id=\"extra\">"),
    ("<Settings>", "<Settings><RestartOnFailure />"), ("<Actions Context=\"Owner\">", "<Actions Context=\"OTHER\">"),
    ("<Command>", "<Command>arbitrary.exe "), ("<Arguments>", "<Arguments>  "),
    ("<WorkingDirectory>", "<WorkingDirectory>different"), (m.TASK_NAME, "OtherTask")])
def test_adversarial_xml_policy_and_exact_action_rejected(context, old, new):
    xml = m.compile_xml(SID, m.action_for(context, "3"*64))
    assert old in xml
    with pytest.raises(ContinuityHold):
        m.make_plan(context, absent(), xml.replace(old,new), created=T, deadline=T+10, nonce="3"*64)


@pytest.mark.parametrize("operation", ["enable", "start", "stop", "delete", "update", "register", "status"])
def test_no_arbitrary_mutation_or_skipped_stage(lane, operation):
    a, s, _ = lane
    with pytest.raises((ContinuityHold, KeyError)):
        a.execute(operation)
    assert not s.calls


def test_disabled_original_task_acl_and_full_xml_preserved(lane):
    a, s, p = registered(lane)
    s.snapshot["sddl"] = "different task owner"
    with pytest.raises(ContinuityHold, match="TASK_ACL"):
        a.execute("enable")
    s.snapshot["sddl"] = "fixture-owner-only-task"
    s.snapshot["xml"] = s.snapshot["xml"].replace("<Priority>7", "<Priority>8")
    with pytest.raises(ContinuityHold, match="FULL_XML"):
        a.execute("enable")
    assert s.calls == ["register_disabled"]


@pytest.mark.parametrize("fault", ["pid", "creation_100ns", "image", "owner", "boot", "engine_link", "loaded", "instance"])
def test_start_requires_matching_loaded_source_action_native_instance(lane, fault):
    a, s, p = registered(lane)
    a.execute("enable")
    original = p.witness_start
    def witness(*args):
        value = copy.deepcopy(original(*args))
        if fault == "loaded": value["loaded"]["source"]["main"] = "9"*40
        elif fault == "instance": value["instance"]["engine"] += 1
        else: value["native"][fault] = None
        return value
    p.witness_start = witness
    with pytest.raises(ContinuityHold):
        a.execute("start")
    assert a.journal.read("start.verified") is None
    with pytest.raises(ContinuityHold, match="NO_REPLAY"):
        a.execute("start")
    assert s.calls.count("start") == 1


def test_lost_handle_or_pid_absence_cannot_prove_terminal_or_authorize_stop(lane):
    a, s, p = started(lane)
    p.retained = False
    with pytest.raises(ContinuityHold, match="handle lost"):
        a.execute("stop")
    assert "stop" not in s.calls
    p.retained = True
    s.fault = "after_effect"
    with pytest.raises(ContinuityHold):
        a.execute("stop")
    s.fault, p.retained = None, False
    with pytest.raises(ContinuityHold, match="handle lost"):
        a.reconcile("stop")
    assert a.journal.read("stop.verified") is None


@pytest.mark.parametrize("fault", ["pid", "creation_100ns", "exit_100ns", "exit_code"])
def test_terminal_reuse_or_missing_time_or_status_is_unknown(lane, fault):
    a, s, p = started(lane)
    start = a.verified("start")["process"]
    result = p.witness_terminal(start)
    result["terminal"][fault] = None
    with pytest.raises(ContinuityHold):
        m.check_terminal(result, start)


def test_journal_partial_intent_not_overwritten_or_treated_as_absence(lane):
    a, s, _ = lane
    path = a.journal.path("register_disabled.intent")
    path.write_bytes(b'{"original":"partial')
    with pytest.raises(ValueError):
        a.execute("register_disabled")
    assert path.read_bytes() == b'{"original":"partial' and not s.calls
    with pytest.raises(FileExistsError):
        a.journal.write("register_disabled.intent", {"replacement": True})


@pytest.mark.parametrize("raw", [b'{}{}', b'{"x":1,"x":2}', b'{"x":NaN}', b'[]', b'\xff'])
def test_bridge_strict_json_never_accepts_ambiguous_success(monkeypatch, raw):
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=raw, stderr=b""))
    with pytest.raises(ValueError):
        m.ComScheduler(ROOT).inventory()


@pytest.mark.parametrize("code,stderr", [(0,b'warning'), (1,b''), (1,b'CLIXML')])
def test_bridge_exit_and_stderr_are_not_masked(monkeypatch, code, stderr):
    monkeypatch.setattr(subprocess, "run", lambda *_a, **_k: SimpleNamespace(returncode=code, stdout=m.record(absent()), stderr=stderr))
    with pytest.raises(ContinuityHold, match="STDERR"):
        m.ComScheduler(ROOT).inventory()


def test_default_live_bridge_has_no_effect_authority(lane):
    a, _, _ = lane
    for operation in m.OPERATIONS:
        with pytest.raises(ContinuityHold, match="COMPOSITION"):
            m.ComScheduler(ROOT).effect(operation, a.plan, absent())
        with pytest.raises(ContinuityHold, match="COMPOSITION"):
            m.ComScheduler(ROOT).call(operation)


def test_registered_recovery_invokes_independent_original_readback(lane):
    assert lookup_mechanism(m.KIND,m.SIGNATURE) == m.MECHANISM
    a, s, _ = registered(lane)
    assert m.recover(a,"register_disabled")["operation"] == "register_disabled"
    assert s.calls == ["register_disabled"]


@pytest.mark.skipif(os.name != "nt", reason="Windows native read-only COM")
def test_real_com_inventory_and_memory_only_preview():
    bridge = m.ComScheduler(ROOT)
    # Preserve raw results, including actual sandbox access holds, as evidence.
    probes = [{"operation":"inventory"}, {"operation":"preview", "xml": m.compile_xml(SID,
        {"execute":r"C:\Fixture\python.exe","arguments":"-I -B -S fixture.py","working_directory":r"C:\Fixture"})}]
    for request in probes:
        result = subprocess.run(bridge.command,input=m.record(request),capture_output=True,timeout=15,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        print("NATIVE_QUERY_ONLY_COM="+json.dumps({"request":request,"exit_code":result.returncode,
            "stdout_utf8":result.stdout.decode("utf8"),"stderr_utf8":result.stderr.decode("utf8"),"mutation_attempted":False},sort_keys=True))
        if result.returncode != 0:
            assert request["operation"] == "inventory" and not result.stdout
            assert b"0x80070003" in result.stderr or b"0x80070005" in result.stderr
            continue
        assert not result.stderr
        value = m.strict_record(result.stdout)
        if request["operation"] == "inventory": m.inventory(value)
        else: assert m.xml_shape(value["xml"]) == m.xml_shape(request["xml"])


@pytest.mark.skipif(os.name != "nt", reason="Windows retained process handle")
def test_real_loaded_source_fixture_start_and_retained_terminal(tmp_path):
    path = tmp_path / "native-engineering-fixture.py"
    path.write_text('import hashlib,json,os,sys\nfrom pathlib import Path\n'
        'print(json.dumps({"pid":os.getpid(),"argv":sys.argv,"image":sys.executable,"source_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}),flush=True)\n'
        'sys.stdin.buffer.read(1)\nsys.stderr.buffer.write(b"fixture terminal\\n")\nsys.exit(7)\n',encoding="utf8")
    command = [sys.executable,"-I","-B","-S",str(path),"--fixture-only"]
    with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            raw = child.stdout.readline()
            loaded = json.loads(raw)
            with kernel.open_process(child.pid) as process:
                retained_handle = process.handle
                start = process.identity()
                assert start["pid"] == loaded["pid"] and os.path.samefile(start["image"],loaded["image"])
                assert loaded["source_sha256"] == m.digest(path.read_bytes()) and loaded["argv"] == command[4:]
                assert process.terminal() is None
                stdout,stderr = child.communicate(b"x",timeout=15)
                assert process.handle == retained_handle and process.times()[0] == start["creation_100ns"]
                terminal = process.terminal(1000)
                assert terminal["creation_100ns"] == start["creation_100ns"] and terminal["exit_code"] == child.returncode == 7
                assert terminal["exit_100ns"] >= start["creation_100ns"] and stderr == b"fixture terminal\n" and not stdout
                print("NATIVE_RETAINED_FIXTURE="+json.dumps({"command":command,"loaded":loaded,"start":start,"terminal":terminal,
                    "stdout_utf8":raw.decode("utf8"),"stderr_utf8":stderr.decode("utf8"),
                    "scheduler_start_or_owner_enrollment_proven":False},sort_keys=True))
        finally:
            if child.poll() is None: child.kill(); child.communicate(timeout=5)


@pytest.mark.skipif(os.name != "nt", reason="Windows native console redirection")
def test_native_console_refuses_piped_approval():
    code = "import sys;sys.path.insert(0,"+repr(str(ROOT))+");from selenium_pipeline.development_portable_scheduler_v1 import console_approval;console_approval('start','a'*64)"
    result = subprocess.run([sys.executable,"-I","-B","-S","-c",code], input=b"APPROVE HP SCHEDULER start "+b"a"*64+b"\n",capture_output=True,timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    assert result.returncode != 0 and not result.stdout and b"HP_SCHEDULER_NATIVE_CONSOLE_REQUIRED" in result.stderr


def test_no_cim_provider_credentials_acl_change_or_other_pc_effects():
    text = (ROOT/m.BRIDGE).read_text("utf8") + Path(m.__file__).read_text("utf8")
    for forbidden in ("Get-CimInstance", "Win32_Process", "SetSecurityDescriptor", "Set-Acl", "AdjustTokenPrivileges",
                      "OWNER_SID", "zenbook-native-codex-continuation-20261211a"):
        assert forbidden not in text


def test_retained_witness_requires_merged_native_dependency():
    # Until PR773 merges this lane must not silently import its candidate.
    try:
        import selenium_pipeline.development_windows_owner_evidence_v1
    except ImportError:
        with pytest.raises(ContinuityHold,match="DEPENDENCY_UNMERGED"):
            m.RetainedWitness(lambda _: None)


@pytest.mark.parametrize("fault", [None,"parent","action","pid","source","handle","lost","running_terminal"])
def test_actual_witness_adapter_binds_retained_native_port_without_pid_reopen(lane,fault):
    a,s,p = started(lane)
    intent,snap = a.journal.read("start.intent"),s.inventory()
    value = p.witness_start(a.plan,intent,snap)
    process = SimpleNamespace(handle=88)
    opens = []
    @contextmanager
    def open_process(pid):
        opens.append(pid)
        yield process
    loaded = copy.deepcopy(value["loaded"])
    if fault == "source": loaded["source"]["main"] = "9"*40
    if fault == "pid": loaded["pid"] += 1
    if fault == "action": snap["instances"][0]["action"] = "other.exe"
    native_start = {"pid":123,"creation_100ns":T+2,"image":a.plan["action"]["execute"],"boot":a.plan["owner"]["boot"]}
    terminal_status = ["RUNNING_HANDLE_OBSERVED"]
    def terminal(*_):
        return {"status":terminal_status[0],"terminal":{"pid":123,"creation_100ns":T+2,"exit_100ns":T+3,"exit_code":7}}
    native = SimpleNamespace(kernel=SimpleNamespace(open_process=open_process),bind_start=lambda *_:copy.deepcopy(native_start),bind_terminal=terminal)
    witness = m.RetainedWitness(lambda _:loaded,native=native,parent_reader=lambda _:0 if fault == "parent" else 999)
    try:
        if fault in ("parent","action","pid","source"):
            # A forged PID cannot equal the actual opened native identity.
            with pytest.raises(ContinuityHold): witness.witness_start(a.plan,intent,snap)
            return
        original = witness.witness_start(a.plan,intent,snap)
        assert opens == [123]
        if fault == "handle": process.handle = 89
        if fault == "lost": witness.close()
        if fault in ("handle","lost"):
            with pytest.raises(ContinuityHold): witness.witness_terminal(original)
        elif fault == "running_terminal":
            with pytest.raises(ContinuityHold,match="TERMINAL_UNOBSERVED"): witness.witness_terminal(original)
        else:
            terminal_status[0] = "EXITED_HANDLE_OBSERVED"
            assert witness.witness_terminal(original)["terminal"]["exit_code"] == 7
            assert opens == [123]
    finally:
        witness.close()


def test_scheduled_readback_requires_original_start_approval_and_exact_actual_argv(lane):
    a,s,p = started(lane)
    seen = []
    p.current_process = lambda: {"owner":a.plan["owner"],"image":a.plan["action"]["execute"],
        "pid":123,"creation_100ns":T+2,"argv":kernel.command_argv('"'+a.plan["action"]["execute"]+'" '+a.plan["action"]["arguments"])}
    p.publish_loaded_and_wait_for_retained_observer = lambda loaded,deadline:seen.append((loaded,deadline))
    result = m.scheduled_readback(a.plan,a.journal,p,clock=lambda:T+3)
    assert result["worker_dispatched"] is False and len(seen) == 1
    actual = p.current_process()
    actual["argv"][-1] = "wrong-ticket"
    p.current_process = lambda:actual
    with pytest.raises(ContinuityHold,match="NATIVE_IDENTITY"):
        m.scheduled_readback(a.plan,a.journal,p,clock=lambda:T+3)


@pytest.mark.skipif(os.name != "nt",reason="Native Windows parent snapshot")
def test_native_parent_snapshot_identifies_actual_fixture_parent():
    assert m.native_parent_pid(os.getpid()) == os.getppid()


@pytest.mark.skipif(os.name != "nt",reason="Windows PowerShell COM fixture objects only")
@pytest.mark.parametrize("operation",m.OPERATIONS)
@pytest.mark.parametrize("observation_case", ["ordinary", "elevated", "session-zero", "wrong-sid", "wrong-profile", "non-hp"])
def test_actual_powershell_effect_code_uses_only_fixed_fixture_objects(context,operation,observation_case):
    identity = subprocess.run([m.POWERSHELL,"-NoLogo","-NoProfile","-NonInteractive","-Command",
        "[Console]::WriteLine((@{sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value;profile=[Environment]::GetFolderPath('UserProfile');session=[Diagnostics.Process]::GetCurrentProcess().SessionId;machine=[Environment]::MachineName}|ConvertTo-Json -Compress))"],
        capture_output=True,timeout=15,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    assert not identity.stderr
    actual_owner = json.loads(identity.stdout)  # Unmodified native query, retained separately.
    owner = context["owner"]  # Explicit fixture observation, no ambient host/token prerequisite.
    context["source"]["interpreter"] = str(m.layout.interpreter(owner))
    current = m.now()
    context.update(verified_100ns=current,expires_100ns=current+600*m.SECOND)
    action = m.action_for(context,"3"*64)
    plan = m.make_plan(context,absent(),m.compile_xml(owner["sid"],action),created=current,deadline=current+120*m.SECOND,nonce="3"*64)
    scheduler = FakeScheduler(plan)
    if operation != "register_disabled": scheduler.effect("register_disabled",plan,absent())
    if operation in ("start","stop"): scheduler.effect("enable",plan,scheduler.inventory())
    if operation == "stop": scheduler.effect("start",plan,scheduler.inventory())
    script = (ROOT/m.BRIDGE).read_text("utf8")
    boundary = "$s = New-Object -ComObject 'Schedule.Service'"
    assert script.count(boundary) == 1
    fake = r'''
$global:fixtureEffect = 'none'
$global:actions = [pscustomobject]@{Count=1}
$global:actions | Add-Member ScriptMethod Item {param($index) if ($index -ne 1) {throw 'action index'}; [pscustomobject]@{Type=0;Path=$global:r.plan.action.execute;Arguments=$global:r.plan.action.arguments;WorkingDirectory=$global:r.plan.action.working_directory}}
$global:definition = [pscustomobject]@{XmlText=''; Principal=[pscustomobject]@{UserId=$r.plan.owner.sid;LogonType=3;RunLevel=0}; Settings=[pscustomobject]@{Enabled=$false;MultipleInstances=2;RestartCount=0;ExecutionTimeLimit='PT120S'};Triggers=[pscustomobject]@{Count=0};Actions=$global:actions}
$global:instance = [pscustomobject]@{InstanceGuid='{00000000-0000-0000-0000-000000000001}';EnginePID=999;CurrentAction=$r.plan.action.execute}
$global:instance | Add-Member ScriptMethod Stop {$global:fixtureEffect='stop'}
$global:task = [pscustomobject]@{Path=$r.before.path;Xml=$r.before.xml;Enabled=$r.before.enabled;State=$r.before.state;LastTaskResult=0}
$global:task | Add-Member ScriptMethod GetSecurityDescriptor {param($flags) 'fixture-owner-only-task'}
$global:task | Add-Member ScriptMethod GetInstances {param($flags) if ($global:r.operation -ceq 'stop') {,$global:instance}}
$global:task | Add-Member ScriptMethod Run {param($taskArguments) if ($null -ne $taskArguments) {throw 'unexpected task arguments'}; $global:fixtureEffect='start'}
$global:folder = [pscustomobject]@{}
$global:folder | Add-Member ScriptMethod GetTasks {param($flags) if ($flags -ne 1) {throw 'hidden inventory omitted'}; if ($global:r.operation -cne 'register_disabled') {,$global:task}}
$global:folder | Add-Member ScriptMethod GetSecurityDescriptor {param($flags) 'fixture-owner-only-folder'}
$global:folder | Add-Member ScriptMethod RegisterTaskDefinition {param($name,$definition,$flags,$sid,$password,$logon,$sddl)
    if ($name -cne 'MicroGen_HP_Portable_EngineeringSupervisor_v1' -or $flags -ne 2 -or $logon -ne 3 -or
        $null -ne $password -or $null -ne $sddl -or $definition.Settings.Enabled -or $definition.Triggers.Count -ne 0) {throw 'unsafe fixture registration'}
    $global:fixtureEffect='register_disabled'
}
$global:service = [pscustomobject]@{}
$global:service | Add-Member ScriptMethod Connect {}
$global:service | Add-Member ScriptMethod GetFolder {param($path) if ($path -cne '\') {throw 'wrong folder'}; $global:folder}
$global:service | Add-Member ScriptMethod NewTask {param($flags) $global:definition}
$s = $global:service
'''
    script = script.replace(boundary,fake)
    observed = copy.deepcopy(owner)
    if observation_case == "session-zero": observed["session_id"] = 0
    if observation_case == "wrong-sid": observed["sid"] = "S-1-5-21-4-5-6-1002"
    if observation_case == "wrong-profile": observed["profile"] += "-other"
    if observation_case == "non-hp": observed["machine"] = "WINDOWS-HOSTED-FIXTURE"
    script = scheduler_observations(script, observed, elevated=observation_case == "elevated")
    assertion = "if ($r.operation -ceq 'enable') {if (-not $global:task.Enabled) {throw 'enable not applied'}} elseif ($global:fixtureEffect -cne $r.operation) {throw 'fixed fixture effect missing'}\n"
    script = script.replace("Write-Record @{response='returned'}",assertion+"Write-Record @{response='returned'}")
    if observation_case != "ordinary":
        script = "try {\n" + script + "\n} catch {\n" + (
            "if ($_.Exception.Message -cne 'HP_SCHEDULER_NATIVE_OWNER_MISMATCH' -or $global:fixtureEffect -cne 'none') {throw}\n"
            "Write-Record @{rejected='HP_SCHEDULER_NATIVE_OWNER_MISMATCH';fixture_effect=$global:fixtureEffect};exit 17\n}")
    bridge = m.ComScheduler(ROOT)
    bridge.command[-1] = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(bridge.command,input=m.record({"operation":operation,"plan":plan,"before":scheduler.inventory()}),capture_output=True,timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    print("NATIVE_FIXTURE_COM_EFFECT="+json.dumps({"operation":operation,"exit_code":result.returncode,"stdout_utf8":result.stdout.decode("utf8"),
        "stderr_utf8":result.stderr.decode("utf8"),"actual_scheduler_objects_used":False,
        "actual_native_observation":actual_owner,"fixture_observation_case":observation_case,
        "fixture_identity_is_owner_authority":False},sort_keys=True))
    assert not result.stderr, result.stderr
    if observation_case == "ordinary":
        assert result.returncode == 0 and m.strict_record(result.stdout) == {"response":"returned"}
    else:
        assert result.returncode == 17
        assert m.strict_record(result.stdout) == {"rejected":"HP_SCHEDULER_NATIVE_OWNER_MISMATCH","fixture_effect":"none"}


@pytest.mark.parametrize("mask", [2,4,0x40,0x10000,0x40000,0x80000,0x10000000,0x20000000,0x40000000])
def test_acl_rejects_untrusted_run_write_delete_and_ownership(mask):
    with pytest.raises(ContinuityHold,match="SHARED_MUTATION"):
        m.validate_scheduler_acl(SID,[{"type":0,"flags":0,"mask":mask,"sid":"S-1-1-0"}],SID)


@pytest.mark.parametrize("fault", ["owner","empty","object_ace","conditional_ace","unknown_flags"])
def test_acl_ambiguous_semantics_hold(fault):
    owner,aces = SID,[{"type":0,"flags":0,"mask":0x1f01ff,"sid":SID}]
    if fault == "owner": owner = "S-1-1-0"
    if fault == "empty": aces = []
    if fault == "object_ace": aces[0]["type"] = 5
    if fault == "conditional_ace": aces[0]["type"] = 9
    if fault == "unknown_flags": aces[0]["flags"] = 255
    with pytest.raises(ContinuityHold): m.validate_scheduler_acl(owner,aces,SID)


@pytest.mark.skipif(os.name != "nt",reason="Native read-only SDDL fixture")
def test_native_sddl_decode_has_no_acl_effect():
    sddl = "O:"+SID+"G:"+SID+"D:(A;;FA;;;"+SID+")(A;;FA;;;SY)(A;;FA;;;BA)"
    assert m.check_scheduler_sddl(sddl,SID)["owner"] == SID
    with pytest.raises(ContinuityHold,match="SHARED_MUTATION"):
        m.check_scheduler_sddl(sddl+"(A;;GW;;;WD)",SID)
    with pytest.raises(ContinuityHold,match="NULL_OR_EMPTY"):
        m.check_scheduler_sddl("O:"+SID+"D:NO_ACCESS_CONTROL",SID)


def test_effect_bridge_requires_audit_and_preserves_original_error_bytes(monkeypatch,lane):
    a,_,_ = lane
    @contextmanager
    def fixture_guard(*_): yield
    bridge = m.ComScheduler(ROOT,effect_guard=fixture_guard)
    with pytest.raises(ContinuityHold,match="COMPOSITION"):
        bridge.effect("register_disabled",a.plan,absent())
    records = []
    bridge.audit = records.append
    a.plan["source"]["files"][m.BRIDGE] = bridge.bridge_sha256
    monkeypatch.setattr(subprocess,"run",lambda *_a,**_k:SimpleNamespace(returncode=1,stdout=b"original stdout",stderr=b"original error"))
    with pytest.raises(ContinuityHold,match="STDERR"):
        bridge.effect("register_disabled",a.plan,absent())
    assert records[0]["stdout"] == b"original stdout" and records[0]["stderr"] == b"original error"
    assert bridge._inside_effect is False


def test_loaded_com_bridge_must_equal_plan_and_original_command(lane):
    a,_,_ = lane
    @contextmanager
    def fixture_guard(*_): yield
    bridge = m.ComScheduler(ROOT,effect_guard=fixture_guard,audit=lambda _:None)
    with pytest.raises(ContinuityHold,match="LOADED_BRIDGE"):
        bridge.effect("register_disabled",a.plan,absent())
    a.plan["source"]["files"][m.BRIDGE] = bridge.bridge_sha256
    bridge.command[-1] = base64.b64encode(b"arbitrary").decode()
    with pytest.raises(ContinuityHold,match="LOADED_BRIDGE"):
        bridge.effect("register_disabled",a.plan,absent())
