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
from . import development_yoga6_dev_promotion as promotion
from . import development_yoga6_dev_scout_v1 as scout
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
    "selenium_pipeline/development_yoga6_dev_scout_v1.py",
    "selenium_pipeline/development_yoga6_dev_promotion.py",
    "selenium_pipeline/development_ci_gated_merge_v1.py",
    "selenium_pipeline/development_yoga6_dev_supervisor_v2.py",
    "selenium_pipeline/development_yoga6_dev_upgrade_v2.py",
    "scripts/Switch-Yoga6DevSupervisorV2.ps1",
    "tests/test_development_yoga6_dev_supervisor_v2.py",
    "tests/test_development_yoga6_dev_scout.py",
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


def manifest(root, head, directory, *, proof, source_head=None, codex=None, historical=False):
    current = head
    if historical:
        require(proof and v1.SHA40.fullmatch(head), "Only prior offline proof may be inspected")
        current = git(root, "rev-parse", "HEAD").decode().strip()
        git(root, "merge-base", "--is-ancestor", head, current)
    attest(root, current, proof=proof)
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
    require(lookup_mechanism(v1.KIND, "YOGA6_DEV_CATALOG_EXHAUSTED_AT_CURRENT_HEAD") ==
            "SCOUT_CURRENT_SOURCE_PROVE_RED_AND_ADVANCE_ONE_LEASED_QUEUE",
            "Missing executable source scout recovery rule")
    owner = windows_user_sid()
    if codex is not None:
        require(not proof and type(codex) is dict and set(codex) == {
                    "path", "sha256", "owner_sid", "profile", "home", "auth_store", "version", "task"}
                and codex["owner_sid"] == owner and codex["version"] == v1.CODEX_VERSION
                and codex["auth_store"] in v1.AUTH_STORES and v1.TASK_ID.fullmatch(codex["task"])
                and codex["task"].startswith("geometry_") and discovery.SHA256.fullmatch(codex["sha256"])
                and Path(codex["path"]).is_absolute() and Path(codex["path"]).name.lower() == "codex.exe",
                "Invalid explicit native Codex task authorization")
    return {"version": 2, "root": str(root), "state": str(directory),
            "head": head, "source_head": source_head, "branch": BRANCH, "owner_sid": owner,
            "python": str(Path(sys.executable).resolve()), "proof": proof,
            "scout_version": scout.VERSION,
            "runtime": files, "codex": codex, **v1.MODEL_POLICY}


def model_authorization(binary, task, auth_store):
    require(binary.is_absolute() and binary.resolve() == binary and binary.name.lower() == "codex.exe",
            "Supply the exact native Codex executable")
    owner = windows_user_sid()
    profile, home = v1.codex_profile(owner)
    return {"path": str(binary), "sha256": v1.executable_sha(binary), "owner_sid": owner,
            "profile": str(profile), "home": str(home), "auth_store": auth_store,
            "version": v1.CODEX_VERSION, "task": task}


