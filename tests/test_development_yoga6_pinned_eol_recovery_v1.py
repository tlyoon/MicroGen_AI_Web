"""Regression for historical Yoga6 CRLF pin stalls (PRs #663, #738, #749).

No provider calls or remote writes. Use an actual local Windows Git repository
and verify that source content cannot be laundered through EOL normalization.
"""
from pathlib import Path
import subprocess

import pytest

from selenium_pipeline import development_yoga6_next_task_v1 as selector
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.recovery_registry import lookup_mechanism


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), *args], stderr=subprocess.PIPE, timeout=20
    ).decode().strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    git(root, "init", "--quiet")
    git(root, "config", "user.name", "Offline QA")
    git(root, "config", "user.email", "offline@example.invalid")
    # Windows Git regards the CRLF working copy as clean while storing LF.
    git(root, "config", "core.autocrlf", "true")
    path = root / "technical_source.py"
    source = b"def check():\n    return 42\n"
    path.write_bytes(source)
    git(root, "add", "technical_source.py")
    git(root, "commit", "--quiet", "-m", "protected reviewed source")
    head = git(root, "rev-parse", "HEAD")
    assert git(root, "cat-file", "blob", "HEAD:technical_source.py").encode() == source.rstrip(b"\n")
    return root, path, head, source


def test_exact_protected_git_bytes_are_returned(repo):
    root, path, head, source = repo
    assert selector.pinned_blob(root, head, path.name) == source
    assert path.read_bytes() == source


def test_windows_crlf_checkout_uses_git_bytes_without_rewriting(repo, monkeypatch):
    root, path, head, source = repo
    checkout = source.replace(b"\n", b"\r\n")
    path.write_bytes(checkout)
    # Simulate the historically observed cached Git-clean / raw-CRLF split.
    # A freshly built Git fixture may report M instead, so keep this fixture
    # independent of the local Git index-cache implementation.
    original = selector.git
    def git_reports_clean(directory, *args):
        if args == ("--no-optional-locks", "status", "--porcelain=v1", "--untracked-files=all"):
            return ""
        return original(directory, *args)
    monkeypatch.setattr(selector, "git", git_reports_clean)
    result = selector.pinned_blob(root, head, path.name)
    assert result == source
    assert path.read_bytes() == checkout  # no unguarded mutations


def test_real_git_detected_dirty_crlf_checkout_still_holds(repo):
    root, path, head, source = repo
    path.write_bytes(source.replace(b"\n", b"\r\n"))
    if git(root, "status", "--porcelain=v1"):
        with pytest.raises(ContinuityHold, match="CODEX_PINNED_FILE_BYTES_CHANGED"):
            selector.pinned_blob(root, head, path.name)


@pytest.mark.parametrize("mutant", [
    b"def check():\r\n    return 43\r\n",
    b"\xef\xbb\xbfdef check():\r\n    return 42\r\n",
    b"def check():\r    return 42\r",
    b"def check():\r\n    return 42\r\n\n# changed\n",
])
def test_modified_source_or_mixed_eol_never_passes(repo, mutant):
    root, path, head, _ = repo
    path.write_bytes(mutant)
    with pytest.raises(ContinuityHold, match="CODEX_PINNED_FILE_BYTES_CHANGED"):
        selector.pinned_blob(root, head, path.name)


def test_other_dirty_checkout_blocks_eol_exception(repo):
    root, path, head, source = repo
    path.write_bytes(source.replace(b"\n", b"\r\n"))
    (root / "unexpected.txt").write_text("untracked local change")
    with pytest.raises(ContinuityHold, match="CODEX_PINNED_FILE_BYTES_CHANGED"):
        selector.pinned_blob(root, head, path.name)


def test_unchanged_checkout_of_different_commit_cannot_substitute(repo, monkeypatch):
    root, path, head, source = repo
    path.write_bytes(source.replace(b"\n", b"\r\n"))
    original = selector.git
    def wrong_head(directory, *args):
        if args == ("rev-parse", "HEAD"):
            return "f" * 40
        return original(directory, *args)
    monkeypatch.setattr(selector, "git", wrong_head)
    with pytest.raises(ContinuityHold, match="CODEX_PINNED_FILE_BYTES_CHANGED"):
        selector.pinned_blob(root, head, path.name)


def test_registry_retains_reviewed_crlf_recovery():
    assert lookup_mechanism(
        "yoga6_dev_code_supervisor",
        "YOGA6_CLEAN_CHECKOUT_CRLF_ONLY_PIN_MISMATCH_AFTER_PROTECTED_MERGE",
    ) == "VERIFY_PROTECTED_GIT_BLOB_AND_ACCEPT_ONLY_CLEAN_CRLF_CHECKOUT"


def test_reviewed_g2_source_files_force_lf_checkout_policy():
    root = Path(__file__).resolve().parents[1]
    for name in (
        "selenium_pipeline/g2_reviewer_source_coverage_v1.py",
        "tests/test_g2_reviewer_source_coverage_v1.py",
    ):
        assert git(root, "check-attr", "eol", "--", name).endswith(": lf")
