"""HP integration acceptance in isolated Windows fixtures, never live activation."""
from contextlib import contextmanager
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from tests.test_development_hp_independent_qa_v1 import lane, rebind
from selenium_pipeline import development_hp_native_workflow_v1 as workflow
from selenium_pipeline import development_hp_native_adapter_v1 as adapter
from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline import development_hp_qa_process_v1 as proc
from selenium_pipeline import development_portable_scheduler_v1 as scheduler
from selenium_pipeline import development_windows_owner_evidence_v1 as native
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT = Path(__file__).resolve().parents[1]
SID = "S-1-5-21-1-2-3-1001"
OTHER = "S-1-5-21-1-2-3-1002"


class FixtureOwner:
    """Fixture authority only; native child receipts keep the author's token."""
    def __init__(self, lane):
        self.args, _, root = lane
        self.source = self.args["repo"]
        from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
        for name in (*contract_fixture_paths(),
                     # The shared fixture inventory supplies the contract document.
                     "selenium_pipeline/development_conditional_codex_supervisor_v1.py"):
            dest = self.source / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        (self.source / "tests/test_next.py").write_text("def test_next(tmp_path):\n    assert (tmp_path / 'successor').parent == tmp_path\n", encoding="utf8")
        rebind(lane)
        self.workflow, self.governor = root / "workflow", root / "governor"
        self.workflow.mkdir()
        self.governor.mkdir()
        self.manifest = {"head": qa.BASE}
        self.calls = []
        self.worker = "ABSENT"
        self.main = qa.BASE

    @contextmanager
    def locked_context(self):
        yield

    def check_enabled(self):
        pass

    def current_main(self):
        return self.main

    def worker_state(self):
        return self.worker

    def qa_request(self, step):
        return {"state_root": self.args["state_root"], "task": step["id"], "independent": False,
                "tests": step["tests"], "expected_source_sha256": self.args["expected_source_sha256"]}

    def run_qa(self, request):
        self.calls.append(request["task"])
        return qa._run_job(**{**self.args, **request})

    def read_stage(self, stage):
        return {"stage": stage, "fixture_only": True, "main": self.main}


def steps():
    return {"steps": [
        {"id": "fixture-native-first", "stage": "RUN_INDEPENDENT_WINDOWS_TESTS", "tests": ["tests/test_probe.py"]},
        {"id": "fixture-source-readback", "stage": "REVIEW_SOURCE", "tests": []},
        {"id": "fixture-ci-readback", "stage": "VERIFY_EXACT_CI", "tests": []},
        {"id": "fixture-distinct-next", "stage": "RUN_INDEPENDENT_WINDOWS_TESTS", "tests": ["tests/test_next.py"]},
    ]}


def test_actual_entrypoint_binds_protected_native_adapter():
    raw = (ROOT / "scripts/Enter-PortableEngineeringSupervisor.py").read_text("utf8")
    assert "development_hp_native_adapter_v1 import entry as execute" in raw
    assert raw.index("protected_source(manifest)") < raw.index("import entry as execute")
    assert "creationflags=subprocess.CREATE_NO_WINDOW" in raw
    assert "PR773_COMPOSITION_AND_REVIEWED_DISPATCH_REQUIRED" not in raw
    assert "Workflow(owner, load_plan(owner.source, manifest)).cycle()" in (ROOT / "selenium_pipeline/development_hp_native_adapter_v1.py").read_text("utf8")


def test_normal_native_qa_recovery_and_distinct_next_dispatch_same_cycle(lane):
    owner = FixtureOwner(lane)
    w = workflow.Workflow(owner, steps())
    result = w.cycle()
    assert result["status"] == "HELD", result
    assert result["reason"] == "REVIEWED_LOCAL_WORK_EXHAUSTED_CREATIVE_AUTHORITY_NOT_PROVISIONED"
    assert owner.calls == ["fixture-native-first", "fixture-distinct-next"]
    starts = []
    for task in owner.calls:
        job = owner.args["state_root"] / task
        r = proc.read_record(job / "result.json")
        assert r["status"] == "PASSED" and not r["independent_acceptance"]
        starts.append(proc.read_record(job / "attempt-1/start.json"))
    assert starts[0]["pid"] != starts[1]["pid"] or starts[0]["creation_100ns"] != starts[1]["creation_100ns"]
    w.cycle()
    assert len(owner.calls) == 2  # Original results reconciled, no duplicate worker.


