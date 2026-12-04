"""Admit read-only G2 source evidence from the signed V7 owner manifest."""

from dataclasses import replace
import os
from pathlib import Path

from . import development_academic_handoff_v6 as handoff
from . import development_continuity_executor_v71 as offline
from . import development_outcome_engine_v6 as engine
from . import development_outcome_router_v5 as router
from . import development_yoga6_longhorizon_history_v7 as history
from .recovery_registry import lookup_mechanism

SIGNATURE = "V7_OWNER_PINNED_G2_SOURCE_EVENT"
MECHANISM = "REVALIDATE_SAVED_REVIEWS_AND_DISPATCH_BOUNDED_PUBLISHER_QUOTE"
DELTA_SIGNATURE = "V7_G2_DURABLE_SOURCE_AGREEMENT_DELTA"
DELTA_MECHANISM = "COMPARE_ACCEPTED_UNITS_WITH_PRIOR_SEALED_CURSOR"
STALL_SIGNATURE = "V7_G2_SOURCE_AGREEMENT_STALL"
STALL_MECHANISM = "ESCALATE_DISTINCT_VERIFIED_OBSERVATIONS_WITHOUT_NEW_SOURCE_AGREEMENT"
QUOTE_HOLD_SIGNATURE = "V7_G2_UNVERIFIED_OPTIONAL_QUOTE_PACKET"
QUOTE_HOLD_MECHANISM = "HOLD_QUOTE_PACKET_AND_CONTINUE_OWNING_SAVED_REVIEW_RECONCILIATION"
QUOTE_TASK_SIGNATURE = "V7_G2_SOURCE_QUOTE_TASK_HELD"
QUOTE_TASK_MECHANISM = "PERSIST_ORIGINAL_QUOTE_FAILURE_AND_ADVANCE_VERIFIED_REVIEW_CURSOR"
UNVERIFIED = "G2_ORIGINAL_SOURCE_EVENT_UNVERIFIED"


def _quote_hold(exc):
    handoff.require(lookup_mechanism("yoga6_dev_code_supervisor", QUOTE_HOLD_SIGNATURE)
                    == QUOTE_HOLD_MECHANISM, "Missing registered V7 optional quote recovery")
    return {"code": "QUOTE_PACKET_UNVERIFIED", "reason": str(exc),
            "next_allowed_action": "Supply a valid owner-pinned original quote packet"}


def _event(spec, checkout, directory):
    handoff.require(type(spec) is dict and set(spec) == {"root", "original", "queue", "consensus", "quotes"},
                    "Provide the original export root and exact queue, consensus and optional quote pins")
    root = Path(spec["root"])
    handoff.require(root.is_absolute() and root == root.resolve() and root.is_dir()
                    and not any(handoff.redirected(path) for path in (root, *root.parents))
                    and all(engine._separate(root, path) for path in
                            (checkout.repo, directory, history.CHECKPOINTS, history.RUNTIME)),
                    "Use an isolated, owner-exported original source directory")

    def under(name):
        path = Path(name)
        handoff.require(not path.anchor and ".." not in path.parts, "Provide an export-relative evidence path")
        return handoff._under(root, root / path)

    def pin(row):
        handoff.require(type(row) is dict and set(row) == {"path", "sha256"}
                        and isinstance(row["sha256"], str) and handoff.HEX.fullmatch(row["sha256"]),
                        "Invalid owner-attested G2 file pin")
        return router.FilePin(under(row["path"]), row["sha256"])

    event = router.SourceEvent(checkout.head, under(spec["original"]), pin(spec["queue"]),
                               pin(spec["consensus"]))
    try:
        if spec["quotes"] is not None:
            event = replace(event, quote_candidates=pin(spec["quotes"]))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return event, _quote_hold(exc)
    return event, None


