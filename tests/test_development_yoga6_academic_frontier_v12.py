"""Windows witness for V12's selector-to-original-evidence execution path."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import json
import os
import sqlite3
import subprocess
import sys
import threading

import pytest

from selenium_pipeline import acceptance_completion_scheduler_v1 as scheduler
from selenium_pipeline import development_academic_handoff_v6 as handoff
from selenium_pipeline import development_yoga6_academic_frontier_v12 as bridge
from selenium_pipeline import development_yoga6_next_task_v1 as selector
from selenium_pipeline import development_zeno_governor_v1 as governor
from selenium_pipeline.development_universal_integration_contract_v1 import AGENT, POLICY, DOCUMENT
from selenium_pipeline.development_zeno_live_code_v1 import read_live_dispatch
from test_development_academic_handoff_v6 import add_job, git, scheduler_receipt
from test_development_acceptance_frontier_v1 import receipt, sha, write, write_receipt


ROOT = Path(__file__).resolve().parents[1]
BRANCH = "work/yoga6-outcome-longhorizon-v12"


@pytest.fixture
def case(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows owner and worker witness")
    import socket
    monkeypatch.setattr(socket, "gethostname", lambda: "YOGA6")
    monkeypatch.setattr(handoff, "windows_sid", lambda: selector.SID)
    repo = tmp_path / "r"
    repo.mkdir()
    remote = tmp_path / "remote"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(repo, "init", "-b", BRANCH)
    git(repo, "config", "user.name", "Windows QA")
    git(repo, "config", "user.email", "qa@example.invalid")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "remote", "add", "github", str(remote))
    from tests.hp_ci_fixture_support_v1 import contract_fixture_paths
    for name in (*contract_fixture_paths(), "selenium_pipeline/__init__.py",
                 "selenium_pipeline/development_continuity_executor_v71.py",
                 "selenium_pipeline/development_continuity_recovery_registry_v71.json"):
        file = repo / name
        file.parent.mkdir(exist_ok=True)
        file.write_bytes((ROOT / name).read_bytes())
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf8")
    owner_root = tmp_path / "o"
    owner_root.mkdir()
    owner = owner_root / "automatic_continuation_v1.json"
    write(owner, {"launches": 13, "last": {"state": "HELD", "note":
          "Transport timeout has no preserved source requiring repair"}})
    ledger = owner_root / "reviewed_next_task_v1" / selector.LEDGER
    ledger.parent.mkdir()
    export = owner_root / bridge.EXPORT
    original = handoff.Frontier(export / "control", export / "backlog",
                                export / scheduler.ROOT, export / "originals")
    for path in original.roots():
        path.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(repo=repo, root=owner_root, owner=owner, ledger=ledger,
                           frontier=original, state=owner_root / bridge.STATE)


def publish(case):
    git(case.repo, "add", ".")
    git(case.repo, "-c", "commit.gpgsign=false", "commit", "-m", "Fixture review")
    git(case.repo, "push", "github", "HEAD:refs/heads/main")
    case.checkout = bridge.ProtectedCheckout(case.repo, git(case.repo, "rev-parse", "HEAD"),
                                             selector.SID, BRANCH)


def exhaust(case):
    def unexpected(*args):
        pytest.fail("Exhausted selector reached an external effect")

    with closing(sqlite3.connect(case.ledger)) as db:
        terminal = selector.select_and_dispatch(
            ledger=selector.DispatchLedger(db), main=case.checkout.head, parent="b" * 40,
            catalog={}, approvals={}, settlements={}, pin=unexpected, recheck=unexpected,
            qa=unexpected, budget=unexpected, review=unexpected, claim=unexpected,
            prepare=unexpected, launch=unexpected, observe_claim=unexpected,
            automatic=SimpleNamespace(select=lambda *_args, **_kwargs: None))
    assert terminal["status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
    return read_live_dispatch(case.root, case.checkout.head)


def cycle(case, *, preflight=False, academic=True):
    reconciler = None
    if academic:
        def reconciler(*, repo, owner_root, head, dispatch):
            assert (repo, owner_root, head) == (case.repo, case.root, case.checkout.head)
            return bridge.reconcile(checkout=case.checkout, owner_root=owner_root, dispatch=dispatch)
    return governor.owner_observation(state_dir=case.root, owner_ledger=case.owner, repo=case.repo,
                                      preflight=preflight, reconcile_academic=reconciler)


def approve(case, acceptance, item=None):
    historical = None
    if item is not None:
        ident = item.job["job_id"]
        historical = {"scope": bridge.history.HISTORY_SCOPE,
                      "roots": {name: str(getattr(case.frontier, name))
                                for name in ("control", "backlog", "acceptance", "originals")},
                      "pins": {ident: {
                          "staged_work": sha(item.work.read_bytes()),
                          "manifest": sha(item.manifest.read_bytes()),
                          "one_send_ledger": sha(item.ledger.read_bytes()),
                          "saved_reply": sha(item.reply.read_bytes()),
                          "independent_test": sha(item.independent.read_bytes()),
                          "scheduler_receipt": sha(acceptance.read_bytes()),
                          "git_base": item.job["base_sha"], "frontier_head": case.checkout.head,
                      }}}
    write(case.repo / bridge.APPROVAL, {"schema_version": 1,
          "receipt": {"filename": acceptance.name, "sha256": sha(acceptance.read_bytes())},
          "historical": historical})
    publish(case)
    return exhaust(case)


def test_selector_checkpoint_precedes_governor_and_supersedes_legacy_hold(case):
    publish(case)
    original = case.owner.read_bytes()
    with closing(sqlite3.connect(case.ledger)) as db:
        selector.DispatchLedger(db).checkpoint(selector.outcome("HELD", main_sha="a" * 40))
    for _ in range(3):
        assert cycle(case, academic=False)["status"] == "WAIT_CURRENT_MAIN_DISPATCH_CHECKPOINT"
    assert cycle(case, preflight=True, academic=False)["status"] == "OWNER_GOVERNOR_PREFLIGHT_VERIFIED"
    exhaust(case)
    observed = cycle(case)
    assert observed["status"] == bridge.WAIT
    assert observed["root_cause_work_item"] is None
    assert observed["engineering_code_status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
    assert observed["academic_continuation"]["approval_dependency"] == bridge.APPROVAL
    assert not observed["progress_verified"] and not observed["engineering_progress_verified"]
    assert case.owner.read_bytes() == original
    assert not (case.root / "development_root_cause_work_v1").exists()


def test_repeat_terminal_receipt_moves_tip_without_rewriting_history(case):
    publish(case)
    first = exhaust(case)
    with closing(sqlite3.connect(case.ledger)) as db:
        selector.DispatchLedger(db).checkpoint(selector.outcome("HELD", main_sha=case.checkout.head))
    assert read_live_dispatch(case.root, case.checkout.head)["status"] == "HELD"
    assert exhaust(case) == first
    with closing(sqlite3.connect(case.ledger)) as db:
        assert db.execute("SELECT count(*) FROM checkpoints").fetchone() == (2,)


@pytest.mark.parametrize("cycle_exit", [0, 2])
def test_native_powershell_calls_evidence_controller_under_existing_capture(tmp_path, cycle_exit):
    script = (ROOT / "scripts/Run-Yoga6V12AutonomousController.ps1").read_text("utf8")
    block = script.split("# BEGIN_V12_EVIDENCE_CYCLE\n")[1].split("# END_V12_EVIDENCE_CYCLE")[0]
    log = tmp_path / "native.log"
    prefix = rf"""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$log='{log.as_posix()}'
