"""YOGA6 owner-leased, outcome-driven development on an isolated checkout."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import development_academic_handoff_v6 as v6
from . import development_continuity_executor_v71 as offline
from . import development_outcome_engine_v6 as engine
from . import development_yoga6_longhorizon_history_v7 as history
from . import development_yoga6_longhorizon_model_v7 as model
from . import development_yoga6_longhorizon_source_v7 as source
from . import development_yoga6_longhorizon_work_v7 as work
from . import development_yoga6_dev_worker_v1 as worker

BRANCH = "work/yoga6-outcome-longhorizon-v7"
SUCCESSOR_BRANCH = re.compile(r"work/yoga6-outcome-longhorizon-v(?:[89]|[1-9][0-9]{1,2})\Z")
CHECKPOINT = "longhorizon_v7.json"
ACTIVATION = "longhorizon_v7_owner.json"
CHECKPOINT_SEAL = "longhorizon_v7_commit.json"
CHECKPOINT_WITNESS = "longhorizon_v7_commit_witness.json"
PENDING_CHECKPOINT = "longhorizon_v7_pending.json"
PROVIDER_STOP = "longhorizon_v7_provider_stop.json"
REQUIREMENTS = Path("development_specs/yoga6_longhorizon_requirements_v7.json")
LAUNCHER = Path("scripts/Invoke-Yoga6LongHorizonDEVV7.ps1")
RUNTIME = (
    "__init__.py",
    "development_yoga6_longhorizon_v7.py", "development_yoga6_longhorizon_work_v7.py",
    "development_yoga6_longhorizon_model_v7.py",
    "development_yoga6_longhorizon_source_v7.py", "development_outcome_router_v5.py",
    "ai_academic_review_consensus.py", "ai_academic_web_review.py",
    "figure_source_identity.py", "pdf_text_source_span_witness.py",
    "development_yoga6_longhorizon_history_v7.py", "development_academic_handoff_v6.py",
    "development_outcome_engine_v6.py", "development_continuity_executor_v71.py",
    "development_continuity_recovery_registry_v71.json", "recovery_registry.py",
    "recovery_registry_v1.json", "development_yoga6_dev_worker_v1.py",
    "development_yoga6_dev_discovery_v2.py", "development_windows_job_v1.py",
    "development_persistent_selenium_author_v1.py",
)
ERRORS = (ValueError, OSError, TypeError, KeyError, RuntimeError, SyntaxError, subprocess.SubprocessError)
MODEL = {"model": worker.MODEL, "reasoning_effort": worker.EFFORT, "sandbox": "workspace-write",
         "launch_quota": 0, "launches": 0, "substitution": False, "automatic_retry": False}
JOURNAL_REQUIRED = "ORIGINAL_OFFLINE_JOURNAL_REQUIRED"
CHECKPOINT_REQUIRED = "ORIGINAL_V7_CHECKPOINT_REQUIRED"
OWNER_BUSY = "OTHER_NATIVE_OWNER_RUNNING"
OWNER_MUTEX = r"Global\MicroGen_AI_Web_Yoga6_LongHorizon_DEV_V7"


@contextmanager
def _controller_lease():
    """Hold the machine-wide mutex in the process that can dispatch work."""
    import ctypes
    from ctypes import wintypes

    v6.require(work.lookup_mechanism(work.KIND, "V7_CONTROLLER_OUTLIVES_LAUNCHER")
               == "HOLD_MACHINE_OWNER_LEASE_IN_DISPATCH_PROCESS",
               "Missing registered V7 process owner recovery")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.ReleaseMutex.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, OWNER_MUTEX)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        wait = kernel.WaitForSingleObject(handle, 0)
        if wait == 258:  # WAIT_TIMEOUT
            raise v6.Hold(OWNER_BUSY, "A Windows V7 controller already holds the dispatch lease",
                          "Reconcile under the next available controller lease")
        if wait not in (0, 0x80):  # WAIT_OBJECT_0 and WAIT_ABANDONED
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


def runtime_pins(repo):
    return {name: worker.digest(worker.local_file(repo / "selenium_pipeline" / name))
            for name in RUNTIME}


def build_manifest(repo, state, quota=8, historical=None, disposition="OFFLINE_ONLY", model_history=None,
                   source_event=None):
    """Build exact local pins for independent owner review and detached signing."""
    python = Path(sys.executable).resolve()
    git = Path(shutil.which("git")).resolve()
    body = {"version": 7, "repo": str(repo), "head": v6._git(repo, "rev-parse", "HEAD"),
            "owner_sid": v6.windows_sid(), "state": str(state), "offline_quota": quota,
            "historical": historical, "model_disposition": disposition,
            "runtime": runtime_pins(repo), "requirements_sha256": offline._sha(repo / REQUIREMENTS),
            "launcher_sha256": offline._sha(repo / LAUNCHER), "python": str(python),
            "python_sha256": offline._sha(python), "git": str(git), "git_sha256": offline._sha(git)}
    branch = v6._git(repo, "branch", "--show-current")
    if branch != BRANCH:
        body["branch"] = branch
    if model_history is not None:
        body["model_history"] = model.reconcile(model_history, None)
    if source_event is not None:
        body["source_event"] = source_event
    return body


def _manifest(file, sha):
    body, observed = v6.read_json(file)
    v6.require(work.SHA.fullmatch(sha) and observed == sha and set(body) - {"model_history", "source_event", "branch"} == {
        "version", "repo", "head", "owner_sid", "state", "runtime", "requirements_sha256",
        "offline_quota", "historical", "model_disposition", "python", "python_sha256",
        "git", "git_sha256", "launcher_sha256",
    } and body["version"] == 7 and type(body["offline_quota"]) is int
        and 0 <= body["offline_quota"] <= 8
        and body["model_disposition"] in {"OFFLINE_ONLY", "PROVIDER_SAFETY_REFUSED"},
        "Changed or unsupported V7 owner manifest")
    if "branch" in body:
        v6.require(isinstance(body["branch"], str) and SUCCESSOR_BRANCH.fullmatch(body["branch"]),
                   "Unsupported Yoga6 continuation branch")
    return body


def _source(body, checkout):
    checkout.observe()
    v6.require(runtime_pins(checkout.repo) == body["runtime"],
               "Pinned V7 runtime source changed")


def _requirements(repo, sha):
    path = v6._under(repo, repo / REQUIREMENTS)
    body, actual = v6.read_json(path)
    v6.require(actual == sha and set(body) == {"version", "requirements"}
               and body["version"] == 7 and type(body["requirements"]) is list
               and len(body["requirements"]) <= 16, "Unpinned or unbounded source requirements")
    result = {}
    for rule in body["requirements"]:
        work.validate_rule(rule)
        key = work.fingerprint(rule)
        v6.require(key not in result, "Duplicate original requirement")
        result[key] = rule
    return result


def _specs(repo, body, checkout, state_dir, previous_history):
    sources = _requirements(repo, body["requirements_sha256"])
    specs, holds = {}, {}
    for key, rule in sources.items():
        params = {"head": checkout.head, "requirement": rule, "fingerprint": key,
                  "worker_sha256": body["runtime"]["development_yoga6_longhorizon_work_v7.py"]}
        task = {"id": "source_" + key[:24], "action": work.ACTION, "params": params,
                "workstream": "engineering", "depends_on": [], "max_attempts": 1, "authorized": True}
        specs[key] = ("engineering/" + rule["target"], [task], None)
    approved_history = previous_history
    try:
        historical = body["historical"]
        history.attest_approval(historical, previous_history)
        originals, found_holds, overall = history.prepare(historical, checkout, state_dir)
        approved_history = historical
        holds.update(found_holds)
        if overall:
            holds["historical"] = overall
        for ident, frontier, path, pins, admission in originals:
            key = admission["fingerprint"]
            specs[key] = ("historical/" + ident, admission["plan"]["tasks"],
                          (frontier, path, pins, admission))
    except v6.Hold as exc:
        holds["historical"] = {**history.hold(exc.code, str(exc)), **exc.as_record()}
    except ERRORS as exc:
        holds["historical"] = history.hold("HISTORICAL_INTAKE_HELD", str(exc))
    return specs, holds, approved_history


def _proofs(report, plan, directory, inputs):
    if plan["tasks"][0]["action"] != work.ACTION:
        return engine._receipts(report, plan, directory)
    task, = plan["tasks"]
    ident = task["id"]
    if report["tasks"][ident]["status"] != "passed":
        return []
    starts = [e["detail"] for e in report["events"]
              if e["event"] == "worker_started" and e["task"] == ident]
    start, = starts
    token, pid = start["token"], start["pid"]
    v6.require(re.fullmatch(r"[a-f0-9]{32}", token) and type(pid) is int and pid > 0,
               "Reviewed repair has no unique original worker")
    path = v6._under(directory, directory / "results" / (token + ".json"))
    receipt = offline._result(path, task, token)
    v6.require(receipt and receipt["status"] == "passed" and receipt["worker_pid"] == pid,
               "Original review worker receipt is missing or changed")
    evidence, request = receipt["evidence"], task["params"]
    rule = request["requirement"]
    v6.require(all(evidence[k] == value for k, value in {
        "fingerprint": request["fingerprint"], "head": request["head"], "original_base": rule["base"],
        "test_sha256": rule["test_sha256"], "red_source_sha256": rule["red_sha256"],
        "green_source_sha256": rule["green_sha256"], "provider_calls": 0,
    }.items()), "Independent repair receipt source changed")
    proof = v6._under(directory, directory / token[:16])
    for stem, key in (("r", "red"), ("g", "green")):
        summary = evidence[key]
        work.discovery.verify_logs(proof, stem, summary)
        cases = work.discovery.read_cases(proof / (stem + ".xml"), rule["test"])
        expected = ("assertion", 1, 1) if stem == "r" else ("passed", 2, 0)
        v6.require(cases == (expected[1], {rule["failure"]: expected[0], rule["control"]: "passed"})
                   and (summary["passed"], summary["exit_code"]) == expected[1:],
                   "Independent source receipt no longer proves red, control or green")
    original, candidate = inputs
    target = rule["target"]
    diff = work.candidate_diff(target, original, candidate[target])
    if (not work.red_assertion(proof / "r.xml", rule)
            or worker.local_file(proof / "candidate.diff") != diff
            or worker.digest(diff) != evidence["diff_sha256"]
            or any(worker.local_file(proof / "source" / path) != data for path, data in candidate.items())):
        v6.require(work.lookup_mechanism(work.KIND, "V7_ORPHAN_SOURCE_PROOF_CHANGED")
                   == "RECHECK_ORIGINAL_ASSERTION_AND_PINNED_CANDIDATE",
                   "Missing registered V7 worker proof recovery")
        raise ValueError("Original assertion or pinned candidate proof changed")
    return [{"task": ident, **start, "receipt": str(path), "receipt_sha256": offline._sha(path),
             "evidence": evidence}]


def _attest_task(spec, checkout):
    _, tasks, original = spec
    if original:
        frontier, path, pins, admitted = original
        v6.require(history.admit(frontier, path, pins, checkout) == admitted,
                   "Historical inputs changed since admission")
        return None
    return work.pinned_inputs(checkout.repo, tasks[0]["params"])


def _next(report, plan):
    for task in plan["tasks"]:
        record = report["tasks"][task["id"]]
        if record["status"] != "passed":
            return task["id"], record
    return None, {}


def _journal_hold():
    v6.require(work.lookup_mechanism(work.KIND, JOURNAL_REQUIRED)
               == "HOLD_RESERVED_WORK_FOR_ORIGINAL_JOURNAL_AND_CONTINUE",
               "Missing registered V7 journal recovery")
    raise v6.Hold(JOURNAL_REQUIRED, "A reserved task lost its original worker journal or claim",
                  "Restore the original worker journal and reconcile the existing token")


def _task_runner(directory, tasks, checkout, reserved):
    plan = {"schema_version": 1, "project": "MicroGen_AI_Web", "tasks": tasks}
    plan_file = v6._under(directory, directory / "p.json")
    run_dir = v6._under(directory, directory / "x")
    if reserved and (not plan_file.is_file() or not (run_dir / "state.json").is_file()):
        _journal_hold()
    if not plan_file.exists():
        v6.require(not run_dir.exists(), "Original V7 work plan is missing")
        offline._atomic_json(plan_file, plan)
    pin = offline._sha(plan_file)
    v6.require(offline._plan(plan_file, pin) == plan, "Previously admitted worker plan changed")

    def run(limit, *, reserve_launch=None):
        if reserve_launch is not None:
            v6.require(work.lookup_mechanism(work.KIND, "V7_PARENT_WORKER_RESERVATION_ORDER")
                       == "SEAL_PARENT_TOKEN_BEFORE_ARMING_OFFLINE_CHILD",
                       "Missing registered V7 parent launch reservation recovery")
        return offline.execute(plan_path=plan_file, state_dir=run_dir, repo_root=checkout.repo,
                               max_dispatch=limit, allow_reviewed_repair=True, plan_sha256=pin,
                               reserve_launch=reserve_launch)
    return plan, run_dir, run


def _checkpoint_hold(reason):
    v6.require(work.lookup_mechanism(work.KIND, CHECKPOINT_REQUIRED)
               == "PRESERVE_V7_ACTIVATION_AND_LATCH_PROVIDER_STOP",
               "Missing registered V7 checkpoint-loss recovery")
    raise v6.Hold(CHECKPOINT_REQUIRED, reason,
                  "Restore the original sealed controller checkpoint and its commit record")


def _checkpoint_witness_recovery():
    v6.require(work.lookup_mechanism(work.KIND, "V7_CHECKPOINT_AND_SEAL_ROLLBACK")
               == "VERIFY_SEPARATE_COMMIT_WITNESS_BEFORE_RESUMING",
               "Missing registered V7 commit witness recovery")


def _read_checkpoint(path, seal, pending, activated, witness, witness_required):
    pin = None
    if seal.exists():
        pin = offline._read_json(seal).get("checkpoint_sha256")
        if not isinstance(pin, str) or not work.SHA.fullmatch(pin):
            _checkpoint_hold("The original V7 checkpoint commit record is invalid")
    if witness.exists():
        _checkpoint_witness_recovery()
        record = offline._read_json(witness)
        latest = record.get("checkpoint_sha256")
        if not isinstance(latest, str) or not work.SHA.fullmatch(latest):
            _checkpoint_hold("The original V7 checkpoint witness is invalid")
        if latest != pin:
            # A crash between writing the witness and the seal can only be
            # recovered from the exact pending bytes and preceding seal.
            if (record.get("previous_checkpoint_sha256") != pin
                    or not pending.is_file() or offline._sha(pending) != latest
                    or (pin is None and activated)):
                _checkpoint_hold("The V7 checkpoint seal disagrees with its original commit witness")
            offline._read_json(pending, latest)
            offline._atomic_json(seal, {"checkpoint_sha256": latest})
            pin = latest
    elif witness_required:
        _checkpoint_witness_recovery()
        _checkpoint_hold("The original V7 checkpoint witness is missing")
    if pin is None:
        if activated or path.exists():
            _checkpoint_hold("The original V7 checkpoint commit record is missing")
        return None
    if path.is_file() and offline._sha(path) == pin:
        return offline._read_json(path, pin)
    if pending.is_file() and offline._sha(pending) == pin:
        v6.require(work.lookup_mechanism(work.KIND, "V7_SEALED_CHECKPOINT_PENDING")
                   == "FINISH_EXACT_SEALED_CHECKPOINT_REPLACEMENT",
                   "Missing registered V7 interrupted checkpoint commit recovery")
        state = offline._read_json(pending, pin)
        os.replace(pending, path)
        return state
    _checkpoint_hold("The original V7 controller checkpoint is missing or rolled back")


def _latch_refusal(stop, manifest_sha, state):
    state.update(status=model.REFUSED, next_task=None,
                 provider_refusal_manifest_sha256=manifest_sha,
                 blocked={**state.get("blocked", {}), "model": {
                     "code": model.REFUSED, "reason": "Owner attested a provider safety refusal"}})
    offline._atomic_json(stop, state)
    return state


def _refusal_on_reconciliation_fault(body, manifest_sha, stop, fault, original=None):
    reported = None
    refusal = None
    if body["model_disposition"] != model.REFUSED:
        if "model_history" not in body:
            return None
        try:
            reported = model.reconcile(body["model_history"], None)
        except (ValueError, TypeError, KeyError):
            accepted = original["model"].get("host_history") if original is not None else None
            refusal = model.refusal_for_original_claim(body["model_history"], accepted)
            if refusal is None:
                return None
        else:
            if not model.has_refusal(reported):
                return None
    signature, mechanism, code = (
        ("V7_PROVIDER_REFUSAL_WITHOUT_CHECKPOINT",
         "LATCH_OWNER_ATTESTED_REFUSAL_PRESERVING_UNREADABLE_STATE", CHECKPOINT_REQUIRED)
        if original is None else
        ("V7_PROVIDER_REFUSAL_DURING_APPROVAL_CONFLICT",
         "LATCH_REFUSAL_WITHOUT_REPLACING_ACCEPTED_APPROVAL", "V7_APPROVAL_RECONCILIATION_HELD")
    )
    v6.require(work.lookup_mechanism(work.KIND, signature) == mechanism,
               "Missing registered V7 provider refusal recovery")
    recovery = fault.as_record() if isinstance(fault, v6.Hold) else {
        "code": code, "reason": str(fault),
    }
    state = deepcopy(original) if original is not None else {"model": dict(MODEL)}
    state["checkpoint_recovery"] = recovery
    if refusal is not None:
        state["provider_refusal_reservation"] = refusal
    if reported is not None:
        if original is None:
            state["model"].update(host_history=reported, host_history_manifest_sha256=manifest_sha)
        else:
            state["reported_refusal_history"] = reported
    return _latch_refusal(stop, manifest_sha, state)


def run(manifest, manifest_sha):
    body = _manifest(manifest, manifest_sha)
    repo, directory = Path(body["repo"]), Path(body["state"])
    v6.require(repo.is_absolute() and repo.resolve() == repo == Path(__file__).resolve().parents[1]
               and directory.is_absolute() and directory.resolve() == directory
               and engine._separate(repo, directory)
               and engine._separate(history.CHECKPOINTS, directory),
               "Use the isolated runtime checkout and separate V7 state")
    checkout = v6.Checkout(repo, body["head"], body["owner_sid"], body.get("branch", BRANCH))
    for key, executable in (("python", sys.executable), ("git", shutil.which("git"))):
        observed = Path(executable).resolve()
        v6.require(observed == Path(body[key]) and offline._sha(observed) == body[key + "_sha256"],
                   "Pinned Windows executable changed: " + key)
    _source(body, checkout)
    if checkout.branch != BRANCH:
        v6.require(work.lookup_mechanism(work.KIND, "YOGA6_V10_OFFLINE_SUCCESSOR_BRANCH")
                   == "PIN_APPROVED_SUCCESSOR_BRANCH_FOR_OFFLINE_DISPATCH",
                   "Missing registered Yoga6 successor offline admission")
    with _controller_lease(), offline._exclusive(directory):
        path = v6._under(directory, directory / CHECKPOINT)
        activation = v6._under(directory, directory / ACTIVATION)
        seal = v6._under(directory, directory / CHECKPOINT_SEAL)
        witness = v6._under(directory, directory / CHECKPOINT_WITNESS)
        staged = v6._under(directory, directory / PENDING_CHECKPOINT)
        stop = v6._under(directory, directory / PROVIDER_STOP)
        if stop.exists():
            stopped = offline._read_json(stop)
            v6.require(stopped.get("status") == model.REFUSED, "Invalid V7 provider stop record")
            return stopped
        try:
            marker = offline._read_json(activation) if activation.exists() else None
            witness_required = marker is not None and marker.get("checkpoint_witness_required") is True
            initial = _read_checkpoint(path, seal, staged, marker is not None or (directory / "w").exists(),
                                       witness, witness_required)
            if marker is not None:
                expected = {"identity": initial["identity"]}
                if witness_required:
                    expected["checkpoint_witness_required"] = True
                v6.require(marker == expected,
                           "The original V7 checkpoint owner or approval changed")
        except ERRORS as exc:
            stopped = _refusal_on_reconciliation_fault(body, manifest_sha, stop, exc)
            if stopped is None:
                raise
            return stopped
        # The native launcher authenticates every envelope. Evidence may advance
        # under the same exact source, process, owner and offline budget approval.
        approval = {k: value for k, value in body.items() if k not in {"historical", "model_history", "source_event"}}
        identity = {"head": checkout.head, "owner_sid": checkout.owner_sid, "branch": checkout.branch,
                    "manifest_sha256": worker.digest(json.dumps(approval, sort_keys=True).encode("utf8")),
                    "runtime": body["runtime"]}
        state = deepcopy(initial) if initial is not None else {
                            "identity": identity, "records": {}, "claims": {}, "last_lane": "",
                            "last_accepted_evidence": None, "next_task": None, "model": dict(MODEL),
                            "academic_acceptance": {"G2": "UNKNOWN", "G3": "UNKNOWN"}}
        identity["process"] = {key: body[key] for key in ("python", "python_sha256", "git", "git_sha256")}
        committed_pin = offline._sha(path) if initial is not None else None

        def confirm_activation():
            nonlocal witness_required
            if not witness_required:
                offline._atomic_json(activation, {"identity": state["identity"], "checkpoint_witness_required": True})
                witness_required = True

        def save():
            nonlocal committed_pin
            _checkpoint_witness_recovery()
            offline._atomic_json(staged, state)
            pin = offline._sha(staged)
            offline._atomic_json(witness, {"checkpoint_sha256": pin, "previous_checkpoint_sha256": committed_pin})
            if os.environ.get("MICROGEN_V7_TEST_EXIT_AFTER_WITNESS") == "1":
                os._exit(91)
            offline._atomic_json(seal, {"checkpoint_sha256": pin})
            if os.environ.get("MICROGEN_V7_TEST_EXIT_AFTER_SEAL") == "1":
                os._exit(90)
            os.replace(staged, path)
            committed_pin = pin
            confirm_activation()

        if state.get("status") == model.REFUSED:
            offline._atomic_json(stop, state)
            return state

        def refuse():
            _latch_refusal(stop, manifest_sha, state)
            save()
            return state

        if body["model_disposition"] == model.REFUSED:
            return refuse()
        try:
            v6.require(state["identity"] == identity, "V7 owner, exact source or approval changed")
            previous_model = state["model"].get("host_history")
            v6.require(previous_model is None or "model_history" in body,
                       "Original V7 host model history was removed from the approval")
            host_history = (model.reconcile(body["model_history"], previous_model)
                            if "model_history" in body else None)
        except ERRORS as exc:
            stopped = _refusal_on_reconciliation_fault(body, manifest_sha, stop, exc, initial)
            if stopped is None:
                raise
            return stopped
        if host_history is not None:
            state["model"]["host_history"] = host_history
            changed_history = previous_model != host_history
            if changed_history:
                state["model"]["host_history_manifest_sha256"] = manifest_sha
            if model.has_refusal(host_history):
                return refuse()
            if changed_history:
                save()

        if not activation.exists():
            save()
        elif witness.exists():
            confirm_activation()

        try:
            observed_coverage = history.coverage(checkout)
        except ERRORS as exc:
            observed_coverage = {"status": "HISTORICAL_COVERAGE_HELD", "reason": str(exc)}
        state["historical_coverage"] = history.checkpoint_coverage(observed_coverage)
        previous_history = state.get("historical_approval")
        specs, blocked, approved_history = _specs(repo, body, checkout, directory, previous_history)
        if approved_history != previous_history:
            state.update(historical_approval=approved_history, historical_approval_manifest_sha256=manifest_sha)
        blocked["model"] = model.hold(host_history)
        for lane, evidence in {
            "g2_source": "Original source-locked queue, initial and challenge reviews and owning consensus",
            "g3_science": "Original per-scope science review receipts and immutable campaign claims",
            "g3_acoustic": "Script and final WAV pins with independent listening QA for Serway 8.2 and 8.3",
            "g3_encoded": "Final MP4 pins, measured speech windows and independent element and pause QA for both sections",
        }.items():
            blocked[lane] = {"code": "OWNING_VALIDATOR_EVIDENCE_REQUIRED",
                             "missing_capability": "ORIGINAL_INDEPENDENT_SOURCE_LOCKED_WITNESSES",
                             "reason": evidence}
        source_proofs = 0
        new_source_units = []
        if body.get("source_event") is not None:
            try:
                observation, source_proofs, new_source_units = source.observe(
                    body["source_event"], checkout, directory, state.get("g2_source"))
            except ERRORS as exc:
                blocked["g2_source"] = {
                    "code": source.UNVERIFIED, "reason": str(exc),
                    "missing_capability": "ORIGINAL_SOURCE_EXPORT_PINS_AND_OWNING_SAVED_REVIEW_VALIDATION",
                }
            else:
                if observation != state.get("g2_source"):
                    state["g2_source"] = observation
                    if os.environ.get("MICROGEN_V7_TEST_EXIT_AFTER_SOURCE_WITNESS") == "1":
                        os._exit(92)
                    save()
                blocked["g2_source"] = observation["hold"]
                quote_block = observation.get("quote_packet_hold") or observation.get("quote_task_hold")
                if quote_block:
                    blocked["g2_quote"] = quote_block
        state["remote_mutations"] = state["selenium_sends"] = state["paid_api_calls"] = 0
        state["student_publication_authorized"] = False
        state["offline_quota"] = body["offline_quota"]
        records, claims = state["records"], state["claims"]
        new_proofs = 0
        new_repairs = 0
        pending = {}

        def refresh(key, spec, context, report):
            nonlocal new_proofs, new_repairs
            plan, run_dir, _ = context
            inputs = _attest_task(spec, checkout)
            proofs = _proofs(report, plan, run_dir, inputs)
            old = records[key].get("receipts", [])
            v6.require(proofs[:len(old)] == old, "Previously verified worker evidence changed")
            if len(proofs) > len(old):
                new_proofs += len(proofs) - len(old)
                if not spec[2]:
                    new_repairs += 1
                state["last_accepted_evidence"] = proofs[-1]
                records[key]["receipts"] = proofs
                records[key]["verified_after_claims"] = len(claims)
            ident, row = _next(report, plan)
            if ident is None:
                records[key]["status"] = "VERIFIED_ORIGINAL_PINS" if spec[2] else "VERIFIED_REPAIR"
                if spec[2]:
                    blocked[key] = engine.REPAIR_HOLD
            elif records[key].get("no_progress_task") == ident:
                blocked[key] = {"code": "NO_PROGRESS_WORKER_CYCLE",
                                "missing_capability": "REVIEW_OF_ORIGINAL_OFFLINE_CLAIM"}
                records[key]["status"] = "HELD"
            elif row["status"] in ("pending", "dispatched"):
                records[key]["status"] = "ELIGIBLE"
                pending[key] = (ident, context)
            else:
                records[key]["status"] = "HELD"
                evidence = row.get("evidence", {})
                blocked[key] = {"code": evidence.get("reason", "OFFLINE_WORKER_FAILED"),
                                "missing_capability": "ORIGINAL_VERIFIED_WORKER_RECEIPT",
                                "worker_evidence": evidence}

        def hold_task(key, exc):
            records[key]["status"] = "HELD"
            if isinstance(exc, v6.Hold) and exc.code == JOURNAL_REQUIRED:
                blocked[key] = {**exc.as_record(), "missing_capability": "ORIGINAL_WORKER_JOURNAL"}
            else:
                blocked[key] = {"code": "SOURCE_OR_RECEIPT_UNVERIFIED", "reason": str(exc),
                                "missing_capability": "UNCHANGED_PINNED_SOURCE_AND_WORKER_EVIDENCE"}

        for key, spec in specs.items():
            records.setdefault(key, {"lane": spec[0]})
            try:
                _attest_task(spec, checkout)
                if spec[2]:
                    original = dict(spec[2][3])
                    del original["plan"]
                    v6.require(records[key].setdefault("original", original) == original,
                               "Previously admitted historical source identity changed")
                reserved = {t["id"] for t in spec[1] if key + ":" + t["id"] in claims}
                context = _task_runner(v6._under(directory, directory / "w" / key[:24]),
                                       spec[1], checkout, reserved)
                report = context[2](0)
                for ident in reserved:
                    row = report["tasks"][ident]
                    token = claims[key + ":" + ident].get("launch_token")
                    if token is not None and (row["status"] in {"pending", "dispatched"} or [
                        e["detail"]["token"] for e in report["events"]
                        if e["event"] == "next_task_dispatched" and e["task"] == ident
                    ] != [token]):
                        _journal_hold()
                    if ident == records[key].get("no_progress_task"):
                        continue
                    if row["status"] == "pending" or (
                        row["status"] == "dispatched"
                        and any(e["event"] == "worker_started" and e["task"] == ident
                                for e in report["events"])
                    ):
                        _journal_hold()
                refresh(key, spec, context, report)
            except ERRORS as exc:
                hold_task(key, exc)

        def order(key):
            lane = specs[key][0]
            previous = state["last_lane"]
            return (lane.partition("/")[0] == previous.partition("/")[0],
                    lane <= previous, lane, key)

        while pending:
            _source(body, checkout)
            _requirements(repo, body["requirements_sha256"])
            key = min(pending, key=order)
            ident, context = pending.pop(key)
            claim = key + ":" + ident
            if claim not in claims and len(claims) >= body["offline_quota"]:
                blocked[key] = {"code": "OFFLINE_LAUNCH_QUOTA_EXHAUSTED",
                                "missing_capability": "OWNER_REVIEW_OF_EXHAUSTED_LAUNCH_BUDGET"}
                continue
            try:
                _attest_task(specs[key], checkout)
                claims.setdefault(claim, {"controller_pid": os.getpid(), "head": checkout.head,
                                          "sequence": len(claims) + 1})
                state.update(last_lane=specs[key][0], next_task={"fingerprint": key, "task": ident})
                save()

                def reserve_launch(task_id, token):
                    v6.require(task_id == ident, "Worker launch differs from the leased V7 claim")
                    if os.environ.get("MICROGEN_V7_TEST_EXIT_BEFORE_PARENT_RESERVATION") == task_id:
                        os._exit(93)
                    if "launch_token" in claims[claim]:
                        _journal_hold()
                    # Both journals must record this token before a process starts.
                    claims[claim]["launch_token"] = token
                    save()
                    if os.environ.get("MICROGEN_V7_TEST_EXIT_AFTER_PARENT_RESERVATION") == task_id:
                        os._exit(94)

                report = context[2](1, reserve_launch=reserve_launch)
                _source(body, checkout)
                refresh(key, specs[key], context, report)
                if key in pending and pending[key][0] == ident:
                    pending.pop(key)
                    records[key]["no_progress_task"] = ident
                    refresh(key, specs[key], context, report)
                save()
                if os.environ.get("MICROGEN_V7_TEST_EXIT_AFTER_PROOF") == ident:
                    os._exit(89)
            except ERRORS as exc:
                _source(body, checkout)
                hold_task(key, exc)

        deferred = sorted(key for key, reason in blocked.items()
                          if reason["code"] == "OFFLINE_LAUNCH_QUOTA_EXHAUSTED")
        state.update(status="EXACT_LANE_HOLDS", blocked=blocked,
                     next_task=({"fingerprint": deferred[0], "status": "HELD_BY_QUOTA"}
                                if deferred else None))
        if state != initial:
            save()
        return {**state, "status": ("OFFLINE_ADVANCED" if new_proofs or source_proofs or new_source_units
                                    else state["status"]),
                "historical_coverage": observed_coverage,
                "new_verified_receipts": new_proofs, "new_verified_source_qa": source_proofs,
                "new_g2_source_agreement_units": new_source_units,
                "controller_pid": os.getpid(),
                "new_verified_engineering_repairs": new_repairs,
                "checkpoint": str(path)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = run(args.manifest, args.sha256)
    except ERRORS as exc:
        reason = exc.as_record() if isinstance(exc, v6.Hold) else {"reason": str(exc)}
        busy = reason.get("code") == OWNER_BUSY
        print(json.dumps({"status": OWNER_BUSY if busy else "EXECUTION_HELD", **reason, "model": MODEL}))
        return 3 if busy else 2
    print(json.dumps(result, indent=2, sort_keys=True))
    if result["status"] == model.REFUSED:
        return 4
    return 0 if result["status"] == "OFFLINE_ADVANCED" else 3


if __name__ == "__main__":
    sys.exit(main())
