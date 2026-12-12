"""Execute a single exact, console-approved Zenbook owner enrollment."""
from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import sys
import time
from uuid import UUID
import xml.etree.ElementTree as ET

from . import development_zenbook_native_supervisor_v1 as native
from . import development_zenbook_postworker_v1 as post
from . import development_zenbook_windows_observer_v1 as windows
from .development_ci_gated_merge_v1 import REQUIRED_WINDOWS_JOBS
from .development_five_gates_v1 import ContinuityHold, REPO, require
from .development_pending_merge_restart_bridge_v1 import _verified_merged_ci
from .development_universal_integration_contract_v1 import load_contract
from .development_yoga6_evidence_graph_v1 import owner_journal
from .development_yoga6_next_task_v1 import encode, sha
from .development_zeno_governor_v1 import observe as observe_zeno
from .recovery_registry import lookup_mechanism


KIND = "zenbook_native_owner_executor"
SIGNATURE = "ZENBOOK_EXACT_ENROLLMENT_WITHOUT_OWNER_SCHEDULER_EXECUTOR"
MECHANISM = "JOURNAL_EXACT_ZENBOOK_SCHEDULER_INTENT_AND_WITNESS_LOADED_PROCESS"
IDENTITY_RECOVERY = ("zenbook_owner_identity_bridge", "ZENBOOK_SCHEDULER_IDENTITY_UNAVAILABLE",
                     "NATIVE_ZENBOOK_IDENTITY_AND_PROGRESS_FREE_SCHEDULER_BRIDGE")
TASK = "\\" + native.TASK_NAME
OWNER_SID = "S-1-5-21-4249466901-2053206008-1142694599-1001"
OWNER_PROFILE = Path(r"C:\Users\tlyoo")
GH = r"C:\Program Files\GitHub CLI\gh.exe"
POWERSHELL = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
NAMESPACE = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
STATE = {1: "Disabled", 3: "Ready", 4: "Running"}
OPERATIONS = ("register_disabled", "enable", "start", "stop")
JOURNAL = "owner-executor"
OWNER_REJECTIONS = {
    (reason + "\r\n").encode("ascii"): reason
    for reason in (
        "ZENBOOK_NATIVE_MACHINE_MISMATCH",
        "ZENBOOK_ENROLLED_SID_MISMATCH",
        "ZENBOOK_INTERACTIVE_SESSION_REQUIRED",
        "ZENBOOK_NON_ELEVATED_OWNER_REQUIRED",
        "ZENBOOK_OWNER_PROFILE_REGISTRATION_UNAVAILABLE",
        "ZENBOOK_OWNER_PROFILE_REGISTRATION_CHANGED",
        "ZENBOOK_LOCAL_PATH_ACL_UNAVAILABLE",
        "ZENBOOK_LOCAL_PATH_OWNER_MISMATCH",
        "ZENBOOK_LOCAL_PATH_SHARED_WRITE",
        "ZENBOOK_NATIVE_BOOT_READ_UNAVAILABLE",
    )
}


def record(body):
    return encode(body) + b"\n"


def _path(path):
    attrs = path.lstat()
    require(not attrs.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(attrs.st_mode) or (stat.S_ISREG(attrs.st_mode) and attrs.st_nlink == 1)),
            "ZENBOOK_REDIRECTED_OR_SHARED_PATH")
    return path


def _output(argv, *, data=None, limit=post.RECORD_LIMIT, timeout=12):
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    require(not result.stderr and len(result.stdout) <= limit, "ZENBOOK_READBACK_OUTPUT_UNCERTAIN")
    return result.stdout


def github(path):
    require(path.startswith("repos/" + REPO + "/"), "ZENBOOK_RELEASE_RESOURCE_INVALID")
    raw = _output([GH, "api", "--method", "GET", path], limit=4_000_000)
    return native.strict_record(raw) if len(raw) <= post.RECORD_LIMIT else _large_record(raw)


def _large_record(raw):
    import json

    def invalid_constant(_value):
        raise ContinuityHold("ZENBOOK_RECORD_NONFINITE")

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=post.unique_fields, parse_constant=invalid_constant)
    require(type(value) is dict, "ZENBOOK_RELEASE_RECORD_REQUIRED")
    return value


def live_main(fetch=github):
    value = fetch(f"repos/{REPO}/branches/main")
    protection = value.get("protection", {})
    checks = protection.get("required_status_checks", {})
    require(value["name"] == "main" and value["protected"] is True
            and protection.get("enabled") is True and checks.get("enforcement_level") == "everyone"
            and REQUIRED_WINDOWS_JOBS <= set(checks.get("contexts", ()))
            and post.pinned(value["commit"]["sha"], native.SHA), "ZENBOOK_PROTECTED_MAIN_UNVERIFIED")
    return value["commit"]["sha"]


