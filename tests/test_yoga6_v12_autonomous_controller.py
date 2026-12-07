"""Provider-free tests of protected-merge and future-session continuation gates."""
import importlib.util
import json
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / "scripts" / "Yoga6ProtectedMergeAutoV1.py"
spec = importlib.util.spec_from_file_location("y6_merge_gate_under_test", SOURCE)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
BRANCH = "work/yoga6-outcome-longhorizon-v12"
SHA = "a" * 40
REPO = "tlyoon/MicroGen_AI_Web"


def pull(*, draft=False, merged=False, branch=BRANCH, head=SHA, repo=REPO):
    return {
        "number": 707, "state": "closed" if merged else "open",
        "draft": draft, "merged": merged,
        "head": {"ref": branch, "sha": head, "repo": {"full_name": repo}},
        "base": {"ref": "main", "repo": {"full_name": REPO}},
    }


def test_different_ci_state_is_never_permission_to_merge():
    for status in ("AWAITING_PROTECTED_CI", "CI_FAILED", "CI_SERVICE_UNAVAILABLE",
                   "PENDING_SOURCE_TEST", "CI_REPAIR_AUTHOR", "HELD"):
        assert gate.action_for(status, BRANCH, pull(), 707) == "NO_GITHUB_WRITE"


def test_wrong_pr_identity_cannot_trigger_auto_merge():
    assert gate.action_for("AWAITING_PROTECTED_MERGE", BRANCH, pull(), 708) == "NO_GITHUB_WRITE"


def test_ready_and_merge_gates_are_explicit():
    assert gate.action_for("AWAITING_PROTECTED_MERGE", BRANCH, pull(draft=True), 707) == "MARK_READY"
    assert gate.action_for("AWAITING_PROTECTED_MERGE", BRANCH, pull(), 707) == "REQUEST_AUTO_MERGE"
    assert gate.action_for("AWAITING_PROTECTED_MERGE", "main", pull(), 707) == "NO_GITHUB_WRITE"


def setup_fake(monkeypatch, tmp_path, *, start="AWAITING_PROTECTED_MERGE", draft=True,
               reject_merge=False, foreign=False, live_head=SHA, rechecked_head=SHA):
    repo = tmp_path / "repo"
    repo.mkdir()
    ledger = tmp_path / "integration.json"
    ledger.write_text(json.dumps({"records": [
        {"phase": "COMPLETE", "branch": BRANCH,
         "pr": "https://github.com/tlyoon/MicroGen_AI_Web/pull/707"}]}))
    flags = {"ready": not draft, "merged": False, "calls": []}
    states = iter([
        {"status": start, "branch": BRANCH, "pr": 707, "head": SHA},
        {"status": "AWAITING_PROTECTED_MERGE", "branch": BRANCH,
         "pr": 707, "head": rechecked_head},
        {"status": "ROLLED_OVER"},
    ])
    def integrator(*_):
        return next(states)
    def command(args, cwd):
        flags["calls"].append(tuple(args))
        if args[:3] == ["git", "branch", "--show-current"]:
            return BRANCH
        if args[:2] == ["gh", "api"]:
            return json.dumps(pull(draft=not flags["ready"], merged=flags["merged"], head=live_head,
                                   repo="foreign/Other" if foreign else REPO))
        if args[:3] == ["gh", "pr", "ready"]:
            flags["ready"] = True
            return ""
        if args[:3] == ["gh", "pr", "merge"]:
            if reject_merge:
                raise gate.Held("PROTECTION_REJECTED")
            flags["merged"] = True
            return ""
        raise AssertionError(args)
    monkeypatch.setattr(gate, "integrator_state", integrator)
    monkeypatch.setattr(gate, "command", command)
    return repo, ledger, flags


def test_auto_resume_requests_only_normal_protected_github_merge(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path)
    result = gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert result["status"] == "ROLLED_OVER"
    assert result["action"] == "PROTECTED_MERGE_CONFIRMED"
    assert flags["merged"]
    gh = [call for call in flags["calls"] if call and call[0] == "gh"]
    assert any(call[:3] == ("gh", "pr", "ready") for call in gh)
    merge, = [call for call in gh if call[:3] == ("gh", "pr", "merge")]
    assert merge[merge.index("--match-head-commit") + 1] == SHA
    assert not any("--admin" in call or "--bypass" in call for call in gh)


def test_protection_denial_keeps_code_and_model_unmodified(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path, draft=False, reject_merge=True)
    result = gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert result == {"status": "PROTECTED_MERGE_PENDING", "action": "NO_OVERRIDE"}
    assert flags["merged"] is False


def test_foreign_repository_fails_closed_before_any_github_write(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path, foreign=True)
    with pytest.raises(gate.Held, match="GITHUB_PR_IDENTITY_CHANGED"):
        gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert not any(x[:3] in (("gh", "pr", "ready"), ("gh", "pr", "merge"))
                   for x in flags["calls"])


def test_new_pr_head_cannot_inherit_green_windows_attempt(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path, live_head="b" * 40)
    with pytest.raises(gate.Held, match="HEAD_CHANGED_SINCE_WINDOWS_CI"):
        gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert not any(x[:2] == ("gh", "pr") for x in flags["calls"])


def test_recheck_must_attest_the_same_pr_head_before_merge(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path, draft=False, rechecked_head="b" * 40)
    with pytest.raises(gate.Held, match="WINDOWS_CI_ATTESTATION_CHANGED"):
        gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert not any(x[:2] == ("gh", "pr") for x in flags["calls"])


def test_uncertain_native_merge_is_not_replayed_after_restart(monkeypatch, tmp_path):
    repo, ledger, flags = setup_fake(monkeypatch, tmp_path, draft=False, reject_merge=True)
    assert gate.cycle(repo, ledger, tmp_path / "integrator.py")["status"] == "PROTECTED_MERGE_PENDING"
    assert len(list(tmp_path.glob("v12_pr*_merge.intent.json"))) == 1
    monkeypatch.setattr(gate, "integrator_state", lambda *_: {
        "status": "AWAITING_PROTECTED_MERGE", "branch": BRANCH, "pr": 707, "head": SHA,
    })
    with pytest.raises(gate.Held, match="PROTECTED_MUTATION_UNCERTAIN_NO_REPLAY"):
        gate.cycle(repo, ledger, tmp_path / "integrator.py")
    assert sum(call[:3] == ("gh", "pr", "merge") for call in flags["calls"]) == 1
