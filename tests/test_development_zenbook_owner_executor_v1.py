"""Provider-free Scheduler faults and actual Windows child readback."""
from copy import deepcopy
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from selenium_pipeline import development_zenbook_owner_executor_v1 as owner
from selenium_pipeline import development_zenbook_native_supervisor_v1 as native
from selenium_pipeline import development_zenbook_windows_observer_v1 as windows
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from tests.test_development_zenbook_native_supervisor_v1 import plan_evidence


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows Scheduler and kernel process contracts")
ROOT = Path(__file__).resolve().parents[1]
INSTANCE = "49f857c1-60c0-40a5-a31b-664d5f26ac87"


def xml(plan):
    import xml.sax.saxutils

    action = {key: xml.sax.saxutils.escape(value) for key, value in plan["task"]["actions"][0].items()}
    return f'''<?xml version="1.0" encoding="UTF-16"?>
<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task" version="1.2">
 <RegistrationInfo><URI>{owner.TASK}</URI></RegistrationInfo><Triggers />
 <Principals><Principal id="Author"><UserId>{plan['spec']['sid']}</UserId>
 <LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
 <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><Enabled>false</Enabled>
 <ExecutionTimeLimit>PT2M</ExecutionTimeLimit><AllowStartOnDemand>true</AllowStartOnDemand>
 <DisallowStartIfOnBatteries>true</DisallowStartIfOnBatteries></Settings>
 <Actions Context="Author"><Exec><Command>{action['execute']}</Command><Arguments>{action['arguments']}</Arguments>
 <WorkingDirectory>{action['working_directory']}</WorkingDirectory></Exec></Actions>
</Task>'''


class Scheduler:
    def __init__(self, plan):
        self.preview = xml(plan)
        self.snapshot = {"absent": True, "path": owner.TASK}
        self.effects = []
        self.fault = None

    def inventory(self):
        if self.fault == "read_failure":
            raise ContinuityHold("SCHEDULER_HRESULT_ACCESS_DENIED")
        return deepcopy(self.snapshot)

    def effect(self, operation, task, preview, before, intent):
        self.effects.append(operation)
        assert before == self.snapshot
        if self.fault == "before":
            raise OSError("response lost before scheduler handled request")
        if operation == "register_disabled":
            assert before["absent"] and preview == self.preview
            self.snapshot.update(absent=False, state=1, enabled=False, xml=preview, instances=[], processes=[],
                                 last_task_result=267011)
        elif operation == "enable":
            self.snapshot.update(state=3, enabled=True, xml=preview.replace("<Enabled>false", "<Enabled>true"))
        elif operation == "stop":
            assert intent["target"]["instance"] == INSTANCE
            self.snapshot.update(state=3, instances=[], processes=[])
        if self.fault == "after":
            raise OSError("response lost after the effect")


def approval(plan, operation):
    return {"operation": operation, "plan_sha256": owner.sha(owner.record(plan))}


def run(root, plan, observation, scheduler, operation):
    with owner.owner_journal(root) as journal:
        executor = owner.Executor(owner.record(plan), observation, scheduler.preview, scheduler, journal)
        permit = approval(plan, operation)
        return (executor.approve_readback(permit) if operation == "readback" else executor.execute(operation, permit))


def test_uncertain_scheduler_effects_are_reconciled_on_restart_without_replay(tmp_path):
    plan, observed = plan_evidence()
    observed.update(boot_sha256="a" * 64, session=1)
    scheduler = Scheduler(plan)
    scheduler.fault = "after"
    assert run(tmp_path, plan, observed, scheduler, "register_disabled")["status"] == "PENDING"
    verified = run(tmp_path, plan, observed, scheduler, "register_disabled")
    assert verified["status"] == "VERIFIED"
    assert verified["evidence"]["xml"] == scheduler.preview
    assert scheduler.effects == ["register_disabled"]
    assert run(tmp_path, plan, observed, scheduler, "enable")["status"] == "PENDING"
    status = run(tmp_path, plan, observed, scheduler, "status")
    assert status["effects"]["enable"]["status"] == "VERIFIED"
    assert run(tmp_path, plan, observed, scheduler, "enable")["status"] == "VERIFIED"
    assert scheduler.effects == ["register_disabled", "enable"]


