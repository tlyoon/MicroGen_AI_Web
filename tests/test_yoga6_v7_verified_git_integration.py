"""Offline native host tests: no calls to GitHub or paid models."""
import importlib.util
import hashlib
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
    trusted = Path(__file__).resolve().parents[1] / "selenium_pipeline"
    for name in m.PROOF_SOURCES:
        path = trusted / f"{name}.py"
        (repo / "selenium_pipeline" / path.name).write_bytes(path.read_bytes())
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
    parent = cmd(repo, "git", "rev-parse", "HEAD")
    payload = json.dumps({"parent": parent, "files": m.inventory(repo)},
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--mode", "admit", "--repo", str(repo),
        "--state", str(root / "state.json"),
        "--test-log", str(test_log), "--test-sha", m.sha(test_log),
        "--fingerprint", hashlib.sha256(payload).hexdigest()])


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


def test_protected_review_retains_original_draft_and_dirty_source(sandbox, monkeypatch):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('first verified fix')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    journal = root / "state.json"
    saved = journal.read_bytes()
    original = m.load(journal)["records"][-1]["commit"]
    source.write_text("print('unintegrated follow-up')\n", encoding="utf8")
    monkeypatch.setattr(m, "merged_proof", lambda *_: None)

    outcome = m.continue_branch(repo, journal, m.load(journal))
    assert outcome == {"status": "AWAITING_PROTECTED_MERGE", "branch": m.EXPECTED_BRANCH}
    with pytest.raises(m.Held, match="Original verified draft is awaiting protected merge"):
        m.main()
    assert journal.read_bytes() == saved
    assert m.upstream(repo, m.EXPECTED_BRANCH) == original
    assert source.read_text(encoding="utf8") == "print('unintegrated follow-up')\n"