def _job_log(job):
    require(type(job) is int and job > 0, "ZENBOOK_CI_JOB_ID_INVALID")
    try:
        return _output([GH, "api", "--method", "GET", f"repos/{REPO}/actions/jobs/{job}/logs"], limit=8_000_000)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ContinuityHold("ZENBOOK_ORIGINAL_ACTIONS_CHECKOUT_LOG_UNAVAILABLE") from exc


def _checkout_proof(run, attempt, base, head, tree, fetch, read_log):
    prefix = f"repos/{REPO}/"
    jobs = fetch(prefix + f"actions/runs/{run}/attempts/{attempt}/jobs?per_page=100")["jobs"]
    evidence = []
    checkouts = set()
    for row in jobs:
        if row["name"] not in REQUIRED_WINDOWS_JOBS:
            continue
        require(row["run_id"] == run and row["head_sha"] == head and row["conclusion"] == "success",
                "ZENBOOK_CI_JOB_DRIFT")
        raw = read_log(row["id"])
        # actions/checkout v4 emits the checked-out commit before test code.
        lines = raw.decode("utf-8").splitlines()
        indexes = [i for i, line in enumerate(lines) if re.fullmatch(r"\S+ \[command\].+git(?:\.exe)?[\" ]+log -1 --format=%H", line)]
        require(len(indexes) == 1 and indexes[0] + 1 < len(lines), "ZENBOOK_EXACT_CI_CHECKOUT_LOG_REQUIRED")
        final_line = re.fullmatch(r"\S+ ([a-f0-9]{40})", lines[indexes[0] + 1])
        require(final_line is not None, "ZENBOOK_EXACT_CI_CHECKOUT_LOG_REQUIRED")
        checkout = final_line[1]
        checkouts.add(checkout)
        evidence.append({"job": row["id"], "name": row["name"], "log_sha256": sha(raw)})
    require(len(evidence) == 2 and {row["name"] for row in evidence} == REQUIRED_WINDOWS_JOBS
            and len(checkouts) == 1, "ZENBOOK_REQUIRED_JOBS_TESTED_DIFFERENT_CHECKOUTS")
    checkout = checkouts.pop()
    commit = fetch(prefix + "git/commits/" + checkout)
    require(commit.get("sha") == checkout and commit["tree"]["sha"] == tree
            and [p["sha"] for p in commit["parents"]] == [base, head], "ZENBOOK_CI_CHECKOUT_BASE_OR_TREE_CHANGED")
    return {"checkout": checkout, "jobs": evidence}


def release_receipt(number, manifest, fetch=github, read_log=_job_log):
    require(type(number) is int and 1 <= number < 1_000_000, "ZENBOOK_RELEASE_PR_REQUIRED")
    main, tree = manifest["head"], manifest["tree"]
    require(live_main(fetch) == main, "ZENBOOK_STALE_OR_UNPROTECTED_MAIN")
    pr = fetch(f"repos/{REPO}/pulls/{number}")
    head, branch = pr["head"]["sha"], pr["head"]["ref"]
    commit = fetch(f"repos/{REPO}/git/commits/{main}")
    parents = commit["parents"]
    require(commit["tree"]["sha"] == tree and len(parents) == 1
            and post.pinned(head, native.SHA) and post.pinned(parents[0]["sha"], native.SHA),
            "ZENBOOK_RELEASE_TREE_OR_BASE_UNVERIFIED")
    base = parents[0]["sha"]
    run = _verified_merged_ci(pr_number=number, head_sha=head, base_sha=base,
                              merged_sha=main, branch=branch, fetch=fetch)
    original = fetch(f"repos/{REPO}/actions/runs/{run}")
    require(original["id"] == run and original["head_sha"] == head and original["conclusion"] == "success",
            "ZENBOOK_CI_RUN_CHANGED")
    associations = original["pull_requests"]
    if associations:
        require([(row["number"], row["head"]["sha"], row["base"]["sha"], row["base"]["ref"])
                 for row in associations] == [(number, head, base, "main")], "ZENBOOK_EXACT_CI_BASE_CHANGED")
        base_proof = {"pull_requests": associations}
    else:
        base_proof = _checkout_proof(run, original["run_attempt"], base, head, tree, fetch, read_log)
    require(live_main(fetch) == main, "ZENBOOK_STALE_OR_UNPROTECTED_MAIN")
    return {"main": main, "tree": tree, "pull_request": number, "head": head, "base": base,
            "windows_run": run, "windows_attempt": original["run_attempt"], "exact_base_evidence": base_proof}


