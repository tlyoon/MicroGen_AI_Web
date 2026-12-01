"""Run the signed-manifest source lane through the V7 Windows entry point."""

from dataclasses import replace
import json
from pathlib import Path

import pytest

from selenium_pipeline.ai_academic_review_consensus import reconcile_actual_review_queue

from test_development_outcome_router_v5 import (
    FIRST, PASSAGES, SECOND, _consensus_envelope, _quote_packet, _save_review_pair, _write, source,
)
from test_development_yoga6_longhorizon_v7 import checkout, launch, scope, state_of


def source_approval(event):
    root = event.original_folder.parent

    def pinned(pin):
        return {"path": str(pin.path.relative_to(root)), "sha256": pin.sha256}

    return {
        "root": str(root), "original": event.original_folder.name,
        "queue": pinned(event.queue), "consensus": pinned(event.independent_consensus),
        "quotes": None if event.quote_candidates is None else pinned(event.quote_candidates),
    }


@pytest.mark.parametrize("interrupt", [False, True])
def test_source_quote_dispatches_and_independent_workers_follow_in_same_invocation(scope, source, interrupt):
    event, _, snapshots = source
    event = replace(event, quote_candidates=_quote_packet(event, snapshots / "quotes.json",
                                                         {FIRST: PASSAGES[FIRST]}))
    scope[2]["source_event"] = source_approval(event)
    if interrupt:
        _, code, report = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_SOURCE_WITNESS", "1"))
        assert code == 92, report
        assert "g2_source" not in state_of(scope) and not state_of(scope)["claims"]
    _, code, report = launch(scope)
    assert code == 0, report
    assert report["new_verified_engineering_repairs"] == 2
    assert report["new_verified_source_qa"] == 1
    assert report["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}
    result = report["g2_source"]
    assert result["cursor"]["accepted_units"] == 0 and result["cursor"]["required_units"] == 2
    [proof] = result["quote_witnesses"]
    assert proof["unit"] == FIRST and proof["worker_pid"] == report["controller_pid"]
    original = Path(result["router_checkpoint"]).read_bytes()
    assert json.loads(original)["work"][proof["fingerprint"]]["witness_sha256"] == proof["witness_sha256"]
    checkpoint = state_of(scope)
    assert checkpoint["g2_source"] == result
    assert len(checkpoint["claims"]) == 2
    assert all(record["receipts"][0]["pid"] != proof["worker_pid"]
               for record in checkpoint["records"].values())

    _, code, restarted = launch(scope)
    assert code == 3 and restarted["new_verified_source_qa"] == 0
    assert restarted["g2_source"] == result
    assert state_of(scope) == checkpoint
    assert Path(result["router_checkpoint"]).read_bytes() == original


def test_changed_source_event_is_held_while_independent_workers_run(scope, source):
    event, _, snapshots = source
    event = replace(event, quote_candidates=_quote_packet(event, snapshots / "quotes.json",
                                                         {FIRST: PASSAGES[FIRST]}))
    envelope = json.loads(event.independent_consensus.path.read_bytes())
    envelope["result"]["agreed_source_witnessed_segments"] = 1
    event = replace(event, independent_consensus=_write(snapshots / "forged.json", envelope))
    scope[2]["source_event"] = source_approval(event)
    _, code, report = launch(scope)
    assert code == 0, report
    assert report["blocked"]["g2_source"]["code"] == "G2_ORIGINAL_SOURCE_EVENT_UNVERIFIED"
    assert "owning saved-review validator" in report["blocked"]["g2_source"]["reason"]
    assert report["new_verified_source_qa"] == 0
    assert report["new_verified_engineering_repairs"] == 2
    assert report["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}


def test_late_saved_review_pair_advances_cursor_and_dispatches_or_holds(scope, source):
    event, _, snapshots = source
    scope[2]["source_event"] = source_approval(event)
    _, code, baseline = launch(scope)
    assert code == 0 and baseline["new_verified_engineering_repairs"] == 2, baseline
    assert baseline["g2_source"]["cursor"]["accepted_units"] == 0

    for unit, total in ((FIRST, 1), (SECOND, 2)):
        _save_review_pair(event, unit)
        consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                                  folder=event.original_folder)
        pin = _write(snapshots / f"review-{total}.json", _consensus_envelope(event.queue, consensus))
        quotes = (_quote_packet(event, snapshots / "quotes.json", {SECOND: PASSAGES[SECOND]})
                  if total == 1 else None)
        scope[2]["source_event"] = source_approval(replace(event, independent_consensus=pin,
                                                           quote_candidates=quotes))
        if total == 2:
            _, code, output = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_SOURCE_WITNESS", "1"))
            assert code == 92, output
            assert state_of(scope)["g2_source"]["cursor"]["accepted_units"] == 1

        _, code, report = launch(scope)
        assert code == 0 and report["new_g2_source_agreement_units"] == [unit], report
        assert report["new_verified_engineering_repairs"] == 0
        assert report["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}
        assert report["g2_source"]["cursor"]["accepted_units"] == total
        if total == 1:
            assert report["new_verified_source_qa"] == 1
            assert report["g2_source"]["quote_witnesses"][0]["unit"] == SECOND
        else:
            assert report["new_verified_source_qa"] == 0
            assert report["blocked"]["g2_source"]["code"] == "ACOUSTIC_WITNESS_REQUIRED"

    _, code, idle = launch(scope)
    assert code == 3 and idle["new_g2_source_agreement_units"] == []
    assert idle["claims"] == baseline["claims"]


def test_first_saved_review_pair_establishes_baseline_without_progress_credit(scope, source):
    event, _, snapshots = source
    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    pin = _write(snapshots / "baseline-reviewed.json", _consensus_envelope(event.queue, consensus))
    scope[2].update(offline_quota=0, source_event=source_approval(replace(event, independent_consensus=pin)))
    _, code, report = launch(scope)
    assert code == 3, report
    assert report["g2_source"]["cursor"]["accepted_units"] == 1
    assert report["new_g2_source_agreement_units"] == [] and not report["claims"]


def test_unverified_optional_quote_does_not_block_saved_reviews_and_can_resume(scope, source):
    event, _, snapshots = source
    scope[2].update(offline_quota=0, source_event=source_approval(event))
    _, code, baseline = launch(scope)
    assert code == 3 and baseline["g2_source"]["cursor"]["accepted_units"] == 0, baseline

    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    pin = _write(snapshots / "review-1.json", _consensus_envelope(event.queue, consensus))
    invalid_quote = _write(snapshots / "invalid-quotes.json", {"status": "WRONG_QUOTE_PACKET"})
    event = replace(event, independent_consensus=pin)
    scope[2]["source_event"] = source_approval(replace(event, quote_candidates=invalid_quote))
    _, code, partial = launch(scope)
    assert code == 0 and partial["new_g2_source_agreement_units"] == [FIRST], partial
    assert partial["blocked"]["g2_quote"]["code"] == "QUOTE_PACKET_UNVERIFIED"
    assert partial["new_verified_source_qa"] == 0

    quote = _quote_packet(event, snapshots / "quotes.json", {SECOND: PASSAGES[SECOND]})
    scope[2]["source_event"] = source_approval(replace(event, quote_candidates=quote))
    _, code, resumed = launch(scope)
    assert code == 0 and resumed["new_verified_source_qa"] == 1, resumed
    assert resumed["new_g2_source_agreement_units"] == []
    assert "g2_quote" not in resumed["blocked"] and not resumed["claims"]
    assert resumed["g2_source"]["quote_witnesses"][0]["unit"] == SECOND
    assert resumed["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}


@pytest.mark.parametrize("fault", ["malformed_citation", "quote_absent_from_publisher"])
def test_quote_task_hold_preserves_saved_review_and_allows_corrected_witness(scope, source, fault):
    event, _, snapshots = source
    scope[2].update(offline_quota=0, source_event=source_approval(event))
    assert launch(scope)[1] == 3

    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    pin = _write(snapshots / "review-1.json", _consensus_envelope(event.queue, consensus))
    event = replace(event, independent_consensus=pin)
    wrong = _quote_packet(event, snapshots / "wrong-quote.json", {SECOND: "This quote is absent from the PDF."})
    expected_hold = "QUOTE_WITNESS_FAILED"
    if fault == "malformed_citation":
        packet = json.loads(wrong.path.read_bytes())
        del packet["utterances"][0]["allowed_citations"][0]["source_page"]
        wrong = _write(snapshots / "missing-page.json", packet)
        expected_hold = "QUOTE_TASK_UNVERIFIED"

    scope[2]["source_event"] = source_approval(replace(event, quote_candidates=wrong))
    _, code, held = launch(scope)
    assert code == 0 and held["new_g2_source_agreement_units"] == [FIRST], held
    assert held["new_verified_source_qa"] == 0
    [quote_hold] = held["blocked"]["g2_quote"]["tasks"]
    assert quote_hold["code"] == expected_hold and quote_hold["unit"] == SECOND
    assert quote_hold["next_allowed_action"]
    assert state_of(scope)["blocked"]["g2_quote"] == held["blocked"]["g2_quote"]

    corrected = _quote_packet(event, snapshots / "corrected.json", {SECOND: PASSAGES[SECOND]})
    scope[2]["source_event"] = source_approval(replace(event, quote_candidates=corrected))
    _, code, verified = launch(scope)
    assert code == 0 and verified["new_verified_source_qa"] == 1, verified
    assert verified["new_g2_source_agreement_units"] == [] and not verified["claims"]
    assert "g2_quote" not in verified["blocked"]
    assert verified["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}


def test_unverified_orphan_quote_does_not_mask_saved_review(scope, source):
    event, _, snapshots = source
    scope[2].update(offline_quota=0, source_event=source_approval(event))
    assert launch(scope)[1] == 3

    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    reviewed = _write(snapshots / "review-1.json", _consensus_envelope(event.queue, consensus))
    quote = _quote_packet(event, snapshots / "quotes.json", {SECOND: PASSAGES[SECOND]})
    scope[2]["source_event"] = source_approval(replace(event, independent_consensus=reviewed,
                                                      quote_candidates=quote))
    assert launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_SOURCE_WITNESS", "1"))[1] == 92
    router_checkpoint = Path(state_of(scope)["g2_source"]["router_checkpoint"])
    original = router_checkpoint.read_bytes()
    changed = json.loads(original)
    [orphan] = changed["work"].values()
    orphan["witness_sha256"] = "0" * 64
    router_checkpoint.write_text(json.dumps(changed), encoding="utf8")

    _, code, held = launch(scope)
    assert code == 0 and held["new_g2_source_agreement_units"] == [FIRST], held
    assert held["new_verified_source_qa"] == 0
    [quote_hold] = held["blocked"]["g2_quote"]["tasks"]
    assert quote_hold["code"] == "QUOTE_TASK_UNVERIFIED" and quote_hold["unit"] == SECOND

    router_checkpoint.write_bytes(original)
    _, code, verified = launch(scope)
    assert code == 0 and verified["new_verified_source_qa"] == 1, verified
    assert verified["new_g2_source_agreement_units"] == [] and not verified["claims"]
    assert "g2_quote" not in verified["blocked"]


def test_distinct_unchanged_g2_observations_escalate_and_source_agreement_clears_stall(scope, source):
    event, _, snapshots = source
    scope[2].update(offline_quota=0, source_event=source_approval(event))
    _, code, baseline = launch(scope)
    assert code == 3 and not baseline["g2_source"]["stall_escalation"], baseline
    assert baseline["g2_source"]["unchanged_academic_observations"] == 0

    quote = _quote_packet(event, snapshots / "quote.json", {FIRST: PASSAGES[FIRST]})
    envelope = json.loads(event.independent_consensus.path.read_bytes())
    repack = _write(snapshots / "repack.json", {**envelope, "packaging_note": "same original consensus"})
    scope[2]["source_event"] = source_approval(replace(event, independent_consensus=repack,
                                                       quote_candidates=quote))
    _, code, technical = launch(scope)
    assert code == 0 and technical["new_verified_source_qa"] == 1, technical
    assert technical["g2_source"]["unchanged_academic_observations"] == 0

    def observe(name):
        result = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                               folder=event.original_folder)
        pin = _write(snapshots / f"{name}.json", _consensus_envelope(event.queue, result))
        scope[2]["source_event"] = source_approval(replace(event, independent_consensus=pin))
        return launch(scope)[1:]

    for unit, expected in ((FIRST, 1), (SECOND, 2)):
        _save_review_pair(event, unit)
        slide = int(unit[1:4])
        (event.queue.path.parent / f"slide_{slide:03d}_independent_challenge.json").unlink()
        code, report = observe(f"initial-{slide}")
        assert code == 3 and report["new_g2_source_agreement_units"] == [], report
        assert report["g2_source"]["unchanged_academic_observations"] == expected
        assert report["g2_source"]["stall_escalation"] is (expected == 2)
    assert report["blocked"]["g2_source"]["code"] == "G2_SOURCE_AGREEMENT_STALLED"
    sealed = state_of(scope)
    assert launch(scope)[2]["g2_source"] == sealed["g2_source"]

    _save_review_pair(event, FIRST)
    code, report = observe("agreed-first")
    assert code == 0 and report["new_g2_source_agreement_units"] == [FIRST], report
    assert report["g2_source"]["unchanged_academic_observations"] == 0
    assert not report["g2_source"]["stall_escalation"]
    assert report["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}


@pytest.mark.parametrize("fault", ["sha256", "path"])
def test_malformed_optional_quote_pin_does_not_block_owning_saved_reviews(scope, source, fault):
    event, _, snapshots = source
    scope[2].update(offline_quota=0, source_event=source_approval(event))
    assert launch(scope)[1] == 3
    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    pin = _write(snapshots / "review.json", _consensus_envelope(event.queue, consensus))
    quote = _quote_packet(event, snapshots / "quotes.json", {SECOND: PASSAGES[SECOND]})
    event = replace(event, independent_consensus=pin, quote_candidates=quote)
    malformed = source_approval(event)
    malformed["quotes"][fault] = "short" if fault == "sha256" else "../outside.json"
    scope[2]["source_event"] = malformed

    _, code, held = launch(scope)
    assert code == 0 and held["new_g2_source_agreement_units"] == [FIRST], held
    assert held["blocked"]["g2_quote"]["code"] == "QUOTE_PACKET_UNVERIFIED"
    assert held["new_verified_source_qa"] == 0

    scope[2]["source_event"] = source_approval(event)
    _, code, resumed = launch(scope)
    assert code == 0 and resumed["new_verified_source_qa"] == 1, resumed
    assert resumed["new_g2_source_agreement_units"] == []
    assert "g2_quote" not in resumed["blocked"]