def test_actual_nonblocking_native_guardian_restart_and_distinct_local_qa_handoff(lane):
    from selenium_pipeline.development_hp_native_long_stage_v1 import LongStage
    # The real long-stage launcher and retained QA executor run harmless native
    # fixtures. Authority/current-main are explicitly fixture owner observations.
    child = '''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from selenium_pipeline import development_hp_independent_qa_v1 as q
from selenium_pipeline.development_hp_qa_process_v1 import read_record,sha,encode
s=read_record(Path(sys.argv[2])); a=s['fixture_args']
for k in ('repo','state_root','scratch_parent','executable','wheelhouse','target'):
    if a.get(k) is not None: a[k]=Path(a[k])
def binding(repo):
    files={p.relative_to(repo).as_posix():sha(p.read_bytes()) for p in repo.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    return dict(head=q.BASE,tree='b'*40,files=files,patch_sha256=sha(b'')),b''
a['source_reader']=binding
r=q._run_job(**a)
sys.exit(0 if r['status']=='PASSED' else 2)
'''
    guardian = '''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from selenium_pipeline.development_hp_qa_process_v1 import read_record,execute
s=read_record(Path(sys.argv[2])); f=Path(sys.argv[2]).parent/'worker'; f.mkdir()
execute([sys.executable,'-I','-B','-c',sys.argv[3],sys.argv[1],sys.argv[2]],cwd=Path(s['source']),folder=f,timeout=60,independent=False)
'''
    class AsyncOwner(FixtureOwner):
        def start_qa(self, request, intent):
            self.calls.append(request['task'])
            args={**self.args,**request}
            args.pop('source_reader')
            args={k:str(v) if isinstance(v,Path) else v for k,v in args.items()}
            spec=dict(source=str(self.source),deadline_seconds=90,fixture_args=args)
            stage=LongStage(self.workflow,intent)
            argv=[sys.executable,'-I','-B','-c',guardian,str(ROOT),str(stage.folder/'spec.json'),child]
            return stage.start(argv,spec)
        def observe_qa(self,intent): return LongStage(self.workflow,intent).observe()
    owner=AsyncOwner(lane)
    before=time.monotonic()
    first=workflow.Workflow(owner,steps()).cycle()
    assert time.monotonic()-before < 3 and first['status']=='WAIT',first
    assert owner.calls==['fixture-native-first']
    for _ in range(3):
        result=workflow.Workflow(owner,steps()).cycle()
        assert owner.calls==['fixture-native-first']
    deadline=time.monotonic()+40
    while time.monotonic()<deadline:
        result=workflow.Workflow(owner,steps()).cycle()  # Reconstruct controller from persistent intent.
        if result['status']=='HELD': break
        assert result['status']=='WAIT',result
        time.sleep(.1)
    assert result['status']=='HELD',result
    assert owner.calls==['fixture-native-first','fixture-distinct-next']
    starts=[proc.read_record(p/'start.json') for p in owner.workflow.glob('*.long')]
    assert len(starts)==2 and len({(s['pid'],s['creation_100ns']) for s in starts})==2
    assert not result['academic_progress'] and result['provider_calls']==0
    workflow.Workflow(owner,steps()).cycle()
    assert len(owner.calls)==2