class Scheduler:
    def __init__(self, source, sid):
        script = (source / "scripts/Invoke-ZenbookOwnerScheduler.ps1").read_text(encoding="utf-8")
        self.command = [POWERSHELL, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                        base64.b64encode(script.encode("utf-16-le")).decode("ascii")]
        self.sid = sid

    def call(self, operation, **fields):
        prefix = "ZENBOOK_SCHEDULER_" + operation.upper()
        data = record({"operation": operation, "sid": self.sid, **fields})
        try:
            result = subprocess.run(self.command, input=data, capture_output=True, timeout=12, check=True)
        except subprocess.CalledProcessError as exc:
            # Only the exact bridge rejection format can provide a public reason.
            reason = OWNER_REJECTIONS.get(exc.stderr) if exc.returncode == 1 and not exc.stdout else None
            raise ContinuityHold(reason or prefix + "_FAILED") from exc
        except subprocess.TimeoutExpired as exc:
            raise ContinuityHold(prefix + "_TIMEOUT") from exc
        except OSError as exc:
            raise ContinuityHold(prefix + "_LAUNCH_UNAVAILABLE") from exc
        require(not result.stderr, prefix + "_UNEXPECTED_STDERR")
        try:
            return native.strict_record(result.stdout)
        except ValueError as exc:
            raise ContinuityHold(prefix + "_INVALID_RECORD") from exc

    def inventory(self):
        value = self.call("inventory")
        require(value.get("path") == TASK and type(value.get("absent")) is bool,
                "ZENBOOK_SCHEDULER_READBACK_SCHEMA")
        if value["absent"]:
            post.fields(value, "absent path", "ZENBOOK_SCHEDULER_ABSENCE_UNVERIFIED")
        else:
            post.fields(value, "absent path xml enabled state instances processes last_task_result",
                        "ZENBOOK_SCHEDULER_READBACK_SCHEMA")
        return value

    def effect(self, operation, task, preview, before, intent):
        fields = {"action": task["actions"][0], "preview_xml": preview}
        if not before["absent"]:
            fields.update({name: before[name] for name in ("xml", "state", "enabled")})
        if operation == "start":
            fields["ticket"] = intent["ticket"]
        if operation == "stop":
            fields["process"] = intent["target"]
        self.call(operation, **fields)


def _xml(xml, task, enabled):
    """Verify the operands, then preserve the full definition except Enabled."""
    require(type(xml) is str and 0 < len(xml) < 32_000 and "<!" not in xml, "ZENBOOK_TASK_XML_INVALID")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ContinuityHold("ZENBOOK_TASK_XML_INVALID") from exc

    def nodes(parent, name):
        return parent.findall(NAMESPACE + name)

    def only(parent, name):
        values = nodes(parent, name)
        require(len(values) == 1, "ZENBOOK_TASK_XML_MISSING_OR_AMBIGUOUS_" + name)
        return values[0]

    def value(parent, name, default=None):
        values = nodes(parent, name)
        require(len(values) <= 1, "ZENBOOK_TASK_XML_DUPLICATE_" + name)
        return values[0].text if values else default

    settings = only(root, "Settings")
    principals, actions = only(root, "Principals"), only(root, "Actions")
    principal, action = only(principals, "Principal"), only(actions, "Exec")
    triggers = nodes(root, "Triggers")
    expected = task["actions"][0]
    require(root.tag == NAMESPACE + "Task" and len(principals) == len(actions) == 1
            and len(triggers) <= 1 and (not triggers or len(triggers[0]) == 0)
            and value(only(root, "RegistrationInfo"), "URI") == TASK
            and value(principal, "UserId") == task["principal_sid"]
            and value(principal, "LogonType") == "InteractiveToken"
            and value(principal, "RunLevel", "LeastPrivilege") == "LeastPrivilege"
            and value(action, "Command") == expected["execute"]
            and value(action, "Arguments") == expected["arguments"]
            and value(action, "WorkingDirectory") == expected["working_directory"]
            and value(settings, "MultipleInstancesPolicy", "IgnoreNew") == "IgnoreNew"
            and value(settings, "Enabled", "true") == str(enabled).lower()
            and value(settings, "AllowStartOnDemand", "true") == "true"
            and value(settings, "Hidden", "false") == "false"
            and value(settings, "ExecutionTimeLimit") in ("PT120S", "PT2M", "PT2M0S")
            and not nodes(settings, "RestartOnFailure"), "ZENBOOK_TASK_PRINCIPAL_ACTION_OR_POLICY_DRIFT")
    for item in nodes(settings, "Enabled"):
        settings.remove(item)
    return ET.canonicalize(ET.tostring(root, encoding="unicode"), strip_text=True)


def approved_console(operation, plan_sha):
    require(sys.stdin.isatty() and sys.stderr.isatty(), "ZENBOOK_INTERACTIVE_EXACT_APPROVAL_REQUIRED")
    challenge = f"{operation} {plan_sha}"
    print(f"Type the exact operation and reviewed enrollment SHA-256: {challenge}", file=sys.stderr, flush=True)
    require(input() == challenge, "ZENBOOK_EXACT_PLAN_OPERATION_UNAPPROVED")
    return {"operation": operation, "plan_sha256": plan_sha}


