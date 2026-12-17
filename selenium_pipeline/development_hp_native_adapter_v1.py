"""Installed ordinary-owner HP Scheduler composition. Never installed by an author.

Native locks, protected-source readback, original DPAPI enrollment and genuine
console approvals remain authoritative. No permission edits or arbitrary ports.
"""
from contextlib import contextmanager, ExitStack
import argparse
import copy
import json
import os
from pathlib import Path
import secrets
import sys
import time

from . import development_windows_owner_evidence_v1 as native
from . import development_portable_owner_enrollment_v1 as enrollment
from . import development_portable_scheduler_v1 as scheduler
from . import development_hp_independent_qa_v1 as qa
from . import development_zenbook_owner_executor_v1 as release
from .development_hp_qa_process_v1 import encode, sha, read_record, regular, write_once, execute
from .development_five_gates_v1 import require
from .development_hp_native_workflow_v1 import Workflow, load_plan
from .development_hp_tick_process_v1 import execute_tick, parent_binding, ENVIRONMENT as TICK_PARENT

GUARD = "scripts/Enter-PortableEngineeringSupervisor.py"


def bootstrap_hold(home, raw):
    owner = native.ordinary_owner(native.observe_current())
    require(Path(home) == enrollment.owner_home(owner), "HP_NATIVE_HOLD_OWNER_HOME_REQUIRED")
    with native.locked_path(Path(home) / "state", owner["sid"], directory=True):
        path = Path(home) / "state" / (sha(raw) + ".bootstrap-held.json")
        if not path.exists():
            write_once(path, raw)


