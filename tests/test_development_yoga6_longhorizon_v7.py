"""Native Yoga6 V7 dispatch and fault injection with zero provider calls."""

from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

import pytest

from selenium_pipeline import development_academic_handoff_v6 as v6
from selenium_pipeline import development_continuity_executor_v71 as offline
from selenium_pipeline import development_yoga6_longhorizon_history_v7 as history
from selenium_pipeline import development_yoga6_longhorizon_v7 as v7
from test_development_academic_handoff_v6 import add_job, git, scheduler_receipt
from test_development_acceptance_frontier_v1 import write

ROOT = Path(__file__).resolve().parents[1]
MODULE = "selenium_pipeline.development_yoga6_longhorizon_v7"


@pytest.fixture(scope="module")
def checkout():
    if os.name != "nt" or socket.gethostname().upper() != "YOGA6":
        pytest.skip("physical Windows YOGA6 required")
    if git(ROOT, "branch", "--show-current") != v7.BRANCH:
        pytest.skip("isolated Yoga6 V7 feature checkout required")
    return v6.Checkout(ROOT, git(ROOT, "rev-parse", "HEAD"), v6.windows_sid(), v7.BRANCH)


@pytest.fixture
def scope(checkout, tmp_path_factory):
    base = tmp_path_factory.mktemp("v")
    manifest = base / "m.json"
    state = base / "s"
    return manifest, state, v7.build_manifest(ROOT, state)


