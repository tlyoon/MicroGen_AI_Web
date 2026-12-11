"""Process-backed Windows regression for the Zenbook terminal custody boundary."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from selenium_pipeline import development_zenbook_postworker_v1 as post
from selenium_pipeline.development_ci_gated_merge_v1 import (
    REPO, REQUIRED_WINDOWS_JOBS, WORKFLOW_NAME, WORKFLOW_PATH,
)
from selenium_pipeline.development_five_gates_v1 import ContinuityHold, global_claim_ref, verify_global_claim
from selenium_pipeline.development_yoga6_next_task_v1 import encode, sha


pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows process-identity regression")
ROOT = Path(__file__).resolve().parents[1]
HISTORICAL_BASE = "f830a2c81ac83ebe72592cef7c96199a87ea42a1"
BASE = "1ecf8ae48868bbf3174d1f52e4c9bfc027cc2640"
HEAD = "a" * 40
OWNER = {"scope": post.OFFLINE, "pc": "ZENBOOK", "machine": "fixture",
         "sid": "S-1-5-21-42", "boot_sha256": sha(b"offline boot")}
ENTRYPOINT = "selenium_pipeline.development_autonomous_code_loop_v1"
CHILD = """
import json, os, sys
print(json.dumps([os.getpid(), os.getppid(), sys.argv[1]]), flush=True)
assert sys.stdin.readline() == "\\n"
print("terminal result for", sys.argv[1])
print("original stderr", file=sys.stderr)
raise SystemExit(int(sys.argv[2]))
"""

# Process-local fault injection. Both cases still run the real CLI route.
CRASH_HARNESS = """
import os, runpy, sys
from selenium_pipeline import development_zenbook_postworker_v1 as post
from selenium_pipeline.development_yoga6_evidence_graph_v1 import EvidenceJournal
where, module = sys.argv[1:3]
sys.argv = sys.argv[2:]
if where == "before":
    original = EvidenceJournal._record
    def crash_inside_transaction(self, lane, record):
        digest = original(self, lane, record)
        if record.get("status") == "POSTWORKER_ACCEPTED":
            os._exit(78)
        return digest
    EvidenceJournal._record = crash_inside_transaction
else:
    original = post.reconcile
    def crash_after_transaction(*args, **kwargs):
        original(*args, **kwargs)
        os._exit(79)
    post.reconcile = crash_after_transaction