CRASH = '''import os, pathlib, sys
from tests.test_development_zenbook_owner_executor_v1 import Scheduler, native, owner, run
root = pathlib.Path(sys.argv[1])
values = native.strict_record((root / "input.json").read_bytes())
class Crash(Scheduler):
    def effect(self, *args):
        super().effect(*args)
        with (root / "mock-scheduler.json").open("xb") as stream:
            stream.write(owner.record(self.snapshot))
            stream.flush()
            os.fsync(stream.fileno())
        os._exit(74)
run(root, values["plan"], values["observed"], Crash(values["plan"]), "register_disabled")
'''


def test_process_crash_after_disabled_create_reopens_original_intent(tmp_path):
    plan, observed = plan_evidence()
    observed.update(boot_sha256="a" * 64, session=1)
    (tmp_path / "input.json").write_bytes(owner.record({"plan": plan, "observed": observed}))
    crash = subprocess.run([sys.executable, "-B", "-c", CRASH, str(tmp_path)], cwd=ROOT,
                           capture_output=True, timeout=12)
    assert crash.returncode == 74, crash.stderr
    scheduler = Scheduler(plan)
    scheduler.snapshot = native.strict_record((tmp_path / "mock-scheduler.json").read_bytes())
    assert run(tmp_path, plan, observed, scheduler, "status")["effects"]["register_disabled"]["status"] == "VERIFIED"
    assert scheduler.effects == []


def test_read_failure_pending_absence_drift_and_owner_mismatch_never_mutate(tmp_path):
    plan, observed = plan_evidence()
    observed.update(boot_sha256="a" * 64, session=1)
    scheduler = Scheduler(plan)
    with pytest.raises(ContinuityHold, match="ORDINARY_OWNER"):
        run(tmp_path, plan, {**observed, "sid": "S-1-5-21-43"}, scheduler, "register_disabled")
    with pytest.raises(ContinuityHold, match="STALE_OR_UNPROTECTED"):
        run(tmp_path, plan, {**observed, "head": "e" * 40}, scheduler, "register_disabled")
    with owner.owner_journal(tmp_path) as journal:
        executor = owner.Executor(owner.record(plan), observed, scheduler.preview, scheduler, journal)
        with pytest.raises(ContinuityHold, match="UNAPPROVED"):
            executor.execute("register_disabled", approval(plan, "status"))
        with pytest.raises(ContinuityHold, match="UNAPPROVED"):
            executor.execute("register_disabled", {"operation": "register_disabled", "plan_sha256": "e" * 64})
        with pytest.raises(RuntimeError, match="already running"):
            run(tmp_path, plan, observed, scheduler, "status")
    scheduler.fault = "read_failure"
    with pytest.raises(ContinuityHold, match="ACCESS_DENIED"):
        run(tmp_path, plan, observed, scheduler, "register_disabled")
    assert scheduler.effects == []
    scheduler.fault = "before"
    assert run(tmp_path, plan, observed, scheduler, "register_disabled")["status"] == "PENDING"
    scheduler.fault = None
    assert run(tmp_path, plan, observed, scheduler, "register_disabled")["status"] == "PENDING"
    scheduler.snapshot.update(absent=False, state=1, enabled=False, instances=[], processes=[],
                              xml=scheduler.preview.replace("</Settings>", "<WakeToRun>true</WakeToRun></Settings>"))
    with pytest.raises(ContinuityHold, match="FULL_XML_DRIFT"):
        run(tmp_path, plan, observed, scheduler, "status")
    assert scheduler.effects == ["register_disabled"]