def launch(scope, *, fault=None):
    manifest, _, body = scope
    offline._atomic_json(manifest, body)
    env = os.environ.copy()
    if fault:
        env[fault[0]] = fault[1]
    child = subprocess.Popen([sys.executable, "-B", "-s", "-m", MODULE, "--manifest",
                              str(manifest), "--sha256", offline._sha(manifest)],
                             cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    stdout, stderr = child.communicate(timeout=100)
    return child.pid, child.returncode, json.loads(stdout) if stdout else stderr


def state_of(scope):
    return json.loads((scope[1] / v7.CHECKPOINT).read_bytes())


def requirements(scope):
    return sorted(v7._requirements(ROOT, scope[2]["requirements_sha256"]).items(),
                  key=lambda pair: pair[1]["target"])


def first(scope):
    key, _ = requirements(scope)[0]
    directory = scope[1] / "w" / key[:24] / "x"
    return key, directory, "source_" + key[:24]


def test_unrelated_host_files_do_not_rewrite_idle_checkpoint(scope, monkeypatch):
    manifest, state, body = scope
    body["offline_quota"] = 0
    host = manifest.parent / "host"
    observed_root = host / "LongHorizonV7_20261201"
    observed_root.mkdir(parents=True)
    monkeypatch.setattr(history, "RUNTIME", host)
    offline._atomic_json(manifest, body)

    def run():
        report = v7.run(manifest, offline._sha(manifest))
        assert report["claims"] == {}
        return next(root for root in report["historical_coverage"]["roots"]
                    if Path(root["directory"]) == observed_root)

    assert run()["entries_read"] == 0
    checkpoint = state / v7.CHECKPOINT
    seal = state / v7.CHECKPOINT_SEAL
    before = checkpoint.read_bytes(), seal.read_bytes()
    (observed_root / "new_host_test.log").write_text("independent test")
    assert run()["entries_read"] == 1
    assert (checkpoint.read_bytes(), seal.read_bytes()) == before, (
        "Unrelated host log rewrote an unchanged idle V7 checkpoint")

    (observed_root / "historical-originals").mkdir()
    assert run()["matches"] == {"historical-originals": "owner_export"}
    assert state_of(scope)["blocked"]["historical"]["code"] == history.ORIGINALS_REQUIRED
    assert checkpoint.read_bytes() != before[0]


def test_stale_test_head_holds_before_opening_v7_state(scope):
    _, state, body = scope
    body["head"] = git(ROOT, "rev-parse", "HEAD^")
    _, code, report = launch(scope)
    assert code == 2 and "Runtime checkout HEAD differs from exact admission" in report["reason"]
    assert not state.exists()


def test_windows_owner_lease_survives_launcher_exit_and_serializes_state_roots(scope):
    manifest, state, body = scope
    offline._atomic_json(manifest, body)
    ready = manifest.parent / "owner-ready"
    script = """
import sys
import time
from pathlib import Path
from selenium_pipeline import development_yoga6_longhorizon_v7 as v7

def pause(*args):
    Path(sys.argv[3]).touch()
    time.sleep(60)
    raise RuntimeError("Ownership fixture timed out")

v7._specs = pause
v7.run(Path(sys.argv[1]), sys.argv[2])
"""
    # The controller is a separate process. Its lease must cover the work
    # even when there is no surviving PowerShell launcher to own a mutex.
    child = subprocess.Popen([sys.executable, "-B", "-c", script, str(manifest),
                              offline._sha(manifest), str(ready)], cwd=ROOT)
    other_state = state.with_name("other")
    other = (manifest.with_name("other.json"), other_state, {**body, "state": str(other_state)})
    try:
        deadline = time.monotonic() + 15
        while not ready.is_file() and child.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ready.is_file() and child.poll() is None
        _, code, report = launch(other)
        assert code == 3 and report["status"] == "OTHER_NATIVE_OWNER_RUNNING", report
        assert not other_state.exists()
    finally:
        child.terminate()
        child.wait(timeout=10)

    controller, code, resumed = launch(scope)
    assert code == 0 and resumed["controller_pid"] == controller, resumed
    assert resumed["new_verified_engineering_repairs"] == 2
    assert launch(scope)[2]["new_verified_receipts"] == 0


def test_two_repairs_advance_in_one_invocation_and_idle_is_stable(scope):
    controller, code, report = launch(scope)
    assert code == 0, report
    assert report["controller_pid"] == controller
    assert report["new_verified_engineering_repairs"] == report["new_verified_receipts"] == 2
    assert report["blocked"]["historical"]["code"] == history.ORIGINALS_REQUIRED
    assert report["blocked"]["model"]["code"] == "NO_MODEL_PERMISSION"
    assert report["model"] == v7.MODEL and report["model"]["launches"] == 0
    assert report["academic_acceptance"] == {"G2": "UNKNOWN", "G3": "UNKNOWN"}
    assert report["selenium_sends"] == report["paid_api_calls"] == 0
    keys = [x[0] for x in requirements(scope)]
    assert set(report["records"]) == set(keys)
    for sequence, key in enumerate(keys, 1):
        [proof] = report["records"][key]["receipts"]
        assert proof["pid"] > 0 and proof["pid"] != controller
        assert proof["receipt_sha256"] == offline._sha(Path(proof["receipt"]))
        assert proof["evidence"]["red"]["exit_code"] == 1
        assert proof["evidence"]["green"]["exit_code"] == 0
        assert report["records"][key]["verified_after_claims"] == sequence
        assert report["claims"][key + ":" + proof["task"]]["controller_pid"] == controller
    initial = (scope[1] / v7.CHECKPOINT).read_bytes()
    for _ in range(2):
        _, code, again = launch(scope)
        assert code == 3 and again["new_verified_engineering_repairs"] == 0
        assert (scope[1] / v7.CHECKPOINT).read_bytes() == initial


@pytest.mark.parametrize(("fault", "expected"), [
    ("MICROGEN_V71_TEST_EXIT_AFTER_CLAIM", 86),
    ("MICROGEN_V71_TEST_EXIT_AFTER_CHILD_START", 87),
    ("MICROGEN_V7_TEST_EXIT_AFTER_PROOF", 89),
    ("MICROGEN_V7_TEST_EXIT_BEFORE_PARENT_RESERVATION", 93),
])
def test_real_interruption_restores_original_claim_and_executes_successor(scope, fault, expected):
    key, directory, ident = first(scope)
    controller, code, output = launch(scope, fault=(fault, ident))
    assert code == expected, output
    old = json.loads((directory / "state.json").read_bytes())
    row = old["tasks"][ident]
    if expected == 89:
        token = state_of(scope)["records"][key]["receipts"][0]["token"]
    else:
        token = row["active"]["token"]
    result_path = directory / "results" / (token + ".json")
    unstarted = expected in (86, 93)
    if unstarted:
        assert not result_path.exists()
    else:
        deadline = time.monotonic() + 65
        while not result_path.exists() and time.monotonic() < deadline:
            time.sleep(0.2)
        original_receipt = result_path.read_bytes()
    _, code, report = launch(scope)
    assert code == 0, report
    assert report["new_verified_receipts"] == (1 if expected == 89 else 2), report
    assert len(report["claims"]) == 2
    assert report["claims"][key + ":" + ident]["controller_pid"] == controller
    assert report["records"][key]["receipts"][0]["token"] == token
    if not unstarted:
        assert result_path.read_bytes() == original_receipt
    events = json.loads((directory / "state.json").read_bytes())["events"]
    assert sum(e["event"] == "worker_started" for e in events) == 1
    if expected == 87:
        assert any(e["event"] == "orphaned_worker_result_reconciled" for e in events)


def test_restart_holds_durable_parent_reservation_without_child_ack(scope):
    key, directory, ident = first(scope)
    _, code, output = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_AFTER_PARENT_RESERVATION", ident))
    assert code == 94, output
    claim = state_of(scope)["claims"][key + ":" + ident]
    assert claim["launch_token"]
    _, code, report = launch(scope)
    assert code == 0 and report["new_verified_engineering_repairs"] == 1, report
    assert report["blocked"][key]["code"] == "ORIGINAL_OFFLINE_JOURNAL_REQUIRED"
    assert report["claims"][key + ":" + ident] == claim
    events = json.loads((directory / "state.json").read_bytes())["events"]
    assert not any(event["event"] == "worker_started" for event in events)


def test_real_failed_child_without_receipt_does_not_stall_other_lane(scope):
    key, directory, ident = first(scope)
    _, code, report = launch(scope, fault=("MICROGEN_V7_TEST_EXIT_WITHOUT_RECEIPT", ident))
    assert code == 0 and report["new_verified_engineering_repairs"] == 1, report
    error = report["blocked"][key]
    assert error["code"] == "WORKER_EXIT_WITHOUT_RESULT"
    assert error["worker_evidence"]["exit_code"] == 73
    assert error["worker_evidence"]["pid"] > 0
    assert not list(directory.glob("results/*.json"))
    _, code, again = launch(scope)
    assert code == 3 and again["blocked"][key] == error and again["claims"] == report["claims"]


@pytest.mark.parametrize("journal", ["missing", "rolled_back", "prelaunch_snapshot"])
def test_lost_worker_journal_cannot_relaunch_reserved_work(scope, journal):
    key, directory, ident = first(scope)
    controller, code, output = launch(scope, fault=("MICROGEN_V71_TEST_EXIT_AFTER_CHILD_START", ident))
    assert code == 87, output
    checkpoint = directory / "state.json"
    original_checkpoint = checkpoint.read_bytes()
    original = json.loads(original_checkpoint)
    token = original["tasks"][ident]["active"]["token"]
    receipt = directory / "results" / (token + ".json")
    deadline = time.monotonic() + 65
    while not receipt.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    original_receipt = receipt.read_bytes()
    if journal == "missing":
        checkpoint.rename(directory / "original.json")
    elif journal == "rolled_back":
        original["tasks"][ident] = {"status": "pending", "attempts": 0}
        offline._atomic_json(checkpoint, original)
    else:
        saved_receipt = receipt.with_suffix(".original")
        receipt.rename(saved_receipt)
        original["tasks"][ident]["active"] = {"token": token, "worker_pid": None}
        original["events"] = [event for event in original["events"]
                              if event["event"] != "worker_started"]
        offline._atomic_json(checkpoint, original)

    _, code, resumed = launch(scope)
    assert code == 0, resumed
    if journal == "prelaunch_snapshot":
        assert not receipt.exists(), "The rolled-back prelaunch journal replayed the original token"
    else:
        assert receipt.read_bytes() == original_receipt
    assert resumed["new_verified_engineering_repairs"] == 1, "A reserved V7 task was launched again"
    assert resumed["blocked"][key]["code"] == "ORIGINAL_OFFLINE_JOURNAL_REQUIRED"
    assert resumed["claims"][key + ":" + ident]["controller_pid"] == controller
    if journal == "missing":
        assert not checkpoint.exists()

    _, code, held = launch(scope)
    assert code == 3 and held["new_verified_receipts"] == 0
    assert held["claims"] == resumed["claims"]
    checkpoint.write_bytes(original_checkpoint)
    if journal == "prelaunch_snapshot":
        saved_receipt.rename(receipt)
    _, code, restored = launch(scope)
    assert code == 0 and restored["new_verified_receipts"] == 1, restored
    assert restored["records"][key]["receipts"][0]["token"] == token
    assert restored["claims"] == held["claims"]
    assert list(receipt.parent.glob("*.json")) == [receipt]
    assert receipt.read_bytes() == original_receipt


@pytest.mark.parametrize("artifact", ["diff", "assertion"])
def test_changed_orphan_proof_is_held_while_independent_worker_runs(scope, artifact):
    key, directory, ident = first(scope)
    _, code, output = launch(scope, fault=("MICROGEN_V71_TEST_EXIT_AFTER_CHILD_START", ident))
    assert code == 87, output
    row = json.loads((directory / "state.json").read_bytes())["tasks"][ident]
    token = row["active"]["token"]
    receipt = directory / "results" / (token + ".json")
    deadline = time.monotonic() + 65
    while not receipt.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    original_receipt = receipt.read_bytes()
    changed = json.loads(original_receipt)
    proof = directory / token[:16]
    if artifact == "diff":
        path = proof / "candidate.diff"
        data = b"An unrelated source change\n"
        summary, digest_field = changed["evidence"], "diff_sha256"
    else:
        path = proof / "r.xml"
        assertion = dict(requirements(scope))[key]["assertion"].encode("ascii")
        data = path.read_bytes().replace(assertion, b"Unrelated assertion failure")
        assert data != path.read_bytes()
        summary, digest_field = changed["evidence"]["red"], "xml_sha256"
    original_artifact = path.read_bytes()
    path.write_bytes(data)
    summary[digest_field] = offline._sha(path)
    offline._atomic_json(receipt, changed)

    _, code, report = launch(scope)
    assert code == 0 and report["new_verified_engineering_repairs"] == 1, report
    assert report["blocked"][key]["code"] == "SOURCE_OR_RECEIPT_UNVERIFIED"
    assert not report["records"][key].get("receipts")
    assert len(report["claims"]) == 2

    path.write_bytes(original_artifact)
    receipt.write_bytes(original_receipt)
    _, code, restored = launch(scope)
    assert code == 0 and restored["new_verified_engineering_repairs"] == 1, restored
    assert restored["claims"] == report["claims"]
    assert restored["records"][key]["receipts"][0]["token"] == token
    assert list(receipt.parent.glob("*.json")) == [receipt]


def test_quota_and_provider_refusal_settle_without_launch(scope):
    _, state, manifest = scope
    manifest["offline_quota"] = 0
    _, code, held = launch(scope)
    assert code == 3 and held["claims"] == {}
    assert held["next_task"]["status"] == "HELD_BY_QUOTA"
    assert sum(x["code"] == "OFFLINE_LAUNCH_QUOTA_EXHAUSTED" for x in held["blocked"].values()) == 2
    before = (state / v7.CHECKPOINT).read_bytes()
    assert launch(scope)[2]["claims"] == {} and (state / v7.CHECKPOINT).read_bytes() == before
    manifest["model_disposition"] = "PROVIDER_SAFETY_REFUSED"
    _, code, stopped = launch(scope)
    assert code == 4 and stopped["status"] == "PROVIDER_SAFETY_REFUSED" and stopped["claims"] == {}
    manifest["model_disposition"] = "OFFLINE_ONLY"
    assert launch(scope)[2]["status"] == "PROVIDER_SAFETY_REFUSED"


def test_wrong_head_and_handler_do_not_start_a_worker(scope):
    _, state, body = scope
    body["head"] = "f" * 40
    _, code, held = launch(scope)
    assert code == 2 and "checkout HEAD" in held["reason"] and not state.exists()
    plan = scope[0]
    write(plan, {"schema_version": 1, "project": "MicroGen_AI_Web", "tasks": [
        {"id": "malicious", "workstream": "engineering", "action": "shell",
         "params": {}, "depends_on": [], "authorized": True, "max_attempts": 1}
    ]})
    with pytest.raises(ValueError, match="Unsupported"):
        offline.execute(plan_path=plan, state_dir=state, repo_root=ROOT)
    assert not state.exists()


def test_competing_owner_cannot_dispatch(scope):
    with offline._exclusive(scope[1]):
        _, code, held = launch(scope)
        assert code == 2 and "already running" in held["reason"]
        assert not (scope[1] / v7.CHECKPOINT).exists()


def test_no_progress_cycle_is_parked_across_restarts(scope, monkeypatch):
    manifest, _, body = scope
    offline._atomic_json(manifest, body)
    execute = offline.execute

    def stalled(**args):
        return execute(**{**args, "max_dispatch": 0})

    monkeypatch.setattr(offline, "execute", stalled)
    report = v7.run(manifest, offline._sha(manifest))
    assert report["status"] == "EXACT_LANE_HOLDS"
    assert sum(x["code"] == "NO_PROGRESS_WORKER_CYCLE" for x in report["blocked"].values()) == 2
    _, code, resumed = launch(scope)
    assert code == 3 and resumed["claims"] == report["claims"]
    assert not list(scope[1].glob("w/*/x/results/*.json"))


def test_checkout_observer_rejects_an_actual_head_change(checkout, tmp_path):
    git(tmp_path, "init", "--initial-branch", checkout.branch)
    commit = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
              "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m")
    git(tmp_path, *commit, "Pinned original")
    fixture = v6.Checkout(tmp_path, git(tmp_path, "rev-parse", "HEAD"), checkout.owner_sid, checkout.branch)
    assert fixture.observe() == fixture.head
    git(tmp_path, *commit, "Changed HEAD")
    with pytest.raises(ValueError, match="checkout HEAD"):
        fixture.observe()