class Executor:
    """Owner-local transaction. A pending intent grants only OS readback."""

    def __init__(self, raw_plan, observed, preview, scheduler, journal, *, process=windows.open_process):
        self.raw, self.digest = raw_plan, sha(raw_plan)
        self.plan = native.exact_plan(raw_plan)
        self.observed, self.scheduler, self.journal = observed, scheduler, journal
        self.preview, self.process = preview, process
        self.definition = _xml(preview, self.plan["task"], False)

    def _key(self, name):
        return self.digest + ":" + name

    def read(self, name):
        return self.journal.read(self._key(name))

    def write(self, name, value):
        return self.journal.record(self._key(name), value)

    def _task(self, snapshot):
        if snapshot["absent"]:
            original = self.read("register_disabled")
            require(original is None or original["status"] == "PENDING", "ZENBOOK_REGISTERED_TASK_DISAPPEARED")
            return None
        require(type(snapshot["enabled"]) is bool and snapshot["state"] in STATE
                and type(snapshot["instances"]) is list and type(snapshot["processes"]) is list,
                "ZENBOOK_TASK_STATE_UNCERTAIN")
        xml = snapshot["xml"]
        require(_xml(xml, self.plan["task"], snapshot["enabled"]) == self.definition,
                "ZENBOOK_TASK_FULL_XML_DRIFT")
        disabled = self.read("register_disabled")
        original = None
        if disabled is not None and disabled["status"] == "VERIFIED":
            original = disabled["evidence"]
            require(_xml(original["xml"], self.plan["task"], False) == self.definition
                    and sha(original["xml"].encode("utf-8")) == original["xml_sha256"],
                    "ZENBOOK_DISABLED_ORIGINAL_XML_CHANGED")
        return {"definition": self.plan["task"], "xml_sha256": sha(xml.encode("utf-8")),
                "state": STATE[snapshot["state"]], "enabled": snapshot["enabled"],
                "verified_disabled_registration": original}

    def _checked(self, snapshot, approval, operation):
        observed = {**self.observed, "task": self._task(snapshot)}
        native.check_enrollment(self.raw, approval=approval, observed=observed, operation=operation)
        return observed

    def _verify_status(self, snapshot):
        task = self._task(snapshot)
        native.verify_enrollment_observation(self.plan, self.digest, {**self.observed, "task": task}, "status")
        return task

    def _process(self, snapshot, intent):
        if snapshot["state"] != 4 or len(snapshot["instances"]) != 1 or intent["boot"] != self.observed["boot_sha256"]:
            return None
        instance = snapshot["instances"][0]
        action = self.plan["task"]["actions"][0]
        expected = windows.command_argv('"' + action["execute"] + '" ' +
                                        action["arguments"].replace("$(Arg0)", intent["ticket"]))
        matches = [p for p in snapshot["processes"] if p["command"] and p["image"]
                   and p["sid"] == self.plan["spec"]["sid"] and p["session_id"] == intent["session"]
                   and instance["engine"] in (p["pid"], p["parent_pid"])
                   and windows.command_argv(p["command"]) == expected]
        if len(matches) != 1:
            return None
        row = matches[0]
        with self.process(row["pid"]) as handle:
            identity = handle.identity()
        if not (abs(identity["creation_100ns"] - row["creation_100ns"]) < 10
                and intent["created"] <= identity["creation_100ns"] < self.plan["spec"]["valid_until_100ns"]
                and identity["session_id"] == row["session_id"]
                and os.path.samefile(identity["image"], row["image"])
                and os.path.samefile(identity["image"], action["execute"])):
            return None
        return {**row, **identity, "engine": instance["engine"], "instance": str(UUID(instance["id"])),
                "image_sha256": self.observed["interpreter_sha256"], "command_sha256": sha(record(expected))}

    def _reconcile(self, snapshot):
        task = self._task(snapshot)
        if task is None:
            return
        for operation in OPERATIONS:
            row = self.read(operation)
            if row is None or row["status"] != "PENDING":
                continue
            evidence = {"plan_sha256": self.digest, "xml": snapshot["xml"], "xml_sha256": task["xml_sha256"],
                        "state": task["state"], "observed_100ns": post.now_100ns()}
            if operation == "register_disabled" and task["state"] == "Disabled" and not snapshot["instances"]:
                pass
            elif operation == "enable" and task["state"] == "Ready" and not snapshot["instances"]:
                pass
            elif operation == "start":
                process = self._process(snapshot, row["intent"])
                if process is None:
                    continue
                evidence["process"] = process
            elif operation == "stop" and not snapshot["instances"] and task["state"] == "Ready":
                evidence["target"] = row["intent"]["target"]
                evidence["disposition"] = "ORIGINAL_INSTANCE_NO_LONGER_SCHEDULED"
            else:
                continue
            self.write(operation, {**row, "status": "VERIFIED", "evidence": evidence})

    def execute(self, operation, approval):
        # Validate the exact approval and original plan even for reconciliation.
        # Status shape permits transitions whose acknowledgments were lost.
        require(operation in (*OPERATIONS, "status")
                and approval == {"operation": operation, "plan_sha256": self.digest},
                "ZENBOOK_EXACT_PLAN_OPERATION_UNAPPROVED")
        snapshot = self.scheduler.inventory()
        self._verify_status(snapshot)
        self._reconcile(snapshot)
        if operation == "status":
            return {"status": "ZENBOOK_OWNER_STATUS", "task": snapshot, "effects": {
                name: self.read(name) for name in (*OPERATIONS, "loaded", "run_result", "exit")},
                "uncertain_responses": {name: self.read(name + "_error") for name in OPERATIONS}}
        prior = self.read(operation)
        if prior is not None:
            return prior
        require(not any((step := self.read(name)) is not None and step["status"] == "PENDING"
                        for name in OPERATIONS), "ZENBOOK_ORIGINAL_SCHEDULER_EFFECT_PENDING")
        self._checked(snapshot, approval, operation)
        return self._issue(operation, snapshot, approval)

    def approve_readback(self, approval):
        require(approval == {"operation": "readback", "plan_sha256": self.digest},
                "ZENBOOK_EXACT_PLAN_OPERATION_UNAPPROVED")
        snapshot = self.scheduler.inventory()
        checked = self._verify_status(snapshot)
        require(checked is not None and checked["state"] == "Ready"
                and not snapshot["instances"] and self.read("start") is None
                and self.read("enable") is not None and self.read("enable")["status"] == "VERIFIED",
                "ZENBOOK_READBACK_APPROVAL_REQUIRES_GUARDED_READY")
        value = {"status": "ZENBOOK_ONE_SHOT_READBACK_APPROVED", "approval": approval}
        self.write("readback", value)
        return value

    def _issue(self, operation, snapshot, approval):
        intent = {"approval": approval, "created": post.now_100ns(), "boot": self.observed["boot_sha256"],
                  "session": self.observed["session"], "before_sha256": sha(record(snapshot))}
        if operation == "register_disabled":
            require(snapshot["absent"], "ZENBOOK_EXISTING_TASK_WITHOUT_ORIGINAL_INTENT")
        if operation == "start":
            enabled = self.read("enable")
            require(enabled is not None and enabled["status"] == "VERIFIED" and self.read("readback") is not None
                    and not snapshot["instances"], "ZENBOOK_START_REQUIRES_GUARDED_ENABLE_AND_READBACK_APPROVAL")
            intent["ticket"] = secrets.token_hex(32)
        if operation == "stop":
            start = self.read("start")
            require(start is not None and start["status"] == "VERIFIED", "ZENBOOK_STOP_ORIGINAL_START_REQUIRED")
            target = self._process(snapshot, start["intent"])
            require(target is not None and target == start["evidence"]["process"], "ZENBOOK_STOP_TARGET_CHANGED")
            intent["target"] = target
        row = {"status": "PENDING", "operation": operation, "intent": intent, "before": snapshot}
        self.write(operation, row)
        try:
            self.scheduler.effect(operation, self.plan["task"], self.preview, snapshot, intent)
            self._reconcile(self.scheduler.inventory())
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            error = {"status": "UNCERTAIN_NO_REPLAY", "intent": intent,
                     "reason": str(exc) if isinstance(exc, ContinuityHold) else type(exc).__name__}
            cause = exc.__cause__
            if isinstance(cause, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
                error["bridge"] = {"outcome": type(cause).__name__, "exit": getattr(cause, "returncode", None),
                                   "stdout_sha256": sha(cause.stdout or b""), "stderr_sha256": sha(cause.stderr or b"")}
            self.write(operation + "_error", error)
        return self.read(operation)

    def scheduled(self, ticket):
        approval = self.read("readback")
        start = self.read("start")
        require(approval is not None and start is not None and post.pinned(ticket)
                and ticket == start["intent"]["ticket"] and self.read("loaded") is None,
                "ZENBOOK_SCHEDULED_START_TICKET_UNAUTHORIZED_OR_CONSUMED")
        snapshot = self.scheduler.inventory()
        observed = self._checked(snapshot, approval["approval"], "readback")
        process = self._process(snapshot, start["intent"])
        current = native._current_process()
        require(process is not None and all(process[key] == val for key, val in current.items()),
                "ZENBOOK_SCHEDULED_PROCESS_NOT_IN_ORIGINAL_INSTANCE")
        self._reconcile(snapshot)
        verified = self.read("start")
        require(verified["status"] == "VERIFIED" and verified["evidence"]["process"] == process,
                "ZENBOOK_SCHEDULED_PROCESS_START_NOT_WITNESSED")
        loaded = {**current, "plan_sha256": self.digest, "main": self.plan["spec"]["main"],
                  "interpreter_sha256": self.observed["interpreter_sha256"],
                  "source_manifest_sha256": self.observed["source_manifest_sha256"],
                  "task_xml_sha256": observed["task"]["xml_sha256"], "request_sha256": None,
                  "boot_sha256": observed["boot_sha256"]}
        result = native.native_readback(self.raw, approval=approval["approval"],
                                        observed={**observed, "loaded": loaded}, approved_request_sha=None)
        witness = {"loaded": loaded, "process": process, "task_xml": snapshot["xml"],
                   "readback_approval": approval["approval"]}
        witness_sha = self.write("loaded", witness)
        governor = Path(self.plan["state"]) / JOURNAL / "governor"
        governor.mkdir(exist_ok=True)
        _path(governor)
        zeno = observe_zeno(state_dir=governor, main_sha=loaded["main"], evidence_driven=True,
                            summary={"engineering_dispatch": {"status": result["status"], "main_sha": loaded["main"],
                                                               "evidence_sha256": witness_sha, "academic_progress": False,
                                                               "student_publication_authorized": False}})
        result.update(loaded_receipt_sha256=witness_sha, governor=zeno)
        self.write("run_result", result)
        return result


class LocalOwner:
    def __init__(self, home, manifest, source_reader):
        require(os.name == "nt" and socket.gethostname().casefold() == "zenbook", "ZENBOOK_NATIVE_MACHINE_MISMATCH")
        require(not windows.token_elevated(), "ZENBOOK_NON_ELEVATED_OWNER_REQUIRED")
        self.home, self.manifest, self.source_reader = home, manifest, source_reader
        self.profile = home.parents[3]
        self.source, self.state = home / "source", home / "state"
        self.guard = home / "owner-guard" / "Enter-ZenbookNativeSupervisor.py"
        self.plan_path = self.guard.with_name("enrollment.json")
        self.journal_root = self.state / JOURNAL
        self.interpreter = self.profile / "AppData/Local/Programs/Python/Python312/python.exe"
        self.sid = native.windows_sid()
        require(self.sid == OWNER_SID, "ZENBOOK_ENROLLED_SID_MISMATCH")
        require(self.profile == OWNER_PROFILE, "ZENBOOK_OWNER_PROFILE_PATH_MISMATCH")
        require(home == self.profile / "AppData/Local/BrilliantContentGenerator/zenbook-engineering-v1"
                and os.path.samefile(sys.executable, self.interpreter), "ZENBOOK_INSTALLED_OWNER_PATHS_REQUIRED")
        self.scheduler = Scheduler(self.source, self.sid)
        load_contract(self.source)
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "ZENBOOK_OWNER_EXECUTOR_REGISTRY_MISSING")
        kind, signature, mechanism = IDENTITY_RECOVERY
        require(lookup_mechanism(kind, signature) == mechanism, "ZENBOOK_OWNER_IDENTITY_REGISTRY_MISSING")
        self.identity = self._identity()

    def _identity(self):
        controlled = (self.home, self.source, self.source / ".git", self.state, self.guard.parent, self.guard)
        for path in (*controlled, *self.interpreter.parents, self.interpreter):
            _path(path)
        identity = self.scheduler.call("identity", paths=[str(path) for path in controlled])
        post.fields(identity, "machine sid profile session boot", "ZENBOOK_OWNER_IDENTITY_SCHEMA")
        require(type(identity["machine"]) is str and identity["machine"].casefold() == "zenbook",
                "ZENBOOK_NATIVE_MACHINE_MISMATCH")
        require(identity["sid"] == self.sid, "ZENBOOK_ENROLLED_SID_MISMATCH")
        require(type(identity["profile"]) is str and Path(identity["profile"]) == self.profile,
                "ZENBOOK_OWNER_PROFILE_PATH_MISMATCH")
        require(type(identity["session"]) is int and identity["session"] > 0, "ZENBOOK_INTERACTIVE_SESSION_REQUIRED")
        require(type(identity["boot"]) is int and identity["boot"] > post.WINDOWS_EPOCH,
                "ZENBOOK_NATIVE_BOOT_READ_UNAVAILABLE")
        return identity

    def journal(self):
        self.journal_root.mkdir(exist_ok=True)
        graph = self.journal_root / "evidence_graph_v1"
        for path in (self.journal_root, graph, graph / "executor.lock", graph / "dependencies.sqlite3",
                     graph / "dependencies.sqlite3-journal", graph / "dependencies.sqlite3-wal",
                     graph / "dependencies.sqlite3-shm"):
            try:
                _path(path)
            except FileNotFoundError:
                require(path != self.journal_root, "ZENBOOK_LOCAL_JOURNAL_REQUIRED")
        return owner_journal(self.journal_root)

    def _pinned_spec(self, deadline):
        return {"profile": str(self.profile), "sid": self.sid, "main": self.manifest["head"],
                "tree": self.manifest["tree"], "valid_until_100ns": deadline,
                "source_manifest_sha256": sha(record(self.manifest)),
                "guard_sha256": sha(self.guard.read_bytes()), "interpreter_sha256": sha(self.interpreter.read_bytes())}

    def prepare(self, pr, deadline):
        require(post.now_100ns() < deadline <= post.now_100ns() + 24 * 3600 * post.SLOTS_PER_SECOND,
                "ZENBOOK_PLAN_REVIEW_WINDOW_REQUIRED")
        spec = self._pinned_spec(deadline)
        release = release_receipt(pr, self.manifest)
        spec["release_sha256"] = sha(record(release))
        with self.journal() as journal:
            inventory = self.scheduler.inventory()
            require(inventory["absent"], "ZENBOOK_PROPOSAL_REQUIRES_NEW_TASK_ABSENCE")
            placeholder = native.proposed_plan({**spec, "scheduler_readback_sha256": "0" * 64})
            preview = self.scheduler.call("preview", action=placeholder["task"]["actions"][0])["xml"]
            _xml(preview, placeholder["task"], False)
            original = {"inventory": inventory, "preview_xml": preview, "owner": self.identity}
            spec["scheduler_readback_sha256"] = sha(record(original))
            plan = native.proposed_plan(spec)
            raw = record(plan)
            key = sha(raw) + ":preparation"
            if self.plan_path.exists():
                require(_path(self.plan_path).read_bytes() == raw, "ZENBOOK_DIFFERENT_PLAN_ALREADY_INSTALLED")
            journal.record(key, {"spec": spec, "original": original, "release": release, "manifest": self.manifest})
            if not self.plan_path.exists():
                with self.plan_path.open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
        return {"status": "ZENBOOK_EXACT_PLAN_PREPARED", "plan": plan, "plan_sha256": sha(record(plan)),
                "disabled_xml": preview, "release": release, "inventory": inventory}

    def executor(self, raw, journal):
        plan = native.exact_plan(raw)
        spec = plan["spec"]
        prepared = journal.read(sha(raw) + ":preparation")
        require(prepared is not None and spec == prepared["spec"]
                and prepared["manifest"] == self.manifest
                and sha(record(prepared["original"])) == spec["scheduler_readback_sha256"]
                and sha(record(prepared["release"])) == spec["release_sha256"], "ZENBOOK_ORIGINAL_PREPARATION_REQUIRED")
        identity = self._identity()
        require({k: identity[k] for k in ("machine", "sid", "profile")} == {
            k: prepared["original"]["owner"][k] for k in ("machine", "sid", "profile")}, "ZENBOOK_OWNER_PREPARATION_CHANGED")
        protected_main = live_main()
        require(self.source_reader(self.source) == self.manifest, "ZENBOOK_INSTALLED_SOURCE_CHANGED_AFTER_IMPORT")
        pinned = self._pinned_spec(spec["valid_until_100ns"])
        paths = {"source": str(self.source), "state": str(self.state), "guard": str(self.guard), "plan_path": str(self.plan_path)}
        observed = {**pinned, "machine": identity["machine"], "elevated": windows.token_elevated(),
                    "session": identity["session"], "protected_main": protected_main, "protected": True,
                    "head": pinned["main"], "verified_paths": paths, "clean_exact_bytes": True,
                    "direct_python312": sys.version_info[:2] == (3, 12) and os.path.samefile(sys.executable, self.interpreter),
                    "boot_sha256": sha(record({"machine": identity["machine"], "boot": identity["boot"]})),
                    "release_sha256": sha(record(prepared["release"])),
                    "scheduler_readback_sha256": sha(record(prepared["original"]))}
        return Executor(raw, observed, prepared["original"]["preview_xml"], self.scheduler, journal)