def test_preexisting_exact_task_cannot_be_adopted(tmp_path):
    plan, observed = plan_evidence()
    observed.update(boot_sha256="a" * 64, session=1)
    scheduler = Scheduler(plan)
    scheduler.snapshot.update(absent=False, state=1, enabled=False, instances=[], processes=[], xml=scheduler.preview)
    with pytest.raises(ContinuityHold, match="WITHOUT_ORIGINAL_INTENT"):
        run(tmp_path, plan, observed, scheduler, "register_disabled")
    with pytest.raises(ContinuityHold, match="DISABLED_READBACK_REQUIRED"):
        run(tmp_path, plan, observed, scheduler, "enable")
    assert scheduler.effects == []


CHILD = '''import ctypes, hashlib, json, os, pathlib, sys
root = pathlib.Path(sys.argv[1])
source = root / "selenium_pipeline/development_zenbook_owner_executor_v1.py"
sys.path.insert(0, str(root))
from selenium_pipeline import development_zenbook_owner_executor_v1 as owner
kernel = ctypes.WinDLL("kernel32")
kernel.GetCommandLineW.restype = ctypes.c_wchar_p
print(json.dumps({**owner.native._current_process(), "command": kernel.GetCommandLineW(),
                  "image": sys.executable, "loaded_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                  "loaded_file": owner.__file__}), flush=True)
sys.stdin.readline()
raise SystemExit(7)
'''


def test_lost_start_witnesses_real_loaded_child_and_stop_stays_instance_bound(tmp_path, monkeypatch):
    plan, observed = plan_evidence()
    guard = tmp_path / "fixture-guard.py"
    guard.write_text(CHILD, encoding="utf-8")
    argv = ["-I", "-B", "-S", str(guard), str(ROOT), "--run-ticket", "$(Arg0)"]
    plan["task"]["actions"][0].update(execute=sys.executable, arguments=subprocess.list2cmdline(argv))
    plan["spec"]["interpreter_sha256"] = owner.sha(Path(sys.executable).read_bytes())
    monkeypatch.setattr(native, "proposed_plan", lambda spec: plan)
    observed.update(interpreter_sha256=plan["spec"]["interpreter_sha256"], boot_sha256="a" * 64,
                    session=native._current_process()["session_id"])
    scheduler = Scheduler(plan)
    assert run(tmp_path, plan, observed, scheduler, "register_disabled")["status"] == "VERIFIED"
    assert run(tmp_path, plan, observed, scheduler, "enable")["status"] == "VERIFIED"
    with pytest.raises(ContinuityHold, match="AND_READBACK_APPROVAL"):
        run(tmp_path, plan, observed, scheduler, "start")
    run(tmp_path, plan, observed, scheduler, "readback")
    scheduler.fault = "after"
    pending = run(tmp_path, plan, observed, scheduler, "start")
    assert pending["status"] == "PENDING"
    command = [sys.executable, *argv[:-1], pending["intent"]["ticket"]]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            raw = child.stdout.readline()
            evidence = native.strict_record(raw)
            source = ROOT / "selenium_pipeline/development_zenbook_owner_executor_v1.py"
            assert Path(evidence.pop("loaded_file")) == source
            assert evidence.pop("loaded_source_sha256") == owner.sha(source.read_bytes())
            assert evidence["pid"] == child.pid and evidence["parent_pid"] == os.getpid()
            scheduler.snapshot.update(state=4, instances=[{"engine": os.getpid(), "id": INSTANCE}],
                                      processes=[{**evidence, "sid": plan["spec"]["sid"],
                                                  "command": evidence["command"].replace(pending["intent"]["ticket"], "f" * 64)}])
            assert run(tmp_path, plan, observed, scheduler, "status")["effects"]["start"]["status"] == "PENDING"
            scheduler.snapshot["processes"][0]["command"] = evidence["command"]
            start = run(tmp_path, plan, observed, scheduler, "status")["effects"]["start"]
            assert start["status"] == "VERIFIED" and start["evidence"]["process"]["pid"] == child.pid
            scheduler.snapshot["instances"][0]["id"] = "49f857c1-60c0-40a5-a31b-664d5f26ac88"
            with pytest.raises(ContinuityHold, match="STOP_TARGET_CHANGED"):
                run(tmp_path, plan, observed, scheduler, "stop")
            scheduler.snapshot["instances"][0]["id"] = INSTANCE
            with windows.open_process(child.pid) as handle:
                assert handle.identity()["creation_100ns"] == evidence["creation_100ns"]
                assert run(tmp_path, plan, observed, scheduler, "stop")["status"] == "PENDING"
                assert run(tmp_path, plan, observed, scheduler, "stop")["status"] == "VERIFIED"
                _, errors = child.communicate(b"exit\n", timeout=10)
                assert not errors and handle.terminal()["exit_code"] == child.returncode == 7
            assert run(tmp_path, plan, observed, scheduler, "start")["status"] == "VERIFIED"
            assert scheduler.effects == ["register_disabled", "enable", "start", "stop"]
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)


