"""Finite HP bootstrap, executable before installation of the recurring guard.

The CLI can execute ordinary-owner offline QA. Remote publication, review,
merge and installation remain with the existing controller/owner. Readbacks
use their original effects; a pending boundary does not start a polling loop.
No caller JSON grants owner approval, budget, merge or launcher authority.
"""
from contextlib import ExitStack
import argparse
import hashlib
import json
import os
from pathlib import Path

from . import development_hp_independent_qa_v1 as qa
from .development_hp_qa_process_v1 import encode, read_record, regular, sha, write_once
from .development_five_gates_v1 import require
from .recovery_registry import lookup_mechanism

KIND = "hp_bootstrap_continuation"
SIGNATURE = "HP_SUPERVISOR_DEPLOYMENT_BLOCKED_BY_ITS_OWN_UNINTEGRATED_REPAIRS"
MECHANISM = "FINITE_PREINSTALL_QA_PROTECTED_INTEGRATION_AND_SEPARATE_ACTIVATION"
STAGES = ("SOURCE", "INDEPENDENT_QA", "INTEGRATION_READY", "PROMOTE_TESTED_SOURCE", "EXACT_CI", "PR_REVIEW",
          "PROTECTED_MERGE", "MERGED_FILES", "STAGE_SUCCESSOR", "OWNER_PREPARATION", "ACTIVATION",
          "PERIODIC_WITNESS", "DISTINCT_DISPATCH")
STATES = {"VERIFIED", "READY", "ENGINEERING_DEFECT", "MISSING_PERMISSION", "PENDING_CI", "UNCERTAIN_EFFECT"}


def result(state, reason, **evidence):
    require(state in STATES, "HP_BOOTSTRAP_UNKNOWN_STATE")
    return dict(state=state, reason=reason, **evidence)


class Bootstrap:
    """Fixed order, bounded pass, append-only checkpoints; reread originals on restart.

    Ports are reviewed native code, never deserialized from a request. Tests
    explicitly label their mock remote/owner effects in every result.
    """
    def __init__(self, root, ports, identity):
        self.root, self.ports, self.identity = regular(Path(root), directory=True), ports, identity
        require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM, "HP_BOOTSTRAP_NOT_REGISTERED")
        path = self.root / "bootstrap-identity.json"
        if not path.exists():
            write_once(path, encode(identity))
        require(read_record(path) == identity, "HP_BOOTSTRAP_IDENTITY_CHANGED_NEW_LANE_REQUIRED")

    def run(self):
        from .development_conditional_codex_supervisor_v1 import lock
        rows, integration_ready, integrated, activated = [], False, False, False
        with lock(self.root):
            for stage in STAGES:
                # Every pass invokes readback, even for a previously verified
                # checkpoint. New authority/source cannot inherit an old PASS.
                try:
                    row = self.ports.step(stage)
                    require(type(row) is dict and row.get("state") in STATES, "HP_BOOTSTRAP_BAD_PORT_RESULT")
                except PermissionError as exc:
                    row = result("MISSING_PERMISSION", str(exc))
                except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
                    row = result("UNCERTAIN_EFFECT", type(exc).__name__ + ": " + str(exc))
                # L1 returns its own stage. Preserve both coordinates, never
                # overwrite the actual hold or pass it twice to dict().
                if "stage" in row:
                    inner = row["stage"]
                    from .development_hp_protected_integration_v1 import STAGES as integration_stages
                    if (stage not in integration_stages or inner not in integration_stages
                            or row.get("blocked_stage") != inner
                            or "integration_stage" in row
                            or lookup_mechanism(KIND, "HP_BOOTSTRAP_NESTED_INTEGRATION_STAGE_COLLISION") !=
                               "PRESERVE_OUTER_STAGE_AND_INNER_INTEGRATION_STAGE_WITH_DURABLE_HOLD"):
                        row = result("UNCERTAIN_EFFECT", "HP_BOOTSTRAP_NESTED_STAGE_RECEIPT_INVALID")
                    else:
                        row = {k: v for k, v in row.items() if k != "stage"}
                        row["integration_stage"] = inner
                rows.append(dict(stage=stage, **row))
                if row["state"] != "VERIFIED":
                    break
                integration_ready |= stage == "INTEGRATION_READY"
                integrated |= stage == "MERGED_FILES"
                activated |= stage == "PERIODIC_WITNESS"
            body = dict(schema_version=1, task=self.identity["task"], rows=rows,
                state=rows[-1]["state"], next_stage=rows[-1]["stage"],
                source_integration_ready=integration_ready, protected_integrated=integrated,
                periodic_supervision_witnessed=activated,
                cycle_closed=activated and rows[-1]["stage"] == "DISTINCT_DISPATCH" and rows[-1]["state"] == "VERIFIED",
                mock_effects=self.ports.mock_effects, independent_approval=False,
                provider_calls=0, student_publication_authorized=False)
            raw = encode(body)
            output = self.root / (sha(raw) + ".bootstrap.json")
            if not output.exists():
                write_once(output, raw)
            require(read_record(output) == body, "HP_BOOTSTRAP_CHECKPOINT_CHANGED")
            return dict(body, receipt=str(output), receipt_sha256=sha(raw))


