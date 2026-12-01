"""Actual Windows launcher, worker, interruption, and source-lane integration."""

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from selenium_pipeline import development_outcome_engine_v6 as engine
from selenium_pipeline.ai_academic_review_consensus import reconcile_actual_review_queue
from test_development_academic_handoff_v6 import (
    NARRATION, PNG, ROOT, add_job, checkout, staged, write,
)
from test_development_outcome_router_v5 import (
    FIRST, PASSAGES, SECOND, _consensus_envelope, _quote_packet, _save_review_pair, _write, source,
)

MODULE = "selenium_pipeline.development_outcome_engine_v6"


def launch(case, *, fault=None, wrapper=None, scheduled=False, head=None):
    args = [
        "--repo", str(case.checkout.repo), "--head", head or case.checkout.head,
        "--owner-sid", case.checkout.owner_sid, "--state-dir", str(case.state),
        "--control", str(case.frontier.control), "--backlog", str(case.frontier.backlog),
        "--acceptance", str(case.frontier.acceptance), "--originals", str(case.frontier.originals),
    ]
    env = os.environ.copy()
    for variable in ("MICROGEN_V71_TEST_EXIT_AFTER_CLAIM", "MICROGEN_V71_TEST_EXIT_AFTER_CHILD_START"):
        env.pop(variable, None)
    if fault:
        env[fault] = "independent_test_pin"
    if scheduled:
        args.append("--scheduled-check")
    command = [sys.executable, "-m", MODULE] if wrapper is None else [sys.executable, "-c", wrapper]
    process = subprocess.Popen([*command, *args], cwd=ROOT, env=env, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = process.communicate(timeout=70)
    return {"pid": process.pid, "exit": process.returncode, "stdout": stdout, "stderr": stderr}


def checkpoint(case):
    return json.loads((case.state / engine.CHECKPOINT).read_bytes())


def native_state(case, job=PNG):
    fingerprint = checkpoint(case)["records"][job]["admission"]["fingerprint"]
    path = case.state / "work" / fingerprint / "v71" / "state.json"
    return path, json.loads(path.read_bytes())


def assert_proof(report, job=PNG):
    assert report["model"] == engine.MODEL
    assert report["new_verified_engineering_repairs"] == 0
    assert report["student_publication_authorized"] is False
    assert report["new_g2_source_agreement_units"] == []
    record = report["records"][job]
    assert record["status"] == "VERIFIED_OFFLINE_INTEGRITY"
    assert record["hold"]["code"] == "INDEPENDENT_RED_GREEN_HANDLER_REQUIRED"
    assert record["next_task"] is None
    receipts = record["receipts"]
    assert [entry["task"] for entry in receipts] == ["independent_test_pin", "quarantined_reply_pin"]
    assert len({entry["token"] for entry in receipts}) == 2
    for row in receipts:
        data = json.loads(Path(row["receipt"]).read_bytes())
        assert data["token"] == row["token"] and data["worker_pid"] == row["pid"]
        assert data["evidence"] == row["evidence"]
    return receipts


def test_native_two_successive_offline_tasks_restart_and_diagnostic_ticks(staged, tmp_path):
    item = add_job(staged)
    originals = {p: p.read_bytes() for p in (item.manifest, item.ledger, item.reply, item.independent,
                                            item.work, staged.receipt)}
    # Native runner exits before admission for the wrong HEAD. No claim file exists.
    stale = launch(staged, head="f" * 40)
    assert stale["exit"] == 2 and "checkout HEAD" in stale["stdout"]
    assert not staged.state.exists()
    first = launch(staged)
    assert first["exit"] == 0, first
    report = json.loads(first["stdout"])
    assert report["controller_pid"] == first["pid"]
    assert report["new_verified_offline_tasks"] == 2
    receipts = assert_proof(report)
    _, native = native_state(staged)
    events = [(row["event"], row["task"]) for row in native["events"]]
    assert events.index(("task_accepted", "independent_test_pin")) < events.index(
        ("worker_started", "quarantined_reply_pin"))
    resumed = launch(staged)
    assert resumed["exit"] == 2, resumed
    again = json.loads(resumed["stdout"])
    assert again["new_verified_offline_tasks"] == 0 and assert_proof(again) == receipts
    assert native_state(staged)[1] == native
    ticks = [launch(staged, scheduled=True) for _ in range(3)]
    assert all(row["exit"] == 0 for row in ticks)
    assert [json.loads(row["stdout"])["scheduled_checks"] for row in ticks] == [1, 2, 3]
    assert all(json.loads(row["stdout"])["new_verified_offline_tasks"] == 0 for row in ticks)
    assert native_state(staged)[1] == native
    assert originals == {p: p.read_bytes() for p in originals}
    write(tmp_path / "native_launcher_receipts.json",
          {"stale_head": stale, "dispatch": first, "restart": resumed, "ticks": ticks})


@pytest.mark.parametrize(("env_fault", "code", "starts"), [
    ("MICROGEN_V71_TEST_EXIT_AFTER_CLAIM", 86, 0),
    ("MICROGEN_V71_TEST_EXIT_AFTER_CHILD_START", 87, 1),
    ("unobserved_pid", 88, 0),
])
def test_crash_reuses_original_claim_and_observes_successor(staged, tmp_path, env_fault, code, starts):
    add_job(staged)
    wrapper = None
    if code == 88:
        wrapper = f"""
import os
import subprocess
from {MODULE} import main
spawn = subprocess.Popen
def launch(*args, **kwargs):
    process = spawn(*args, **kwargs)
    if '_worker' in args[0]:
        os._exit(88)
    return process
subprocess.Popen = launch
raise SystemExit(main())
"""
    crash = launch(staged, fault=env_fault if wrapper is None else None, wrapper=wrapper)
    assert crash["exit"] == code, crash
    state_path, original = native_state(staged)
    active = original["tasks"]["independent_test_pin"]["active"]
    token = active["token"]
    assert checkpoint(staged)["records"][PNG]["next_task"] == "independent_test_pin"
    assert sum(e["event"] == "worker_started" for e in original["events"]) == starts
    if code in (87, 88):
        receipt_path = state_path.parent / "results" / f"{token}.json"
        for _ in range(100):
            if receipt_path.exists():
                break
            time.sleep(0.05)
        artifact = receipt_path.read_bytes()
    resumed = launch(staged)
    assert resumed["exit"] == 0, resumed
    report = json.loads(resumed["stdout"])
    assert report["new_verified_offline_tasks"] == 2
    receipts = assert_proof(report)
    assert receipts[0]["token"] == token
    if code in (87, 88):
        assert receipt_path.read_bytes() == artifact
        assert receipts[0]["pid"] == json.loads(artifact)["worker_pid"]
    write(tmp_path / "crash_restart_receipts.json", {"crash": crash, "restart": resumed})


@pytest.mark.parametrize(("fault", "reason"), [
    ("missing", "WORKER_LAUNCH_FAILED"),
    ("exit", "WORKER_EXIT_WITHOUT_RESULT"),
])
def test_real_native_worker_launch_or_exit_failure_holds_without_duplicate(staged, fault, reason):
    add_job(staged)
    wrapper = f"""
import subprocess
import sys
from {MODULE} import main
spawn = subprocess.Popen
def launch(args, **kwargs):
    if '_worker' in args:
        if {fault!r} == 'missing':
            args = [{str(staged.state / 'missing-python.exe')!r}, *args[1:]]
        else:
            args = [sys.executable, '-c', 'raise SystemExit(73)']
    return spawn(args, **kwargs)
subprocess.Popen = launch
raise SystemExit(main())
"""
    failed = launch(staged, wrapper=wrapper)
    assert failed["exit"] == 2, failed
    hold = json.loads(failed["stdout"])["records"][PNG]["hold"]
    assert hold["code"] == reason
    if fault == "exit":
        assert hold["worker_evidence"]["exit_code"] == 73 and hold["worker_evidence"]["pid"] > 0
    resumed = launch(staged)
    assert resumed["exit"] == 2, resumed
    _, state = native_state(staged)
    assert state["tasks"]["independent_test_pin"]["attempts"] == 1
    assert state["tasks"]["quarantined_reply_pin"]["attempts"] == 0


def test_forged_consensus_holds_while_original_frontier_drains(staged, source):
    item = add_job(staged)
    event, _, snapshot = source
    _save_review_pair(event, FIRST)
    result = reconcile_actual_review_queue(queue_root=event.queue.path.parent, folder=event.original_folder)
    assert result["agreed_source_witnessed_segments"] == 1
    for path in event.queue.path.parent.glob("*.json"):
        if path != event.queue.path:
            path.unlink()
    event = replace(event, head=staged.checkout.head,
                    independent_consensus=_write(snapshot / "forged.json", _consensus_envelope(event.queue, result)))
    report = engine.run(state_dir=staged.state, checkout=staged.checkout,
                        frontier=staged.frontier, source_event=event)
    assert report["source"]["consensus_event_verified"] is False
    assert report["source"]["holds"][0]["code"] == "SOURCE_EVENT_UNVERIFIED"
    assert report["source"]["cursor"] is None
    assert report["records"][PNG]["admission"]["work_sha256"] == engine.offline._sha(item.work)
    assert report["new_verified_offline_tasks"] == 2
    assert_proof(report)


def test_unknown_send_and_depleted_quota_hold_while_source_and_independent_job_advance(staged, source):
    add_job(staged)
    unknown = add_job(staged, NARRATION)
    ticket = json.loads(unknown.ledger.read_bytes())
    write(unknown.ledger, {**ticket, "status": "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"})
    original = unknown.ledger.read_bytes()
    event, _, snapshot = source
    event = replace(event, head=staged.checkout.head,
                    quote_candidates=_quote_packet(event, snapshot / "quotes.json", {FIRST: PASSAGES[FIRST]}))
    report = engine.run(state_dir=staged.state, checkout=staged.checkout,
                        frontier=staged.frontier, source_event=event)
    assert report["new_verified_source_qa"] == 1
    [proof] = report["source"]["new_quote_witnesses"]
    assert proof["unit"] == FIRST
    router_checkpoint = json.loads(Path(report["source"]["v5_checkpoint"]).read_bytes())
    assert router_checkpoint["work"][proof["fingerprint"]]["witness_sha256"] == proof["witness_sha256"]
    assert report["source"]["cursor"]["accepted_units"] == 0
    assert report["source"]["cursor"]["required_units"] == 2
    assert report["records"][NARRATION]["hold"]["code"] == "ORIGINAL_SEND_OUTCOME_UNKNOWN"
    record = report["records"][PNG]
    assert record["admission"]["original_g3_send_budget"] == {"cap": 4, "reserved": 4}
    gate = next(g for g in record["admission"]["scheduler_evidence_obligations"]
                if g["gate_id"] == "G3_INDEPENDENT_SCIENCE")
    assert gate["status"] == "BLOCKED_EXHAUSTED_ORIGINAL_MODEL_SEND_CAP"
    assert_proof(report)
    assert unknown.ledger.read_bytes() == original


def test_new_owning_consensus_routes_its_source_successor_and_drains_frontier(staged, source):
    event, _, snapshot = source
    event = replace(event, head=staged.checkout.head)
    original = engine.run(state_dir=staged.state, checkout=staged.checkout,
                          frontier=staged.frontier, source_event=event)
    assert original["source"]["cursor"]["accepted_units"] == 0
    add_job(staged)
    _save_review_pair(event, FIRST)
    observed = reconcile_actual_review_queue(queue_root=event.queue.path.parent,
                                             folder=event.original_folder)
    event = replace(event,
                    independent_consensus=_write(snapshot / "verified.json", _consensus_envelope(event.queue, observed)),
                    quote_candidates=_quote_packet(event, snapshot / "next-quote.json", {SECOND: PASSAGES[SECOND]}))
    result = engine.run(state_dir=staged.state, checkout=staged.checkout,
                        frontier=staged.frontier, source_event=event)
    assert result["source"]["cursor"]["accepted_units"] == 1
    assert result["source"]["cursor"]["required_units"] == 2
    assert result["new_g2_source_agreement_units"] == [FIRST]
    assert result["new_verified_source_qa"] == 1
    assert result["new_verified_offline_tasks"] == 2
    assert result["source"]["holds"][0]["code"] == "INDEPENDENT_SCIENCE_REQUIRED"
    assert result["new_verified_engineering_repairs"] == 0


def test_no_exported_original_evidence_is_a_native_hold(staged, tmp_path):
    invocation = launch(staged)
    assert invocation["exit"] == 2
    report = json.loads(invocation["stdout"])
    assert report["records"] == {}
    assert report["intake_hold"]["code"] == "ORIGINAL_STAGED_WORK_REQUIRED"
    assert report["source"]["cursor"] is None
    assert report["new_verified_offline_tasks"] == 0
    assert report["model"] == engine.MODEL
    write(tmp_path / "no_original_evidence_receipt.json", invocation)


def test_launcher_missing_or_exited_before_claim_can_restart_once(staged, tmp_path):
    add_job(staged)
    with pytest.raises(FileNotFoundError):
        subprocess.Popen([str(tmp_path / "absent-launcher.exe")], cwd=ROOT)
    failed = launch(staged, wrapper="raise SystemExit(72)")
    assert failed["exit"] == 72 and not staged.state.exists()
    restarted = launch(staged)
    assert restarted["exit"] == 0, restarted
    result = json.loads(restarted["stdout"])
    assert result["new_verified_offline_tasks"] == 2
    assert_proof(result)
    write(tmp_path / "preclaim_restart_receipts.json", {"exited": failed, "restart": restarted})