def test_admission_does_not_push_an_unjournaled_parent(sandbox, monkeypatch):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('untracked in the verification journal')\n", encoding="utf8")
    cmd(repo, "git", "commit", "-am", "An unverified local commit")
    original = cmd(repo, "git", "rev-parse", "HEAD")
    source.write_text("print('independently tested follow-up')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)

    with pytest.raises(m.Held, match="Exact protected main at the original branch base is required"):
        m.main()
    assert m.upstream(repo, m.EXPECTED_BRANCH) is None
    assert cmd(repo, "git", "rev-parse", "HEAD") == original
    assert not (root / "state.json").exists()


def test_admission_rejects_candidate_drift_after_independent_test(sandbox, monkeypatch):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('tested implementation')\n", encoding="utf8")
    initial = cmd(repo, "git", "rev-parse", "HEAD")
    args(monkeypatch, root, repo, test_log)
    source.write_text("print('changed while invoking integration')\n", encoding="utf8")
    with pytest.raises(m.Held, match="Independently tested source fingerprint changed"):
        m.main()
    assert cmd(repo, "git", "rev-parse", "HEAD") == initial
    assert cmd(repo, "git", "diff", "--cached", "--name-only") == ""
    assert m.upstream(repo, m.EXPECTED_BRANCH) is None
    assert not (root / "state.json").exists()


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


@pytest.mark.parametrize("substituted", [False, True])
def test_interrupted_commit_reconciles_only_original_tested_tree(sandbox, monkeypatch, substituted):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('reviewed')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    persist = m.save

    def interrupt(path, state):
        if state["records"][-1]["phase"] == "COMMITTED":
            raise m.Held("interrupted after Git commit returned")
        persist(path, state)

    monkeypatch.setattr(m, "save", interrupt)
    with pytest.raises(m.Held, match="interrupted after Git commit returned"):
        m.main()
    journal = root / "state.json"
    state = m.load(journal)
    record = state["records"][-1]
    original = cmd(repo, "git", "rev-parse", "HEAD")
    if substituted:
        source.write_text("print('substituted after test')\n", encoding="utf8")
        cmd(repo, "git", "commit", "--amend", "-a", "--no-edit")
    monkeypatch.setattr(m, "save", persist)
    if substituted:
        with pytest.raises(m.Held, match="tested Git tree"):
            m.resume(repo, journal, state)
        assert m.upstream(repo, m.EXPECTED_BRANCH) is None
    else:
        assert record["phase"] == "INDEXED"
        assert record["tree"] == cmd(repo, "git", "rev-parse", "HEAD^{tree}")
        assert m.resume(repo, journal, state)["commit"] == original
        assert m.upstream(repo, m.EXPECTED_BRANCH) == original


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


@pytest.mark.parametrize("fault", [None, "before_update", "after_update", "dirty", "unverified"])
def test_unused_successor_recovers_certified_main_advance(sandbox, monkeypatch, fault):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('first repair')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    journal = root / "state.json"
    original = m.load(journal)["records"][0]["commit"]
    branch = m.EXPECTED_BRANCH
    cmd(repo, "git", "switch", "main")
    cmd(repo, "git", "merge", "--squash", branch)
    cmd(repo, "git", "commit", "-m", "Protected merge")
    merged = cmd(repo, "git", "rev-parse", "HEAD")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", branch)
    proof = {"number": 691, "head": original, "merge": merged, "base": merged, "windows_run": 17}
    monkeypatch.setattr(m, "merged_proof", lambda *_: proof)
    rollover_result = m.continue_branch(repo, journal, m.load(journal))
    target = rollover_result["branch"]
    launch = rollover_result["next_task"]
    assert launch["kind"] == "AUTHOR_AFTER_VERIFIED_ROLLOVER"
    assert launch["base"] == merged and launch["branch"] == target
    initial = m.load(journal)["rollovers"][-1]

    cmd(repo, "git", "switch", "main")
    source.write_text("print('separately reviewed')\n", encoding="utf8")
    cmd(repo, "git", "commit", "-am", "Another protected merge")
    latest = cmd(repo, "git", "rev-parse", "HEAD")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", target)
    next_proof = {**proof, "base": latest, "base_windows_run": 18}
    monkeypatch.setattr(m, "merged_proof", lambda *_: next_proof)
    prior = journal.read_bytes()

    if fault == "dirty":
        source.write_text("print('existing untested candidate')\n", encoding="utf8")
        with pytest.raises(m.Held, match="clean unused successor"):
            m.continue_branch(repo, journal, m.load(journal))
        assert source.read_text(encoding="utf8") == "print('existing untested candidate')\n"
    elif fault == "unverified":
        with monkeypatch.context() as patch:
            patch.setattr(m, "merged_proof", lambda *_: None)
            with pytest.raises(m.Held, match="verified protected main refresh"):
                m.continue_branch(repo, journal, m.load(journal))
    if fault in {"dirty", "unverified"}:
        assert journal.read_bytes() == prior
        assert cmd(repo, "git", "rev-parse", "HEAD") == merged
        return

    git = m.git

    def interrupt(repo, *arguments, **kwargs):
        if arguments[0] != "merge":
            return git(repo, *arguments, **kwargs)
        if fault == "after_update":
            git(repo, *arguments, **kwargs)
        raise m.Held("interrupted local base refresh")

    if fault is not None:
        with monkeypatch.context() as patch:
            patch.setattr(m, "git", interrupt)
            with pytest.raises(m.Held, match="interrupted local base refresh"):
                m.continue_branch(repo, journal, m.load(journal))
        assert m.load(journal)["rollovers"][-1]["base_refreshes"][-1]["phase"] == "RESERVED"
        assert cmd(repo, "git", "rev-parse", "HEAD") == (latest if fault == "after_update" else merged)

    result = m.continue_branch(repo, journal, m.load(journal))
    assert result["status"] == "SUCCESSOR_BASE_REFRESHED" and result["branch"] == target
    assert result["dispatched_task"]["head"] == latest
    assert result["next_task"] == {**launch, "base": latest}
    state = m.load(journal)
    assert m.unused_branch_base(repo, state, target) == latest
    refresh, = state["rollovers"][-1]["base_refreshes"]
    assert refresh["phase"] == "COMPLETE" and refresh["proof"] == next_proof
    assert state["rollovers"][-1]["verified_task"] == initial["verified_task"]
    assert state["records"][0]["commit"] == cmd(repo, "git", "rev-parse", branch) == original
    prior = journal.read_bytes()
    idle = m.continue_branch(repo, journal, state)
    assert idle["status"] == "AWAITING_DISTINCT_TESTED_SOURCE"
    assert idle["next_task"] == result["next_task"]
    assert journal.read_bytes() == prior


@pytest.mark.parametrize("after_switch", [False, True])
def test_reserved_rollover_survives_protected_main_advancing(sandbox, monkeypatch, after_switch):
    root, repo, _, source, test_log = sandbox
    source.write_text("print('fixed')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    journal = root / "state.json"
    original = m.load(journal)["records"][0]["commit"]
    cmd(repo, "git", "switch", "main")
    cmd(repo, "git", "merge", "--squash", m.EXPECTED_BRANCH)
    cmd(repo, "git", "commit", "-m", "Protected squash merge")
    merged = cmd(repo, "git", "rev-parse", "HEAD")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", m.EXPECTED_BRANCH)
    original_proof = {"number": 691, "head": original, "merge": merged,
                      "base": merged, "windows_run": 17}
    monkeypatch.setattr(m, "merged_proof", lambda *_: original_proof)
    switch = m.git
    verify = m.registry_successor

    def interrupt(*_):
        raise m.Held("simulated process interruption")

    if after_switch:
        monkeypatch.setattr(m, "registry_successor", interrupt)
    else:
        def before_switch(repo, *args, **kwargs):
            if args[0] == "switch":
                interrupt()
            return switch(repo, *args, **kwargs)
        monkeypatch.setattr(m, "git", before_switch)

    with pytest.raises(m.Held, match="simulated process interruption"):
        m.continue_branch(repo, journal, m.load(journal))
    reserved = m.load(journal)["rollovers"][-1]
    target = reserved["to"]
    assert reserved["phase"] == "RESERVED"
    cmd(repo, "git", "switch", "main")
    source.write_text("print('independently reviewed successor')\n", encoding="utf8")
    cmd(repo, "git", "commit", "-am", "Subsequent protected squash merge")
    latest = cmd(repo, "git", "rev-parse", "HEAD")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", target if after_switch else m.EXPECTED_BRANCH)
    latest_proof = {**original_proof, "base": latest, "base_windows_run": 18}
    monkeypatch.setattr(m, "merged_proof", lambda *_: latest_proof)
    monkeypatch.setattr(m, "git", switch)
    monkeypatch.setattr(m, "registry_successor", verify)

    result = m.continue_branch(repo, journal, m.load(journal))
    assert result["status"] == "ROLLED_OVER"
    assert result["dispatched_task"]["head"] == latest
    assert cmd(repo, "git", "rev-parse", "HEAD") == latest
    assert cmd(repo, "git", "rev-parse", m.EXPECTED_BRANCH) == original
    settled = m.load(journal)["rollovers"][-1]
    assert settled["proof"] == reserved["proof"]
    assert settled["phase"] == "COMPLETE"
    assert settled["advances"] == [latest_proof]
    assert m.continue_branch(repo, journal, m.load(journal))["status"] == "AWAITING_DISTINCT_TESTED_SOURCE"
    assert m.load(journal)["rollovers"] == [settled]


def test_exact_windows_merge_dispatches_successor_draft_and_reconciles_lost_reply(sandbox, monkeypatch):
    from selenium_pipeline.development_ci_gated_merge_v1 import (
        REQUIRED_WINDOWS_JOBS, WORKFLOW_NAME, WORKFLOW_PATH,
    )

    root, repo, _, source, test_log = sandbox
    branch = m.EXPECTED_BRANCH
    source.write_text("print('first fix')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    m.main()
    journal = root / "state.json"
    original = m.load(journal)["records"][0]["commit"]
    cmd(repo, "git", "switch", "main")
    cmd(repo, "git", "merge", "--squash", branch)
    cmd(repo, "git", "commit", "-m", "Protected merge")
    merge = cmd(repo, "git", "rev-parse", "HEAD")
    parent = cmd(repo, "git", "rev-parse", "HEAD^")
    tree = cmd(repo, "git", "rev-parse", "HEAD^{tree}")
    cmd(repo, "git", "push", "github", "main")
    cmd(repo, "git", "switch", branch)
    identity = {"full_name": m.EXPECTED_REPO}
    completed = {"status": "completed", "conclusion": "success", "head_sha": original}
    windows = [{**completed, "name": name, "run_id": 17, "workflow_name": WORKFLOW_NAME}
               for name in sorted(REQUIRED_WINDOWS_JOBS)]
    responses = {
        "pulls/691": {"number": 691, "state": "closed", "merged": True, "draft": False,
                      "merged_at": "2026-12-02", "merge_commit_sha": merge,
                      "head": {"ref": branch, "sha": original, "repo": identity},
                      "base": {"ref": "main", "repo": identity}},
        "branches/main": {"name": "main", "protected": True, "commit": {"sha": merge}},
        "commits/main": {"sha": merge},
        f"git/commits/{merge}": {"tree": {"sha": tree}, "parents": [{"sha": parent}]},
        f"git/commits/{original}": {"tree": {"sha": tree}},
        f"actions/runs?head_sha={original}&event=pull_request&per_page=100": {
            "total_count": 1, "workflow_runs": [{**completed, "name": WORKFLOW_NAME,
                "path": WORKFLOW_PATH, "event": "pull_request", "head_branch": branch,
                "id": 17, "workflow_id": 3, "run_attempt": 1}]},
        "actions/runs/17/attempts/1/jobs?per_page=100": {"total_count": 1, "jobs": windows[:1]},
    }
    monkeypatch.setattr(m, "github_read", lambda _, endpoint: responses[endpoint])
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--mode", "continue", "--repo", str(repo),
                                      "--state", str(journal)])
    with pytest.raises(ValueError, match="Incomplete original Windows regression job inventory"):
        m.main()
    assert m.load(journal).get("rollovers") is None
    assert cmd(repo, "git", "branch", "--show-current") == branch
    responses["actions/runs/17/attempts/1/jobs?per_page=100"] = {"total_count": 2, "jobs": windows}
    m.main()
    rollover = m.load(journal)["rollovers"][-1]
    successor = rollover["to"]
    assert rollover["verified_task"]["head"] == merge
    source.write_text("print('separate successor fix')\n", encoding="utf8")
    original_run = m.run
    created = []
    visible = False

    def transport(argv, cwd, **kwargs):
        if argv[:3] == ("gh", "pr", "list") and argv[argv.index("--head") + 1] == successor:
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(created if visible else []))
        if argv[:3] == ("gh", "pr", "create"):
            assert not created and "--draft" in argv
            assert argv[argv.index("--head") + 1] == successor
            assert argv[argv.index("--base") + 1] == "main"
            created.append({"number": 697, "url": "https://github.com/tlyoon/MicroGen_AI_Web/pull/697",
                            "isDraft": True, "state": "OPEN", "baseRefName": "main",
                            "headRefName": successor, "headRefOid": m.upstream(repo, successor),
                            "isCrossRepository": False})
            raise m.Held("response lost after creating original draft")
        return original_run(argv, cwd, **kwargs)

    monkeypatch.setattr(m, "run", transport)
    args(monkeypatch, root, repo, test_log)
    with pytest.raises(m.Held, match="response lost"):
        m.main()
    with pytest.raises(m.Held, match="uncertain outcome"):
        m.resume(repo, journal, m.load(journal))
    visible = True
    final = m.resume(repo, journal, m.load(journal))
    assert final["branch"] == successor and final["phase"] == "COMPLETE"
    assert final["commit"] == created[0]["headRefOid"] and final["pr"].endswith("/697")
    assert cmd(repo, "git", "rev-parse", branch) == original
    assert m.resume(repo, journal, m.load(journal)) is None
    assert len(created) == 1