def owner_preparation(owner, files):
    """Read-only bill of materials. Existence grants no custody or consent."""
    from .development_hp_owner_layout_v1 import home, interpreter
    native_home = Path(home(owner))
    operands = {"home": native_home, "interpreter": Path(interpreter(owner)),
                "windowless_interpreter": Path(interpreter(owner)).with_name("pythonw.exe")}
    return dict(home=str(native_home), paths={k: {"path": str(v), "exists": v.exists()} for k, v in operands.items()},
        required_source_files=files,
        enrollment_policy="EXISTING_SIGNED_TWO_HOUR_GRANT_UNMODIFIED",
        standing_option="EXPLICIT_PREPARE_STANDING_30_DAY_EXACT_RELEASE_READBACK_ONLY_FRESH_TWO_HOUR_LEASE",
        renewal="Standing option requires exact native owner approval, expires after 30 days, derives fresh capped leases per verified tick. Expiry/revocation or changed boot/session/source holds; no self-renewal or automatic scope expansion.",
        owner_decision="Approve exact protected source installation and private complete Python312 runtime at these fixed operands; then separate native enrollment and register_disabled/enable/start approvals. Decide separately whether to authorize a source-bound standing renewal design and a reviewed launcher entitlement with an actual usage ceiling.",
        launcher="UNPROVISIONED_NO_AVAILABLE_BUDGET_INFERRED", codex_enabled=False,
        permission_changes_authorized=False, preparation_only=True)