$python='fixture-python'
function Invoke-MicroGenNativeCapture {{
  param([scriptblock]$Call)
  if($Call.ToString() -cnotmatch ' -B -m selenium_pipeline\.development_yoga6_controller_v12 '){{throw 'WRONG_ENTRYPOINT'}}
  return [pscustomobject]@{{Lines=@('fixture evidence graph');Exit={cycle_exit}}}
}}
"""
    entry = tmp_path / "cycle.ps1"
    entry.write_text(prefix + block, encoding="utf8")
    run = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                          "Bypass", "-File", str(entry)], capture_output=True, text=True, timeout=30)
    assert run.returncode == cycle_exit, (run.stdout, run.stderr)
    assert "fixture evidence graph" in run.stdout
    assert log.read_text(encoding="utf-8-sig").strip() == f"EVIDENCE_CYCLE rc={cycle_exit} fixture evidence graph"


@pytest.mark.parametrize("fault", ["missing", "malformed", "forged_gate", "wrong_pin"])
def test_missing_or_changed_original_receipt_fails_closed(case, fault):
    pinned = scheduler_receipt(case.frontier.acceptance, forged=fault == "forged_gate")
    approve(case, pinned)
    if fault == "missing":
        pinned.unlink()
    elif fault in {"malformed", "wrong_pin"}:
        if fault == "wrong_pin":
            write(case.repo / bridge.APPROVAL, {"schema_version": 1, "receipt": {
                "filename": pinned.name, "sha256": "b" * 64}, "historical": None})
            publish(case)
            exhaust(case)
        else:
            pinned.write_bytes(b"{ malformed")
    result = cycle(case)
    assert result["status"] == bridge.WAIT and not result["progress_verified"]
    hold = result["academic_continuation"]
    assert hold["reason"] == "ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED"
    assert hold["next_gate"]["status"] == "ORIGINAL_EVIDENCE_UNVERIFIED"
    assert len(hold["remaining_gates"]) == 8
    assert not (case.state / "work").exists()
    assert not (case.state / "academic_progress_watch_v1.json").exists()


def test_unchanged_receipt_and_next_academic_dependencies(case):
    first = scheduler_receipt(case.frontier.acceptance)
    approve(case, first)
    for index in range(3):
        observed = cycle(case)
        row = observed["academic_continuation"]
        assert not observed["progress_verified"] and row["unchanged_evidence_cycles"] == index
        assert row["next_gate"]["gate_id"] == "G2_INDEPENDENT_SOURCE_AI"
        assert row["stall_escalation"] is (index >= 2)
        g3 = next(gate for gate in row["remaining_gates"] if gate["gate_id"] == "G3_INDEPENDENT_SCIENCE")
        assert g3["status"] == "BLOCKED_EXHAUSTED_ORIGINAL_MODEL_SEND_CAP"
        assert "G3_ORIGINAL_VIDEO_PAGE_TECHNICAL" not in [g["gate_id"] for g in row["remaining_gates"]]

    accepted = receipt()
    accepted["actions"]["G2_SOURCE"]["total_two_pass_AI_agreements"] = 85
    accepted["actions"]["G3_MEDIA"] = {"source_video_pages_pixel_witnessed": 8}
    accepted["acceptance_gates"] = scheduler._gate_matrix(accepted["actions"])
    accepted["academically_accepted_gates"] = 1
    # An unapproved file, even if schema-valid, cannot change the high water.
    second = write_receipt(case.frontier.acceptance, accepted)
    assert not cycle(case)["progress_verified"]
    approve(case, second)
    observed = cycle(case)
    assert observed["progress_verified"] and observed["high_water"]["g2_two_pass_agreements"] == 85
    assert observed["academic_continuation"]["next_gate"]["gate_id"] == "G2_INDEPENDENT_ACOUSTIC_QA"


def test_evidence_driven_restart_keeps_academic_and_governor_counters_stable(case):
    pinned = scheduler_receipt(case.frontier.acceptance)
    approve(case, pinned)

    def reconcile(**inputs):
        return bridge.reconcile(checkout=case.checkout, owner_root=case.root,
                                dispatch=inputs["dispatch"], count_unchanged=False)

    for _ in range(3):
        observed = governor.owner_observation(state_dir=case.root, owner_ledger=case.owner,
                                              repo=case.repo, reconcile_academic=reconcile,
                                              evidence_driven=True)
        assert observed["academic_nonprogress_cycles"] == 0
        assert observed["root_cause_work_item"] is None
        assert observed["academic_continuation"]["unchanged_evidence_cycles"] == 0
        assert observed["academic_continuation"]["stall_escalation"] is False


def original_case(case):
    publish(case)
    case.receipt = scheduler_receipt(case.frontier.acceptance)
    item = add_job(case)
    dispatch = approve(case, case.receipt, item)
    return item, dispatch


def test_original_quarantine_dispatches_real_offline_workers_once_after_fault(case, monkeypatch, tmp_path):
    item, _ = original_case(case)
    from selenium_pipeline.development_yoga6_controller_v12 import new_original_evidence

    before = bridge.observe_inputs(case.checkout, case.root)
    original_bytes = [p.read_bytes() for p in (item.work, item.manifest, item.ledger, item.reply, item.independent)]
    execute = bridge.offline.execute
    child_reports = []

    def interrupted_after_worker(**kwargs):
        report = execute(**kwargs)
        child_reports.append(report)
        if len(child_reports) == 1:
            raise OSError("fault after executor receipt, before source dispatch checkpoint")
        return report

    monkeypatch.setattr(bridge.offline, "execute", interrupted_after_worker)
    interrupted = cycle(case)["academic_continuation"]
    assert interrupted["reason"] == "ORIGINAL_SOURCE_FORWARDING_HELD"
    after_fault = bridge.observe_inputs(case.checkout, case.root)
    assert new_original_evidence(before, after_fault)
    assert any(row["allowed_next_event"] == "RECONCILE_ORIGINAL_LOCAL_WORKER_RESULT" for row in after_fault[1])
    assert not new_original_evidence(after_fault, bridge.observe_inputs(case.checkout, case.root))
    observed = cycle(case)
    work = observed["academic_continuation"]
    assert work["original_source_status"] == "VERIFIED_OFFLINE_INTEGRITY", work
    assert work["original_source_dependency"]["code"] == "INDEPENDENT_RED_GREEN_HANDLER_REQUIRED"
    proofs = work["verified_offline_worker_receipts"]
    assert len({proof["token"] for proof in proofs}) == 2
    assert all(proof["pid"] > 0 for proof in proofs)
    assert [proof["evidence"]["sha256"] for proof in proofs] == [sha(original_bytes[4]), sha(original_bytes[3])]
    assert all(sha(Path(proof["receipt"]).read_bytes()) == proof["receipt_sha256"] for proof in proofs)
    assert observed["progress_verified"] is False and work["provider_sends"] == work["paid_api_requests"] == 0
    count = len(child_reports)
    after = cycle(case)["academic_continuation"]
    assert after["verified_offline_worker_receipts"] == proofs
    assert after["new_verified_offline_worker_receipts"] == 0 and len(child_reports) == count
    assert [p.read_bytes() for p in (item.work, item.manifest, item.ledger, item.reply, item.independent)] == original_bytes

    env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    env.pop("PYTHONPATH", None)
    qa = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                         "--basetemp", str(tmp_path / "red"), item.job["test"],
                         "-k", "wrong_caption_on_second_slide or exact_source_figure_list"],
                        cwd=item.job["repo"], env=env, capture_output=True, text=True, timeout=60)
    assert qa.returncode == 1 and "assert [] == [2]" in qa.stdout and "1 passed" in qa.stdout
    green = tmp_path / "g"
    for name, data in ((item.job["target"], item.green), (item.job["test"], original_bytes[4]),
                       ("selenium_pipeline/__init__.py", b"")):
        target = green / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    control = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                              "--basetemp", str(tmp_path / "green"), item.job["test"]],
                             cwd=green, env=env, capture_output=True, text=True, timeout=60)
    assert control.returncode == 0 and "8 passed" in control.stdout


def test_original_test_mutation_and_uncertain_send_hold_before_worker(case):
    item, _ = original_case(case)
    original_test = item.independent.read_bytes()
    item.independent.write_bytes(b"def test_changed(): pass\n")
    _, dependencies, missing = bridge.observe_inputs(case.checkout, case.root)
    independent = next(row for row in dependencies if row["source_artifact"] == str(item.independent))
    assert missing is None and independent["expected_sha256"] == sha(original_test)
    assert independent["observed_sha256"] == sha(item.independent.read_bytes())
    result = cycle(case)["academic_continuation"]
    assert result["reason"] == "NO_ELIGIBLE_ORIGINAL_QUARANTINED_SOURCE_JOB"
    assert result["original_source_holds"][item.job["job_id"]]["code"] == "ORIGINAL_EVIDENCE_UNVERIFIED"
    assert not (case.state / "work").exists()
    journal = json.loads(item.ledger.read_bytes())
    write(item.ledger, {**journal, "status": "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"})
    item.independent.write_bytes(original_test)
    assert cycle(case)["academic_continuation"]["reason"] == "NO_ELIGIBLE_ORIGINAL_QUARANTINED_SOURCE_JOB"
    assert not (case.state / "work").exists()


def test_competing_owner_cannot_start_an_offline_worker(case, monkeypatch):
    _, dispatch = original_case(case)
    entered, release = threading.Event(), threading.Event()
    execute = bridge.offline.execute

    def blocked(**kwargs):
        entered.set()
        assert release.wait(timeout=60)
        return execute(**kwargs)

    monkeypatch.setattr(bridge.offline, "execute", blocked)

    def reconcile():
        return bridge.reconcile(checkout=case.checkout, owner_root=case.root, dispatch=dispatch)[0]

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(reconcile)
        try:
            assert entered.wait(timeout=60)
            second = pool.submit(reconcile).result(timeout=60)
            assert second["reason"] == "ORIGINAL_ACCEPTANCE_EVIDENCE_UNVERIFIED"
            assert "already running" in second["evidence_error"]
        finally:
            release.set()
        result = first.result(timeout=60)
    assert result["new_verified_offline_worker_receipts"] == 2, result
