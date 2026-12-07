"""Production V12 cycle. Evidence schedules checks; existing owner gates authorize effects."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from . import development_yoga6_academic_frontier_v12 as academic
from . import development_yoga6_automatic_admission_v1 as automatic
from . import development_yoga6_next_task_v1 as selector
from . import development_zeno_governor_v1 as governor
from .development_five_gates_v1 import ContinuityHold, compare_contract, git, require
from .development_session_bootstrap_v2 import GitHubDiscoveryUnavailable
from .development_yoga6_evidence_graph_v1 import READY, REPAIR, WAIT, dependency, node, owner_journal
from .development_zeno_live_code_v1 import read_live_dispatch
from .recovery_registry import lookup_mechanism


KIND = "yoga6_dev_code_supervisor"
SIGNATURE = "YOGA6_V12_REPEATED_SELECTOR_AND_UNVERIFIED_RECOVERY"
MECHANISM = "DRIVE_V12_FROM_PINNED_DEPENDENCIES_AND_LIVE_GATES"
SCOPE = "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
OWNER_LEDGER = "automatic_continuation_v1.json"
DISPATCH = Path("reviewed_next_task_v1") / selector.LEDGER
RULES = "selenium_pipeline/recovery_registry_v1.json"
ALLOWED_CONTINUATION = {"AWAITING_DISTINCT_TESTED_SOURCE", "ROLLED_OVER", "SUCCESSOR_BASE_REFRESHED"}
REMOTE_UNAVAILABLE = {"CI_SERVICE_UNAVAILABLE", "GITHUB_DISCOVERY_UNAVAILABLE"}
BLOCKED_SELECTOR = {"HELD_REVIEW", "WAIT_FRESH_APPROVED_TASK", "HELD_CLAIM_NO_REPLAY",
                    "HELD_TASK_RECONCILIATION", "MODEL_FAILED_OR_UNCERTAIN_NO_REPLAY",
                    "HELD_CODEX_APPROVED_TASKS_QA_UNACCEPTED"}
TECHNICAL_AUTH = "Protected source review and owner-scoped selector admission"
ACADEMIC_AUTH = "Protected owner receipt pin and independent acceptance by the gate authority"


def digest(value):
    return selector.sha(selector.encode(value))


def new_original_evidence(previous, observed):
    pin, inputs, missing = observed
    if pin is None or missing is not None:
        return False
    if previous is None or previous[0] != pin or previous[2] is not None:
        return True
    verified = lambda rows: {(row["source_artifact"], row["expected_sha256"]) for row in rows
                             if row["expected_sha256"] is not None
                             and row["observed_sha256"] == row["expected_sha256"]}
    return bool(verified(inputs) - verified(previous[1]))


def github_dependency(artifact, event, expected=None, observed=None):
    return dependency(artifact, verifier="Live protected GitHub main and exact-head Windows CI",
                      authorization="Fresh protected GitHub evidence", event=event,
                      expected=expected, observed=observed)


def engineering_node(status, technical, *, receipt=None, reason=None):
    paths = (selector.CATALOG, selector.APPROVALS, automatic.MANIFEST, automatic.POLICY)
    return node(WAIT, reason or status, [
        dependency(path, verifier="Protected source reviewer and independent Windows QA",
                   authorization=TECHNICAL_AUTH, event="VERIFY_RELEVANT_SOURCE_OR_APPROVAL_CHANGE",
                   observed=technical.get(path)) for path in paths
    ], receipt=receipt)


def academic_nodes(original, continuation):
    approval_sha, witnesses, missing = original
    if continuation is None:
        continuation = academic._wait(missing or "CURRENT_VERIFIED_SELECTOR_EXHAUSTION_REQUIRED")
    approval = dependency(academic.APPROVAL, verifier="Protected Yoga6 evidence owner",
                          authorization=ACADEMIC_AUTH, event="VERIFY_OWNER_ATTESTED_ORIGINAL_RECEIPT",
                          observed=approval_sha)
    receipt = continuation.get("academic_receipt_sha256")
    nodes = {gate["gate_id"]: node(
        WAIT, gate["status"], [approval, *witnesses, dependency(
            GATE_ARTIFACTS[gate["gate_id"]], verifier="Independent " + gate["gate_id"].replace("_", " ").lower() + " gate owner",
            authorization=ACADEMIC_AUTH, event=gate["next_action"],
        )], requires=GATE_EDGES.get(gate["gate_id"], ()), receipt=receipt,
    ) for gate in continuation["remaining_gates"]}
    # Prerequisites witnessed by the original verifier are represented by its
    # receipt and removed from the open subgraph, never inferred from a worker.
    for gate in nodes.values():
        gate["requires"] = [name for name in gate["requires"] if name in nodes]
    if continuation.get("job_id"):
        nodes["original:" + continuation["job_id"]] = node(
            WAIT, continuation["reason"], [*witnesses, dependency(
                selector.APPROVALS, verifier="Source reviewer and protected Windows integration",
                authorization="Permission-scoped code repair worker with independent red/green QA",
                event="VERIFY_REPAIR_HANDLER_OR_RECONCILE_ORIGINAL_WORKER_RECEIPT",
            )], receipt=receipt,
        )
    return nodes


GATE_EDGES = {
    "G2_INDEPENDENT_ACOUSTIC_QA": ("G2_INDEPENDENT_SOURCE_AI",),
    "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA": ("G3_ORIGINAL_VIDEO_PAGE_TECHNICAL",),
    "G3_SECOND_SUBSECTION_ACCEPTANCE": ("G3_INDEPENDENT_SCIENCE", "G3_INDEPENDENT_ACOUSTIC_QA",
                                        "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA"),
    "END_TO_END_PRODUCTION_RELEASE": ("G2_INDEPENDENT_SOURCE_AI", "G2_INDEPENDENT_ACOUSTIC_QA",
                                      "G3_SECOND_SUBSECTION_ACCEPTANCE"),
}

GATE_ARTIFACTS = {
    "G2_INDEPENDENT_SOURCE_AI": "Original textbook PDF, G2 source queue and two independent saved reviews",
    "G2_INDEPENDENT_ACOUSTIC_QA": "Original G2 narration WAV, accepted source script and acoustic QA receipt",
    "G3_INDEPENDENT_SCIENCE": "Original G3 manifest, immutable possible-Send ledger and saved science reviews",
    "G3_INDEPENDENT_ACOUSTIC_QA": "Original G3 WAV, spoken-content and pronunciation QA receipt",
    "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL": "Original G3 PDF page and matching encoded MP4 frame SHA evidence",
    "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA": "Original encoded MP4 with element source anchors, timing and independent QA",
    "G3_SECOND_SUBSECTION_ACCEPTANCE": "Independent science, acoustic and encoded-video receipts for Serway 8.2 and 8.3",
    "END_TO_END_PRODUCTION_RELEASE": "Original additional-chapter regression and authorized restart receipts",
}


def circuit_wait(journal, clock, reason=None):
    prior = journal.read("github")
    if reason is None:
        return prior if prior and clock() < prior["retry_after_epoch"] else None
    failures = min((prior or {}).get("failures", 0) + 1, 7)
    result = {"failures": failures, "retry_after_epoch": int(clock()) + min(300 * 2 ** (failures - 1), 3600),
              "reason": reason}
    journal.record("github", result)
    return result


def cycle(journal, main, ops, *, clock=time.time):
    """Drive the actual owner stages. A previous graph can only suppress work."""
    report = {"schema_version": 1, "observed_main_sha": None,
              "academic_progress": False, "student_publication_authorized": False}
    nodes = {}

    def finish(verified=None):
        result = {**report, "status": nodes["technical"]["state"], "nodes": nodes}
        if result["status"] == WAIT:
            result["disposition"] = "HELD"
        return {**result, "graph_sha256": journal.record_graph(result, verified=verified)}

    def unavailable(outage):
        report["github_read_circuit"] = outage
        try:
            report["local_evidence"] = ops.local_evidence()
        except (OSError, ValueError, sqlite3.Error) as error:
            report["local_evidence"] = {"status": "LOCAL_EVIDENCE_HELD", "reason": type(error).__name__}
        nodes["technical"] = node(WAIT, outage["reason"], [github_dependency(
            "repos/tlyoon/MicroGen_AI_Web/branches/main and current PR/CI reads",
            "LIVE_READ_AFTER_CIRCUIT_COOLDOWN",
        )])
        prior = journal.read("verified_dependencies") or {}
        nodes.update(academic_nodes(prior.get("original", (None, [], None)), None))
        return finish()

    try:
        registered = lookup_mechanism(KIND, SIGNATURE) == MECHANISM
    except ValueError:
        registered = False
    if not registered:
        nodes["technical"] = node(WAIT, "EXECUTABLE_RECOVERY_HANDLER_NOT_REGISTERED", [dependency(
            RULES, verifier="Protected recovery registry and Windows tests", authorization=TECHNICAL_AUTH,
            event="VERIFY_REVIEWED_EXECUTABLE_HANDLER",
        )])
        nodes.update(academic_nodes((None, [], None), None))
        return finish()

    outage = circuit_wait(journal, clock)
    if outage:
        return unavailable(outage)

    try:
        ops.verify_main(main)
        report["observed_main_sha"] = main
        technical, catalog, original = ops.inputs(main)
        prior = journal.read("verified_dependencies") or {}
        live = ops.dispatch(main)
        technical_id = digest(technical)
        original_id = digest(original)
        previous = prior.get("selector")
        stable = (prior.get("technical_sha256") == technical_id and previous is not None
                  and (previous.get("technical_scope_verified") is True
                       or previous["status"] in BLOCKED_SELECTOR))
        continuation = prior.get("continuation") if original[2] is None and (
            prior.get("original") or [None])[0] == original[0] else None
        # An unrelated main advance does not reopen an exhausted selector. A
        # newly pinned, present original may need a fresh exhaustion receipt.
        needs_academic = new_original_evidence(prior.get("original"), original) or (
            original[0] is not None and original[2] is None and continuation is None)
        if stable and not (needs_academic and previous.get("technical_scope_verified") is True
                           and (live is None or live.get("technical_scope_verified") is not True)):
            selected = previous
        else:
            ops.preflight()
            merged = ops.integrate()
            if merged["status"] in REMOTE_UNAVAILABLE:
                raise GitHubDiscoveryUnavailable(merged["status"])
            if merged["status"] not in ALLOWED_CONTINUATION:
                repair_state = REPAIR if merged["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE" else WAIT
                nodes["technical"] = node(repair_state, merged.get("reason", merged["status"]), [github_dependency(
                    ops.integration_artifact, "RECONCILE_ORIGINAL_PROTECTED_INTEGRATION_AND_EXACT_HEAD_CI",
                    observed=technical.get(str(ops.integration_artifact)),
                )], receipt=digest(merged))
                nodes.update(catalog)
                nodes.update(academic_nodes(original, continuation))
                journal.record("github", None)
                return finish()
            ops.verify_main(main)
            ops.bootstrap(main)
            ops.verify_main(main)
            rc, response = ops.guard()
            if response and response.get("reason") in REMOTE_UNAVAILABLE:
                raise GitHubDiscoveryUnavailable(response["reason"])
            selected = ops.dispatch(main)
            if rc != 0 or selected is None:
                # A stale successful stdout or tip cannot stand in for a failed guard.
                if selected is None or selected == live or selected["status"] not in BLOCKED_SELECTOR:
                    selected = {"status": "OWNER_GUARD_OR_SELECTOR_HELD"}
            technical, catalog, original = ops.inputs(main)
            technical_id, original_id = digest(technical), digest(original)
            if original[2] is not None or (prior.get("original") or [None])[0] != original[0]:
                continuation = None

        observe_academic = (needs_academic and original[0] is not None and original[2] is None
                            and selected.get("technical_scope_verified") is True
                            and selected["main_sha"] == main)
        observation = {"main_sha": main, "selector": selected, "original_sha256": original_id}
        if observe_academic or (not stable and observation != prior.get("observation")):
            observed = ops.observe(main, academic=observe_academic)
            if observe_academic:
                continuation = observed["academic_continuation"]

        if selected["status"] == SCOPE and selected.get("technical_scope_verified") is not True:
            selected = {"status": "SELECTOR_EXHAUSTION_RECEIPT_UNVERIFIED"}
        reason = selected.get("reason") or selected["status"]
        nodes["technical"] = engineering_node(selected["status"], technical,
                                               receipt=selected.get("evidence_sha256"), reason=reason)
        if selected["status"] == "POSTWORKER_PROMOTION_PENDING":
            nodes["technical"]["dependencies"] = [github_dependency(
                DISPATCH, "VERIFY_BOTH_WINDOWS_JOBS_PROTECTED_MERGE_AND_GUARDED_REFRESH",
                observed=selected["evidence_sha256"],
            )]
        if selected["status"] == "MODEL_EXITED" and selected.get("worker_start"):
            nodes["technical"]["state"] = READY
            nodes["technical"]["dependencies"] = [github_dependency(
                DISPATCH, "RUN_EXISTING_PROTECTED_POSTWORKER_VALIDATION", observed=selected["evidence_sha256"],
            )]
        if selected["status"] in BLOCKED_SELECTOR and selected.get("task_id"):
            nodes["technical"]["dependencies"].append(dependency(
                DISPATCH, verifier="Original owner claim, process and result receipts",
                authorization="Original task owner reconciliation without replay",
                event="RECONCILE_ORIGINAL_CLAIM_OR_REGISTER_PERMISSION_SCOPED_REPAIR",
                observed=selected["evidence_sha256"],
            ))
        report["selector"] = selected
        nodes.update(catalog)
        nodes.update(academic_nodes(original, continuation))
        verified = {"technical_sha256": technical_id, "selector": selected, "original_sha256": original_id,
                    "original": original, "continuation": continuation, "observation": observation}
    except GitHubDiscoveryUnavailable as exc:
        report["observed_main_sha"] = None
        return unavailable(circuit_wait(journal, clock, str(exc)))

    journal.record("github", None)
    return finish(verified)


def task_rows(root):
    path = academic.handoff._under(root, root / DISPATCH)
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=12)) as db:
        rows = db.execute("SELECT id,phase,evidence FROM tasks").fetchmany(201)
        require(len(rows) <= 200, "V12_DISPATCH_TASK_INVENTORY_UNBOUNDED")
        result = {}
        for ident, phase, body in rows:
            digest = selector.sha(body)
            require(db.execute("SELECT evidence FROM checkpoints WHERE sha256=?", (digest,)).fetchone() == (body,),
                    "V12_WORKER_CLAIM_RECEIPT_CHANGED")
            result[ident] = (phase, digest)
        return result


class Native:
    def __init__(self, repo, root):
        self.repo, self.root = repo, root
        self.owner = root / OWNER_LEDGER
        self.integration_artifact = selector.INTEGRATION / "verified_integration_receipts_v1.json"

    def verify_main(self, main):
        require(selector.github_main() == main == git(self.repo, "rev-parse", "HEAD")
                and not git(self.repo, "--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all"),
                "V12_CURRENT_PROTECTED_MAIN_OR_CLEAN_OWNER_SOURCE_UNVERIFIED")
        compare_contract(self.repo, main, read_blob=lambda path: selector.pinned_blob(self.repo, main, path))
        for path, source in (
            (self.root / "Yoga6ProtectedMergeAutoV1.py", "scripts/Yoga6ProtectedMergeAutoV1.py"),
            (self.root / "Run-Yoga6LongHorizonV12-Guard.ps1", "scripts/Run-Yoga6LongHorizonV8-Guard.ps1"),
            (selector.INTEGRATION / "verified_git_integration_v1.py", "scripts/verified_git_integration_v1.py"),
        ):
            require(selector.read_file(path) == selector.pinned_blob(self.repo, main, source),
                    "V12_OWNER_NATIVE_PACKAGE_DIFFERS_FROM_PROTECTED_MAIN")

    def inputs(self, main):
        def pin(path):
            try:
                return selector.pinned_blob(self.repo, main, path)
            except (OSError, subprocess.SubprocessError, ContinuityHold) as error:
                raise ContinuityHold("V12_PINNED_SOURCE_ARTIFACT_UNVERIFIED: " + path) from error

        selenium = "development_specs/approved_source_jobs_v1.json"
        ids = {row["job_id"] for row in json.loads(pin(selenium))["jobs"]}
        catalog, approvals, _ = selector.load_catalog(
            json.loads(pin(selector.CATALOG)), json.loads(pin(selector.APPROVALS)), ids,
        )
        active = task_rows(self.root)
        paths = {selector.CATALOG, selector.APPROVALS, automatic.POLICY, automatic.MANIFEST, selenium, RULES,
                 "selenium_pipeline/development_yoga6_next_task_v1.py",
                 "selenium_pipeline/development_yoga6_automatic_admission_v1.py",
                 "selenium_pipeline/development_yoga6_postworker_v1.py",
                 "scripts/Run-Yoga6V12AutonomousController.ps1", "scripts/verified_git_integration_v1.py"}
        modules = set()
        # Include exact candidate operands and direct tests of the named source
        # units. Unrelated files, timestamps and GitHub main SHA are excluded.
        for item in automatic.candidates(pin, (selector.OWNER, selector.SID)).values():
            paths.update((*item.inputs, item.task["target"]))
            modules.add(Path(item.task["source"]).stem)
        for module in sorted(modules):
            paths.update(automatic.direct_coverage_tests(self.repo, main, module))
        for task in catalog.values():
            paths.update(task[key] for key in ("source", "target", "test"))
        paths.update(row["review_file"] for row in approvals.values())
        tree = git(self.repo, "ls-tree", "-r", main, "--", *sorted(paths))
        technical = dict.fromkeys(paths)
        for row in tree.splitlines():
            identity, path = row.split("\t", maxsplit=1)
            require(path in paths and identity.split()[1] == "blob", "V12_TECHNICAL_BLOB_REQUIRED")
            technical[path] = selector.sha(pin(path))
        technical[str(self.owner)] = selector.sha(selector.read_file(self.owner))
        technical[str(self.integration_artifact)] = selector.sha(selector.read_file(self.integration_artifact, 32_000_000))
        technical["worker_claims"] = active

        task_nodes = {}
        for ident, task in catalog.items():
            if active.get(ident, (None,))[0] == "INTEGRATED":
                continue
            approval = approvals.get(ident)
            inputs = [dependency(task[key], verifier="Independent source reviewer and Windows pytest",
                                 authorization=TECHNICAL_AUTH, event="VERIFY_PINNED_SOURCE_AND_TEST",
                                 expected=task[key + "_sha256"], observed=technical[task[key]])
                      for key in ("source", "test")]
            review_file = approval["review_file"] if approval else selector.APPROVALS
            inputs.append(dependency(review_file, verifier="Protected Yoga6 task owner",
                                     authorization=TECHNICAL_AUTH, event="VERIFY_SCOPED_REVIEW_AND_GLOBAL_CLAIM",
                                     expected=approval and approval["review_sha256"], observed=technical[review_file]))
            phase, witness = active.get(ident, (None, None))
            dependencies = [name for name in task["requires"] if active.get(name, (None,))[0] != "INTEGRATED"]
            inputs.extend(github_dependency(DISPATCH, "VERIFY_INTEGRATED_TASK:" + name) for name in dependencies)
            task_nodes[ident] = node(WAIT, phase or "LIVE_SELECTOR_ADMISSION_REQUIRED", inputs,
                                     requires=dependencies, receipt=witness)

        checkout = academic.ProtectedCheckout(self.repo, main, selector.SID, "work/yoga6-outcome-longhorizon-v12")
        original = academic.observe_inputs(checkout, self.root)
        return technical, task_nodes, original

    def local_evidence(self):
        # Inspect the original claim even if live GitHub cannot be reached.
        # This path is read-only and cannot authenticate a new claim or CI.
        return {"original_owner_ledger_sha256": selector.sha(selector.read_file(self.owner)),
                "existing_worker_claims": task_rows(self.root)}

    def dispatch(self, main):
        return read_live_dispatch(self.root, main)

    def preflight(self):
        governor.owner_observation(state_dir=self.root, owner_ledger=self.owner, repo=self.repo,
                                   preflight=True, read_main=selector.github_main)

    def observe(self, main, *, academic):
        def reconcile(**inputs):
            from .development_yoga6_academic_frontier_v12 import reconcile_native

            require(inputs["head"] == main, "ACADEMIC_FRONTIER_PROTECTED_MAIN_MOVED")
            return reconcile_native(**inputs, count_unchanged=False)

        return governor.owner_observation(state_dir=self.root, owner_ledger=self.owner, repo=self.repo,
                                          reconcile_academic=reconcile if academic else None,
                                          evidence_driven=True, read_main=selector.github_main)

    def run(self, arguments, timeout):
        return subprocess.run(arguments, cwd=self.repo, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=timeout, check=False)

    def integrate(self):
        result = self.run([sys.executable, "-B", "-I", str(self.root / "Yoga6ProtectedMergeAutoV1.py"),
                           "--repo", str(self.repo), "--state", str(self.integration_artifact),
                           "--integrator", str(selector.INTEGRATION / "verified_git_integration_v1.py")], 2400)
        value = json.loads(result.stdout)
        require(result.returncode == 0 or value["status"] == "HELD", "V12_PROTECTED_INTEGRATION_UNVERIFIED")
        return value

    def bootstrap(self, main):
        result = self.run([sys.executable, "-B", "-m", "selenium_pipeline.development_session_bootstrap_v2",
                           "--check", "--repo", str(self.repo), "--state-dir", str(self.root),
                           "--owner-state", str(self.owner), "--shared-state-dir",
                           r"G:\My Drive\Projects\working_codes\MicroGen_AI_Web_Development_Handoff_v2",
                           "--apply-pr-refresh"], 1800)
        body = json.loads(result.stdout) if result.stdout else {}
        if body.get("reason") == "GITHUB_DISCOVERY_UNAVAILABLE":
            raise GitHubDiscoveryUnavailable(body["reason"])
        require(result.returncode == 0 and body.get("status") == "GLOBAL_HANDOFF_DISCOVERED"
                and body.get("main_sha") == main and body.get("refresh_deferred") is not True,
                "V12_FRESH_PR_INVENTORY_REQUIRED")

    def guard(self):
        result = self.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                           str(self.root / "Run-Yoga6LongHorizonV12-Guard.ps1")], 5 * 60 * 60)
        response = None
        for line in result.stdout.splitlines():
            if line.startswith(b"{"):
                response = json.loads(line)
        return result.returncode, response


def main():
    head = os.environ.get("MICROGEN_YOGA6_RECONCILED_MAIN")
    repo, root = selector.OWNER_REPO, selector.OWNER_ROOT
    try:
        require(selector.matches(selector.SOURCE_SHA, head) and sys.platform == "win32"
                and os.environ.get("COMPUTERNAME") == selector.OWNER
                and academic.handoff.windows_sid() == selector.SID, "PROTECTED_NATIVE_BOOTSTRAP_REQUIRED")
        with owner_journal(root) as journal:
            try:
                result = cycle(journal, head, Native(repo, root))
            except (ValueError, OSError, RuntimeError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
                reason = str(error) if isinstance(error, (ContinuityHold, governor.RecoveryAuditHold)) else type(error).__name__
                result = {"status": WAIT, "disposition": "HELD", "reason": reason,
                          "allowed_next_event": "RECONCILE_ORIGINAL_OWNER_OR_INTEGRATION_EVIDENCE"}
                result = {**result, "graph_sha256": journal.record("controller_hold", result)}
    except (ValueError, OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        result = {"status": WAIT, "disposition": "HELD", "reason": type(error).__name__}
    print(json.dumps(result, sort_keys=True))
    return 0 if "graph_sha256" in result else 2


if __name__ == "__main__":
    raise SystemExit(main())
