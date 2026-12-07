"""Continue an exhausted, protected-main Yoga6 selector through original evidence."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from . import acceptance_completion_scheduler_v1 as scheduler
from . import development_acceptance_frontier_v1 as frontier
from . import development_academic_handoff_v6 as handoff
from . import development_continuity_executor_v71 as offline
from . import development_outcome_engine_v6 as engine
from . import development_yoga6_longhorizon_history_v7 as history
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
    def observe(self):
        head = super().observe()
        handoff.require(self.git("ls-remote", "github", "refs/heads/main").split() ==
                        [head, "refs/heads/main"]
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


def reconcile(*, checkout: ProtectedCheckout, owner_root: Path, dispatch: dict):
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
                                         current_main_sha=head, receipt_pin=(name, sha))
            try:
                if approval["historical"] is not None:
                    return _source_work(spec=approval["historical"], export=export,
                                        checkout=checkout, state=state, acceptance=acceptance), acceptance
            except ERRORS as exc:
                return _wait("ORIGINAL_SOURCE_HANDOFF_HELD", acceptance,
                             original_source_dependency=str(exc)), acceptance
            return _wait("OPEN_ORIGINAL_G2_G3_GATES", acceptance,
                         original_source_dependency="OWNER_ATTESTED_QUARANTINE_OR_REVIEWED_REQUIREMENT_REQUIRED"), acceptance
    except ERRORS as exc:
        return _wait("ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED", approval_dependency=APPROVAL,
                     evidence_error=str(exc)), None


def reconcile_native(*, repo, owner_root, head, dispatch):
    from .development_yoga6_next_task_v1 import OWNER_REPO, OWNER_ROOT, SID

    handoff.require(repo == OWNER_REPO and owner_root == OWNER_ROOT,
                    "ACADEMIC_FRONTIER_NATIVE_OWNER_PATHS_REQUIRED")
    checkout = ProtectedCheckout(repo, head, SID, "work/yoga6-outcome-longhorizon-v12")
    return reconcile(checkout=checkout, owner_root=owner_root, dispatch=dispatch)