def test_both_original_checkout_logs_must_prove_same_base_head_and_tree():
    run, attempt, base, head, tree, checkout = 73, 2, "a" * 40, "b" * 40, "c" * 40, "d" * 40
    jobs = [{"name": name, "id": num, "run_id": run, "head_sha": head, "conclusion": "success"}
            for num, name in enumerate(sorted(owner.REQUIRED_WINDOWS_JOBS), 12)]
    lines = (f'2026-12-11T08:00:03.0000000Z [command]"C:\\Program Files\\Git\\bin\\git.exe" log -1 --format=%H\n'
             f'2026-12-11T08:00:04.0000000Z {checkout}\n').encode("utf-8")

    def fetch(path):
        if path.endswith("jobs?per_page=100"):
            return {"jobs": jobs}
        return {"sha": checkout, "tree": {"sha": tree}, "parents": [{"sha": base}, {"sha": head}]}

    proof = owner._checkout_proof(run, attempt, base, head, tree, fetch, lambda _: lines)
    assert proof["checkout"] == checkout and len(proof["jobs"]) == 2
    with pytest.raises(ContinuityHold, match="BASE_OR_TREE_CHANGED"):
        owner._checkout_proof(run, attempt, "e" * 40, head, tree, fetch, lambda _: lines)


SCHEDULED = r'''import ctypes, os, pathlib, sys
source = pathlib.Path(__file__).parent / "source"
sys.path.insert(0, str(source))
from selenium_pipeline import development_zenbook_owner_executor_v1 as guard
from selenium_pipeline import development_zenbook_native_supervisor_v1 as native
fixture = native.strict_record((source.parent / "fixture.json").read_bytes())
plan, observed, snapshot = (fixture[k] for k in ("plan", "observed", "snapshot"))
# Inject only fixture admission and the Scheduler/WMI boundary. The readback,
# native file checks, Windows kernel witness and durable journal are real.
native.proposed_plan = lambda _: plan
native.socket.gethostname = lambda: "zenbook"
native.windows_sid = lambda: plan["spec"]["sid"]
native.ctypes.windll.shell32.IsUserAnAdmin = lambda: False
current = native._current_process()
kernel = ctypes.WinDLL("kernel32")
kernel.GetCommandLineW.restype = ctypes.c_wchar_p
snapshot["instances"] = [{"engine": current["parent_pid"], "id": fixture["instance"]}]
snapshot["processes"] = [{**current, "image": sys.executable, "command": kernel.GetCommandLineW(), "sid": plan["spec"]["sid"]}]
class Scheduler:
    def inventory(self):
        return snapshot
with guard.owner_journal(pathlib.Path(plan["state"]) / guard.JOURNAL) as journal:
    executor = guard.Executor(guard.record(plan), observed, fixture["preview"], Scheduler(), journal)
    result = executor.scheduled(sys.argv[-1])
    sys.stdout.buffer.write(guard.record(result))
'''


