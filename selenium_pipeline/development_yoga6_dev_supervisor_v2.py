"""Yoga6 DEV scheduler with exact-source, provider-free queue replenishment."""

import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid

from . import development_yoga6_dev_discovery_v2 as discovery
from . import development_yoga6_dev_supervisor_v1 as v1
from .development_yoga6_dev_worker_v1 import digest, git, local_file, require, windows_user_sid
from .recovery_registry import lookup_mechanism


BRANCH = "work/yoga6-queue-replenishment-v4"
BASE = "6c8db7065014af9d546e3278df36202f2ce10d92"
MODULE = "selenium_pipeline.development_yoga6_dev_supervisor_v2"
SIGNATURE = "YOGA6_DEV_QUEUE_EXHAUSTED_WITH_REPRODUCIBLE_ENGINEERING_DEFECT"
ERRORS = (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError,
          discovery.ElementTree.ParseError)
RUNTIME = (
    *v1.RUNTIME_FILES, str(discovery.RULES.as_posix()),
    "selenium_pipeline/development_yoga6_dev_discovery_v2.py",
    "selenium_pipeline/development_yoga6_dev_supervisor_v2.py",
    "selenium_pipeline/development_yoga6_dev_upgrade_v2.py",
    "scripts/Switch-Yoga6DevSupervisorV2.ps1",
    "tests/test_development_yoga6_dev_supervisor_v2.py",
)


def attest(root, head, *, proof):
    require(os.name == "nt" and socket.gethostname().casefold() == "yoga6",
            "V2 DEV is restricted to Windows on Yoga6")
    require(root.name == "queue-replenishment-dev-v4" and root.resolve() == root
            and Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve() == root
            and Path(git(root, "rev-parse", "--absolute-git-dir").decode().strip()).resolve() == root / ".git",
            "Expected the isolated V4 repository")
    require(v1.SHA40.fullmatch(head) and git(root, "rev-parse", "HEAD").decode().strip() == head
            and git(root, "symbolic-ref", "--short", "HEAD").decode().strip() == BRANCH,
            "STALE_DEV_HEAD_OR_BRANCH")
    git(root, "merge-base", "--is-ancestor", BASE, head)
    if not proof:
        require(not git(root, "status", "--porcelain=v1", "--untracked-files=all",
                        "--ignore-submodules=none"), "Native V2 requires a clean exact Git revision")


def isolated_state(root, directory):
    require(directory.is_absolute() and directory.resolve() == directory
            and directory.parent == root.parent and directory.name.startswith("y6v2-")
            and directory.name != "y6v2-", "Expected a dedicated sibling V2 state directory")


def manifest(root, head, directory, *, proof, source_head=None):
    attest(root, head, proof=proof)
    isolated_state(root, directory)
    source_head = source_head or head
    require(v1.SHA40.fullmatch(source_head) and (proof or source_head == head),
            "Only provider-free proof may probe an ancestor fixture")
    git(root, "merge-base", "--is-ancestor", BASE, source_head)
    git(root, "merge-base", "--is-ancestor", source_head, head)
    rules = discovery.load_rules(root)
    assets = {discovery.ASSETS / row["task"][key]["file"]
              for row in rules.values() for key in ("test", "input")}
    files = {name: digest(local_file(root / name))
             for name in (*RUNTIME, *(p.as_posix() for p in sorted(assets)))}
    require(lookup_mechanism(v1.KIND, SIGNATURE) == discovery.RECOVERY,
            "Missing executable replenishment recovery rule")
    return {"version": 2, "root": str(root), "state": str(directory),
            "head": head, "source_head": source_head, "branch": BRANCH, "owner_sid": windows_user_sid(),
            "python": str(Path(sys.executable).resolve()), "proof": proof,
            "runtime": files, "codex": None, **v1.MODEL_POLICY}


