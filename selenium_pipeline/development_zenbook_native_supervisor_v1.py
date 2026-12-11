"""Plan Zenbook enrollment and consume one independently witnessed custody operation."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path, PureWindowsPath
import socket
import subprocess
import sys
import time

from . import development_zenbook_postworker_v1 as post
from .development_academic_handoff_v6 import _under, windows_sid
from .development_continuity_executor_v71 import _exclusive
from .development_five_gates_v1 import SHA, ContinuityHold, require
from .development_universal_integration_contract_v1 import load_contract
from .development_yoga6_next_task_v1 import encode, sha
from .recovery_registry import lookup_mechanism


KIND = "zenbook_native_supervisor_enrollment"
SIGNATURE = "ZENBOOK_NATIVE_ENGINEERING_SUPERVISOR_ABSENT_AFTER_PROTECTED_POSTWORKER_MERGE"
MECHANISM = "EXACT_ZENBOOK_ENROLLMENT_PLAN_AND_BOUNDED_POSTWORKER_READBACK"
TASK_NAME = "MicroGen_Zenbook_EngineeringSupervisor_v1"
EXECUTION_SECONDS = 120
NATIVE_WAKE = "owner-approved Zenbook scheduler/loaded-process verifier and trusted evidence exporters"
ROOT = Path(__file__).resolve().parents[1]
PROBE = """import ctypes, json, os, sys
image = ctypes.create_unicode_buffer(32768)
if not ctypes.windll.kernel32.GetModuleFileNameW(None, image, len(image)):
    raise OSError('Kernel interpreter image unavailable')
print(json.dumps(dict(pid=os.getpid(), parent_pid=os.getppid(), image=image.value,
                      version=list(sys.version_info[:3])), sort_keys=True))