class Supervisor(v1.Supervisor):
    module = MODULE

    def __init__(self, root, spec, *, historical=False):
        require(type(spec["proof"]) is bool, "Invalid V2 proof scope")
        directory = Path(spec["state"])
        require(spec == manifest(root, spec["head"], directory, proof=spec["proof"],
                                 source_head=spec["source_head"], codex=spec["codex"],
                                 historical=historical),
                "V2 manifest identity, runtime or policy changed")
        self.root = root
        self.spec = spec
        self.proof = spec["proof"]
        self.binary = None
        if spec["codex"]:
            binary = Path(spec["codex"]["path"])
            try:
                if v1.executable_sha(binary) == spec["codex"]["sha256"]:
                    self.binary = binary
            except (ValueError, OSError):
                pass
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
        self.generated = {}

    def check_source(self):
        attest(self.root, self.spec["head"], proof=self.proof)

    def run(self, manifest_path, manifest_sha):
        self.check_source()
        return super().run(manifest_path, manifest_sha)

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
        generated = {}
        if "scout" in ledger:
            generated = scout.restore(self.state / "scout-catalog", self.root, BRANCH, ledger["scout"])
        require(ledger["identity"] == self.identity and ledger["discovery_version"] == 2
                and self.legacy.keys() <= ledger["tasks"].keys()
                and all(ledger["tasks"][name]["status"] == "verified" for name in self.legacy)
                and self.rules.keys().isdisjoint(generated)
                and self.legacy.keys().isdisjoint(generated)
                and set(ledger["admissions"]) <= self.rules.keys() | generated.keys(),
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
        self.generated = {}
        for name, (rule, entry) in reversed(tuple(generated.items())):
            require(self.admissions.get(name) == entry and name in ledger["tasks"],
                    "Scout catalog admission and checkpoint disagree")
            self.tasks[name] = scout.task_for(rule, entry)
            self.generated[name] = rule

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
        entry = self.admissions.get(name)
        row = ledger["tasks"][name]
        if entry and row["status"] not in {"verified", "quarantined"}:
            if entry["head"] != self.spec["source_head"]:
                return "STALE_ADMISSION_HEAD_REVIEW_REQUIRED", None
            if entry.get("model_pin") != self.model_pin(name):
                return "ORIGINAL_CODEX_AUTHORIZATION_REQUIRED", None
            if row["status"] == "running" and self.spec.get("scout_version"):
                saved_sha = digest(local_file(manifest_path(self.spec)))
                if row["attempts"][-1]["manifest_sha256"] != saved_sha:
                    return "ORIGINAL_DISPATCH_MANIFEST_REQUIRED", None
        status, retry = super().eligibility(name, ledger, now)
        return status, retry

    def model_pin(self, name):
        authorization = self.spec.get("codex")
        if authorization and authorization["task"] == name:
            return digest(v1.packed(authorization))
        return None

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
        searched = None
        if self.spec.get("scout_version") == scout.VERSION and source_head == self.spec["head"]:
            searched = self.replenish_from_source(ledger)
            admitted.extend(searched["admitted"])
            deferred.extend(searched["deferred"])
        return {"admitted": admitted, "source_head": source_head, "scout": searched,
                "deferred_probes": deferred,
                "observations": {name: row["status"]
                                                       for name, row in by_head.items()},
                "external_sources": "REVIEW_REQUIRED_FOR_GITHUB_OR_NEW_EVIDENCE",
                "provider": discovery.PROVIDER}

    def replenish_from_source(self, ledger):
        head = self.spec["head"]
        state = ledger.setdefault("scout", {"version": scout.VERSION, "tip": None,
                                             "count": 0, "heads": {}})
        by_head = state["heads"].setdefault(head, {})
        result = {"admitted": [], "deferred": [], "observations": {}, "catalog_tip": state["tip"]}
        try:
            rules = scout.find_rules(self.root, head)
        except (SyntaxError, *ERRORS) as exc:
            result["observations"]["source_scan"] = f"SCOUT_SCAN_HELD_{type(exc).__name__}"
            return result
        probes = 0
        for rule in rules:
            name = rule["task"]["id"]
            if name in self.admissions:
                result["observations"][name] = "ORIGINAL_ADMISSION_PRESERVED"
                continue
            if name not in by_head:
                if probes == discovery.MAX_PROBES_PER_CYCLE:
                    result["deferred"].append(name)
                    continue
                probes += 1
                folder = self.state / "probes" / uuid.uuid4().hex
                require(folder.resolve() == folder, "Scout probe folder was redirected")
                folder.mkdir(parents=True)
                try:
                    summary, reproduced = scout.red_probe(self.root, head, rule, folder)
                    by_head[name] = {
                        "status": "DEFECT_REPRODUCED" if reproduced else "SCOUT_RED_WITNESS_HELD",
                        "red": {"run": folder.name, "result": summary}}
                except (SyntaxError, *ERRORS) as exc:
                    by_head[name] = {"status": f"SCOUT_PROBE_HELD_{type(exc).__name__}"}
                v1.save(self.checkpoint, ledger)
            observation = by_head[name]
            result["observations"][name] = observation["status"]
            if observation["status"] != "DEFECT_REPRODUCED":
                continue
            if state["count"] == scout.MAX_EVENTS:
                result["observations"][name] = "SCOUT_CATALOG_CAPACITY_HELD"
                continue
            red = observation["red"]
            scout.verify_red(self.state / "probes", rule, red)
            self.check_source()
            tip, entry = scout.event(self.state / "scout-catalog", BRANCH, head, rule, red, state["tip"],
                                     self.model_pin(name))
            self.admissions[name] = entry
            self.generated[name] = rule
            task = scout.task_for(rule, entry)
            self.tasks[name] = task
            self.task_row(ledger, name, task)
            state.update(tip=tip, count=state["count"] + 1)
            v1.save(self.checkpoint, ledger)
            result["admitted"].append(name)
        result["catalog_tip"] = state["tip"]
        return result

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
            review |= any("HELD" in status
                          for status in (report["scout"] or {}).get("observations", {}).values())
            stop = ("SOURCE_PROBE_BOUND_REACHED" if report["deferred_probes"] else
                    "REVIEW_GATE_HELD" if review else "NO_SAFE_NEW_CODE_CANDIDATE")
        blocked = {"head": self.spec["head"], "stop": stop, "pending": pending,
                   "observations": report["observations"], "deferred_probes": report["deferred_probes"],
                   "scout_holds": {name: status for name, status in
                                   (report["scout"] or {}).get("observations", {}).items()
                                   if "HELD" in status},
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
        name = task["id"]
        if name in self.generated:
            rule = self.generated[name]
            authorize = None
            if task["lane"] == "codex":
                require(self.binary is not None and self.admissions[name]["model_pin"] == self.model_pin(name),
                        "Codex task authorization changed")

                def authorize(original, independent):
                    return scout.recommend(self.spec["codex"], rule, original, independent,
                                           attempt, report, mark_launch)

            return scout.evaluate(self.root, task, rule, attempt, report, authorize)
        require(task["lane"] == "offline_patch", "Reviewed legacy discovery task must be provider-free")
        return discovery.evaluate(self.root, task, self.rules[task["id"]], attempt, report)

    def receipt(self, name, claim):
        report = super().receipt(name, claim)
        if name in self.admissions and report and report["status"] == "verified":
            attempt = self.attempt_dir(claim)
            rule = self.generated.get(name) or self.rules[name]
            require(digest(local_file(attempt / "review.diff")) == report["review_diff_sha256"]
                    and digest(local_file(attempt / "source" / rule["test_file"]))
                    == report["test_sha256"], "Original source/test review evidence changed")
            if self.tasks[name]["lane"] == "offline_patch":
                require(not (attempt / "model_launch.json").exists(), "V2 offline budget changed")
            else:
                require((attempt / "model_launch.json").exists() and report["recommendation_sha256"] ==
                        digest(v1.packed({"task": name, "repair": scout.REPAIR})),
                        "Original Codex reservation or recommendation missing")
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
    prepare.add_argument("--codex", type=Path)
    prepare.add_argument("--codex-task")
    prepare.add_argument("--auth-store", choices=v1.AUTH_STORES, default="file")
    for action in ("run", "_worker", "verify-promotion"):
        cmd = sub.add_parser(action)
        cmd.add_argument("manifest", type=Path)
        cmd.add_argument("sha")
        if action == "_worker":
            cmd.add_argument("name")
            cmd.add_argument("token")
            cmd.add_argument("--proof", action="store_true")
        elif action == "verify-promotion":
            cmd.add_argument("pr", type=int)
    args = cli.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    try:
        if args.action == "prepare":
            require(bool(args.codex) == bool(args.codex_task) and not (args.proof and args.codex),
                    "Native Codex requires a binary and one explicitly approved task ID")
            authorization = model_authorization(args.codex, args.codex_task, args.auth_store) if args.codex else None
            spec = manifest(root, args.head, args.state, proof=args.proof, source_head=args.fixture,
                            codex=authorization)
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
            if args.action == "verify-promotion":
                result = promotion.verify(controller.spec, args.pr)
                controller.check_source()
            else:
                result = controller.run(args.manifest, args.sha)
        print(json.dumps(result, indent=2))
        return 0
    except ERRORS as exc:
        print(json.dumps({"stop": "V2_DEV_EXECUTION_HELD", "error": type(exc).__name__,
                          "detail": str(exc)[:450]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
