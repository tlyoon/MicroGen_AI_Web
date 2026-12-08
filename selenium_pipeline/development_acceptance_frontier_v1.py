"""Evidence-driven G2/G3 development stall recovery, never academic acceptance.

Observe genuine immutable completion receipts and original Selenium source
quarantines. Classify loss of progress and stage one SHA-pinned *engineering*
repair assignment. No model Send, paid API, evidence manufacture or release.

A healthy watchdog and an unchanged acceptance ledger are NOT progress.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from .acceptance_completion_scheduler_v1 import (
    CAMPAIGN_NAME, _gate_matrix, verify_receipt_identity,
)
from .recovery_registry import lookup_mechanism

KIND = "academic_evidence_frontier_recovery"
SIGNATURE = "G2G3_TECHNICAL_QUEUE_EXHAUSTED_WITH_OPEN_INDEPENDENT_ACCEPTANCE_GATES"
MECHANISM = "TRACK_VERIFIED_ACCEPTANCE_DELTA_AND_STAGE_ONE_SHA_PINNED_RECOVERY"
G2_READ_HOLD = "G2_SOURCE_EVIDENCE_HELD_WITH_INDEPENDENT_G3_RESULTS"
G2_READ_RECOVERY = "PRESERVE_G2_HIGH_WATER_AND_CONTINUE_VERIFIED_ZERO_SEND_WORK"
PROGRESS_KEYS = ("g2_two_pass_agreements", "independent_academic_gates_accepted")
G2_HIGH_WATER_KEYS = (*PROGRESS_KEYS, "g2_required")
GATES = (
    "G2_INDEPENDENT_SOURCE_AI",
    "G2_INDEPENDENT_ACOUSTIC_QA",
    "G3_INDEPENDENT_SCIENCE",
    "G3_INDEPENDENT_ACOUSTIC_QA",
    "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL",
    "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA",
    "G3_SECOND_SUBSECTION_ACCEPTANCE",
    "END_TO_END_PRODUCTION_RELEASE",
)
QUARANTINED = (
    "g3_caption_integrity_v1",
    "g3_narration_page_index_v1",
    "g3_png_asset_coverage_v1",
)
HEX = re.compile(r"[a-f0-9]{64}\Z")

# The immutable 25 Nov original owner receipt predates three source-only,
# zero-valued G3 highlight-worklist counters. This is NOT scientific approval.
HISTORICAL_RECEIPT_20261125_SHA256 = "7c5c24c17be014505b58f88fcc31b716b84e7edf9b41e3b3107a44664b8932e2"
SCHEMA_DRIFT_SIGNATURE = "PINNED_ORIGINAL_G2G3_RECEIPT_ZERO_COUNTER_SCHEMA_DRIFT"
SCHEMA_DRIFT_MECHANISM = "SOURCE_HASH_BOUND_G3_NONACADEMIC_ZERO_COUNTER_ADAPTER"
HISTORICAL_G3_ZERO_COUNTERS = (
    "new_publisher_quote_mapping_tasks",
    "source_only_element_review_worklists",
    "source_pinned_rebuild_worklists",
)


def _pinned_original_gate_matrix_matches(receipt_sha256: str, recorded: list, current: list) -> bool:
    # Exact pinned source identity, only three absent zero-valued fields.
    if recorded == current:
        return True
    if (receipt_sha256 != HISTORICAL_RECEIPT_20261125_SHA256
            or type(recorded) is not list or type(current) is not list
            or len(recorded) != len(current)):
        return False
    if lookup_mechanism(KIND, SCHEMA_DRIFT_SIGNATURE) != SCHEMA_DRIFT_MECHANISM:
        return False
    aligned = []
    for original, expected in zip(recorded, current):
        if type(original) is not dict or type(expected) is not dict:
            return False
        if expected.get("gate_id") == "G3_WITHIN_SLIDE_VISUAL_HIGHLIGHT_QA":
            if (any(key in original for key in HISTORICAL_G3_ZERO_COUNTERS)
                    or any(type(expected.get(key)) is not int or expected[key] != 0
                           for key in HISTORICAL_G3_ZERO_COUNTERS)):
                return False
            aligned.append({key: value for key, value in expected.items()
                            if key not in HISTORICAL_G3_ZERO_COUNTERS})
        else:
            aligned.append(expected)
    return recorded == aligned



def require(value, reason):
    if not value:
        raise ValueError(reason)


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def read_json(path: Path, limit: int = 240_000) -> tuple[dict, str]:
    require(path.is_file() and not path.is_symlink()
            and 0 < path.stat().st_size <= limit,
            "Missing, linked or oversized real academic evidence")
    body = path.read_bytes()
    value = json.loads(body.decode("utf8"))
    require(type(value) is dict, "Academic evidence must be JSON object")
    return value, digest(body)


def _atomic_json(path: Path, body: dict):
    require(not path.is_symlink(), "Recovery checkpoint redirected")
    text = (json.dumps(body, sort_keys=True, indent=2) + "\n").encode("utf8")
    tmp = path.with_name(path.name + ".tmp." + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _validate_partial_receipt(receipt: dict, actions: dict, gates: list) -> None:
    require(lookup_mechanism(KIND, G2_READ_HOLD) == G2_READ_RECOVERY,
            "Partial G2 evidence recovery not in executable registry")
    held = receipt.get("independent_workstreams_held")
    require(type(held) is dict and "G2_SOURCE" in held
            and set(actions).isdisjoint(held)
            and set(actions) | set(held) == {"G2_SOURCE", "G3_SCIENCE", "G3_MEDIA"}
            and receipt.get("source_only_workstreams_completed") == sorted(actions)
            and all(type(row) is dict
                    and set(row) == {"status", "error_class", "error_message"}
                    and row["status"] == "BLOCKED_SPECIFIC_WORKSTREAM"
                    and type(row["error_class"]) is str and 0 < len(row["error_class"]) <= 200
                    and type(row["error_message"]) is str and len(row["error_message"]) <= 200
                    for row in held.values()),
            "G2 count may be unknown only for an explicit, isolated workstream hold")
    require(all(type(row) is dict
                and type(row.get("new_browser_sends")) is int
                and row["new_browser_sends"] == 0
                and type(row.get("new_paid_gemini_API_calls")) is int
                and row["new_paid_gemini_API_calls"] == 0
                and row.get("student_publication_authorized") is False
                and row.get("independent_academic_QA_complete", False) is False
                and row.get("independent_scientific_QA_complete") is False
                and row.get("independent_acoustic_QA_complete", False) is False
                for row in actions.values()),
            "Partial receipt has unverified workstream side effects or acceptance")
    media = actions.get("G3_MEDIA")
    require(media is None or (
                media.get("status") == "G3_SOURCE_PINNED_TECHNICAL_MEDIA_REVERIFIED_NO_RELEASE"
                and media.get("independent_video_highlight_QA_complete") is False
                and type(media.get("source_video_pages_pixel_witnessed")) is int
                and media["source_video_pages_pixel_witnessed"] > 0),
            "Unverified G3 technical page evidence")
    require(gates == _gate_matrix(actions),
            "Partial receipt gates disagree with zero-Send workstream outcomes")


def _acceptance(receipt: dict) -> tuple[dict, list]:
    require(receipt.get("schema_version") == 1
            and receipt.get("student_publication_authorized") is False
            and receipt.get("original_historical_requests_replayed") is False
            and type(receipt.get("new_browser_sends")) is int
            and receipt["new_browser_sends"] == 0
            and type(receipt.get("paid_gemini_API_calls")) is int
            and receipt["paid_gemini_API_calls"] == 0
            and type(receipt.get("academically_accepted_gates")) is int
            and type(receipt.get("all_G2_G3_requirements_accepted")) is bool,
            "Receipt has unverified historical or provider side effects")
    gates = receipt.get("acceptance_gates")
    require(type(gates) is list and len(gates) == len(GATES)
            and tuple(row.get("gate_id") for row in gates
                      if type(row) is dict) == GATES,
            "Academic gate order or identity not independently attested")
    for row in gates:
        require(type(row.get("accepted")) is bool
                and type(row.get("status")) is str
                and type(row.get("next_action")) is str
                and len(row["next_action"]) >= 20,
                "Invalid reviewed academic requirement")
    academic_count = sum(row["accepted"] for row in gates
                         if row["gate_id"] != "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL")
    require(receipt["academically_accepted_gates"] == academic_count
            and receipt["all_G2_G3_requirements_accepted"] ==
                (academic_count == len(GATES) - 1),
            "Technical-only pass or missing reviewer proof cannot count as academic acceptance")
    actions = receipt.get("actions")
    require(type(actions) is dict, "Invalid completion workstream outcomes")
    g2 = actions.get("G2_SOURCE")
    g3 = actions.get("G3_SCIENCE")
    g2_held = "G2_SOURCE" not in actions
    require((g2_held or type(g2) is dict) and type(g3) is dict,
            "Unattributed G2 count or G3 immutable request budget")
    spent, cap = (g3.get("original_possible_model_sends_reserved"),
                  g3.get("original_immutable_campaign_send_cap"))
    science_remaining = g3.get("remaining_source_science_tasks")
    require(type(spent) is int and type(cap) is int
            and 0 <= spent <= cap <= 10000
            and (science_remaining is None
                 or (type(science_remaining) is int and science_remaining >= 0)),
            "Unattributed G2 count or G3 immutable request budget")
    g2_gate = gates[0]
    page_gate = next(row for row in gates
                     if row["gate_id"] == "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL")
    if g2_held:
        _validate_partial_receipt(receipt, actions, gates)
        accepted = total = remaining = None
    else:
        accepted = g2.get("total_two_pass_AI_agreements")
        total = g2.get("original_total")
        require(type(accepted) is int and type(total) is int
                and 0 < total <= 10000 and 0 <= accepted <= total
                and type(g2_gate.get("accepted_units")) is int
                and g2_gate["accepted_units"] == accepted
                and type(g2_gate.get("required_units")) is int
                and g2_gate["required_units"] == total
                and g2_gate["accepted"] is (accepted == total),
                "Completion receipt asserts unsupported academic or technical gate evidence")
        remaining = total - accepted
    require(academic_count == int(g2_gate["accepted"])
            and type(receipt.get("technical_only_gates_passed")) is int
            and receipt["technical_only_gates_passed"] == int(page_gate["accepted"]),
            "Completion receipt asserts unsupported academic or technical gate evidence")
    page_count = page_gate.get("source_video_pages_pixel_witnessed")
    require(page_count is None or (type(page_count) is int and page_count >= 0),
            "Invalid G3 technical page count")
    metrics = {
        "g2_two_pass_agreements": accepted,
        "g2_required": total,
        "g2_remaining": remaining,
        "g3_original_send_cap": cap,
        "g3_original_sends_reserved": spent,
        "g3_science_remaining": science_remaining,
        "g3_original_video_pages_technical": page_count,
        "independent_academic_gates_accepted": None if g2_held else academic_count,
        "technical_only_gates_passed":
            receipt.get("technical_only_gates_passed"),
    }
    return metrics, gates


def _original_campaign_identity(receipt: dict) -> str:
    identifiers = receipt["source_identifiers_sha256"]
    names = (receipt["G2_original_campaign_id"], receipt["G3_original_campaign_id"])
    anchors = (
        receipt["original_G2_source_pdf_sha256"],
        identifiers["G2_original_queue_sha256"],
        identifiers["G2_original_campaign_journal"]["campaign.json"],
        identifiers["G3_original_manifest_sha256"],
        identifiers["G3_original_campaign_journal"]["campaign.json"],
    )
    require(all(type(name) is str and CAMPAIGN_NAME.fullmatch(name) for name in names)
            and all(type(anchor) is str and HEX.fullmatch(anchor) for anchor in anchors),
            "Original G2/G3 campaign identity unavailable")
    return digest(json.dumps(names + anchors).encode("ascii"))


def _previous_g2_high_water(previous: dict, prior_metrics: dict) -> dict:
    observed = {key: prior_metrics[key] for key in G2_HIGH_WATER_KEYS}
    if observed["g2_required"] is None:
        require(all(value is None for value in observed.values()),
                "Invalid partial G2 observation in previous cursor")
        high_water = previous["g2_acceptance_high_water"]
    else:
        high_water = previous.get("g2_acceptance_high_water", observed)
        require(high_water == observed, "G2 high-water conflicts with its verified observation")
    require(type(high_water) is dict and high_water.keys() == observed.keys(),
            "Invalid G2 high-water record")
    accepted, gates, total = (high_water[key] for key in G2_HIGH_WATER_KEYS)
    require((accepted is None and gates is None and total is None)
            or (type(accepted) is int and type(gates) is int and type(total) is int
                and 0 < total <= 10000 and 0 <= accepted <= total
                and gates == int(accepted == total)),
            "Invalid G2 high-water count")
    return high_water


def _quarantines(backlog_root: Path, current_repo: Path) -> list:
    """Only original, SHA-witnessed, nonreplayable coding artifacts qualify."""
    result = []
    state_root = backlog_root / "state"
    if not state_root.exists():
        return result
    require(state_root.is_dir() and not state_root.is_symlink(),
            "Original source-code recovery state redirected")
    candidates = sorted(state_root.glob("*/coding_state.json"))
    require(len(candidates) <= 64, "Unbounded original coding state scan")
    for checkpoint in candidates:
        job_id = checkpoint.parent.name
        require(re.fullmatch(r"[a-z][a-z0-9_]{6,75}", job_id)
                and checkpoint.is_file() and not checkpoint.is_symlink()
                and not checkpoint.parent.is_symlink(),
                "Invalid or linked original coding checkpoint")
        state, _ = read_json(checkpoint)
        if state.get("status") != "UNSAFE_MODEL_REPLY_QUARANTINED":
            continue
        inbox = backlog_root / "inbox" / (job_id + ".json")
        reply = checkpoint.parent / "original_model_reply.txt"
        require(all(p.is_file() and not p.is_symlink()
                    for p in (inbox, reply)),
                "Quarantined one-Send source evidence missing")
        job, job_sha = read_json(inbox)
        require(type(job.get("target")) is str
                and re.fullmatch(r"selenium_pipeline/[a-z][a-z0-9_]*[.]py",
                                 job["target"])
                and type(job.get("test")) is str
                and re.fullmatch(r"tests/test_[a-z0-9_]+[.]py",
                                 job["test"]),
                "Unreviewed original code/test path cannot be recovered")
        require(job.get("job_id") == job_id
                and state.get("job_id") == job_id
                and state.get("job_sha256") == job_sha
                and type(state.get("model_claims")) is int
                and state.get("model_claims") == 1
                and type(state.get("model_sends")) is int
                and state.get("model_sends") == 1
                and type(state.get("paid_api_requests")) is int
                and state.get("paid_api_requests") == 0
                and state.get("student_publication_authorized") is False
                and type(state.get("model_reply_sha256")) is str
                and HEX.fullmatch(state["model_reply_sha256"])
                and digest(reply.read_bytes()) ==
                    state["model_reply_sha256"],
                "Original quarantined one-Send identity changed: no replay")
        # Recovering a quarantined reply is a NEW source-only engineering
        # implementation from the original independent test, NOT parser bypass.
        target = current_repo / job["target"]
        main_test = current_repo / job["test"]
        # A source file appearing in Git is not itself a certified repair:
        # require the SAME original SHA-pinned independent test in reviewed
        # protected main, otherwise the quarantine remains unresolved.
        if (target.is_file() and not target.is_symlink()
                and main_test.is_file() and not main_test.is_symlink()
                and digest(main_test.read_bytes()) ==
                    job.get("test_sha256")):
            continue
        source = Path(job["repo"])
        independent = source / job["test"]
        if not (source.is_dir() and not source.is_symlink()
                and independent.is_file() and not independent.is_symlink()
                and digest(independent.read_bytes()) ==
                    job.get("test_sha256")
                and job.get("paid_api") is False
                and job.get("student_publication") is False):
            continue
        result.append({
            "job_id": job_id,
            "classification": "PINNED_UNSAFE_REPLY_NEEDS_NEW_TESTED_CODE",
            "original_reply_sha256": state["model_reply_sha256"],
            "independent_test_sha256": job["test_sha256"],
            "independent_test": str(independent),
            "target": job["target"],
            "source_job_manifest_sha256": job_sha,
            "new_model_send_authorized": False,
            "academic_acceptance_authorized": False,
        })
    return result


def assess(*, acceptance_root: Path, backlog_root: Path | None,
           control_root: Path, repo_root: Path, current_main_sha: str,
           receipt_pin: tuple[str, str] | None = None, count_unchanged: bool = True) -> dict:
    """Observe once per development cycle; stage ONLY genuine owned work."""
    require(lookup_mechanism(KIND, SIGNATURE) == MECHANISM,
            "Acceptance-driven recovery not in executable registry")
    acceptance_root, control_root, repo_root = (
        Path(p).absolute() for p in
        (acceptance_root, control_root, repo_root))
    roots = (acceptance_root, control_root, repo_root)
    if backlog_root is not None:
        backlog_root = Path(backlog_root).absolute()
        roots += (backlog_root,)
    else:
        require(receipt_pin is not None, "Owner-attested academic receipt pin required")
    require(all(p.is_dir() and not p.is_symlink()
                for p in roots) and len(set(roots)) == len(roots),
            "Acceptance recovery must use separate owned source and state")
    require(re.fullmatch(r"[a-f0-9]{40}", current_main_sha)
            and not (repo_root / ".git").is_symlink(),
            "No certified clean main identity for recovery")
    if receipt_pin is None:
        candidates = sorted(
            (p for p in acceptance_root.glob("*.json")
             if p.is_file() and not p.is_symlink()),
            key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
        require(candidates, "No genuine independent academic acceptance receipt")
        receipt_path = candidates[0]
    else:
        filename, expected_sha = receipt_pin
        require(re.fullmatch(r"[a-f0-9]{64}\.json", filename) and HEX.fullmatch(expected_sha),
                "Invalid owner-attested completion scheduler receipt pin")
        receipt_path = acceptance_root / filename
    receipt, receipt_sha = read_json(receipt_path, 2_000_000)
    verify_receipt_identity(receipt, filename=receipt_path.name, file_sha256=receipt_sha)
    metrics, gates = _acceptance(receipt)
    if receipt_pin is not None:
        require(receipt_sha == expected_sha and _pinned_original_gate_matrix_matches(
                    receipt_sha, gates, _gate_matrix(receipt["actions"])),
                "Owner-attested receipt pin or original scheduler gate evidence differs")
    campaign_identity = _original_campaign_identity(receipt)
    g2_held = metrics["g2_required"] is None
    high_water = {key: metrics[key] for key in G2_HIGH_WATER_KEYS}
    state_file = control_root / "academic_progress_watch_v1.json"
    if state_file.exists() or state_file.is_symlink():
        previous, _ = read_json(state_file)
        require(previous.get("schema_version") == 1
                and previous.get("student_publication_authorized") is False,
                "Invalid previous academic progress cursor")
        prior_cycles = previous.get("unchanged_cycles")
        require(type(prior_cycles) is int and 0 <= prior_cycles <= 1_000_000,
                "Academic progress cursor corrupt")
        prior_metrics = previous.get("academic_metrics")
        require(type(prior_metrics) is dict, "Invalid previous academic metrics")
        prior_high_water = _previous_g2_high_water(previous, prior_metrics)
        prior_campaign = previous.get("original_campaign_identity")
        if g2_held and prior_campaign is None:
            # A partial receipt cannot bind legacy counts to a source on its own.
            prior_path = acceptance_root / Path(previous["academic_receipt"]).name
            prior_receipt, prior_sha = read_json(prior_path, 2_000_000)
            verify_receipt_identity(prior_receipt, filename=prior_path.name,
                                    file_sha256=prior_sha)
            prior_observation, _ = _acceptance(prior_receipt)
            require(prior_sha == previous["academic_receipt_sha256"]
                    and all(prior_observation[key] == prior_high_water[key]
                            for key in G2_HIGH_WATER_KEYS),
                    "Legacy G2 high-water receipt changed")
            prior_campaign = _original_campaign_identity(prior_receipt)
        require(prior_campaign in (None, campaign_identity)
                and metrics["g3_original_send_cap"] == prior_metrics.get("g3_original_send_cap")
                and type(prior_metrics.get("g3_original_sends_reserved")) is int
                and 0 <= prior_metrics["g3_original_sends_reserved"]
                         <= metrics["g3_original_sends_reserved"],
                "Original source or immutable G3 campaign budget changed: audit required")
        unchanged = min(prior_cycles + int(count_unchanged), 1_000_000)
        if g2_held:
            high_water = prior_high_water
        elif prior_high_water["g2_required"] is None:
            # First readable G2 observation establishes the baseline.
            unchanged = 0
        else:
            require(metrics["g2_required"] == prior_high_water["g2_required"]
                    and all(prior_high_water[key] <= metrics[key] for key in PROGRESS_KEYS),
                    "Previously accepted academic evidence regressed or G2 total changed: audit required")
            if any(metrics[key] > prior_high_water[key] for key in PROGRESS_KEYS):
                unchanged = 0
    else:
        unchanged = 0
    fingerprint = digest(json.dumps({
        "original_campaign_identity": campaign_identity,
        "accepted_counts": {key: high_water[key] for key in PROGRESS_KEYS},
    }, sort_keys=True).encode("utf8"))
    rejected = _quarantines(backlog_root, repo_root) if backlog_root is not None else []
    unfinished = [row for row in gates if not row["accepted"]]
    # A technical code repair can be done without replaying original model
    # Sends. A scientific/acoustic/video gate requires fresh actual evidence.
    if rejected:
        next_job = rejected[0]
        work = {
            "schema_version": 1,
            "classification": "SOURCE_TEST_REPAIR_REQUIRED_NO_MODEL_REPLAY",
            "academic_receipt_sha256": receipt_sha,
            "protected_main_sha": current_main_sha,
            **next_job,
            "provider_sends": 0,
            "paid_api_requests": 0,
            "student_publication_authorized": False,
        }
        work_root = control_root / "academic_recovery_work_items_v1"
        work_root.mkdir(exist_ok=True)
        require(not work_root.is_symlink(),
                "Academic recovery work items redirected")
        work_file = work_root / (next_job["job_id"] + ".json")
        if work_file.exists() or work_file.is_symlink():
            prior, _ = read_json(work_file)
            # Original reply and independent test are immutable; new GitHub
            # main and newer academic receipts may legitimately change.
            require(prior["original_reply_sha256"] ==
                    work["original_reply_sha256"]
                    and prior["independent_test_sha256"] ==
                    work["independent_test_sha256"],
                    "Historical quarantined reply or test changed")
        else:
            _atomic_json(work_file, work)
        action = "REPAIR_ORIGINAL_SHA_PINNED_SOURCE_WITH_INDEPENDENT_TEST"
        status = "ACADEMIC_STALL_REPAIRABLE_SOURCE_JOB_IDENTIFIED"
    elif unfinished:
        next_job = {
            "gate_id": unfinished[0]["gate_id"],
            "academic_gate_status": unfinished[0]["status"],
            "required_evidence": unfinished[0]["next_action"],
        }
        action = "REQUIRE_GENUINE_INDEPENDENT_ACADEMIC_EVIDENCE"
        status = "ACADEMIC_STALL_EXTERNAL_EVIDENCE_REQUIRED"
    else:
        next_job = {}
        action = "VERIFY_INDEPENDENT_ACADEMIC_ACCEPTANCE"
        status = "ACADEMIC_ACCEPTANCE_RECONCILIATION_REQUIRED"
    cursor = {
        "schema_version": 1,
        "status": status,
        "academic_fingerprint": fingerprint,
        "original_campaign_identity": campaign_identity,
        "academic_receipt": str(receipt_path),
        "academic_receipt_sha256": receipt_sha,
        "observed_at_epoch": int(time.time()),
        "protected_main_sha": current_main_sha,
        "unchanged_cycles": unchanged,
        "stall_escalation": count_unchanged and unchanged >= 2,
        "academic_metrics": metrics,
        "g2_acceptance_high_water": high_water,
        "remaining_gates": [r["gate_id"] for r in unfinished],
        "remaining_gate_evidence": unfinished,
        "next_action": action,
        "next_work": next_job,
        "unresolved_quarantined_source_jobs": len(rejected),
        "provider_sends": 0,
        "paid_api_requests": 0,
        "student_publication_authorized": False,
    }
    if g2_held:
        cursor["source_only_workstreams_completed"] = receipt["source_only_workstreams_completed"]
        cursor["independent_workstreams_held"] = receipt["independent_workstreams_held"]
    _atomic_json(state_file, cursor)
    return cursor