def _with_journal(owner, action, deadline):
    # The task can enter immediately after Run. Wait only for this owner's
    # bounded mutation/readback lease, never retry the Scheduler operation.
    while True:
        try:
            with owner.journal() as journal:
                return action(journal)
        except RuntimeError as exc:
            if str(exc) != "Development executor already running" or time.monotonic() >= deadline:
                raise
        time.sleep(0.2)


def _watch(owner, raw, start_record):
    """Hold a kernel handle across exit. Restarts can observe only a live original."""
    digest = sha(raw)
    key = digest + ":start"
    deadline = time.monotonic() + 20

    def receipt(journal, evidence):
        result = journal.read(digest + ":run_result")
        loaded = journal.read(digest + ":loaded")
        accepted = (evidence["exit_code"] == 0 and result is not None and loaded is not None
                    and result["status"] == "NATIVE_LOADED_SOURCE_VERIFIED" and result["loaded"] == loaded["loaded"]
                    and evidence["result_sha256"] == sha(encode(result))
                    and evidence["loaded_sha256"] == result["loaded_receipt_sha256"] == sha(encode(loaded)))
        return {"status": "ZENBOOK_FIRST_NATIVE_RUN_WITNESSED" if accepted
                else "HELD_ZENBOOK_NATIVE_RUN_WITHOUT_ACCEPTED_READBACK",
                "exit_receipt_sha256": sha(encode(evidence)), "terminal": evidence, "readback": result}

    with ExitStack() as handles:
        while True:
            def observe(journal):
                terminal = journal.read(digest + ":exit")
                if terminal is not None:
                    return receipt(journal, terminal), None
                row = journal.read(key)
                if row is None or row["status"] != "VERIFIED":
                    return None
                process = row["evidence"]["process"]
                boot = sha(record({"machine": owner.identity["machine"], "boot": owner.identity["boot"]}))
                require(row["intent"]["boot"] == boot, "ZENBOOK_START_BOOT_CHANGED")
                handle = handles.enter_context(windows.open_process(process["pid"]))
                identity = handle.identity()
                require(all(identity[k] == process[k] for k in identity), "ZENBOOK_PID_REUSED_OR_IMAGE_CHANGED")
                journal.record(digest + ":exit_observer", {"observer_pid": os.getpid(), "start_sha256": sha(record(row))})
                return row, handle

            observed = _with_journal(owner, observe, deadline)
            if observed is not None:
                row, handle = observed
                if handle is None:
                    return row
                break
            if time.monotonic() >= deadline:
                return {"status": "HELD_ZENBOOK_START_WITNESS_PENDING", "effect": start_record,
                        "wake": "read original Scheduler instance and matching kernel process"}
            time.sleep(0.25)
        terminal = handle.terminal(95_000)
        if terminal is None:
            return {"status": "HELD_ZENBOOK_TERMINAL_WITNESS_PENDING", "start": row,
                    "wake": "observe the original kernel handle through exit"}

    def finish(journal):
        loaded, result = (journal.read(digest + ":" + name) for name in ("loaded", "run_result"))
        evidence = {**terminal, "plan_sha256": digest, "start_sha256": sha(record(row)),
                    "loaded_sha256": sha(encode(loaded)) if loaded is not None else None,
                    "result_sha256": sha(encode(result)) if result is not None else None}
        original = journal.read(digest + ":exit")
        require(original is None or original == evidence, "ZENBOOK_TERMINAL_WITNESS_CONFLICT")
        journal.record(digest + ":exit", evidence)
        return receipt(journal, evidence)

    return _with_journal(owner, finish, time.monotonic() + 4)