class CandidatePorts:
    """Production preinstall ports. No Scheduler dependency before MERGED_FILES.

    The existing controller performs publication/review/merge. The bootstrap
    observes that transition with the existing exact-CI and release verifiers.
    Author receipts and local JSON cannot substitute for GitHub review.
    """
    mock_effects = False

    def __init__(self, repo, request, frozen, *, execute_qa=False, pr=None, ticket=None, integration=None):
        self.repo, self.request, self.frozen = repo, request, frozen
        self.execute_qa, self.pr = execute_qa, pr
        self.qa_result = None
        self.pull, self.manifest = None, None
        self.ticket = ticket
        self.integration_options, self.integration_engine = integration, None
        if integration and integration.get("headless_owner_issue"):
            link = Path(integration["root"]) / "pr-link.json"
            if link.exists():
                self.pr = read_record(link)["pr"]  # Discovery hint; SOURCE rereads GitHub + full tree.

    def fetch(self, path):
        from .development_portable_owner_enrollment_v1 import github
        return github("repos/tlyoon/MicroGen_AI_Web/" + path)

    def step(self, stage):
        from . import development_portable_owner_enrollment_v1 as enrollment
        from . import development_windows_owner_evidence_v1 as native
        if self.integration_options is not None and stage in (
                "PROMOTE_TESTED_SOURCE", "EXACT_CI", "PR_REVIEW", "PROTECTED_MERGE", "MERGED_FILES", "STAGE_SUCCESSOR"):
            return self.integration_step(stage)
        if stage == "SOURCE":
            binding, patch = qa.source_binding(self.repo)
            require(binding == self.frozen and sha(encode(binding)) == self.request["expected_source_sha256"],
                    "HP_BOOTSTRAP_FROZEN_SOURCE_DRIFT")
            require(self.request["base"] == binding["head"] and self.request["independent"] is True
                    and self.request["allow_public"] is False and self.request["target"] is None,
                    "HP_BOOTSTRAP_QA_SCOPE")
            qa.validate_scratch_parent(Path(self.request["scratch_parent"]), self.repo, Path(self.request["state_root"]))
            main = self.fetch("branches/main")
            require(main["protected"] is True, "HP_BOOTSTRAP_PROTECTED_MAIN_REQUIRED")
            if main["commit"]["sha"] != self.request["base"]:
                if self.pr is None:
                    return result("ENGINEERING_DEFECT", "MAIN_ADVANCED_RECOMPOSE_AND_NEW_INDEPENDENT_QA")
                pull = self.fetch("pulls/" + str(self.pr))
                require(pull.get("merged") is True and pull["merge_commit_sha"] == main["commit"]["sha"],
                        "HP_BOOTSTRAP_UNRELATED_MAIN_ADVANCE")
                self.verify_tree(pull["head"]["sha"])
            return result("VERIFIED", "CURRENT_PROTECTED_SOURCE_OR_ORIGINAL_EXACT_MERGE", source_sha256=sha(encode(binding)), patch_sha256=sha(patch))
        if stage == "INDEPENDENT_QA":
            job = Path(self.request["state_root"]) / self.request["task"]
            if (job / "result.json").is_file():
                value = read_record(job / "result.json")
                if self.integration_options is not None:
                    require(sha(regular(job / "result.json").read_bytes()) == self.integration_options["qa_result_sha256"],
                            "HP_BOOTSTRAP_ORIGINAL_QA_RESULT_PIN_CHANGED")
            elif self.execute_qa:
                # Normal QA owns claim, bounded recovery and process intents.
                # Restart enters that original journal, never reruns a child.
                value = qa.run_qa(repo=self.repo, **self.request)
            elif job.exists():
                return result("UNCERTAIN_EFFECT", "ORIGINAL_QA_PENDING_READBACK_NO_REPLAY", original=str(job))
            else:
                return result("READY", "ORDINARY_OWNER_EXECUTE_QA_REQUIRED_NO_SUPERVISOR_INSTALL_DEPENDENCY")
            if value["status"] != "PASSED":
                reason = value.get("reason", "UNKNOWN")
                state = "MISSING_PERMISSION" if "PERMISSION" in reason or "SHARED_WRITE" in reason else (
                    "UNCERTAIN_EFFECT" if any(x in reason for x in ("UNCERTAIN", "NO_REPLAY")) else "ENGINEERING_DEFECT")
                return result(state, reason, original=str(job))
            qa.verify_result(job, value)
            qa.verify_claim(self.request["task"], self.request["base"])
            require(value["identity"]["source_sha256"] == self.request["expected_source_sha256"]
                    and value["identity"]["task"] == self.request["task"]
                    and value["identity"]["tests"] == self.request["tests"]
                    and value["independent_native_execution"] is True and value["source_unchanged"] is True,
                    "HP_BOOTSTRAP_ORIGINAL_INDEPENDENT_QA_REQUIRED")
            # Query actual native custody. A caller's independent=True is not approval.
            owner = native.ordinary_owner(native.observe_current())
            with ExitStack() as stack:
                for path in (Path(self.request["state_root"]), job):
                    stack.enter_context(native.locked_path(path, owner["sid"], directory=True))
                for name in value["processes"]:
                    intent = read_record(job / name / "intent.json")
                    original_owner = native.ordinary_owner(intent["observer"])
                    require(intent["independent_requested"] is True
                            and all(original_owner[k] == owner[k] for k in ("sid", "profile", "machine")),
                            "HP_BOOTSTRAP_ORIGINAL_QA_OWNER_CHANGED")
            self.qa_result = value
            return result("VERIFIED", "NEW_EXACT_SOURCE_QA_NATIVE_START_AND_TERMINAL_VERIFIED",
                          original_sha256=sha(regular(job / "result.json").read_bytes()))
        if stage == "INTEGRATION_READY":
            require(self.qa_result is not None, "HP_BOOTSTRAP_QA_REQUIRED")
            return result("VERIFIED", "NARROW_SOURCE_MILESTONE_NO_LIVE_ACTIVATION_PREREQUISITE",
                          dependencies="FROZEN_COMPOSED_SOURCE_AND_NEW_QA_ONLY", deployment_claim=False)
        if stage == "PROMOTE_TESTED_SOURCE":
            if self.pr is None:
                return result("MISSING_PERMISSION", "EXISTING_REVIEWED_PR_AND_PINNED_PROMOTION_OPERANDS_REQUIRED")
            pull = self.fetch("pulls/" + str(self.pr))
            try:
                self.verify_tree(pull["head"]["sha"])
            except ValueError:
                return result("READY", "FROZEN_TESTED_SOURCE_NOT_YET_PUBLISHED_TO_EXISTING_PR",
                    next="Independent controller uses --prior-head, --qa-result-sha256 and a private --state-root; inspect the exact plan, authenticate source review and promotion authority. No unchanged-QA rerun or L2 installation prerequisite.")
            self.pull = pull
            return result("VERIFIED", "EXTERNAL_PROMOTION_EXACT_FROZEN_TREE_READBACK")
        if stage == "STAGE_SUCCESSOR":
            return result("READY", "PINNED_DISTINCT_REVIEWED_SUCCESSOR_BOUNDARY_REQUIRED", dispatched=False)
        if stage == "PR_REVIEW":
            if self.pr is None:
                return result("MISSING_PERMISSION", "CONTROLLER_SOURCE_REVIEW_PUSH_AND_PR_REQUIRED",
                    next="Controller reviews frozen diff/manifest, commits and pushes isolated branch, creates PR with exact current base. Preserve uncertain original publication intents; no automatic retry.")
            self.pull = self.fetch("pulls/" + str(self.pr))
            p = self.pull
            require(p["base"]["ref"] == "main" and p["base"]["repo"]["full_name"] == "tlyoon/MicroGen_AI_Web"
                    and p["head"]["repo"]["full_name"] == "tlyoon/MicroGen_AI_Web" and not p["draft"], "HP_BOOTSTRAP_WRONG_PR")
            self.verify_tree(p["head"]["sha"])
            reviews = self.fetch("pulls/" + str(self.pr) + "/reviews?per_page=100")
            require(type(reviews) is list and len(reviews) < 100, "HP_BOOTSTRAP_REVIEW_PAGINATION_UNCERTAIN")
            latest = {}
            for review in sorted(reviews, key=lambda r: r["id"]):
                if review["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                    latest[review["user"]["login"]] = review
            approved = [r for r in latest.values() if r["state"] == "APPROVED"
                        and r["commit_id"] == p["head"]["sha"] and r["user"]["login"] != p["user"]["login"]
                        and r["user"].get("type") == "User"]
            if not approved or any(r["state"] == "CHANGES_REQUESTED" for r in latest.values()):
                return result("MISSING_PERMISSION", "EXACT_HEAD_INDEPENDENT_SOURCE_REVIEW_REQUIRED_NO_SELF_APPROVAL")
            return result("VERIFIED", "ORIGINAL_GITHUB_INDEPENDENT_REVIEW", review_ids=[r["id"] for r in approved], head=p["head"]["sha"])
        if stage == "EXACT_CI":
            if self.pull.get("merged"):
                self.release()
                return result("VERIFIED", "ORIGINAL_MERGED_EXACT_HEAD_BASE_CI_VERIFIED")
            from .development_ci_gated_merge_v1 import inspect
            try:
                proof = inspect(pr_number=self.pr)
            except ValueError as exc:
                # Distinguish pending from failure with original workflow data.
                runs = self.fetch("actions/runs?head_sha=" + self.pull["head"]["sha"] + "&event=pull_request&per_page=100")
                latest = {}
                for run in runs.get("workflow_runs", []):
                    key = run["workflow_id"]
                    if key not in latest or (run["id"], run["run_attempt"]) > (latest[key]["id"], latest[key]["run_attempt"]):
                        latest[key] = run
                if not latest or any(r.get("status") != "completed" for r in latest.values()):
                    return result("PENDING_CI", str(exc), next="Read original exact-head/current-base runs after their state changes; no polling loop or merge.")
                return result("ENGINEERING_DEFECT", str(exc), next="Inspect original Windows job failure; preserve receipts and stage distinct source-bound repair.")
            return result("VERIFIED", "BOTH_EXACT_HEAD_CURRENT_BASE_WINDOWS_CI", proof=proof)
        if stage == "PROTECTED_MERGE":
            p = self.fetch("pulls/" + str(self.pr))
            if p.get("merged") is not True:
                return result("MISSING_PERMISSION", "CONTROLLER_PROTECTED_MERGE_REQUIRED",
                    command=["python", "-m", "selenium_pipeline.development_ci_gated_merge_v1", "--pr", str(self.pr), "--merge"],
                    prerequisite="Controller independently verifies review authority and unchanged head/base; journals original merge intent; reconcile any uncertain effect first.")
            self.release()
            return result("VERIFIED", "ORIGINAL_PROTECTED_MERGE_AND_EXACT_CI", proof=self.release_proof)
        if stage == "MERGED_FILES":
            self.release()
            return result("VERIFIED", "MERGED_TREE_MATCHES_ALL_FROZEN_BYTES", manifest=self.manifest)
        if stage == "OWNER_PREPARATION":
            owner = native.ordinary_owner(native.observe_current())
            preparation = owner_preparation(owner, self.frozen["files"])
            if self.ticket is None or not all(p["exists"] for p in preparation["paths"].values()):
                return result("MISSING_PERMISSION", "GUARDED_OWNER_INSTALL_RUNTIME_AND_EXACT_APPROVAL_REQUIRED",
                              preparation=preparation,
                              next="Controller installs verified merged tree and complete runtime under existing guarded owner setup. New native approval is an owner decision, not a bootstrap repair.")
            installed = self.installed_owner()
            with installed.locked_context():
                return result("VERIFIED", "PROTECTED_INSTALLED_SOURCE_RUNTIME_AND_ORIGINAL_ENROLLMENT_READBACK")
        if stage == "ACTIVATION":
            from . import development_portable_scheduler_v1 as scheduler
            installed = self.installed_owner()
            with installed.locked_context():
                plan = installed.journal.read("plan")
                if plan is None:
                    return result("MISSING_PERMISSION", "OWNER_EXACT_ACTIVATION_PLAN_REQUIRED")
                activation = scheduler.Activation(plan, installed.scheduler, installed.journal, installed)
                for operation in ("register_disabled", "enable", "start"):
                    if installed.journal.read(operation + ".verified") is None:
                        state = "UNCERTAIN_EFFECT" if installed.journal.read(operation + ".intent") else "MISSING_PERMISSION"
                        return result(state, "OWNER_ORIGINAL_" + operation.upper() + "_REQUIRED_NO_REPLAY")
                    activation.verified(operation)
                snap = activation.checked_inventory()
                require(snap["enabled"] and len(snap["instances"]) <= 1, "HP_BOOTSTRAP_ACTIVATION_READBACK")
                start = activation.verified("start")
                scheduler.check_start(start["process"], plan, installed.journal.read("start.intent"), start["snapshot"])
                return result("VERIFIED", "ORIGINAL_OWNER_APPROVED_NATIVE_START", start=start)
        if stage == "PERIODIC_WITNESS":
            installed = self.installed_owner()
            with installed.locked_context():
                samples = []
                for path in sorted(installed.folder.glob("tick-*")):
                    if not (path / "terminal.json").is_file():
                        return result("UNCERTAIN_EFFECT", "ORIGINAL_TICK_TERMINAL_NOT_YET_RECONCILED")
                    value = qa.verify_process(path)
                    intent = read_record(path / "intent.json")
                    require(intent["independent_requested"] is True and intent["cwd"] == str(installed.source)
                            and value["argv"] == [str(installed.context["source"]["interpreter"]), "-I", "-B", "-S",
                                 str(installed.home / "owner-guard/Enter-PortableEngineeringSupervisor.py"), "--ticket", self.ticket]
                            and value["terminal"]["terminal"]["exit_code"] == 0, "HP_BOOTSTRAP_TICK_IDENTITY_OR_EXIT")
                    body = json.loads(regular(path / "stdout.raw").read_bytes())
                    require(body["provider_calls"] == 0 and body["student_publication_authorized"] is False,
                            "HP_BOOTSTRAP_TICK_PROVIDER_OR_PUBLICATION")
                    samples.append(value["start"]["creation_100ns"])
                if len(samples) < 2:
                    return result("READY", "AWAIT_TWO_ACTUAL_900_SECOND_NATIVE_CHECKS_EXTERNAL_HOURLY_FALLBACK_IS_NOT_PROOF")
                samples.sort()
                require(any(840 * 10000000 <= b - a <= 960 * 10000000 for a, b in zip(samples, samples[1:])),
                        "HP_BOOTSTRAP_900_SECOND_INTERVAL_NOT_WITNESSED")
                return result("VERIFIED", "ACTUAL_NATIVE_CHECKS_WITH_ORIGINAL_TERMINALS", starts_100ns=samples)
        require(stage == "DISTINCT_DISPATCH", "HP_BOOTSTRAP_UNKNOWN_STAGE")
        return result("MISSING_PERMISSION", "CREATIVE_LAUNCHER_ENTITLEMENT_ACTUAL_USAGE_AND_DISTINCT_REVIEWED_TASK_REQUIRED",
                      next="Owner/controller supplies a reviewed source-bound native launcher capability and real usage allowance. Keep codex_enabled=false; then independently witness claim, worker start and terminal through BoundedLauncher. Offline QA is not creative dispatch.")

    def installed_owner(self):
        """Import only the frozen, now protected guard; it performs exact readback."""
        import importlib.util
        from . import development_windows_owner_evidence_v1 as native
        from .development_hp_owner_layout_v1 import home
        from .development_hp_native_adapter_v1 import NativeOwner
        require(type(self.ticket) is str and qa.SHA.fullmatch(self.ticket), "HP_BOOTSTRAP_ORIGINAL_TICKET_REQUIRED")
        owner = native.ordinary_owner(native.observe_current())
        path = self.repo / "scripts/Enter-PortableEngineeringSupervisor.py"
        require(sha(regular(path).read_bytes()) == self.frozen["files"]["scripts/Enter-PortableEngineeringSupervisor.py"],
                "HP_BOOTSTRAP_GUARD_SOURCE_DRIFT")
        spec = importlib.util.spec_from_file_location("hp_protected_readback", path)
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        installed_home = Path(home(owner))
        manifest = guard.exact_source(installed_home / "source")
        require(manifest == self.manifest, "HP_BOOTSTRAP_INSTALLED_TREE_DIFFERS")
        guard.protected_source(manifest)
        return NativeOwner(installed_home, manifest, guard.exact_source, self.ticket, self.pr)

    def integration_step(self, stage):
        """Normal L1 path: fixed controller ports, independent of installed L2."""
        from . import development_hp_protected_integration_v1 as l1
        from . import development_hp_integration_controller_v1 as controller
        options = self.integration_options
        if options.get("headless_owner_issue"):
            from .development_maw_lifecycle_controller_v1 import NativeLifecyclePorts
            from .development_maw_authorization_lifecycle_v1 import Lifecycle
            if self.integration_engine is None:
                root = regular(Path(options["root"]), directory=True)
                new_branch = options.get("new_pr_branch")
                pull = None if new_branch else self.fetch("pulls/" + str(self.pr))
                frozen = controller.candidate(self.repo, self.request, self.frozen,
                    prior_head=self.request["base"] if new_branch else options["prior_head"],
                    pr=None if new_branch else self.pr, branch=new_branch or pull["head"]["ref"],
                    qa_result_sha256=options["qa_result_sha256"])
                native_root = root / "integration"
                native_root.mkdir(exist_ok=True)
                ports = NativeLifecyclePorts(self.repo, self.request, self.frozen, native_root,
                    candidate=frozen, anchor_issue=options["headless_owner_issue"], apply=options["apply"], successor=options.get("successor"))
                self.integration_engine = Lifecycle(root, frozen, ports)
            out = self.integration_engine.run(until=stage)
            ports = self.integration_engine.ports
            if getattr(ports, "number", None): self.pr = ports.number
            if ports.manifest is not None:
                self.manifest, self.release_proof = ports.manifest, ports.release_proof
            # Lifecycle holds precede L1; preserve their actual stage.
            inner = out["stage"]
            if inner not in l1.STAGES:
                out = dict(out, lifecycle_stage=inner, stage=stage)
            return {**out, "blocked_stage": out["stage"], "source_milestone_only": True}
        require(self.pr is not None, "HP_L1_EXISTING_PR_REQUIRED")
        if self.integration_engine is None:
            root = regular(Path(options["root"]), directory=True)
            pull = self.fetch("pulls/" + str(self.pr))
            frozen = controller.candidate(self.repo, self.request, self.frozen, prior_head=options["prior_head"], pr=self.pr,
                branch=pull["head"]["ref"], qa_result_sha256=options["qa_result_sha256"])
            ports = controller.NativePorts(self.repo, self.request, self.frozen, root, apply=options["apply"],
                                            successor=options.get("successor"))
            self.integration_engine = l1.Integration(root, frozen, ports)
        out = self.integration_engine.run(until=stage)
        ports = self.integration_engine.ports
        if ports.manifest is not None:
            self.manifest, self.release_proof = ports.manifest, ports.release_proof
        return {**out, "blocked_stage": out["stage"], "source_milestone_only": True}

    def verify_tree(self, head):
        tree = self.fetch("git/trees/" + head + "?recursive=1")
        require(tree.get("truncated") is False, "HP_BOOTSTRAP_TREE_INCOMPLETE")
        actual = {r["path"]: r["sha"] for r in tree["tree"] if r["type"] == "blob" and r["mode"] in ("100644", "100755")}
        expected = {}
        for name in self.frozen["files"]:
            raw = regular(self.repo / name).read_bytes()
            expected[name] = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        require(actual == expected and all(r["type"] == "tree" or (r["type"] == "blob"
                and r["mode"] in ("100644", "100755")) for r in tree["tree"]), "HP_BOOTSTRAP_PR_OR_MERGE_TREE_DIFFERS_FROM_QA")
        return tree["sha"]

    def release(self):
        from .development_zenbook_owner_executor_v1 import release_receipt
        branch = self.fetch("branches/main")
        main = branch["commit"]["sha"]
        tree = self.verify_tree(main)
        self.manifest = dict(head=main, tree=tree, files=self.frozen["files"])
        self.release_proof = release_receipt(self.pr, self.manifest)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--request-sha256", required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--execute-qa", action="store_true")
    parser.add_argument("--pr", type=int)
    parser.add_argument("--ticket", help="Original controller-installed activation ticket, never an approval")
    parser.add_argument("--prior-head", help="Independently read original existing-PR head; enables pinned L1 inspection")
    parser.add_argument("--qa-result-sha256", help="External pin of the original accepted independent result; no QA rerun")
    parser.add_argument("--apply-integration", action="store_true", help="Independent ordinary-owner controller only; requires real exact-operation console decisions")
    parser.add_argument("--headless-owner-issue", type=int, help="Existing immutable GitHub issue/PR linkage for genuine external owner decisions; never creates a decision")
    parser.add_argument("--new-pr-branch", help="Separate reviewed new-PR route; requires exact original QA, external source/executor acceptance and an absent remote branch")
    parser.add_argument("--successor", type=Path, help="Immutable reviewed next-task boundary; never dispatch authority")
    parser.add_argument("--successor-sha256")
    args = parser.parse_args(argv)
    require(os.name == "nt", "HP_BOOTSTRAP_WINDOWS_ONLY")
    from .development_windows_owner_evidence_v1 import machine_name
    require(machine_name().casefold() == "hp", "HP_BOOTSTRAP_HP_ONLY")
    raw, frozen = regular(args.request).read_bytes(), regular(args.source).read_bytes()
    require(sha(raw) == args.request_sha256 and sha(frozen) == args.source_sha256, "HP_BOOTSTRAP_IMMUTABLE_INPUT_CHANGED")
    request = read_record(args.request)
    require(request["expected_source_sha256"] == args.source_sha256, "HP_BOOTSTRAP_SOURCE_REQUEST_MISMATCH")
    root, repo = regular(args.state_root.absolute(), directory=True), regular(args.repo.absolute(), directory=True)
    require(root != repo and repo not in root.parents and root not in repo.parents, "HP_BOOTSTRAP_STATE_OUTSIDE_SOURCE")
    from .development_zeno_governor_v1 import observe
    governor = root / "governor"
    governor.mkdir(exist_ok=True)
    observe(state_dir=governor, main_sha=request["base"], summary={"status": "HP_FINITE_BOOTSTRAP", "provider_sends": 0, "student_publication_authorized": False})
    integration = None
    if any((args.prior_head, args.qa_result_sha256, args.apply_integration, args.successor, args.successor_sha256, args.headless_owner_issue, args.new_pr_branch)):
        new_route = args.new_pr_branch is not None
        require(not new_route or (args.headless_owner_issue and args.pr is None and args.prior_head is None
                and __import__("re").fullmatch(r"fix/[a-z0-9][a-z0-9_-]{2,100}", args.new_pr_branch)), "MAW_NEW_PR_ROUTE_OPERANDS_REQUIRED")
        require((new_route or (args.pr is not None and type(args.prior_head) is str and __import__("re").fullmatch(r"[a-f0-9]{40}", args.prior_head)))
                and type(args.qa_result_sha256) is str and qa.SHA.fullmatch(args.qa_result_sha256), "HP_L1_EXPLICIT_ORIGINAL_PR_AND_QA_PINS_REQUIRED")
        successor = None
        if args.successor is not None:
            require(sha(regular(args.successor.absolute()).read_bytes()) == args.successor_sha256, "HP_L1_SUCCESSOR_INPUT_CHANGED")
            successor = read_record(args.successor.absolute())
        else:
            require(args.successor_sha256 is None, "HP_L1_SUCCESSOR_INPUT_MISSING")
        integration_root = root / "protected-integration"
        integration_root.mkdir(exist_ok=True)
        integration = dict(root=str(integration_root), prior_head=args.prior_head, qa_result_sha256=args.qa_result_sha256,
                           apply=args.apply_integration, successor=successor)
        if args.headless_owner_issue:
            integration.update(headless_owner_issue=args.headless_owner_issue, new_pr_branch=args.new_pr_branch)
    ports = CandidatePorts(repo, request, read_record(args.source), execute_qa=args.execute_qa, pr=args.pr, ticket=args.ticket, integration=integration)
    output = Bootstrap(root, ports, dict(task=request["task"], request_sha256=sha(raw), source_sha256=sha(frozen))).run()
    print(json.dumps(output, sort_keys=True))
    return 0 if output["cycle_closed"] else 2


def recover(bootstrap):
    return bootstrap.run()


if __name__ == "__main__":
    raise SystemExit(main())