class Supervisor(v1.Supervisor):
    module = MODULE

    def __init__(self, root, spec):
        require(type(spec["proof"]) is bool, "Invalid V2 proof scope")
        directory = Path(spec["state"])
        require(spec == manifest(root, spec["head"], directory, proof=spec["proof"],
                                 source_head=spec["source_head"]),
                "V2 manifest identity, runtime or policy changed")
        self.root = root
        self.spec = spec
        self.proof = spec["proof"]
        self.binary = None
        self.state = directory / "journal"
        require(self.state.resolve() == self.state, "V2 journal was redirected")
        self.attempts = self.state / "a"
        self.checkpoint = self.state / "checkpoint.json"
        self.identity = {"version": 2, "machine": "YOGA6", "root": str(root), "branch": BRANCH,
                         "owner_sid": spec["owner_sid"], "base": BASE, "proof": self.proof}
        self.rules = discovery.load_rules(root)
        self.legacy = {} if self.proof else {task["id"]: task for task in
                                             v1.catalog(root, spec["head"])[0]["tasks"]}
        require(self.legacy.keys().isdisjoint(self.rules), "Discovery ID reuses a legacy task")
        self.tasks = dict(self.legacy)
        self.admissions = {}

    def check_source(self):
        attest(self.root, self.spec["head"], proof=self.proof)

    def dispatch_limit(self):
        return v1.LIVE_DISPATCH_LIMIT

    def save_invocation(self, manifest_sha, result):
        path = self.state / "invocations.json"
        previous = v1.read(path)["current"] if path.exists() else None
        entry = {"pid": os.getpid(), "epoch": int(time.time()), "manifest_sha256": manifest_sha,
                 "owner_sid": self.spec["owner_sid"], "result": result}
        v1.save(path, {"previous": previous, "current": entry})

    def load(self):
        if not self.checkpoint.exists():
            require(self.proof, "Missing attested V1 journal migration")
            anchor = self.state / "identity.json"
            require(not any(p.name not in {"identity.json", "executor.lock"}
                            for p in self.state.iterdir()), "Original V2 claims may exist")
            if not anchor.exists():
                v1.save(anchor, self.identity)
            require(v1.read(anchor) == self.identity, "Original V2 identity changed")
            ledger = {"identity": self.identity, "tasks": {}, "last_dispatch_epoch": None,
                      "stop": None, "next_task": None, "codex_retry_after": 0,
                      "discovery_version": 2, "observations": {}, "admissions": {}}
            v1.save(self.checkpoint, ledger)
        return super().load()

    def restore_tasks(self, ledger):
        require(ledger["identity"] == self.identity and ledger["discovery_version"] == 2
                and self.legacy.keys() <= ledger["tasks"].keys()
                and all(ledger["tasks"][name]["status"] == "verified" for name in self.legacy)
                and set(ledger["admissions"]) <= self.rules.keys(),
                "V2 recovery requires the original verified tasks and known admissions")
        self.tasks = dict(self.legacy)
        self.admissions = ledger["admissions"]
        for name, rule in self.rules.items():
            if name in self.admissions:
                entry = self.admissions[name]
                task, body = self.unpack_proposal(name, rule, entry)
                require(body["branch"] == BRANCH and set(task["depends_on"]) <= self.tasks.keys()
                        and name in ledger["tasks"], "Missing original admission or dependency")
                self.tasks[name] = task

    def unpack_proposal(self, name, rule, entry):
        address = entry["proposal"]
        require(discovery.SHA256.fullmatch(address), "Invalid proposal address")
        body = v1.read(self.state / "proposals" / (address + ".json"))
        expected = discovery.proposal_body(rule, entry, body["red_evidence"])
        require(body == expected and body["id"] == name and body["fingerprint"] == entry["fingerprint"]
                and digest(v1.packed(body)) == address and v1.SHA40.fullmatch(body["head"]),
                "Proposal changed or is outside the approved catalog")
        red = body["red_evidence"]
        require(v1.TOKEN.fullmatch(red["run"]), "Invalid red witness location")
        discovery.verify_logs(self.state / "probes" / red["run"], "red", red["result"])
        return dict(rule["task"], source_commit=body["head"], proposal=address), body

    def eligibility(self, name, ledger, now):
        status, retry = super().eligibility(name, ledger, now)
        if name in self.admissions and status == "eligible":
            if self.admissions[name]["head"] != self.spec["source_head"]:
                return "STALE_ADMISSION_HEAD_REVIEW_REQUIRED", None
        return status, retry

    def replenish(self, ledger):
        self.check_source()
        source_head = self.spec["source_head"]
        by_head = ledger["observations"].setdefault(source_head, {})
        admitted = []
        deferred = []
        probes = 0
        for name, rule in self.rules.items():
            if name in self.admissions:
                continue
            if name not in by_head:
                if probes >= discovery.MAX_PROBES_PER_CYCLE:
                    deferred.append(name)
                    continue
                by_head[name] = self.observe(rule)
                probes += 1
                v1.save(self.checkpoint, ledger)
            observation = by_head[name]
            if observation["status"] != "DEFECT_REPRODUCED":
                continue
            if any(dep not in ledger["tasks"] or ledger["tasks"][dep]["status"] == "quarantined"
                   for dep in rule["task"]["depends_on"]):
                continue
            # Authority comes from the executable's pinned rules. The proposal
            # is only data, and can never introduce a command or a provider.
            binding = {"head": source_head, "branch": BRANCH}
            proposal = discovery.proposal_body(rule, binding, observation["red"])
            address = discovery.archive_pin(self.state / "proposals", proposal)
            entry = {key: proposal[key] for key in ("head", "branch", "fingerprint")}
            entry["proposal"] = address
            task, _ = self.unpack_proposal(name, rule, entry)
            self.admissions[name] = entry
            self.tasks[name] = task
            self.task_row(ledger, name, task)
            v1.save(self.checkpoint, ledger)
            admitted.append(name)
        return {"admitted": admitted, "source_head": source_head,
                "deferred_probes": deferred,
                "observations": {name: row["status"]
                                                       for name, row in by_head.items()},
                "external_sources": "REVIEW_REQUIRED_FOR_GITHUB_OR_NEW_EVIDENCE",
                "provider": discovery.PROVIDER}

    def observe(self, rule):
        try:
            source_status = discovery.check_source(self.root, self.spec["source_head"], rule)
            if source_status != "SOURCE_PIN_VERIFIED":
                return {"status": source_status}
            folder = self.state / "probes" / uuid.uuid4().hex
            require(folder.resolve() == folder, "Independent probe folder redirected")
            folder.mkdir(parents=True)
            result, reproduced = discovery.red_probe(self.root, self.spec["source_head"], rule, folder)
            return {"status": "DEFECT_REPRODUCED" if reproduced else "BASELINE_PROOF_QUARANTINED",
                    "red": {"run": folder.name, "result": result}}
        except ERRORS as exc:
            return {"status": "SOURCE_OR_PROBE_HELD_REVIEW_REQUIRED", "error": type(exc).__name__}

    def cycle_status(self, ledger, stop, pending, report):
        if report is None:
            return stop
        if stop == "REVIEWED_CODE_QUEUE_EXHAUSTED":
            review = any(value != "REPAIR_ALREADY_PRESENT" and name not in self.admissions
                         for name, value in report["observations"].items())
            stop = ("SOURCE_PROBE_BOUND_REACHED" if report["deferred_probes"] else
                    "REVIEW_GATE_HELD" if review else "NO_SAFE_NEW_CODE_CANDIDATE")
        blocked = {"head": self.spec["head"], "stop": stop, "pending": pending,
                   "observations": report["observations"], "deferred_probes": report["deferred_probes"],
                   "quarantined": {name: row.get("reason") for name, row in ledger["tasks"].items()
                                   if row["status"] == "quarantined"}}
        key = digest(v1.packed(blocked))
        previous = ledger.get("discovery_blocker", {})
        repeats = min(previous["repeats"] + 1, 1_000_000) if previous.get("sha256") == key else 1
        ledger["discovery_blocker"] = report["blocker"] = {
            "sha256": key, "repeats": repeats,
            "escalate": repeats >= 2 and stop not in {
                "DISPATCH_BOUND_REACHED", "SOURCE_PROBE_BOUND_REACHED"}}
        v1.save(self.checkpoint, ledger)
        return stop

    def work(self, name, token, manifest_sha):
        self.restore_tasks(v1.read(self.checkpoint))
        require(name in self.admissions and self.spec["source_head"] == self.admissions[name]["head"],
                "Worker task lacks a current reviewed V2 admission")
        return super().work(name, token, manifest_sha)

    def evaluate_task(self, task, attempt, report, mark_launch):
        require(task["lane"] == "offline_patch" and self.spec["codex"] is None,
                "V2 admission cannot spend provider budget")
        return discovery.evaluate(self.root, task, self.rules[task["id"]], attempt, report)

    def receipt(self, name, claim):
        report = super().receipt(name, claim)
        if name in self.admissions and report and report["status"] == "verified":
            attempt = self.attempt_dir(claim)
            require(digest(local_file(attempt / "review.diff")) == report["review_diff_sha256"]
                    and digest(local_file(attempt / "source" / self.rules[name]["test_file"]))
                    == report["test_sha256"], "Original source/test review evidence changed")
            require(not (attempt / "model_launch.json").exists(), "V2 offline budget changed")
            discovery.verify_logs(attempt, "baseline", report["baseline_test"])
            discovery.verify_logs(attempt, "tests", report["tests"])
        return report


