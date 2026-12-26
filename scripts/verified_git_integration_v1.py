"""Fail-closed, restart-safe verification -> local commit -> GitHub draft PR.

The host owner runs this under the native continuation lease. GitHub operations
are limited to attestation, fast-forward feature pushes and draft PR creation.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import ModuleType

EXPECTED_BRANCH = "work/yoga6-outcome-longhorizon-v8"
EXPECTED_URL = "https://github.com/tlyoon/MicroGen_AI_Web.git"
EXPECTED_REPO = "tlyoon/MicroGen_AI_Web"
BRANCH_PREFIX = "work/yoga6-outcome-longhorizon-v"
OID = re.compile(r"[a-f0-9]{40}\Z")
PR_URL = re.compile(r"https://github\.com/tlyoon/MicroGen_AI_Web/pull/([1-9][0-9]{0,6})\Z")
REGISTRY = "selenium_pipeline/recovery_registry_v1.json"
RECOVERY_KIND = "yoga6_dev_code_supervisor"
ADVANCED_RESERVATION = "YOGA6_V9_RESERVED_ROLLOVER_MAIN_ADVANCED"
REVIEW_BOUNDARY = "YOGA6_V10_DRAFT_AWAITING_PROTECTED_MERGE"
WINDOWS_CI_HANDOFF = "YOGA6_V12_WINDOWS_CI_HEAD_CHANGED_BEFORE_REVIEW"
SUCCESSOR_TASK_REPLAY = "YOGA6_V12_PROTECTED_BASE_MOVE_REQUALIFIES_SUCCESSOR"
DRAFT_RECONCILIATION = "YOGA6_V10_RESERVED_DRAFT_OPERATOR_TRANSITION"
UNUSED_SUCCESSOR_ADVANCED = "YOGA6_V11_UNUSED_SUCCESSOR_MAIN_ADVANCED"
EXTERNAL_SUCCESSOR_ADVANCED = "YOGA6_UNUSED_SUCCESSOR_EXTERNAL_PROTECTED_MAIN_ADVANCE"
EXTERNAL_SUCCESSOR_MECHANISM = "ATTEST_AND_JOURNAL_EXTERNAL_SUCCESSOR_FAST_FORWARD"
TESTED_SOURCE_DRIFT = "YOGA6_V11_TESTED_SOURCE_INVENTORY_DRIFT"
CI_RECOVERY = "YOGA6_V11_EXACT_HEAD_WINDOWS_CI_FAILURE"
CI_RECOVERY_MECHANISM = "RESERVE_ISOLATED_CI_REPAIR_AND_ATTEST_FAST_FORWARD"
CI_REGISTRY_SHA = "5b4eee8f9eebc91d1235bbad07cdcf727b0f31e4ddffd1a6c926ac66080ff54f"
CI_WORKFLOW = "microgen-reliability-tests.yml"
CI_WORKFLOW_NAME = "MicroGen reliability regressions"
CI_WORKFLOW_PATH = f".github/workflows/{CI_WORKFLOW}"
CI_JOBS = {"offline-regressions", "Full offline suite (Windows, Python 3.12)"}
MAX_CI_FOLLOWUPS = 2
OWNER_SID = "S-1-5-21-3136185603-1853341429-1595714501-1001"
PR700 = "https://github.com/tlyoon/MicroGen_AI_Web/pull/700"
PR700_ORIGINAL = "586e50bb696571db398b1bcfdf137bdd1bfb0b33b57d6f849c91abc91a323ba3"
# Canonical owner journal through the nine V12 refreshes preceding PR 732.
# Later refreshes may extend this checkpoint without rewriting its evidence.
PR700_V12_REFRESH_COUNT = 9
PR700_V12_JOURNAL = "7bb89ac2488e2bd0167d8840c977b2e86a6b47fd15346af00640feda4501ff79"
CLEAN_TRANSPORT = "YOGA6_V13_CLEAN_SOURCE_AFTER_PROTECTED_RECOVERY"
CLEAN_TRANSPORT_MECHANISM = "CERTIFY_FAILED_TRANSPORT_SOURCE_SETTLEMENT_AND_HOLD_UNAUTHORIZED_DISPATCH"
PR723_HEAD = "b8d882801e6974d8eafd5bba41dd95031d874637"
PR723_MERGE = "da975c0205cf75e692f5794ecb3743d6599d6eae"
PR723_BASE = "9c8b79bc0c8b939521bb718974cd078547d29133"
PR723_RUN = 47245306382
PR733_MERGE = "b0a2346750244cf83d16073be4e62aeac6f38527"
# Immutable owner journal through the externally admitted PRs 731–733.
PR733_OWNER_JOURNAL = "9303deccfd9240caeaaa576c9ca9a51620b8a94004be7914bce8432df73ec5a4"
RUN13_EVIDENCE = {
    "pr723_cutover_receipt.json": "8938c34f194c42058410c2411c196552343a79446fecc771a97a6a752935004a",
    "recovery_receipt.json": "602c935a01c6f2f82d0c509526aac722ad5579e0e5df9d6d894938e654028e84",
    "session13_uncommitted.patch": "a2a74676d03afa22799776992bb475a1cb1757594ab62e4cda6aaa41847c286f",
    "original_session_13/launch_receipt.txt": "d4396e1f71cd93eba60494d0b92e91c574fe75610281d8a8d1545be377af81dc",
    "original_session_13/codex_output.log": "d12d5451e5569b75ef2aa20e684c4e5eefbf165dd3a232c9d6cf976a06b05f69",
}
PR700_FIX_SHA = "75aeb9cdc2de869f567b0376326d422b624deb5cb12bbb19ad1a615746f3364f"
QA_JOB_SHA = "4f9cd41e2d4683abb84c3ea8b3140a9ea2e9fc18acf6231577ae5f44544287bc"
QA_RECOVERY = "YOGA6_V11_WINDOWS_QA_RECEIPT_INTERRUPTED"
QA_MECHANISM = "RECONCILE_NATIVE_WINDOWS_QA_AND_RESUME_EXACT_SOURCE"
QA_RETRY = {"TIMEOUT", "COMMAND_UNAVAILABLE", "EXECUTION_ERROR", "INTERRUPTED", "UNVERIFIED_OUTPUT"}
QA2_PINS = {
    "source_before_qa.txt": "2f94d53209df7e257ff0a647cc85b09329d1f8155d367971841978de4ed0c74c",
    "qa_attempt2_independent.log": "640f0ed8e488b09c0b501a6c1a9b7f9bf37590ce86c5d4f58e2decab2a4a830a",
    "qa_attempt2_receipt.txt": "f601b48507e92c421bc51234893f400a81927e7c0a6942804267381a7e16323a",
    "independent_qa.log": "a6095e2ff04ec6c0366f6bf424a50d2a87267ea87b2dd75e4f82d9e8cbb1d7f5",
    "terminal_owner_reconciliation.txt": "c77acee94c9458466cb430f3b318fc528d7bc55f68fa1bb3dbd0b89b48ec92bd",
}
QA_SUMMARY = re.compile(r"([1-9][0-9]*) passed(?:, [0-9]+ (?:skipped|xfailed|deselected|warnings))*"
                        r" in [0-9]+(?:\.[0-9]+)?s(?: \([0-9]+:[0-9]{2}:[0-9]{2}\))?")
WINDOWS_SOURCE_TESTS = (
    "test_development_academic_handoff_v6.py", "test_development_outcome_engine_v6.py",
    "test_development_outcome_router_v5.py", "test_development_yoga6_longhorizon_v7.py",
    "test_development_persistent_selenium_author_v1.py",
    "test_development_continuity_executor_v71.py", "test_development_continuity_daemon_v71.py",
)
PROOF_SOURCES = {
    "recovery_registry": "25faf12247b6dd4352b449804529f1440d7c444e540a2b23f67d63db9411c33a",
    "development_ci_gated_merge_v1": "48b1d0d3541295acc0ae7bf6817a63fababd94b5b5f869bb339ef30ef0426bdb",
    "development_pending_merge_restart_bridge_v1": "638a57e662880fc526015331612451cb48bfba13ddafd02a377bff623f16513d",
}
ALLOWED_PREFIXES = ("selenium_pipeline/", "tests/", "scripts/", "development_specs/")
ALLOWED_SUFFIXES = (".py", ".ps1", ".json", ".md", ".yaml", ".yml", ".toml", ".ini", ".cfg")
SHA = re.compile(r"[0-9a-f]{64}\Z")
PASSED = re.compile(r"(?m)^[1-9][0-9]* passed(?:, \d+ (?:skipped|deselected|xfailed|warnings))* in ")
PRIVATE = re.compile(
    rb"(?:-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----|"
    rb"gh[pousr]_[A-Za-z0-9]{30,}|"
    rb"sk-[A-Za-z0-9_-]{32,}|"
    rb"AIza[0-9A-Za-z_-]{35})"
)


class Held(Exception):
    pass


class LeaseBusy(Held):
    pass


class CIReadUnavailable(Held):
    pass


def require(value, message):
    if not value:
        raise Held(message)


def run(args, cwd, *, allow_failure=False, timeout=180):
    p = subprocess.run(list(map(str, args)), cwd=str(cwd), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=timeout,
                       stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    if p.returncode and not allow_failure:
        raise Held(f"Command failed (exit {p.returncode}): {args[0]} {args[1] if len(args)>1 else ''}: {p.stderr.strip()[:220]}")
    return p


def git(repo, *args, allow_failure=False):
    return run(("git", "-C", repo, *args), repo, allow_failure=allow_failure)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while b := f.read(1048576):
            h.update(b)
    return h.hexdigest()


def save(state_path, state):
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(state, indent=2, sort_keys=True) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=state_path.parent, prefix=".integration.",
                                     suffix=".tmp", delete=False) as temp:
        name = temp.name
        temp.write(payload)
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(name, state_path)


def load(path):
    if not path.exists():
        return {"version": 1, "records": []}
    state = json.loads(path.read_text(encoding="utf-8"))
    require(isinstance(state, dict) and state.get("version") == 1
            and isinstance(state.get("records"), list), "Invalid integration journal")
    return state


def now():
    return datetime.now(timezone.utc).isoformat()


def upstream(repo, branch):
    ref = "refs/heads/" + branch
    rows = git(repo, "ls-remote", "--refs", "github", ref).stdout.split()
    if not rows:
        return None
    require(len(rows) == 2 and OID.fullmatch(rows[0]) and rows[1] == ref,
            "Unexpected GitHub ref identity")
    return rows[0]


def ancestor(repo, old, new):
    return git(repo, "merge-base", "--is-ancestor", old, new, allow_failure=True).returncode == 0


def validate(repo, branch=EXPECTED_BRANCH, *, allow_merged=False):
    require(os.name == "nt" and os.environ.get("COMPUTERNAME", "").upper() == "YOGA6",
            "Verified integration requires physical Windows Yoga6 owner host")
    require(git(repo, "branch", "--show-current").stdout.strip() == branch,
            "Wrong or detached development branch")
    url = git(repo, "remote", "get-url", "github").stdout.strip()
    require(url == EXPECTED_URL, "Unapproved GitHub remote")
    owner = run(("gh", "api", "user", "--jq", ".login"), repo)
    require(owner.stdout.strip().lower() == "tlyoon", "Unexpected GitHub account identity")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(bool(re.fullmatch(r"[a-f0-9]{40}", head)), "Invalid Git HEAD")
    main = upstream(repo, "main")
    require(main and (allow_merged or ancestor(repo, main, head)),
            "Current protected main is unavailable or diverged from the development branch")
    index = git(repo, "ls-files", "-v").stdout.splitlines()
    require(not any(line[:1] in {"h", "s", "S"} for line in index),
            "Git index contains assume-unchanged or skip-worktree source flags")
    return head


def inventory(repo, *, allow_staged=False):
    raw = subprocess.run(("git", "-C", str(repo), "status", "--porcelain=v1", "-z",
                          "--untracked-files=all"), capture_output=True, check=True).stdout
    entries = raw.decode("utf-8", "surrogateescape").split("\0")
    if entries and entries[-1] == "":
        entries.pop()
    paths = {}
    for entry in entries:
        require(len(entry) >= 4 and entry[2] == " ", "Malformed Git status entry")
        status, name = entry[:2], entry[3:].replace("\\", "/")
        require("R" not in status and "C" not in status and "U" not in status,
                "Rename, copy, or unresolved merge requires human review")
        require(not name.startswith("/") and ".." not in name.split("/")
                and re.fullmatch(r"[A-Za-z0-9._/-]+", name)
                and name.startswith(ALLOWED_PREFIXES)
                and name.lower().endswith(ALLOWED_SUFFIXES)
                and not any(seg.startswith(".") for seg in name.split("/")),
                f"Unapproved modified path: {name}")
        require(status[:1] in {" ", "?", "M", "A", "D"} and status[1:] in {" ", "?", "M", "D"},
                f"Unsupported staged source change: {status} {name}")
        require(status[:1] in ({" ", "?", "M", "A", "D"} if allow_staged else {" ", "?"}), f"Unexpected pre-staged file: {name}")
        f = Path(repo, name)
        if f.exists():
            require(f.is_file() and not f.is_symlink(), f"Link or non-file source: {name}")
            content = f.read_bytes()
            require(not PRIVATE.search(content), f"Potential secret in modified path: {name}")
            paths[name] = sha(f)
        else:
            require(status[-1] == "D", f"Missing source file: {name}")
            paths[name] = None
    return dict(sorted(paths.items()))


def source_fingerprint(parent, files):
    payload = json.dumps({"parent": parent, "files": files}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def attest_test(path, expected):
    require(path.is_file() and SHA.fullmatch(expected), "Test evidence missing or invalid")
    require(sha(path) == expected, "Independent test SHA-256 changed")
    content = path.read_bytes()
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        # Native Windows PowerShell redirects stream output as UTF-16 with a BOM.
        # Keep the exact original bytes sealed by the SHA-256 check above.
        raw = content.decode("utf-16", errors="strict")
    else:
        # No heuristic conversion: unknown/broken encoding is an admission hold.
        raw = content.decode("utf-8-sig", errors="strict")
    require("\x00" not in raw, "Independent test log contains undecodable or null source")
    require(PASSED.search(raw) is not None and re.search(r"\d+ failed", raw) is None,
            "Independent regression does not attest passing outcome")


def qa_summary(path):
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    lines = raw.decode(encoding).strip().splitlines()
    if not lines or not QA_SUMMARY.fullmatch(lines[-1]):
        return None
    if any(re.search(r"\b[1-9][0-9]* (?:failed|errors?|xpassed)\b", line, re.I) for line in lines):
        return None
    return lines[-1]


def qa_deadline(test_count):
    # Budget for the slow physical Windows suite, including native fixtures.
    return min(5400, 300 + 180 * test_count)


def qa_source(repo):
    rows = git(repo, "ls-files", "-v", "-z").stdout.split("\0")
    require(not any(row[:1] in {"h", "s", "S"} for row in rows), "Hidden QA source index flags")
    ignored = git(repo, "ls-files", "--ignored", "--others", "--exclude-standard", "-z").stdout.split("\0")
    require(not any(Path(p).suffix.lower() in {".py", ".ps1", ".ini", ".toml", ".cfg", ".pth", ".pyd"}
                    for p in ignored), "Ignored executable or test configuration in QA checkout")
    changed = inventory(repo)
    paths = {row[2:] for row in rows if row} | set(changed)
    files = {}
    for name in sorted(paths):
        path = repo / name
        require(path.resolve().is_relative_to(repo) and not path.is_symlink(),
                f"Linked or out-of-tree QA source: {name}")
        files[name] = sha(path) if path.is_file() else None
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    return {"head": head, "branch": git(repo, "branch", "--show-current").stdout.strip(),
            "manifest_sha256": evidence_hash(files), "fingerprint": source_fingerprint(head, changed)}


def qa_plan(repo, root, tests, scope, expected_fingerprint=""):
    require(tests and all(re.fullmatch(r"tests/[A-Za-z0-9_]+\.py", name)
                          and (repo / name).is_file() for name in tests)
            and len(tests) == len(set(tests)), "Required Windows regression is missing or invalid")
    source = qa_source(repo)
    require(not expected_fingerprint or source["fingerprint"] == expected_fingerprint,
            "Exact QA source differs from its integration reservation")
    plan = {"version": 1, "repo": str(repo), "source": source, "scope": scope, "tests": list(tests),
            "python": sys.executable, "python_sha256": sha(sys.executable), "deadline": qa_deadline(len(tests))}
    token = evidence_hash(plan)
    return {**plan, "directory": str(root / ("q" + token[:20])), "token": token}


def qa_reservation(plan, attempt):
    return {"plan": plan, "attempt": attempt, "utc": now()}


def qa_append(path, payload):
    # Publish complete bytes atomically, with no overwrite even if another
    # writer reaches this path. Abandoned staging files carry no authority.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as staging:
        name = Path(staging.name)
        staging.write((json.dumps(payload, sort_keys=True, indent=2) + "\n").encode("utf-8"))
        staging.flush()
        os.fsync(staging.fileno())
    try:
        os.link(name, path)
    finally:
        name.unlink()


def qa_read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def qa_execute(repo, reservation, log):
    plan = reservation["plan"]
    package = Path(__file__).resolve().parent
    helper = package / "development_windows_job_v1.py"
    if not helper.is_file() and package.name == "scripts":
        helper = package.parent / "selenium_pipeline" / helper.name
    source = helper.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(source).hexdigest() == QA_JOB_SHA, "Owner-pinned Windows Job helper changed")
    spec = importlib.util.spec_from_loader("qa_windows_job", loader=None)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source, str(helper), "exec"), module.__dict__)
    directory = Path(log.name).parent
    cmd = [plan["python"], "-B", "-E", "-s", "-u", "-X", "utf8",
           "-X", f"pycache_prefix={directory / 'pycache'}", "-m", "pytest", "-q",
           "-o", "addopts=", "--color=no", "--disable-plugin-autoload", "-p", "no:cacheprovider",
           "--basetemp", str(directory / "tmp"), *plan["tests"]]
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith("PYTEST_")}

    def heartbeat(pid):
        save(directory / "heartbeat.json", {"utc": now(), "pid": pid, "attempt": reservation["attempt"],
                                            "token": plan["token"], "log_bytes": os.fstat(log.fileno()).st_size})

    return module.run(cmd, cwd=repo, env=env, stdout=log, stderr=subprocess.STDOUT,
                      timeout=plan["deadline"], heartbeat=heartbeat)


def qa_finalize(repo, reservation, native, log):
    plan = reservation["plan"]
    status, summary = native["status"], None
    if status == "EXITED":
        code = native["exit"]
        status = {1: "PYTEST_FAILED", 2: "INTERRUPTED", 5: "NO_TESTS_COLLECTED"}.get(code, "EXECUTION_ERROR")
        if code == 1 and re.search(rb"(?m)^[^\r\n]+: No module named pytest\r?$", log.read_bytes()):
            status = "COMMAND_UNAVAILABLE"
        if code == 0:
            try:
                summary = qa_summary(log)
            except UnicodeError:
                pass
            status = "PASSED" if summary else "UNVERIFIED_OUTPUT"
    try:
        source_ok = qa_source(repo) == plan["source"] and sha(plan["python"]) == plan["python_sha256"]
    except (OSError, subprocess.SubprocessError, Held):
        source_ok = False
    if not source_ok:
        status = "SOURCE_DRIFT"
    return {**native, "status": status, "attempt": reservation["attempt"], "token": plan["token"],
            "test_log": str(log), "summary": summary, "finished_utc": now()}


def qa_attempt(repo, plan, directory, attempt):
    reserved, witness, terminal, log = (directory / name for name in
                                         ("reservation.json", "native.json", "result.json", "pytest.log"))
    if reserved.is_file():
        reservation = qa_read(reserved)
        require(reservation["plan"] == plan and reservation["attempt"] == attempt,
                "Original QA attempt reservation changed")
    else:
        require(not any(p.exists() for p in (witness, terminal, log)), "QA evidence lacks its original reservation")
        if qa_source(repo) != plan["source"] or sha(plan["python"]) != plan["python_sha256"]:
            return {"status": "SOURCE_DRIFT", "token": plan["token"], "attempt": attempt}
        reservation = qa_reservation(plan, attempt)
        qa_append(reserved, reservation)
        # Only the lease holder that published this reservation can start pytest.
        # The Windows Job Object kills its tree if the writer is terminated.
        status, exit_code, detail = "EXITED", None, None
        with log.open("xb") as output:
            try:
                exit_code = qa_execute(repo, reservation, output)
                require(type(exit_code) is int, "Non-integer pytest exit status")
            except subprocess.TimeoutExpired:
                status = "TIMEOUT"
            except FileNotFoundError as exc:
                status, detail = "COMMAND_UNAVAILABLE", type(exc).__name__
            except (OSError, RuntimeError, Held) as exc:
                status, detail = "EXECUTION_ERROR", str(exc)[:320]
            output.flush()
            os.fsync(output.fileno())
        qa_append(witness, {"reservation_sha256": sha(reserved), "status": status,
                            "exit": exit_code, "detail": detail, "test_sha": sha(log)})
    if not witness.is_file():
        # Output without the native exit witness is never a passing receipt.
        qa_append(witness, {"reservation_sha256": sha(reserved), "status": "INTERRUPTED",
                            "exit": None, "detail": None, "test_sha": sha(log) if log.is_file() else None})
    native = qa_read(witness)
    require(native["reservation_sha256"] == sha(reserved)
            and native["test_sha"] == (sha(log) if log.is_file() else None), "QA exit or log provenance changed")
    pin = sha(witness)
    if terminal.is_file():
        result = qa_read(terminal)
        require(result["witness_sha256"] == pin and result["token"] == plan["token"]
                and result["attempt"] == attempt and result["test_sha"] == native["test_sha"]
                and result["exit"] == native["exit"],
                "Committed QA receipt changed")
        if result["status"] == "PASSED":
            require(native["status"] == "EXITED" and type(native["exit"]) is int and native["exit"] == 0
                    and result["summary"] and result["summary"] == qa_summary(log), "Invalid committed QA pass")
            if qa_source(repo) != plan["source"] or sha(plan["python"]) != plan["python_sha256"]:
                return {"status": "SOURCE_DRIFT", "token": plan["token"], "attempt": attempt}
        return result
    result = {**qa_finalize(repo, reservation, native, log), "witness_sha256": pin}
    qa_append(terminal, result)
    return result


def qa_run(repo, plan):
    directory = Path(plan["directory"])
    require(plan["repo"] == str(repo) and plan["token"] == evidence_hash(
        {k: v for k, v in plan.items() if k not in {"token", "directory"}})
        and directory.name == "q" + plan["token"][:20], "QA plan identity changed")
    try:
        with journal_lease(directory / "job.json"):
            for attempt in (1, 2):
                result = qa_attempt(repo, plan, directory / str(attempt), attempt)
                if result["status"] not in QA_RETRY:
                    break
            return result
    except LeaseBusy:
        return {"status": "ACTIVE", "token": plan["token"]}


def reconcile_owner_qa2(evidence, destination):
    """Import only the externally attested QA2 bytes, without admitting current source."""
    require(all((evidence / name).is_file() and sha(evidence / name) == pin
                for name, pin in QA2_PINS.items()), "Original owner QA2 evidence changed or unavailable")
    log = evidence / "qa_attempt2_independent.log"
    summary = qa_summary(log)
    require(summary == "195 passed, 87 skipped in 1455.25s (0:24:15)", "Original QA2 terminal output changed")
    body = {"version": 1, "status": "OWNER_ATTESTED_PYTEST_PASS", "session": 13, "attempt": 2,
            "head": "d493cccb6331263e186c269823b828c858793c8f", "host": "YOGA6",
            "test_exit": None, "scheduler_exit": 1, "summary": summary, "pins": QA2_PINS,
            "github_admission": False, "test_finished_local": "2026-12-03T15:23:13+08:00"}
    with journal_lease(destination):
        if destination.is_file():
            require(qa_read(destination) == body, "Existing QA2 attestation has different provenance")
        else:
            qa_append(destination, body)
    return body


def original_commit_message(record):
    return (f"Integrate independently tested Yoga6 V7 work ({record['fingerprint'][:12]})\n\n"
            f"Microgen-Source-Fingerprint: {record['fingerprint']}\n"
            f"Microgen-Test-SHA256: {record['test_sha']}\n"
            f"Microgen-Predecessor: {record['parent']}\n")


def record_commit(repo, record, persist, *, commit_message=original_commit_message, verify_tree=None):
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    attest_test(Path(record["test_log"]), record["test_sha"])
    if head != record["parent"]:
        parents = git(repo, "rev-list", "--parents", "-n", "1", head).stdout.split()
        msg = git(repo, "log", "-1", "--format=%B").stdout
        require(parents == [head, record["parent"]]
                and msg.strip() == commit_message(record).strip()
                and not inventory(repo), "Interrupted commit cannot be safely reconciled")
        tree = git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        if record["phase"] == "INDEXED":
            require(tree == record["tree"], "Interrupted commit differs from the original tested Git tree")
        else:
            # Older PREPARED journals have no sealed index tree. Recheck every
            # original path and raw file pin before adopting the existing commit.
            changes = git(repo, "diff", "--name-only", "-z", record["parent"], head).stdout.split("\0")
            require(set(changes) - {""} == set(record["files"]),
                    "Legacy interrupted commit differs from the original tested Git tree paths")
            for name, digest in record["files"].items():
                file = repo / name
                require((sha(file) if file.is_file() else None) == digest,
                        "Legacy interrupted commit differs from the original tested Git tree bytes")
            record["tree"] = tree
        if verify_tree:
            verify_tree(tree)
        return head
    require(inventory(repo, allow_staged=True) == record["files"], "Source files changed since test reservation")
    require(git(repo, "diff", "--check", allow_failure=True).returncode == 0,
            "Unstaged whitespace errors")
    names = list(record["files"])
    require(names, "Cannot create empty verified code integration commit")
    git(repo, "add", "--", *names)
    staged = set(git(repo, "diff", "--cached", "--name-only", "-z").stdout.split("\0")) - {""}
    require(staged == set(names), "Staged paths differ from verified source inventory")
    require(git(repo, "diff", "--cached", "--check", allow_failure=True).returncode == 0,
            "Staged whitespace errors")
    tree = git(repo, "write-tree").stdout.strip()
    require(OID.fullmatch(tree), "Cannot seal staged Git tree")
    if verify_tree:
        verify_tree(tree)
    if record["phase"] == "INDEXED":
        require(tree == record["tree"], "Index no longer matches the original tested Git tree")
    else:
        record.update(phase="INDEXED", tree=tree)
        persist()
    # Pass commit message through stdin explicitly; do not interpolate shell commands.
    p = subprocess.run(("git", "-C", str(repo), "-c",
                        "user.name=MicroGen Verified Integration", "-c",
                        "user.email=microgen-integration@users.noreply.github.com",
                        "commit", "-F", "-"), input=commit_message(record),
                       capture_output=True, text=True, timeout=180)
    require(p.returncode == 0, f"Git commit failed: {p.stderr.strip()[:220]}")
    new = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(git(repo, "rev-list", "--parents", "-n", "1", new).stdout.split() == [new, record["parent"]]
            and git(repo, "rev-parse", "HEAD^{tree}").stdout.strip() == tree
            and git(repo, "log", "-1", "--format=%B").stdout.strip() == commit_message(record).strip()
            and not inventory(repo), "Post-commit source or tree mismatch")
    return new


def drafts(repo, branch):
    return json.loads(run(("gh", "pr", "list", "--repo", EXPECTED_REPO, "--limit", "2",
                           "--state", "all", "--head", branch,
                           "--json", "number,url,isDraft,state,baseRefName,headRefName,headRefOid,isCrossRepository"),
                          repo).stdout)


def remote_and_pr(repo, record, persist):
    branch = record.get("branch", EXPECTED_BRANCH)
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(head == record["commit"] and not inventory(repo),
            "Committed source is no longer identical to integration receipt")
    before = upstream(repo, branch)
    reserved = record["phase"] == "PR_CREATE_RESERVED"
    if reserved:
        registry, _ = _trusted_package_import(repo)
        require(registry.lookup_mechanism(RECOVERY_KIND, DRAFT_RECONCILIATION)
                == "RECONCILE_RESERVED_DRAFT_BEFORE_FEATURE_PUSH",
                "Draft reconciliation is absent from the trusted registry")
        prs = drafts(repo, branch)
        require(prs,
                "Original draft creation has an uncertain outcome; reconcile on GitHub")
    else:
        require(before in {record["remote_before"], head},
                "Feature branch advanced outside this verified integration journal")
        if before != head:
            require(record["phase"] == "COMMITTED", "Previously pushed feature ref no longer matches the receipt")
            git(repo, "push", "--porcelain", "github", f"{head}:refs/heads/{branch}")
        before = upstream(repo, branch)
        require(before == head, "GitHub did not confirm pushed commit SHA")
        if record["phase"] == "COMMITTED":
            record["phase"] = "PUSHED"
            persist()
        prs = drafts(repo, branch)
        if not prs:
            record["phase"] = "PR_CREATE_RESERVED"
            persist()
            run(("gh", "pr", "create", "--repo", EXPECTED_REPO, "--draft",
                 "--head", branch, "--base", "main",
                 "--title", f"WIP: Yoga 6 V{branch.removeprefix(BRANCH_PREFIX)} verified integration",
                 "--body", "Source-pinned Windows-tested feature changes for protected review."), repo)
            prs = drafts(repo, branch)
            reserved = True
            before = upstream(repo, branch)
    require(len(prs) == 1, "Missing or ambiguous GitHub pull request")
    pr = prs[0]
    require(pr["baseRefName"] == "main" and pr["headRefName"] == branch and pr["headRefOid"] == head
            and pr["isCrossRepository"] is False and (number := PR_URL.fullmatch(pr["url"])) is not None
            and pr["number"] == int(number[1]), "Pull request identity differs from verified source")
    if reserved:
        require(pr["state"] != "CLOSED", "Original reserved pull request closed without merge")
    require((pr["state"] == "OPEN" and before == head and (reserved or pr["isDraft"] is True))
            or (reserved and pr["state"] == "MERGED" and pr["isDraft"] is False and before in {None, head}),
            "Pull request cannot be reconciled with the original reservation")
    record["pr"] = pr["url"]
    record["phase"] = "COMPLETE"
    record["completed_utc"] = now()


def resume(repo, state_path, state):
    if not state["records"] or state["records"][-1]["phase"] == "COMPLETE":
        return None
    r = state["records"][-1]
    validate(repo, r.get("branch", EXPECTED_BRANCH), allow_merged=(r["phase"] == "PR_CREATE_RESERVED"))
    if r["phase"] in {"PREPARED", "INDEXED"}:
        r["commit"] = record_commit(repo, r, lambda: save(state_path, state))
        r["phase"] = "COMMITTED"
        save(state_path, state)
    if r["phase"] in {"COMMITTED", "PUSHED", "PR_CREATE_RESERVED"}:
        remote_and_pr(repo, r, lambda: save(state_path, state))
        save(state_path, state)
    require(r["phase"] == "COMPLETE", "Integration not settled")
    return r


def active_branch(state):
    branch = EXPECTED_BRANCH
    for number, row in enumerate(state.get("rollovers", []), 9):
        target = BRANCH_PREFIX + str(number)
        require(row["from"] == branch and row["to"] == target and number <= 999
                and row["phase"] in {"RESERVED", "COMPLETE"},
                "Invalid successor branch history")
        if row["phase"] == "RESERVED":
            require(row is state["rollovers"][-1], "Unsettled successor before later rollovers")
        else:
            branch = target
    return branch


def github_read(repo, endpoint):
    try:
        result = run(("gh", "api", "--hostname", "github.com", "--method", "GET",
                      f"repos/{EXPECTED_REPO}/{endpoint}"), repo, allow_failure=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CIReadUnavailable("GitHub read unavailable") from exc
    if result.returncode:
        raise CIReadUnavailable(f"GitHub read unavailable (gh exit {result.returncode})")
    return json.loads(result.stdout)


def evidence_hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode("ascii")).hexdigest()


def verify_ci_owner(repo):
    require(os.name == "nt" and os.environ.get("COMPUTERNAME", "") == "YOGA6",
            "CI recovery requires physical Windows Yoga6")
    identity = run(("whoami.exe", "/user", "/fo", "csv", "/nh"), repo).stdout
    require(re.findall(r'"(S-[0-9-]+)"', identity) == [OWNER_SID],
            "CI recovery requires the exact Yoga6 owner SID")
    require(git(repo, "remote", "get-url", "--push", "--all", "github").stdout.splitlines()
            == [EXPECTED_URL], "CI recovery GitHub push URL changed")


def review_pull(repo, record):
    match = PR_URL.fullmatch(record["pr"])
    require(match, "No original verified PR identity")
    number = int(match[1])
    pull = github_read(repo, f"pulls/{number}")
    branch = record.get("branch", EXPECTED_BRANCH)
    require(pull["number"] == number and pull["head"]["ref"] == branch
            and pull["head"]["repo"]["full_name"] == EXPECTED_REPO
            and pull["base"]["ref"] == "main" and pull["base"]["repo"]["full_name"] == EXPECTED_REPO,
            "Original PR branch or repository changed")
    return pull


def protected_base(repo, pull):
    main = github_read(repo, "branches/main")
    expected = main["commit"]["sha"]
    require(OID.fullmatch(expected) and pull["base"]["ref"] == "main"
            and main["name"] == "main" and main["protected"] is True
            and expected == upstream(repo, "main"), "Exact protected PR base unavailable")
    return expected


def verify_main_protection(repo):
    policy = github_read(repo, "branches/main/protection")
    checks = policy.get("required_status_checks") or {}
    contexts = checks.get("contexts")
    require(checks.get("strict") is True and isinstance(contexts, list) and CI_JOBS <= set(contexts)
            and (policy.get("enforce_admins") or {}).get("enabled") is True
            and (policy.get("required_linear_history") or {}).get("enabled") is True
            and (policy.get("allow_force_pushes") or {}).get("enabled") is False
            and (policy.get("allow_deletions") or {}).get("enabled") is False,
            "Protected main no longer enforces the mandatory Windows CI policy")


def _positive(value):
    return type(value) is int and value > 0


def _github_time(value):
    require(isinstance(value, str) and value.endswith("Z"), "Missing GitHub UTC timestamp")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def windows_ci(repo, pull):
    """Read the latest uniquely attributable attempt without authorizing a merge."""
    sha = pull["head"]["sha"]
    branch = pull["head"]["ref"]
    require(OID.fullmatch(sha), "Invalid GitHub PR HEAD")
    workflow = github_read(repo, f"actions/workflows/{CI_WORKFLOW}")
    workflow_id = workflow["id"]
    require(_positive(workflow_id) and workflow["path"] == CI_WORKFLOW_PATH
            and workflow["name"] == CI_WORKFLOW_NAME and workflow["state"] == "active",
            "Active Windows CI workflow identity changed")
    listing = github_read(repo, f"actions/runs?head_sha={sha}&event=pull_request&per_page=100")
    runs = listing["workflow_runs"]
    require(isinstance(runs, list) and type(listing["total_count"]) is int
            and len(runs) == listing["total_count"] < 100, "Incomplete exact-head CI run inventory")
    matching = [row for row in runs if row.get("workflow_id") == workflow_id
                and row.get("head_sha") == sha and row.get("head_branch") == branch
                and row.get("event") == "pull_request"]
    if not matching:
        return {"status": "CI_EVIDENCE_UNAVAILABLE"}
    require(all(_positive(row.get("id")) and _positive(row.get("run_attempt")) for row in matching)
            and len({row["id"] for row in matching}) == len(matching), "Ambiguous exact-head CI run IDs")
    latest = max(matching, key=lambda row: (_github_time(row["created_at"]), row["id"]))
    run_id, attempt = latest["id"], latest["run_attempt"]
    # The list is a discovery result. Re-read the authoritative run and require
    # the same attempt and outcome before trusting any attempt-specific jobs.
    live = github_read(repo, f"actions/runs/{run_id}")
    fields = ("id", "run_attempt", "workflow_id", "name", "path", "head_sha", "head_branch",
              "event", "created_at", "status", "conclusion")
    require(all(live[key] == latest[key] for key in fields)
            and live["path"] == CI_WORKFLOW_PATH and live["name"] == CI_WORKFLOW_NAME
            and live["repository"]["full_name"] == EXPECTED_REPO
            and live["head_repository"]["full_name"] == EXPECTED_REPO
            and _github_time(live["created_at"]) >= _github_time(pull["created_at"]),
            "Windows CI run changed or has foreign provenance")
    links = live["pull_requests"]
    require(isinstance(links, list) and len(links) == 1 and links[0]["number"] == pull["number"]
            and links[0]["head"]["sha"] == sha and links[0]["head"]["ref"] == branch
            and links[0]["base"]["ref"] == "main" and OID.fullmatch(links[0]["base"]["sha"])
            and links[0]["head"]["repo"]["id"] == live["head_repository"]["id"]
            and links[0]["base"]["repo"]["id"] == live["repository"]["id"]
            and (pull["head"]["repo"].get("id") in (None, live["head_repository"]["id"]))
            and (pull["base"]["repo"].get("id") in (None, live["repository"]["id"])),
            "Windows CI run is not attributable to the original PR")
    if live["status"] in {"queued", "in_progress", "pending", "waiting", "requested"}:
        require(live["conclusion"] is None, "Pending Windows CI has conflicting conclusion")
        return {"status": "AWAITING_PROTECTED_CI"}
    require(live["status"] == "completed", "Unclassified Windows CI run status")
    if live["conclusion"] not in {"failure", "success"}:
        return {"status": "CI_EVIDENCE_UNAVAILABLE"}
    listing = github_read(repo, f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
    jobs = listing["jobs"]
    require(isinstance(jobs, list) and type(listing["total_count"]) is int
            and len(jobs) == listing["total_count"] == len(CI_JOBS), "Incomplete required CI jobs")
    require({j["name"] for j in jobs} == CI_JOBS and len({j["id"] for j in jobs}) == len(jobs)
            and all(_positive(j["id"]) and j["run_id"] == run_id and j.get("run_attempt", attempt) == attempt
                    and j["head_sha"] == sha and j["workflow_name"] == CI_WORKFLOW_NAME
                    and j["status"] == "completed" and j["conclusion"] in {"success", "failure"}
                    for j in jobs), "Forged, incomplete or mismatched exact-head Windows CI job")
    failed = any(j["conclusion"] == "failure" for j in jobs)
    require(failed == (live["conclusion"] == "failure"), "Windows CI run and job conclusions disagree")
    final = github_read(repo, f"actions/runs/{run_id}")
    require(all(final[key] == live[key] for key in fields) and final["pull_requests"] == links,
            "Windows CI attempt changed while its jobs were being verified")
    if not failed:
        return {"status": "AWAITING_PROTECTED_MERGE", "pr": pull["number"], "head": sha}
    return {"status": "CI_FAILED", "pr": pull["number"], "base": links[0]["base"]["sha"], "head": sha,
            "workflow": workflow_id, "run": run_id, "attempt": attempt,
            "jobs": {j["name"]: {"id": j["id"], "conclusion": j["conclusion"]} for j in jobs}}


def verify_tree_files(repo, base, tree, files):
    changes = git(repo, "diff", "--no-renames", "--name-only", "-z", base, tree).stdout.split("\0")
    require(set(changes) - {""} == set(files), "Git tree differs from tested source paths")
    for name, expected in files.items():
        if expected is None:
            require(git(repo, "cat-file", "-e", f"{tree}:{name}", allow_failure=True).returncode != 0,
                    "Deleted source exists in tested Git tree")
            continue
        row = git(repo, "ls-tree", tree, "--", name).stdout
        require(row.startswith(("100644 blob ", "100755 blob ")), "Tested source lacks a regular Git blob")
        blob = subprocess.run(("git", "-C", str(repo), "cat-file", "blob", f"{tree}:{name}"),
                              capture_output=True, check=True, timeout=180).stdout
        hashes = {hashlib.sha256(blob).hexdigest()}
        if b"\0" not in blob and b"\r\n" not in blob:
            hashes.add(hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest())
        require(expected in hashes, f"Tested source blob SHA-256 differs: {name}")


def attest_original(repo, original):
    require(original["phase"] == "COMPLETE" and PR_URL.fullmatch(original["pr"]),
            "Original COMPLETE draft receipt missing")
    legacy = original["pr"] == PR700
    if legacy:
        require(evidence_hash(original) == PR700_ORIGINAL, "Owner-pinned original PR 700 receipt changed")
    head, parent, tree = (original[key] for key in ("commit", "parent", "tree"))
    # The installed controller admitted this one owner-pinned legacy receipt
    # before the integrator computed its own source fingerprint. Its Git
    # trailers, original log, exact changed paths and blobs are still checked.
    require(all(OID.fullmatch(value) for value in (head, parent, tree))
            and git(repo, "rev-list", "--parents", "-n", "1", head).stdout.split() == [head, parent]
            and git(repo, "rev-parse", f"{head}^{{tree}}").stdout.strip() == tree
            and git(repo, "log", "-1", "--format=%B", head).stdout.strip()
            == original_commit_message(original).strip()
            and original["files"] and SHA.fullmatch(original["fingerprint"])
            and (legacy or source_fingerprint(parent, original["files"]) == original["fingerprint"]),
            "Original verified Git parent, tree, or source receipt changed")
    attest_test(Path(original["test_log"]), original["test_sha"])
    verify_tree_files(repo, parent, tree, original["files"])


def certify_merge(repo, pr_number, sha, feature, commit, tip, verify_ci, *, local_feature=True):
    parents = git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()
    require(len(parents) == 2 and (not local_feature or (ancestor(repo, parents[1], sha)
            and git(repo, "rev-parse", sha + "^{tree}").stdout
            == git(repo, "rev-parse", commit + "^{tree}").stdout)),
            "Protected squash merge differs from the exact verified feature tree")

    def fetch(endpoint):
        prefix = f"repos/{EXPECTED_REPO}/"
        require(endpoint.startswith(prefix), "CI attestation outside the registered repository")
        return github_read(repo, endpoint.removeprefix(prefix))

    return verify_ci(pr_number=pr_number, head_sha=sha, base_sha=parents[1],
                     merged_sha=commit, branch=feature, fetch=fetch, observed_main_sha=tip)


def certify_main_commit(repo, base, tip, verify_ci, *, parent=None, fetch_missing=True):
    pulls = github_read(repo, f"commits/{base}/pulls?per_page=100")
    require(isinstance(pulls, list) and len(pulls) < 100, "Incomplete protected main PR inventory")
    matches = [p for p in pulls if p.get("merge_commit_sha") == base and p.get("merged_at")]
    require(len(matches) == 1, "New protected main tip needs an attributable CI-certified merge")
    latest = matches[0]
    sha = latest["head"]["sha"]
    require(OID.fullmatch(sha) and _positive(latest["number"]), "New protected main PR identity is invalid")
    if parent is not None:
        pull = github_read(repo, f"pulls/{latest['number']}")
        require(pull["number"] == latest["number"] and pull["state"] == "closed"
                and pull["merged"] is True and pull["draft"] is False
                and pull["merge_commit_sha"] == base and pull["merged_at"] == latest["merged_at"]
                and pull["head"]["sha"] == sha and pull["head"]["ref"] == latest["head"]["ref"]
                and pull["head"]["repo"]["full_name"] == EXPECTED_REPO
                and pull["base"]["ref"] == "main" and pull["base"]["sha"] == parent
                and pull["base"]["repo"]["full_name"] == EXPECTED_REPO,
                "Protected main commit lacks its original exact-base PR")
    local_feature = git(repo, "cat-file", "-e", sha + "^{commit}", allow_failure=True).returncode == 0
    if not local_feature and fetch_missing:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "github", f"refs/pull/{latest['number']}/head")
        local_feature = True
    # The pinned CI verifier also compares the server's feature and squash
    # trees and original parent, allowing a read-only check without a fetch.
    options = {} if local_feature else {"local_feature": False}
    run = certify_merge(repo, latest["number"], sha, latest["head"]["ref"], base, tip, verify_ci, **options)
    return {"head": base, "pr": latest["number"], "feature_head": sha, "windows_run": run}


def certify_main_tip(repo, base, verify_ci):
    if git(repo, "cat-file", "-e", base + "^{commit}", allow_failure=True).returncode:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "github", "refs/heads/main")
    proof = certify_main_commit(repo, base, base, verify_ci)
    require(upstream(repo, "main") == base, "Protected main moved during exact Windows CI attestation")
    return proof


def merged_proof(repo, branch, record, verify_ci):
    url = PR_URL.fullmatch(record["pr"])
    require(url is not None, "Original verified draft PR URL is unavailable")
    number = int(url[1])
    head = record["commit"]
    pull = github_read(repo, f"pulls/{number}")
    require(pull["number"] == number and pull["head"]["ref"] == branch
            and pull["head"]["sha"] == head and pull["head"]["repo"]["full_name"] == EXPECTED_REPO
            and pull["base"]["ref"] == "main" and pull["base"]["repo"]["full_name"] == EXPECTED_REPO,
            "Original PR branch, head or repository changed")
    if pull["state"] == "open":
        return None
    merged = pull.get("merge_commit_sha")
    require(pull["state"] == "closed" and pull.get("merged") is True and pull.get("merged_at")
            and pull.get("draft") is False and isinstance(merged, str) and OID.fullmatch(merged),
            "Original PR closed without a verifiable protected merge")
    main = github_read(repo, "branches/main")
    base = upstream(repo, "main")
    require(base and main["name"] == "main" and main["protected"] is True
            and main["commit"]["sha"] == base, "Protected main identity changed during observation")
    if git(repo, "cat-file", "-e", base + "^{commit}", allow_failure=True).returncode:
        git(repo, "fetch", "--no-tags", "--no-write-fetch-head", "github", "refs/heads/main")
    require(ancestor(repo, merged, base), "Original PR merge is outside protected main")

    run_id = certify_merge(repo, number, head, branch, merged, base, verify_ci)
    proof = {"number": number, "head": head, "merge": merged, "base": base, "windows_run": run_id}
    if base != merged:
        proof["base_windows_run"] = certify_main_tip(repo, base, verify_ci)["windows_run"]
    require(upstream(repo, "main") == base, "Protected main moved during exact Windows CI attestation")
    return proof


def registry_successor(repo, original, target, load_registry):
    """Run the first successor check on the committed source, including original rule identities."""
    def snapshot(revision):
        rows = json.loads(git(repo, "show", f"{revision}:{REGISTRY}").stdout)["entries"]
        require(type(rows) is list and len(rows) == len({rule["id"] for rule in rows}),
                "Invalid recovery registry identity in committed source")
        return {rule["id"]: rule for rule in rows}

    before, current = snapshot(original), snapshot(target)
    require(before.items() <= current.items(), "Successor lost or changed an integrated recovery rule")
    working = repo / REGISTRY
    require({row["id"]: row for row in load_registry(working)["entries"]} == current,
            "Successor checkout registry differs from protected source")
    return {"task": "VERIFY_SUCCESSOR_RECOVERY_REGISTRY", "head": target,
            "original_rules": len(before), "verified_rules": len(current),
            "registry_sha256": sha(working), "controller_pid": os.getpid()}


def _trusted_package_import(repo):
    """Load the owner-pinned proof sources without a worktree import path or bytecode cache."""
    approved = {}
    for name, expected in PROOF_SOURCES.items():
        path = repo / "selenium_pipeline" / f"{name}.py"
        source = path.read_bytes().replace(b"\r\n", b"\n")
        require(hashlib.sha256(source).hexdigest() == expected, f"Proof module source pin changed: {name}")
        approved[name] = (path, source)

    namespace = "_yoga6_owner_pinned_proof"
    modules = {}
    try:
        for name, (path, source) in approved.items():
            module = ModuleType(f"{namespace}.{name}")
            module.__file__ = str(path)
            module.__package__ = namespace
            require(module.__name__ not in sys.modules, "Owner proof module namespace already occupied")
            modules[name] = sys.modules[module.__name__] = module
            exec(compile(source, str(path), "exec"), module.__dict__)
    finally:
        for module in modules.values():
            del sys.modules[module.__name__]
    return modules["recovery_registry"], modules["development_pending_merge_restart_bridge_v1"]


def unused_branch_base(repo, state, branch):
    main = upstream(repo, "main")
    rolls = state.get("rollovers", [])
    base = main
    if rolls:
        roll = rolls[-1]
        refreshes = roll.get("base_refreshes", [])
        settled = refreshes[-1] if refreshes else roll
        require(settled["phase"] == "COMPLETE", "Resume the reserved successor base refresh")
        base = settled["verified_task"]["head"]
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(main and head == base == main,
            "Exact protected main at the original branch base is required")
    require(upstream(repo, branch) is None and not drafts(repo, branch),
            "Unused successor already has a remote branch or pull request")
    return head


def successor_task(repo, roll, verified, registry):
    path = repo / REGISTRY
    require(sha(path) == verified["registry_sha256"]
            and registry.lookup_mechanism(RECOVERY_KIND, SUCCESSOR_TASK_REPLAY, path=path)
            == "ADMIT_ONE_AUTHOR_RESERVATION_PER_VERIFIED_SUCCESSOR",
            "Author successor task is absent from the attested recovery registry")
    proof = roll["proof"]
    # The protected base may advance before QA. The originating merge still
    # represents the same successor obligation and must keep its identity.
    identity = {"kind": "AUTHOR_AFTER_VERIFIED_ROLLOVER", "branch": roll["to"],
                "pr": proof["number"], "pr_head": proof["head"], "merge": proof["merge"]}
    return {**identity, "id": evidence_hash(identity), "base": verified["head"]}


def attest_v12_journal(state, roll):
    if roll["from"] == BRANCH_PREFIX + "11":
        refreshes = roll.get("base_refreshes", [])[:PR700_V12_REFRESH_COUNT]
        prefix = {**state, "rollovers": [*state["rollovers"][:-1], {**roll, "base_refreshes": refreshes}]}
        require(len(refreshes) == PR700_V12_REFRESH_COUNT and evidence_hash(prefix) == PR700_V12_JOURNAL,
                "Original Yoga6 V12 integration journal checkpoint changed")


def attest_clean_transport(repo, state_path, owner_root):
    """Read the certified source outcome without completing or replaying run 13."""
    archive = owner_root.parent / "Session13_FailedTransport_Recovery_20261204"
    evidence = {archive / name: digest for name, digest in RUN13_EVIDENCE.items()}
    for name in ("launch_receipt.txt", "codex_output.log"):
        evidence[owner_root / "auto_13" / name] = RUN13_EVIDENCE[f"original_session_13/{name}"]
    for path, digest in evidence.items():
        require(path.is_file() and not path.is_symlink() and sha(path) == digest,
                f"Original run 13 or PR723 archive evidence missing or changed: {path.name}")

    branch = BRANCH_PREFIX + "12"
    head = validate(repo, branch)
    require(not git(repo, "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all").stdout,
            "Run 13 settlement requires clean tracked and untracked source")
    state = load(state_path)
    require(active_branch(state) == branch and state.get("rollovers"),
            "Run 13 settlement requires the original V12 owner journal")
    roll = state["rollovers"][-1]
    refreshes = roll.get("base_refreshes")
    require(roll["phase"] == "COMPLETE" and roll["to"] == branch and isinstance(refreshes, list),
            "Original V12 rollover and guarded refresh journal are not complete")
    count = PR700_V12_REFRESH_COUNT + 1
    original = {**state, "rollovers": [*state["rollovers"][:-1],
                {**roll, "base_refreshes": refreshes[:count]}]}
    require(len(refreshes) >= count and evidence_hash(original) == PR733_OWNER_JOURNAL,
            "Original V12 journal through protected PR733 changed")
    require(all(row["phase"] == "COMPLETE" for row in refreshes[count:]),
            "Guarded owner refresh is still pending")
    latest = refreshes[-1]
    proof = [latest["proof"], *latest.get("advances", [])][-1]
    require(head == latest["verified_task"]["head"] == proof["base"]
            and ancestor(repo, PR723_MERGE, PR733_MERGE) and ancestor(repo, PR733_MERGE, head),
            "Owner source is outside the exact guarded protected successor ancestry")
    main = github_read(repo, "branches/main")
    require(main["name"] == "main" and main["protected"] is True and main["commit"]["sha"] == head,
            "Live protected main differs from the guarded owner source")
    verify_main_protection(repo)
    registry, bridge = _trusted_package_import(repo)
    policy = ci_registry_policy(registry)
    require(registry.lookup_mechanism(RECOVERY_KIND, CLEAN_TRANSPORT, path=policy) == CLEAN_TRANSPORT_MECHANISM,
            "Clean run 13 transport settlement is absent from the owner-pinned registry")
    verify_ci = bridge._verified_merged_ci
    recovery = certify_main_commit(repo, PR723_MERGE, head, verify_ci, parent=PR723_BASE, fetch_missing=False)
    require(recovery == {"head": PR723_MERGE, "pr": 723, "feature_head": PR723_HEAD,
                         "windows_run": PR723_RUN},
            "Original PR723 exact-head Windows CI run changed")
    # Reuse the protected squash verifier for every later first-parent commit.
    # An ancestor check alone admits direct pushes and unrelated feature commits.
    commits = git(repo, "rev-list", "--first-parent", "--reverse", f"{PR733_MERGE}..{head}").stdout.splitlines()
    parent = git(repo, "rev-parse", PR733_MERGE + "^").stdout.strip()
    for commit in [PR733_MERGE, *commits]:
        witness = certify_main_commit(repo, commit, head, verify_ci, parent=parent, fetch_missing=False)
        parent = commit
    require(parent == head and witness["windows_run"] == proof["base_windows_run"],
            "Current protected main lacks its journaled exact Windows CI")
    task = successor_task(repo, roll, latest["verified_task"], registry)
    require(upstream(repo, "main") == head and load(state_path) == state
            and git(repo, "rev-parse", "HEAD").stdout.strip() == head
            and git(repo, "branch", "--show-current").stdout.strip() == branch
            and not git(repo, "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all").stdout,
            "Protected main, original journal or owner source changed during settlement")
    return {"status": "CERTIFIED_RUN13_SOURCE_SETTLEMENT", "historical_launch": 13,
            "historical_model_exit": 1, "branch": branch, "main_sha": head,
            "recovery_pr": 723, "recovery_merge": PR723_MERGE, "recovery_windows_run": PR723_RUN,
            "main_windows_run": witness["windows_run"], "main_pr": witness["pr"],
            "main_pr_head": witness["feature_head"], "journal_sha256": evidence_hash(state),
            "archive_sha256": evidence_hash(RUN13_EVIDENCE),
            "historical_log_sha256": RUN13_EVIDENCE["original_session_13/codex_output.log"],
            "historical_receipt_sha256": RUN13_EVIDENCE["original_session_13/launch_receipt.txt"],
            "legacy_task_id": task["id"]}


def committed_registry_blob(repo, commit):
    return subprocess.check_output(("git", "-C", str(repo), "cat-file", "blob", f"{commit}:{REGISTRY}"),
                                   timeout=180)


def attest_external_successor(repo, settled, head, main, proof, verify_ci):
    previous = settled["verified_task"]["head"]
    prior = [settled["proof"], *settled.get("advances", [])][-1]
    require(settled["phase"] == "COMPLETE" and prior["base"] == previous
            and all(prior[key] == proof[key] for key in ("number", "head", "merge", "windows_run")),
            "Original successor base receipt changed")
    verify_main_protection(repo)
    require(ancestor(repo, previous, head) and ancestor(repo, head, main),
            "External successor HEAD is outside the protected main advance")

    # Re-attest the last journaled base and every intervening first-parent
    # commit. A direct push between two certified squash merges is evidence
    # of a gap even when both endpoints are ancestors of the live tip.
    commits = git(repo, "rev-list", "--first-parent", "--reverse", f"{previous}..{main}").stdout.splitlines()
    require(head in commits, "External successor HEAD is outside the protected main first-parent history")
    chain = []
    for commit in [previous, *commits]:
        parents = git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()
        require(len(parents) == 2 and parents[0] == commit
                and (not chain or parents[1] == chain[-1]["head"]),
                "External successor advance is not a linear protected squash history")
        witness = certify_main_commit(repo, commit, main, verify_ci, parent=parents[1])
        chain.append({**witness, "parent": parents[1]})
    require(chain[0]["windows_run"] == prior.get("base_windows_run", prior["windows_run"])
            and chain[-1]["windows_run"] == proof.get("base_windows_run", proof["windows_run"])
            and upstream(repo, "main") == main,
            "Protected main or its original Windows CI receipt changed during external admission")
    return {"head": head, "merges": chain}


def refresh_unused_successor(repo, state_path, state, roll):
    refreshes = roll.get("base_refreshes", [])
    pending = refreshes[-1] if refreshes and refreshes[-1]["phase"] == "RESERVED" else None
    completed = refreshes[:-1] if pending else refreshes
    settled = completed[-1] if completed else roll
    previous = settled["verified_task"]["head"]
    attest_v12_journal(state, roll)
    main = upstream(repo, "main")
    converged = os.environ.get("MICROGEN_YOGA6_RECONCILED_MAIN")
    require(converged is None or main == converged,
            "Protected main moved after the scheduler verified native convergence")
    if pending is None and main == previous:
        return None

    branch = roll["to"]
    require(state["records"], "Unused successor lost its original integration receipt")
    original = state["records"][-1]
    require(original["phase"] == "COMPLETE" and original.get("branch", EXPECTED_BRANCH) == roll["from"],
            "Unused successor lost its original integration receipt")
    require(not inventory(repo) and upstream(repo, branch) is None and not drafts(repo, branch),
            "Protected main refresh requires a clean unused successor")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    prior_proofs = [pending["proof"], *pending.get("advances", [])] if pending else []
    admitted = [previous, *(item["base"] for item in prior_proofs)]
    original_ref = f"refs/heads/{roll['from']}"
    require(git(repo, "rev-parse", original_ref).stdout.strip() == original["commit"],
            "Unused successor or its original branch left the journaled source")
    external = pending.get("external_admission") if pending else None
    external_head = external["head"] if external is not None else head
    reconcile = external is not None or head not in admitted
    if reconcile:
        require(main and (head == external_head or (head in admitted and ancestor(repo, external_head, head)))
                and ancestor(repo, previous, external_head),
                "External successor HEAD is outside the protected main advance")

    registry, bridge = _trusted_package_import(repo)
    require(registry.lookup_mechanism(RECOVERY_KIND, UNUSED_SUCCESSOR_ADVANCED)
            == "REFRESH_CLEAN_UNUSED_SUCCESSOR_FROM_CERTIFIED_MAIN",
            "Unused successor refresh is absent from the trusted registry")
    followups = ci_rows(state, original)
    effective = original
    if reconcile or followups:
        attest_original(repo, original)
    if followups:
        require(_ci_data(followups[-1], "COMPLETE"), "Original CI repair update is not settled")
        effective = {**original, "commit": verify_ci_commit(repo, followups[-1])}
    proof = merged_proof(repo, roll["from"], effective, bridge._verified_merged_ci)
    require(proof and all(proof[key] == roll["proof"][key] for key in ("number", "head", "merge"))
            and proof["base"] == main == upstream(repo, "main")
            and ancestor(repo, admitted[-1], proof["base"]),
            "Unused successor requires a verified protected main refresh")

    if reconcile:
        witness = attest_external_successor(repo, settled, external_head, main, proof,
                                            bridge._verified_merged_ci)
        # The external checkout can be behind the PR that registers this repair.
        # Bind the rule to the exact owner package and the certified target tree.
        policy = ci_registry_policy(registry)
        require(registry.lookup_mechanism(RECOVERY_KIND, EXTERNAL_SUCCESSOR_ADVANCED, path=policy)
                == EXTERNAL_SUCCESSOR_MECHANISM,
                "External successor admission is absent from the trusted registry")
        approved = next(row for row in registry.load_registry(policy)["entries"]
                        if row["signature"] == EXTERNAL_SUCCESSOR_ADVANCED and row["match_type"] == RECOVERY_KIND)
        target_rules = json.loads(committed_registry_blob(repo, main))["entries"]
        require([row for row in target_rules if row["id"] == approved["id"]
                 or (row["signature"], row["match_type"]) == (EXTERNAL_SUCCESSOR_ADVANCED, RECOVERY_KIND)]
                == [approved], "External successor admission is absent from certified main")

        settled_roll = {key: value for key, value in roll.items() if key != "base_refreshes"}
        if completed:
            settled_roll["base_refreshes"] = completed
        journal = {**state, "rollovers": [*state["rollovers"][:-1], settled_roll]}
        witness["journal_sha256"] = evidence_hash(journal)
        # Check the original registry receipt against the committed bytes, and
        # check the actual clean checkout before recording an admission.
        blob = committed_registry_blob(repo, previous)
        require(settled["verified_task"]["registry_sha256"] in {
            hashlib.sha256(blob).hexdigest(), hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest(),
        }, "Original successor registry receipt changed")
        registry_successor(repo, previous, head, registry.load_registry)
        require(external is None or (len(external["merges"]) >= 2 and external["merges"][-1]["head"] in admitted
                and external == {**witness, "merges": witness["merges"][:len(external["merges"])]}),
                "Reserved external successor evidence changed")
        require(git(repo, "branch", "--show-current").stdout.strip() == branch
                and git(repo, "rev-parse", "HEAD").stdout.strip() == head
                and git(repo, "rev-parse", original_ref).stdout.strip() == original["commit"]
                and not inventory(repo) and upstream(repo, "main") == main and load(state_path) == state,
                "External successor checkout changed during attestation")

    changed = False
    if pending is None:
        pending = {"phase": "RESERVED", "proof": proof, "reserved_utc": now()}
        roll.setdefault("base_refreshes", []).append(pending)
        changed = True
    elif proof["base"] != admitted[-1]:
        pending.setdefault("advances", []).append(proof)
        changed = True
    if reconcile and external is None:
        pending["external_admission"] = witness
        changed = True
    if changed:
        save(state_path, state)
    target = proof["base"]
    if head != target:
        git(repo, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", target)
    require(git(repo, "branch", "--show-current").stdout.strip() == branch
            and git(repo, "rev-parse", "HEAD").stdout.strip() == target
            and upstream(repo, "main") == target and not inventory(repo),
            "Refreshed successor no longer matches the protected checkout")
    if reconcile:
        require(git(repo, "rev-parse", original_ref).stdout.strip() == original["commit"]
                and load(state_path) == state, "External successor journal or original branch changed")
    result = registry_successor(repo, previous, target, registry.load_registry)
    task = successor_task(repo, roll, result, registry)
    pending.update(phase="COMPLETE", verified_task=result, completed_utc=now())
    save(state_path, state)
    return {"status": "SUCCESSOR_BASE_REFRESHED", "branch": branch, "base": target,
            "dispatched_task": result, "next_task": task}


def _ci_event(row, kind, data):
    previous = row["events"][-1]["sha"] if row["events"] else evidence_hash(row["reservation"])
    event = {"kind": kind, "data": data, "previous": previous, "utc": now()}
    row["events"].append({**event, "sha": evidence_hash(event)})


def ci_token(reservation):
    return evidence_hash({key: reservation[key] for key in ("original", "failure", "pr", "number")})


def ci_rows(state, original):
    history = state.get("ci_followups", [])
    original_prs = {record.get("pr") for record in state["records"] if record["phase"] == "COMPLETE"}
    require(all(row["reservation"]["pr"] in original_prs for row in history),
            "CI repair history lost its original COMPLETE record")
    rows = [row for row in history if row["reservation"]["pr"] == original["pr"]]
    head = original["commit"]
    require(len(rows) <= MAX_CI_FOLLOWUPS, "CI amendment limit exceeded in journal")
    for index, row in enumerate(rows, 1):
        reservation = row["reservation"]
        token = row["token"]
        require(token == ci_token(reservation) and reservation["original"] == evidence_hash(original)
                and reservation["number"] == index and reservation["failure"]["head"] == head,
                "CI follow-up reservation or original COMPLETE receipt was rewritten")
        previous, last = evidence_hash(reservation), None
        tests = 0
        for event in row["events"]:
            data = {key: value for key, value in event.items() if key != "sha"}
            kind = event["kind"]
            transitions = {
                None: {"SYNC_RESERVED", "TEST_RESERVED"}, "SYNC_RESERVED": {"SYNCED"},
                "SYNCED": {"TEST_RESERVED"}, "TEST_FAILED": {"TEST_RESERVED"},
                "TEST_RESERVED": {"TEST_FAILED", "TEST_PASSED"}, "TEST_PASSED": {"INDEXED"},
                "INDEXED": {"COMMITTED"}, "COMMITTED": {"PUSH_RESERVED"},
                "PUSH_RESERVED": {"COMPLETE"},
            }
            allowed = transitions.get(last, set())
            if last not in {"PUSH_RESERVED", "COMPLETE", "SUPERSEDED"}:
                allowed = allowed | {"SUPERSEDED"}
            require(event["sha"] == evidence_hash(data) and event["previous"] == previous
                    and kind in allowed, "CI follow-up event chain changed")
            tests += kind == "TEST_RESERVED"
            previous, last = event["sha"], kind
        require(tests <= 2 and (index == len(rows) or last in {"COMPLETE", "SUPERSEDED"}),
                "CI follow-up history has overlapping or unbounded attempts")
        if last == "COMPLETE":
            head = _ci_data(row, "COMMITTED")["commit"]
    return rows


def _ci_data(row, kind):
    return next((event["data"] for event in reversed(row["events"]) if event["kind"] == kind), None)


def ci_commit_message(candidate):
    return (f"Repair verified Yoga6 Windows CI ({candidate['token'][:12]})\n\n"
            f"Microgen-CI-Reservation: {candidate['token']}\n"
            f"Microgen-Source-Fingerprint: {candidate['fingerprint']}\n"
            f"Microgen-Test-SHA256: {candidate['test_sha']}\n"
            f"Microgen-Predecessor: {candidate['parent']}\n")


def ci_tree(repo, record, tree):
    verify_tree_files(repo, record["parent"], tree, record["files"])
    old, updated = (subprocess.check_output(("git", "-C", str(repo), "cat-file", "blob", f"{rev}:{REGISTRY}"),
                                            timeout=180) for rev in (record["parent"], tree))
    before, after = json.loads(old)["entries"], json.loads(updated)["entries"]
    closing = re.search(rb"(?:\r?\n)  \](?:\r?\n)\}(?:\r?\n)?\Z", old)
    require(before == after[:len(before)] and len({r["id"] for r in after}) == len(after)
            and closing and updated.startswith(old[:closing.start()]),
            "CI fix must retain the original append-only recovery registry")


def ci_candidate(row):
    source = _ci_data(row, "TEST_RESERVED")
    passing = _ci_data(row, "TEST_PASSED")
    require(passing and passing["exit"] == 0, "CI repair has no independently passing test receipt")
    if "qa" in source:
        plan = source["qa"]
        attempt = passing["attempt"]
        directory = Path(plan["directory"]) / str(attempt)
        require(attempt in (1, 2) and passing["token"] == plan["token"]
                and passing["test_log"] == str(directory / "pytest.log")
                and qa_read(directory / "result.json") == passing
                and sha(directory / "native.json") == passing["witness_sha256"]
                and qa_summary(directory / "pytest.log") == passing["summary"],
                "CI source no longer has its original native QA receipt")
    return {**source, **passing, "token": row["token"], "parent": ci_test_parent(row)}


def ci_test_parent(row):
    sync = _ci_data(row, "SYNCED")
    return sync["commit"] if sync else row["reservation"]["failure"]["head"]


def sync_message(row):
    return f"Bring certified protected main into Yoga6 CI repair\n\nMicrogen-CI-Reservation: {row['token']}\n"


def verify_ci_sync(repo, row, commit):
    base = row["reservation"]["protected_main"]["head"]
    original = row["reservation"]["failure"]["head"]
    tree = _ci_data(row, "SYNC_RESERVED")["tree"]
    require(git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split() == [commit, original, base]
            and git(repo, "rev-parse", f"{commit}^{{tree}}").stdout.strip() == tree
            and git(repo, "log", "-1", "--format=%B", commit).stdout.strip() == sync_message(row).strip(),
            "CI repair protected-base sync differs from its reserved parents or tree")


def verify_ci_commit(repo, row):
    candidate = ci_candidate(row)
    commit = _ci_data(row, "COMMITTED")["commit"]
    tree = _ci_data(row, "INDEXED")["tree"]
    if _ci_data(row, "SYNCED"):
        verify_ci_sync(repo, row, candidate["parent"])
    require(git(repo, "rev-list", "--parents", "-n", "1", commit).stdout.split()
            == [commit, candidate["parent"]]
            and git(repo, "rev-parse", f"{commit}^{{tree}}").stdout.strip() == tree
            and git(repo, "log", "-1", "--format=%B", commit).stdout.strip() == ci_commit_message(candidate).strip()
            and source_fingerprint(candidate["parent"], candidate["files"]) == candidate["fingerprint"],
            "CI repair commit does not match the original tested token, parent or tree")
    attest_test(Path(candidate["test_log"]), candidate["test_sha"])
    ci_tree(repo, candidate, tree)
    return commit


def ci_worktree(repo, state_path, row):
    reservation = row["reservation"]
    token = row["token"]
    original_head = reservation["failure"]["head"]
    branch = "work/yoga6-ci-" + token[:16]
    candidate = state_path.parent / ("c" + token[:12])
    if not candidate.exists():
        require(not row["events"] and git(repo, "show-ref", "--verify", "--quiet",
                "refs/heads/" + branch, allow_failure=True).returncode == 1,
                "Original isolated CI worktree is missing or its creation is uncertain")
        git(repo, "worktree", "add", "-b", branch, candidate, original_head)
    require(candidate.is_dir() and not candidate.is_symlink() and candidate.resolve() != repo.resolve()
            and git(candidate, "branch", "--show-current").stdout.strip() == branch
            and git(candidate, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
            == git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip(),
            "CI repair worktree is outside the original isolated Git reservation")
    head = git(candidate, "rev-parse", "HEAD").stdout.strip()
    require(not any(row[:1] in {"h", "s", "S"} for row in git(candidate, "ls-files", "-v").stdout.splitlines()),
            "CI repair index contains hidden source flags")
    require(head == ci_test_parent(row) or _ci_data(row, "INDEXED")
            or (_ci_data(row, "SYNC_RESERVED") and not _ci_data(row, "SYNCED")),
            "CI repair worktree HEAD drifted")
    return candidate, branch


def sync_ci_worktree(candidate, row, append):
    base = row["reservation"]["protected_main"]["head"]
    original = row["reservation"]["failure"]["head"]
    if ancestor(candidate, base, original):
        return
    settled = _ci_data(row, "SYNCED")
    if settled:
        verify_ci_sync(candidate, row, settled["commit"])
        return
    head = git(candidate, "rev-parse", "HEAD").stdout.strip()
    prepared = _ci_data(row, "SYNC_RESERVED")
    if not prepared:
        require(head == original and not inventory(candidate), "Base sync requires the original clean CI checkout")
        merged = git(candidate, "merge-tree", "--write-tree", original, base, allow_failure=True)
        tree = merged.stdout.strip()
        require(merged.returncode == 0 and OID.fullmatch(tree),
                "Certified main and original feature have a source conflict")
        append("SYNC_RESERVED", {"tree": tree})
    if head == original:
        require(not inventory(candidate) and not git(candidate, "rev-parse", "--quiet", "--verify", "MERGE_HEAD",
                                                       allow_failure=True).stdout,
                "An interrupted protected-base sync needs its original clean tree")
        git(candidate, "-c", "user.name=MicroGen Verified Integration", "-c",
            "user.email=microgen-integration@users.noreply.github.com", "merge", "--no-ff", "--no-edit",
            "--no-gpg-sign", "--no-overwrite-ignore", "-m", sync_message(row), base)
        head = git(candidate, "rev-parse", "HEAD").stdout.strip()
    verify_ci_sync(candidate, row, head)
    require(not inventory(candidate), "Protected-base sync left modified source")
    append("SYNCED", {"commit": head})


def owner_ci_source(repo, source, old_head):
    require(source.is_dir() and not source.is_symlink() and source.resolve() != repo.resolve()
            and git(source, "branch", "--show-current").stdout.strip() == "work/yoga6-v11-ci-followup-recovery-20261203"
            and git(source, "rev-parse", "HEAD").stdout.strip() == old_head
            and git(source, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
            == git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip(),
            "Owner repair source left its original isolated branch and head")
    return inventory(source)


def overlay_on_ci_base(candidate, row, paths):
    old_head = row["reservation"]["failure"]["head"]
    require(git(candidate, "diff", "--quiet", old_head, ci_test_parent(row), "--", *paths,
                allow_failure=True).returncode == 0,
            "Certified main changed a nominated repair source path")


def stage_owner_ci_fix(repo, candidate, row):
    source = Path(row["reservation"]["owner_worktree"])
    old_head = row["reservation"]["failure"]["head"]
    files = row["reservation"]["owner_files"]
    require(owner_ci_source(repo, source, old_head) == files, "Owner repair source changed after reservation")
    overlay_on_ci_base(candidate, row, files)
    for name, digest in files.items():
        target = candidate / name
        if digest is None:
            target.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((source / name).read_bytes())
    require(inventory(candidate) == files and owner_ci_source(repo, source, old_head) == files,
            "Owner repair source changed during isolated import")


def stage_known_ci_fix(candidate, state_path, row):
    failure = row["reservation"]["failure"]
    if failure["pr"] != 700 or failure["run"] != 46901106283 or failure["attempt"] != 1:
        return
    jobs = failure["jobs"]
    if jobs["Full offline suite (Windows, Python 3.12)"] != {"id": 143530622743, "conclusion": "failure"}:
        return
    artifact = state_path.parent.parent / "V11NativeAdmission20261203" / "V11_PR700_CI_safety_refusal_fixture_verified.py"
    if artifact.is_file():
        source = artifact.read_bytes()
        require(hashlib.sha256(source).hexdigest() == PR700_FIX_SHA, "Known PR 700 fixture repair bytes changed")
        name = "tests/test_yoga6_v7_provider_quota_v8.py"
        overlay_on_ci_base(candidate, row, [name])
        (candidate / name).write_bytes(source)


def windows_source_tests(repo):
    paths = {f"tests/{name}" for name in WINDOWS_SOURCE_TESTS}
    for pattern in ("test_yoga6_*.py", "test_*ci*recovery*.py"):
        paths.update(f"tests/{path.name}" for path in (repo / "tests").glob(pattern))
    return sorted(paths)


def run_ci_windows_tests(candidate, state_path, row, files):
    fingerprint = source_fingerprint(ci_test_parent(row), files)
    plan = qa_plan(candidate, state_path.parent, windows_source_tests(candidate),
                   row["token"], fingerprint)
    return {"files": files, "fingerprint": fingerprint, "qa": plan}


def execute_ci_windows_tests(candidate, test):
    require("qa" in test, "Legacy independent Windows test result uncertain; original evidence required")
    return qa_run(candidate, test["qa"])


def push_frozen_update(repo, state_path, branch, parent, commit, *, remote="origin"):
    """Exact advertised-head, ordinary fast-forward; controller authority is external.

    This primitive never authorizes a publication, creates a PR, changes a
    credential or retries. Its caller must durably record the intent first.
    The explicit branch comes from the independently read existing same-repo PR.
    """
    require(remote in ("origin", "github") and type(branch) is str
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{2,119}", branch)
            and not any(part in ("", ".", "..") or part.endswith(".lock") for part in branch.split("/"))
            and branch != "main" and not branch.startswith("microgen-task-claims/")
            and OID.fullmatch(parent) and OID.fullmatch(commit) and parent != commit
            and ancestor(repo, parent, commit), "Unsafe frozen fast-forward publication")
    require(git(repo, "remote", "get-url", remote).stdout.strip() == EXPECTED_URL,
            "Frozen publication requires exact MAW GitHub remote")
    _push_advertised_head(repo, state_path, branch, parent, commit, remote)


def _push_advertised_head(repo, state_path, branch, parent, commit, remote):
    # A standard push protects fast-forward ancestry. This hook also compares
    # Git's advertised old OID, including deletion/recreation and ref races.
    hook = f'''#!/bin/sh
IFS=' ' read -r local_ref local_oid remote_ref remote_oid extra || exit 1
test "$local_oid $remote_ref $remote_oid" = "{commit} refs/heads/{branch} {parent}" || exit 1
test -z "$extra" || exit 1
if IFS= read -r extra; then exit 1; fi
'''
    with tempfile.TemporaryDirectory(prefix="ci-push-", dir=state_path.parent) as directory:
        hook_path = Path(directory, "pre-push")
        hook_path.write_bytes(hook.encode("ascii"))
        hook_path.chmod(0o700)
        git(repo, "-c", f"core.hooksPath={Path(directory).as_posix()}",
            "push", "--porcelain", "--no-follow-tags", "--recurse-submodules=no",
            remote, f"{commit}:refs/heads/{branch}")


def push_new_frozen_with_claim(repo, state_path, branch, base, commit, task, claim, *, remote="origin"):
    """One atomic ordinary create of a new branch and global integration claim.

    No update, force, lease, deletion or replay. The reviewed native caller
    verifies original authority and durable intent before invoking this port.
    Git's actual advertised operands must BOTH be absent, including on races.
    """
    require(remote in ("origin", "github") and type(branch) is str
            and re.fullmatch(r"fix/[a-z0-9][a-z0-9_-]{2,100}", branch)
            and type(task) is str and re.fullmatch(r"[a-z][a-z0-9_-]{1,59}", task)
            and all(OID.fullmatch(v) for v in (base, commit, claim))
            and base != commit and ancestor(repo, base, commit)
            and ancestor(repo, base, claim), "Unsafe new frozen publication or claim")
    require(git(repo, "remote", "get-url", remote).stdout.strip() == EXPECTED_URL,
            "New publication requires exact MAW GitHub remote")
    claim_branch = "microgen-integration-claims/" + task
    hook = f'''#!/bin/sh
first=0
second=0
while IFS=' ' read -r local_ref local_oid remote_ref remote_oid extra; do
  test -z "$extra" || exit 1
  test "$remote_oid" = "{'0' * 40}" || exit 1
  case "$local_oid $remote_ref" in
    "{commit} refs/heads/{branch}") test "$first" = 0 || exit 1; first=1 ;;
    "{claim} refs/heads/{claim_branch}") test "$second" = 0 || exit 1; second=1 ;;
    *) exit 1 ;;
  esac
done
test "$first $second" = "1 1"
'''
    with tempfile.TemporaryDirectory(prefix="new-pr-push-", dir=state_path.parent) as directory:
        Path(directory, "pre-push").write_bytes(hook.encode("ascii"))
        git(repo, "-c", f"core.hooksPath={Path(directory).as_posix()}", "push", "--atomic",
            "--porcelain", "--no-follow-tags", "--recurse-submodules=no", remote,
            f"{commit}:refs/heads/{branch}", f"{claim}:refs/heads/{claim_branch}")


def push_ci_update(repo, state_path, branch, parent, commit):
    require(re.fullmatch(re.escape(BRANCH_PREFIX) + r"[0-9]{1,3}", branch)
            and OID.fullmatch(parent) and OID.fullmatch(commit) and parent != commit
            and ancestor(repo, parent, commit), "Unsafe CI push identity or non-fast-forward update")
    _push_advertised_head(repo, state_path, branch, parent, commit, "github")


def ci_registry_policy(registry):
    package = Path(__file__).resolve().parent
    policy = package / "recovery_registry_v1.json"
    if not policy.is_file() and package.name == "scripts":
        policy = package.parent / REGISTRY
    require(policy.is_file() and hashlib.sha256(policy.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            == CI_REGISTRY_SHA, "Owner-pinned CI recovery registry package changed")
    require(registry.lookup_mechanism(RECOVERY_KIND, CI_RECOVERY, path=policy) == CI_RECOVERY_MECHANISM
            and registry.lookup_mechanism(RECOVERY_KIND, QA_RECOVERY, path=policy) == QA_MECHANISM,
            "CI repair is absent from the owner-pinned registry")
    return policy


def advance_ci_repair(repo, state_path, state, original, row, pull, *, publish):
    branch, failure = original.get("branch", EXPECTED_BRANCH), row["reservation"]["failure"]
    token = row["token"]
    parent = failure["head"]
    protected = row["reservation"]["protected_main"]["head"]
    status = lambda name, **extra: {"status": name, "branch": branch, "token": token, **extra}

    def append(kind, data):
        _ci_event(row, kind, data)
        save(state_path, state)

    commit = _ci_data(row, "COMMITTED")
    if _ci_data(row, "PUSH_RESERVED"):
        expected = verify_ci_commit(repo, row)
        require(pull["head"]["sha"] == expected == upstream(repo, branch),
                "Reserved CI push outcome uncertain or original PR head changed; reconcile without replay")
        append("COMPLETE", {"commit": expected, "pr": pull["number"]})
        if publish:
            return status("CI_FIX_UPDATED", commit=expected, pr=original["pr"])
        return None
    require(pull["state"] == "open" and pull["head"]["sha"] == parent == upstream(repo, branch)
            and protected_base(repo, pull) == protected
            and windows_ci(repo, pull) == failure, "Original exact-head CI failure or PR changed during repair")
    if publish:
        require(commit is not None, "CI fix lacks an independently tested commit for owner publication")
        expected = verify_ci_commit(repo, row)
        candidate, _ = ci_worktree(repo, state_path, row)
        require(git(candidate, "rev-parse", "HEAD").stdout.strip() == expected and not inventory(candidate),
                "Committed CI repair worktree changed before owner update")
        verify_main_protection(repo)
        fresh = review_pull(repo, original)
        require(fresh["state"] == "open" and fresh["head"]["sha"] == parent
                and protected_base(repo, fresh) == protected
                and windows_ci(repo, fresh) == failure and upstream(repo, branch) == parent,
                "Original PR changed before fast-forward update")
        append("PUSH_RESERVED", {"commit": expected, "previous_head": parent, "pr": pull["number"]})
        push_ci_update(repo, state_path, branch, parent, expected)
        updated = review_pull(repo, original)
        require(updated["head"]["sha"] == expected == upstream(repo, branch),
                "CI update is awaiting independent PR and ref readback")
        append("COMPLETE", {"commit": expected, "pr": updated["number"]})
        return status("CI_FIX_UPDATED", commit=expected, pr=original["pr"])
    candidate, repair_branch = ci_worktree(repo, state_path, row)
    sync_ci_worktree(candidate, row, append)
    if commit is not None:
        expected = verify_ci_commit(repo, row)
        require(git(candidate, "rev-parse", "HEAD").stdout.strip() == expected and not inventory(candidate),
                "Committed CI repair worktree changed")
        return status("CI_FIX_READY_FOR_OWNER_UPDATE", commit=expected, pr=original["pr"])

    if not _ci_data(row, "TEST_PASSED"):
        last_test = _ci_data(row, "TEST_RESERVED")
        if row["events"] and row["events"][-1]["kind"] == "TEST_RESERVED":
            test = last_test
        else:
            files = inventory(candidate)
            if not last_test:
                if row["reservation"]["owner_worktree"]:
                    if not files:
                        stage_owner_ci_fix(repo, candidate, row)
                        files = inventory(candidate)
                    require(files == row["reservation"]["owner_files"],
                            "Isolated owner candidate differs from the nominated source")
                elif not files:
                    stage_known_ci_fix(candidate, state_path, row)
                    files = inventory(candidate)
            if not files or (last_test and last_test["files"] == files):
                prior = _ci_data(row, "TEST_FAILED") or {}
                if prior and prior.get("status") not in (None, "PYTEST_FAILED"):
                    return status("CI_QA_HELD", qa_status=prior["status"])
                return status("CI_REPAIR_AUTHOR", worktree=str(candidate), repair_branch=repair_branch,
                              failure=failure, test_log=prior.get("test_log", ""))
            if sum(e["kind"] == "TEST_RESERVED" for e in row["events"]) >= 2:
                return status("CI_REPAIR_EXHAUSTED", failure=failure)
            test = run_ci_windows_tests(candidate, state_path, row, files)
            append("TEST_RESERVED", test)
        receipt = execute_ci_windows_tests(candidate, test)
        if receipt["status"] == "ACTIVE":
            return status("CI_QA_ACTIVE")
        append("TEST_PASSED" if receipt["status"] == "PASSED" else "TEST_FAILED", receipt)
        if receipt["status"] == "PYTEST_FAILED":
            return status("CI_REPAIR_AUTHOR", worktree=str(candidate), repair_branch=repair_branch,
                          failure=failure, test_log=receipt["test_log"])
        if receipt["status"] != "PASSED":
            return status("CI_QA_HELD", qa_status=receipt["status"])

    tested = ci_candidate(row)
    indexed = _ci_data(row, "INDEXED")
    tested["phase"] = "INDEXED" if indexed else "PREPARED"
    if indexed:
        tested["tree"] = indexed["tree"]
    fresh = review_pull(repo, original)
    require(fresh["state"] == "open" and protected_base(repo, fresh) == protected
            and windows_ci(repo, fresh) == failure and upstream(repo, branch) == parent,
            "PR or exact-head failure changed before CI repair commit")
    new = record_commit(candidate, tested, lambda: append("INDEXED", {"tree": tested["tree"]}),
                        commit_message=ci_commit_message,
                        verify_tree=lambda tree: ci_tree(candidate, tested, tree))
    append("COMMITTED", {"commit": new})
    verify_ci_commit(repo, row)
    return status("CI_FIX_READY_FOR_OWNER_UPDATE", commit=new, pr=original["pr"])


def continue_ci_review(repo, state_path, state, original, registry, verify_ci, *, publish=False, owner_worktree=None):
    verify_ci_owner(repo)
    pull = review_pull(repo, original)
    branch = original.get("branch", EXPECTED_BRANCH)
    rows = ci_rows(state, original)
    if rows:
        attest_original(repo, original)
    pending = rows[-1] if rows and not any(_ci_data(rows[-1], kind)
                                          for kind in ("COMPLETE", "SUPERSEDED")) else None
    effective = original
    for row in rows:
        if _ci_data(row, "COMPLETE"):
            effective = {**original, "commit": verify_ci_commit(repo, row)}
    if pending:
        require(git(repo, "rev-parse", "HEAD").stdout.strip() == original["commit"] and not inventory(repo),
                "Original PR checkout changed during CI repair")
        require(not owner_worktree or pending["reservation"]["owner_worktree"] == str(owner_worktree),
                "Original CI repair worktree is already reserved")
        if not _ci_data(pending, "PUSH_RESERVED"):
            require(pull["head"]["sha"] == effective["commit"], "Original PR head changed during CI repair")
            if pull["state"] != "open":
                require(not publish, "PR is no longer open for an owner CI update")
                return effective, None
            current = windows_ci(repo, pull)
            if current["status"] != "CI_FAILED":
                require(not publish, "The originally failed Windows CI has been superseded")
                return effective, {**current, "branch": branch}
            old = pending["reservation"]
            observed_main = protected_base(repo, pull)
            if current != old["failure"] or observed_main != old["protected_main"]["head"]:
                require(not publish, "CI repair evidence superseded before publication")
                if observed_main != old["protected_main"]["head"]:
                    certify_main_tip(repo, observed_main, verify_ci)
                    require(ancestor(repo, old["protected_main"]["head"], observed_main),
                            "Protected main history changed before repair could resume")
                _ci_event(pending, "SUPERSEDED", {"failure": current, "protected_main": observed_main})
                save(state_path, state)
                pending = None
        if pending:
            result = advance_ci_repair(repo, state_path, state, original, pending, pull, publish=publish)
            if result is not None:
                return effective, result
            effective = {**original, "commit": verify_ci_commit(repo, pending)}
    require(pull["head"]["sha"] == effective["commit"], "Original PR head changed outside the CI repair journal")
    if pull["state"] != "open":
        require(not publish, "PR is no longer open for an owner CI update")
        if rows:
            verify_main_protection(repo)
        return effective, None
    require(not publish, "No pending independently tested CI repair to publish")
    require(upstream(repo, branch) == effective["commit"], "Original PR and upstream ref disagree")
    failure = windows_ci(repo, pull)
    if failure["status"] != "CI_FAILED":
        return effective, {**failure, "branch": branch}
    require(git(repo, "rev-parse", "HEAD").stdout.strip() == original["commit"] and not inventory(repo),
            "Original PR checkout must remain clean and fixed for CI repair")
    attest_original(repo, original)
    ci_registry_policy(registry)
    verify_main_protection(repo)
    if len(rows) >= MAX_CI_FOLLOWUPS:
        return effective, {"status": "CI_REPAIR_EXHAUSTED", "branch": branch, "failure": failure}
    superseded = rows[-1]["reservation"] if rows and _ci_data(rows[-1], "SUPERSEDED") else None
    if superseded and superseded["owner_worktree"]:
        nominated = Path(superseded["owner_worktree"])
        require(not owner_worktree or owner_worktree == nominated, "Original nominated source was replaced")
        owner_worktree = nominated
        require(owner_ci_source(repo, nominated, failure["head"]) == superseded["owner_files"],
                "Nominated source changed during CI revalidation")
    require(not owner_worktree or (original["pr"] == PR700 and (not rows or superseded)),
            "Explicit worktree is only authorized for the original PR 700 repair")
    protected = protected_base(repo, pull)
    require(ancestor(repo, failure["base"], failure["head"]), "Failed PR history diverges from its CI base")
    base_proof = {"head": protected}
    if protected != failure["base"]:
        base_proof = certify_main_tip(repo, protected, verify_ci)
        require(ancestor(repo, failure["base"], protected), "Protected main history was rewritten")
    owner_files = owner_ci_source(repo, owner_worktree, failure["head"]) if owner_worktree else None
    require(owner_worktree is None or owner_files, "Owner repair worktree has no independently testable candidate")
    reservation = {"original": evidence_hash(original), "failure": failure, "pr": original["pr"],
                   "number": len(rows) + 1, "utc": now(), "protected_main": base_proof,
                   "owner_worktree": str(owner_worktree) if owner_worktree else None, "owner_files": owner_files}
    row = {"reservation": reservation, "token": ci_token(reservation), "events": []}
    token = row["token"]
    require(not (state_path.parent / ("c" + token[:12])).exists()
            and git(repo, "show-ref", "--verify", "--quiet",
                    "refs/heads/work/yoga6-ci-" + token[:16], allow_failure=True).returncode == 1,
            "Isolated CI repair exists without its original journal reservation")
    state.setdefault("ci_followups", []).append(row)
    save(state_path, state)
    return effective, advance_ci_repair(repo, state_path, state, original, row, pull, publish=False)


def continue_branch(repo, state_path, state, *, ci_recovery=False, publish=False, owner_worktree=None):
    branch = active_branch(state)
    rolls = state.get("rollovers", [])
    pending = rolls[-1] if rolls and rolls[-1]["phase"] == "RESERVED" else None
    current = git(repo, "branch", "--show-current").stdout.strip()
    require(current == branch or (pending and current == pending["to"]),
            "Checkout is outside the journaled successor branches")
    validate(repo, current, allow_merged=True)
    if not state["records"] or state["records"][-1].get("branch", EXPECTED_BRANCH) != branch:
        require(not publish and owner_worktree is None, "No original verified PR is active for a CI update")
        if rolls and (result := refresh_unused_successor(repo, state_path, state, rolls[-1])):
            return result
        parent = unused_branch_base(repo, state, branch)
        files = inventory(repo)
        if files:
            return {"status": "PENDING_SOURCE_TEST", "branch": branch,
                    "source_fingerprint": source_fingerprint(parent, files)}
        result = {"status": "AWAITING_DISTINCT_TESTED_SOURCE", "branch": branch}
        if rolls:
            roll = rolls[-1]
            settled = (roll.get("base_refreshes") or [roll])[-1]
            registry, _ = _trusted_package_import(repo)
            result["next_task"] = successor_task(repo, roll, settled["verified_task"], registry)
        return result
    record = state["records"][-1]
    require(record["phase"] == "COMPLETE", "Original integration is unsettled")
    registry, bridge = _trusted_package_import(repo)
    require(registry.lookup_mechanism(RECOVERY_KIND, "YOGA6_V8_MERGED_DRAFT_BLOCKS_CONTINUATION")
            == "ATTEST_PROTECTED_MERGE_AND_RESUME_SUCCESSOR_BRANCH",
            "Protected branch rollover is absent from the trusted registry")
    effective = record
    if ci_recovery or ci_rows(state, record):
        try:
            effective, result = continue_ci_review(repo, state_path, state, record, registry,
                                                   bridge._verified_merged_ci, publish=publish,
                                                   owner_worktree=owner_worktree)
        except CIReadUnavailable:
            if publish:
                raise
            return {"status": "CI_SERVICE_UNAVAILABLE", "branch": branch}
        if result is not None:
            require(pending is None, "Reserved successor lost its original merge proof")
            if result["status"] == "AWAITING_PROTECTED_MERGE":
                require(git(repo, "diff", "--quiet", record["commit"], "--", REGISTRY,
                            allow_failure=True).returncode == 0
                        and registry.lookup_mechanism(RECOVERY_KIND, WINDOWS_CI_HANDOFF,
                                                      path=repo / REGISTRY)
                        == "BIND_WINDOWS_CI_TO_EXACT_PROTECTED_REVIEW_PR_HEAD",
                        "Exact Windows CI handoff is absent from the trusted registry")
            return result
    proof = merged_proof(repo, branch, effective, bridge._verified_merged_ci)
    if proof is None:
        require(pending is None, "Reserved successor lost its original merge proof")
        require(git(repo, "diff", "--quiet", record["commit"], "--", REGISTRY,
                    allow_failure=True).returncode == 0, "Protected review registry changed")
        require(registry.lookup_mechanism(RECOVERY_KIND, REVIEW_BOUNDARY,
                                          path=repo / REGISTRY)
                == "WAIT_FOR_PROTECTED_MERGE_BEFORE_AUTHORING",
                "Protected review hold is absent from the trusted registry")
        return {"status": "AWAITING_PROTECTED_MERGE", "branch": branch}
    require(not inventory(repo), "Successor branch requires an unchanged clean checkout")
    target = BRANCH_PREFIX + str(9 + len(rolls) - int(pending is not None))
    require(target != current or pending is not None, "Successor already active without its original reservation")
    require(int(target.removeprefix(BRANCH_PREFIX)) <= 999 and not upstream(repo, target),
            "Successor branch is exhausted or already exists on GitHub")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    require(upstream(repo, "main") == proof["base"], "Protected main changed before successor switch")
    if pending is None:
        require(head == record["commit"] and git(repo, "show-ref", "--verify", "--quiet",
                    f"refs/heads/{target}", allow_failure=True).returncode == 1 and not drafts(repo, target),
                "Source HEAD changed or successor branch identity already exists")
        pending = {"from": branch, "to": target, "proof": proof, "phase": "RESERVED",
                   "reserved_utc": now()}
        state.setdefault("rollovers", []).append(pending)
        save(state_path, state)
    original = pending["proof"]
    require(pending["to"] == target and all(original[key] == proof[key]
                for key in ("number", "head", "merge")),
            "Reserved successor lost the original PR, head or merge identity")
    bases = [row["base"] for row in (original, *pending.get("advances", []))]
    require(head in ([record["commit"]] if current == branch else bases),
            "Checkout left the original branch or the reserved successor bases")
    if proof["base"] != bases[-1]:
        # Main may move while the original reservation is on disk. The newly
        # attested tip must descend from the reserved base, even after a switch.
        require(registry.lookup_mechanism(RECOVERY_KIND, ADVANCED_RESERVATION)
                == "JOURNAL_CERTIFIED_FORWARD_SUCCESSOR_BASE",
                "Forward successor recovery is absent from the trusted registry")
        require(ancestor(repo, bases[-1], proof["base"]),
                "Protected main no longer descends from the reserved successor base")
        pending.setdefault("advances", []).append(proof)
        save(state_path, state)
    if current == branch:
        git(repo, "switch", "--no-guess", "--no-overwrite-ignore", "-c", target, proof["base"])
    elif head != proof["base"]:
        git(repo, "merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", proof["base"])
    require(git(repo, "branch", "--show-current").stdout.strip() == target
            and git(repo, "rev-parse", "HEAD").stdout.strip() == proof["base"]
            and git(repo, "rev-parse", f"refs/heads/{branch}").stdout.strip() == record["commit"]
            and not inventory(repo), "Unverified successor checkout or changed original branch")
    # This check is read-only and can safely be re-observed if its receipt was interrupted.
    result = registry_successor(repo, effective["commit"], proof["base"], registry.load_registry)
    task = successor_task(repo, pending, result, registry)
    pending.update(phase="COMPLETE", verified_task=result, completed_utc=now())
    save(state_path, state)
    return {"status": "ROLLED_OVER", "branch": target, "base": proof["base"],
            "dispatched_task": result, "next_task": task}


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--repo", type=Path, required=True)
    a.add_argument("--state", type=Path, required=True)
    a.add_argument("--mode", choices=("resume", "admit", "continue", "publish-ci-fix", "qa",
                                      "reconcile-owner-qa2", "attest-clean-transport"), required=True)
    a.add_argument("--owner-root", type=Path)
    a.add_argument("--ci-recovery", action="store_true")
    a.add_argument("--repair-repo", type=Path)
    a.add_argument("--test-log", type=Path)
    a.add_argument("--test-sha")
    a.add_argument("--fingerprint")
    a.add_argument("--qa-scope", default="independent-windows-source")
    a.add_argument("--qa-evidence", type=Path)
    x = a.parse_args()
    repo = x.repo.resolve(strict=True)
    state_path = x.state.resolve()
    require(repo.is_dir(), "No trusted repository")
    require(not x.repair_repo or (x.mode == "continue" and x.ci_recovery),
            "An explicit repair worktree requires CI continuation mode")
    if x.mode == "attest-clean-transport":
        verify_ci_owner(repo)
        require(x.owner_root and x.owner_root.is_dir(), "Original run 13 owner directory is required")
        print(json.dumps(attest_clean_transport(repo, state_path, x.owner_root.resolve(strict=True))))
        return
    if x.mode == "reconcile-owner-qa2":
        require(x.qa_evidence and x.qa_evidence.is_dir(), "Original owner QA2 evidence directory is required")
        print(json.dumps(reconcile_owner_qa2(x.qa_evidence.resolve(strict=True), state_path)))
        return
    if x.mode == "qa":
        require(os.name == "nt", "Independent QA requires Windows")
        registry, _ = _trusted_package_import(repo)
        ci_registry_policy(registry)
        plan = qa_plan(repo, state_path.parent, windows_source_tests(repo), x.qa_scope, x.fingerprint)
        print(json.dumps(qa_run(repo, plan)))
        return
    if x.ci_recovery or x.mode == "publish-ci-fix":
        verify_ci_owner(repo)
    with journal_lease(state_path):
        run_mode(x, repo, state_path)


@contextmanager
def journal_lease(path):
    if os.name != "nt":
        yield
        return
    import msvcrt

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as lease:
        lease.seek(0)
        try:
            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise LeaseBusy("Another verified integration process owns the journal") from exc
        try:
            yield
        finally:
            lease.seek(0)
            msvcrt.locking(lease.fileno(), msvcrt.LK_UNLCK, 1)


def run_mode(x, repo, state_path):
    converged = os.environ.get("MICROGEN_YOGA6_RECONCILED_MAIN")
    if x.mode == "continue" and converged is not None:
        require(OID.fullmatch(converged)
                and git(repo, "rev-parse", "HEAD").stdout.strip() == converged
                and upstream(repo, "main") == converged,
                "Checkout or protected main moved after scheduler native convergence")
    state = load(state_path)
    if x.mode == "publish-ci-fix":
        require(not state["records"] or state["records"][-1]["phase"] == "COMPLETE",
                "Original verified draft is not settled")
    prior = resume(repo, state_path, state)
    if x.mode in {"continue", "publish-ci-fix"}:
        print(json.dumps(continue_branch(repo, state_path, state,
                                        ci_recovery=x.ci_recovery or x.mode == "publish-ci-fix",
                                        publish=x.mode == "publish-ci-fix",
                                        owner_worktree=x.repair_repo.resolve(strict=True) if x.repair_repo else None)))
        return
    if x.mode == "resume":
        print(json.dumps({"status": "RESUMED" if prior else "NO_PENDING",
                          "commit": prior.get("commit") if prior else None}))
        return
    require(x.test_log is not None and x.test_sha is not None
            and x.fingerprint is not None and SHA.fullmatch(x.fingerprint),
            "Missing exact independent proof")
    branch = active_branch(state)
    require(not state.get("rollovers") or state["rollovers"][-1]["phase"] == "COMPLETE",
            "Resume the reserved successor before admitting source")
    validate(repo, branch)
    attest_test(x.test_log, x.test_sha)
    changes = inventory(repo)
    if not changes:
        print(json.dumps({"status": "NOTHING_TO_COMMIT"}))
        return
    previous = state["records"][-1] if state["records"] else None
    require(previous is None or previous.get("branch", EXPECTED_BRANCH) != branch,
            "Original verified draft is awaiting protected merge")
    parent = unused_branch_base(repo, state, branch)
    if source_fingerprint(parent, changes) != x.fingerprint:
        registry, _ = _trusted_package_import(repo)
        require(registry.lookup_mechanism(RECOVERY_KIND, TESTED_SOURCE_DRIFT)
                == "HOLD_INTEGRATION_WHEN_TESTED_SOURCE_INVENTORY_DIFFERS",
                "Tested source inventory hold is absent from the trusted registry")
        raise Held("Independently tested source fingerprint changed before integration")
    r = {"phase": "PREPARED", "branch": branch, "parent": parent, "fingerprint": x.fingerprint,
         "test_log": str(x.test_log.resolve(strict=True)), "test_sha": x.test_sha,
         "files": changes, "remote_before": None, "reserved_utc": now()}
    state["records"].append(r)
    save(state_path, state)
    result = resume(repo, state_path, state)
    require(result is not None and result["phase"] == "COMPLETE",
            "Failed to finish integration")
    print(json.dumps({"status": "INTEGRATED", "commit": result["commit"],
                      "pr": result["pr"], "files": len(changes)}))


if __name__ == "__main__":
    try:
        main()
    except (Held, OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({"status": "INTEGRATION_HELD", "reason": str(exc)}))
        sys.exit(2)
