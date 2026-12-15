"""Normal HP/MAW QA preflight, registered bounded recovery and durable continuation.

Only offline, source-pinned tests run here. An author receipt is never independent
acceptance. Native independent runs require the ordinary owner's actual token,
an existing exact GitHub task claim and an externally pinned source manifest.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import difflib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from .development_five_gates_v1 import ContinuityHold, require, live_main
from .development_hp_qa_process_v1 import MAX_QA_WAIT_SECONDS, encode, execute, read_record, regular, sha, write_once
from . import development_hp_qa_dependencies_v1 as deps
from .recovery_registry import lookup_mechanism


BASE = "39464e71e9b9cd4ed76e46b9a0f39d580d42002d"
KIND = "hp_independent_qa_preflight"
SIGNATURES = {
    "TYPED_SUBTESTS": ("HP_PYTEST_SUBTEST_CALL_EVENTS_FALSE_INCOMPLETE_PRIMARY_EVIDENCE", "TYPED_PRIMARY_PHASES_AND_PINNED_SUBTEST_TRANSCRIPT_NEW_QA"),
    "BASETEMP_REJECTED": ("HP_NATIVE_PYTEST_PREEXECUTION_BASETEMP_REJECTED", "STRUCTURED_ARGV_FRESH_SAFE_EXTERNAL_SCRATCH"),
    "MISSING_MODULE": ("HP_PYTHON312_COLLECTION_MISSING_REVIEWED_DEPENDENCY", "REVIEWED_BINARY_WHEELS_FRESH_ORDINARY_OWNER_TARGET"),
}
TASK = re.compile(r"[a-z][a-z0-9_-]{1,59}\Z")
SHA = re.compile(r"[a-f0-9]{64}\Z")
CHILD = """import sys
sys.path.append(sys.argv.pop(1))
from selenium_pipeline.development_hp_independent_qa_v1 import child
raise SystemExit(child(sys.argv[1:]))
"""


def git(repo, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args],
        capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
    require(result.returncode == 0, "QA_GIT_SOURCE_UNAVAILABLE")
    return result.stdout


def source_binding(repo):
    """Include all checked-out and new source; preserve an exact uncommitted patch."""
    repo = regular(repo, directory=True)
    files = {}
    patch = git(repo, "diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD")
    tracked = git(repo, "ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")
    untracked = git(repo, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0")
    for name in tracked:
        if not name:
            continue
        text = name.decode("utf8")
        path = repo / text
        require(repo in path.parents and ".." not in path.parts, "QA_SOURCE_PATH_ESCAPE")
        files[text] = sha(regular(path).read_bytes())
    for name in untracked:
        if not name:
            continue
        text = name.decode("utf8")
        body = regular(repo / text).read_bytes().decode("utf8")
        require(body.endswith("\n"), "QA_NEW_SOURCE_FINAL_NEWLINE_REQUIRED")
        patch += ("diff --git a/" + text + " b/" + text + "\nnew file mode 100644\n" + "".join(
            difflib.unified_diff([], body.splitlines(keepends=True), fromfile="/dev/null", tofile="b/" + text))).encode("utf8")
    binding = {"head": git(repo, "rev-parse", "HEAD").decode().strip(),
               "tree": git(repo, "rev-parse", "HEAD^{tree}").decode().strip(),
               "files": files, "patch_sha256": sha(patch)}
    return binding, patch


def validate_state_root(state_root, repo):
    """Reject source/ancestor/descendant state before any claim or journal."""
    require(lookup_mechanism(KIND,
        "HP_SOURCE_OVERLAPPING_STATE_REACHES_CLAIM_OR_QUEUE_JOURNAL_BEFORE_REJECTION") ==
        "READ_ONLY_STATE_SOURCE_DISJOINT_PREFLIGHT_BEFORE_CLAIM_AND_QUEUE_INTENT", "QA_STATE_SCOPE_RECOVERY_NOT_REGISTERED")
    repo = regular(Path(repo), directory=True)
    root = regular(Path(state_root), directory=True)
    require(root != repo and repo not in root.parents and root not in repo.parents,
            "QA_STATE_OVERLAPS_SOURCE")
    return root


def validate_scratch_parent(parent, repo, state_root=None):
    """Read-only layout preflight, before a claim, lock, reservation or child."""
    parent, repo = regular(parent, directory=True), regular(repo, directory=True)
    if state_root is not None:
        state_root = validate_state_root(state_root, repo)
    require(parent != repo and repo not in parent.parents and parent not in repo.parents,
            "QA_SCRATCH_OVERLAPS_CHECKOUT_OR_ANCESTOR")
    # A container inside another checkout or an earlier run is not a scratch pool.
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0")
    probe = subprocess.run(["git", "-C", str(parent), "rev-parse", "--show-toplevel"],
        env=env, capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    require(probe.returncode != 0, "QA_SCRATCH_INSIDE_OTHER_CHECKOUT")
    require(probe.returncode == 128 and not probe.stdout and b"not a git repository" in probe.stderr,
            "QA_SCRATCH_GIT_DISCOVERY_UNCERTAIN")
    for ancestor in [parent, *parent.parents]:
        require(not any((ancestor / marker).exists() for marker in ("intent.json", "result.json", "reservation.json")),
                "QA_SCRATCH_INSIDE_EXISTING_RUN")
    if state_root is not None:
        require(parent != state_root and state_root not in parent.parents and parent not in state_root.parents,
                "QA_SCRATCH_OVERLAPS_STATE")
    require(len(str(parent / ("iq-" + "0" * 16) / "p")) <= 125, "QA_SHORT_SCRATCH_REQUIRED")
    return parent


def fresh_scratch(parent, repo):
    """The supplied parent is a container, never a reusable pytest basetemp."""
    parent = validate_scratch_parent(parent, repo)
    path = parent / ("iq-" + uuid.uuid4().hex[:16])
    require(len(str(path / "p")) <= 125, "QA_SHORT_SCRATCH_REQUIRED")
    path.mkdir()  # Atomic exclusive creation; never delete/reuse an earlier run.
    return regular(path, directory=True)


def test_paths(repo, tests):
    require(type(tests) is list and 0 < len(tests) <= 100 and len(set(tests)) == len(tests), "QA_TEST_SET_INVALID")
    for test in tests:
        require(type(test) is str and re.fullmatch(r"tests/[A-Za-z0-9_/.]+\.py", test)
                and ".." not in test.split("/"), "QA_TEST_SELECTOR_NOT_ALLOWED")
        regular(Path(repo) / test)
    return tests


def validate_reviewed_source(repo, task, tests, expected_source_sha256, base, *, source_reader=None):
    """Read-only reviewed operands before authority, claims or queue journals."""
    require(lookup_mechanism(KIND,
        "HP_INVALID_REVIEWED_QA_INPUT_REACHES_CLAIM_OR_QUEUE_EFFECT") ==
        "READ_ONLY_REVIEWED_SOURCE_AND_RUNTIME_BEFORE_AUTHORITY_OR_QUEUE", "QA_REQUEST_PREFLIGHT_NOT_REGISTERED")
    require(type(task) is str and bool(TASK.fullmatch(task)), "QA_TASK_ID_INVALID")
    test_paths(repo, tests)
    require(type(expected_source_sha256) is str and bool(SHA.fullmatch(expected_source_sha256)), "QA_SOURCE_DRIFT")
    before, patch = (source_reader if source_reader is not None else source_binding)(repo)
    require(before["head"] == base and sha(encode(before)) == expected_source_sha256, "QA_SOURCE_DRIFT")
    return before, patch


def validate_hp_machine():
    from .development_windows_owner_evidence_v1 import machine_name
    require(os.name == "nt" and machine_name().casefold() == "hp", "QA_HP_WINDOWS_ONLY")


def pytest_arguments(repo, tests, basetemp, config, *, resuming=False):
    test_paths(repo, tests)
    basetemp = Path(basetemp)
    require(basetemp.is_absolute() and (resuming or not basetemp.exists()) and not basetemp.is_symlink(), "QA_BASETEMP_REUSE_OR_RELATIVE")
    parent = regular(basetemp.parent, directory=True)
    repo = regular(repo, directory=True)
    require(parent != repo and repo not in parent.parents and parent not in repo.parents,
            "QA_BASETEMP_OVERLAPS_CHECKOUT")
    return ["-q", "-p", "no:cacheprovider", "-c", str(config), "--rootdir", str(repo), "--confcutdir", str(repo),
            "--basetemp", str(basetemp), *tests]


def classify(code, stdout, stderr, report=None):
    """Recover only definite launch rejection or collection-only missing modules."""
    text = (stdout + b"\n" + stderr).decode("utf8", errors="replace")
    if code == 4 and "argument --basetemp: basetemp must not be empty" in text:
        if report is None and "usage:" in text and not re.search(r"\b(?:passed|failed|collected)\b", text):
            return "BASETEMP_REJECTED"
    collection = "ERROR collecting tests/" in text or (report and report.get("collection_errors") and "ERROR collecting" in text)
    if code == 2 and "error during collection" in text and collection:
        missing = re.findall(r"ModuleNotFoundError: No module named ['\"]([A-Za-z0-9_.]+)['\"]", text)
        if missing and all(name.split(".")[0] in {i.split(".")[0] for v in deps.IMPORTS.values() for i in v} for name in missing):
            if not re.search(r"(?:^|\n)(?:FAILED |.*\b[1-9][0-9]* (?:passed|failed|skipped)\b)", text):
                if report is None or (report.get("exit_code") == 2 and report.get("collection_errors") and not report.get("executed")):
                    return "MISSING_MODULE"
    if code == 0:
        from .development_hp_pytest_evidence_v1 import validate
        try:
            validate(report)
            registered_recovery("TYPED_SUBTESTS")
            return "PASSED"
        except (ValueError, KeyError, TypeError):
            return "HOLD_INCOMPLETE_TEST_EVIDENCE"
    return "HOLD_ACTUAL_TEST_FAILURE" if code == 1 else "HOLD_AMBIGUOUS_OR_UNSUPPORTED_FAILURE"


def registered_recovery(kind):
    signature, mechanism = SIGNATURES[kind]
    require(lookup_mechanism(KIND, signature) == mechanism, "QA_RECOVERY_NOT_REGISTERED")
    return mechanism


from .development_hp_pytest_evidence_v1 import Reports


def child(argv):
    try:
        return _child(argv)
    except PermissionError as exc:
        print(json.dumps({"status": "HELD_PERMISSION_DENIED", "error": str(exc)}), file=sys.stderr)
        return 43


def _child(argv):
    """Fixed subprocess adapter. sys.path is isolated from PYTHONPATH/user-site."""
    mode, specpath, digest, *arguments = argv
    raw = regular(Path(specpath)).read_bytes()
    require(sha(raw) == digest, "QA_CHILD_SPEC_DRIFT")
    spec = json.loads(raw)
    manifest = spec["dependencies"]
    deps.check_interpreter(manifest)
    deps.check_runtime(manifest)
    if mode == "pip":
        # Interpreter/global runtime was pinned before pip is imported.
        import runpy
        sys.argv = ["pip", "--isolated", *arguments]
        runpy.run_module("pip", run_name="__main__")
        return 0
    target = spec.get("target")
    if target is not None:
        deps.check_target(manifest, Path(target))
    elif manifest["packages"]:
        # Do not discover installations from arbitrary error text or use an
        # inaccessible author's dependency directory as an independent target.
        print(json.dumps({"status": "MISSING_REVIEWED_TARGET", "modules": [p["name"] for p in manifest["packages"]]}))
        return 42
    if mode == "probe":
        print(json.dumps({"status": "QA_PREFLIGHT_VERIFIED", "python": manifest["python"], "target": target}))
        return 0
    require(mode == "pytest", "QA_CHILD_MODE_INVALID")
    import pytest
    plugin = Reports(Path(spec["report"]))
    return int(pytest.main(arguments, plugins=[plugin]))


def verify_process(folder):
    record = read_record(folder / "terminal.json")
    intent = read_record(folder / "intent.json")
    require(record["argv"] == intent["argv"] and record["interpreter_sha256"] == intent["interpreter_sha256"],
            "QA_ATTEMPT_IDENTITY_CHANGED")
    if "timeout_seconds" in intent or "timeout_seconds" in record:
        bound = intent.get("timeout_seconds")
        require(type(bound) is int and 1 <= bound <= MAX_QA_WAIT_SECONDS
                and record.get("timeout_seconds") == bound, "QA_TIMEOUT_EVIDENCE_CHANGED")
    if record["status"] == "UNCERTAIN" and isinstance(record.get("error"), dict) and record["error"].get("type") == "TimeoutExpired":
        raise ContinuityHold("QA_PROCESS_TIMEOUT_UNCERTAIN_NO_REPLAY")
    require(record["status"] == "TERMINAL" and record["terminal"] is not None, "QA_PROCESS_UNCERTAIN_NO_REPLAY")
    require(record["terminal"]["status"] == "EXITED_HANDLE_OBSERVED"
            and record["terminal"]["terminal"]["pid"] == record["start"]["pid"]
            and record["terminal"]["terminal"]["creation_100ns"] == record["start"]["creation_100ns"]
            and record["terminal"]["terminal"]["exit_100ns"] >= record["start"]["creation_100ns"]
            and type(record["terminal"]["terminal"]["exit_code"]) is int,
            "QA_TERMINAL_IDENTITY_CHANGED")
    require(read_record(folder / "start.json") == record["start"] == record["terminal"]["start"], "QA_START_EVIDENCE_CHANGED")
    if ("continuity_method" in intent or "continuity" in record["terminal"]
            or (folder / "start-continuity.json").exists()):
        from .development_retained_process_continuity_v1 import METHOD, check_samples
        proof = record["terminal"]["continuity"]
        first = read_record(folder / "start-continuity.json")
        require(intent.get("continuity_method") == proof["method"] == first["method"] == METHOD
                and proof["start"] == first and first["sample"]["boot"] == record["start"]["boot"]
                and proof["same_child_object"] is True and proof["same_live_controller_object"] is True,
                "QA_CONTINUITY_EVIDENCE_CHANGED")
        check_samples(first["sample"], proof["end"])
        require(proof["boot_time_delta_100ns"] == proof["end"]["boot"]["boot_time_100ns"]
                - first["sample"]["boot"]["boot_time_100ns"], "QA_CONTINUITY_EVIDENCE_CHANGED")
    for name in ("stdout", "stderr"):
        require(sha(regular(folder / (name + ".raw")).read_bytes()) == record[name + "_sha256"], "QA_RAW_STREAM_CHANGED")
    return record


def verify_result(job, result):
    for name in result.get("processes", []):
        verify_process(job / name)
    for event in result.get("history", []):
        if "attempt" not in event:
            continue
        label = "attempt-" + str(event["attempt"])
        folder = job / label
        require(sha(regular(folder / "terminal.json").read_bytes()) == event["terminal_sha256"], "QA_TERMINAL_RECEIPT_CHANGED")
        saved = job / (label + "-test-report.json")
        report = read_record(saved) if saved.exists() else None
        require((sha(regular(saved).read_bytes()) if saved.exists() else None) == event.get("report_sha256"),
                "QA_TEST_REPORT_CHANGED")
        out, err = (regular(folder / (name + ".raw")).read_bytes() for name in ("stdout", "stderr"))
        require(classify(event["exit_code"], out, err, report) == event["classification"], "QA_VERDICT_EVIDENCE_CHANGED")
    if result["status"] == "PASSED":
        require(result["source_unchanged"] and result["history"][-1]["classification"] == "PASSED", "QA_PASS_EVIDENCE_INCOMPLETE")


def native_wait_budget(mode):
    """Use the historical finite offline-queue recovery on the QA test path.

    This changes admission of future source-bound runs, never the status of
    an existing timed-out effect or the short dependency/probe deadline.
    """
    require(mode in ("pytest", "probe", "pip"), "QA_NATIVE_MODE_UNKNOWN")
    if mode != "pytest":
        return 600
    require(lookup_mechanism("global_checkpoint_handoff", "V71_LONG_OFFLINE_QUEUE_PREMATURE_TIMEOUT") ==
            "BOUNDED_LONG_OFFLINE_QUEUE_AND_DESCENDANT_CLEANUP", "QA_HISTORICAL_TIMEOUT_RECOVERY_MISSING")
    require(lookup_mechanism(KIND, "HP_EXPANDED_QA_PREMATURE_600_SECOND_TIMEOUT") ==
            "REUSE_BOUNDED_LONG_OFFLINE_QUEUE_FOR_NATIVE_PYTEST_ONLY", "QA_TIMEOUT_RECOVERY_NOT_REGISTERED")
    return MAX_QA_WAIT_SECONDS


def _invoke(repo, root, label, spec, arguments, independent, executable, mode, *, runner=execute):
    folder = root / label
    raw = encode(spec)
    argv = [str(executable), "-I", "-B", "-c", CHILD, str(repo), mode, str(folder / "spec.json"), sha(raw), *arguments]
    if folder.exists():
        require(regular(folder / "spec.json").read_bytes() == raw
                and read_record(folder / "intent.json")["argv"] == argv, "QA_RESUMED_PROCESS_OPERANDS_CHANGED")
        return verify_process(folder)  # Never re-execute a reservation or uncertain child.
    timeout = native_wait_budget(mode)
    folder.mkdir()
    write_once(folder / "spec.json", raw)
    runner(argv, cwd=repo, folder=folder, timeout=timeout, independent=independent)
    return verify_process(folder)


def _run_job(*, repo, state_root, scratch_parent, task, tests, expected_source_sha256,
             independent, target, wheelhouse, allow_public, base, manifest, executable,
             runner=execute, source_reader=source_binding):
    repo = regular(repo, directory=True)
    state_root = validate_state_root(state_root, repo)
    validate_scratch_parent(scratch_parent, repo, state_root)
    before, patch = validate_reviewed_source(repo, task, tests, expected_source_sha256, base, source_reader=source_reader)
    identity = {"task": task, "source_sha256": expected_source_sha256, "tests": tests,
                "dependencies_sha256": sha(encode(manifest)), "independent": independent,
                "executable": str(executable), "target": str(target) if target else None,
                "wheelhouse": str(wheelhouse) if wheelhouse else None, "allow_public": allow_public}
    identity["scratch_parent"] = str(scratch_parent)
    job = state_root / task
    if not job.exists():
        job.mkdir()
        write_once(job / "reservation.json", encode(identity))
        write_once(job / "source.json", encode(before))
        write_once(job / "candidate.patch", patch)
    else:
        require(read_record(job / "reservation.json") == identity, "QA_DUPLICATE_TASK_CHANGED_OPERANDS")
        require(read_record(job / "source.json") == before and sha(regular(job / "candidate.patch").read_bytes()) == before["patch_sha256"],
                "QA_SOURCE_RECEIPT_CHANGED")
    def unchanged():
        require(source_reader(repo)[0] == before, "QA_SOURCE_DRIFT")
    def invoke(label, spec, arguments, mode):
        unchanged()
        value = _invoke(repo, job, label, spec, arguments, independent, executable, mode, runner=runner)
        unchanged()
        return value
    final = job / "result.json"
    if final.exists():
        result = read_record(final)
        verify_result(job, result)
        require(result["identity"] == identity, "QA_RESULT_IDENTITY_CHANGED")
        return result
    history, processes = [], []
    current_target = Path(target) if target else None
    def repair_dependencies():
        registered_recovery("MISSING_MODULE")
        require(independent, "QA_AUTHOR_INSTALL_FORBIDDEN_USE_FIXTURES_OR_VERIFIED_EXISTING_DEPENDENCIES")
        recovery = job / "dependency-recovery"
        if recovery.exists():
            require((recovery / "verified.json").is_file(), "QA_DEPENDENCY_RECOVERY_UNCERTAIN_NO_REPLAY")
            witness = read_record(recovery / "verified.json")
            require(witness["source"] == expected_source_sha256
                    and sha(regular(job / "dependency-import-preflight/terminal.json").read_bytes()) == witness["preflight_terminal_sha256"],
                    "QA_DEPENDENCY_RECOVERY_WITNESS_CHANGED")
            verify_process(job / "dependency-import-preflight")
            return regular(Path(witness["target"]), directory=True)
        recovery.mkdir()
        scratch = fresh_scratch(scratch_parent, repo)
        write_once(recovery / "intent.json", encode({"source": expected_source_sha256, "scratch": str(scratch),
            "mechanism": registered_recovery("MISSING_MODULE"), "status": "NO_REPLAY_IF_INTERRUPTED"}))
        def pip_run(label, args):
            result = invoke("pip-" + label, {"dependencies": manifest}, args, "pip")
            processes.append("pip-" + label)
            return result
        repaired = deps.install_isolated(manifest, root=scratch, wheelhouse=wheelhouse,
                                        run=pip_run, allow_public=allow_public)
        spec = {"dependencies": manifest, "target": str(repaired)}
        value = invoke("dependency-import-preflight", spec, [], "probe")
        processes.append("dependency-import-preflight")
        require(value["terminal"]["terminal"]["exit_code"] == 0, "QA_REPAIRED_IMPORT_PREFLIGHT_FAILED")
        write_once(recovery / "verified.json", encode({"target": str(repaired), "source": expected_source_sha256,
            "preflight_terminal_sha256": sha(regular(job / "dependency-import-preflight/terminal.json").read_bytes())}))
        return repaired
    try:
        # Probe is a recorded native child even when it finds no isolated target.
        spec = {"dependencies": manifest, "target": str(current_target) if current_target else None}
        probe = invoke("preflight", spec, [], "probe")
        processes.append("preflight")
        code = probe["terminal"]["terminal"]["exit_code"]
        if code == 42:
            current_target = repair_dependencies()
            history.append({"classification": "MISSING_MODULE", "phase": "preflight", "mechanism": registered_recovery("MISSING_MODULE")})
        else:
            require(code != 43, "QA_PERMISSION_DENIED_NO_ACCESS_BYPASS_OR_INSTALL")
            require(code == 0, "QA_ABI_PACKAGE_ACCESS_OR_PIN_PREFLIGHT_FAILED")
        used = {item["classification"] for item in history}
        for number in range(1, 4):
            label = "attempt-" + str(number)
            attempt = job / (label + "-plan.json")
            if attempt.exists():
                plan = read_record(attempt)
                scratch = regular(Path(plan["scratch"]), directory=True)
            else:
                scratch = fresh_scratch(scratch_parent, repo)
                write_once(scratch / "empty.ini", b"[pytest]\n")
                write_once(attempt, encode({"scratch": str(scratch), "source": expected_source_sha256, "tests": tests}))
            report_path = scratch / "pytest-report.json"
            arguments = pytest_arguments(repo, tests, scratch / "p", scratch / "empty.ini", resuming=(job / label).exists())
            spec = {"dependencies": manifest, "target": str(current_target) if current_target else None, "report": str(report_path)}
            value = invoke(label, spec, arguments, "pytest")
            processes.append(label)
            code = value["terminal"]["terminal"]["exit_code"]
            out, err = (regular(job / label / (name + ".raw")).read_bytes() for name in ("stdout", "stderr"))
            phase_path = report_path.with_name("session-start.json")
            report = read_record(report_path) if report_path.exists() else (read_record(phase_path) if phase_path.exists() else None)
            verdict = classify(code, out, err, report)
            if report is not None:
                saved = job / (label + "-test-report.json")
                if not saved.exists():
                    write_once(saved, encode(report))
                require(read_record(saved) == report, "QA_TEST_REPORT_CHANGED")
            history.append({"attempt": number, "classification": verdict, "exit_code": code,
                            "report_sha256": sha(encode(report)) if report is not None else None,
                            "terminal_sha256": sha(regular(job / label / "terminal.json").read_bytes())})
            if verdict == "PASSED":
                status, reason = "PASSED", "EXACT_SOURCE_ALL_SELECTED_TESTS_EXECUTED"
                break
            require(verdict in SIGNATURES, verdict)
            require(verdict not in used, "QA_REGISTERED_RECOVERY_ALREADY_USED")
            used.add(verdict)
            registered_recovery(verdict)
            if verdict == "MISSING_MODULE":
                current_target = repair_dependencies()
        else:
            raise ContinuityHold("QA_BOUNDED_RECOVERY_EXHAUSTED")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        status, reason = "HELD", type(exc).__name__ + ": " + str(exc)
    source_unchanged = source_reader(repo)[0] == before
    if not source_unchanged:
        status, reason = "HELD", "QA_SOURCE_DRIFT"
    result = {"schema_version": 1, "status": status, "reason": reason, "identity": identity,
              "history": history, "processes": processes, "source_unchanged": source_unchanged,
              "independent_requested": independent,
              "independent_native_execution": independent and bool(processes) and all(
                  read_record(job / name / "intent.json").get("independent_requested") is True for name in processes),
              "independent_acceptance": False,
              "protected_merge": False, "owner_refreshed": False, "academic_progress": False,
              "provider_calls": 0, "student_publication_authorized": False,
              "next": "INDEPENDENT_REVIEW_AND_PROTECTED_INTEGRATION" if status == "PASSED" else "RECONCILE_ORIGINAL_EVIDENCE_NO_UNCERTAIN_REPLAY"}
    write_once(final, encode(result))
    return result


def _guarded_run_qa(*, repo, state_root, scratch_parent, task, tests, expected_source_sha256,
           independent=False, target=None, wheelhouse=None, allow_public=False, base=BASE):
    """Production API used by the existing QA entrypoint and queue supervisor."""
    from .development_universal_integration_contract_v1 import load_contract
    from . import development_windows_owner_evidence_v1 as native
    validate_hp_machine()
    require(type(independent) is bool and type(allow_public) is bool, "QA_EXPLICIT_ROLE_AND_DOWNLOAD_POLICY_REQUIRED")
    require(not independent or target is None, "QA_INDEPENDENT_REQUIRES_FRESH_TARGET")
    load_contract(repo)
    require(live_main(repo) == base, "QA_MAIN_ADVANCED_COMPOSE_REBASE_AND_RETEST")
    require(git(repo, "remote", "get-url", "origin").decode().strip() == "https://github.com/tlyoon/MicroGen_AI_Web.git", "QA_MAW_ONLY")
    manifest = deps.load_manifest(repo)
    validate_scratch_parent(scratch_parent, repo, state_root)
    validate_reviewed_source(repo, task, tests, expected_source_sha256, base)
    deps.check_interpreter(manifest)
    deps.check_runtime(manifest)
    with ExitStack() as stack:
        from .development_continuity_executor_v71 import _exclusive
        if independent:
            owner = native.ordinary_owner(native.observe_current())
            # Query-only owner/ACL locks, never grants. Sandbox dependencies do
            # not become independent by being readable or hash-identical.
            for path in (state_root, scratch_parent, target):
                if path is not None:
                    for parent in reversed(Path(path).parents):
                        stack.enter_context(native.locked_path(parent, owner["sid"], directory=True, ancestor=True,
                            hp_volume_root=parent == Path("C:/")))
                    stack.enter_context(native.locked_path(regular(Path(path), directory=True), owner["sid"], directory=True))
            ensure_claim(task, base, Path(state_root), owner["machine"])
        stack.enter_context(_exclusive(regular(Path(state_root), directory=True)))
        return _run_job(repo=repo, state_root=state_root, scratch_parent=scratch_parent, task=task,
            tests=tests, expected_source_sha256=expected_source_sha256, independent=independent,
            target=target, wheelhouse=wheelhouse, allow_public=allow_public, base=base,
            manifest=manifest, executable=Path(sys.executable))


def run_qa(*, repo, state_root, **request):
    """Keep source/authority gate failures durable, including before worker launch."""
    try:
        return _guarded_run_qa(repo=repo, state_root=state_root, **request)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, ImportError) as exc:
        result = {"schema_version": 1, "status": "HELD", "reason": type(exc).__name__ + ": " + str(exc),
                  "task": request.get("task"), "source_sha256": request.get("expected_source_sha256"),
                  "processes": [], "independent_acceptance": False, "independent_native_execution": False,
                  "provider_calls": 0, "protected_merge": False, "owner_refreshed": False,
                  "next": "RECONCILE_ORIGINAL_SOURCE_AUTHORITY_AND_EVIDENCE_NO_REPLAY"}
        if hasattr(exc, "authority_operand"):
            result["authority_operand"] = exc.authority_operand
            signature = "HP_ORDINARY_OWNER_QA_REJECTED_SHARED_WRITE_STATE_OR_SCRATCH"
            result["authority_recovery"] = {"signature": signature,
                "mechanism": lookup_mechanism(KIND, signature),
                "permission_changes_authorized": False, "worker_dispatch_authorized": False}
        root, source = regular(Path(state_root), directory=True), Path(repo).absolute()
        require(root != source and source not in root.parents and root not in source.parents, "QA_HOLD_PATH_UNSAFE")
        raw = encode(result)
        path = root / (sha(raw) + ".held.json")
        if not path.exists():
            write_once(path, raw)
        return result


def verify_claim(task, base):
    from .development_portable_owner_enrollment_v1 import github, verify_claim_readback
    return verify_claim_readback(task, base, reader=github)


def ensure_claim(task, base, state_root, owner_pc, *, read=None, reserve=None):
    """Reserve the next authorized offline QA task, never replay uncertain POSTs."""
    from .development_global_task_claim_v1 import reserve_task
    from .development_five_gates_v1 import global_claim_ref
    ref = global_claim_ref(task)
    path = regular(state_root, directory=True) / ("claim-" + task + ".json")
    if read is None:
        def read():
            response = subprocess.run(["gh", "api", "--method", "GET",
                "repos/tlyoon/MicroGen_AI_Web/git/ref/heads/microgen-task-claims/" + task],
                capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
            if response.returncode:
                require(b"HTTP 404" in response.stderr, "QA_CLAIM_DISCOVERY_UNAVAILABLE")
                return None
            return json.loads(response.stdout)
    remote = read()
    # A create intent with no acknowledged response is not proof that an
    # existing ref belongs to this worker. Preserve it for independent custody.
    if path.exists():
        require((path.with_suffix(".accepted.json")).is_file(), "QA_CLAIM_OUTCOME_UNCERTAIN_NO_REPLAY")
    if remote is not None:
        require(path.exists() and path.with_suffix(".accepted.json").is_file(),
                "QA_EXISTING_CLAIM_CUSTODY_REQUIRED")
        require(remote.get("ref") == ref and remote.get("object", {}).get("sha") == base,
                "QA_EXISTING_GLOBAL_CLAIM_MISMATCH")
        return {"status": "REMOTE_TASK_CLAIM_VERIFIED", "ref": ref, "main_sha": base}
    require(not path.exists(), "QA_ACKNOWLEDGED_CLAIM_DISAPPEARED")
    write_once(path, encode({"ref": ref, "main_sha": base, "owner_pc": owner_pc,
                            "status": "GITHUB_CLAIM_OUTCOME_UNCERTAIN_NO_REPLAY"}))
    value = (reserve or reserve_task)(task_id=task, owner_pc=owner_pc, verified_main_sha=base)
    require(value.get("status") == "REMOTE_TASK_CLAIM_VERIFIED", "QA_CLAIM_NOT_ACKNOWLEDGED")
    write_once(path.with_suffix(".accepted.json"), encode(value))
    remote = read()
    require(remote and remote.get("ref") == ref and remote.get("object", {}).get("sha") == base,
            "QA_NEW_GLOBAL_CLAIM_NOT_READ_BACK")
    return value


def supervise(repo, requests, *, state_root, run=run_qa):
    """Consume a reviewed offline QA queue in the same execution opportunity.

    The queue grants no owner/token/provider authority. Each actual job still
    enters run_qa's native source/owner/claim gates. Persist the next intent
    before invoking it and require an attributable native child start.
    Restart reconciles terminal evidence through run_qa instead of relaunching.
    """
    validate_hp_machine()
    root = validate_state_root(state_root, repo)
    require(type(requests) is list and 0 < len(requests) <= 10, "QA_QUEUE_BOUND")
    ids = [request["task"] for request in requests]
    require(len(set(ids)) == len(ids), "QA_SUCCESSOR_MUST_BE_DISTINCT")
    # A queue intent is evidence, not permission to mutate a source checkout.
    # Validate every nested operand before creating even the queue journal.
    for request in requests:
        validate_state_root(request["state_root"], repo)
        validate_scratch_parent(Path(request["scratch_parent"]), Path(repo), Path(request["state_root"]))
        validate_reviewed_source(Path(repo), request["task"], request["tests"],
            request["expected_source_sha256"], request.get("base", BASE))
    queue_sha = sha(encode(requests))
    folder = root / ("queue-" + queue_sha[:20])
    if not folder.exists():
        folder.mkdir()
        write_once(folder / "queue.json", encode(requests))
    require(read_record(folder / "queue.json") == requests, "QA_QUEUE_CHANGED")
    results = []
    for index, request in enumerate(requests):
        intent = folder / (str(index) + ".dispatch.json")
        if not intent.exists():
            write_once(intent, encode({"task": request["task"], "request_sha256": sha(encode(request)),
                "previous": ids[index - 1] if index else None, "status": "DISPATCH_PENDING_OR_UNCERTAIN_NO_REPLAY"}))
        try:
            result = run(repo=repo, **request)
            job = Path(request["state_root"]) / request["task"]
            starts = [read_record(job / name / "start.json") for name in result["processes"]]
            require(starts and all(item.get("pid", 0) > 0 and item.get("creation_100ns", 0) > 0 for item in starts),
                    "QA_DISPATCH_START_NOT_VERIFIED: " + result.get("reason", "original native evidence missing"))
            witness = {"task": request["task"], "result_sha256": sha(regular(job / "result.json").read_bytes()),
                       "status": result["status"], "reason": result.get("reason"), "actual_process_starts": starts}
            output = folder / (str(index) + ".accepted.json")
            if not output.exists():
                write_once(output, encode(witness))
            require(read_record(output) == witness, "QA_DISPATCH_WITNESS_CHANGED")
            results.append(witness)
            # A quarantined task does not consume the independent remaining queue.
        except (OSError, ValueError, KeyError, TypeError) as exc:
            witness = {"task": request["task"], "status": "HELD", "reason": str(exc), "started": False}
            output = folder / (str(index) + ".held.json")
            if not output.exists():
                write_once(output, encode(witness))
            results.append(witness)
    from .development_zeno_governor_v1 import observe
    governor = root / "qa-governor"
    governor.mkdir(exist_ok=True)
    observe(state_dir=governor, summary={"status": "OFFLINE_QA_QUEUE_OBSERVED", "provider_sends": 0,
            "student_publication_authorized": False}, main_sha=requests[0].get("base", BASE))
    summary = {"status": "HELD", "results": results,
               "reason": "REVIEWED_OFFLINE_QUEUE_EXHAUSTED_INDEPENDENT_INTEGRATION_OR_NEXT_OWNER_AUTHORIZATION_REQUIRED",
               "next_distinct_task_started": len(results) > 1 and "actual_process_starts" in results[-1],
               "academic_progress": False, "provider_calls": 0, "protected_merge": False}
    raw = encode(summary)
    path = folder / (sha(raw) + ".handoff.json")
    if not path.exists():
        write_once(path, raw)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--request-sha256", required=True)
    args = parser.parse_args(argv)
    raw = regular(args.request).read_bytes()
    require(sha(raw) == args.request_sha256, "QA_REVIEWED_REQUEST_PIN_MISMATCH")
    request = json.loads(raw)
    try:
        if "requests" in request:
            require(set(request) == {"requests", "state_root"}, "QA_QUEUE_REQUEST_SCHEMA")
            result = supervise(args.repo, **request)
        else:
            # A single QA worker still belongs to the outer supervisor. A
            # passing worker must leave a durable next-boundary hold when no
            # independently authorized successor was supplied.
            result = supervise(args.repo, [request], state_root=request["state_root"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"status": "HELD", "reason": type(exc).__name__ + ": " + str(exc),
                  "request_sha256": sha(raw), "actual_independent_start_verified": False,
                  "provider_calls": 0, "protected_merge": False, "owner_refreshed": False}
        root = regular(Path(request["state_root"]), directory=True)
        repo = args.repo.absolute()
        require(root != repo and repo not in root.parents and root not in repo.parents, "QA_HOLD_PATH_UNSAFE")
        body = encode(result)
        path = root / (sha(body) + ".held.json")
        if not path.exists():
            write_once(path, body)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASSED" else 2


if __name__ == "__main__":
    raise SystemExit(main())
