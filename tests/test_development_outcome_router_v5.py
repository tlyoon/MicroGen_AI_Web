"""Isolated proof of routing with real queue, quote and consensus schemas."""

from dataclasses import replace
import hashlib
import json
import subprocess
import sys

import pymupdf
import pytest

from selenium_pipeline.ai_academic_review_consensus import reconcile_actual_review_queue
from selenium_pipeline.ai_academic_review_queue import prepare_resumable_review
from selenium_pipeline.ai_academic_web_review import build_review_job, validate_model_review
from selenium_pipeline import development_outcome_router_v5 as router


HEAD = "7ece7174ed48d97230e2fcc67e935a8c25e71568"
OTHER_HEAD = "8bce60e6208813ababecc0ddf440c3885a99cb79"
FIRST = "s001.utterance.001"
SECOND = "s002.utterance.001"
PASSAGES = {FIRST: "Velocity is displacement divided by elapsed time.",
            SECOND: "Acceleration is the rate of change of velocity."}


def _pin(path):
    return router.FilePin(path, hashlib.sha256(path.read_bytes()).hexdigest())


def _write(path, body):
    path.write_text(json.dumps(body, sort_keys=True), encoding="utf8")
    return _pin(path)


def _consensus_envelope(queue, result):
    job = json.loads(queue.path.read_bytes())["slide_jobs"][0]
    return {
        "schema_version": 1,
        "verified_by": "ai_academic_review_consensus.reconcile_actual_review_queue",
        "original_queue_sha256": queue.sha256,
        "original_source_sha256": {key: job[f"original_{key}_sha256"]
                                   for key in ("source", "slides", "script")},
        "result": result,
    }


