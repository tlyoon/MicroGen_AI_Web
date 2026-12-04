"""Regression: Yoga6 owner activation must pin the exact CI-tested package."""
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]
TEST = ROOT / "tests" / "test_yoga6_v7_verified_git_integration.py"
RUNNER = ROOT / "scripts" / "Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
GUARD = ROOT / "scripts" / "Run-Yoga6LongHorizonV8-Guard.ps1"
INTEGRATOR = ROOT / "scripts" / "verified_git_integration_v1.py"
CONTROLLER = ROOT / "scripts" / "Run-Yoga6V12AutonomousController.ps1"


def test_ci_reviewed_test_exact_hash_in_both_owner_guards():
    expected = hashlib.sha256(TEST.read_bytes()).hexdigest().upper()
    assert expected in RUNNER.read_text(encoding="utf-8")
    assert expected in GUARD.read_text(encoding="utf-8")


def test_reviewed_runner_hash_is_pinned_by_task_guard():
    expected = hashlib.sha256(RUNNER.read_bytes()).hexdigest().upper()
    assert expected in GUARD.read_text(encoding="utf-8")


def test_native_entrypoints_pin_the_revised_review_and_rollover_sources():
    for source, consumers in (
        (INTEGRATOR, (RUNNER, GUARD, CONTROLLER)),
        (GUARD, (CONTROLLER, ROOT / "scripts" / "Run-Yoga6LongHorizonV10-Guard.ps1")),
        (ROOT / "scripts" / "Yoga6ProtectedMergeAutoV1.py", (CONTROLLER,)),
    ):
        expected = hashlib.sha256(source.read_bytes()).hexdigest().upper()
        assert all(expected in consumer.read_text(encoding="utf-8") for consumer in consumers)


def test_quotas_and_provider_safety_are_unchanged():
    body = RUNNER.read_text(encoding="utf-8")
    assert "$maxPerDay=10" in body
    assert "$maxTotal=64" in body
    assert "ProviderBlock" in body
    assert "Independent Windows QA unavailable" in body
    assert "AWAITING_PROTECTED_MERGE" in body


def test_task_guard_is_fail_closed_for_changed_source():
    body = GUARD.read_text(encoding="utf-8")
    assert "APPROVED_RUNNER_BYTES_CHANGED" in body
    assert "CONTINUATION_PROMPT_CHANGED" in body
    assert "INTEGRATION_PACKAGE_CHANGED" in body
    assert "WRONG_OWNER" in body


def test_sha_pinned_files_are_not_crlf_transformed_by_windows_git():
    """Preserve the exact checked-out LF bytes on the GitHub Windows runner."""
    attributes = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    pinned = (
        "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1",
        "scripts/Run-Yoga6V12AutonomousController.ps1",
        "scripts/Run-Yoga6LongHorizonV8-Guard.ps1",
        "scripts/Run-Yoga6LongHorizonV10-Guard.ps1",
        "scripts/Yoga6ProtectedMergeAutoV1.py",
        "scripts/verified_git_integration_v1.py",
        "tests/test_yoga6_v12_continuation_pin.py",
    )
    rules = {line.strip() for line in attributes.splitlines()}
    assert all(path + " -text" in rules for path in pinned)