def load_manifest(root, path, sha):
    require(sha == digest(local_file(path)), "V2 manifest SHA changed")
    spec = v1.read(path)
    state = Path(spec["state"])
    isolated_state(root, state)
    require(path == manifest_path(spec), "V2 manifest path changed")
    return spec


def manifest_path(spec):
    return Path(spec["state"]) / ("manifest-" + digest(v1.packed(spec)) + ".json")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("prepare")
    prepare.add_argument("state", type=Path)
    prepare.add_argument("head")
    prepare.add_argument("--proof", action="store_true")
    prepare.add_argument("--fixture")
    for action in ("run", "_worker"):
        cmd = sub.add_parser(action)
        cmd.add_argument("manifest", type=Path)
        cmd.add_argument("sha")
        if action == "_worker":
            cmd.add_argument("name")
            cmd.add_argument("token")
            cmd.add_argument("--proof", action="store_true")
    args = cli.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        if args.action == "prepare":
            spec = manifest(root, args.head, args.state, proof=args.proof, source_head=args.fixture)
            path = manifest_path(spec)
            if not path.exists():
                v1.save(path, spec)
            require(v1.read(path) == spec, "Existing V2 approval manifest changed")
            result = {"manifest": str(path), "sha256": digest(local_file(path))}
        else:
            controller = Supervisor(root, load_manifest(root, args.manifest, args.sha))
            if args.action == "_worker":
                require(args.proof == controller.proof, "Worker proof mode changed")
                return controller.work(args.name, args.token, args.sha)
            result = controller.run(args.manifest, args.sha)
        print(json.dumps(result, indent=2))
        return 0
    except ERRORS as exc:
        print(json.dumps({"stop": "V2_DEV_EXECUTION_HELD", "error": type(exc).__name__,
                          "detail": str(exc)[:450]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
