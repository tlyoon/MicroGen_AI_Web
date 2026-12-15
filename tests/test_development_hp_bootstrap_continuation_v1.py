"""Native HP bootstrap fixtures; remote integration/consent are explicit mocks."""
import copy
import json
from pathlib import Path
import sys

import pytest

from tests.test_development_hp_independent_qa_v1 import lane, rebind, run
from tests.test_development_conditional_codex_supervisor_v1 import snapshot, task, repair, A
from selenium_pipeline import development_hp_bootstrap_continuation_v1 as bootstrap
from selenium_pipeline import development_hp_bounded_launcher_v1 as launcher
from selenium_pipeline import development_hp_pytest_evidence_v1 as evidence
from selenium_pipeline import development_hp_independent_qa_v1 as qa
from selenium_pipeline import development_hp_qa_process_v1 as proc
from selenium_pipeline.development_five_gates_v1 import ContinuityHold

ROOT = Path(__file__).resolve().parents[1]


def subtest_source(mode="pass"):
    body = {"pass": "assert i >= 0", "fail": "assert i != 1", "skip": "pytest.skip('fixture skip') if i == 1 else None",
            "xfail": "pytest.xfail('fixture xfail') if i == 1 else None"}[mode]
    return "import pytest\nimport unittest\nclass TestIncident(unittest.TestCase):\n" + "".join(
        "    def test_" + str(n) + "(self):\n        for i in range(" + str(count) + "):\n"
        "            with self.subTest(i=i):\n                " + body + "\n"
        for n, count in enumerate((6, 2, 8)))


def native_report(lane, source):
    args, test, _ = lane
    test.write_text(source, encoding="utf8")
    rebind(lane)
    value = run(lane)
    job = args["state_root"] / args["task"]
    return value, proc.read_record(job / "attempt-1-test-report.json"), job


def test_original_subtest_incident_requires_new_typed_native_qa(lane):
    old = json.loads((ROOT / "tests/fixtures/hp_independent_qa_20261212/subtest_incident.json").read_bytes())
    assert (old["primary"], old["subtests"], old["aggregate_executed"]) == (483, 16, 499)
    assert old["original_status"] == "HELD" and old["retroactive_acceptance"] is False
    value, report, job = native_report(lane, subtest_source())
    assert value["status"] == "PASSED", value
    assert evidence.validate(report) == {"primary": 3, "subtests": 16}
    assert len(report["executed"]) == len(report["passed"]) == 3
    process = qa.verify_process(job / "attempt-1")
    assert process["start"]["pid"] > 0 and process["terminal"]["terminal"]["exit_code"] == 0
    assert not value["independent_acceptance"]


@pytest.mark.parametrize("mode", ["fail", "skip", "xfail"])
def test_real_subtest_nonpass_never_accepted(lane, mode):
    value, report, _ = native_report(lane, subtest_source(mode))
    assert value["status"] == "HELD"
    assert report[{"fail": "failed", "skip": "skipped", "xfail": "xfailed"}[mode]]


def test_real_identical_subtest_contexts_are_events_not_set_deduplication(lane):
    value, report, _ = native_report(lane, "import unittest\nclass TestRepeat(unittest.TestCase):\n"
        "    def test_repeat(self):\n        for _ in range(3):\n            with self.subTest(i=1):\n                assert True\n")
    assert value["status"] == "PASSED", value
    assert evidence.validate(report)["subtests"] == 3


@pytest.mark.parametrize("fault", ["duplicate_parent", "missing_setup", "missing_call", "missing_teardown",
                                   "extra_primary", "extra_subtest", "duplicate_subtest", "unknown_kind", "runtime", "session", "exit"])
def test_real_transcript_tamper_is_never_accepted(lane, fault):
    value, report, _ = native_report(lane, subtest_source())
    assert value["status"] == "PASSED", value
    changed = copy.deepcopy(report)
    events = changed["events"]
    call = next(e for e in events if e["kind"] == "primary" and e["when"] == "call")
    if fault == "duplicate_parent":
        events.insert(events.index(call) + 1, copy.deepcopy(call))
    elif fault.startswith("missing_"):
        events.remove(next(e for e in events if e["kind"] == "primary" and e["when"] == fault[8:]))
    elif fault == "extra_primary":
        events.append(dict(call, nodeid="fabricated.py::test_extra"))
    elif fault in ("extra_subtest", "duplicate_subtest"):
        sub = copy.deepcopy(next(e for e in events if e["kind"] == "subtest"))
        events.insert(events.index(call) + (1 if fault == "extra_subtest" else 0), sub)
    elif fault == "unknown_kind":
        call["kind"] = "made_up"
    elif fault == "runtime":
        changed["runtime"] = {**evidence.RUNTIME, "version": "future"}
    elif fault == "session":
        changed["session_started"] = False
    else:
        changed["exit_code"] = 1
    for i, event in enumerate(events):
        event["sequence"] = i
    assert qa.classify(0, b"all passed", b"", changed) == "HOLD_INCOMPLETE_TEST_EVIDENCE"