@pytest.fixture
def source(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    for name in ("source.pdf", "slides.pdf"):
        with pymupdf.open() as pdf:
            for passage in PASSAGES.values():
                pdf.new_page().insert_text((40, 70), passage)
            pdf.save(original / name, no_new_id=True)
    (original / "script.txt").write_text(
        "**Slide 1 [1 sec]:\n" + PASSAGES[FIRST] + "**\n"
        "**Slide 2 [1 sec]:\n" + PASSAGES[SECOND] + "**\n", encoding="utf8")
    queue = tmp_path / "queue"
    plan = prepare_resumable_review(folder=original, output_root=queue, slide_numbers=[1, 2])
    assert plan["expected_utterances"] == 2
    snapshot = tmp_path / "snapshots"
    snapshot.mkdir()
    consensus = reconcile_actual_review_queue(queue_root=queue, folder=original)
    queue_pin = _pin(queue / "queue.json")
    evidence = _write(snapshot / "baseline.json", _consensus_envelope(queue_pin, consensus))
    event = router.SourceEvent(HEAD, original, queue_pin, evidence)
    return event, tmp_path / "router", snapshot


def _quote_packet(event, path, passages):
    rows = []
    for unit_id, text in passages.items():
        page = int(unit_id[1:4])
        job = build_review_job(folder=event.original_folder, slide_numbers=[page])
        rows.append({
            "utterance_id": unit_id,
            "spoken_sha256": job["slides"][0]["utterances"][0]["spoken_sha256"],
            "allowed_citations": [{"source_page": page, "verbatim_source_quote": text,
                                   "quote_sha256": hashlib.sha256(text.encode()).hexdigest(),
                                   "source_text_bbox_pdf_pt": [40, 58, 300, 73]}],
        })
    return _write(path, {
        "status": "PHYSICALLY_WITNESSED_SOURCE_CITATIONS_V1",
        **{f"{key}_sha256": _pin(event.original_folder / name).sha256
           for name, key in (("source.pdf", "source"), ("slides.pdf", "slides"), ("script.txt", "script"))},
        "utterances": rows, "citations_are_scientific_proof": False,
        "all_mathematics_verified": False, "student_publication_authorized": False,
    })


def _save_review_pair(event, unit_id):
    slide = int(unit_id[1:4])
    job = build_review_job(folder=event.original_folder, slide_numbers=[slide])
    targets = job["slides"][0]["visual_targets"]
    for mode, explanation in (
        ("INITIAL_REVIEW", "The literal statement on this slide matches the publisher quotation."),
        ("INDEPENDENT_CHALLENGE", "The original text independently supports this narration's definition."),
    ):
        response = {"status": "ORIGINAL_TEXTBOOK_AI_REVIEW_CANDIDATE", "rows": [{
            "utterance_id": unit_id,
            "spoken_sha256": job["slides"][0]["utterances"][0]["spoken_sha256"],
            "target_id": targets[0]["id"], "source_page": slide,
            "verbatim_source_quote": PASSAGES[unit_id], "verdict": "SUPPORTED",
            "math_explanation": explanation,
        }]}
        record = validate_model_review(folder=event.original_folder, job=job, response=response, mode=mode)
        _write(event.queue.path.parent / f"slide_{slide:03d}_{mode.lower()}.json", record)


def _run(state, event, *, head=HEAD, scheduled_check=False):
    return router.route_event(state_dir=state, event=event, observe_head=lambda: head,
                              scheduled_check=scheduled_check)


def test_no_work_cycles_are_diagnostic_only(tmp_path):
    for count in range(1, 4):
        report = _run(tmp_path / "router", None, scheduled_check=True)
        assert report["scheduled_checks"] == count
        assert report["status"] == "TERMINAL_HOLD"
        assert report["holds"][0]["code"] == "EVIDENCE_EVENT_REQUIRED"
        assert report["cursor"] is None
        assert report["consensus_event_verified"] is None
        assert report["executed_source_tasks"] == report["new_g2_source_agreement_units"] == []
        assert report["new_verified_source_qa"] == 0


def test_original_review_blocker_executes_one_typed_source_task(source):
    event, state, snapshot = source
    pin = _quote_packet(event, snapshot / "quotes.json", {FIRST: PASSAGES[FIRST]})
    report = _run(state, replace(event, quote_candidates=pin))
    [result] = report["executed_source_tasks"]
    task = result["task"]
    assert task["kind"] == "SOURCE_ONLY_QA"
    assert task["unit"] == FIRST and task["head"] == HEAD
    assert task["blocker"] == "NO_INITIAL_SOURCE_REVIEW"
    assert task["quote_evidence_sha256"] == pin.sha256
    assert task["depends_on_consensus_sha256"] == event.independent_consensus.sha256
    assert task["queue_evidence_sha256"] == event.queue.sha256
    assert task["capability"] == "READ_LOCAL_PDF_AND_RECORD_WITNESS" and task["paid_cost"] == 0
    assert result["witness"]["status"] == "EXACT_ORIGINAL_PDF_PAGE_QUOTE_PRESENT"
    assert result["witness"]["math_semantics_author_verified"] is False
    assert report["new_verified_source_qa"] == 1 and report["scheduled_checks"] == 0
    assert report["cursor"]["accepted_units"] == 0 and report["cursor"]["required_units"] == 2
    assert report["new_g2_source_agreement_units"] == []
    assert report["student_publication_authorized"] is False
    checkpoint = json.loads((state / "outcome_router_v5.json").read_bytes())
    assert checkpoint["work"][task["fingerprint"]] == result
    assert [hold["code"] for hold in report["holds"]] == [
        "INDEPENDENT_SCIENCE_REQUIRED", "QUOTE_INPUT_REQUIRED"]


def test_independent_consensus_advances_cursor_and_dispatches_or_holds_same_call(source):
    event, state, snapshot = source
    assert _run(state, event)["cursor"]["accepted_units"] == 0
    for unit_id, expected_count in ((FIRST, 1), (SECOND, 2)):
        _save_review_pair(event, unit_id)
        consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                                  folder=event.original_folder)
        assert consensus["agreed_source_witnessed_segments"] == expected_count
        pin = _write(snapshot / f"consensus-{expected_count}.json", _consensus_envelope(event.queue, consensus))
        quotes = _quote_packet(event, snapshot / "quotes.json", {SECOND: PASSAGES[SECOND]})
        report = _run(state, replace(event, independent_consensus=pin, quote_candidates=quotes))
        assert report["new_g2_source_agreement_units"] == [unit_id]
        assert report["consensus_event_verified"] is True
        assert report["cursor"]["independent_receipt_sha256"] == pin.sha256
        assert report["cursor"]["accepted_units"] == expected_count
        assert report["cursor"]["required_units"] == 2
        if expected_count == 1:
            [started] = report["executed_source_tasks"]
            assert started["task"]["unit"] == SECOND
        else:
            assert report["executed_source_tasks"] == []
            assert report["holds"][0]["code"] == "ACOUSTIC_WITNESS_REQUIRED"
    stale = _run(state, event)
    assert stale["holds"][0]["code"] == "EVENT_UNVERIFIED"
    assert stale["cursor"]["accepted_units"] == 2


def test_a_false_publisher_quote_holds_one_unit_while_another_runs(source):
    event, state, snapshot = source
    pin = _quote_packet(event, snapshot / "quotes.json", {
        FIRST: "A quote not on this original publisher page.", SECOND: PASSAGES[SECOND],
    })
    report = _run(state, replace(event, quote_candidates=pin))
    failed, verified = report["executed_source_tasks"]
    assert failed["task"]["unit"] == FIRST and failed["hold"]["code"] == "QUOTE_WITNESS_FAILED"
    assert verified["task"]["unit"] == SECOND and verified["status"] == "VERIFIED_SOURCE_ONLY"
    assert report["new_verified_source_qa"] == 1 and report["new_g2_source_agreement_units"] == []


