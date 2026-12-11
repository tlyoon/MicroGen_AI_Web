"""Windows QA for the plan and process-backed Zenbook supervisor adapter."""
from copy import deepcopy
import os
import subprocess
import sys

import pytest

from selenium_pipeline import development_zenbook_native_supervisor_v1 as native
from selenium_pipeline import development_zenbook_postworker_v1 as post
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.development_yoga6_next_task_v1 import encode, sha
from tests.test_development_zenbook_postworker_v1 import (
    CRASH_HARNESS, ENTRYPOINT, Fixture, HISTORICAL_BASE, OWNER, ROOT, environment,
)


BASE = "fc1c017c5cf89b4e955077549f157f51326cc893"
TREE = "7d3b5d99889662d1b34acf100ba47e5c48a4f082"
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows native enrollment and process receipts")
ROUTE = "zenbook-native-supervisor"


def run_cli(args, *, crash=None):
    prefix = ["-m", ENTRYPOINT] if crash is None else ["-c", CRASH_HARNESS, crash, ENTRYPOINT]
    env = environment()
    for key in ("PYTHONPATH", "PYTHONUSERBASE"):
        if key in os.environ:
            env[key] = os.environ[key]
    return subprocess.run([sys.executable, "-B", *prefix, ROUTE, *args], cwd=ROOT, env=env,
                          capture_output=True, timeout=25)


def read(fixture, bundle, *, qa=None, successor=None, base=BASE, crash=None):
    request = fixture.object({"bundle_sha256": fixture.object(bundle), "qa_sha256": qa,
                              "successor_sha256": successor})
    args = ["offline-fixture", "--state-root", str(fixture.root), "--request-sha", request,
            "--fixture-base", base]
    result = run_cli(args, crash=crash)
    if crash:
        assert result.returncode == {"before": 78, "after": 79}[crash], result.stderr
        assert result.stdout == b""
        return None
    receipt = native.strict_record(result.stdout)
    assert result.stdout == encode(receipt) + b"\n"
    assert result.returncode == (2 if receipt["status"] == "HELD_ZENBOOK_SUPERVISOR_READBACK" else 0), result.stderr
    return receipt


def independent_qa(fixture, state, probe):
    patch = state["candidate"]["patch_sha256"]
    script = ("import hashlib,pathlib,sys; body=pathlib.Path(sys.argv[1]).read_bytes()\n"
              "assert hashlib.sha256(body).hexdigest()==sys.argv[2]\n"
              "assert b'+independent source candidate' in body\n"
              "print('independent Windows candidate QA passed')")
    argv = [sys.executable, "-I", "-B", "-c", script, str(fixture.objects / patch), patch]
    proc = subprocess.run(argv, cwd=fixture.repo, env=environment(), capture_output=True, timeout=15, check=True)
    evidence = {"candidate": state["candidate"], "effect_id": state["pending"]["id"],
                "interpreter_probe_sha256": fixture.object(probe), "command_sha256": fixture.object(encode(argv)),
                "stdout_sha256": fixture.object(proc.stdout), "stderr_sha256": fixture.object(proc.stderr),
                "exit_code": proc.returncode}
    return fixture.object({"candidate": state["candidate"], "effect_id": state["pending"]["id"],
                           "platform": "Windows", "result_sha256": state["result_sha256"],
                           "exit_code": proc.returncode, "evidence_sha256": fixture.object(evidence)})