class NativeOwner:
    def __init__(self, home, manifest, source_reader, ticket, release_pr):
        require(scheduler.pinned(ticket), "HP_NATIVE_EXACT_TICKET_REQUIRED")
        require(type(release_pr) is int and release_pr > 0, "HP_NATIVE_RELEASE_PR_REQUIRED")
        self.home, self.manifest, self.source_reader = Path(home), manifest, source_reader
        self.source, self.state = self.home / "source", self.home / "state"
        self.ticket, self.release_pr = ticket, release_pr
        self.folder = self.state / "scheduler" / ticket
        self.workflow, self.governor = self.state / "workflow", self.state / "governor"
        self.qa_root, self.scratch, self.wheels = self.state / "qa", self.home / "scratch", self.home / "wheels"
        self.enrollment = enrollment.LocalEnrollment(self.home, manifest, source_reader)
        self.journal = scheduler.Journal(self.folder)
        self.scheduler = scheduler.ComScheduler(self.source, effect_guard=self.effect_guard, audit=self.audit)
        self.context = None
        self.witness = scheduler.RetainedWitness(self.loaded)

    @contextmanager
    def locked_context(self):
        with ExitStack() as stack:
            # PR773 enrollment is readback only. Activation additionally requires
            # the exact operation's native console approval below.
            observed, binding = self.enrollment.context(self.release_pr, stack)
            verified = self.enrollment.verify(self.release_pr)
            owner = native.ordinary_owner(observed)
            require(owner["machine"].upper() == "HP" and verified["owner"] == owner, "HP_NATIVE_OWNER_REQUIRED")
            for path in (self.state / "scheduler", self.folder, self.workflow, self.governor,
                         self.qa_root, self.scratch, self.wheels):
                stack.enter_context(native.locked_path(path, owner["sid"], directory=True))
            for path, expected in ((self.home / "owner-guard" / "Enter-PortableEngineeringSupervisor.py", self.manifest["files"][GUARD]),):
                handle, _ = stack.enter_context(native.locked_path(path, owner["sid"]))
                require(native.digest(native.read_handle(handle)) == expected, "HP_NATIVE_INSTALLED_GUARD_DRIFT")
            pythonw = Path(binding["interpreter"]).with_name("pythonw.exe")
            handle, _ = stack.enter_context(native.locked_path(pythonw, owner["sid"]))
            windowless_sha = native.digest(native.read_handle(handle, limit=32 * 1024 * 1024))
            original = enrollment.strict(self.enrollment.read("proposal.json", owner["sid"], stack))
            current = scheduler.now()
            context = {"owner": owner, "source": {**binding, "files": self.manifest["files"], "windowless_sha256": windowless_sha},
                       "enrollment_sha256": verified["proposal_sha256"], "verified_100ns": current,
                       "expires_100ns": enrollment.lease_expiry(original, verified, current)}
            scheduler.check_context(context, current)
            previous, previous_stack = self.context, getattr(self, "context_stack", None)
            self.context = context
            self.context_stack = stack
            try:
                yield context
            finally:
                self.context = previous
                self.context_stack = previous_stack

    def current_main(self):
        return enrollment.live_main()

    def audit(self, value):
        require(self.context is not None, "HP_NATIVE_RETAINED_CONTEXT_REQUIRED")
        # Preserve original bridge stdout/stderr before parsing or interpreting.
        row = dict(value)
        for key in ("request", "stdout", "stderr"):
            raw = row.pop(key)
            path = self.folder / (sha(raw) + "." + key + ".raw")
            if not path.exists():
                write_once(path, raw)
            require(regular(path).read_bytes() == raw, "HP_NATIVE_RAW_BRIDGE_DRIFT")
            row[key + "_sha256"] = sha(raw)
        raw = encode(row)
        path = self.folder / (sha(raw) + ".bridge.json")
        if not path.exists():
            write_once(path, raw)

    @contextmanager
    def effect_guard(self, plan, operation, before):
        require(self.context is not None, "HP_NATIVE_RETAINED_CONTEXT_REQUIRED")
        enrollment.require_not_revoked(self.state)
        scheduler.check_plan(plan, self.context, scheduler.now())
        intent = self.journal.read(operation + ".intent")
        approved = self.journal.read(operation + ".approved")
        require(intent is not None and intent["before"] == before and approved == {
            "operation": operation, "plan_sha256": scheduler.digest(scheduler.record(plan)),
            "intent_sha256": scheduler.digest(scheduler.record(intent))}, "HP_NATIVE_ORIGINAL_CONSOLE_APPROVAL_REQUIRED")
        yield

    def check_acl(self, snapshot, owner):
        scheduler.check_scheduler_sddl(snapshot["folder_sddl"], owner["sid"], folder=True)
        if not snapshot["absent"]:
            scheduler.check_scheduler_sddl(snapshot["sddl"], owner["sid"])

    def console(self, operation, digest):
        scheduler.console_approval(operation, digest)

    def loaded(self, plan):
        intent = self.journal.read("start.intent")
        candidates = []
        for path in self.folder.glob("loaded-*.json"):
            with native.locked_path(path, plan["owner"]["sid"]) as (handle, _):
                value = enrollment.strict(native.read_handle(handle))
            if value["plan_sha256"] == scheduler.digest(scheduler.record(plan)) and value["creation_100ns"] >= intent["created_100ns"]:
                candidates.append(value)
        require(len(candidates) == 1, "HP_NATIVE_ORIGINAL_LOADED_WITNESS_AMBIGUOUS")
        return candidates[0]

    def witness_start(self, plan, intent, snapshot):
        # Scheduler Run acknowledgement may precede the native process. Bounded
        # readback is permitted; it never repeats Run or infers start from a PID.
        until = time.monotonic() + 20
        while True:
            try:
                result = self.witness.witness_start(plan, intent, snapshot)
                break
            except ValueError as exc:
                if str(exc) != "HP_NATIVE_ORIGINAL_LOADED_WITNESS_AMBIGUOUS" or time.monotonic() >= until:
                    raise
                time.sleep(.1)
        key = str(result["native"]["pid"]) + "-" + str(result["native"]["creation_100ns"])
        write_once(self.folder / ("witness-" + key + ".json"), scheduler.record(result))
        return result

    def require_retained(self, value):
        return self.witness.require_retained(value)

    def witness_terminal(self, value):
        return self.witness.witness_terminal(value)

    def check_enabled(self):
        require(self.context is not None, "HP_NATIVE_RETAINED_CONTEXT_REQUIRED")
        plan = self.journal.read("plan")
        enrollment.require_not_revoked(self.state)
        require(plan is not None and plan["nonce"] == self.ticket and plan["owner"] == self.context["owner"]
                and plan["enrollment_sha256"] == self.context["enrollment_sha256"]
                and plan["source"] == self.context["source"], "HP_NATIVE_RUNTIME_SOURCE_OR_OWNER_DRIFT")
        # Keep the original bounded PR773 enrollment lifetime. Recurrence does
        # not renew it, a source pin, a boot/session or a console approval.
        approved = scheduler.Activation(plan, self.scheduler, self.journal, self).verified("enable")
        require(approved["observed_100ns"] < plan["deadline_100ns"], "HP_NATIVE_ENABLE_OUTSIDE_REVIEW_WINDOW")
        snapshot = scheduler.Activation(plan, self.scheduler, self.journal, self).checked_inventory()
        require(snapshot["enabled"] and len(snapshot["instances"]) == 1, "HP_NATIVE_SINGLE_SCHEDULER_INSTANCE_REQUIRED")
        parent_pid = scheduler.native_parent_pid(os.getpid())
        parent = self.context_stack.enter_context(native.kernel.open_process(parent_pid))
        start = native.bind_start(parent, plan["owner"], plan["owner"]["boot"])
        key = str(start["pid"]) + "-" + str(start["creation_100ns"])
        with native.locked_path(self.folder / ("loaded-" + key + ".json"), plan["owner"]["sid"]) as (handle, _):
            loaded = enrollment.strict(native.read_handle(handle))
        check_runtime_parent(plan, snapshot, start, loaded, scheduler.native_parent_pid(parent_pid))

    def qa_request(self, step):
        binding, _ = qa.source_binding(self.source)
        return {"state_root": self.qa_root, "scratch_parent": self.scratch,
                "task": step["id"] + "-" + self.manifest["head"][:12], "tests": step["tests"],
                "expected_source_sha256": sha(encode(binding)), "independent": True, "target": None,
                "wheelhouse": self.wheels, "allow_public": False, "base": self.manifest["head"]}

    def run_qa(self, request):
        require(self.context is not None, "HP_NATIVE_RETAINED_CONTEXT_REQUIRED")
        enrollment.require_not_revoked(self.state)
        require(scheduler.now() < self.context["expires_100ns"], "HP_NATIVE_LOCAL_LEASE_EXPIRED")
        return qa.run_qa(repo=self.source, **request)

    def start_qa(self, request, intent):
        """Short tick starts a separately bounded guardian, then returns."""
        from .development_hp_native_long_stage_v1 import LongStage, MAX_SECONDS
        require(self.context is not None and self.current_main() == self.manifest["head"], "HP_NATIVE_RETAINED_CONTEXT_REQUIRED")
        enrollment.require_not_revoked(self.state)
        remaining = (self.context["expires_100ns"] - scheduler.now()) // scheduler.SECOND
        require(remaining > 60, "HP_NATIVE_QA_LEASE_DEADLINE_REQUIRED")
        mapping = read_record(self.workflow / (intent + ".task.json"))
        require(mapping["main"] == self.manifest["head"] and self.qa_request(mapping["step"]) == request,
                "HP_NATIVE_LONG_QA_REVIEWED_REQUEST_REQUIRED")
        guard = self.home / "owner-guard" / "Enter-PortableEngineeringSupervisor.py"
        pythonw = Path(self.context["source"]["interpreter"]).with_name("pythonw.exe")
        argv = [str(pythonw), "-I", "-B", "-S", str(guard), "--operation", "qa-worker",
                "--ticket", self.ticket, "--release-pr", str(self.release_pr), "--long-stage", intent]
        spec = dict(source=str(self.source), main=self.manifest["head"], ticket=self.ticket, intent=intent,
                    request={k: str(v) if isinstance(v, Path) else v for k, v in request.items()},
                    deadline_seconds=min(MAX_SECONDS, remaining - 30), owner=self.context["owner"],
                    guard_sha256=self.manifest["files"][GUARD])
        binding_path = regular(Path(os.environ.get(TICK_PARENT, "")))
        require(binding_path.parent.parent == self.folder and binding_path.parent.name.startswith("tick-"),
                "HP_NATIVE_ORIGINAL_TICK_HANDOFF_REQUIRED")
        binding = parent_binding(binding_path)
        require(binding["source"] == str(self.source), "HP_NATIVE_TICK_SOURCE_CHANGED")
        return LongStage(self.workflow, intent).start(argv, spec, owner=self.context["owner"], tick_parent=binding)

    def observe_qa(self, intent):
        from .development_hp_native_long_stage_v1 import LongStage
        return LongStage(self.workflow, intent).observe()

    def qa_worker(self, intent):
        """Fixed installed entrypoint; revalidate enrollment and original intent."""
        from .development_hp_native_long_stage_v1 import LongStage, MAX_SECONDS
        from .development_conditional_codex_supervisor_v1 import read as read_intent
        require(scheduler.pinned(intent), "HP_NATIVE_LONG_STAGE_INTENT_REQUIRED")
        stage = LongStage(self.workflow, intent)
        spec = read_record(stage.folder / "spec.json")
        mapping = read_record(self.workflow / (intent + ".task.json"))
        original, pin = read_intent(self.workflow / (intent + ".intent.json"))
        request = self.qa_request(mapping["step"])
        require(pin == intent and original["decision"]["action"] == "LOCAL"
                and original["decision"]["stage"] == mapping["step"]["stage"] == "RUN_INDEPENDENT_WINDOWS_TESTS"
                and original["main_sha"] == mapping["main"] == spec["main"] == self.manifest["head"]
                and spec["source"] == str(self.source) and spec["ticket"] == self.ticket and spec["intent"] == intent
                and spec["guard_sha256"] == self.manifest["files"][GUARD]
                and spec["owner"] == self.context["owner"]
                and spec["request"] == {k: str(v) if isinstance(v, Path) else v for k, v in request.items()},
                "HP_NATIVE_LONG_STAGE_SOURCE_OWNER_OR_REQUEST_CHANGED")
        original_intent, start = stage.original("intent.json"), stage.original("start.json")
        expected_argv = [str(Path(self.context["source"]["interpreter"]).with_name("pythonw.exe")), "-I", "-B", "-S",
                         str(self.home / "owner-guard" / "Enter-PortableEngineeringSupervisor.py"), "--operation", "qa-worker",
                         "--ticket", self.ticket, "--release-pr", str(self.release_pr), "--long-stage", intent]
        require(original_intent["argv"] == expected_argv and original_intent["spec_sha256"] == sha(encode(spec))
                and original_intent["private_tick_job_handoff"] is True,
                "HP_NATIVE_LONG_STAGE_FIXED_ARGV_CHANGED")
        current = native.observe_current()["process"]
        require(current == {k: start[k] for k in current},
                "HP_NATIVE_LONG_STAGE_ACTUAL_GUARDIAN_REQUIRED")
        require(self.current_main() == self.manifest["head"], "HP_NATIVE_LONG_STAGE_MAIN_CHANGED")
        enrollment.require_not_revoked(self.state)
        remaining = (start["creation_100ns"] + spec["deadline_seconds"] * scheduler.SECOND - scheduler.now()) // scheduler.SECOND
        require(1 <= remaining <= MAX_SECONDS, "HP_NATIVE_LONG_STAGE_DEADLINE_EXCEEDED")
        worker = stage.folder / "worker"
        require(not worker.exists(), "HP_NATIVE_LONG_STAGE_ORIGINAL_EFFECT_NO_REPLAY")
        worker.mkdir()
        # Constant code, no arbitrary method/command from a JSON request.
        code = ("import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
                "from selenium_pipeline.development_hp_qa_process_v1 import read_record,regular,sha; "
                "from selenium_pipeline import development_hp_independent_qa_v1 as q; "
                "p=Path(sys.argv[2]); assert sha(regular(p).read_bytes())==sys.argv[3]; "
                "s=read_record(p); r=s['request']; "
                "r.update({k:Path(r[k]) for k in ('state_root','scratch_parent','wheelhouse','target') if r.get(k) is not None}); "
                "v=q.run_qa(repo=Path(s['source']),**r); sys.exit(0 if v['status']=='PASSED' else 2)")
        argv = [sys.executable, "-I", "-B", "-c", code, str(self.source), str(stage.folder / "spec.json"), sha(encode(spec))]
        return execute(argv, cwd=self.source, folder=worker, timeout=int(remaining), independent=True)

    def read_stage(self, stage):
        enrollment.require_not_revoked(self.state)
        require(self.context is not None and scheduler.now() < self.context["expires_100ns"]
                and self.current_main() == self.manifest["head"], "HP_NATIVE_CURRENT_PROTECTED_MAIN_REQUIRED")
        if stage in ("REVIEW_SOURCE", "GUARDED_REFRESH"):
            require(self.source_reader(self.source) == self.manifest, "HP_NATIVE_GUARDED_SOURCE_READBACK_DRIFT")
            return {"stage": stage, "manifest_sha256": sha(enrollment.record(self.manifest)),
                    "owner": self.context["owner"], "source_readback_only": True}
        require(stage == "VERIFY_EXACT_CI", "HP_NATIVE_UNREVIEWED_STAGE")
        proof = release.release_receipt(self.release_pr, self.manifest, fetch=enrollment.github, read_log=enrollment.job_log)
        return {"stage": stage, "original_protected_release": proof}

    def worker_state(self):
        # Examine only this reviewed queue's original retained-start receipts.
        # A missing terminal can prove a live process; a recycled PID cannot.
        unknown, active = False, False
        from .development_hp_native_long_stage_v1 import LongStage
        for folder in self.workflow.glob("*.long"):
            status = LongStage(self.workflow, folder.name[:-5]).observe()["status"]
            unknown |= status == "UNCERTAIN"
            active |= status == "RUNNING"
        for step in load_plan(self.source, self.manifest)["steps"]:
            if step["stage"] != "RUN_INDEPENDENT_WINDOWS_TESTS":
                continue
            task = self.qa_request(step)["task"]
            job = self.qa_root / task
            if not job.exists():
                continue
            if (job / "result.json").exists():
                qa.verify_result(job, read_record(job / "result.json"))
                continue
            for folder in job.iterdir():
                if not folder.is_dir() or not (folder / "intent.json").exists():
                    continue
                if "argv" not in read_record(folder / "intent.json"):
                    continue  # Dependency recovery intent is not a process start.
                if (folder / "terminal.json").exists():
                    qa.verify_process(folder)
                    continue
                if not (folder / "start.json").exists():
                    unknown = True
                    continue
                original = read_record(folder / "start.json")
                try:
                    with native.kernel.open_process(original["pid"]) as process:
                        # Reopening a PID never recovers original terminal
                        # custody. It can establish a same-identity live wait.
                        fresh = native.retain_start(process, native.boot_identity())
                        require(fresh == original, "HP_NATIVE_ACTIVE_WORKER_IDENTITY_DRIFT")
                        current = native.bind_terminal(process, fresh)
                        if current["status"] == "RUNNING_HANDLE_OBSERVED":
                            active = True
                        else:
                            unknown = True
                except (ValueError, OSError):
                    unknown = True
        return "UNKNOWN" if unknown else "ACTIVE" if active else "ABSENT"


