"""Offline native host tests: no calls to GitHub or paid models."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest
from selenium_pipeline.recovery_registry import REGISTRY_PATH

SCRIPT = Path(__file__).with_name("verified_git_integration_v1.py")
if not SCRIPT.exists():
    SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "verified_git_integration_v1.py"
spec = importlib.util.spec_from_file_location("verified_git_integration_v1", SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def cmd(cwd, *args):
    p = subprocess.run(list(map(str, args)), cwd=cwd, text=True, capture_output=True)
    assert p.returncode == 0, (args, p.stdout, p.stderr)
    return p.stdout.strip()


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    cloud = tmp_path / "cloud.git"
    repo = tmp_path / "repo"
    cmd(tmp_path, "git", "init", "--bare", cloud)
    cmd(tmp_path, "git", "init", "-b", "main", repo)
    cmd(repo, "git", "config", "user.name", "Test")
    cmd(repo, "git", "config", "user.email", "test@example.org")
    (repo / "selenium_pipeline").mkdir()
    source = repo / "selenium_pipeline" / "sample.py"
    source.write_text("print('original')\n", encoding="utf8")
    (repo / m.REGISTRY).write_bytes(REGISTRY_PATH.read_bytes())
    # Preserve a real module path within the isolated Git checkout.
    # Production's trusted-source invariant stays enabled.
    trusted = Path(__file__).resolve().parents[1] / "selenium_pipeline" / "recovery_registry.py"
    (repo / "selenium_pipeline" / "recovery_registry.py").write_bytes(trusted.read_bytes())
    cmd(repo, "git", "add", ".")
    cmd(repo, "git", "commit", "-m", "base")
    cmd(repo, "git", "remote", "add", "github", cloud)
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", "-c", m.EXPECTED_BRANCH)
    test_log = tmp_path / "proof.log"
    test_log.write_text("........ [100%]\n8 passed, 2 skipped in 0.37s\n", encoding="utf8")
    monkeypatch.setattr(m, "validate", lambda *a, **kw: True)
    real_run = m.run
    def mocked_run(args, cwd, **kw):
        if str(args[0]) == "gh":
            if args[1:3] == ("pr", "list"):
                branch = args[args.index("--head") + 1]
                ref = m.upstream(repo, branch)
                if not ref:
                    return subprocess.CompletedProcess(args, 0, stdout="[]")
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps([{
                    "number": 691, "url": "https://github.com/tlyoon/MicroGen_AI_Web/pull/691",
                    "isDraft": True, "state": "OPEN",
                    "baseRefName": "main", "headRefName": branch,
                    "headRefOid": ref, "isCrossRepository": False,
                }]))
            raise AssertionError(f"Unexpected GH command {args}")
        return real_run(args, cwd, **kw)
    monkeypatch.setattr(m, "run", mocked_run)
    return tmp_path, repo, cloud, source, test_log


def args(monkeypatch, root, repo, test_log):
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--mode", "admit", "--repo", str(repo),
        "--state", str(root / "state.json"),
        "--test-log", str(test_log), "--test-sha", m.sha(test_log),
        "--fingerprint", "a" * 64])


def test_commits_and_pushes_exact_reviewed_source_with_draft_pr(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    source.write_text("print('fixed')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    state = json.loads((root / "state.json").read_text())
    assert len(state["records"]) == 1
    record = state["records"][0]
    assert record["phase"] == "COMPLETE"
    assert record["test_sha"] == m.sha(test_log)
    assert record["files"] == {"selenium_pipeline/sample.py": m.sha(source)}
    assert record["commit"] == cmd(repo, "git", "rev-parse", "HEAD")
    assert record["commit"] == cmd(repo, "git", "ls-remote", "github", m.EXPECTED_BRANCH).split()[0]
    assert cmd(repo, "git", "status", "--porcelain") == ""
    assert record["pr"].endswith("/691")
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--mode", "resume", "--repo", str(repo), "--state", str(root / "state.json")])
    m.main()
    assert cmd(repo, "git", "rev-list", "--count", "main..HEAD") == "1"


def test_recovers_after_commit_but_before_remote_push_without_duplicate_commit(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    source.write_text("print('fix2')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    original = m.remote_and_pr
    def interrupt(repo, record, persist):
        raise m.Held("simulated network loss after a committed repair")
    monkeypatch.setattr(m, "remote_and_pr", interrupt)
    with pytest.raises(m.Held, match="network loss"):
        m.main()
    before = cmd(repo, "git", "rev-parse", "HEAD")
    record = json.loads((root / "state.json").read_text())["records"][-1]
    assert record["phase"] == "COMMITTED"
    assert cmd(repo, "git", "rev-list", "--count", "main..HEAD") == "1"
    monkeypatch.setattr(m, "remote_and_pr", original)
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--mode", "resume", "--repo", str(repo), "--state", str(root / "state.json")])
    m.main()
    assert cmd(repo, "git", "rev-parse", "HEAD") == before
    assert cmd(repo, "git", "ls-remote", "github", m.EXPECTED_BRANCH).split()[0] == before


def test_rejects_unapproved_file_and_tampered_test_evidence(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    (repo / ".env").write_text("SECRET=unsafe\n", encoding="utf8")
    with pytest.raises(m.Held, match="Unapproved"):
        m.inventory(repo)
    (repo / ".env").unlink()
    source.write_text("print('fix3')\n", encoding="utf8")
    expected = m.sha(test_log)
    test_log.write_text("0 passed, 1 failed in 1.00s\n", encoding="utf8")
    with pytest.raises(m.Held, match="SHA-256 changed"):
        m.attest_test(test_log, expected)


def test_prepared_intent_detects_source_modification_without_rewriting_commit(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    source.write_text("print('reviewed')\n", encoding="utf8")
    initial = cmd(repo, "git", "rev-parse", "HEAD")
    state = {"version": 1, "records": [{
        "phase": "PREPARED", "parent": initial, "fingerprint": "a"*64,
        "test_log": str(test_log), "test_sha": m.sha(test_log),
        "files": m.inventory(repo), "remote_before": None,
        "reserved_utc": m.now()}]}
    journal = root / "state.json"
    m.save(journal, state)
    source.write_text("print('unreviewed')\n", encoding="utf8")
    with pytest.raises(m.Held, match="Source files changed"):
        m.resume(repo, journal, state)
    assert cmd(repo, "git", "rev-parse", "HEAD") == initial


def test_staged_crash_resume_uses_original_pinned_test(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    source.write_text("print('reviewed')\n", encoding="utf8")
    initial = cmd(repo, "git", "rev-parse", "HEAD")
    state = {"version": 1, "records": [{
        "phase": "PREPARED", "parent": initial, "fingerprint": "a"*64,
        "test_log": str(test_log), "test_sha": m.sha(test_log),
        "files": m.inventory(repo), "remote_before": None,
        "reserved_utc": m.now()}]}
    journal = root / "state.json"
    m.save(journal, state)
    cmd(repo, "git", "add", "selenium_pipeline/sample.py")
    m.resume(repo, journal, state)
    assert state["records"][-1]["phase"] == "COMPLETE"
    assert cmd(repo, "git", "rev-list", "--count", "main..HEAD") == "1"


def test_utf16le_windows_powershell_host_log_attests_exact_original_bytes(tmp_path):
    original = tmp_path / "native-host.log"
    original.write_bytes("171 passed, 22 skipped in 953.53s (0:15:53)\n".encode("utf-16"))
    expected = m.sha(original)
    assert m.attest_test(original, expected) is None
    with pytest.raises(m.Held, match="SHA-256 changed"):
        m.attest_test(original, "a" * 64)


def test_utf16le_windows_host_failure_and_broken_encoding_still_hold(tmp_path):
    fail = tmp_path / "real-failure.log"
    fail.write_bytes("164 passed, 1 failed, 22 skipped in 950.96s\n".encode("utf-16"))
    with pytest.raises(m.Held, match="does not attest passing"):
        m.attest_test(fail, m.sha(fail))
    corrupt = tmp_path / "truncated-utf16.log"
    corrupt.write_bytes(b"\xff\xfe\x41")
    with pytest.raises(UnicodeDecodeError):
        m.attest_test(corrupt, m.sha(corrupt))
    fake = tmp_path / "null-utf8.log"
    fake.write_bytes(b"171\x00 passed, 22 skipped in 0.01s\n")
    with pytest.raises(m.Held, match="undecodable or null"):
        m.attest_test(fake, m.sha(fake))


def test_protected_merge_advances_to_fresh_branch(sandbox, monkeypatch):
    root, repo, cloud, source, test_log = sandbox
    source.write_text("print('fixed')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    journal = root / "state.json"
    state = m.load(journal)
    original = state["records"][0]["commit"]
    cmd(repo, "git", "switch", "main")
    cmd(repo, "git", "merge", "--squash", m.EXPECTED_BRANCH)
    cmd(repo, "git", "commit", "-m", "Protected merge")
    merged = cmd(repo, "git", "rev-parse", "HEAD")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", m.EXPECTED_BRANCH)
    proof = {"number": 691, "head": original, "merge": merged, "base": merged, "windows_run": 17}
    monkeypatch.setattr(m, "merged_proof", lambda *_: proof, raising=False)
    assert m.continue_branch(repo, journal, state)["status"] == "ROLLED_OVER"
    assert cmd(repo, "git", "branch", "--show-current") == "work/yoga6-outcome-longhorizon-v9"
    assert cmd(repo, "git", "rev-parse", "HEAD") == merged
    assert cmd(repo, "git", "rev-parse", m.EXPECTED_BRANCH) == original
    assert m.load(journal)["records"] == state["records"]



def test_external_caller_can_resolve_attested_checkout_imports(tmp_path, monkeypatch):
    """Task Scheduler does not execute from the Git checkout; import still works."""
    import sys
    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if str(root) != entry])
    m._trusted_package_import(root)
    assert sys.path[0] == str(root)
    from selenium_pipeline.recovery_registry import lookup_mechanism
    assert callable(lookup_mechanism)