"""


def strict_record(raw):
    """Preserve bytes in the caller. Accept a single unambiguous UTF-8 JSON record."""
    require(type(raw) is bytes and 0 < len(raw) <= post.RECORD_LIMIT, "ZENBOOK_RECORD_SIZE")

    def invalid_constant(_value):
        raise ContinuityHold("ZENBOOK_RECORD_NONFINITE")

    value = json.loads(raw.decode("utf-8"), object_pairs_hook=post.unique_fields,
                       parse_constant=invalid_constant)
    require(type(value) is dict, "ZENBOOK_RECORD_OBJECT_REQUIRED")
    return value


def proposed_plan(spec):
    """Compile a proposal. No locally produced digest constitutes approval."""
    post.fields(spec, "sid profile main tree scheduler_readback_sha256 release_sha256 "
                "source_manifest_sha256 interpreter_sha256 guard_sha256 valid_until_100ns",
                "ZENBOOK_PLAN_INPUT_SCHEMA")
    profile = PureWindowsPath(spec["profile"])
    require(str(profile) == spec["profile"] and profile.drive.upper() == "C:"
            and len(profile.parts) == 3 and profile.parts[1].casefold() == "users"
            and all(c.isascii() and (c.isalnum() or c in " _-") for c in profile.name)
            and profile.name.rstrip() == profile.name and profile.name.casefold() not in ("public", "default")
            and post.pinned(spec["sid"], post.SID), "ZENBOOK_PLAN_PROFILE_OR_SID")
    require(all(post.pinned(spec[key], SHA) for key in ("main", "tree"))
            and all(post.pinned(value) for key, value in spec.items() if key.endswith("_sha256"))
            and type(spec["valid_until_100ns"]) is int and spec["valid_until_100ns"] > post.WINDOWS_EPOCH,
            "ZENBOOK_PLAN_PINS_REQUIRED")
    local = profile / "AppData" / "Local"
    home = local / "BrilliantContentGenerator" / "zenbook-engineering-v1"
    source = home / "source"
    state = home / "state"
    guard = home / "owner-guard" / "Enter-ZenbookNativeSupervisor.py"
    interpreter = local / "Programs" / "Python" / "Python312" / "python.exe"
    return {"schema_version": 1, "kind": "ZENBOOK_ENROLLMENT_PROPOSAL", "spec": spec,
            "source": str(source), "state": str(state), "guard": str(guard),
            "plan_path": str(home / "owner-guard" / "enrollment.json"),
            "task": {"name": TASK_NAME, "path": "\\", "principal_sid": spec["sid"],
                     "logon_type": "Interactive", "run_level": "Limited", "initially_enabled": False,
                     "triggers": [], "multiple_instances": "IgnoreNew", "restart_count": 0,
                     "execution_seconds": EXECUTION_SECONDS,
                     "actions": [{"execute": str(interpreter), "working_directory": str(source),
                                  "arguments": subprocess.list2cmdline([
                                      "-I", "-B", "-S", str(guard), "--scheduled-readback",
                                      str(home / "owner-guard" / "enrollment.json"),
                                      "--run-ticket", "$(Arg0)"])}]}}


def exact_plan(raw_plan):
    plan = strict_record(raw_plan)
    require(type(plan.get("spec")) is dict and raw_plan == encode(proposed_plan(plan["spec"])) + b"\n",
            "ZENBOOK_EXACT_PLAN_REQUIRED")
    return plan


def check_enrollment(raw_plan, *, approval, observed, operation):
    """Check exact operands and in-process owner approval before an operation."""
    plan = exact_plan(raw_plan)
    post.fields(approval, "plan_sha256 operation", "ZENBOOK_INDEPENDENT_APPROVAL_REQUIRED")
    require(approval == {"plan_sha256": sha(raw_plan), "operation": operation},
            "ZENBOOK_EXACT_PLAN_OPERATION_UNAPPROVED")
    return plan, verify_enrollment_observation(plan, sha(raw_plan), observed, operation)


def verify_enrollment_observation(plan, plan_sha, observed, operation):
    """Validate readback independently of the operation's approval."""
    require(operation in ("register_disabled", "status", "enable", "start", "stop", "readback"),
            "ZENBOOK_UNKNOWN_OPERATION")
    spec = plan["spec"]
    require(observed["machine"].casefold() == "zenbook" and observed["sid"] == spec["sid"]
            and observed["elevated"] is False, "ZENBOOK_ORDINARY_OWNER_REQUIRED")
    require(post.now_100ns() < spec["valid_until_100ns"], "ZENBOOK_PLAN_EXPIRED")
    require(observed["protected_main"] == spec["main"] and observed["head"] == spec["main"]
            and observed["tree"] == spec["tree"] and observed["protected"] is True,
            "ZENBOOK_STALE_OR_UNPROTECTED_MAIN")
    require(observed["verified_paths"] == {name: plan[name] for name in ("source", "state", "guard", "plan_path")}
            and all(observed[key] == spec[key] for key in ("release_sha256", "source_manifest_sha256",
                    "interpreter_sha256", "guard_sha256", "scheduler_readback_sha256"))
            and observed["clean_exact_bytes"] is True and observed["direct_python312"] is True,
            "ZENBOOK_SOURCE_INTERPRETER_OR_PATH_DRIFT")
    task = observed["task"]
    if task is None:
        require(operation in ("register_disabled", "status"), "ZENBOOK_REGISTRATION_REQUIRED")
        return "ABSENT"
    require(encode(task["definition"]) == encode(plan["task"]) and post.pinned(task["xml_sha256"]),
            "ZENBOOK_TASK_PRINCIPAL_ACTION_OR_POLICY_DRIFT")
    state = task["state"]
    require(state in ("Disabled", "Ready", "Running"), "ZENBOOK_TASK_STATE_UNCERTAIN")
    require(type(task["enabled"]) is bool and task["enabled"] == (state != "Disabled"),
            "ZENBOOK_TASK_ENABLED_STATE_MISMATCH")
    if operation == "register_disabled":
        require(state == "Disabled", "ZENBOOK_EXISTING_TASK_NOT_DISABLED")
        return "VERIFY_EXISTING_DISABLED_READBACK"
    if operation != "status":
        # The guard records this original evidence at disabled registration.
        # It must independently compare the current full definition to that
        # readback, allowing only the expected Enabled transition.
        original = task["verified_disabled_registration"]
        require(type(original) is dict and original.get("plan_sha256") == plan_sha
                and post.pinned(original.get("xml_sha256"))
                and (operation != "enable" or original["xml_sha256"] == task["xml_sha256"]),
                "ZENBOOK_DISABLED_READBACK_REQUIRED")
        require(state == {"enable": "Disabled", "start": "Ready", "stop": "Running",
                          "readback": "Running"}[operation], "ZENBOOK_EFFECT_STATE_CHANGED_READ_ONLY")
    return state