@pytest.mark.parametrize("fault", ["head", "slide_bytes", "untrusted_pin", "untrusted_status", "cross_scope"])
def test_mutated_or_untrusted_evidence_fails_closed(source, fault):
    event, state, snapshot = source
    baseline = _run(state, event)["cursor"]
    _save_review_pair(event, FIRST)
    consensus = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                              folder=event.original_folder)
    head = HEAD
    if fault == "head":
        head = OTHER_HEAD
    if fault == "slide_bytes":
        (event.original_folder / "slides.pdf").write_bytes(b"changed original slides")
    if fault == "untrusted_status":
        consensus["status"] = "SOURCE_ONLY_QA_COMPLETE"
    envelope = _consensus_envelope(event.queue, consensus)
    if fault == "cross_scope":
        envelope["original_queue_sha256"] = "0" * 64
    pin = _write(snapshot / "next.json", envelope)
    if fault == "untrusted_pin":
        pin = replace(pin, sha256=event.independent_consensus.sha256)
    report = _run(state, replace(event, independent_consensus=pin), head=head)
    assert report["holds"][0]["code"] == "EVENT_UNVERIFIED"
    assert report["consensus_event_verified"] is False
    assert report["cursor"] == baseline
    assert report["executed_source_tasks"] == report["new_g2_source_agreement_units"] == []


def test_reopen_state_deduplicates_even_after_new_envelope_or_head(source, monkeypatch):
    event, state, snapshot = source
    quotes = _quote_packet(event, snapshot / "quotes.json", {FIRST: PASSAGES[FIRST]})
    event = replace(event, quote_candidates=quotes)
    [initial] = _run(state, event)["executed_source_tasks"]
    key = initial["task"]["fingerprint"]
    packet = json.loads(quotes.path.read_bytes())
    packet["diagnostic_counter"] = 1
    differently_wrapped = _write(snapshot / "new-quotes.json", packet)
    monkeypatch.setattr(router, "prove_source_quote_occurrence", lambda **_: pytest.fail("duplicate work"))
    event = replace(event, head=OTHER_HEAD, quote_candidates=differently_wrapped)
    for _ in range(2):
        report = _run(state, event, head=OTHER_HEAD, scheduled_check=True)
        assert report["executed_source_tasks"] == report["new_g2_source_agreement_units"] == []
        assert report["new_verified_source_qa"] == 0
    assert report["scheduled_checks"] == 2 and report["stall_escalation"] is True
    persisted = json.loads((state / "outcome_router_v5.json").read_bytes())
    assert persisted["work"] == {key: initial}


def test_restart_from_interrupted_claim_runs_only_independent_fingerprint(source):
    event, state, snapshot = source
    event = replace(event, quote_candidates=_quote_packet(event, snapshot / "quotes.json", PASSAGES))
    worker = """
import json
import os
from pathlib import Path
import sys
from selenium_pipeline import development_outcome_router_v5 as router

head, state, original, *pins = json.load(sys.stdin)
event = router.SourceEvent(head, Path(original),
                           *(router.FilePin(Path(path), digest) for path, digest in pins))
router.prove_source_quote_occurrence = lambda **_: os._exit(86)
router.route_event(state_dir=Path(state), event=event, observe_head=lambda: head)
"""
    pins = [event.queue, event.independent_consensus, event.quote_candidates]
    process = subprocess.run(
        [sys.executable, "-B", "-c", worker], text=True, capture_output=True, timeout=30,
        input=json.dumps([HEAD, str(state), str(event.original_folder),
                          *[(str(pin.path), pin.sha256) for pin in pins]]),
    )
    assert process.returncode == 86, process.stderr
    checkpoint = state / "outcome_router_v5.json"
    [(key, claim)] = json.loads(checkpoint.read_bytes())["work"].items()
    assert claim["status"] == "CLAIMED" and claim["task"]["unit"] == FIRST
    resumed = _run(state, event)
    [continued] = resumed["executed_source_tasks"]
    assert continued["task"]["unit"] == SECOND
    assert resumed["holds"][0]["code"] == "UNCONFIRMED_CLAIM"
    assert json.loads(checkpoint.read_bytes())["work"][key] == claim


def test_head_changes_during_dispatch_leave_an_unconfirmed_claim(source, monkeypatch):
    event, state, snapshot = source
    event = replace(event, quote_candidates=_quote_packet(event, snapshot / "quotes.json", PASSAGES))
    observed = HEAD
    verify = router.prove_source_quote_occurrence

    def verify_then_move_head(**kwargs):
        nonlocal observed
        result = verify(**kwargs)
        observed = OTHER_HEAD
        return result

    monkeypatch.setattr(router, "prove_source_quote_occurrence", verify_then_move_head)
    report = router.route_event(state_dir=state, event=event, observe_head=lambda: observed)
    assert report["executed_source_tasks"] == []
    assert report["new_verified_source_qa"] == 0
    assert {hold["code"] for hold in report["holds"]} == {"QUOTE_TASK_UNVERIFIED"}
    checkpoint = json.loads((state / "outcome_router_v5.json").read_bytes())
    [claim] = checkpoint["work"].values()
    assert claim["status"] == "CLAIMED" and "witness" not in claim