def test_real_duplicate_hook_event_fails_closed(lane):
    args, _, _ = lane
    (args["repo"] / "tests/conftest.py").write_text(
        "def pytest_configure(config):\n    global collector\n"
        "    collector = next(p for p in config.pluginmanager.get_plugins() if type(p).__name__ == 'Reports')\n"
        "def pytest_runtest_logreport(report):\n"
        "    if type(report).__name__ == 'SubtestReport':\n        collector.pytest_runtest_logreport(report)\n", encoding="utf8")
    value, report, _ = native_report(lane, subtest_source())
    assert value["status"] == "HELD"
    assert "DUPLICATE_ORIGINAL_REPORT_OBJECT" in report["errors"]


class LaunchPorts:
    mock_effects = True
    def __init__(self, root):
        self.root, self.effects, self.saved = root, [], None
        self.fault, self.worker, self.main = None, "ABSENT", A
    def current_main(self): return self.main
    def worker_state(self): return self.worker
    def entitlement(self, t):
        return dict(source_main_sha=A, owner_pc="HP", task_id=t["task_id"], revoked=False,
                    current_identity_verified=True, allowed_purpose=t["purpose"])
    def verify_entitlement(self, c, t): return self.fault != "unauthorized"
    def usage(self, c): return dict(limit=1, used=1 if self.fault == "budget" else 0, original_sha256="f" * 64)
    def verify_usage(self, u, c): return True
    def reserve_usage(self, *args):
        self.effects.append("usage")
        return {"mock_effects": True}
    def verify_reservation(self, *args): return True
    def claim(self, t, key):
        self.effects.append("claim")
        if self.fault == "claim": raise TimeoutError("original claim uncertain")
        return dict(status="REMOTE_TASK_CLAIM_VERIFIED", main_sha=A, ref="refs/heads/microgen-task-claims/"+t["task_id"])
    def verify_claim(self, *args): return True
    def launch(self, t, key):
        self.effects.append("launch")
        folder = self.root / "worker"
        folder.mkdir()
        proc.execute([sys.executable, "-I", "-B", "-c", "print('fixture engineering worker terminal')"],
                     cwd=self.root, folder=folder, independent=False)
        self.saved = dict(task=t, claim_verified=True, process_folder=str(folder), mock_effects=True)
        if self.fault == "ack": raise TimeoutError("lost acknowledgment after actual terminal")
    def original(self, *args):
        if self.saved is None: raise ContinuityHold("ORIGINAL_EFFECT_UNCERTAIN_NO_REPLAY")
        return self.saved
    def verify_original(self, original): return original is self.saved


def test_bounded_launcher_healthy_96_checks_no_capability_or_provider_calls(tmp_path):
    ports = LaunchPorts(tmp_path)
    ports.entitlement = lambda *_: pytest.fail("healthy tick must not touch entitlement/provider")
    runner = launcher.BoundedLauncher(tmp_path, ports)
    for _ in range(96):
        out = runner.run(snapshot(worker_state="ACTIVE", creative_task=task()))
        assert out["action"] == "WAIT" and out["provider_calls"] == 0
    assert ports.effects == []


@pytest.mark.parametrize("fault", ["unauthorized", "budget", "claim", "ack", "stale", "active"])
def test_launcher_faults_and_restart_never_replay(tmp_path, fault):
    ports = LaunchPorts(tmp_path)
    ports.fault = fault
    if fault == "stale": ports.main = "b" * 40
    if fault == "active": ports.worker = "UNKNOWN"
    runner = launcher.BoundedLauncher(tmp_path, ports)
    facts = snapshot(creative_task=task())
    with pytest.raises((ValueError, OSError)):
        runner.run(facts)
    before = ports.effects[:]
    if fault == "ack":
        assert runner.run(facts)["actual_start"]["pid"] > 0
    elif fault == "claim":
        with pytest.raises(ContinuityHold, match="UNCERTAIN"):
            runner.run(facts)
    assert ports.effects == before


def test_launcher_local_repair_precedes_creative_entitlement(tmp_path):
    ports = LaunchPorts(tmp_path)
    ports.entitlement = lambda *_: pytest.fail("repair is first")
    out = launcher.BoundedLauncher(tmp_path, ports).run(snapshot(creative_task=task(), registered_repair=repair()))
    assert out["action"] == "REPAIR" and ports.effects == []