def observe(spec, checkout, directory, prior):
    """Re-run the existing saved-review and source-only owners before granting technical credit."""
    handoff.require(lookup_mechanism("yoga6_dev_code_supervisor", SIGNATURE) == MECHANISM,
                    "Missing registered V7 source evidence handler")
    event, quote_hold = _event(spec, checkout, directory)
    engine._source(replace(event, quote_candidates=None), state=directory, checkout=checkout, frontier=None)
    cursor, unresolved = router._reconcile(event, prior["cursor"] if prior else None)
    handoff.require(lookup_mechanism("yoga6_dev_code_supervisor", STALL_SIGNATURE) == STALL_MECHANISM,
                    "Missing registered V7 source agreement stall recovery")
    academic_observation = router._address([cursor["accepted"], unresolved])
    unchanged = 0
    new_units = []
    if prior:
        handoff.require(lookup_mechanism("yoga6_dev_code_supervisor", DELTA_SIGNATURE) == DELTA_MECHANISM,
                        "Missing registered V7 source agreement cursor recovery")
        new_units = sorted(cursor["accepted"].keys() - prior["cursor"]["accepted"].keys())
        previous_observation = prior.get("academic_observation_sha256")
        if unresolved and not new_units and previous_observation is not None:
            unchanged = prior["unchanged_academic_observations"] + int(
                previous_observation != academic_observation)
    router._check_checkout(event, checkout.observe)
    candidates = {}
    if event.quote_candidates is not None and unresolved:
        try:
            packet = router._packet(event.quote_candidates)
            handoff.require(type(packet.get("utterances")) is list and len(packet["utterances"]) <= 2,
                            "Supply a bounded packet with at most two original quote targets")
            candidates = router._quote_inputs(event, cursor["source"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            quote_hold = _quote_hold(exc)
            event = replace(event, quote_candidates=None)
    input_sha = router._address(spec)
    state = handoff._under(directory, directory / "g2")
    checkpoint = handoff._under(state, state / "outcome_router_v5.json")
    before = offline._read_json(checkpoint) if checkpoint.is_file() else {}
    known_witnesses = prior["quote_witnesses"] if prior else []
    if prior:
        previous = before.get("cursor")
        handoff.require(previous and previous["scope"] == prior["cursor"]["scope"]
                        and prior["cursor"]["accepted"].items() <= previous["accepted"].items(),
                        "The original G2 router cursor is missing or rolled back")
        for proof in known_witnesses:
            row = before["work"][proof["fingerprint"]]
            handoff.require(row["status"] == "VERIFIED_SOURCE_ONLY"
                            and proof["witness_sha256"] == row["witness_sha256"] == router._address(row["witness"]),
                            "The original G2 quote witness is missing or changed")
        if (previous_observation is not None and prior["input_sha256"] == input_sha
                and prior.get("quote_packet_hold") == quote_hold
                and offline._sha(checkpoint) == prior["router_checkpoint_sha256"]):
            return prior, 0, []

    # Recheck an orphan against the currently approved original file and quote.
    # The source-only proof is local; no reviewer or provider request is retried.
    observed = {proof["fingerprint"] for proof in known_witnesses}
    reconciled = []
    task_holds = {}
    for unit, citations in candidates.items():
        if unit not in unresolved or not citations:
            continue
        try:
            page, quote, digest = router._first_quote(citations)
        except ValueError:
            # The original router records this candidate's failure with its unit.
            continue
        fingerprint = router._address([cursor["scope"], "SOURCE_ONLY_QA", unit, page, digest])
        row = before.get("work", {}).get(fingerprint)
        if fingerprint in observed or not row or row["status"] != "VERIFIED_SOURCE_ONLY":
            continue
        try:
            witness = router.prove_source_quote_occurrence(
                source_pdf=event.original_folder / "source.pdf", expected_sha256=cursor["source"]["source"],
                page_number=page, verbatim_quote=quote,
            )
            handoff.require(witness["quote_sha256"] == digest and witness == row["witness"]
                            and row["witness_sha256"] == router._address(witness),
                            "The earlier G2 quote proof differs from its original receipt")
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            task_holds[unit] = router._hold(
                "QUOTE_TASK_UNVERIFIED", str(exc),
                "Reconcile the original quote proof or supply an independently located publisher passage",
                unit=unit,
            )
            continue
        reconciled.append({"unit": unit, "fingerprint": fingerprint,
                           "witness_sha256": row["witness_sha256"], "worker_pid": os.getpid()})

    report = router.route_event(state_dir=state, event=event, observe_head=checkout.observe)
    handoff.require(report["consensus_event_verified"] is True and report["cursor"] == cursor,
                    "The original G2 source evidence changed during dispatch")
    new_witnesses = [
        {"unit": row["task"]["unit"], "fingerprint": row["task"]["fingerprint"],
         "witness_sha256": row["witness_sha256"], "worker_pid": os.getpid()}
        for row in report["executed_source_tasks"] if row["status"] == "VERIFIED_SOURCE_ONLY"
    ]
    holds = report["holds"]
    for hold in holds:
        if hold["code"] in {"QUOTE_TASK_UNVERIFIED", "QUOTE_WITNESS_FAILED", "UNCONFIRMED_CLAIM"}:
            task_holds.setdefault(hold["unit"], hold)
    if task_holds:
        handoff.require(lookup_mechanism("yoga6_dev_code_supervisor", QUOTE_TASK_SIGNATURE) == QUOTE_TASK_MECHANISM,
                        "Missing registered V7 original quote task recovery")
    active_hold = {
        "code": "G2_INITIAL_AND_CHALLENGE_REQUIRED",
        "reason": "Original unresolved units require distinct validated source-locked reviews",
    } if unresolved else holds[0]
    stalled = unchanged >= 2
    if stalled:
        active_hold = {
            "code": "G2_SOURCE_AGREEMENT_STALLED",
            "reason": "Two or more distinct verified observations added no original source agreement",
            "accepted_units": cursor["accepted_units"], "required_units": cursor["required_units"],
            "next_allowed_action": "Supply the original saved reviews required by the unresolved units",
            "unresolved": unresolved,
        }
    return {
        "input_sha256": input_sha, "cursor": cursor, "quote_witnesses": [
            *known_witnesses, *new_witnesses, *reconciled,
        ],
        "academic_observation_sha256": academic_observation,
        "unchanged_academic_observations": unchanged, "stall_escalation": stalled,
        "router_checkpoint": str(checkpoint), "router_checkpoint_sha256": offline._sha(checkpoint),
        "hold": active_hold,
        **({"quote_packet_hold": quote_hold} if quote_hold is not None else {}),
        **({"quote_task_hold": {"code": "G2_QUOTE_TASK_HELD", "tasks": list(task_holds.values())}}
           if task_holds else {}),
    }, len(new_witnesses) + len(reconciled), new_units