def check_runtime_parent(plan, snapshot, start, loaded, parent_pid):
    instance = snapshot["instances"][0]
    require(start["image"] == plan["action"]["execute"] and instance["action"] == start["image"]
            and (start["pid"] == instance["engine"] or parent_pid == instance["engine"]),
            "HP_NATIVE_RUNTIME_SCHEDULER_PARENT_LINK_REQUIRED")
    require(loaded == {"plan_sha256": scheduler.digest(scheduler.record(plan)), "nonce": plan["nonce"],
                       "source": plan["source"], "action": plan["action"], "pid": start["pid"],
                       "creation_100ns": start["creation_100ns"]}, "HP_NATIVE_RUNTIME_LOADED_IDENTITY_DRIFT")


def windowless(home, manifest, source_reader, ticket):
    """pythonw bootstrap -> exact python.exe, no console in either process.

    No workflow authority is inferred here. The child re-enters PR773 and the
    exact enabled-plan gate before any QA, claim or integration observation.
    """
    owner = native.ordinary_owner(native.observe_current())
    home = Path(home)
    require(home == enrollment.owner_home(owner) and owner["machine"].upper() == "HP", "HP_NATIVE_WINDOWLESS_OWNER_REQUIRED")
    folder = home / "state/scheduler" / ticket
    with ExitStack() as stack:
        for path in (*reversed(home.parents), home, home / "state", home / "state/scheduler", folder):
            stack.enter_context(native.locked_path(path, owner["sid"], directory=True, ancestor=path in home.parents,
                hp_volume_root=path == Path("C:/")))
        with native.locked_path(folder / "plan.json", owner["sid"]) as (handle, _):
            plan = enrollment.strict(native.read_handle(handle))
        require(plan["owner"] == owner and plan["nonce"] == ticket and plan["source"]["files"] == manifest["files"]
                and plan["source"]["main"] == manifest["head"], "HP_NATIVE_WINDOWLESS_PLAN_DRIFT")
        require(source_reader(home / "source") == manifest, "HP_NATIVE_WINDOWLESS_SOURCE_DRIFT")
        require(sha(regular(Path(sys.executable)).read_bytes()) == plan["source"]["windowless_sha256"], "HP_NATIVE_WINDOWLESS_IMAGE_DRIFT")
        observed = native.observe_current()["process"]
        loaded = {"plan_sha256": scheduler.digest(scheduler.record(plan)), "nonce": ticket, "source": plan["source"],
                  "action": plan["action"], "pid": observed["pid"], "creation_100ns": observed["creation_100ns"]}
        key = str(observed["pid"]) + "-" + str(observed["creation_100ns"])
        write_once(folder / ("loaded-" + key + ".json"), scheduler.record(loaded))
        if not (folder / "start.verified.json").exists():
            deadline = time.monotonic() + 30
            ack = folder / ("witness-" + key + ".json")
            while not ack.exists() and time.monotonic() < deadline:
                time.sleep(.1)
            with native.locked_path(ack, owner["sid"]) as (handle, _):
                witness = enrollment.strict(native.read_handle(handle))
            require(witness["loaded"] == loaded, "HP_NATIVE_WINDOWLESS_WITNESS_DRIFT")
        python = Path(plan["source"]["interpreter"])
        with native.locked_path(python, owner["sid"]) as (handle, _):
            require(native.digest(native.read_handle(handle, limit=32 * 1024 * 1024)) == plan["source"]["interpreter_sha256"],
                    "HP_NATIVE_CHILD_INTERPRETER_DRIFT")
        run = folder / ("tick-" + key)
        run.mkdir()
        stack.enter_context(native.locked_path(run, owner["sid"], directory=True))
        result = execute_tick([str(python), "-I", "-B", "-S", str(home / "owner-guard/Enter-PortableEngineeringSupervisor.py"),
                          "--ticket", ticket], cwd=home / "source", folder=run, timeout=780, owner=owner)
        require(result["status"] == "TERMINAL", "HP_NATIVE_CHILD_OUTCOME_UNCERTAIN_NO_REPLAY")
        return result["terminal"]["terminal"]["exit_code"]


