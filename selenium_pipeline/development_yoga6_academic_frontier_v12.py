"""Continue an exhausted, protected-main Yoga6 selector through original evidence."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import subprocess
from typing import Callable

from . import acceptance_completion_scheduler_v1 as scheduler
from . import development_acceptance_frontier_v1 as frontier
from . import development_academic_handoff_v6 as handoff
from . import development_continuity_executor_v71 as offline
from . import development_outcome_engine_v6 as engine
from . import development_yoga6_longhorizon_history_v7 as history
from .development_session_bootstrap_v2 import GitHubDiscoveryUnavailable
from .recovery_registry import lookup_mechanism


KIND = "academic_evidence_frontier_recovery"
SIGNATURE = "YOGA6_SELECTOR_EXHAUSTED_BEFORE_ACADEMIC_FRONTIER_HANDOFF"
MECHANISM = "RECONCILE_CURRENT_SELECTOR_AND_FORWARD_ATTESTED_ORIGINAL_WORK"
APPROVAL = "development_specs/yoga6_academic_frontier_approval_v1.json"
EXPORT = "academic_frontier_owner_export_v1"
STATE = "academic_frontier_v12"
WAIT = "WAIT_GENUINE_INDEPENDENT_ACCEPTANCE_EVIDENCE"
ERRORS = (ValueError, OSError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError)


@dataclass(frozen=True)
class ProtectedCheckout(handoff.Checkout):
    read_main: Callable[[], str] | None = None

    def observe(self):
        head = super().observe()
        remote = (self.git("ls-remote", "github", "refs/heads/main").split() if self.read_main is None
                  else [self.read_main(), "refs/heads/main"])
        handoff.require(remote == [head, "refs/heads/main"]
                        and not self.git("--no-optional-locks", "status", "--porcelain=v1",
                                         "--untracked-files=all"),
                        "ACADEMIC_FRONTIER_PROTECTED_MAIN_MOVED_OR_DIRTY")
        return head


def _approval(checkout):
    path = checkout.repo / APPROVAL
    pin = handoff._git_bound_sha(checkout.repo, checkout.head, APPROVAL, 240_000)
    if pin is None:
        return None
    row, observed = frontier.read_json(path)
    handoff.require(pin == observed and row.keys() == {"schema_version", "receipt", "historical"}
                    and type(row["schema_version"]) is int and row["schema_version"] == 1
                    and type(row["receipt"]) is dict
                    and row["receipt"].keys() == {"filename", "sha256"},
                    "ACADEMIC_FRONTIER_PROTECTED_APPROVAL_INVALID")
    return row


def _wait(reason, acceptance=None, **details):
    if acceptance is None:
        gates = [{"gate_id": row["gate_id"], "status": "ORIGINAL_EVIDENCE_UNVERIFIED",
                  "next_action": row["next_action"]} for row in scheduler._gate_matrix({})]
    else:
        gates = acceptance["remaining_gate_evidence"]
    return {"status": WAIT, "disposition": "HELD", "reason": reason,
            "next_gate": gates[0] if gates else None, "remaining_gates": gates,
            "provider_sends": 0, "paid_api_requests": 0,
            "student_publication_authorized": False, **details}


def observe_inputs(checkout, owner_root):
    """Observe only named, protected-pinned originals. Never admits a worker."""
    from .development_yoga6_evidence_graph_v1 import dependency, sha

    approval = _approval(checkout)
    export = handoff._under(owner_root, owner_root / EXPORT)
    acceptance = export / scheduler.ROOT
    witnesses = []

    def add(path, expected, limit):
        observed = None
        try:
            path = handoff._under(export, path)
            if path.is_file() and 0 < path.stat().st_size <= limit:
                observed = sha(path.read_bytes())
        except (OSError, ValueError):
            pass
        witnesses.append(dependency(path, verifier="Original evidence owner and completion scheduler",
                                    authorization=APPROVAL, event="RESTORE_OR_VERIFY_ORIGINAL_BYTES",
                                    expected=expected, observed=observed))
        return expected == observed

    approval_sha = handoff._git_bound_sha(checkout.repo, checkout.head, APPROVAL, 240_000)
    if approval is None:
        return approval_sha, witnesses, "OWNER_ATTESTED_ORIGINAL_ACCEPTANCE_RECEIPT_REQUIRED"
    name, expected = approval["receipt"]["filename"], approval["receipt"]["sha256"]
    handoff.require(type(name) is str and re.fullmatch(r"[a-f0-9]{64}\.json", name)
                    and type(expected) is str and frontier.HEX.fullmatch(expected),
                    "ACADEMIC_FRONTIER_PROTECTED_RECEIPT_PIN_INVALID")
    receipt_ok = add(acceptance / name, expected, 2_000_000)
    spec = approval["historical"]
    if spec is not None:
        roots = {"acceptance": str(acceptance), "control": str(export / "control"),
                 "backlog": str(export / "backlog"), "originals": str(export / "originals")}
        handoff.require(type(spec) is dict and spec.get("roots") == roots
                        and type(spec.get("pins")) is dict and len(spec["pins"]) <= 12,
                        "ORIGINAL_OWNER_EXPORT_ROOTS_REQUIRED")
        for ident, pins in sorted(spec["pins"].items()):
            handoff.require(handoff.JOB_ID.fullmatch(ident) and isinstance(pins, dict)
                            and all(str(pins.get(key, "")) == pins.get(key)
                                    and frontier.HEX.fullmatch(pins[key])
                                    for key in history.COMPONENTS if key != "git_base"),
                            "ORIGINAL_OWNER_EXPORT_PINS_INVALID")
            original = Path(roots["backlog"]) / "state" / ident
            manifest = Path(roots["backlog"]) / "inbox" / (ident + ".json")
            add(Path(roots["control"]) / handoff.WORK_DIRECTORY / manifest.name, pins["staged_work"], 240_000)
            add(original / "coding_state.json", pins["one_send_ledger"], 240_000)
            add(original / "original_model_reply.txt", pins["saved_reply"], handoff.MAX_REPLY)
            if add(manifest, pins["manifest"], 240_000):
                job, manifest_sha = handoff.read_json(handoff._under(export, manifest))
                handoff.require(manifest_sha == pins["manifest"], "ORIGINAL_MANIFEST_CHANGED_DURING_OBSERVATION")
                name = pins.get("exported_repo")
                if name is not None:
                    handoff.require(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}", name),
                                    "ORIGINAL_GIT_EXPORT_NAME_INVALID")
                originals = Path(roots["originals"])
                repo = handoff._under(originals, originals / name if name is not None else Path(job["repo"]))
                test = job["test"]
                handoff.require(isinstance(test, str) and re.fullmatch(r"tests/test_[a-z0-9_]+\.py", test),
                                "ORIGINAL_INDEPENDENT_TEST_PATH_INVALID")
                add(repo / test, pins["independent_test"], 11_999)
                base = pins.get("git_base")
                handoff.require(isinstance(base, str) and re.fullmatch(r"[a-f0-9]{40}", base),
                                "ORIGINAL_GIT_BASE_PIN_INVALID")
                base_sha = None
                try:
                    metadata = handoff.original_git_metadata(originals, repo)
                    if metadata.exists():
                        body = subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo),
                                                        "cat-file", "commit", base], stderr=subprocess.PIPE, timeout=20)
                        content = f"commit {len(body)}\0".encode() + body
                        if hashlib.sha1(content).hexdigest() == base:
                            base_sha = sha(content)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
                witnesses.append({**dependency(repo / ".git", verifier="Original source Git commit identity",
                                                authorization=APPROVAL, event="VERIFY_ORIGINAL_GIT_BASE",
                                                expected=base_sha, observed=base_sha), "expected_git_oid": base})
            if pins["scheduler_receipt"] != expected:
                # The receipt's filename is its payload SHA, distinct from its file SHA.
                receipt_dir = handoff._under(export, acceptance)
                paths = sorted(receipt_dir.glob("*.json"))
                handoff.require(len(paths) <= 64, "ORIGINAL_SCHEDULER_RECEIPT_INVENTORY_UNBOUNDED")
                for path in paths:
                    if re.fullmatch(r"[a-f0-9]{64}\.json", path.name):
                        if add(path, pins["scheduler_receipt"], 2_000_000):
                            break
                        witnesses.pop()
                else:
                    witnesses.append(dependency(receipt_dir, verifier="Original completion scheduler",
                                                authorization=APPROVAL, event="RESTORE_EXACT_SCHEDULER_RECEIPT",
                                                expected=pins["scheduler_receipt"]))
        work_state = handoff._under(owner_root, owner_root / STATE)
        dispatch = handoff._under(work_state, work_state / "original_source_dispatch_v1.json")
        if dispatch.is_file():
            original, _ = frontier.read_json(dispatch, 2_000_000)
            handoff.require(original.get("schema_version") == 1 and type(original.get("records")) is dict,
                            "ORIGINAL_SOURCE_DISPATCH_JOURNAL_INVALID")
            for ident in sorted(spec["pins"].keys() & original["records"].keys()):
                record = original["records"][ident]
                if not record:
                    continue
                pins = spec["pins"][ident]
                fingerprint = sha(":".join(pins[key] for key in ("manifest", "independent_test", "saved_reply")).encode())
                handoff.require(record.get("admission", {}).get("fingerprint") == fingerprint,
                                "ORIGINAL_SOURCE_WORKER_FINGERPRINT_INVALID")
                worker = handoff._under(work_state, work_state / "work" / fingerprint / "v71" / "state.json")
                if worker.is_file():
                    _, observed = frontier.read_json(worker, 2_000_000)
                    witnesses.append(dependency(worker, verifier="V7.1 claim, process and receipt reconciliation",
                                                authorization=APPROVAL, event="RECONCILE_ORIGINAL_LOCAL_WORKER_RESULT",
                                                expected=observed, observed=observed))
    return approval_sha, witnesses, None if receipt_ok else "ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED"


def _source_work(*, spec, export, checkout, state, acceptance):
    roots = {"acceptance": str(export / scheduler.ROOT),
             "control": str(export / "control"), "backlog": str(export / "backlog"),
             "originals": str(export / "originals")}
    handoff.require(type(spec) is dict and spec.get("roots") == roots,
                    "ORIGINAL_OWNER_EXPORT_ROOTS_REQUIRED")
    entries, holds, overall = history.prepare(spec, checkout, state)
    records_path = handoff._under(state, state / "original_source_dispatch_v1.json")
    if records_path.exists():
        journal, _ = frontier.read_json(records_path)
        handoff.require(journal.get("schema_version") == 1 and type(journal.get("records")) is dict,
                        "ORIGINAL_SOURCE_DISPATCH_JOURNAL_INVALID")
    else:
        handoff.require(not (state / "work").exists(), "ORIGINAL_SOURCE_DISPATCH_JOURNAL_REQUIRED")
        journal = {"schema_version": 1, "records": {}}
    records = journal["records"]

    def save():
        frontier._atomic_json(records_path, journal)

    eligible = []
    for ident, inputs, path, pins, admitted in entries:
        job, job_sha = frontier.read_json(handoff._under(inputs.backlog, inputs.backlog / "inbox" / path.name))
        handoff.require(job_sha == pins["manifest"], "Owner-attested original manifest changed")
        if (admitted["checkout_target_sha256"] is not None
                and handoff._git_bound_sha(checkout.repo, checkout.head, job["test"], 11_999)
                == pins["independent_test"]):
            holds[ident] = {"code": "ORIGINAL_SOURCE_ALREADY_PRESENT_ON_PROTECTED_MAIN"}
            continue
        eligible.append((ident, inputs, path, pins, admitted))
    if not eligible:
        return _wait("NO_ELIGIBLE_ORIGINAL_QUARANTINED_SOURCE_JOB", acceptance,
                     original_source_holds=holds, original_source_dependency=overall)

    # Reconcile an interrupted claim first, then favor an unclaimed job over
    # an already verified one. There is at most one original job per cycle.
    def priority(item):
        status = records.get(item[0], {}).get("status")
        return {"CLAIMED": 0, None: 1, "VERIFIED_OFFLINE_INTEGRITY": 3}.get(status, 2)

    ident, inputs, path, pins, admitted = min(eligible, key=priority)

    def read_admission():
        checkout.observe()
        observed = history.admit(inputs, path, pins, checkout)
        handoff.require(observed == admitted, "Original admission changed during forwarding")
        return observed

    record = records.setdefault(ident, {})
    previous_count = len(record.get("receipts", []))
    try:
        engine._dispatch(path, inputs, checkout, state, records, save,
                         read_admission=read_admission)
    except GitHubDiscoveryUnavailable:
        raise
    except ERRORS as exc:
        return _wait("ORIGINAL_SOURCE_FORWARDING_HELD", acceptance, job_id=ident,
                     original_source_dependency=str(exc))
    reason = ("ORIGINAL_SOURCE_REPAIR_REQUIRES_AUTHORIZED_HANDLER"
              if record["status"] == "VERIFIED_OFFLINE_INTEGRITY"
              else "ORIGINAL_SOURCE_WORKER_RESULT_REQUIRED")
    return _wait(reason, acceptance,
                 job_id=ident, original_source_status=record["status"],
                 original_source_dependency=record.get("hold"),
                 verified_offline_worker_receipts=record["receipts"],
                 new_verified_offline_worker_receipts=len(record["receipts"]) - previous_count)


def reconcile(*, checkout: ProtectedCheckout, owner_root: Path, dispatch: dict,
              count_unchanged=True):
    """Return a durable governor outcome and its independently verified input."""
    head = checkout.observe()
    handoff.require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM,
                    "YOGA6_ACADEMIC_FRONTIER_HANDLER_UNREGISTERED")
    handoff.require(dispatch.get("main_sha") == head
                    and dispatch.get("status") == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
                    and dispatch.get("technical_scope_verified") is True,
                    "ACADEMIC_FRONTIER_REQUIRES_VERIFIED_CURRENT_SELECTOR_EXHAUSTION")
    export = handoff._under(owner_root, owner_root / EXPORT)
    state = handoff._under(owner_root, owner_root / STATE)
    try:
        approval = _approval(checkout)
        if approval is None:
            return _wait("OWNER_ATTESTED_ORIGINAL_ACCEPTANCE_RECEIPT_REQUIRED",
                         approval_dependency=APPROVAL), None
        path = handoff._under(export, export / scheduler.ROOT)
        handoff.require(path.is_dir(), "ORIGINAL_COMPLETION_SCHEDULER_EXPORT_REQUIRED")
        receipt = approval["receipt"]
        name, sha = receipt["filename"], receipt["sha256"]
        handoff.require(type(name) is str and re.fullmatch(r"[a-f0-9]{64}\.json", name)
                        and type(sha) is str and frontier.HEX.fullmatch(sha),
                        "ACADEMIC_FRONTIER_PROTECTED_RECEIPT_PIN_INVALID")
        handoff._under(path, path / name)
        with offline._exclusive(state):
            checkout.observe()
            handoff._under(state, state / "academic_progress_watch_v1.json")
            acceptance = frontier.assess(acceptance_root=path, backlog_root=None,
                                         control_root=state, repo_root=checkout.repo,
                                         current_main_sha=head, receipt_pin=(name, sha),
                                         count_unchanged=count_unchanged)
            try:
                if approval["historical"] is not None:
                    return _source_work(spec=approval["historical"], export=export,
                                        checkout=checkout, state=state, acceptance=acceptance), acceptance
            except GitHubDiscoveryUnavailable:
                raise
            except ERRORS as exc:
                return _wait("ORIGINAL_SOURCE_HANDOFF_HELD", acceptance,
                             original_source_dependency=str(exc)), acceptance
            return _wait("OPEN_ORIGINAL_G2_G3_GATES", acceptance,
                         original_source_dependency="OWNER_ATTESTED_QUARANTINE_OR_REVIEWED_REQUIREMENT_REQUIRED"), acceptance
    except GitHubDiscoveryUnavailable:
        raise
    except ERRORS as exc:
        return _wait("ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED", approval_dependency=APPROVAL,
                     evidence_error=str(exc)), None


def reconcile_native(*, repo, owner_root, head, dispatch, count_unchanged=True):
    from .development_yoga6_next_task_v1 import OWNER_REPO, OWNER_ROOT, SID, github_main

    handoff.require(repo == OWNER_REPO and owner_root == OWNER_ROOT,
                    "ACADEMIC_FRONTIER_NATIVE_OWNER_PATHS_REQUIRED")
    checkout = ProtectedCheckout(repo, head, SID, "work/yoga6-outcome-longhorizon-v12", read_main=github_main)
    return reconcile(checkout=checkout, owner_root=owner_root, dispatch=dispatch,
                     count_unchanged=count_unchanged)