def test_96_healthy_native_ticks_do_not_invoke_repair_qa_or_provider(lane, monkeypatch):
    owner = FixtureOwner(lane)
    owner.worker = "ACTIVE"
    w = workflow.Workflow(owner, steps())
    monkeypatch.setattr(w, "perform", lambda *_: pytest.fail("healthy worker nudged"))
    monkeypatch.setattr(w, "forbidden_provider", lambda *_: pytest.fail("provider called"))
    for _ in range(96):
        r = w.cycle()
        assert r["status"] == "WAIT" and r["provider_calls"] == 0
    assert owner.calls == []
    assert not list(owner.workflow.glob("*.intent.json"))


def test_lost_effect_ack_reconciles_original_before_distinct_worker(lane, monkeypatch):
    owner = FixtureOwner(lane)
    w = workflow.Workflow(owner, steps())
    verify = w.verify
    monkeypatch.setattr(w, "verify", lambda *_: (_ for _ in ()).throw(OSError("ack transport lost after effect")))
    r = w.cycle()
    assert r["status"] == "HOLD" and owner.calls == ["fixture-native-first"]
    monkeypatch.setattr(w, "verify", verify)
    r = w.cycle()
    assert r["outcomes"][0]["action"] == "VERIFIED_RECONCILIATION"
    assert owner.calls == ["fixture-native-first", "fixture-distinct-next"]


def test_missing_original_terminal_is_a_hold_without_new_worker(lane):
    owner = FixtureOwner(lane)
    w = workflow.Workflow(owner, steps())
    w.cycle()
    path = owner.args["state_root"] / owner.calls[0] / "attempt-1/terminal.json"
    path.rename(path.with_suffix(".preserved"))
    with pytest.raises(FileNotFoundError):
        w.cycle()
    assert len(owner.calls) == 2


def test_changed_main_prevents_effect(lane):
    owner = FixtureOwner(lane)
    owner.main = "f" * 40
    result = workflow.Workflow(owner, steps()).cycle()
    assert result["outcomes"][0]["reason"] == "CURRENT_MAIN_CHANGED_BEFORE_EFFECT"
    assert not owner.calls


def test_unknown_worker_cannot_choose_an_arbitrary_local_action(lane):
    owner = FixtureOwner(lane)
    owner.worker = "UNKNOWN"
    result = workflow.Workflow(owner, steps()).cycle()
    assert result["status"] == "HOLD" and not owner.calls


def test_existing_foreign_claim_is_not_new_dispatch_authority(lane):
    args, _, _ = lane
    ref = "refs/heads/microgen-task-claims/fixture-other-custody"
    with pytest.raises(ContinuityHold, match="CUSTODY"):
        qa.ensure_claim("fixture-other-custody", qa.BASE, args["state_root"], "HP",
            read=lambda: {"ref": ref, "object": {"sha": qa.BASE}}, reserve=lambda **_: pytest.fail("claim replay"))