def entry(home, manifest, source_reader, argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticket", required=True)
    parser.add_argument("--operation", choices=("prepare", "register_disabled", "enable", "start", "stop", "reconcile", "run", "qa-worker"), default="run")
    parser.add_argument("--long-stage", help="Original immutable local-stage intent; never an arbitrary command")
    parser.add_argument("--release-pr", type=int)
    parser.add_argument("--original-operation", choices=scheduler.OPERATIONS)
    args = parser.parse_args(argv)
    require(scheduler.pinned(args.ticket), "HP_NATIVE_EXACT_TICKET_REQUIRED")
    require((args.operation == "qa-worker") == (args.long_stage is not None), "HP_NATIVE_FIXED_LONG_STAGE_OPERANDS_REQUIRED")
    if Path(sys.executable).name.casefold() == "pythonw.exe" and args.operation != "qa-worker":
        require(args.operation == "run" and args.release_pr is None and args.original_operation is None, "HP_NATIVE_FIXED_WINDOWLESS_ACTION_REQUIRED")
        return windowless(home, manifest, source_reader, args.ticket)
    config = Path(home) / "state/scheduler" / args.ticket / "runtime.json"
    observed = native.ordinary_owner(native.observe_current())
    with native.locked_path(config, observed["sid"]) as (handle, _):
        setup = enrollment.strict(native.read_handle(handle))
    require(set(setup) == {"ticket", "release_pr"} and setup["ticket"] == args.ticket
            and (args.release_pr is None or args.release_pr == setup["release_pr"]), "HP_NATIVE_REVIEWED_RUNTIME_OPERANDS_REQUIRED")
    owner = NativeOwner(home, manifest, source_reader, args.ticket, setup["release_pr"])
    try:
        if args.operation == "run":
            result = Workflow(owner, load_plan(owner.source, manifest)).cycle()
        elif args.operation == "qa-worker":
            with owner.locked_context():
                activation = scheduler.Activation(owner.journal.read("plan"), owner.scheduler, owner.journal, owner)
                snapshot = activation.checked_inventory()
                require(snapshot["enabled"] is True, "HP_NATIVE_LONG_STAGE_SUPERVISION_DISABLED")
                result = owner.qa_worker(args.long_stage)
        else:
            with owner.locked_context() as context:
                if args.operation == "prepare":
                    current = scheduler.now()
                    action = scheduler.action_for(context, args.ticket)
                    xml = owner.scheduler.preview(scheduler.compile_recurring_xml(context["owner"]["sid"], action, current))
                    plan = scheduler.make_plan(context, owner.scheduler.inventory(), xml, created=current,
                        deadline=min(current + 600 * scheduler.SECOND, context["expires_100ns"]), nonce=args.ticket)
                    owner.journal.write("plan", plan)
                    result = {"status": "EXACT_RECURRING_PLAN_REQUIRES_OWNER_OPERATION_APPROVAL", "plan_sha256": scheduler.digest(scheduler.record(plan))}
                else:
                    activation = scheduler.Activation(owner.journal.read("plan"), owner.scheduler, owner.journal, owner)
                    result = (activation.reconcile(args.original_operation) if args.operation == "reconcile"
                              else activation.execute(args.operation))
        print(json.dumps(result, sort_keys=True))
        return 0
    finally:
        owner.witness.close()
