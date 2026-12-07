"""On-demand YOGA6 frontier intake and independently revalidated source routing."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess

from . import development_academic_handoff_v6 as handoff
from . import development_continuity_executor_v71 as offline
from . import development_outcome_router_v5 as router
from . import acceptance_completion_scheduler_v1 as scheduler
from . import development_acceptance_frontier_v1 as frontier_writer
from . import ai_academic_review_consensus as consensus

CHECKPOINT = "outcome_engine_v6.json"
INPUT_ERRORS = (ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError)
MODEL = {"capability": "OFFLINE_ONLY_NO_MODEL_ACCESS", "new_model_requests": 0,
         "selenium_sends": 0, "paid_api_requests": 0, "automatic_model_restarts": 0}
REPAIR_HOLD = handoff.Hold(
    "INDEPENDENT_RED_GREEN_HANDLER_REQUIRED",
    "The frontier pins the original test but supplies neither an independently reproduced red "
    "on the original base nor a reviewed offline repair handler and green candidate",
    "Register a bounded handler for the exact original test and reproduce the red assertion, "
    "green candidate and passing controls in isolated state",
).as_record()


def _failure(exc: Exception, code: str, next_action: str) -> dict:
    if isinstance(exc, handoff.Hold):
        return exc.as_record()
    return {"code": code, "reason": str(exc), "next_allowed_action": next_action}


def _separate(left: Path, right: Path) -> bool:
    a, b = left.resolve(), right.resolve()
    return not a.is_relative_to(b) and not b.is_relative_to(a)


def _source(event: router.SourceEvent, *, state: Path, checkout: handoff.Checkout,
            frontier: handoff.Frontier | None) -> None:
    router._check_checkout(event, checkout.observe)
    pins = [event.queue, event.independent_consensus]
    if event.quote_candidates is not None:
        pins.append(event.quote_candidates)
    roots = [event.original_folder, *(pin.path.parent for pin in pins)]
    forbidden = [state, checkout.repo, *(frontier.roots() if frontier else ())]
    handoff.require(all(root.is_dir() and not handoff.redirected(root)
                        and all(_separate(root, other) for other in forbidden) for root in roots),
                    "Original source and V6 execution roots must be isolated")
    for pin in pins:
        handoff._under(pin.path.parent, pin.path)
    for name in router.SOURCE_FILES:
        handoff._under(event.original_folder, event.original_folder / name)
    handoff.require(event.queue.path.name == "queue.json", "The owning validator requires queue.json")
    queue = router._packet(event.queue)
    jobs = queue["slide_jobs"]
    handoff.require(type(jobs) is list and 1 <= len(jobs) <= 200, "Unbounded original slide queue")
    for path in event.queue.path.parent.glob("*.json"):
        handoff._under(event.queue.path.parent, path)
    if event.quote_candidates is not None:
        quotes = router._packet(event.quote_candidates)
        handoff.require(type(quotes["utterances"]) is list and len(quotes["utterances"]) <= 2,
                        "Supply at most two original quote targets per bounded V6 invocation")
    envelope = router._packet(event.independent_consensus)
    observed = consensus.reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                                       folder=event.original_folder)
    router._packet(event.queue)
    handoff.require(observed == envelope.get("result"),
                    "Consensus envelope differs from the owning saved-review validator")


def _receipts(progress: dict, plan: dict, state: Path) -> list[dict]:
    proofs = []
    for task in plan["tasks"]:
        ident = task["id"]
        if progress["tasks"][ident]["status"] != "passed":
            continue
        starts = [event["detail"] for event in progress["events"]
                  if event["event"] == "worker_started" and event["task"] == ident]
        handoff.require(len(starts) == 1 and type(starts[0]["pid"]) is int
                        and starts[0]["pid"] > 0
                        and re.fullmatch(r"[a-f0-9]{32}", starts[0]["token"]),
                        "Passed V7.1 task has no unique observed original worker")
        start = starts[0]
        path = handoff._under(state / "results", state / "results" / (start["token"] + ".json"))
        receipt = offline._result(path, task, start["token"])
        handoff.require(receipt and receipt["status"] == "passed"
                        and receipt.get("worker_pid") == start["pid"]
                        and receipt["evidence"] == {"sha256": task["params"]["sha256"]},
                        "Original V7.1 receipt lacks the expected independent SHA observation")
        proofs.append({"task": ident, **start, "receipt": str(path),
                       "receipt_sha256": offline._sha(path), "evidence": receipt["evidence"]})
    return proofs


def _dispatch(work_file: Path, frontier: handoff.Frontier, checkout: handoff.Checkout,
              state: Path, records: dict, save, *, read_admission=None) -> None:
    ident = work_file.stem
    if read_admission is None:
        def read_admission():
            return handoff.admit(frontier=frontier, work_file=work_file, checkout=checkout)
    admission = read_admission()
    plan = admission["plan"]
    record = records[ident]
    if "admission" in record:
        handoff.require(record["admission"] == admission,
                        "Previously claimed frontier work or its original evidence changed")
    else:
        record.update(admission=admission, receipts=[], next_task=plan["tasks"][0]["id"],
                      status="CLAIMED")
        save()
    work_dir = handoff._under(state, state / "work" / admission["fingerprint"])
    plan_file = handoff._under(work_dir, work_dir / "plan.json")
    worker_state = handoff._under(work_dir, work_dir / "v71")
    if plan_file.exists():
        handoff.require(offline._plan(plan_file) == plan, "Committed V7.1 handoff plan changed")
    else:
        handoff.require(not worker_state.exists(), "Original V7.1 plan required for reconciliation")
        offline._atomic_json(plan_file, plan)

    previous = list(record["receipts"])
    if len(previous) == len(plan["tasks"]):
        report = offline._read_json(handoff._under(worker_state, worker_state / "state.json"))
        handoff.require(_receipts(report, plan, worker_state) == previous,
                        "Previously verified original worker receipts changed")
        record.update(status="VERIFIED_OFFLINE_INTEGRITY", next_task=None, hold=REPAIR_HOLD)
        save()
        return
    # Each call admits at most one new child. A restart can reconcile a previous
    # child before that dispatch. The native plan enforces the dependency.
    for _ in plan["tasks"]:
        report = offline.execute(plan_path=plan_file, state_dir=worker_state,
                                 repo_root=checkout.repo, max_dispatch=1)
        handoff.require(read_admission() == admission,
                        "Original frontier evidence changed during the worker")
        proofs = _receipts(report, plan, worker_state)
        handoff.require(proofs[:len(record["receipts"])] == record["receipts"],
                        "Previously verified original worker receipts changed")
        record["receipts"] = proofs
        if report["project_complete"]:
            record.update(status="VERIFIED_OFFLINE_INTEGRITY", next_task=None, hold=REPAIR_HOLD)
        else:
            pending = plan["tasks"][len(proofs)]["id"]
            task = report["tasks"][pending]
            if report["status"] != "PAUSED_WITH_PENDING_ELIGIBLE_TASKS":
                reason = task.get("evidence", {})
                record.update(status="HELD", next_task=None, hold={
                    "code": reason.get("reason", "OFFLINE_WORKER_UNVERIFIED"),
                    "reason": "The original V7.1 worker has no verified result",
                    "worker_evidence": reason,
                    "next_allowed_action": "Inspect the original V7.1 claim and worker receipt",
                })
                save()
                break
            record.update(status="CLAIMED", next_task=pending)
        save()
        if report["project_complete"]:
            break


def _runtime_source() -> dict:
    paths = [Path(__file__), *(Path(module.__file__) for module in (
        handoff, offline, router, scheduler, frontier_writer, consensus,
    ))]
    return {path.name: offline._sha(path) for path in paths}


def run(*, state_dir: Path, checkout: handoff.Checkout, frontier: handoff.Frontier | None = None,
        source_event: router.SourceEvent | None = None, scheduled_check: bool = False) -> dict:
    """Drain independent observed work under an exact-head, single-owner checkpoint."""
    head = checkout.observe()
    state_dir = Path(state_dir).absolute()
    roots = (checkout.repo, *(frontier.roots() if frontier else ()))
    handoff.require(not handoff.redirected(state_dir) and type(scheduled_check) is bool
                    and all(root.is_dir() and not handoff.redirected(root)
                            and _separate(state_dir, root) for root in roots)
                    and all(_separate(root, other) for i, root in enumerate(roots)
                            for other in roots[i + 1:]), "V6 execution and intake roots must be isolated")
    identity = {"head": head, "branch": handoff.BRANCH, "host": "YOGA6",
                "owner_sid": checkout.owner_sid, "repo": str(checkout.repo.resolve()),
                "frontier_roots": [str(path.resolve()) for path in roots[1:]],
                "runtime_source_sha256": _runtime_source()}
    with offline._exclusive(state_dir):
        path = handoff._under(state_dir, state_dir / CHECKPOINT)
        state = (offline._read_json(path) if path.exists() else {
            "schema_version": 1, "identity": identity, "scheduled_checks": 0,
            "records": {}, "model": MODEL,
        })
        handoff.require(state["schema_version"] == 1 and state["identity"] == identity
                        and state["model"] == MODEL, "V6 checkpoint owner or exact source changed")

        def save():
            offline._atomic_json(path, state)

        source_state = handoff._under(state_dir, state_dir / "source_v5")
        if scheduled_check:
            state["scheduled_checks"] += 1
            save()
            return {"status": "DIAGNOSTIC_TICK", "checkpoint": str(path),
                    "scheduled_checks": state["scheduled_checks"], "new_verified_offline_tasks": 0,
                    "new_verified_engineering_repairs": 0, "model": MODEL}

        state["controller_pid"] = os.getpid()
        source_hold = None
        if source_event is not None:
            try:
                _source(source_event, state=state_dir, checkout=checkout, frontier=frontier)
            except INPUT_ERRORS as exc:
                source_hold = _failure(exc, "SOURCE_EVENT_UNVERIFIED",
                                       "Supply the exact queue and owning saved-review validator result")
                source_event = None
        try:
            source = router.route_event(state_dir=source_state, event=source_event,
                                        observe_head=checkout.observe)
        except (*INPUT_ERRORS, RuntimeError) as exc:
            source_hold = _failure(exc, "SOURCE_CHECKPOINT_HELD",
                                   "Reconcile the original V5 checkpoint and saved evidence")
            source = {"cursor": state.get("source", {}).get("cursor"), "new_verified_source_qa": 0,
                      "new_g2_source_agreement_units": [], "executed_source_tasks": []}
        if source_hold:
            source.update(consensus_event_verified=False, holds=[source_hold])
        state["source"] = {
            **{key: source[key] for key in ("cursor", "holds", "consensus_event_verified")},
            "v5_checkpoint": str(source_state / "outcome_router_v5.json"),
            "new_quote_witnesses": [
                {"fingerprint": row["task"]["fingerprint"], "unit": row["task"]["unit"],
                 "witness_sha256": row["witness_sha256"]}
                for row in source["executed_source_tasks"] if row["status"] == "VERIFIED_SOURCE_ONLY"
            ],
        }
        save()

        intake_hold = None
        candidates = []
        try:
            if frontier is not None:
                candidates = frontier.candidates()
            if not candidates:
                raise handoff.Hold(
                    "ORIGINAL_STAGED_WORK_REQUIRED", "No original frontier-staged work item was supplied",
                    "Supply the original staged JSON, scheduler receipt, one-Send journal, reply and pinned test")
        except INPUT_ERRORS as exc:
            intake_hold = _failure(exc, "FRONTIER_INTAKE_HELD",
                                   "Supply the bounded original frontier work directory")

        verified = 0
        records = state["records"]
        for work_file in candidates:
            if not handoff.JOB_ID.fullmatch(work_file.stem):
                intake_hold = _failure(ValueError("Invalid frontier work filename"), "FRONTIER_INTAKE_HELD",
                                       "Supply the original frontier job ID and file")
                continue
            record = records.setdefault(work_file.stem, {})
            previous_count = len(record.get("receipts", []))
            try:
                _dispatch(work_file, frontier, checkout, state_dir, records, save)
            except (*INPUT_ERRORS, RuntimeError) as exc:
                record.update(status="HELD", hold=_failure(
                    exc, "FRONTIER_EVIDENCE_UNVERIFIED",
                    "Re-attest the pinned original inputs and reconcile any original offline claim"))
                save()
            verified += len(record.get("receipts", [])) - previous_count

        state["intake_hold"] = intake_hold
        state["last_observation"] = {
            "new_verified_offline_tasks": verified,
            "new_verified_source_qa": source["new_verified_source_qa"],
            "new_g2_source_agreement_units": source["new_g2_source_agreement_units"],
        }
        save()
        return {"status": ("OFFLINE_ADVANCED" if verified or source["new_verified_source_qa"]
                           or source["new_g2_source_agreement_units"] else "HOLD"),
                "checkpoint": str(path), **state, **state["last_observation"],
                "new_verified_engineering_repairs": 0, "student_publication_authorized": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--head", required=True)
    parser.add_argument("--owner-sid", required=True)
    parser.add_argument("--state-dir", required=True, type=Path)
    names = ("control", "backlog", "acceptance", "originals")
    for name in names:
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--scheduled-check", action="store_true")
    args = parser.parse_args(argv)
    roots = [getattr(args, name) for name in names]
    if any(roots) and not all(roots):
        parser.error("Supply all four isolated frontier input roots")
    checkout = handoff.Checkout(args.repo.absolute(), args.head, args.owner_sid)
    frontier = handoff.Frontier(*(path.absolute() for path in roots)) if all(roots) else None
    try:
        report = run(state_dir=args.state_dir, checkout=checkout, frontier=frontier,
                     scheduled_check=args.scheduled_check)
    except (*INPUT_ERRORS, RuntimeError) as exc:
        print(json.dumps({"status": "EXECUTION_HELD", "reason": str(exc), "model": MODEL}))
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] != "HOLD" else 2


if __name__ == "__main__":
    raise SystemExit(main())