@pytest.mark.parametrize("pull_state", ["OPEN", "MERGED", "CLOSED"])
def test_original_draft_reservation_reconciles_operator_transition(sandbox, monkeypatch, pull_state):
    root, repo, _, source, test_log = sandbox
    journal = root / "state.json"
    branch = m.EXPECTED_BRANCH
    source.write_text("print('verified but response lost')\n", encoding="utf8")
    args(monkeypatch, root, repo, test_log)
    original_run = m.run
    calls = []
    visible = []

    def transport(argv, cwd, **kwargs):
        if argv[:3] == ("gh", "pr", "list"):
            return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(visible))
        if argv[:3] == ("gh", "pr", "create"):
            calls.append(argv)
            raise m.Held("lost original draft response")
        return original_run(argv, cwd, **kwargs)

    monkeypatch.setattr(m, "run", transport)
    with pytest.raises(m.Held, match="lost original draft response"):
        m.main()
    previous = journal.read_bytes()
    record = m.load(journal)["records"][-1]
    assert record["phase"] == "PR_CREATE_RESERVED" and len(calls) == 1
    commit = record["commit"]
    if pull_state != "OPEN":
        cmd(repo, "git", "push", "github", "--delete", branch)
    visible.append({"number": 691, "url": "https://github.com/tlyoon/MicroGen_AI_Web/pull/691",
                    "isDraft": False, "state": pull_state, "baseRefName": "main",
                    "headRefName": branch, "headRefOid": commit, "isCrossRepository": False})
    if pull_state == "CLOSED":
        with pytest.raises(m.Held, match="Original reserved pull request closed without merge"):
            m.resume(repo, journal, m.load(journal))
        assert journal.read_bytes() == previous
    else:
        result = m.resume(repo, journal, m.load(journal))
        assert result["phase"] == "COMPLETE" and result["pr"].endswith("/691")
        assert m.resume(repo, journal, m.load(journal)) is None
    assert len(calls) == 1
    assert m.upstream(repo, branch) == (commit if pull_state == "OPEN" else None)


def test_external_caller_can_resolve_attested_checkout_imports(tmp_path, monkeypatch):
    """Task Scheduler does not execute from the Git checkout; import still works."""
    import sys
    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if str(root) != entry])
    registry, bridge = m._trusted_package_import(root)
    assert str(root) not in sys.path
    assert registry.REGISTRY_PATH == root / m.REGISTRY
    assert callable(bridge._verified_merged_ci)


def test_source_proof_dependency_rejects_modified_verifier(sandbox):
    _, repo, _, _, _ = sandbox
    verifier = repo / "selenium_pipeline" / "recovery_registry.py"
    verifier.write_text("raise RuntimeError('uncertified source')\n", encoding="utf-8")
    with pytest.raises(m.Held, match="Proof module source pin changed: recovery_registry"):
        m._trusted_package_import(repo)
