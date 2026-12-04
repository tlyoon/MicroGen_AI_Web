"""Fault injection for the Windows QA process and its append-only receipts."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

from tests.test_yoga6_v7_verified_git_integration import cmd, m


@pytest.fixture
def qa(tmp_path):
    repo = tmp_path / "repo"
    cmd(tmp_path, "git", "init", repo)
    (repo / "tests").mkdir()
    test = repo / "tests" / "test_probe.py"
    test.write_text("def test_probe():\n    assert True\n", encoding="utf-8")
    cmd(repo, "git", "add", ".")
    cmd(repo, "git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-m", "fixture")
    plan = m.qa_plan(repo, tmp_path / "qa", ["tests/test_probe.py"], "fixture")
    return repo, test, plan


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows job containment")
def test_lost_wrapper_exit_reuses_native_receipt(qa, monkeypatch):
    repo, _, plan = qa
    # Lose the controller's terminal receipt once after pytest exits.
    original = m.qa_finalize

    def interrupted(*args):
        raise SystemExit(71)

    monkeypatch.setattr(m, "qa_finalize", interrupted)
    with pytest.raises(SystemExit, match="71"):
        m.qa_run(repo, plan)
    monkeypatch.setattr(m, "qa_finalize", original)
    monkeypatch.setattr(m, "qa_execute", lambda *_: pytest.fail("duplicate pytest"))
    result = m.qa_run(repo, plan)
    assert result["status"] == "PASSED" and result["attempt"] == 1
    assert m.qa_run(repo, plan) == result
    assert len(list(Path(plan["directory"]).glob("*/result.json"))) == 1


@pytest.mark.parametrize(("fault", "expected", "attempt"), [
    ("timeout", "TIMEOUT", 2),
    ("missing", "COMMAND_UNAVAILABLE", 2),
    ("pytest_missing", "COMMAND_UNAVAILABLE", 2),
    ("partial", "UNVERIFIED_OUTPUT", 2),
    ("launch_error", "EXECUTION_ERROR", 2),
    ("usage_error", "EXECUTION_ERROR", 2),
    ("no_tests", "NO_TESTS_COLLECTED", 1),
    ("false_success", "PYTEST_FAILED", 1),
    ("drift", "SOURCE_DRIFT", 1),
])
def test_typed_outcomes_never_promote_unverified_output(qa, monkeypatch, fault, expected, attempt):
    repo, test, plan = qa

    def execute(_, reserved, log):
        if fault == "timeout":
            raise subprocess.TimeoutExpired("pytest", 1)
        if fault == "missing":
            raise FileNotFoundError("pytest")
        if fault == "launch_error":
            raise PermissionError("cannot assign job")
        if fault == "pytest_missing":
            log.write(b"C:\\python.exe: No module named pytest\n")
            return 1
        if fault == "usage_error":
            return 4
        if fault == "no_tests":
            return 5
        if fault == "drift":
            test.write_text("changed", encoding="utf-8")
        if fault != "partial":
            log.write(b". [100%]\n1 passed in 0.01s\n")
        else:
            log.write(b". [50%]\n")
        return int(fault == "false_success")

    monkeypatch.setattr(m, "qa_execute", execute)
    result = m.qa_run(repo, plan)
    assert result["status"] == expected
    assert result["attempt"] == attempt


def test_legacy_reservation_and_partial_output_recover_once(qa, monkeypatch):
    repo, _, plan = qa
    directory = Path(plan["directory"]) / "1"
    directory.mkdir(parents=True)
    m.qa_append(directory / "reservation.json", m.qa_reservation(plan, 1))
    # A complete-looking print is still unauthenticated without native exit.
    (directory / "pytest.log").write_text("1 passed in 0.01s\n", encoding="utf-8")

    def execute(_, reserved, log):
        assert reserved["attempt"] == 2
        log.write(b"test run interrupted\n")
        return 2

    monkeypatch.setattr(m, "qa_execute", execute)
    result = m.qa_run(repo, plan)
    assert result["status"] == "INTERRUPTED" and result["attempt"] == 2
    assert json.loads((directory / "result.json").read_text())["status"] == "INTERRUPTED"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows byte-range lease")
def test_duplicate_scheduler_tick_cannot_execute(qa, monkeypatch):
    repo, _, plan = qa
    monkeypatch.setattr(m, "qa_execute", lambda *_: pytest.fail("duplicate pytest"))
    with m.journal_lease(Path(plan["directory"]) / "job.json"):
        assert m.qa_run(repo, plan)["status"] == "ACTIVE"


def test_large_suite_has_headroom():
    assert m.qa_deadline(14) > 1456
    assert m.qa_deadline(30) > m.qa_deadline(14)
    assert m.qa_deadline(1000) <= 5400


@pytest.mark.skipif(sys.platform != "win32", reason="Native Windows job containment")
def test_native_timeout_publishes_progress_and_two_terminal_attempts(qa, monkeypatch):
    repo, test, original = qa
    test.write_text("import time\ndef test_probe():\n    time.sleep(30)\n", encoding="utf-8")
    monkeypatch.setattr(m, "qa_deadline", lambda _: 2)
    plan = m.qa_plan(repo, Path(original["directory"]).parent, ["tests/test_probe.py"], "native-timeout")
    record = m.qa_run(repo, plan)
    assert record["status"] == "TIMEOUT" and record["attempt"] == 2
    for attempt in (1, 2):
        directory = Path(plan["directory"]) / str(attempt)
        heartbeat = json.loads((directory / "heartbeat.json").read_text())
        assert heartbeat["pid"] > 0 and heartbeat["token"] == plan["token"]
        assert json.loads((directory / "result.json").read_text())["status"] == "TIMEOUT"


def test_qa2_reconciler_refuses_changed_or_missing_evidence(tmp_path):
    with pytest.raises(m.Held, match="Original owner QA2 evidence"):
        m.reconcile_owner_qa2(tmp_path, tmp_path / "reconciled.json")
    assert not (tmp_path / "reconciled.json").exists()