def test_scheduled_child_executes_native_loaded_readback_then_refuses_duplicate(tmp_path, monkeypatch):
    plan, observed = plan_evidence()
    source, state, entry = tmp_path / "source", tmp_path / "state", tmp_path / "guard.py"
    state.mkdir()
    journal_root = state / owner.JOURNAL
    shutil.copytree(ROOT / "selenium_pipeline", source / "selenium_pipeline", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "development_specs", source / "development_specs")
    (source / "docs").mkdir()
    shutil.copyfile(ROOT / "AGENTS.md", source / "AGENTS.md")
    contract = Path("docs/MicroGen_Universal_Verified_Code_Integration_and_Continuation_Contract_20261204.md")
    shutil.copyfile(ROOT / contract, source / contract)
    entry.write_text(SCHEDULED, encoding="utf-8")
    plan.update(source=str(source), state=str(state), guard=str(entry), plan_path=str(tmp_path / "plan.json"))
    plan["spec"].update(profile=str(tmp_path), guard_sha256=owner.sha(entry.read_bytes()),
                        interpreter_sha256=owner.sha(Path(sys.executable).read_bytes()))
    argv = ["-I", "-B", "-S", str(entry), "--run-ticket", "$(Arg0)"]
    plan["task"]["actions"][0].update(execute=sys.executable, arguments=subprocess.list2cmdline(argv))
    monkeypatch.setattr(native, "proposed_plan", lambda spec: plan)
    observed.update(guard_sha256=plan["spec"]["guard_sha256"], interpreter_sha256=plan["spec"]["interpreter_sha256"],
                    verified_paths={k: plan[k] for k in ("source", "state", "guard", "plan_path")},
                    boot_sha256="3" * 64, session=native._current_process()["session_id"])
    scheduler = Scheduler(plan)
    for operation in ("register_disabled", "enable", "readback"):
        run(journal_root, plan, observed, scheduler, operation)
    pending = run(journal_root, plan, observed, scheduler, "start")
    scheduler.snapshot["state"] = 4
    (tmp_path / "fixture.json").write_bytes(owner.record({"plan": plan, "observed": observed, "preview": scheduler.preview,
                                                        "snapshot": scheduler.snapshot, "instance": INSTANCE}))
    command = [sys.executable, *argv[:-1], pending["intent"]["ticket"]]
    proc = subprocess.run(command, capture_output=True, timeout=12)
    assert proc.returncode == 0 and not proc.stderr, proc.stderr
    result = native.strict_record(proc.stdout)
    assert result["status"] == "NATIVE_LOADED_SOURCE_VERIFIED"
    assert result["loaded"]["source_manifest_sha256"] == plan["spec"]["source_manifest_sha256"]
    assert result["continuation"]["status"] == "HELD_ZENBOOK_ORIGINAL_CODEX_EVIDENCE"
    duplicate = subprocess.run(command, capture_output=True, timeout=12)
    assert duplicate.returncode != 0 and b"TICKET_UNAUTHORIZED_OR_CONSUMED" in duplicate.stderr
    with owner.owner_journal(journal_root) as journal:
        assert journal.read(owner.sha(owner.record(plan)) + ":run_result") == result


def test_bootstrap_rejects_extra_and_drifted_installed_bytes(tmp_path, monkeypatch):
    script = ROOT / "scripts/Enter-ZenbookNativeSupervisor.py"
    spec = importlib.util.spec_from_file_location("zenbook_bootstrap_fixture", script)
    bootstrap = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bootstrap)
    git = shutil.which("git")
    monkeypatch.setattr(bootstrap, "GIT", git)
    installed = tmp_path / "installed"
    subprocess.run([git, "-c", "core.autocrlf=false", "clone", "--no-local", "--no-tags", "--depth", "1",
                    "-c", "core.autocrlf=false", str(ROOT), str(installed)],
                   capture_output=True, check=True, timeout=25)
    manifest = bootstrap.exact_source(installed)
    assert manifest["files"]["AGENTS.md"] == owner.sha((installed / "AGENTS.md").read_bytes())
    extra = installed / "sitecustomize.py"
    extra.write_bytes(b"# Unexpected module\n")
    with pytest.raises(ValueError, match="UNEXPECTED_INSTALLED_SOURCE_FILE"):
        bootstrap.exact_source(installed)
    extra.unlink()
    with (installed / "AGENTS.md").open("ab") as stream:
        stream.write(b"\n# fixture drift\n")
    with pytest.raises(ValueError, match="INSTALLED_SOURCE_BYTES_CHANGED"):
        bootstrap.exact_source(installed)