runpy.run_module(module, run_name="__main__")
"""


def environment():
    return {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH", "TEMP", "TMP")
            if key in os.environ}


def kernel_times(process):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    get_times = kernel.GetProcessTimes
    get_times.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    get_times.restype = wintypes.BOOL
    times = [wintypes.FILETIME() for _ in range(4)]
    assert get_times(int(process._handle), *(ctypes.byref(value) for value in times))
    return tuple((value.dwHighDateTime << 32) | value.dwLowDateTime for value in times[:2])


def kernel_session(pid):
    session = wintypes.DWORD()
    assert ctypes.WinDLL("kernel32").ProcessIdToSessionId(pid, ctypes.byref(session))
    return session.value


def test_windows_qa_interpreter_has_direct_child_identity():
    """Diagnose a redirecting launcher before running process-backed QA."""
    child = (
        "import ctypes,json,os,sys\n"
        "image=ctypes.create_unicode_buffer(32768)\n"
        "assert ctypes.windll.kernel32.GetModuleFileNameW(None,image,len(image))\n"
        "print(json.dumps([os.getpid(),os.getppid(),image.value]))"
    )
    with subprocess.Popen([sys.executable, "-I", "-B", "-c", child], cwd=ROOT,
                          env=environment(), stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
            pytest.fail(f"Windows QA interpreter probe timed out for {sys.executable}")
        assert proc.returncode == 0, stderr
        launched_pid = proc.pid
    child_pid, parent_pid, child_image = json.loads(stdout)
    assert (child_pid, parent_pid) == (launched_pid, os.getpid()) and os.path.samefile(
        child_image, sys.executable), (
        f"Windows QA interpreter redirected: requested={sys.executable}, actual={child_image}, "
        f"launched PID={launched_pid}, Python PID={child_pid}, "
        f"expected parent={os.getpid()}, Python parent={parent_pid}. "
        "Run the probe with the approved native Python and existing QA dependencies."
    )


class Fixture:
    def __init__(self, root):
        self.root = root
        self.repo = root / "candidate"
        self.objects = root / "objects"
        self.objects.mkdir()
        self.repo.mkdir()
        self.start_count = []
        self.database = root / post.OFFLINE.lower() / "evidence_graph_v1" / "dependencies.sqlite3"

    def git(self, worktree, *args):
        return subprocess.run(["git", "-C", str(worktree), *args], capture_output=True,
                              env=environment(), timeout=15, check=True).stdout

    def object(self, value):
        body = value if type(value) is bytes else encode(value)
        digest = sha(body)
        path = self.objects / digest
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
        assert path.read_bytes() == body
        return digest

    def worker(self, lane, *, base=BASE, exit_code=0, objective=None, finish=True, dependency_held=False):
        task = "fixture-task-" + lane
        nonce = sha(encode(task))
        worktree = self.repo / lane
        worktree.mkdir()
        self.git(worktree, "init", "-q")
        target = "repair-" + lane + ".txt"
        (worktree / target).write_bytes(b"independent source candidate\n")
        self.git(worktree, "add", target)
        candidate = {"base": base, "tree": self.git(worktree, "write-tree").decode().strip(),
                     "patch_sha256": self.object(self.git(worktree, "diff", "--cached", "--binary"))}
        argv = [sys.executable, "-I", "-B", "-c", CHILD, nonce, str(exit_code)]
        claim = verify_global_claim(task, "ZENBOOK", global_claim_ref(task), base, base)
        launch = {"owner": OWNER, "task": task, "nonce": nonce, "base": base,
                  "worktree_sha256": sha(encode(str(worktree))),
                  "image_sha256": sha(Path(sys.executable).read_bytes()),
                  "command_sha256": sha(encode(argv)), "transport": "offline",
                  "claim_sha256": self.object(claim)}
        launch_sha = self.object(launch)
        budget = {"launch_sha256": launch_sha, "accounting": "provider_free",
                  "original_ledger_sha256": self.object(b"fixture account: zero provider operations")}
        attempt = {**launch, "lane": lane, "objective_sha256": objective or sha(encode(target)),
                   "launch_sha256": launch_sha, "budget_sha256": self.object(budget),
                   "deadline_100ns": post.now_100ns() + 60 * post.SLOTS_PER_SECOND}
        attempt_sha = self.object(attempt)
        with subprocess.Popen(argv, cwd=worktree, env=environment(), stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                first = proc.stdout.readline()
                assert json.loads(first) == [proc.pid, os.getpid(), nonce]
                created, exited = kernel_times(proc)
                assert exited == 0 and created > post.WINDOWS_EPOCH
                start = {"attempt_sha256": attempt_sha, "pid": proc.pid, "parent_pid": os.getpid(),
                         "session_id": kernel_session(proc.pid), "creation_100ns": created,
                         "image_sha256": launch["image_sha256"], "command_sha256": launch["command_sha256"]}
                start_sha = self.object(start)
                self.start_count.append((task, launch["claim_sha256"], proc.pid, created))
                bundle = {"owner": OWNER, "attempt_sha": attempt_sha, "start_sha": start_sha,
                          "result_sha": None, "witness_sha": None}
                if not finish:
                    started = self.cli(bundle)
                    assert started["status"] == "AWAITING_TERMINAL_EVIDENCE"
                    assert started["evidence"]["start_sha256"] == start_sha
                stdout, stderr = proc.communicate(b"\n", timeout=15)
                assert proc.returncode == exit_code
                assert b"terminal result for " + nonce.encode() in stdout
                assert b"original stderr" in stderr
                final_created, exited = kernel_times(proc)
                assert created == final_created and exited >= created
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)
        captures = {"stdout_sha256": self.object(first + stdout), "stderr_sha256": self.object(stderr)}
        hold = None
        outcome = "completed"
        if dependency_held:
            outcome = "dependency_held"
            hold = {"reason": "original figure source access denied", "wake": "approved original file readback",
                    "evidence_sha256": self.object(encode({"scope": "offline fixture", "winerror": 5}))}
        elif exit_code:
            outcome = "failed"
            hold = {"reason": "original child exited nonzero", "wake": "reviewed source recovery disposition",
                    "evidence_sha256": captures["stderr_sha256"]}
        result = {"start_sha256": start_sha, "exit_code": exit_code, **captures,
                  "candidate": candidate if outcome == "completed" else None, "outcome": outcome, "hold": hold}
        result_sha = self.object(result)
        witness = {"result_sha256": result_sha, "start_sha256": start_sha, "pid": start["pid"],
                   "creation_100ns": created, "exit_100ns": exited, "exit_code": exit_code, **captures}
        return {**bundle, "result_sha": result_sha, "witness_sha": self.object(witness)}

    def cli(self, bundle=None, *, crash=None, qa=None):
        args = ["-m", ENTRYPOINT] if crash is None else ["-c", CRASH_HARNESS, crash, ENTRYPOINT]
        args += ["zenbook-postworker", "--state-root", str(self.root)]
        if bundle is not None:
            args += ["--offline-bundle-sha", self.object(bundle)]
        if qa is not None:
            args += ["--offline-qa-sha", qa]
        supervisor_env = environment()
        for name in ("PYTHONPATH", "PYTHONUSERBASE"):
            if os.environ.get(name):
                supervisor_env[name] = os.environ[name]
        command = subprocess.run([sys.executable, "-B", *args], cwd=ROOT, env=supervisor_env,
                                 capture_output=True, timeout=20)
        if crash:
            assert command.returncode == {"before": 78, "after": 79}[crash], command.stderr
            return
        assert command.returncode == 0, command.stderr
        return json.loads(command.stdout)

    def tip(self, lane):
        with sqlite3.connect(self.database) as db:
            row = db.execute("SELECT body FROM receipts JOIN tips USING (sha256) WHERE lane=?", (lane,)).fetchone()
        return json.loads(row[0]) if row else None

    def qa(self, state):
        patch = self.objects / state["candidate"]["patch_sha256"]
        process = subprocess.run(
            [sys.executable, "-I", "-B", "-c",
             "import hashlib,pathlib,sys; body=pathlib.Path(sys.argv[1]).read_bytes()\n"
             "assert hashlib.sha256(body).hexdigest()==sys.argv[2] and b'+independent source candidate' in body\n"
             "print('independent offline QA passed')",
             str(patch), patch.name], cwd=self.repo, env=environment(),
            capture_output=True, timeout=15, check=True,
        )
        return self.object({"effect_id": state["pending"]["id"], "result_sha256": state["result_sha256"],
                            "candidate": state["candidate"], "platform": "Windows", "exit_code": process.returncode,
                            "evidence_sha256": self.object(process.stdout)})


@pytest.mark.parametrize("where", ["before", "after"])
def test_real_windows_terminal_commit_recovers_on_both_sides(tmp_path, where):
    fixture = Fixture(tmp_path)
    assert fixture.cli()["status"] == "HELD_ZENBOOK_NATIVE_ENROLLMENT_UNATTESTED"
    assert fixture.cli()["engineering_receipts_accepted"] == 0
    result = fixture.worker("first", finish=False)
    fixture.cli(result, crash=where)
    crashed = fixture.tip("lane:first")
    assert crashed["status"] == ("AWAITING_TERMINAL_EVIDENCE" if where == "before" else "POSTWORKER_ACCEPTED")
    if where == "after":
        assert crashed["pending"]["kind"] == "VERIFY_INDEPENDENT_QA"
    resumed = fixture.cli(result)
    assert resumed["status"] == "POSTWORKER_ACCEPTED"
    assert resumed["engineering_receipts_accepted"] == (where == "before")
    assert resumed["evidence"]["base"] == resumed["evidence"]["candidate"]["base"] == BASE
    assert resumed["evidence"]["result_sha256"] == result["result_sha"]
    assert fixture.cli(result)["engineering_receipts_accepted"] == 0
    qa_sha = fixture.qa(resumed["evidence"])
    qa = fixture.cli(result, qa=qa_sha)
    assert qa["status"] == "QA_VERIFIED" and qa["independent_qa_receipts_accepted"] == 1
    assert fixture.cli(result, qa=qa_sha)["independent_qa_receipts_accepted"] == 0
    # The independent fixture authority permits the second offline launch only
    # after observing the predecessor's real QA acceptance from the CLI.
    successor = fixture.worker("successor", finish=False)
    successor_state = fixture.cli(successor)["evidence"]
    assert successor_state["start_sha256"] == successor["start_sha"]
    assert successor_state["candidate"]["tree"] != qa["evidence"]["candidate"]["tree"]
    assert len(fixture.start_count) == 2
    assert all(left != right for left, right in zip(fixture.start_count[0][:2], fixture.start_count[1][:2]))
    assert fixture.start_count[0][2:] != fixture.start_count[1][2:]
    assert qa["academic_advancement"] == qa["new_model_sends"] == 0
    assert qa["live_enrollment"]["status"] == "HELD_ZENBOOK_NATIVE_ENROLLMENT_UNATTESTED"


@pytest.mark.parametrize("exit_code", [0, 9])
def test_wrong_process_owner_unavailable_evidence_and_independent_lane(tmp_path, exit_code):
    fixture = Fixture(tmp_path)
    result = fixture.worker("renderer", base=HISTORICAL_BASE, exit_code=exit_code,
                            finish=False, dependency_held=exit_code == 0)
    witness = post.Artifacts(tmp_path).record(result["witness_sha"])
    for bad_bundle, reason in [
        ({**result, "owner": {**OWNER, "pc": "YOGA6"}}, "ZENBOOK_OWNER_REQUIRED"),
        ({**result, "owner": {**OWNER, "scope": post.NATIVE}}, "NATIVE_EVIDENCE_REQUIRES_ENROLLED_ZENBOOK_ADAPTER"),
        ({**result, "owner": {**OWNER, "sid": "S-1-5-21-43"}}, "POSTWORKER_OWNER_LANE_OR_BASE_MISMATCH"),
        ({**result, "witness_sha": fixture.object({**witness, "pid": witness["pid"] + 1})},
         "POSTWORKER_RESULT_AND_PROCESS_WITNESS_MISMATCH"),
        ({**result, "witness_sha": fixture.object({**witness, "creation_100ns": witness["creation_100ns"] + 1})},
         "POSTWORKER_RESULT_AND_PROCESS_WITNESS_MISMATCH"),
        ({**result, "result_sha": "b" * 64}, "ORIGINAL_POSTWORKER_ARTIFACT_UNAVAILABLE"),
    ]:
        held = fixture.cli(bad_bundle)
        assert held["reason"] == reason and held["engineering_receipts_accepted"] == 0
        assert fixture.tip("lane:renderer")["result_sha256"] is None
    held = fixture.cli(result)
    expected = "HELD_ORIGINAL_TERMINAL_FAILURE" if exit_code else "HELD_ORIGINAL_TERMINAL_DEPENDENCY"
    assert held["status"] == expected
    assert held["evidence"]["exit_code"] == exit_code
    assert held["evidence"]["base"] == HISTORICAL_BASE
    assert held["evidence"]["pending"]["wake"] == held["evidence"]["hold"]["wake"]
    assert fixture.cli(result)["engineering_receipts_accepted"] == 0
    independent = fixture.worker("compatibility")
    current = fixture.cli(independent)
    assert current["status"] == "POSTWORKER_ACCEPTED" and current["evidence"]["base"] == BASE
    assert fixture.tip("lane:renderer") == held["evidence"]


def test_expired_worker_and_lease_only_reconcile_original_evidence(tmp_path, monkeypatch):
    fixture = Fixture(tmp_path)
    bundle = fixture.worker("expired")
    attempt = post.Artifacts(tmp_path).record(bundle["attempt_sha"])
    clock = attempt["deadline_100ns"] + 1
    monkeypatch.setattr(post, "now_100ns", lambda: clock)
    state, count = post.reconcile(tmp_path, **{**bundle, "result_sha": None, "witness_sha": None})
    assert state["status"] == "HELD_WORKER_DEADLINE_EXPIRED" and count == 0
    assert post.reconcile(tmp_path, **{**bundle, "result_sha": None, "witness_sha": None}) == (state, 0)
    state, count = post.reconcile(tmp_path, **bundle)
    assert state["status"] == "POSTWORKER_ACCEPTED" and count == 1
    assert state["budget_sha256"] == attempt["budget_sha256"]
    operands = {"owner": OWNER, "lane": "expired", "effect_id": state["pending"]["id"]}
    consumer_a, consumer_b = sha(b"reader A"), sha(b"reader B")
    lease = post.lease_qa_readback(tmp_path, **operands, expected_generation=0, consumer_sha=consumer_a,
                                  ttl_seconds=1)
    qa = fixture.qa(state)
    with pytest.raises(ContinuityHold, match="LEASE_BUSY"):
        post.lease_qa_readback(tmp_path, **operands, expected_generation=1, consumer_sha=consumer_b)
    clock = lease["lease"]["expires_100ns"]
    with pytest.raises(ContinuityHold, match="STALE_OR_EXPIRED"):
        post.accept_qa_readback(tmp_path, **operands, generation=1, consumer_sha=consumer_a, qa_sha=qa)
    resumed = post.lease_qa_readback(tmp_path, **operands, expected_generation=1, consumer_sha=consumer_b)
    assert resumed["generation"] == 2 and resumed["pending"] == state["pending"]
    with pytest.raises(ContinuityHold, match="STALE_OR_EXPIRED"):
        post.accept_qa_readback(tmp_path, **operands, generation=1, consumer_sha=consumer_a, qa_sha=qa)
    completed, accepted = post.accept_qa_readback(
        tmp_path, **operands, generation=2, consumer_sha=consumer_b, qa_sha=qa)
    assert accepted == 1
    assert post.accept_qa_readback(
        tmp_path, **operands, generation=2, consumer_sha=consumer_b, qa_sha=qa) == (completed, 0)
    assert completed["pending"]["kind"] == "REVIEW_CANDIDATE"
    assert len(fixture.start_count) == 1


def test_tamper_and_reused_objective_do_not_replace_custody(tmp_path):
    fixture = Fixture(tmp_path)
    bundle = fixture.worker("original")
    saved = fixture.cli(bundle)["evidence"]
    second = fixture.worker("duplicate", objective=saved["objective_sha256"])
    assert fixture.cli(second)["reason"] == "POSTWORKER_DUPLICATE_ATTEMPT_IDENTITY"
    witness = post.Artifacts(tmp_path).record(bundle["witness_sha"])
    alternate = fixture.object({**witness, "exit_100ns": witness["exit_100ns"] + 1})
    assert fixture.cli({**bundle, "witness_sha": alternate})["reason"] == "POSTWORKER_TERMINAL_CONFLICT"
    assert fixture.tip("lane:original") == saved and fixture.tip("lane:duplicate") is None
    # Independent QA is a separate claim and cannot use different candidate bytes.
    qa = post.Artifacts(tmp_path).record(fixture.qa(saved))
    qa["candidate"]["tree"] = "d" * 40
    assert fixture.cli(bundle, qa=fixture.object(qa))["reason"] == "POSTWORKER_QA_EVIDENCE_MISMATCH"
    assert fixture.tip("lane:original") == saved
    assert fixture.cli(bundle, qa=fixture.qa(saved))["status"] == "QA_VERIFIED"


def test_reviewed_ci_requires_current_protected_head_base_tree_and_both_jobs():
    tree = "c" * 40
    candidate = {"tree": tree}
    state = {"status": "QA_VERIFIED", "candidate": candidate, "base": BASE,
             "result_sha256": sha(b"result"), "qa_sha256": sha(b"qa")}
    review = {"candidate": candidate, "base": BASE, "head": HEAD, "pr": 5,
              "result_sha256": state["result_sha256"], "qa_sha256": state["qa_sha256"]}
    prefix = "repos/" + REPO
    branch, stamp = "fix/fixture", "2026-12-11T00:00:00Z"
    repo = {"full_name": REPO}
    pr = {"number": 5, "head": {"sha": HEAD, "ref": branch, "repo": repo},
          "base": {"sha": BASE, "ref": "main", "repo": repo}, "state": "open",
          "mergeable": True, "draft": False, "created_at": stamp}
    run = {"id": 12, "run_attempt": 1, "workflow_id": 11, "path": WORKFLOW_PATH,
           "name": WORKFLOW_NAME, "head_sha": HEAD, "head_branch": branch, "event": "pull_request",
           "status": "completed", "conclusion": "success", "created_at": stamp,
           "pull_requests": [{"head": {"sha": HEAD}, "base": {"sha": BASE, "ref": "main"}, "number": 5}]}
    jobs = [{"name": name, "id": i, "status": "completed", "conclusion": "success",
             "head_sha": HEAD, "run_id": 12, "workflow_name": WORKFLOW_NAME}
            for i, name in enumerate(sorted(REQUIRED_WINDOWS_JOBS), 1)]
    paths = {
        prefix + "/pulls/5": pr,
        prefix + "/branches/main": {"name": "main", "protected": True, "commit": {"sha": BASE}},
        prefix + "/actions/workflows/microgen-reliability-tests.yml":
            {"id": 11, "path": WORKFLOW_PATH, "name": WORKFLOW_NAME, "state": "active"},
        prefix + f"/actions/runs?head_sha={HEAD}&event=pull_request&per_page=100":
            {"workflow_runs": [run], "total_count": 1},
        prefix + "/actions/runs/12/attempts/1/jobs?per_page=100": {"jobs": jobs, "total_count": 2},
        prefix + f"/git/commits/{HEAD}": {"sha": HEAD, "tree": {"sha": tree}},
    }
    assert post.inspect_reviewed_ci(state, review, fetch=paths.__getitem__)["head_sha"] == HEAD
    for target, key, changed in [
        (run["pull_requests"][0]["base"], "sha", "9" * 40),
        (jobs[0], "conclusion", "failure"),
        (paths[prefix + "/actions/runs/12/attempts/1/jobs?per_page=100"], "jobs", jobs[:1]),
        (paths[prefix + f"/git/commits/{HEAD}"]["tree"], "sha", "3" * 40),
        (paths[prefix + "/branches/main"], "protected", False),
    ]:
        previous = target[key]
        target[key] = changed
        with pytest.raises(ValueError):
            post.inspect_reviewed_ci(state, review, fetch=paths.__getitem__)
        target[key] = previous

    for endpoint, label in [("/pulls/5", "head"), ("/branches/main", "commit")]:
        calls = 0

        def moving(path):
            nonlocal calls
            value = paths[path]
            if path == prefix + endpoint:
                calls += 1
                if calls == 2:
                    return {**value, label: {**value[label], "sha": "7" * 40}}
            return value

        with pytest.raises(ContinuityHold, match="PROTECTED_HEAD_BASE_OR_TREE_CHANGED"):
            post.inspect_reviewed_ci(state, review, fetch=moving)
