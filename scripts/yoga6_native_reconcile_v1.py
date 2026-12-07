"""Stable Yoga6 scheduler entrypoint and read-only protected source audit."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

REPOSITORY = "tlyoon/MicroGen_AI_Web"
REMOTE = f"https://github.com/{REPOSITORY}.git"
BRANCH = "work/yoga6-outcome-longhorizon-v12"
SID = "S-1-5-21-3136185603-1853341429-1595714501-1001"
ROOT = Path(r"C:\Users\User\AppData\Local\Microvid\MicroGen_AI_Web_Work_v3")
OWNER = Path(r"C:\Users\User\AppData\Local\BrilliantContentGenerator\runs\microgen-yoga6-work-v3-20261129\longhorizon-outcome-dev-v7-20261201")
STABLE = ROOT / "ProtectedNativeBootstrapV1"
LONG = "LongHorizonV7_20261201/"
INTEGRATION = "VerifiedGitIntegrationV1/"
CONTROLLER = "scripts/Run-Yoga6V12AutonomousController.ps1"
HELPER = "scripts/Yoga6ProtectedMergeAutoV1.py"
GUARD = "scripts/Run-Yoga6LongHorizonV8-Guard.ps1"
REGISTRY = "selenium_pipeline/recovery_registry_v1.json"
PIN_POLICY = "scripts/Refresh-MicroGenRegistryIntegrityPins.py"
ANCHOR = "scripts/yoga6_native_reconcile_v1.py"
PACKAGE = {
    REGISTRY: INTEGRATION + "recovery_registry_v1.json",
    "scripts/verified_git_integration_v1.py": INTEGRATION + "verified_git_integration_v1.py",
    "tests/test_yoga6_v7_verified_git_integration.py": INTEGRATION + "test_verified_git_integration_v1.py",
    HELPER: LONG + "Yoga6ProtectedMergeAutoV1.py",
    "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1": LONG + "Invoke-Yoga6LongHorizonCodexAutoV7.ps1",
    GUARD: LONG + "Run-Yoga6LongHorizonV12-Guard.ps1",
    CONTROLLER: LONG + "Run-Yoga6V12AutonomousController.ps1",
}
WORKFLOW = ".github/workflows/microgen-reliability-tests.yml"
WORKFLOW_NAME = "MicroGen reliability regressions"
JOBS = {"offline-regressions", "Full offline suite (Windows, Python 3.12)"}
RULE = "YOGA6_PROTECTED_NATIVE_CONVERGENCE_20261207"
MECHANISM = "RECONCILE_VERIFIED_PROTECTED_MAIN_AND_NATIVE_PACKAGE_BEFORE_DISPATCH"
LEGACY_TASK = "MicroGen_AI_Web_Yoga6_LongHorizon_Autonomous_v12"
LEGACY_CUTOVER = r"pr[0-9]+_auto_cutover_watcher|Run-(?:Yoga6V12|PR[0-9]+)-PostMerge-Guard"
CODEX_APP_SERVER = r'^\s*(?:"[^"]*[\\/]codex(?:[.]exe)?"|(?:\S*[\\/])?codex(?:[.]exe)?)\s+app-server(?:\s|$)'
# Allow only recognized non-mutating Git introspection commands. Unknown or
# write-capable Git remains busy; this prevents frequent IDE rev-parse polls
# from indefinitely blocking an otherwise verified protected-native update.
GIT_READ_ONLY = (
    r'(?i)^\s*(?:"[^"]*?(?:[\\/])?git(?:[.]exe)?"|(?:\S*[\\/])?git(?:[.]exe)?)\s+'
    r'(?:(?:-c\s+(?:"[^"]+"|\S+)|-C\s+(?:"[^"]+"|\S+)|--no-optional-locks)\s+)*'
    r'(?:rev-parse|ls-remote|cat-file|show|log|diff|rev-list|merge-base|check-attr|for-each-ref|status)(?:\s|$)'
)
GIT = r"C:\Program Files\Git\cmd\git.exe"
GH = r"C:\Program Files\GitHub CLI\gh.exe"
PS = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
OID = re.compile(r"[0-9a-f]{40}\Z")


class Held(RuntimeError):
    def __init__(self, reason, action):
        super().__init__(reason)
        self.action = action


class GitHubReadUnavailable(Held):
    pass


def need(condition, reason, action="Inspect the failed protected source witness before the next cycle."):
    if not condition:
        raise Held(reason, action)


def oid(value):
    return isinstance(value, str) and OID.fullmatch(value) is not None


def sha(body):
    return hashlib.sha256(body).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def stamp(value):
    need(isinstance(value, str) and value.endswith("Z"), "GITHUB_TIMESTAMP_UNVERIFIED")
    return datetime.fromisoformat(value)


def positive(value):
    return type(value) is int and value > 0


def ordinary(path, directory=False):
    info = path.lstat()
    mode = stat.S_ISDIR if directory else stat.S_ISREG
    need(mode(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
         and path.resolve(strict=True) == path
         and (directory or info.st_nlink == 1), "UNSAFE_NATIVE_PATH",
         "Restore the owner-controlled ordinary file or directory and rerun.")
    return path


def invoke(args, *, timeout=30, env=None):
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=timeout, env=env, check=False)


class GitHub:
    def __init__(self, request=invoke, sleep=time.sleep):
        self.request = request
        self.sleep = sleep

    def get(self, resource):
        args = [GH, "api", "--hostname", "github.com", "--method", "GET",
                f"repos/{REPOSITORY}/{resource}"]
        for attempt in range(3):
            try:
                result = self.request(args)
            except subprocess.TimeoutExpired:
                result = None
            if result is not None and result.returncode == 0:
                need(len(result.stdout) <= 8_000_000, "GITHUB_READ_UNBOUNDED")
                return json.loads(result.stdout)
            if result is not None:
                message = (result.stdout + result.stderr).lower()
                denied = re.search(rb"http (401|403|404)", message)
                if denied and b"rate limit" not in message:
                    raise GitHubReadUnavailable("GITHUB_READ_ACCESS_REQUIRED",
                                                f"Restore owner read access to {resource} and rerun.")
            if attempt < 2:
                self.sleep(2 ** attempt)
        raise GitHubReadUnavailable("GITHUB_READ_RETRY_NEXT_CYCLE",
                                    "Allow the scheduled cycle to retry the read when GitHub is reachable.")

    def main(self):
        branch = self.get("branches/main")
        head = branch["commit"]["sha"]
        need(branch["name"] == "main" and branch["protected"] is True and oid(head),
             "MAIN_BRANCH_UNPROTECTED_OR_UNVERIFIED")
        return head

    def protection(self):
        policy = self.get("branches/main/protection")
        checks = policy["required_status_checks"]
        apps = {row["context"]: row["app_id"] for row in checks["checks"]}
        need(checks["strict"] is True and JOBS <= set(checks["contexts"])
             and all(apps.get(job) == 15368 for job in JOBS)
             and policy["enforce_admins"]["enabled"] is True
             and policy["required_linear_history"]["enabled"] is True
             and policy["allow_force_pushes"]["enabled"] is False
             and policy["allow_deletions"]["enabled"] is False,
             "STRICT_MAIN_PROTECTION_UNVERIFIED",
             "Read back strict GitHub Actions checks and admin-enforced main protection.")

    @lru_cache(maxsize=1)
    def workflow(self):
        workflow = self.get(f"actions/workflows/{WORKFLOW.rsplit('/', 1)[1]}")
        need(workflow["name"] == WORKFLOW_NAME and workflow["path"] == WORKFLOW
             and workflow["state"] == "active" and positive(workflow["id"]),
             "WINDOWS_WORKFLOW_IDENTITY_UNVERIFIED")
        return workflow["id"]

    def windows_ci(self, pr):
        head, ref = pr["head"]["sha"], pr["head"]["ref"]
        merged_at = stamp(pr["merged_at"])
        listing = self.get(f"actions/runs?head_sha={head}&event=pull_request&per_page=100")
        runs = listing["workflow_runs"]
        need(len(runs) == listing["total_count"] <= 100, "INCOMPLETE_WINDOWS_RUN_INVENTORY")
        candidates = [r for r in runs if r["workflow_id"] == self.workflow()
                      and stamp(pr["created_at"]) <= stamp(r["created_at"]) <= merged_at]
        need(candidates, "EXACT_HEAD_WINDOWS_CI_MISSING")
        run = max(candidates, key=lambda r: (stamp(r["created_at"]), r["id"]))
        run_id, attempt = run["id"], run["run_attempt"]
        need(positive(run_id) and positive(attempt) and run["head_sha"] == head
             and run["head_branch"] == ref and run["event"] == "pull_request"
             and run["repository"]["full_name"] == run["head_repository"]["full_name"] == REPOSITORY
             and run["path"] == WORKFLOW and run["name"] == WORKFLOW_NAME
             and run["status"] == "completed" and run["conclusion"] == "success",
             "EXACT_HEAD_WINDOWS_CI_UNVERIFIED")
        listing = self.get(f"actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100")
        jobs = listing["jobs"]
        by_name = {job["name"]: job for job in jobs}
        need(len(by_name) == len(jobs) == listing["total_count"] <= 100
             and JOBS <= set(by_name), "INCOMPLETE_WINDOWS_JOB_INVENTORY")
        for job in jobs:
            need(job["status"] == "completed" and job["conclusion"] == "success"
                 and job["run_id"] == run_id and job["head_sha"] == head
                 and job["workflow_name"] == WORKFLOW_NAME and positive(job["id"])
                 and stamp(run["created_at"]) <= stamp(job["completed_at"]) <= merged_at,
                 "WINDOWS_JOB_NOT_SUCCESSFUL_ON_MERGED_HEAD_BEFORE_MERGE")
        return {"run": run_id, "attempt": attempt, "jobs": {name: by_name[name]["id"] for name in sorted(JOBS)}}

    def merge(self, git, commit, parent):
        association = self.get(f"commits/{commit}/pulls?per_page=100")
        matches = [p for p in association if p.get("merge_commit_sha") == commit and p.get("merged_at")]
        need(len(association) < 100 and len(matches) == 1 and positive(matches[0]["number"]),
             "MAIN_COMMIT_HAS_NO_UNIQUE_MERGED_PR")
        listing = matches[0]
        number = listing["number"]
        pr = self.get(f"pulls/{number}")
        head = pr["head"]["sha"]
        need(oid(head) and pr["number"] == number and pr["state"] == "closed"
             and pr["merged"] is True and pr["draft"] is False
             and pr["merge_commit_sha"] == commit and pr["merged_at"] == listing["merged_at"]
             and pr["head"]["sha"] == listing["head"]["sha"]
             and pr["head"]["ref"] == listing["head"]["ref"]
             and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == REPOSITORY
             and pr["base"]["ref"] == "main" and pr["base"]["sha"] == parent,
             "MERGED_PR_HEAD_OR_BASE_CHANGED")
        feature = self.get(f"git/commits/{head}")
        squash = self.get(f"git/commits/{commit}")
        comparison = self.get(f"compare/{parent}...{head}?per_page=1")
        tree = git.text("rev-parse", commit + "^{tree}")
        need(feature["sha"] == head and squash["sha"] == commit
             and squash["tree"]["sha"] == feature["tree"]["sha"] == tree
             and [p["sha"] for p in squash["parents"]] == [parent]
             and comparison["merge_base_commit"]["sha"] == parent,
             "MERGED_TREE_OR_TESTED_BASE_DIFFERS")
        ci = self.windows_ci(pr)
        final = self.get(f"pulls/{number}")
        for key in ("number", "state", "merged", "merged_at", "draft", "merge_commit_sha"):
            need(final[key] == pr[key], "MERGED_PR_CHANGED_DURING_VERIFICATION")
        need(all(final[side][key] == pr[side][key]
                 for side in ("head", "base") for key in ("sha", "ref"))
             and all(final[side]["repo"]["full_name"] == REPOSITORY for side in ("head", "base")),
             "MERGED_PR_CHANGED_DURING_VERIFICATION")
        return {"pr": number, "head": head, "parent": parent, "merge": commit,
                "tree": tree, "ci": ci, "review": git.review(parent, commit, pr)}


class Git:
    def __init__(self, repo, executable=GIT, *, read_only=False):
        self.repo = repo
        self.executable = executable
        self.read_only = read_only

    def run(self, *args, timeout=45):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
        options = ["-c", "core.hooksPath=NUL", "-c", "core.fsmonitor=false"]
        if self.read_only:
            need(args[0] in {"rev-list", "rev-parse", "ls-tree", "cat-file", "diff"},
                 "AUDIT_DISALLOWS_GIT_MUTATION")
            # A process-local exception for this exact, explicit audit checkout.
            options.extend(("-c", f"safe.directory={self.repo.as_posix()}"))
        command = [self.executable, "--no-replace-objects", "--no-optional-locks", "-C", str(self.repo),
                   *options, *args]
        result = invoke(command, timeout=timeout, env=env)
        need(result.returncode == 0, "LOCAL_GIT_" + args[0].upper() + "_HELD",
             "Inspect the owner worktree and Git transport while preserving all local changes.")
        return result.stdout

    def text(self, *args):
        return self.run(*args).decode("utf8").strip()

    def blob(self, commit, path):
        entry = self.text("ls-tree", commit, "--", path)
        header, _, name = entry.partition("\t")
        fields = header.split()
        need(name == path and len(fields) == 3 and fields[:2] == ["100644", "blob"]
             and oid(fields[2]), "SOURCE_BLOB_IS_NOT_A_REGULAR_FILE")
        body = self.run("cat-file", "blob", fields[2])
        need(hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest() == fields[2],
             "GIT_BLOB_OBJECT_IDENTITY_CHANGED")
        return body

    def owner(self):
        top, metadata, head = self.text("rev-parse", "--show-toplevel", "--absolute-git-dir", "HEAD").splitlines()
        need(Path(top).resolve() == self.repo
             and self.text("symbolic-ref", "--short", "HEAD") == BRANCH,
             "OWNER_CHECKOUT_IDENTITY_CHANGED")
        markers = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-apply", "rebase-merge",
                   "sequencer", "index.lock")
        for item in markers:
            need(not (Path(metadata) / item).exists(), "OWNER_GIT_OPERATION_IN_PROGRESS",
                 "Finish the owner Git operation before the next scheduled cycle.")
        need(not self.text("status", "--porcelain=v1", "--untracked-files=all")
             and all(line.startswith("H ") for line in self.text("ls-files", "-v").splitlines()),
             "OWNER_WORKTREE_DIRTY_OR_HIDDEN_INDEX_ENTRIES",
             "Preserve or settle the owner worktree changes before the next scheduled cycle.")
        need(oid(head), "OWNER_HEAD_UNVERIFIED")
        return head

    def fetch_main(self):
        self.run("fetch", "--no-tags", "--no-write-fetch-head", "--no-auto-maintenance",
                 "--refmap=", REMOTE, "refs/heads/main", timeout=120)

    def advance(self, expected, target):
        need(self.owner() == expected, "OWNER_HEAD_MOVED_BEFORE_FAST_FORWARD")
        if expected != target:
            self.run("merge", "--ff-only", "--no-edit", "--no-overwrite-ignore", target, timeout=120)
        need(self.owner() == target, "OWNER_FAST_FORWARD_UNVERIFIED")

    def review(self, parent, commit, pr):
        files = self.run("diff", "--no-renames", "--name-only", "-z", parent, commit).decode("utf8").split("\0")
        code = any(f.startswith(("selenium_pipeline/", "scripts/")) and f.endswith((".py", ".ps1"))
                   for f in files)
        if not code or stamp(pr["created_at"]) < stamp("2026-12-04T04:25:44Z"):
            return None
        reviews = [f for f in files if re.fullmatch(r"development_specs/change_reviews/[a-z0-9_]+\.json", f)]
        need(len(reviews) == 1, "PROTECTED_SOURCE_CHANGE_REVIEW_MISSING")
        body = self.blob(commit, reviews[0])
        review = json.loads(body)
        test = review["independent_test"]
        need(review["schema_version"] == 1 and review["kind"] in {"blocker_repair", "new_capability", "refactor"}
             and isinstance(review["summary"], str) and review["summary"].strip()
             and test.startswith("tests/") and test in files, "PROTECTED_CHANGE_REVIEW_UNVERIFIED")
        self.blob(commit, test)
        return {"path": reviews[0], "sha256": sha(body), "independent_test": test}


def chain(git, github, baseline, target, *, include_baseline=False):
    need(oid(baseline) and oid(target), "RELEASE_COMMIT_IDENTITY_INVALID")
    rows = git.text("rev-list", "--first-parent", "--reverse", "--parents",
                    "--max-count=65", f"{baseline}..{target}").splitlines()
    need(len(rows) <= 64, "PROTECTED_HISTORY_PROOF_BOUND_EXCEEDED",
         "Review a new protected enrollment checkpoint for this owner.")
    previous = baseline
    proof = []
    if include_baseline:
        base = git.text("rev-list", "--parents", "-n", "1", baseline).split()
        need(len(base) == 2 and base[0] == baseline and oid(base[1]), "ENROLLMENT_BASE_NOT_A_SQUASH")
        proof.append(github.merge(git, baseline, base[1]))
    for row in rows:
        fields = row.split()
        need(len(fields) == 2 and oid(fields[0]) and fields[1] == previous,
             "RELEASE_HISTORY_NOT_A_FIRST_PARENT_SQUASH_CHAIN")
        proof.append(github.merge(git, fields[0], previous))
        previous = fields[0]
    need(previous == target, "PROTECTED_HISTORY_NOT_REACHED")
    return proof


def policy_checker(path, expected=None):
    body = ordinary(path).read_bytes()
    need(expected is None or sha(body) == expected, "BOOTSTRAP_PIN_POLICY_BYTES_CHANGED",
         "Use the owner-verified bootstrap pin policy from the protected enrollment.")
    # This is the installed, task-pinned checker. Candidate code is never imported.
    namespace = {"__name__": "trusted_yoga6_pin_policy"}
    exec(compile(body, str(path), "exec"), namespace)
    return namespace["check_blobs"]


def package(git, commit, check):
    blob = lru_cache(maxsize=None)(lambda name: git.blob(commit, name))
    check(blob)
    body = {native: blob(source) for source, native in PACKAGE.items()}
    controller = body[PACKAGE[CONTROLLER]].decode("utf8")
    operands = re.findall(r"@\(\$helper,'([A-F0-9]{64})'\)", controller)
    need(operands == [sha(body[PACKAGE[HELPER]]).upper()], "NATIVE_HELPER_PIN_MISMATCH")
    guard = body[PACKAGE[GUARD]].decode("utf8")
    prompts = re.findall(r"\(Get-FileHash -LiteralPath \$prompt -Algorithm SHA256\)\.Hash -cne '([A-F0-9]{64})'", guard)
    need(len(prompts) == 1, "NATIVE_PROMPT_PIN_UNVERIFIED")
    return body, prompts[0].lower()


def hashes(body):
    return {path: sha(data) for path, data in body.items()}


def registry_extension(old, new):
    prior_bytes, next_bytes = (body[PACKAGE[REGISTRY]] for body in (old, new))
    before = json.loads(prior_bytes)["entries"]
    after = json.loads(next_bytes)["entries"]
    rules = [row for row in after if row["id"] == RULE]
    # The registry updater preserves the existing checkout newline convention.
    # GitHub Windows runners may use CRLF even when protected Git blobs use LF.
    # Check exact historical bytes, not merely equivalent JSON objects.
    trailers = (b"\n  ]\n}\n", b"\r\n  ]\r\n}\r\n")
    preserved = prior_bytes == next_bytes or any(
        prior_bytes.endswith(trailer)
        and next_bytes.endswith(trailer)
        and next_bytes.startswith(prior_bytes[:-len(trailer)] + b",")
        for trailer in trailers
    )
    need(preserved and after[:len(before)] == before and len(rules) == 1
         and rules[0]["enabled"] is True and rules[0]["mechanism"] == MECHANISM,
         "RECONCILE_RULE_OR_APPEND_ONLY_HISTORY_UNVERIFIED")


def atomic(path, data):
    # The temporary is on the same volume as the destination. A crash can
    # leave an inert temporary, but never makes it a recovery or script input.
    fd, filename = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".native-stage-")
    temp = Path(filename)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            import ctypes
            move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
            move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint)
            if not move(str(temp), str(path), 0x1 | 0x8):  # REPLACE_EXISTING | WRITE_THROUGH
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.replace(temp, path)
        need(ordinary(path).read_bytes() == data, "NATIVE_REPLACE_READBACK_FAILED")
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def lease(state):
    import msvcrt
    path = state / "cycle.lock"
    if path.exists():
        ordinary(path)
    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise Held("OTHER_NATIVE_CYCLE_RUNNING", "Allow the active owner cycle to finish.") from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


class Journal:
    def __init__(self, path, *, enroll=False):
        if not enroll or path.exists():
            ordinary(path)
        sidecar = path.with_name(path.name + "-journal")
        if sidecar.exists():
            ordinary(sidecar)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA synchronous=FULL")
        if enroll:
            self.db.execute("CREATE TABLE IF NOT EXISTS checkpoints "
                            "(id INTEGER PRIMARY KEY, phase TEXT NOT NULL, evidence TEXT NOT NULL, "
                            "recorded_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, settled_utc TEXT)")
            self.db.commit()

    def last(self, phase):
        row = self.db.execute("SELECT id,evidence FROM checkpoints WHERE phase=? ORDER BY id DESC LIMIT 1",
                              (phase,)).fetchone()
        return (row[0], json.loads(row[1])) if row else (None, None)

    def record(self, phase, evidence):
        with self.db:
            self.db.execute("INSERT INTO checkpoints (phase,evidence) VALUES (?,?)", (phase, encode(evidence)))

    def finish(self, sequence, phase):
        with self.db:
            updated = self.db.execute("UPDATE checkpoints SET phase=?, settled_utc=CURRENT_TIMESTAMP "
                                      "WHERE id=? AND phase='PREPARED'",
                                      (phase, sequence))
            need(updated.rowcount == 1, "NATIVE_TRANSACTION_JOURNAL_CHANGED")


class Reconciler:
    def __init__(self, git, github, root, journal, check, idle, anchors, replace=atomic):
        self.git = git
        self.github = github
        self.root = root
        self.journal = journal
        self.check = check
        self.idle = idle
        self.anchors = anchors
        self.replace = replace

    def release(self, commit):
        body, prompt = package(self.git, commit, self.check)
        path = ordinary(self.root / LONG / "CODEX_V7_CONTINUE_PROMPT.txt")
        need(sha(path.read_bytes()) == prompt, "OWNER_PROMPT_PIN_CHANGED",
             "Restore the exact independently approved owner continuation prompt.")
        return body

    def views(self, body):
        return {name: ordinary(self.root / name).read_bytes() for name in body}

    def exact(self, body):
        need(self.views(body) == body, "INSTALLED_NATIVE_BYTES_CHANGED",
             "Recover the exact last journaled native package from its protected release.")

    def stable(self, target):
        need(self.github.main() == target, "PROTECTED_MAIN_ADVANCED_RETRY",
             "Allow the next scheduled cycle to verify the newly merged history.")

    def recover(self, current):
        sequence, pending = self.journal.last("PREPARED")
        if pending is None:
            return
        self.idle()
        need(current["target"] == pending["baseline"], "NATIVE_TRANSACTION_BASE_CHANGED")
        old, new = (self.release(pending[key]) for key in ("baseline", "target"))
        need(hashes(old) == pending["before"] and hashes(new) == pending["after"],
             "NATIVE_TRANSACTION_BYTES_NOT_RECONSTRUCTIBLE")
        actual = self.views(old)
        need(all(body in (old[name], new[name]) for name, body in actual.items()),
             "INTERRUPTED_INSTALL_HAS_UNKNOWN_NATIVE_BYTES",
             "Preserve the journal and recover the unknown file against the recorded releases.")
        owner = self.git.owner()
        need(owner in (pending["owner_before"], pending["target"]), "INTERRUPTED_INSTALL_OWNER_MOVED",
             "Inspect the owner worktree and pending native transaction before any restore.")
        if owner == pending["target"] and actual == new:
            self.journal.finish(sequence, "COMPLETE")
            return
        # The native package was written before the owner ff. An unknown
        # mixed package with an advanced owner cannot be produced by that order.
        need(owner == pending["owner_before"], "INTERRUPTED_INSTALL_OWNER_ADVANCED_WITH_PARTIAL_NATIVE")
        for name in reversed(old):
            if actual[name] != old[name]:
                self.replace(self.root / name, old[name])
        self.exact(old)
        self.journal.finish(sequence, "ROLLED_BACK")

    def enroll(self, baseline):
        need(self.journal.last("COMPLETE")[1] is None, "NATIVE_BOOTSTRAP_ALREADY_ENROLLED")
        self.idle()
        self.github.protection()
        target = self.github.main()
        self.git.fetch_main()
        proof = chain(self.git, self.github, baseline, target, include_baseline=True)
        old = self.release(baseline)
        self.exact(old)
        need(self.git.owner() in {row["merge"] for row in proof}, "OWNER_NOT_ON_ENROLLMENT_HISTORY")
        self.stable(target)
        self.idle()
        self.journal.record("COMPLETE", {"target": baseline, "after": hashes(old),
                                        "proof": [proof[0]], "enrollment": True})

    def reconcile(self):
        self.idle()
        _, current = self.journal.last("COMPLETE")
        need(current is not None, "NATIVE_BOOTSTRAP_NOT_ENROLLED",
             "Enroll the verified native release on the authorized owner account.")
        self.recover(current)
        _, current = self.journal.last("COMPLETE")
        baseline = current["target"]
        old = self.release(baseline)
        need(hashes(old) == current["after"], "INSTALLED_RELEASE_RECEIPT_CHANGED")
        self.exact(old)
        owner = self.git.owner()
        target = self.github.main()
        self.github.protection()
        if target != baseline:
            self.git.fetch_main()
        proof = chain(self.git, self.github, baseline, target)
        need(owner in {baseline, *(entry["merge"] for entry in proof)},
             "OWNER_NOT_ON_PROTECTED_RELEASE_HISTORY")
        for path, digest in self.anchors.items():
            need(sha(self.git.blob(target, path)) == digest, "BOOTSTRAP_TRUST_ANCHOR_ROTATION_REQUIRED",
                 "Review and enroll the new bootstrap trust anchor through the guarded owner rollout.")
        new = self.release(target)
        registry_extension(old, new)
        self.stable(target)
        if baseline == target:
            return target

        # All durable intent precedes replacement. Git is advanced last so
        # rollback never rewinds owner history or discards source changes.
        self.idle()
        need(self.git.owner() == owner, "OWNER_HEAD_MOVED_BEFORE_NATIVE_INSTALL")
        self.exact(old)
        self.github.protection()
        self.stable(target)
        self.journal.record("PREPARED", {"baseline": baseline, "target": target,
                            "owner_before": owner, "proof": proof,
                            "before": hashes(old), "after": hashes(new)})
        sequence, _ = self.journal.last("PREPARED")
        try:
            for name in new:
                if new[name] != old[name]:
                    self.replace(self.root / name, new[name])
            self.exact(new)
            self.idle()
            self.stable(target)
            self.git.advance(owner, target)
            self.journal.finish(sequence, "COMPLETE")
        except Exception:
            self.recover(current)
            raise
        return target

    def before_dispatch(self, target):
        self.idle()
        self.exact(self.release(target))
        need(self.git.owner() == target, "OWNER_CHANGED_BEFORE_CONTROLLER_START")
        self.stable(target)

    def local_check(self):
        """Verify the already-enrolled local package without GitHub authority."""
        _, current = self.journal.last("COMPLETE")
        need(current is not None and self.journal.last("PREPARED")[1] is None,
             "OFFLINE_LOCAL_PACKAGE_RECONCILIATION_REQUIRED")
        baseline = current["target"]
        old = self.release(baseline)
        need(hashes(old) == current["after"] and self.git.owner() == baseline,
             "OFFLINE_LOCAL_BASELINE_CHANGED")
        self.exact(old)
        return {"status": "LOCAL_NATIVE_PACKAGE_INTEGRITY_VERIFIED", "last_enrolled_sha": baseline}


def reconcile_with_read_circuit(reconciler, *, clock=time.time):
    journal = reconciler.journal
    _, previous = journal.last("GITHUB_READ_CIRCUIT")
    if not previous or clock() >= previous["retry_after_epoch"]:
        try:
            target = reconciler.reconcile()
            reconciler.before_dispatch(target)
        except GitHubReadUnavailable as error:
            count = min((previous or {}).get("failures", 0) + 1, 7)
            previous = {"failures": count, "reason": str(error),
                        "retry_after_epoch": int(clock()) + min(300 * 2 ** (count - 1), 3600)}
            journal.record("GITHUB_READ_CIRCUIT", previous)
        else:
            if previous:
                journal.record("GITHUB_READ_CIRCUIT", None)
            return target, None
    # Previously proven local package checks remain usable during the outage.
    # The prior SHA cannot qualify the controller for live dispatch.
    try:
        local = reconciler.local_check()
    except (Held, OSError, ValueError, subprocess.SubprocessError) as error:
        local = {"status": "LOCAL_EVIDENCE_HELD", "reason": str(error) if isinstance(error, Held) else type(error).__name__}
    return None, report("HELD", reason=previous["reason"], github_read_circuit=previous, local_evidence=local)


def run_ps(script):
    result = invoke([PS, "-NoProfile", "-NonInteractive", "-Command", script])
    need(result.returncode == 0, "WINDOWS_OWNER_RUNTIME_READ_FAILED",
         "Restore owner access to the scheduler and Windows process inventory.")
    return result.stdout.decode("ascii").strip()


def require_owner():
    need(os.name == "nt" and os.environ.get("COMPUTERNAME") == "YOGA6"
         and run_ps("[Security.Principal.WindowsIdentity]::GetCurrent().User.Value") == SID,
         "YOGA6_OWNER_REQUIRED", "Run the bootstrap as the original Yoga6 task principal.")


def require_idle():
    script = (
        "$ErrorActionPreference='Stop';"
        f"$t=Get-ScheduledTask -TaskPath '\\' -TaskName '{LEGACY_TASK}';"
        "if(@($t).Count -ne 1 -or $t.Settings.Enabled -ne $false){'LEGACY_ENABLED';exit};"
        f"$cutover='{LEGACY_CUTOVER}';$appServer='{CODEX_APP_SERVER}';$readOnlyGit='{GIT_READ_ONLY}';"
        "$watchers=@(Get-ScheduledTask | Where-Object { $_.Settings.Enabled -and ("
        " $_.TaskName -match '^MicroGen_AI_Web_Yoga6_PR[0-9]+_PostMerge_AutoCutover$' -or "
        " ($_.Actions.Arguments -join ' ') -match $cutover) });"
        "if($watchers.Count -gt 0){'LEGACY_WATCHER_ENABLED';exit};"
        "$processes=@(Get-CimInstance Win32_Process | Where-Object {"
        " $_.ProcessId -ne $PID -and (($_.Name -eq 'codex.exe' -and "
        "  $_.CommandLine -notmatch $appServer) -or "
        " ($_.Name -eq 'git.exe' -and $_.CommandLine -notmatch $readOnlyGit) -or "
        " ($_.Name -in @('powershell.exe','pwsh.exe','python.exe','pythonw.exe') -and"
        "  $_.CommandLine -match ($cutover + '|Run-Yoga6V12AutonomousController[.]ps1|Run-Yoga6LongHorizonV12-Guard[.]ps1|"
        "Invoke-Yoga6LongHorizonCodexAutoV7[.]ps1|Yoga6ProtectedMergeAutoV1[.]py|verified_git_integration_v1[.]py|"
        "development_yoga6_next_task_v1|development_yoga6_controller_v12|"
        "guarded_native_cutover[.]py'))) });"
        "if($processes.Count -gt 0){'ACTIVE'}else{'IDLE'}"
    )
    need(run_ps(script) == "IDLE", "LEGACY_TASK_ENABLED_OR_OWNER_WORKER_ACTIVE",
         "Disable the legacy Yoga6 dispatch and cutover tasks, then let active workers finish.")


def report(status, **fields):
    return {"status": status, "model_sends": 0, "github_writes": 0,
            "academic_progress": False, "student_publication_authorized": False, **fields}


def audit(repo, baseline, github):
    git = Git(repo, read_only=True)
    target = github.main()
    proof = chain(git, github, baseline or target, target, include_baseline=True)
    check = policy_checker(repo / PIN_POLICY)
    body, prompt = package(git, target, check)
    evidence = {"main_sha": target, "merges": proof, "native_sha256": hashes(body), "prompt_sha256": prompt}
    try:
        github.protection()
        need(github.main() == target, "PROTECTED_MAIN_ADVANCED_RETRY")
    except Held as error:
        return report("HELD", reason=str(error), action=error.action, **evidence), 2
    return report("READ_ONLY_PROTECTED_RELEASE_VERIFIED", **evidence), 0


def owner_cycle(args, github):
    require_owner()
    ordinary(ROOT, directory=True)
    ordinary(STABLE, directory=True)
    ordinary(OWNER, directory=True)
    script = ordinary(STABLE / Path(ANCHOR).name)
    need(Path(__file__).resolve() == script, "BOOTSTRAP_MUST_RUN_FROM_INSTALLED_ANCHOR")
    need(re.fullmatch(r"[0-9a-f]{64}", args.policy_sha or ""), "BOOTSTRAP_POLICY_SHA_REQUIRED")
    state = STABLE / "state"
    if args.enroll:
        state.mkdir(exist_ok=True)
    ordinary(state, directory=True)
    check = policy_checker(STABLE / Path(PIN_POLICY).name, args.policy_sha)
    anchors = {ANCHOR: sha(script.read_bytes()), PIN_POLICY: args.policy_sha}
    with lease(state):
        journal = Journal(state / "release.sqlite3", enroll=bool(args.enroll))
        try:
            reconciler = Reconciler(Git(OWNER), github, ROOT, journal, check, require_idle, anchors)
            if args.enroll:
                reconciler.enroll(args.enroll)
                print(encode(report("NATIVE_BOOTSTRAP_ENROLLED", main_sha=args.enroll)), flush=True)
                return 0
            target, hold = reconcile_with_read_circuit(reconciler)
            if hold is not None:
                if journal.last("HELD")[1] != hold:
                    journal.record("HELD", hold)
                print(encode(hold), flush=True)
                return 2
            print(encode(report("NATIVE_AND_OWNER_SOURCE_CONVERGED", main_sha=target)), flush=True)
            if args.converge_only:
                return 0
            env = {**os.environ, "MICROGEN_YOGA6_RECONCILED_MAIN": target}
            return subprocess.run([PS, "-NoProfile", "-NonInteractive", "-File",
                                   str(ROOT / PACKAGE[CONTROLLER])], cwd=OWNER, env=env, check=False).returncode
        except (Held, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
            result = outcome_for(error)
            if journal.last("HELD")[1] != result:
                journal.record("HELD", result)
            raise
        finally:
            journal.db.close()


def outcome_for(error):
    if isinstance(error, Held):
        return report("HELD", reason=str(error), action=error.action)
    return report("HELD", reason="NATIVE_RECONCILIATION_" + type(error).__name__.upper(),
                  action="Inspect the owner runtime, exact GitHub response, and transaction journal before retrying.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--enroll", metavar="INSTALLED_MAIN_SHA")
    mode.add_argument("--scheduled", action="store_true")
    mode.add_argument("--converge-only", action="store_true")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--since", help="Oldest protected squash to verify in read-only audit")
    parser.add_argument("--policy-sha")
    args = parser.parse_args(argv)
    try:
        github = GitHub()
        if args.audit:
            result, rc = audit(args.repo.resolve(strict=True), args.since, github)
            print(encode(result), flush=True)
            return rc
        return owner_cycle(args, github)
    except (Held, OSError, ValueError, KeyError, TypeError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(encode(outcome_for(error)), flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