def main(home, manifest, source_reader, argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", nargs="?", choices=("identity", "prepare", "status", "approve-readback", *OPERATIONS))
    parser.add_argument("--pr", type=int)
    parser.add_argument("--valid-until-100ns", type=int)
    parser.add_argument("--scheduled-readback", type=Path)
    parser.add_argument("--run-ticket")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args(argv)
    code = 0
    try:
        owner = LocalOwner(home, manifest, source_reader)
        if args.operation == "identity":
            require(all(value is None for value in (args.pr, args.valid_until_100ns, args.scheduled_readback,
                                                    args.run_ticket)) and not args.watch,
                    "ZENBOOK_IDENTITY_OPERANDS_INVALID")
            require(live_main() == manifest["head"], "ZENBOOK_STALE_OR_UNPROTECTED_MAIN")
            result = {"status": "ZENBOOK_OWNER_IDENTITY_VERIFIED", "identity": owner.identity,
                      "main": manifest["head"], "tree": manifest["tree"],
                      "source_manifest_sha256": sha(record(manifest))}
        elif args.operation == "prepare":
            require(args.pr is not None and args.valid_until_100ns is not None and args.scheduled_readback is None
                    and args.run_ticket is None and not args.watch, "ZENBOOK_PREPARE_OPERANDS_REQUIRED")
            result = owner.prepare(args.pr, args.valid_until_100ns)
        else:
            scheduled = args.scheduled_readback is not None
            require(args.pr is None and args.valid_until_100ns is None and (args.operation is not None) != scheduled
                    and (post.pinned(args.run_ticket) if scheduled else args.run_ticket is None)
                    and (not args.watch or args.operation == "status")
                    and (not scheduled or args.scheduled_readback == owner.plan_path), "ZENBOOK_OWNER_OPERANDS_INVALID")
            raw = _path(owner.plan_path).read_bytes()
            digest = sha(raw)
            if scheduled:
                result = _with_journal(owner, lambda j: owner.executor(raw, j).scheduled(args.run_ticket),
                                       time.monotonic() + 22)
                # Give the independently started observer time to retain the
                # kernel handle. The scheduled process never waits indefinitely.
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    if _with_journal(owner, lambda j: j.read(digest + ":exit_observer"), deadline) is not None:
                        break
                    time.sleep(0.25)
            else:
                operation = "readback" if args.operation == "approve-readback" else args.operation
                approval = approved_console(operation, digest)
                with owner.journal() as journal:
                    executor = owner.executor(raw, journal)
                    result = (executor.approve_readback(approval) if operation == "readback"
                              else executor.execute(operation, approval))
                if operation == "start" or args.watch:
                    result = _watch(owner, raw, result if operation == "start" else result["effects"]["start"])
        if result["status"].startswith("HELD") or result["status"] == "PENDING":
            code = 2
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, EOFError, subprocess.SubprocessError) as exc:
        result = {"status": "HELD_ZENBOOK_OWNER_EXECUTOR", "reason": str(exc) if isinstance(exc, ContinuityHold)
                  else type(exc).__name__, "wake": "read original owner, protected release, Scheduler and journal evidence"}
        code = 2
    sys.stdout.buffer.write(record(result))
    return code
