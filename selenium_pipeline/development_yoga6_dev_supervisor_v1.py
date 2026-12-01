"""Bounded Yoga6-only DEV scheduler entry point with durable candidate receipts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid

from .development_continuity_executor_v71 import _atomic_json, _exclusive
from .development_windows_job_v1 import run as run_windows_job
from .development_yoga6_dev_worker_v1 import (
    ASSETS, CODEX_VERSION, EFFORT, MODEL, MODEL_PERIOD, asset, clean_env, codex_env,
    codex_profile, digest, evaluate, git, local_file, probe_codex, require, windows_user_sid,
)
from .recovery_registry import lookup_mechanism

BRANCH = "work/yoga6-persistent-supervisor-v1"
INITIAL_BASE = "f8cf2066cfab7edfea9fd33abfccfc82eb9b51b9"
INITIAL_MAIN = "56b3c82f143b794a09a2a45459d98be7f5ecfbb3"
MODULE = "selenium_pipeline.development_yoga6_dev_supervisor_v1"
KIND = "yoga6_dev_code_supervisor"
RECOVERY = "RECONCILE_ONE_PINNED_DEV_CLAIM_AND_DISPATCH_NEXT_INDEPENDENT_CODE_TASK"
RUNTIME_FILES = (
    "selenium_pipeline/__init__.py",
    "selenium_pipeline/development_continuity_executor_v71.py",
    "selenium_pipeline/development_continuity_recovery_registry_v71.json",
    "selenium_pipeline/development_persistent_selenium_author_v1.py",
    "selenium_pipeline/development_windows_job_v1.py",
    "selenium_pipeline/development_yoga6_dev_supervisor_v1.py",
    "selenium_pipeline/development_yoga6_dev_worker_v1.py",
    "selenium_pipeline/recovery_registry.py",
    "selenium_pipeline/recovery_registry_v1.json",
    "scripts/Install-Yoga6DevSupervisor.ps1",
    "scripts/Invoke-Yoga6DevSupervisor.ps1",
    "scripts/Uninstall-Yoga6DevSupervisor.ps1",
    "tests/test_development_yoga6_dev_supervisor_v1.py",
)
SCHEDULE_PERIOD = 30 * 60
MAX_DISPATCH = 4
LIVE_DISPATCH_LIMIT = 2
MAX_ATTEMPTS = 2
MODEL_POLICY = {"model": MODEL, "model_effort": EFFORT, "model_max_launches_per_rolling_24h": 1,
                "gemini_browser_sends": 0, "paid_gemini_api_calls": 0,
                "student_publication_authorized": False}
AUTH_STORES = ("file", "keyring", "auto")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
TOKEN = re.compile(r"[0-9a-f]{32}\Z")
TASK_ID = re.compile(r"[a-z][a-z0-9_]{5,55}\Z")
TARGET = re.compile(r"selenium_pipeline/[a-z0-9_]+\.py\Z")
TEST = re.compile(r"tests/test_[a-z0-9_]+\.py\Z")


def packed(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def save(path, body):
    _atomic_json(path, {"sha256": digest(packed(body)), "body": body})


def read(path):
    data = json.loads(local_file(path))
    require(type(data) is dict and set(data) == {"sha256", "body"}
            and type(data["body"]) is dict and data["sha256"] == digest(packed(data["body"])),
            f"Invalid checksum for {path.name}; preserve original journal")
    return data["body"]


def checkout(root, head):
    require(os.name == "nt" and socket.gethostname().casefold() == "yoga6",
            "This supervisor is restricted to Windows on YOGA6")
    require(root.name == "supervisor-dev" and root.resolve() == root,
            "Expected the isolated supervisor-dev workspace")
    current = git(root, "rev-parse", "HEAD").decode().strip()
    branch = git(root, "symbolic-ref", "--short", "HEAD").decode().strip()
    top = Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    git_dir = Path(git(root, "rev-parse", "--absolute-git-dir").decode().strip()).resolve()
    require(top == root and git_dir == root / ".git" and SHA40.fullmatch(head)
            and current == head and branch == BRANCH,
            "Exact DEV checkout branch or commit changed")
    git(root, "merge-base", "--is-ancestor", INITIAL_BASE, head)


def catalog(root, head):
    path = root / ASSETS / "catalog.json"
    raw = local_file(path)
    data = json.loads(raw)
    require(set(data) == {"version", "base", "reviewed_main", "tasks"}
            and data["version"] == 1 and data["base"] == INITIAL_BASE
            and data["reviewed_main"] == INITIAL_MAIN
            and type(data["tasks"]) is list and 2 <= len(data["tasks"]) <= 64,
            "Invalid reviewed DEV catalog")
    known, targets = set(), set()
    for task in data["tasks"]:
        target = (task["source_commit"], task["target"])
        require(set(task) == {"id", "title", "lane", "target", "source_commit", "input", "test",
                              "regressions", "depends_on"}
                and TASK_ID.fullmatch(task["id"]) and task["id"] not in known
                and task["lane"] in {"offline_patch", "codex"}
                and TARGET.fullmatch(task["target"]) and SHA40.fullmatch(task["source_commit"])
                and target not in targets
                and type(task["regressions"]) is list and 1 <= len(task["regressions"]) <= 5
                and all(TEST.fullmatch(name) for name in task["regressions"])
                and type(task["depends_on"]) is list and set(task["depends_on"]) <= known,
                "Unreviewed, duplicate or unsafe DEV task")
        for key in ("input", "test"):
            asset(root, task[key])
        known.add(task["id"])
        targets.add(target)
    for revision in sorted({revision for revision, _ in targets}):
        git(root, "merge-base", "--is-ancestor", INITIAL_BASE, revision)
        git(root, "merge-base", "--is-ancestor", revision, head)
    return data, digest(raw)


def guard_registry():
    require(lookup_mechanism(KIND, "YOGA6_DEV_EXIT_WITH_ELIGIBLE_CODE_WORK") == RECOVERY,
            "Missing executable Yoga6 DEV recovery registration")


def identity_files(root):
    return {name: digest(local_file(root / name)) for name in RUNTIME_FILES}


def manifest(root, head, binary, auth_store="file"):
    checkout(root, head)
    guard_registry()
    _, catalog_sha = catalog(root, head)
    owner_sid = windows_user_sid()
    executable = None
    if binary is not None:
        require(binary.is_absolute() and binary.resolve() == binary
                and binary.name.casefold() == "codex.exe" and auth_store in AUTH_STORES,
                "Supply the absolute native Codex executable")
        profile, home = codex_profile(owner_sid)
        executable = {"path": str(binary), "sha256": executable_sha(binary),
                      "owner_sid": owner_sid, "profile": str(profile), "home": str(home),
                      "auth_store": auth_store, "version": CODEX_VERSION}
    return {"version": 1, "machine": "YOGA6", "root": str(root), "head": head,
            "branch": BRANCH, "base": INITIAL_BASE, "catalog_sha256": catalog_sha,
            "python": str(Path(sys.executable).resolve()), "codex": executable,
            "runtime": identity_files(root), "owner_sid": owner_sid, **MODEL_POLICY}


def executable_sha(binary):
    require(binary.is_file() and binary.resolve() == binary, "Missing native Codex binary")
    import hashlib
    with binary.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def state_root(root):
    path = root.parent / "y6dev"
    require(path.resolve() == path.absolute(), "DEV state path is redirected")
    return path


class Supervisor:
    module = MODULE

    def __init__(self, root, spec, state, *, proof=False):
        checkout(root, spec["head"])
        guard_registry()
        roadmap, sha = catalog(root, spec["head"])
        require(spec["version"] == 1 and spec["machine"] == "YOGA6"
                and spec["owner_sid"] == windows_user_sid()
                and all(type(spec[key]) is type(expected) and spec[key] == expected
                        for key, expected in MODEL_POLICY.items())
                and spec["root"] == str(root) and spec["base"] == INITIAL_BASE
                and spec["branch"] == BRANCH and spec["catalog_sha256"] == sha
                and spec["runtime"] == identity_files(root)
                and spec["python"] == str(Path(sys.executable).resolve()),
                "Execution manifest no longer matches reviewed DEV source")
        self.root = root
        self.spec = spec
        self.state = state
        self.proof = proof
        self.binary = None
        if not proof and spec["codex"]:
            identity = spec["codex"]
            binary = Path(identity["path"])
            require(identity["owner_sid"] == spec["owner_sid"]
                    and identity["auth_store"] in AUTH_STORES and identity["version"] == CODEX_VERSION
                    and binary.name.casefold() == "codex.exe" and binary.is_absolute(),
                    "Native Codex manifest identity changed")
            try:
                if executable_sha(binary) == identity["sha256"]:
                    self.binary = binary
            except (OSError, ValueError):
                # Keep independently eligible offline repairs running.
                pass
        self.tasks = {task["id"]: task for task in roadmap["tasks"]}
        self.identity = {"machine": "YOGA6", "root": str(root), "branch": BRANCH,
                         "base": INITIAL_BASE, "proof": proof}
        self.checkpoint = state / "checkpoint.json"
        self.attempts = state / "a"

    def load(self):
        anchor = self.state / "identity.json"
        if not self.checkpoint.exists():
            require(not anchor.exists() and not self.attempts.exists(),
                    "Checkpoint missing while original claims may exist")
            save(anchor, self.identity)
            ledger = {"identity": self.identity, "tasks": {}, "last_dispatch_epoch": None,
                      "stop": None, "next_task": None, "codex_retry_after": 0}
        else:
            ledger = read(self.checkpoint)
            require(ledger["identity"] == read(anchor) == self.identity,
                    "DEV state belongs to another checkout or execution mode")
        self.restore_tasks(ledger)
        require(set(ledger["tasks"]) <= set(self.tasks),
                "Existing task disappeared from the reviewed DEV catalog")
        for name, task in self.tasks.items():
            row = self.task_row(ledger, name, task)
            expected = digest(packed(task))
            require(row["spec"] == expected and row["status"] in {
                "eligible", "running", "verified", "quarantined", "retry_after"},
                "Review required for changed task identity or journal disposition")
            require(len(row["attempts"]) <= MAX_ATTEMPTS, "Invalid persisted retry budget")
            for claim in row["attempts"]:
                require(TOKEN.fullmatch(claim["token"]), "Invalid attempt token in journal")
                if claim.get("receipt_sha256"):
                    self.receipt(name, claim)
        return ledger

    def restore_tasks(self, ledger):
        pass

    def task_row(self, ledger, name, task):
        return ledger["tasks"].setdefault(
            name, {"spec": digest(packed(task)), "status": "eligible", "attempts": []})

    def check_source(self):
        checkout(self.root, self.spec["head"])

    def replenish(self, ledger):
        return None

    def evaluate_task(self, task, attempt, report, mark_launch):
        return evaluate(self.root, task, task["source_commit"], attempt, self.spec["codex"],
                        report, mark_launch)

    def dispatch_limit(self):
        return MAX_DISPATCH if self.proof else LIVE_DISPATCH_LIMIT

    def cycle_status(self, ledger, stop, pending, discovery):
        return stop

    def save_invocation(self, manifest_sha, result):
        completed = self.state / "last-completed.json"
        if completed.exists():
            save(self.state / "previous-completed.json", read(completed))
        save(completed, {
            "pid": os.getpid(), "epoch": int(time.time()), "manifest_sha256": manifest_sha,
            "owner_sid": self.spec.get("owner_sid"), "result": result})

    def attempt_dir(self, claim):
        path = self.attempts / claim["token"]
        require(path.resolve() == path.absolute(), "DEV attempt path is redirected")
        return path

    def receipt(self, name, claim):
        path = self.attempt_dir(claim)
        receipt = path / "receipt.json"
        if not receipt.exists():
            require(not claim.get("receipt_sha256"), "Original child receipt is missing")
            return None
        if "receipt_sha256" in claim:
            require(claim["receipt_sha256"] == digest(local_file(receipt)),
                    "Original child receipt SHA changed")
        report = read(receipt)
        binding = {k: claim[k] for k in ("token", "epoch", "head", "spec", "manifest_sha256")
                   if k in claim}
        require(report["binding"] == binding and report["task"] == name,
                "Child receipt does not match its immutable claim")
        if "model_launch_sha256" in claim:
            require(digest(local_file(path / "model_launch.json")) == claim["model_launch_sha256"],
                    "Original model launch ledger changed")
        if report["status"] == "verified":
            require(report["tests"]["exit_code"] == 0 and report["tests"]["passed"] >= 2
                    and report["diff_sha256"] == digest(local_file(path / "candidate.diff"))
                    and report["after_sha256"] == digest(local_file(path / "source" /
                                                                  self.tasks[name]["target"])),
                    "Verified candidate evidence changed")
            for stem, field in (("baseline", "baseline_test"), ("tests", "tests")):
                for stream in ("stdout", "stderr"):
                    path_log = path / f"{stem}.{stream}"
                    require(path_log.is_file() and path_log.resolve() == path_log
                            and path_log.stat().st_size <= 2_000_000
                            and digest(path_log.read_bytes()) == report[field][f"{stream}_sha256"],
                            "Verified regression log changed")
        return report

    def eligibility(self, name, ledger, now):
        task, row = self.tasks[name], ledger["tasks"][name]
        if row["status"] in {"verified", "quarantined"}:
            return row["status"], None
        if any(ledger["tasks"][dep]["status"] != "verified" for dep in task["depends_on"]):
            return "PREREQUISITE_NOT_VERIFIED", None
        if task["lane"] == "codex":
            if self.binary is None:
                return ("OFFLINE_PROOF_MODE" if self.proof else "PINNED_CODEX_BINARY_UNAVAILABLE"), None
            own = row["attempts"][-1]["token"] if row["status"] == "running" else None
            owner_retry = self.model_retry_after(ledger, own)
            task_retry = row["retry_after"] if row["status"] == "retry_after" else 0
            if max(task_retry, owner_retry) > now:
                reason = row["reason"] if task_retry >= owner_retry else "MODEL_BACKOFF_OR_ROLLING_BUDGET"
                return reason, max(task_retry, owner_retry)
        return "eligible", None

    def model_retry_after(self, ledger, own_token):
        claims = [max(claim["epoch"], claim.get("launch_epoch", 0))
                  for name, row in ledger["tasks"].items() if self.tasks[name]["lane"] == "codex"
                  for claim in row["attempts"] if claim["token"] != own_token]
        return max(ledger["codex_retry_after"], max(claims, default=-MODEL_PERIOD) + MODEL_PERIOD)

    def finalize(self, name, ledger, report, now):
        row = ledger["tasks"][name]
        claim = row["attempts"][-1]
        row["reason"] = report["reason"]
        path = self.attempt_dir(claim)
        claim["receipt_sha256"] = digest(local_file(path / "receipt.json"))
        launch = path / "model_launch.json"
        if launch.exists():
            require(self.tasks[name]["lane"] == "codex", "Offline task reserved a model launch")
            claim["launch_epoch"] = read(launch)["epoch"]
            claim["model_launch_sha256"] = digest(local_file(launch))
        else:
            require("codex" not in report, "Model call evidence missing its original reservation")
        row["status"] = report["status"]
        provider_time = report.get("codex", {}).get("provider_retry_after", 0)
        if report["reason"] == "CODEX_USAGE_LIMIT":
            ledger["codex_retry_after"] = max(ledger["codex_retry_after"], provider_time)
        if (report["reason"] in {"CODEX_USAGE_LIMIT", "CHATGPT_AUTH_UNAVAILABLE"}
                and len(row["attempts"]) < MAX_ATTEMPTS):
            row["status"] = "retry_after"
            row["retry_after"] = max(now + MODEL_PERIOD, provider_time)
        save(self.checkpoint, ledger)

    def run(self, manifest_path, manifest_sha):
        self.state.mkdir(parents=True, exist_ok=True)
        with _exclusive(self.state):
            ledger = self.load()
            now = int(time.time())
            dispatches = []
            reconciled = []
            observation = self.state / "last-invocation.json"
            prior = read(observation)["epoch"] if observation.exists() else None
            missed = prior is not None and now - prior > 2 * SCHEDULE_PERIOD
            save(observation, {"epoch": now, "pid": os.getpid(), "manifest_sha256": manifest_sha})
            for name, row in ledger["tasks"].items():
                if row["status"] != "running":
                    continue
                claim = row["attempts"][-1]
                attempt = self.attempt_dir(claim)
                with _exclusive(attempt):
                    report = self.receipt(name, claim)
                    started_file = attempt / "started.json"
                    if report is None and (started_file.exists() or (attempt / "model_launch.json").exists()):
                        report = {
                            "binding": dict(claim), "task": name, "status": "quarantined",
                            "reason": "INTERRUPTED_WORKER_UNCERTAIN_NO_REPLAY",
                            "started": read(started_file) if started_file.exists() else None,
                        }
                        save(attempt / "receipt.json", report)
                if report is not None:
                    self.finalize(name, ledger, report, now)
                    reconciled.append({"task": name, "claim": claim["token"], "reason": report["reason"]})
            dispatched = set()
            discovery = None
            while True:
                now = int(time.time())
                name = next((name for name in self.tasks if name not in dispatched
                             and self.eligibility(name, ledger, now)[0] == "eligible"), None)
                if name is None and discovery is None:
                    discovery = self.replenish(ledger)
                    name = next((name for name in self.tasks if name not in dispatched
                                 and self.eligibility(name, ledger, now)[0] == "eligible"), None)
                if name is None or len(dispatches) >= self.dispatch_limit():
                    break
                self.check_source()
                row = ledger["tasks"][name]
                resumed = row["status"] == "running"
                if not resumed:
                    now = int(time.time())
                    row["attempts"].append({"token": uuid.uuid4().hex, "epoch": now,
                                            "head": self.spec["head"], "spec": row["spec"],
                                            "manifest_sha256": manifest_sha})
                    row["status"] = "running"
                    ledger["last_dispatch_epoch"] = now
                    save(self.checkpoint, ledger)
                claim = row["attempts"][-1]
                require(claim["manifest_sha256"] == manifest_sha,
                        "Pending DEV claim belongs to the original approved manifest")
                attempt = self.attempt_dir(claim)
                attempt.mkdir(parents=True, exist_ok=True)
                command = [sys.executable, "-B", "-s", "-m", self.module, "_worker",
                           str(manifest_path), manifest_sha, name, claim["token"]]
                if self.proof:
                    command.append("--proof")
                try:
                    with (attempt / "worker.log").open("ab") as out:
                        code = run_windows_job(command, cwd=self.root, env=clean_env(),
                                               stdout=out, stderr=out, timeout=350)
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    code = None
                    failure = f"WORKER_PROCESS_UNAVAILABLE_{type(exc).__name__}"
                else:
                    failure = "WORKER_EXIT_WITHOUT_VALID_RECEIPT"
                with _exclusive(attempt):
                    report = self.receipt(name, claim)
                    if report is None:
                        started = attempt / "started.json"
                        report = {"binding": dict(claim), "task": name, "status": "quarantined",
                                  "reason": failure, "started": read(started) if started.exists() else None}
                        save(attempt / "receipt.json", report)
                dispatches.append({"task": name, "claim": claim["token"], "worker_exit": code,
                                   "started": report.get("started"), "resumed": resumed,
                                   "status": report["status"]})
                self.finalize(name, ledger, report, int(time.time()))
                dispatched.add(name)

            pending = [{"task": name, "reason": reason, "retry_after": after}
                       for name in self.tasks
                       for reason, after in [self.eligibility(name, ledger, now)]
                       if reason not in {"verified", "quarantined"}]
            next_item = next((item for item in pending if item["reason"] == "eligible"),
                             pending[0] if pending else None)
            stop = ("DISPATCH_BOUND_REACHED" if next_item and next_item["reason"] == "eligible"
                    else "NO_ELIGIBLE_TASKS" if pending else "REVIEWED_CODE_QUEUE_EXHAUSTED")
            stop = self.cycle_status(ledger, stop, pending, discovery)
            if ledger["stop"] != stop or ledger["next_task"] != next_item or dispatches:
                ledger.update(stop=stop, next_task=next_item)
                save(self.checkpoint, ledger)
            result = {"source_head": self.spec["head"],
                    "base": self.identity.get("base", INITIAL_BASE), "stop": stop,
                    "next_task": next_item, "tasks": {
                        name: {"status": row["status"], "reason": row.get("reason"),
                               "attempts": len(row["attempts"])}
                        for name, row in ledger["tasks"].items()},
                    "dispatches": dispatches, "reconciled": reconciled, "observed_scheduler_gap": missed,
                    "running": False, "student_publication_authorized": False,
                    "academic_acceptance": "UNKNOWN"}
            if discovery is not None:
                result["discovery"] = discovery
            self.save_invocation(manifest_sha, result)
            return result

    def work(self, name, token, manifest_sha):
        row = read(self.checkpoint)["tasks"][name]
        claim = row["attempts"][-1]
        require(row["status"] == "running" and claim["token"] == token
                and claim["head"] == self.spec["head"] and claim["manifest_sha256"] == manifest_sha
                and claim["spec"] == digest(packed(self.tasks[name])),
                "Worker does not own the original DEV claim")
        attempt = self.attempt_dir(claim)
        with _exclusive(attempt):
            require(not (attempt / "started.json").exists() and self.receipt(name, claim) is None,
                    "Original child already owns or finished the same claim")
            started = {"pid": os.getpid(), "epoch": int(time.time())}
            save(attempt / "started.json", started)
            task = self.tasks[name]
            report = {"binding": dict(claim), "task": name, "started": started,
                      "lane": task["lane"], "base": task["source_commit"], "status": "quarantined",
                      "gemini_browser_sends": 0, "paid_gemini_api_calls": 0,
                      "student_publication_authorized": False, "academic_acceptance": "UNKNOWN"}

            def mark_launch(prompt_sha):
                launch = attempt / "model_launch.json"
                require(not launch.exists(), "Original model launch is already reserved")
                now = int(time.time())
                ledger = read(self.checkpoint)
                require(self.model_retry_after(ledger, token) <= now, "Rolling model budget is closed")
                save(launch, {"epoch": now, "prompt_sha256": prompt_sha,
                              "model": MODEL, "effort": EFFORT, "session_id": None,
                              "cost": None, "provider_request_count": None})

            try:
                require(task["lane"] != "codex" or self.binary is not None,
                        "Pinned Codex binary unavailable; model start disallowed")
                failure = self.evaluate_task(task, attempt, report, mark_launch)
                report["reason"] = failure or "TESTED_LOCAL_CANDIDATE_EXACT_HEAD_CI_PENDING"
                if not failure:
                    report["status"] = "verified"
            except (OSError, ValueError, subprocess.SubprocessError, SyntaxError) as exc:
                report["reason"] = f"WORKER_VERIFICATION_FAILED_{type(exc).__name__}"
                report["detail"] = str(exc)[:450]
            save(attempt / "receipt.json", report)
            return 0 if report["status"] == "verified" else 2


def check_proof(root, spec, state, manifest_sha):
    proof = Supervisor(root, spec, state / ("p-" + manifest_sha[:12]), proof=True)
    require(proof.checkpoint.is_file(), "Offline proof checkpoint is missing")
    with _exclusive(proof.state):
        ledger = proof.load()
    required = [name for name, task in proof.tasks.items() if task["lane"] == "offline_patch"]
    require(len(required) >= 2 and all(
        ledger["tasks"][name]["status"] == "verified"
        and len(ledger["tasks"][name]["attempts"]) == 1
        and ledger["tasks"][name]["attempts"][0]["manifest_sha256"] == manifest_sha
        for name in required), "Verified receipts are required for the reviewed offline repairs")
    return {"offline_proof_verified": True, "tasks": required}


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("--head", required=True)
    prepare.add_argument("--codex-exe", type=Path)
    prepare.add_argument("--codex-auth-store", choices=AUTH_STORES, default="file")
    for action in ("run", "_worker", "check-proof", "probe-codex"):
        cmd = sub.add_parser(action)
        cmd.add_argument("manifest", type=Path)
        cmd.add_argument("sha256")
        if action in {"run", "_worker"}:
            cmd.add_argument("--proof", action="store_true")
        if action == "_worker":
            cmd.add_argument("name")
            cmd.add_argument("token")
    args = cli.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        state = state_root(root)
        if args.action == "prepare":
            spec = manifest(root, args.head, args.codex_exe, args.codex_auth_store)
            path = state / "manifests" / (digest(packed(spec)) + ".json")
            if not path.exists():
                save(path, spec)
            require(read(path) == spec, "Existing approval manifest changed")
            result = {"manifest": str(path), "sha256": digest(local_file(path)),
                      "prepared_offline": True}
        else:
            require(args.manifest.parent == state / "manifests"
                    and args.sha256 == digest(local_file(args.manifest)),
                    "Expected the exact local DEV approval manifest")
            spec = read(args.manifest)
            if args.action == "check-proof":
                result = check_proof(root, spec, state, args.sha256)
            else:
                proof = getattr(args, "proof", False)
                journal = state / ("p-" + args.sha256[:12] if proof else "live")
                controller = Supervisor(root, spec, journal, proof=proof)
                if args.action == "_worker":
                    return controller.work(args.name, args.token, args.sha256)
                if not proof:
                    check_proof(root, spec, state, args.sha256)
                if args.action == "probe-codex":
                    require(controller.binary is not None, "Native Codex is absent from this manifest")
                    identity = spec["codex"]
                    env = codex_env(identity)
                    with tempfile.TemporaryDirectory(prefix="codex-probe-", dir=state) as room:
                        result = probe_codex(controller.binary, Path(room), env, identity["auth_store"])
                    result.update(owner_sid=spec["owner_sid"], manifest_sha256=args.sha256,
                                  codex_home=identity["home"], epoch=int(time.time()))
                    save(state / f"codex-probe-{args.sha256[:12]}.json", result)
                    print(json.dumps(result, indent=2))
                    return 0 if result["status"] == "CHATGPT_AUTHENTICATED" else 2
                result = controller.run(args.manifest, args.sha256)
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError,
            subprocess.SubprocessError) as exc:
        print(json.dumps({"stop": "DEV_EXECUTION_HELD", "error": type(exc).__name__,
                          "detail": str(exc)[:450]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