def interpreter_preflight(interpreter):
    """Witness the direct Python 3.12 child with a kernel image path."""
    require(os.name == "nt", "ZENBOOK_WINDOWS_REQUIRED")
    interpreter = Path(interpreter).resolve(strict=True)
    image_sha = sha(interpreter.read_bytes())
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP") if key in os.environ}
    with subprocess.Popen([str(interpreter), "-I", "-B", "-c", PROBE], env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            stdout, stderr = child.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.communicate(timeout=5)
            raise ContinuityHold("ZENBOOK_QA_INTERPRETER_PREFLIGHT_TIMEOUT") from None
        require(child.returncode == 0 and not stderr, "ZENBOOK_QA_INTERPRETER_PREFLIGHT_FAILED")
        probe = strict_record(stdout)
        require((probe["pid"], probe["parent_pid"]) == (child.pid, os.getpid())
                and probe["version"][:2] == [3, 12] and os.path.samefile(probe["image"], interpreter),
                "ZENBOOK_QA_INTERPRETER_REDIRECTED_OR_WRONG_VERSION")
    require(sha(interpreter.read_bytes()) == image_sha, "ZENBOOK_QA_INTERPRETER_DRIFT")
    return {"image": str(interpreter), "image_sha256": image_sha,
            "probe": probe, "stdout_sha256": sha(stdout), "command_sha256": sha(encode(["-I", "-B", "-c", PROBE]))}


def _record(store, digest):
    return strict_record(store.read(digest, post.RECORD_LIMIT))


def _current_process():
    require(os.name == "nt", "ZENBOOK_WINDOWS_REQUIRED")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.ProcessIdToSessionId.restype = wintypes.BOOL
    times = [wintypes.FILETIME() for _ in range(4)]
    session = wintypes.DWORD()
    require(kernel.GetProcessTimes(kernel.GetCurrentProcess(), *(ctypes.byref(value) for value in times))
            and kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)), "ZENBOOK_KERNEL_PROCESS_UNAVAILABLE")
    return {"pid": os.getpid(), "parent_pid": os.getppid(), "session_id": session.value,
            "creation_100ns": (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime}


def _bound_attempt(store, bundle_sha, owner, base):
    bundle = _record(store, bundle_sha)
    post.fields(bundle, "owner attempt_sha start_sha result_sha witness_sha", "ZENBOOK_NATIVE_BUNDLE_SCHEMA")
    original_owner = bundle["owner"]
    require(type(original_owner) is dict, "ZENBOOK_OBSERVED_OWNER_CHANGED")
    require(original_owner == owner or (owner["scope"] == post.NATIVE
            and {**original_owner, "boot_sha256": owner["boot_sha256"]} == owner
            and bundle["result_sha"] is not None and bundle["witness_sha"] is not None),
            "ZENBOOK_OBSERVED_OWNER_CHANGED")
    require((bundle["result_sha"] is None) == (bundle["witness_sha"] is None),
            "ZENBOOK_INDEPENDENT_EXIT_WITNESS_REQUIRED")
    attempt, _ = post.verify_attempt(store, original_owner, bundle["attempt_sha"], bundle["start_sha"],
                                     _scope=owner["scope"])
    require(attempt["base"] == base, "ZENBOOK_ATTEMPT_BASE_DIFFERS_FROM_CURRENT_MAIN")
    return bundle, attempt


def _qa(root, store, state, qa_sha, scope):
    if state.get("qa_sha256") == qa_sha:
        return state, 0
    qa = post.verify_qa(store, state, qa_sha)
    details = _record(store, qa["evidence_sha256"])
    post.fields(details, "candidate effect_id interpreter_probe_sha256 command_sha256 "
                "stdout_sha256 stderr_sha256 exit_code", "ZENBOOK_INDEPENDENT_QA_PROVENANCE_REQUIRED")
    require(details["candidate"] == state["candidate"] and details["effect_id"] == state["pending"]["id"]
            and type(details["exit_code"]) is int and details["exit_code"] == qa["exit_code"],
            "ZENBOOK_INDEPENDENT_QA_PROVENANCE_MISMATCH")
    probe = _record(store, details["interpreter_probe_sha256"])
    require(post.pinned(probe.get("image_sha256")) and probe.get("probe", {}).get("version", [])[:2] == [3, 12],
            "ZENBOOK_INDEPENDENT_QA_INTERPRETER_REQUIRED")
    for key in ("command_sha256", "stdout_sha256", "stderr_sha256"):
        store.read(details[key])
    return post._read_qa(root, state, qa_sha, _scope=scope)


def _fixture_successor(root, store, state, digest, owner, base):
    review = _record(store, digest)
    post.fields(review, "predecessor_start_sha256 predecessor_qa_sha256 bundle_sha256 "
                "task objective_sha256 review_sha256", "ZENBOOK_SUCCESSOR_REVIEW_REQUIRED")
    require(state["status"] == "QA_VERIFIED" and review["predecessor_qa_sha256"] == state["qa_sha256"]
            and review["predecessor_start_sha256"] == state["start_sha256"], "ZENBOOK_SUCCESSOR_PREDECESSOR_CHANGED")
    bundle, attempt = _bound_attempt(store, review["bundle_sha256"], owner, base)
    require(review["task"] == attempt["task"] and review["objective_sha256"] == attempt["objective_sha256"]
            and attempt["task"].casefold() != state["task"].casefold() and attempt["lane"] != state["lane"]
            and attempt["objective_sha256"] != state["objective_sha256"]
            and attempt["claim_sha256"] != state["claim_sha256"] and store.read(review["review_sha256"])
            and bundle["result_sha"] is None, "ZENBOOK_DISTINCT_REVIEWED_SUCCESSOR_START_REQUIRED")
    key = "fixture-successor:" + state["lane"]
    effect = post.operation({"predecessor": state["start_sha256"], "review": digest},
                            "READ_ORIGINAL_SUCCESSOR_START", "original successor process-start receipt")
    intent = {"effect": effect, "start_sha256": bundle["start_sha"], "claim_sha256": attempt["claim_sha256"]}
    with post.scoped_journal(root, post.OFFLINE) as journal:
        prior = journal.read(key)
        require(prior is None or prior["intent"] == intent, "ZENBOOK_SUCCESSOR_INTENT_CONFLICT")
        if prior is None:
            journal.record(key, {"intent": intent, "status": "PENDING"})
    successor, _ = post.reconcile(root, **bundle)
    ack = {"intent": intent, "status": "FIXTURE_SUCCESSOR_START_VERIFIED", "task": successor["task"]}
    with post.scoped_journal(root, post.OFFLINE) as journal:
        is_new = journal.read(key) != ack
        journal.record(key, ack)
    return ack, int(is_new)


def _consume(root, digest, *, owner, base, deadline):
    root = Path(root).absolute()
    require(os.name == "nt" and root.is_dir(), "ZENBOOK_LOCAL_WINDOWS_STATE_REQUIRED")
    _under(root, root)
    with _exclusive(_under(root, root / ("supervisor-" + owner["scope"].lower()))):
        return _consume_locked(root, digest, owner, base, deadline)


def _consume_locked(root, digest, owner, base, deadline):
    store = post.Artifacts(root)
    request = _record(store, digest)
    post.fields(request, "bundle_sha256 qa_sha256 successor_sha256", "ZENBOOK_READBACK_REQUEST_SCHEMA")
    scope = owner["scope"]
    native = scope == post.NATIVE
    require(not native or request["successor_sha256"] is None, "ZENBOOK_PROTECTED_SUCCESSOR_ADAPTER_HELD")
    bundle, _ = _bound_attempt(store, request["bundle_sha256"], owner, base)
    require(time.monotonic() < deadline, "ZENBOOK_READBACK_DEADLINE_EXPIRED")
    state, accepted = post.reconcile(root, **bundle, _scope=scope)
    summary = {"scope": scope, "request_sha256": digest, "status": state["status"], "evidence": state,
               "terminal_acceptances": accepted, "qa_acceptances": 0, "successor_start_acceptances": 0}
    if request["qa_sha256"] is not None:
        require(time.monotonic() < deadline, "ZENBOOK_READBACK_DEADLINE_EXPIRED")
        require(state["pending"]["kind"] == "VERIFY_INDEPENDENT_QA" or state.get("qa_sha256") == request["qa_sha256"],
                "ZENBOOK_TERMINAL_CUSTODY_REQUIRED_BEFORE_QA")
        state, count = _qa(root, store, state, request["qa_sha256"], scope)
        summary.update(status=state["status"], evidence=state, qa_acceptances=count)
    if request["successor_sha256"] is not None:
        require(time.monotonic() < deadline, "ZENBOOK_READBACK_DEADLINE_EXPIRED")
        ack, count = _fixture_successor(root, store, state, request["successor_sha256"], owner, base)
        summary.update(status=ack["status"], successor=ack, successor_start_acceptances=count)
    if native and state["status"] == "QA_VERIFIED":
        summary["continuation"] = {"status": "HELD_ZENBOOK_PROTECTED_CONTINUATION_ADAPTER",
                                   "wake": "independent protected integration, owner refresh and reviewed dispatcher readback"}
    return summary


def native_readback(raw_plan, *, approval, observed, approved_request_sha):
    """Owner-guard port. Inputs are independently verified in process by that guard."""
    started = time.monotonic()
    load_contract(ROOT)
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "ZENBOOK_NATIVE_SUPERVISOR_REGISTRY_MISSING")
    plan, _ = check_enrollment(raw_plan, approval=approval, observed=observed, operation="readback")
    require(os.name == "nt" and socket.gethostname().casefold() == "zenbook"
            and windows_sid() == plan["spec"]["sid"] and not ctypes.windll.shell32.IsUserAnAdmin(),
            "ZENBOOK_CURRENT_PROCESS_OWNER_MISMATCH")
    profile = Path(plan["spec"]["profile"])
    for key in ("source", "state", "guard", "plan_path"):
        _under(profile, Path(plan[key]))
    loaded = observed["loaded"]
    require(loaded == {**_current_process(), "plan_sha256": sha(raw_plan), "main": plan["spec"]["main"],
                       "source_manifest_sha256": plan["spec"]["source_manifest_sha256"],
                       "interpreter_sha256": plan["spec"]["interpreter_sha256"],
                       "task_xml_sha256": observed["task"]["xml_sha256"], "request_sha256": approved_request_sha,
                       "boot_sha256": observed["boot_sha256"]}
            and post.pinned(observed["boot_sha256"])
            and (approved_request_sha is None or post.pinned(approved_request_sha)),
            "ZENBOOK_EXACT_SCHEDULER_PROCESS_AND_REQUEST_REQUIRED")
    require(ROOT == Path(plan["source"]).resolve(strict=True)
            and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and os.path.samefile(sys.argv[0], plan["guard"])
            and sha(Path(plan["guard"]).read_bytes()) == plan["spec"]["guard_sha256"]
            and os.path.samefile(sys.executable, plan["task"]["actions"][0]["execute"])
            and sha(Path(sys.executable).read_bytes()) == plan["spec"]["interpreter_sha256"],
            "ZENBOOK_LOADED_REPO_OR_INTERPRETER_CHANGED")
    if approved_request_sha is None:
        return {"status": "NATIVE_LOADED_SOURCE_VERIFIED", "loaded": loaded,
                "continuation": {"status": "HELD_ZENBOOK_ORIGINAL_CODEX_EVIDENCE",
                                 "wake": "verified original Zenbook Codex claim, launch, budget, terminal and QA producer"}}
    owner = {"scope": post.NATIVE, "pc": "ZENBOOK", "machine": "ZENBOOK", "sid": plan["spec"]["sid"],
             "boot_sha256": observed["boot_sha256"]}
    seconds_left = (plan["spec"]["valid_until_100ns"] - post.now_100ns()) / post.SLOTS_PER_SECOND
    return _consume(plan["state"], approved_request_sha, owner=owner, base=plan["spec"]["main"],
                    deadline=min(started + EXECUTION_SECONDS, time.monotonic() + seconds_left))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("propose").add_argument("spec", type=Path)
    commands.add_parser("qa-preflight").add_argument("interpreter", type=Path)
    fixture = commands.add_parser("offline-fixture")
    fixture.add_argument("--state-root", required=True, type=Path)
    fixture.add_argument("--request-sha", required=True)
    fixture.add_argument("--fixture-base", required=True)
    args = parser.parse_args(argv)
    status = 0
    try:
        load_contract(ROOT)
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "ZENBOOK_NATIVE_SUPERVISOR_REGISTRY_MISSING")
        if args.mode == "propose":
            with args.spec.open("rb") as stream:
                result = proposed_plan(strict_record(stream.read(post.RECORD_LIMIT + 1)))
        elif args.mode == "qa-preflight":
            result = interpreter_preflight(args.interpreter)
        else:
            require(post.pinned(args.fixture_base, SHA), "ZENBOOK_FIXTURE_BASE_INVALID")
            store = post.Artifacts(args.state_root)
            request = _record(store, args.request_sha)
            bundle = _record(store, request.get("bundle_sha256"))
            owner = bundle.get("owner")
            require(type(owner) is dict and owner.get("scope") == post.OFFLINE, "ZENBOOK_OFFLINE_FIXTURE_ONLY")
            result = _consume(args.state_root, args.request_sha, owner=owner, base=args.fixture_base,
                              deadline=time.monotonic() + EXECUTION_SECONDS)
            result["live_enrollment"] = {"status": "HELD_ZENBOOK_NATIVE_ENROLLMENT_UNATTESTED", "wake": NATIVE_WAKE}
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
        result = {"status": "HELD_ZENBOOK_SUPERVISOR_READBACK", "scope": args.mode,
                  "reason": str(exc) if isinstance(exc, ContinuityHold) else type(exc).__name__,
                  "wake": "original owner, exact source and independent evidence readback"}
        status = 2
    sys.stdout.buffer.write(encode(result) + b"\n")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