@pytest.mark.parametrize("fault", ["none", "relocated", "late_export", "unknown_send", "test", "reply", "forged"])
def test_v6_original_intake_with_source_derived_fixtures(scope, checkout, fault):
    from types import SimpleNamespace

    root = scope[0].parent
    parts = [root / name for name in ("c", "b", "a", "o")]
    for path in parts:
        path.mkdir()
    frontier = v6.Frontier(*parts)
    case = SimpleNamespace(frontier=frontier, checkout=checkout,
                           receipt=scheduler_receipt(frontier.acceptance))
    item = add_job(case)
    if fault == "forged":
        forged = scheduler_receipt(frontier.acceptance, forged=True)
        write(item.work, {**json.loads(item.work.read_bytes()),
                          "academic_receipt_sha256": offline._sha(forged)})
    if fault == "unknown_send":
        write(item.ledger, {**json.loads(item.ledger.read_bytes()),
                            "status": "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"})
    work_row = json.loads(item.work.read_bytes())
    pins = {"staged_work": offline._sha(item.work), "manifest": offline._sha(item.manifest),
            "one_send_ledger": offline._sha(item.ledger), "saved_reply": offline._sha(item.reply),
            "independent_test": offline._sha(item.independent), "git_base": item.job["base_sha"],
            "scheduler_receipt": work_row["academic_receipt_sha256"], "frontier_head": checkout.head}
    spec = {"scope": history.HISTORY_SCOPE,
            "roots": {k: str(getattr(frontier, k)) for k in ("control", "backlog", "acceptance", "originals")},
            "pins": {item.job["job_id"]: pins}}
    if fault in ("test", "reply"):
        getattr(item, "independent" if fault == "test" else fault).write_bytes(b"changed\n")
    if fault == "relocated":
        exported = frontier.originals / "owner_export"
        shutil.copytree(item.job["repo"], exported)
        pins["exported_repo"] = exported.name
        item.independent.write_bytes(b"changed original path\n")
    before = item.ledger.read_bytes()
    available, holds, overall = history.prepare(spec, checkout, scope[1])
    assert overall is None and item.ledger.read_bytes() == before
    if fault in ("none", "relocated", "late_export"):
        assert len(available) == 1 and not holds
        assert available[0][-1]["original_possible_sends"] == 1
        assert available[0][-1]["original_g3_send_budget"] == {"cap": 4, "reserved": 4}
        stale, stale_holds, _ = history.prepare(spec, replace(checkout, head="f" * 40), scope[1])
        assert not stale and "checkout HEAD" in stale_holds[item.job["job_id"]]["reason"]
        if fault == "relocated":
            scope[2]["historical"] = spec
            _, code, report = launch(scope)
            assert code == 0 and report["new_verified_receipts"] == 4, report
            assert report["new_verified_engineering_repairs"] == 2
            key = available[0][-1]["fingerprint"]
            assert report["records"][key]["status"] == "VERIFIED_ORIGINAL_PINS"
            assert report["claims"][key + ":independent_test_pin"]["sequence"] == 2
            assert report["claims"][key + ":quarantined_reply_pin"]["sequence"] == 4
            assert item.ledger.read_bytes() == before
        if fault == "late_export":
            _, code, original = launch(scope)
            assert code == 0 and original["new_verified_engineering_repairs"] == 2, original
            assert original["blocked"]["historical"]["code"] == history.ORIGINALS_REQUIRED
            scope[2]["historical"] = spec
            _, code, advanced = launch(scope)
            assert code == 0 and advanced["new_verified_receipts"] == 2, advanced
            assert advanced["new_verified_engineering_repairs"] == 0
            assert all(advanced["claims"][key] == claim for key, claim in original["claims"].items())
            key = available[0][-1]["fingerprint"]
            assert advanced["records"][key]["status"] == "VERIFIED_ORIGINAL_PINS"
            assert advanced["academic_acceptance"] == original["academic_acceptance"]
            assert item.ledger.read_bytes() == before
            scope[2]["historical"] = None
            _, code, held = launch(scope)
            assert code == 3 and held["blocked"]["historical"]["code"] == "HISTORICAL_APPROVAL_CHANGED", held
            assert held["claims"] == advanced["claims"]
            scope[2]["historical"] = spec
            _, code, reconciled = launch(scope)
            assert code == 3 and reconciled["new_verified_receipts"] == 0, reconciled
            assert reconciled["claims"] == advanced["claims"]
    else:
        assert not available and item.job["job_id"] in holds
        if fault == "unknown_send":
            scope[2]["historical"] = spec
            _, code, report = launch(scope)
            assert code == 0 and report["new_verified_engineering_repairs"] == 2, report
            assert report["blocked"][item.job["job_id"]]["code"] == "ORIGINAL_SEND_OUTCOME_UNKNOWN"
            assert item.ledger.read_bytes() == before