@pytest.mark.parametrize("where", ["before", "after"])
def test_native_adapter_offline_process_restarts_on_both_sides_of_custody(tmp_path, where):
    fixture = Fixture(tmp_path)
    probe = native.interpreter_preflight(sys.executable)
    result = fixture.worker("first", base=BASE)
    read(fixture, result, crash=where)
    crashed = fixture.tip("lane:first")
    if where == "before":
        assert crashed is None
    else:
        assert crashed["pending"]["kind"] == "VERIFY_INDEPENDENT_QA"
    resumed = read(fixture, result)
    assert resumed["status"] == "POSTWORKER_ACCEPTED"
    assert resumed["terminal_acceptances"] == (where == "before")
    assert resumed["evidence"]["exit_code"] == 0
    assert resumed["evidence"]["result_sha256"] == result["result_sha"]
    assert resumed["live_enrollment"]["status"] == "HELD_ZENBOOK_NATIVE_ENROLLMENT_UNATTESTED"
    assert read(fixture, result, qa=fixture.qa(resumed["evidence"]))["reason"] == "JSONDecodeError"
    qa_sha = independent_qa(fixture, resumed["evidence"], probe)
    qa = read(fixture, result, qa=qa_sha)
    assert qa["status"] == "QA_VERIFIED" and qa["qa_acceptances"] == 1
    assert len(fixture.start_count) == 1

    # The independent fixture authority alone starts the approved, provider-free
    # child and pins the actual PID/creation witness before adapter readback.
    successor = fixture.worker("successor", base=BASE)
    start_only = {**successor, "result_sha": None, "witness_sha": None}
    store = post.Artifacts(tmp_path)
    attempt = store.record(start_only["attempt_sha"])
    reviewed = {"predecessor_start_sha256": result["start_sha"], "predecessor_qa_sha256": qa_sha,
                "bundle_sha256": fixture.object(start_only), "task": attempt["task"],
                "objective_sha256": attempt["objective_sha256"],
                "review_sha256": fixture.object(b"Independent bounded fixture successor approval")}
    approved = fixture.object(reviewed)
    first = read(fixture, result, qa=qa_sha, successor=approved)
    assert first["status"] == "FIXTURE_SUCCESSOR_START_VERIFIED" and first["successor_start_acceptances"] == 1
    assert fixture.tip("lane:successor")["status"] == "AWAITING_TERMINAL_EVIDENCE"
    assert first["successor"]["intent"]["start_sha256"] == start_only["start_sha"]
    assert first["successor"]["intent"]["claim_sha256"] != qa["evidence"]["claim_sha256"]
    for _ in range(2):
        repeated = read(fixture, result, qa=qa_sha, successor=approved)
        assert repeated["successor"] == first["successor"]
        assert repeated["terminal_acceptances"] == repeated["qa_acceptances"] == repeated["successor_start_acceptances"] == 0
    changed = read(fixture, result, qa=qa_sha, successor=fixture.object({
        **reviewed, "review_sha256": fixture.object(b"unreviewed replacement")}))
    assert changed["reason"] == "ZENBOOK_SUCCESSOR_INTENT_CONFLICT"
    assert len(fixture.start_count) == 2 and fixture.start_count[0][:2] != fixture.start_count[1][:2]
    assert fixture.start_count[0][2:] != fixture.start_count[1][2:]


def test_missing_terminal_witness_stale_base_and_cross_owner_leave_custody_untouched(tmp_path):
    fixture = Fixture(tmp_path)
    original = fixture.worker("original", base=BASE)
    for bundle, base, reason in (
        ({**original, "witness_sha": None}, BASE, "ZENBOOK_INDEPENDENT_EXIT_WITNESS_REQUIRED"),
        ({**original, "witness_sha": "b" * 64}, BASE, "ORIGINAL_POSTWORKER_ARTIFACT_UNAVAILABLE"),
        (original, HISTORICAL_BASE, "ZENBOOK_ATTEMPT_BASE_DIFFERS_FROM_CURRENT_MAIN"),
        ({**original, "owner": {**OWNER, "sid": "S-1-5-21-43"}}, BASE, "POSTWORKER_OWNER_LANE_OR_BASE_MISMATCH"),
        ({**original, "owner": {**OWNER, "scope": post.NATIVE}}, BASE, "ZENBOOK_OFFLINE_FIXTURE_ONLY"),
    ):
        assert read(fixture, bundle, base=base)["reason"] == reason
        if fixture.database.exists():
            assert fixture.tip("lane:original") is None


def test_running_supervisor_lease_blocks_a_second_process(tmp_path):
    fixture = Fixture(tmp_path)
    original = fixture.worker("original", base=BASE)
    lock = tmp_path / ("supervisor-" + post.OFFLINE.lower())
    with native._exclusive(lock):
        held = read(fixture, original)
        assert held["status"] == "HELD_ZENBOOK_SUPERVISOR_READBACK"
        assert not fixture.database.exists()
    assert read(fixture, original)["terminal_acceptances"] == 1


def plan_evidence():
    spec = {"sid": "S-1-5-21-42", "profile": r"C:\Users\Test Owner", "main": BASE, "tree": TREE,
            "scheduler_readback_sha256": "a" * 64, "release_sha256": "b" * 64,
            "source_manifest_sha256": "c" * 64, "interpreter_sha256": "d" * 64,
            "guard_sha256": "e" * 64, "valid_until_100ns": post.now_100ns() + 30 * post.SLOTS_PER_SECOND}
    plan = native.proposed_plan(spec)
    observed = {key: value for key, value in spec.items() if key.endswith("_sha256")}
    observed.update(machine="zenbook", sid=spec["sid"], elevated=False, protected=True,
                    protected_main=BASE, head=BASE, tree=TREE, clean_exact_bytes=True, direct_python312=True,
                    verified_paths={key: plan[key] for key in ("source", "state", "guard", "plan_path")}, task=None)
    return plan, observed