def test_original_shared_write_acl_reproduced_through_native_sddl_fixture():
    # RawSecurityDescriptor parses Windows SDDL in memory; no file ACL is set.
    sddl = "O:" + SID + "G:" + SID + "D:AI(A;OICIID;0x1301bf;;;" + OTHER + ")(A;OICIID;FA;;;" + SID + ")"
    script = "$d=[Security.AccessControl.RawSecurityDescriptor]::new('" + sddl + "');$a=@(foreach($e in $d.DiscretionaryAcl){@{type=[int]$e.AceType;flags=[int]$e.AceFlags;mask=[long]$e.AccessMask;sid=$e.SecurityIdentifier.Value}});@{owner=$d.Owner.Value;aces=$a}|ConvertTo-Json -Depth 8 -Compress"
    p = subprocess.run([scheduler.POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
    assert p.returncode == 0 and not p.stderr
    evidence = json.loads(p.stdout)
    with pytest.raises(ContinuityHold, match="PORTABLE_PATH_SHARED_WRITE"):
        native.validate_acl(evidence["owner"], evidence["aces"], SID)
    assert evidence["aces"][0]["mask"] == 0x1301bf


def test_authority_operand_is_preserved_in_normal_qa_hold(lane, monkeypatch):
    args, _, _ = lane
    error = ContinuityHold("PORTABLE_PATH_SHARED_WRITE")
    error.authority_operand = {"path": str(args["state_root"]), "directory": True,
                               "acl": {"owner": SID, "aces": [{"sid": OTHER, "mask": 0x1301bf}]}}
    def fail(**_):
        raise error
    monkeypatch.setattr(qa, "_guarded_run_qa", fail)
    r = qa.run_qa(repo=args["repo"], state_root=args["state_root"], task=args["task"])
    assert r["authority_operand"] == error.authority_operand
    assert r["authority_recovery"]["mechanism"] == "EXACT_OPERAND_AUTHORITY_DIAGNOSTIC_AND_OWNER_REVIEW_NO_PERMISSION_MUTATION"
    assert r["authority_recovery"]["permission_changes_authorized"] is False
    assert not r["processes"] and not r["independent_native_execution"]


def test_recurring_xml_is_real_native_definition_without_registration():
    created = scheduler.now()
    action = {"execute": r"C:\Users\fixture\Python312\pythonw.exe", "arguments": "-I -B -S fixture.py --ticket " + "a" * 64,
              "working_directory": r"C:\Users\fixture\source"}
    xml = scheduler.compile_recurring_xml(SID, action, created)
    # Actual COM definition parser only. No Connect/GetFolder/Register/Run.
    script = "$s=New-Object -ComObject 'Schedule.Service';$d=$s.NewTask(0);$d.XmlText=[Console]::In.ReadToEnd();@{xml=$d.XmlText;triggers=$d.Triggers.Count;type=$d.Triggers.Item(1).Type;interval=$d.Triggers.Item(1).Repetition.Interval;instances=$d.Settings.MultipleInstances;hidden=$d.Settings.Hidden;enabled=$d.Settings.Enabled;execute=$d.Actions.Item(1).Path}|ConvertTo-Json -Depth 4 -Compress"
    p = subprocess.run([scheduler.POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                       input=xml.encode("utf8"), capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, timeout=20)
    assert p.returncode == 0 and not p.stderr, p.stderr
    native_xml = json.loads(p.stdout)
    assert native_xml["triggers"] == 1 and native_xml["type"] == 1
    assert native_xml["interval"] == "PT15M" and native_xml["instances"] == 2
    assert native_xml["hidden"] and not native_xml["enabled"] and native_xml["execute"].endswith("pythonw.exe")
    assert scheduler.xml_shape(native_xml["xml"]) == scheduler.xml_shape(xml)


def test_trigger_disabled_drift_is_never_ignored_with_task_enable_readback():
    import xml.etree.ElementTree as ET
    action = {"execute": "fixture-pythonw.exe", "arguments": "fixture", "working_directory": r"C:\fixture"}
    xml = scheduler.compile_recurring_xml(SID, action, scheduler.now())
    root = ET.fromstring(xml)
    root.find(scheduler.NS + "Settings/" + scheduler.NS + "Enabled").text = "true"
    enabled = ET.tostring(root, encoding="unicode")
    assert scheduler.xml_shape(xml, ignore_enabled=True) == scheduler.xml_shape(enabled, ignore_enabled=True)
    root.find(scheduler.NS + "Triggers/" + scheduler.NS + "TimeTrigger/" + scheduler.NS + "Enabled").text = "false"
    assert scheduler.xml_shape(xml, ignore_enabled=True) != scheduler.xml_shape(ET.tostring(root, encoding="unicode"), ignore_enabled=True)


def test_protected_plan_cannot_enable_content_or_codex_or_unreviewed_stage():
    raw = (ROOT / workflow.PLAN).read_bytes()
    manifest = {"files": {workflow.PLAN: proc.sha(raw), **{s: "f" * 64 for step in json.loads(raw)["steps"] for s in step["tests"]}}}
    plan = workflow.load_plan(ROOT, manifest)
    assert plan["content_tasks_enabled"] is False and plan["codex_enabled"] is False
    with pytest.raises(ContinuityHold, match="DRIFT"):
        workflow.load_plan(ROOT, {"files": {workflow.PLAN: "0" * 64}})
    assert adapter.NativeOwner.current_main.__name__ == "current_main"


def test_native_live_worker_is_wait_only_and_pid_identity_drift_is_unknown(lane, monkeypatch):
    args, _, root = lane
    owner = adapter.NativeOwner.__new__(adapter.NativeOwner)
    owner.qa_root, owner.source, owner.manifest = args["state_root"], args["repo"], {}
    owner.workflow = root / "workflow"
    owner.workflow.mkdir()
    owner.qa_request = lambda _: {"task": "fixture-real-live"}
    monkeypatch.setattr(adapter, "load_plan", lambda *_: {"steps": [steps()["steps"][0]]})
    folder = owner.qa_root / "fixture-real-live/attempt-1"
    folder.mkdir(parents=True)
    proc.write_once(folder / "intent.json", proc.encode({"argv": [sys.executable]}))
    child = subprocess.Popen([sys.executable, "-I", "-B", "-c", "import time;time.sleep(15)"],
                             creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        with native.kernel.open_process(child.pid) as handle:
            original = native.retain_start(handle, native.boot_identity())
        proc.write_once(folder / "start.json", proc.encode(original))
        assert owner.worker_state() == "ACTIVE"
        original["creation_100ns"] += 1
        (folder / "start.json").write_bytes(proc.encode(original))
        assert owner.worker_state() == "UNKNOWN"
    finally:
        child.kill()  # Only this isolated fixture's exact retained Popen child.
        child.wait(timeout=10)


@pytest.mark.parametrize("fault", ["parent", "image", "action", "loaded", "creation"])
def test_native_runtime_requires_actual_scheduler_parent_and_original_loaded_identity(fault):
    plan = {"nonce": "a" * 64, "source": {"main": qa.BASE}, "action": {"execute": "fixture-pythonw.exe"}}
    start = {"pid": 123, "creation_100ns": scheduler.now(), "image": "fixture-pythonw.exe"}
    snap = {"instances": [{"engine": 122, "action": "fixture-pythonw.exe"}]}
    loaded = {"plan_sha256": scheduler.digest(scheduler.record(plan)), "nonce": plan["nonce"],
              "source": plan["source"], "action": plan["action"], "pid": start["pid"], "creation_100ns": start["creation_100ns"]}
    adapter.check_runtime_parent(plan, snap, start, loaded, 122)
    parent = 122
    if fault == "parent": parent = 121
    if fault == "image": start["image"] = "other.exe"
    if fault == "action": snap["instances"][0]["action"] = "other.exe"
    if fault == "loaded": loaded["nonce"] = "b" * 64
    if fault == "creation": loaded["creation_100ns"] += 1
    with pytest.raises(ContinuityHold):
        adapter.check_runtime_parent(plan, snap, start, loaded, parent)


def test_fixed_hp_profile_sibling_layout_and_scheduler_action_preserve_approvals():
    from selenium_pipeline import development_hp_owner_layout_v1 as layout
    # This layout is a new installation operand; no existing enrollment/plan
    # can be silently relocated. All exact-source/owner approval gates remain.
    owner = {"machine": "HP", "profile": r"C:\Users\FixtureOwner"}
    expected = r"C:\Users\FixtureOwner\MAW_Portable_Engineering_v1"
    assert str(layout.home(owner)) == expected
    assert str(adapter.enrollment.owner_home(owner)) == expected
    assert str(layout.interpreter(owner)) == expected + r"\python\Python312\python.exe"
    with pytest.raises(ContinuityHold):
        layout.home({**owner, "machine": "Other"})
    with pytest.raises(ContinuityHold):
        layout.home({**owner, "profile": r"C:\Users\Public"})