def test_unknown_original_claim_blocks_a_different_task_too(tmp_path):
    ports = LaunchPorts(tmp_path)
    ports.fault = "claim"
    runner = launcher.BoundedLauncher(tmp_path, ports)
    with pytest.raises(TimeoutError):
        runner.run(snapshot(creative_task=task()))
    before = ports.effects[:]
    with pytest.raises(ContinuityHold, match="UNCERTAIN"):
        runner.run(snapshot(creative_task=task(task_id="hp-next-different-task")))
    assert ports.effects == before


@pytest.mark.parametrize("status", ["pending", "failed"])
def test_native_bootstrap_classifies_original_ci_without_poll_or_merge(tmp_path, monkeypatch, status):
    from selenium_pipeline import development_ci_gated_merge_v1 as ci
    ports = bootstrap.CandidatePorts(tmp_path, {}, {}, pr=999)
    ports.pull = {"head": {"sha": A}, "merged": False}
    def held(**kwargs): raise ValueError("original exact CI held")
    monkeypatch.setattr(ci, "inspect", held)
    ports.fetch = lambda _: {"workflow_runs": [] if status == "pending" else [
        dict(workflow_id=1, id=2, run_attempt=1, status="completed", conclusion="failure")]}
    out = ports.step("EXACT_CI")
    assert out["state"] == ("PENDING_CI" if status == "pending" else "ENGINEERING_DEFECT")


def test_native_bootstrap_rejects_author_receipt_as_independent(lane, monkeypatch):
    value, _, _ = native_report(lane, subtest_source())
    args, _, _ = lane
    monkeypatch.setattr(qa, "verify_claim", lambda *_: {"mock_effects": True})
    ports = bootstrap.CandidatePorts(args["repo"], args, args["source_reader"](args["repo"])[0])
    with pytest.raises(ContinuityHold, match="ORIGINAL_INDEPENDENT_QA_REQUIRED"):
        ports.step("INDEPENDENT_QA")


class FixtureBootstrapPorts:
    mock_effects = True
    def __init__(self, lane, root):
        self.lane, self.root, self.calls = lane, root, []
        self.hold, self.qa_result, self.dispatch = None, None, None
        self.launch_root = root / "launcher"
        self.launch_root.mkdir()
        self.launch_ports = LaunchPorts(self.launch_root)
    def step(self, stage):
        self.calls.append(stage)
        if self.hold and self.hold[0] == stage:
            return bootstrap.result(self.hold[1], "EXPLICIT_FIXTURE_FAULT")
        if stage == "INDEPENDENT_QA":
            self.qa_result = run(self.lane)
            assert self.qa_result["status"] == "PASSED", self.qa_result
        if stage == "ACTIVATION":
            from tests.test_development_portable_scheduler_v1 import context, absent, FakeScheduler, FixturePorts, T, SID
            from selenium_pipeline import development_portable_scheduler_v1 as scheduler
            if not hasattr(self, "activation"):
                owner = context.__wrapped__()
                owner["source"]["windowless_sha256"] = "9" * 64
                action = scheduler.action_for(owner, "3" * 64)
                plan = scheduler.make_plan(owner, absent(), scheduler.compile_recurring_xml(SID, action, T),
                                           created=T, deadline=T+120*scheduler.SECOND, nonce="3"*64)
                folder = self.root / "scheduler"
                folder.mkdir()
                journal = scheduler.Journal(folder)
                journal.write("plan", plan)
                self.activation = scheduler.Activation(plan, FakeScheduler(plan), journal, FixturePorts(owner), clock=lambda: T+1)
                for operation in ("register_disabled", "enable", "start"):
                    self.activation.execute(operation)
            assert "PT15M" in self.activation.plan["disabled_xml"]
            self.activation.verified("start")
        if stage == "PERIODIC_WITNESS":
            runner = launcher.BoundedLauncher(self.launch_root, self.launch_ports)
            for _ in range(96):
                assert runner.run(snapshot(worker_state="ACTIVE"))["provider_calls"] == 0
        if stage == "DISTINCT_DISPATCH":
            self.dispatch = launcher.BoundedLauncher(self.launch_root, self.launch_ports).run(snapshot(creative_task=task()))
            assert self.dispatch["mock_effects"] and self.dispatch["actual_start"]["pid"] > 0
        return bootstrap.result("VERIFIED", "AUTHOR_FIXTURE_ONLY", mock_effects=True)


def test_preinstall_bootstrap_finishes_qa_protected_transition_and_conditional_dispatch_fixture(lane, tmp_path):
    value, report, _ = native_report(lane, subtest_source())
    ports = FixtureBootstrapPorts(lane, tmp_path)
    result = bootstrap.Bootstrap(tmp_path, ports, dict(task="fixture-bootstrap")).run()
    assert result["cycle_closed"] and result["source_integration_ready"] and result["mock_effects"]
    assert not result["independent_approval"] and ports.calls == list(bootstrap.STAGES)
    assert ports.dispatch["terminal_sha256"] and value["status"] == "PASSED"
    assert bootstrap.Bootstrap(tmp_path, ports, dict(task="fixture-bootstrap")).run()["cycle_closed"]
    assert ports.launch_ports.effects == ["usage", "claim", "launch"]


