"""Exercise partial scheduler receipts through the normal controller."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from selenium_pipeline import development_acceptance_frontier_v1 as frontier
from tests.test_acceptance_completion_scheduler_v1 import (
    code_loop, good_g2, roots, run, scheduler,
)
from tests.test_development_acceptance_frontier_v1 import original_quarantine, write_receipt


@pytest.fixture
def controller(roots, monkeypatch):
    home = roots["report_root"].parent
    roots["report_root"] = home / scheduler.ROOT
    backlog, control, template, cutover = (home / name for name in (
        "backlog", "control", "template", "cutover"))
    for folder in (control / "promotions/worktrees", backlog / "inbox",
                   template, cutover):
        folder.mkdir(parents=True)
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(code_loop, "_owner_repo", lambda: repo)

    def cycle():
        result = code_loop.cycle(
            backlog_root=backlog, control_root=control,
            catalog_path=control / "unused.json", template_root=template,
            cutover_root=cutover,
            source_sync_fn=lambda **kw: {"status": "EXACT_PROTECTED_MAIN_CURRENT"},
            select_fn=lambda **kw: {"status": "SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED"},
        )
        assert result["new_model_sends"] == result["new_paid_gemini_API_calls"] == 0
        assert result["student_publication_authorized"] is False
        return result["academic_frontier"]

    return cycle, (roots["report_root"], backlog, control, repo)


def unreadable_g2(**_):
    raise PermissionError("Cannot read original G2 review evidence")


def newer(path, previous):
    # Avoid timestamp ties on Windows without touching receipt bytes.
    timestamp = previous.stat().st_mtime_ns + 1_000_000_000
    os.utime(path, ns=(timestamp, timestamp))


def test_unreadable_g2_retains_g3_and_high_water_after_interrupted_cursor(
        roots, controller, monkeypatch, record_property):
    cycle, paths = controller
    _, _, control, _ = paths
    cursor = control / "academic_progress_watch_v1.json"
    source_inputs = (roots["g2_source"] / "source.pdf", roots["g3_manifest"],
                     *roots["g2_queue"].rglob("*.json"), *roots["g3_state"].rglob("*.json"))
    initial_hashes = {path: hashlib.sha256(path.read_bytes()).hexdigest()
                      for path in source_inputs}
    full = Path(run(roots)["receipt"])
    first = cycle()
    assert first["academic_metrics"]["g2_two_pass_agreements"] == 29
    prior_cursor = cursor.read_bytes()
    original_state = original_quarantine(paths, job_id="g3_independent_offline_repair")
    work_file = control / "academic_recovery_work_items_v1" / (original_state.name + ".json")
    partial = Path(run(roots, g2_runner=unreadable_g2)["receipt"])
    newer(partial, full)

    real_write = frontier._atomic_json

    def interrupt_cursor(path, value):
        if path == cursor:
            raise OSError("Injected interruption after staging offline work")
        real_write(path, value)

    with monkeypatch.context() as injected:
        injected.setattr(frontier, "_atomic_json", interrupt_cursor)
        assert cycle()["status"] == "ACADEMIC_FRONTIER_EVIDENCE_HELD"
    assert cursor.read_bytes() == prior_cursor
    staged = work_file.read_bytes()

    resumed = cycle()
    metrics = resumed["academic_metrics"]
    assert resumed["status"] == "ACADEMIC_STALL_REPAIRABLE_SOURCE_JOB_IDENTIFIED"
    assert resumed["academic_receipt_sha256"] == hashlib.sha256(partial.read_bytes()).hexdigest()
    assert resumed["academic_fingerprint"] == first["academic_fingerprint"]
    assert resumed["unchanged_cycles"] == 1
    for field in ("g2_two_pass_agreements", "g2_required", "g2_remaining",
                  "independent_academic_gates_accepted"):
        assert metrics[field] is None
    assert resumed["g2_acceptance_high_water"] == {
        "g2_two_pass_agreements": 29, "g2_required": 85,
        "independent_academic_gates_accepted": 0,
    }
    assert metrics["g3_original_sends_reserved"] == metrics["g3_original_send_cap"] == 4
    assert metrics["g3_science_remaining"] == 2
    assert metrics["g3_original_video_pages_technical"] == 32
    assert resumed["source_only_workstreams_completed"] == ["G3_MEDIA", "G3_SCIENCE"]
    assert resumed["independent_workstreams_held"]["G2_SOURCE"]["error_class"] == "PermissionError"
    assert set(resumed["remaining_gates"]) == set(frontier.GATES) - {
        "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL"}
    assert json.loads(staged)["new_model_send_authorized"] is False
    assert json.loads(staged)["academic_acceptance_authorized"] is False
    assert resumed["next_work"]["job_id"] == original_state.name
    assert cycle()["stall_escalation"] is True
    assert work_file.read_bytes() == staged

    # Once readable again, an intact older count is verified against the high-water mark.
    newer(full, partial)
    restored = cycle()
    assert restored["academic_metrics"] == first["academic_metrics"]
    assert restored["unchanged_cycles"] == 3
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == value
               for path, value in initial_hashes.items())
    record_property("full_receipt_sha256", hashlib.sha256(full.read_bytes()).hexdigest())
    record_property("partial_receipt_sha256", resumed["academic_receipt_sha256"])
    record_property("fixture_offline_work_sha256", hashlib.sha256(staged).hexdigest())


def test_first_partial_neither_invents_a_high_water_mark_nor_accepts_g3(roots, controller):
    cycle, _ = controller
    packet = Path(run(roots, g2_runner=unreadable_g2)["receipt"])
    partial = cycle()
    assert partial["academic_metrics"]["g2_two_pass_agreements"] is None
    assert partial["academic_metrics"]["independent_academic_gates_accepted"] is None
    assert set(partial["g2_acceptance_high_water"].values()) == {None}
    assert partial["status"] == "ACADEMIC_STALL_EXTERNAL_EVIDENCE_REQUIRED"
    assert partial["next_work"]["gate_id"] == "G2_INDEPENDENT_SOURCE_AI"
    cycle()
    assert cycle()["stall_escalation"] is True
    newer(Path(run(roots)["receipt"]), packet)
    restored = cycle()
    assert restored["academic_metrics"]["g2_two_pass_agreements"] == 29
    assert restored["unchanged_cycles"] == 0


def test_legacy_completed_g2_high_water_survives_partial_and_blocks_regression(roots, controller):
    cycle, (_, _, control, _) = controller
    full = Path(run(roots, g2_runner=lambda **kw: {
        **good_g2(**kw), "total_two_pass_AI_agreements": 85, "pending_or_disputed": 0,
    })["receipt"])
    legacy = cycle()
    legacy.pop("original_campaign_identity")
    legacy.pop("g2_acceptance_high_water")
    cursor = control / "academic_progress_watch_v1.json"
    cursor.write_text(json.dumps(legacy), encoding="utf8")
    partial = Path(run(roots, g2_runner=unreadable_g2)["receipt"])
    newer(partial, full)
    observed = cycle()
    assert observed["academic_metrics"]["independent_academic_gates_accepted"] is None
    assert observed["g2_acceptance_high_water"]["independent_academic_gates_accepted"] == 1
    assert observed["g2_acceptance_high_water"]["g2_two_pass_agreements"] == 85
    cursor_before = cursor.read_bytes()
    newer(Path(run(roots)["receipt"]), partial)
    assert cycle()["status"] == "ACADEMIC_FRONTIER_EVIDENCE_HELD"
    assert cursor.read_bytes() == cursor_before


def test_partial_recovery_is_selected_from_registry(roots, controller, monkeypatch):
    cycle, (_, _, control, _) = controller
    run(roots, g2_runner=unreadable_g2)
    lookup = frontier.lookup_mechanism
    assert lookup(frontier.KIND, frontier.G2_READ_HOLD) == frontier.G2_READ_RECOVERY
    monkeypatch.setattr(frontier, "lookup_mechanism",
                        lambda kind, sig: None if sig == frontier.G2_READ_HOLD else lookup(kind, sig))
    assert cycle()["status"] == "ACADEMIC_FRONTIER_EVIDENCE_HELD"
    assert not (control / "academic_progress_watch_v1.json").exists()


def test_partial_media_hold_leaves_media_open_while_offline_work_is_staged(roots, controller):
    def unreadable_media(**_):
        raise PermissionError("Cannot read G3 encoded media witness")

    cycle, paths = controller
    original_quarantine(paths)
    run(roots, g2_runner=unreadable_g2, g3_media_runner=unreadable_media)
    observed = cycle()
    assert observed["next_work"]["job_id"]
    assert observed["source_only_workstreams_completed"] == ["G3_SCIENCE"]
    assert set(observed["independent_workstreams_held"]) == {"G2_SOURCE", "G3_MEDIA"}
    assert observed["academic_metrics"]["g3_original_video_pages_technical"] is None
    assert set(observed["remaining_gates"]) == set(frontier.GATES)


@pytest.mark.parametrize("fault", ["changed_bytes", "zero_count", "g3_science",
                                  "g3_acoustic", "g3_highlight", "second_subsection",
                                  "missing_hold", "false_media", "paid_api", "source", "cap",
                                  "reserved"])
def test_tampered_partial_holds_prior_cursor_and_does_not_stage_work(roots, controller, fault):
    cycle, paths = controller
    ac, _, control, _ = paths
    full = Path(run(roots)["receipt"])
    cycle()
    cursor = control / "academic_progress_watch_v1.json"
    before = cursor.read_bytes()
    original_quarantine(paths)
    partial = Path(run(roots, g2_runner=unreadable_g2)["receipt"])
    newer(partial, full)
    row = json.loads(partial.read_bytes())
    scope = row.pop("scope_sha256")
    if fault in ("g3_science", "g3_acoustic", "g3_highlight", "second_subsection"):
        index = {"g3_science": 2, "g3_acoustic": 3, "g3_highlight": 5,
                 "second_subsection": 6}[fault]
        row["acceptance_gates"][index]["accepted"] = True
        row["academically_accepted_gates"] = 1
    elif fault == "missing_hold":
        row["independent_workstreams_held"].pop("G2_SOURCE")
    elif fault == "false_media":
        row["actions"].pop("G3_MEDIA")
    elif fault == "paid_api":
        row["actions"]["G3_MEDIA"]["new_paid_gemini_API_calls"] = 1
    elif fault == "source":
        row["original_G2_source_pdf_sha256"] = "c" * 64
    elif fault == "cap":
        row["actions"]["G3_SCIENCE"]["original_immutable_campaign_send_cap"] = 5
        row["acceptance_gates"][2]["status"] = "PENDING_G3_INDEPENDENT_MODEL_SCIENCE"
    elif fault == "reserved":
        row["actions"]["G3_SCIENCE"]["original_possible_model_sends_reserved"] = 3
        row["acceptance_gates"][2]["status"] = "PENDING_G3_INDEPENDENT_MODEL_SCIENCE"
    elif fault == "zero_count":
        row["acceptance_gates"][0]["accepted_units"] = 0
    else:
        row["next_eligible_development_priority"] = "Changed outside the producer"

    if fault == "changed_bytes":
        partial.write_bytes(scheduler._canonical({"scope_sha256": scope, **row}))
        damaged = partial
    else:
        damaged = write_receipt(ac, row)
    newer(damaged, partial)
    assert cycle()["status"] == "ACADEMIC_FRONTIER_EVIDENCE_HELD"
    assert cursor.read_bytes() == before
    assert not (control / "academic_recovery_work_items_v1").exists()