def test_plan_requires_distinct_disabled_task_exact_scope_and_live_owner_evidence(tmp_path):
    plan, observed = plan_evidence()
    spec_path = tmp_path / "spec.json"
    spec_path.write_bytes(encode(plan["spec"]))
    proposal = run_cli(["propose", str(spec_path)])
    assert proposal.returncode == 0, proposal.stderr
    raw = proposal.stdout
    assert raw == encode(plan) + b"\n"

    def guard(op, observed=observed, raw=raw, approved_sha=None):
        return native.check_enrollment(raw, approval={"plan_sha256": approved_sha or sha(raw), "operation": op},
                                       observed=observed, operation=op)[1]

    assert guard("register_disabled") == "ABSENT"
    assert plan["task"]["triggers"] == [] and plan["task"]["initially_enabled"] is False
    assert plan["task"]["multiple_instances"] == "IgnoreNew"
    assert "Chapter9" not in str(plan["task"])
    with pytest.raises(ContinuityHold, match="UNAPPROVED"):
        guard("status", approved_sha="a" * 64)
    with pytest.raises(ContinuityHold, match="UNAPPROVED"):
        native.check_enrollment(raw, approval={"plan_sha256": sha(raw), "operation": "status"},
                                observed=observed, operation="start")
    for changes, reason in (({"machine": "YOGA6"}, "ORDINARY_OWNER"), ({"elevated": True}, "ORDINARY_OWNER"),
                            ({"sid": "S-1-5-21-43"}, "ORDINARY_OWNER"), ({"head": HISTORICAL_BASE}, "STALE"),
                            ({"protected": False}, "STALE"), ({"clean_exact_bytes": False}, "DRIFT"),
                            ({"interpreter_sha256": "1" * 64}, "DRIFT"), ({"source_manifest_sha256": "2" * 64}, "DRIFT")):
        with pytest.raises(ContinuityHold, match=reason):
            guard("status", {**observed, **changes})
    observed["task"] = {"definition": deepcopy(plan["task"]), "state": "Disabled", "enabled": False,
                        "xml_sha256": "f" * 64, "verified_disabled_registration": None}
    assert guard("register_disabled") == "VERIFY_EXISTING_DISABLED_READBACK"
    with pytest.raises(ContinuityHold, match="DISABLED_READBACK_REQUIRED"):
        guard("enable")
    observed["task"]["verified_disabled_registration"] = {"plan_sha256": sha(raw), "xml_sha256": "f" * 64}
    assert guard("enable") == "Disabled"
    observed["task"]["xml_sha256"] = "7" * 64
    with pytest.raises(ContinuityHold, match="DISABLED_READBACK_REQUIRED"):
        guard("enable")
    with pytest.raises(ContinuityHold, match="STATE_CHANGED_READ_ONLY"):
        guard("start")
    observed["task"].update(state="Ready", enabled=True)
    assert guard("start") == "Ready"
    observed["task"]["state"] = "Running"
    assert guard("stop") == "Running"
    observed["task"]["definition"]["actions"][0]["working_directory"] = r"C:\unapproved"
    with pytest.raises(ContinuityHold, match="ACTION_OR_POLICY_DRIFT"):
        guard("status")
    altered = {**plan, "state": r"C:\unapproved"}
    with pytest.raises(ContinuityHold, match="EXACT_PLAN_REQUIRED"):
        guard("status", raw=encode(altered) + b"\n")
    with pytest.raises(ContinuityHold, match="EXACT_PLAN_REQUIRED"):
        guard("status", raw=encode({**plan, "schema_version": True}) + b"\n")


@pytest.mark.parametrize("raw", [b'{"pid":1,"pid":2}', '{"pid":1}'.encode("utf-16"),
                                 b'{"pid":1}\x00', b'{"pid":NaN}', b'{}\r\n{}'])
def test_structured_receipt_refuses_mixed_encoding_and_ambiguous_data(raw):
    with pytest.raises(ValueError):
        native.strict_record(raw)