@pytest.mark.parametrize("stage,state", [("INDEPENDENT_QA", "ENGINEERING_DEFECT"), ("PR_REVIEW", "MISSING_PERMISSION"),
    ("EXACT_CI", "PENDING_CI"), ("PROTECTED_MERGE", "UNCERTAIN_EFFECT"), ("OWNER_PREPARATION", "MISSING_PERMISSION"),
    ("ACTIVATION", "MISSING_PERMISSION"), ("PERIODIC_WITNESS", "UNCERTAIN_EFFECT")])
def test_bootstrap_finite_restart_rechecks_source_and_separates_stage_holds(lane, tmp_path, stage, state):
    ports = FixtureBootstrapPorts(lane, tmp_path)
    ports.hold = (stage, state)
    engine = bootstrap.Bootstrap(tmp_path, ports, dict(task="fixture-bootstrap"))
    first = engine.run()
    assert first["state"] == state and not first["cycle_closed"]
    assert first["source_integration_ready"] == (bootstrap.STAGES.index(stage) > 2)
    count = len(ports.calls)
    second = engine.run()
    assert second == first and ports.calls[count] == "SOURCE"
    assert len(ports.calls) <= 2 * len(bootstrap.STAGES)


def test_owner_preparation_preserves_expiry_and_disabled_capability(tmp_path):
    value = bootstrap.owner_preparation(dict(machine="HP", profile="C:/Users/FixtureOwner"), {})
    assert value["preparation_only"] and not value["codex_enabled"] and not value["permission_changes_authorized"]
    assert value["enrollment_policy"] == "EXISTING_SIGNED_TWO_HOUR_GRANT_UNMODIFIED"
    assert launcher.capability_status()["actual_usage_allowance"] is None


def test_nested_integration_stage_preserves_real_hold_and_restart(tmp_path):
    class Ports:
        mock_effects = True
        def __init__(self):
            self.calls = []
        def step(self, stage):
            self.calls.append(stage)
            if stage == "PROMOTE_TESTED_SOURCE":
                return {"state": "MISSING_PERMISSION", "reason": "EXTERNAL_CONTROLLER_EXACT_SOURCE_REVIEW_REQUIRED",
                        "stage": "SOURCE_REVIEW", "blocked_stage": "SOURCE_REVIEW",
                        "candidate_sha256": "a" * 64, "source_milestone_only": True}
            return bootstrap.result("VERIFIED", "FIXTURE_READBACK")
    ports = Ports()
    engine = bootstrap.Bootstrap(tmp_path, ports, {"task": "nested-stage-regression"})
    a = engine.run()
    b = engine.run()
    assert a == b
    assert a["next_stage"] == "PROMOTE_TESTED_SOURCE"
    assert a["rows"][-1]["integration_stage"] == "SOURCE_REVIEW"
    assert a["rows"][-1]["blocked_stage"] == "SOURCE_REVIEW"
    assert a["state"] == "MISSING_PERMISSION"
    assert a["source_integration_ready"] and not a["protected_integrated"] and not a["cycle_closed"]
    assert ports.calls == ["SOURCE", "INDEPENDENT_QA", "INTEGRATION_READY", "PROMOTE_TESTED_SOURCE"] * 2


@pytest.mark.parametrize("bad", [{"stage": "UNKNOWN", "blocked_stage": "UNKNOWN"},
                                 {"stage": "SOURCE_REVIEW", "blocked_stage": "EXACT_CI"},
                                 {"stage": "SOURCE_REVIEW", "blocked_stage": "SOURCE_REVIEW", "integration_stage": "EXACT_CI"}])
def test_nested_integration_stage_malformed_result_fails_closed(tmp_path, bad):
    class Ports:
        mock_effects = True
        def step(self, stage):
            if stage == "PROMOTE_TESTED_SOURCE":
                return dict(state="VERIFIED", reason="FIXTURE", **bad)
            return bootstrap.result("VERIFIED", "FIXTURE")
    value = bootstrap.Bootstrap(tmp_path, Ports(), {"task": "bad-nested-stage"}).run()
    assert value["state"] == "UNCERTAIN_EFFECT"
    assert value["rows"][-1]["reason"] == "HP_BOOTSTRAP_NESTED_STAGE_RECEIPT_INVALID"
    assert not value["protected_integrated"] and not value["cycle_closed"]
