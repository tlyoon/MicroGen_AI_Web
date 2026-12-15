"""Windows offline follow-up admission using real Git and GitHub-shaped evidence."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.test_yoga6_v7_verified_git_integration import args, cmd, m, sandbox
from tests.hp_ci_fixture_support_v1 import powershell_fixture_command


@pytest.fixture
def review(sandbox, monkeypatch):
    root, repo, cloud, source, log = sandbox
    journal = root / "state.json"
    source.write_text("original = True\n", encoding="utf8", newline="\n")
    args(monkeypatch, root, repo, log)
    m.main()
    original = m.load(journal)["records"][-1]
    branch = original["branch"]
    base = original["parent"]
    number = 691
    name = m.CI_WORKFLOW_NAME
    repo_id = {"full_name": m.EXPECTED_REPO, "id": 100}
    main = {"name": "main", "protected": True, "commit": {"sha": base}}
    protection = {"required_status_checks": {"strict": True, "contexts": sorted(m.CI_JOBS)},
                  "enforce_admins": {"enabled": True}, "required_linear_history": {"enabled": True},
                  "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False}}
    pull = {"number": number, "state": "open", "draft": True, "created_at": "2026-12-02T14:18:37Z",
            "head": {"ref": branch, "repo": repo_id}, "base": {"ref": "main", "sha": base, "repo": repo_id}}
    knobs = {"mode": "failure", "run": 42, "head_override": None, "fault": None}

    def read(_, endpoint):
        remote = m.upstream(repo, branch)
        ci_head = base if knobs["fault"] == "old" else remote
        run = {"id": knobs["run"], "run_attempt": 1, "workflow_id": 21, "name": name,
               "path": m.CI_WORKFLOW_PATH, "head_sha": ci_head, "head_branch": branch,
               "status": "in_progress" if knobs["mode"] == "pending" else "completed",
               "conclusion": None if knobs["mode"] == "pending" else knobs["mode"],
               "created_at": "2026-12-02T14:18:43Z", "event": "pull_request",
               "repository": repo_id, "head_repository": repo_id,
               "pull_requests": [{"number": number + (knobs["fault"] == "foreign_pr"),
                                  "head": {"sha": ci_head, "ref": branch, "repo": {"id": 100}},
                                  "base": {"ref": "main", "sha": base, "repo": {"id": 100}}}]}
        if endpoint == f"pulls/{number}":
            return {**deepcopy(pull), "head": {**pull["head"], "sha": knobs["head_override"] or remote}}
        if endpoint == "branches/main":
            return deepcopy(main)
        if endpoint == "branches/main/protection":
            return deepcopy(protection)
        if endpoint == "commits/main":
            return deepcopy(main["commit"])
        if endpoint.startswith("git/commits/"):
            sha = endpoint.rsplit("/", 1)[1]
            tree = cmd(repo, "git", "rev-parse", f"{sha}^{{tree}}")
            parents = cmd(repo, "git", "rev-list", "--parents", "-n", "1", sha).split()[1:]
            return {"tree": {"sha": tree}, "parents": [{"sha": value} for value in parents]}
        if endpoint == f"actions/workflows/{m.CI_WORKFLOW}":
            return {"id": 21, "name": name, "path": m.CI_WORKFLOW_PATH, "state": "active"}
        if endpoint.startswith("actions/runs?"):
            rows = [run]
            if knobs["fault"] == "pagination":
                return {"total_count": 101, "workflow_runs": rows}
            return {"total_count": 1, "workflow_runs": rows}
        if endpoint == f"actions/runs/{run['id']}":
            if knobs["fault"] == "rerun_during_jobs" and knobs.get("jobs_observed"):
                return {**run, "run_attempt": 2, "status": "queued", "conclusion": None}
            return run
        if endpoint == f"actions/runs/{run['id']}/attempts/1/jobs?per_page=100":
            knobs["jobs_observed"] = True
            jobs = [{"id": 410 + i, "run_id": run["id"], "run_attempt": 1, "name": job,
                     "workflow_name": name, "head_sha": base if knobs["fault"] == "job_sha" else ci_head,
                     "status": "completed", "conclusion": knobs["mode"] if i == 0 else "success"}
                    for i, job in enumerate(sorted(m.CI_JOBS))]
            return {"total_count": len(jobs), "jobs": jobs}
        raise AssertionError(endpoint)

    monkeypatch.setattr(m, "verify_ci_owner", lambda _: None)
    monkeypatch.setattr(m, "github_read", read)
    monkeypatch.setattr(m, "WINDOWS_SOURCE_TESTS", ("test_fixture.py",))

    def step(*, publish=False, owner_worktree=None):
        return m.continue_branch(repo, journal, m.load(journal), ci_recovery=True,
                                 publish=publish, owner_worktree=owner_worktree)

    return step, root, repo, cloud, journal, original, pull, main, protection, knobs


def edit(repair, *, passing=True):
    candidate = Path(repair["worktree"])
    (candidate / "tests").mkdir(exist_ok=True)
    (candidate / "tests" / "test_fixture.py").write_text(
        f"def test_original_fault():\n    assert {passing!r}\n", encoding="utf8", newline="\n")
    return candidate


@pytest.mark.parametrize(("mode", "fault", "status"), [
    ("pending", None, "AWAITING_PROTECTED_CI"),
    ("success", None, "AWAITING_PROTECTED_MERGE"),
    ("failure", "old", "CI_EVIDENCE_UNAVAILABLE"),
    ("failure", "job_sha", "mismatched exact-head"),
    ("failure", "foreign_pr", "not attributable"),
    ("failure", "pagination", "Incomplete exact-head"),
    ("failure", "rerun_during_jobs", "CI attempt changed"),
])
def test_only_exact_latest_authenticated_failure_can_open_repair(review, mode, fault, status):
    step, _, _, _, journal, _, _, _, _, knobs = review
    knobs.update(mode=mode, fault=fault)
    before = journal.read_bytes()
    if status.isupper():
        assert step()["status"] == status
    else:
        with pytest.raises(m.Held, match=status):
            step()
    assert journal.read_bytes() == before


def test_ci_reservation_requires_exact_owner_sid(tmp_path, monkeypatch):
    if sys.platform != "win32":
        pytest.skip("native SID guard")
    monkeypatch.setenv("COMPUTERNAME", "YOGA6")
    monkeypatch.setattr(m, "run", lambda *_: subprocess.CompletedProcess([], 0, stdout='"YOGA6\\User","S-1-5-18"\n'))
    with pytest.raises(m.Held, match="exact Yoga6 owner SID"):
        m.verify_ci_owner(tmp_path)


def test_only_exact_owner_pinned_legacy_receipt_can_use_original_fingerprint(review, monkeypatch):
    _, _, repo, _, _, original, _, _, _, _ = review
    legacy = {**original, "fingerprint": "1" * 64}
    legacy["commit"] = cmd(repo, "git", "commit-tree", legacy["tree"], "-p", legacy["parent"],
                           "-m", m.original_commit_message(legacy))
    with pytest.raises(m.Held, match="source receipt changed"):
        m.attest_original(repo, legacy)
    monkeypatch.setattr(m, "PR700", legacy["pr"])
    monkeypatch.setattr(m, "PR700_ORIGINAL", m.evidence_hash(legacy))
    m.attest_original(repo, legacy)
    with pytest.raises(m.Held, match="Owner-pinned original"):
        m.attest_original(repo, {**legacy, "completed_utc": m.now()})


@pytest.mark.parametrize("fault", ["pr_head", "log_missing", "log_mutated", "record_rewritten", "candidate_drift"])
def test_ci_followup_holds_original_or_tested_source_drift(review, fault):
    step, _, repo, _, journal, original, _, _, _, knobs = review
    repair = step()
    candidate = edit(repair)
    ready = step()
    assert ready["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    state = m.load(journal)
    if fault == "pr_head":
        knobs["head_override"] = original["parent"]
    elif fault == "log_missing":
        Path(original["test_log"]).unlink()
    elif fault == "log_mutated":
        Path(original["test_log"]).write_text("1 passed in 0.05s\n", encoding="utf8", newline="\n")
    elif fault == "record_rewritten":
        state["records"][-1]["completed_utc"] = "2026-12-03T09:30:00+00:00"
        m.save(journal, state)
    else:
        (candidate / "tests" / "test_fixture.py").write_text("changed after QA\n", encoding="utf8", newline="\n")
    before = journal.read_bytes()
    with pytest.raises(m.Held):
        step(publish=True)
    assert journal.read_bytes() == before
    assert m.upstream(repo, original["branch"]) == original["commit"]


@pytest.mark.parametrize("transport", ["before_update", "after_update"])
def test_interrupted_push_keeps_original_token_without_replay(review, monkeypatch, transport):
    step, _, repo, _, journal, original, _, _, _, knobs = review
    repair = step()
    edit(repair)
    ready = step()
    push = m.push_ci_update
    observed = []

    def interrupt(*argv):
        observed.append(argv)
        if transport == "after_update":
            push(*argv)
        raise m.Held("Interrupted owner push")

    monkeypatch.setattr(m, "push_ci_update", interrupt)
    with pytest.raises(m.Held, match="Interrupted owner push"):
        step(publish=True)
    if transport == "before_update":
        with pytest.raises(m.Held, match="uncertain"):
            step(publish=True)
        assert m.upstream(repo, original["branch"]) == original["commit"]
    else:
        knobs["mode"] = "pending"
        assert step()["status"] == "AWAITING_PROTECTED_CI"
        assert m.upstream(repo, original["branch"]) == ready["commit"]
    assert len(observed) == 1
    state = m.load(journal)
    assert state["records"] == [original]
    assert state["ci_followups"][0]["token"] == repair["token"]
    assert cmd(repo, "git", "rev-parse", "HEAD") == original["commit"]


def test_local_ci_failure_is_held_and_changed_candidate_can_recover(review):
    step, _, _, _, journal, original, _, _, _, _ = review
    repair = step()
    edit(repair, passing=False)
    failed = step()
    assert failed["status"] == "CI_REPAIR_AUTHOR"
    assert "1 failed" in Path(failed["test_log"]).read_text()
    before = journal.read_bytes()
    assert step()["token"] == repair["token"]
    assert journal.read_bytes() == before
    edit(repair)
    assert step()["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    assert m.load(journal)["records"] == [original]


def test_interrupted_qa_receipt_reconciles_without_repeating_pytest(review, monkeypatch):
    step, _, repo, _, journal, original, _, _, _, _ = review
    edit(step())
    finish = m.qa_finalize

    def interrupt(*_):
        raise TimeoutError("interrupted after durable pytest exit")

    monkeypatch.setattr(m, "qa_finalize", interrupt)
    with pytest.raises(TimeoutError):
        step()
    assert m.load(journal)["ci_followups"][0]["events"][-1]["kind"] == "TEST_RESERVED"
    monkeypatch.setattr(m, "qa_finalize", finish)
    monkeypatch.setattr(m, "qa_execute", lambda *_: pytest.fail("duplicate pytest"))
    assert step()["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    assert sum(event["kind"] == "TEST_RESERVED"
               for event in m.load(journal)["ci_followups"][0]["events"]) == 1
    assert m.upstream(repo, original["branch"]) == original["commit"]


def test_interrupted_commit_reconciles_without_another_test_or_commit(review, monkeypatch):
    step, _, _, _, journal, original, _, _, _, _ = review
    repair = step()
    candidate = edit(repair)
    persist = m.save

    def interrupt(path, state):
        if path == journal and state["ci_followups"][0]["events"][-1]["kind"] == "COMMITTED":
            raise TimeoutError("interrupted after Git commit")
        persist(path, state)

    monkeypatch.setattr(m, "save", interrupt)
    with pytest.raises(TimeoutError):
        step()
    head = cmd(candidate, "git", "rev-parse", "HEAD")
    assert head != original["commit"]
    monkeypatch.setattr(m, "save", persist)
    assert step()["commit"] == head
    events = m.load(journal)["ci_followups"][0]["events"]
    assert [event["kind"] for event in events] == ["TEST_RESERVED", "TEST_PASSED", "INDEXED", "COMMITTED"]


def test_pending_rerun_pauses_existing_task_and_cannot_publish(review):
    step, _, _, _, journal, _, _, _, _, knobs = review
    edit(step())
    assert step()["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    original = journal.read_bytes()
    knobs.update(run=43, mode="pending")
    assert step()["status"] == "AWAITING_PROTECTED_CI"
    with pytest.raises(m.Held, match="superseded"):
        step(publish=True)
    assert journal.read_bytes() == original


def test_completed_rerun_creates_distinct_repair_without_replaying_old_reservation(review):
    step, _, _, _, journal, original, _, _, _, knobs = review
    first = step()
    knobs.update(run=43)
    second = step()
    assert second["status"] == "CI_REPAIR_AUTHOR" and second["token"] != first["token"]
    state = m.load(journal)
    assert state["records"] == [original]
    assert state["ci_followups"][0]["events"][-1]["kind"] == "SUPERSEDED"
    assert step()["token"] == second["token"]


@pytest.mark.parametrize("drift", [False, True])
def test_owner_nominated_source_is_imported_without_changing_its_worktree(review, monkeypatch, drift):
    step, root, repo, _, journal, original, _, _, _, _ = review
    private_branch = "work/yoga6-v11-ci-followup-recovery-20261203"
    nominated = root / "nominated"
    cmd(repo, "git", "worktree", "add", "-b", private_branch, nominated, original["commit"])
    edit({"worktree": str(nominated)})
    path = nominated / "tests/test_fixture.py"
    expected = m.sha(path)
    monkeypatch.setattr(m, "PR700", original["pr"])
    monkeypatch.setattr(m, "PR700_ORIGINAL", m.evidence_hash(original))
    if drift:
        import_source = m.stage_owner_ci_fix
        def change_then_import(*argv):
            path.write_text("changed after reservation\n", encoding="utf8", newline="\n")
            import_source(*argv)
        monkeypatch.setattr(m, "stage_owner_ci_fix", change_then_import)
        with pytest.raises(m.Held, match="Owner repair source changed"):
            step(owner_worktree=nominated)
        assert not m.load(journal)["ci_followups"][0]["events"]
        return
    ready = step(owner_worktree=nominated)
    assert ready["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    state = m.load(journal)
    assert state["records"] == [original]
    row = state["ci_followups"][0]
    assert row["reservation"]["owner_files"] == {"tests/test_fixture.py": expected}
    assert cmd(nominated, "git", "rev-parse", "HEAD") == original["commit"]
    assert m.sha(path) == expected


@pytest.mark.parametrize("fault", [None, "failed_main_ci", "overlapping_source"])
def test_certified_main_advance_preserves_hp_and_original_feature_ancestry(review, monkeypatch, fault):
    step, root, repo, _, journal, original, _, main, _, _ = review
    protected = root / "upstream"
    fork, old = original["parent"], original["commit"]
    protected_branch = "fix/hp-upstream"
    cmd(repo, "git", "worktree", "add", "-b", protected_branch, protected, fork)
    name = "selenium_pipeline/sample.py" if fault == "overlapping_source" else "selenium_pipeline/hp.py"
    (protected / name).write_text("hp_behavior = True\n", encoding="utf8", newline="\n")
    cmd(protected, "git", "add", name)
    cmd(protected, "git", "commit", "-m", "HP source")
    feature = cmd(protected, "git", "rev-parse", "HEAD")
    tip = cmd(repo, "git", "commit-tree", feature + "^{tree}", "-p", fork, "-m", "Protected squash")
    cmd(repo, "git", "push", "github", f"{tip}:refs/heads/main")
    main["commit"]["sha"] = tip
    merged_pr = {"number": 692, "state": "closed", "draft": False, "merged_at": "2026-12-03T02:00:00Z",
                 "merge_commit_sha": tip, "created_at": "2026-12-02T21:00:00Z",
                 "head": {"sha": feature, "ref": protected_branch, "repo": {"full_name": m.EXPECTED_REPO}},
                 "base": {"ref": "main"}}
    read = m.github_read

    def api(root, endpoint):
        if endpoint == f"commits/{tip}/pulls?per_page=100":
            return [merged_pr]
        if endpoint == "pulls/692":
            return merged_pr
        if endpoint.startswith(f"actions/runs?head_sha={feature}&"):
            run = {"id": 79, "workflow_id": 21, "name": m.CI_WORKFLOW_NAME, "path": m.CI_WORKFLOW_PATH,
                   "head_sha": feature, "head_branch": protected_branch, "event": "pull_request",
                   "created_at": "2026-12-02T22:00:00Z", "status": "completed", "run_attempt": 1,
                   "conclusion": "failure" if fault == "failed_main_ci" else "success"}
            return {"total_count": 1, "workflow_runs": [run]}
        if endpoint == "actions/runs/79/attempts/1/jobs?per_page=100":
            jobs = [{"name": name, "id": index, "status": "completed", "conclusion": "success",
                     "run_id": 79, "head_sha": feature, "workflow_name": m.CI_WORKFLOW_NAME}
                    for index, name in enumerate(sorted(m.CI_JOBS), 1)]
            return {"total_count": len(jobs), "jobs": jobs}
        return read(root, endpoint)

    monkeypatch.setattr(m, "github_read", api)
    if fault:
        why = "did not fully pass" if fault == "failed_main_ci" else "source conflict"
        with pytest.raises((m.Held, ValueError), match=why):
            step()
        assert m.upstream(repo, original["branch"]) == old
        return
    task = step()
    assert task["status"] == "CI_REPAIR_AUTHOR"
    candidate = edit(task)
    assert (candidate / name).read_text() == "hp_behavior = True\n"
    ready = step()
    assert ready["status"] == "CI_FIX_READY_FOR_OWNER_UPDATE"
    update = step(publish=True)["commit"]
    assert cmd(repo, "git", "rev-list", "--parents", "-n", "1", update + "^").split()[1:] == [old, tip]
    assert cmd(repo, "git", "show", f"{update}:{name}") == "hp_behavior = True"
    row = m.load(journal)["ci_followups"][0]
    assert row["reservation"]["protected_main"]["windows_run"] == 79
    assert [event["kind"] for event in row["events"][:2]] == ["SYNC_RESERVED", "SYNCED"]
    assert cmd(repo, "git", "rev-parse", "HEAD") == old


def test_publication_requires_main_protection(review):
    step, _, repo, _, _, original, _, _, protection, _ = review
    edit(step())
    step()
    protection["allow_force_pushes"]["enabled"] = True
    with pytest.raises(m.Held, match="mandatory Windows CI policy"):
        step(publish=True)
    assert m.upstream(repo, original["branch"]) == original["commit"]


def test_push_refuses_deleted_feature_ref_even_after_preflight(review, monkeypatch):
    step, _, repo, _, _, original, _, _, _, _ = review
    edit(step())
    step()
    publish = m.push_ci_update

    def delete_then_push(*argv):
        cmd(repo, "git", "push", "github", "--delete", original["branch"])
        publish(*argv)

    monkeypatch.setattr(m, "push_ci_update", delete_then_push)
    with pytest.raises(m.Held, match="Command failed"):
        step(publish=True)
    assert m.upstream(repo, original["branch"]) is None


@pytest.mark.parametrize("autocrlf", ["true", "false"])
def test_failed_followup_gets_distinct_task_then_verified_merge_rolls_over(review, autocrlf):
    step, _, repo, _, journal, original, pull, main, _, knobs = review
    from selenium_pipeline.recovery_registry import lookup_mechanism
    assert lookup_mechanism("hosted_windows_test_fixture",
        "GIT_FIXTURE_SECOND_FOLLOWUP_NORMALIZES_IDENTICAL_REWRITE_AWAY") == "GENUINE_DISTINCT_FIXTURE_EDIT_UNDER_BOTH_AUTOCRLF_MODES"
    cmd(repo, "git", "config", "--local", "core.autocrlf", autocrlf)
    edit(step())
    first = step()
    assert step(publish=True)["commit"] == first["commit"]
    knobs.update(run=43)
    task = step()
    assert task["status"] == "CI_REPAIR_AUTHOR" and task["token"] != first["token"]
    assert task["failure"]["head"] == first["commit"]
    candidate = Path(task["worktree"])
    # The preceding repair already added the passing test. Rewriting its
    # identical LF content after a CRLF checkout makes status report a raw
    # change which Git add normalizes away. Make a real distinct source edit.
    fixture = candidate / "tests" / "test_fixture.py"
    assert fixture.read_text(encoding="utf8") == "def test_original_fault():\n    assert True\n"
    fixture.write_text("def test_original_fault():\n    assert True\n\n# Distinct second repair.\n",
                       encoding="utf8", newline="\n")
    (candidate / "tests" / "test_extra.py").write_text("next_change = True\n", encoding="utf8", newline="\n")
    assert set(m.inventory(candidate)) == {"tests/test_fixture.py", "tests/test_extra.py"}
    second = step()
    assert step(publish=True)["commit"] == second["commit"]
    knobs.update(run=44, mode="success")
    assert step()["status"] == "AWAITING_PROTECTED_MERGE"
    merge = cmd(repo, "git", "commit-tree", second["commit"] + "^{tree}", "-p", original["parent"], "-m", "Protected squash")
    cmd(repo, "git", "push", "github", f"{merge}:refs/heads/main")
    pull.update(state="closed", draft=False, merged=True, merged_at="2026-12-03T14:15:00Z", merge_commit_sha=merge)
    main["commit"]["sha"] = merge
    result = step()
    assert result["status"] == "ROLLED_OVER" and result["base"] == merge
    assert result["dispatched_task"]["head"] == merge
    state = m.load(journal)
    assert state["records"] == [original]
    assert state["rollovers"][-1]["proof"]["windows_run"] == 44
    assert cmd(repo, "git", "rev-parse", original["branch"]) == original["commit"]


def test_original_174_registry_entries_remain_byte_equivalent():
    path = Path(__file__).resolve().parents[1] / m.REGISTRY
    registry = json.loads(path.read_bytes())
    assert m.evidence_hash(registry["entries"][:174]) == "6e94ba0c9dd66910e4c83ad3c443995ba038bcf6d99d2f154203e1142c96667d"
    assert len(registry["entries"]) >= 176
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    prefix = raw.split(b',\n    {\n      "id": "YOGA6_V11_EXACT_HEAD_WINDOWS_CI_FAILURE_20261203"', 1)[0]
    assert hashlib.sha256(prefix).hexdigest() == "33fa8411496cf1b646dfa368ba968be3ee0e74b7ee1d35dcd726682fd83158ae"


@pytest.mark.skipif(sys.platform != "win32", reason="native PowerShell receipt and budget")
@pytest.mark.parametrize(("mode", "daily", "lifetime", "settled"), [
    ("pending", 1, 13, False),
    ("daily", 10, 22, True),
    ("lifetime", 0, 64, True),
    ("mutated", None, None, None),
    ("refusal", None, None, None),
])
def test_owner_sidecar_charged_without_renumbering_or_uncertain_replay(tmp_path, mode, daily, lifetime, settled):
    script = Path(__file__).resolve().parents[1] / "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
    functions = script.read_text(encoding="utf8").split("function Reconcile-OwnerCILaunch", 1)[1]
    functions = "function Reconcile-OwnerCILaunch" + functions.split("function Fingerprint", 1)[0]
    reservation = b"x" * 578 + b"\r\n"
    result = b"\r\nEXIT=0\r\nEND=2026-12-03T08:00:00.0000000+08:00\r\n"
    (tmp_path / "launch_receipt.txt").write_bytes(reservation + (b"" if mode == "pending" else result))
    (tmp_path / "ledger.json").write_text("{}", encoding="utf8", newline="\n")
    (tmp_path / "codex_output.log").write_text("fixture execution\n", encoding="utf8", newline="\n")
    driver = tmp_path / "test.ps1"
    driver.write_text(r"""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$statePath=Join-Path $PSScriptRoot 'ledger.json'
$Mode='Run'
$maxPerDay=10
$maxTotal=64
$ownerCIReceiptPrefixSHA=$env:TEST_CI_RESERVATION
function Get-FileHash {
    param([string]$LiteralPath,[string]$Algorithm)
    $h=[Security.Cryptography.SHA256]::Create()
    try { $digest=[BitConverter]::ToString($h.ComputeHash([IO.File]::ReadAllBytes($LiteralPath))).Replace('-','') }
    finally {$h.Dispose()}
    [pscustomobject]@{Hash=$digest}
}
function Persist($value){[IO.File]::WriteAllText($statePath,($value|ConvertTo-Json -Depth 8))}
function ProviderBlock($path){$env:TEST_CI_MODE -ceq 'refusal'}
function Refuse($reason,$log){throw $reason}
""" + functions + r"""
$ledger=@{launches=12;day='2026-12-02';per_day=3;quota_history=@('original-quota')}
$ledger.owner_ci_launch=@{receipt_prefix_sha256=$ownerCIReceiptPrefixSHA;native_launches=12;local_day='2026-12-03';charged=1}
$day='2026-12-03'
switch($env:TEST_CI_MODE){
    'daily' {$ledger.launches=21;$ledger.day=$day;$ledger.per_day=9}
    'lifetime' {$ledger.launches=63;$day='2026-12-04'}
    'mutated' {$ledger.owner_ci_launch.receipt_prefix_sha256='forged'}
}
$ready=Reconcile-OwnerCILaunch $ledger $PSScriptRoot
$budget=Combined-LaunchBudget $ledger $day
@{settled=$ready;daily=$budget.daily;lifetime=$budget.lifetime;native=$ledger.launches;
  prior=$ledger.quota_history[0]}|ConvertTo-Json -Compress
""", encoding="utf8", newline="\n")
    process = subprocess.run(
        powershell_fixture_command(driver),
        env={**os.environ, "TEST_CI_MODE": mode, "TEST_CI_RESERVATION": hashlib.sha256(reservation).hexdigest().upper()},
        capture_output=True, text=True, timeout=30)
    if mode in {"mutated", "refusal"}:
        assert process.returncode == 1 and ("changed" if mode == "mutated" else "safety refusal") in process.stderr
    else:
        assert process.returncode == 0, (process.stdout, process.stderr)
        assert json.loads(process.stdout) == {
            "settled": settled, "daily": daily, "lifetime": lifetime, "native": lifetime - 1,
            "prior": "original-quota"}


@pytest.mark.skipif(sys.platform != "win32", reason="native PowerShell owner quota")
@pytest.mark.parametrize(("state", "settled"), [
    ("MODEL_STARTED", False),
    ("LAUNCH_WRAPPER_EXCEPTION_UNCERTAIN", True),
])
def test_session14_charge_is_distinct_and_wrapper_system_exit_needs_native_zero(tmp_path, state, settled):
    import re

    script = Path(__file__).resolve().parents[1] / "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
    source = script.read_text(encoding="utf8")
    functions = source[source.index("function Reconcile-OwnerSession14"):source.index("function Fingerprint")]
    fields = re.findall(r"'([a-z0-9_]+)'", functions.split("$fields=@(", 1)[1].split(")", 1)[0])
    start = {name: f"fixture-{name}" for name in fields}
    start.update(start_local="2026-12-03T16:29:50+08:00", session=14, model_pid=1234,
                 resume_only_no_model_replay=True)
    digest = hashlib.sha256("|".join(str(start[key]) for key in fields).encode()).hexdigest().upper()
    command = b"fixture command"
    function = functions.replace("DA9129D1291F5CECD3315D5AA8A6D3C0C58D0D2D8C94FE3C9E71C282F5B87D8C", digest)
    function = function.replace("B36E23BA0BB42AFAFB609B174772E4CD4C326FC21E295E5CBC98383C73C83020",
                                hashlib.sha256(command).hexdigest().upper())
    (tmp_path / "cmd_provenance.json").write_bytes(command)
    receipt = {**start, "state": state}
    if settled:
        receipt.update(cli_exit=0, end_local="2026-12-03T17:29:50+08:00", wrapper_exception_type="SystemExit")
        for name, key in (("stdout.log", "stdout_sha256"), ("stderr.log", "stderr_sha256"),
                          ("last_message.md", "last_message_sha256")):
            data = f"fixture {name}".encode()
            (tmp_path / name).write_bytes(data)
            receipt[key] = hashlib.sha256(data).hexdigest().upper()
    (tmp_path / "launch_receipt.json").write_text(json.dumps(receipt), encoding="utf-8", newline="\n")
    driver = tmp_path / "quota.ps1"
    driver.write_text(r"""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$Mode='Check'
$maxTotal=64
$maxPerDay=10
function ProviderBlock($path){return $false}
function Get-FileHash($LiteralPath,$Algorithm){
    $h=[Security.Cryptography.SHA256]::Create()
    try {[pscustomobject]@{Hash=[BitConverter]::ToString($h.ComputeHash([IO.File]::ReadAllBytes($LiteralPath))).Replace('-','')}}
    finally {$h.Dispose()}
}
""" + function + r"""
$ledger=@{launches=12;day='2026-12-02';per_day=3;owner_ci_launch=@{local_day='2026-12-03';charged=1}}
$ready=Reconcile-OwnerSession14 $ledger $PSScriptRoot
$budget=Combined-LaunchBudget $ledger '2026-12-03'
@{ready=$ready;lifetime=$budget.lifetime;daily=$budget.daily;native=$ledger.launches}|ConvertTo-Json -Compress
""", encoding="utf-8", newline="\n")
    result = subprocess.run(powershell_fixture_command(driver),
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert json.loads(result.stdout) == {"ready": settled, "lifetime": 14, "daily": 2, "native": 12}


@pytest.mark.skipif(sys.platform != "win32", reason="native PowerShell dispatch")
@pytest.mark.parametrize("restart", ["settled", "uncertain"])
def test_native_dispatch_reserves_distinct_ci_task_once(tmp_path, restart):
    script = Path(__file__).resolve().parents[1] / "scripts/Invoke-Yoga6LongHorizonCodexAutoV8.ps1"
    source = script.read_text(encoding="utf8")
    functions = source[source.index("function Stamp"):source.index("\ntry {")]
    driver = tmp_path / "dispatch.ps1"
    driver.write_text(r"""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$root=$PSScriptRoot
$repo=$root
$prompt=$PSCommandPath
$initial=Join-Path $root 'initial.txt'
[IO.File]::WriteAllText($initial, "EXIT=0")
$initialLog=Join-Path $root 'initial.log'
$statePath=Join-Path $root 'ledger.json'
$integrator=$PSCommandPath
$integrationState=$statePath
$baseline='baseline'
$Mode='Run'
$OwnerConfirmedReset=$false
$maxTotal=64
$maxPerDay=10
$python='Invoke-IntegrationProbe'
$runner='Invoke-AuthoringProbe'
$candidate=Join-Path $root 'repair'
$branch='work/yoga6-outcome-longhorizon-v11'
$token='a'*64
New-Item -ItemType Directory -Force -Path $candidate|Out-Null
function Get-FileHash {
    param([string]$LiteralPath,[string]$Algorithm)
    $h=[Security.Cryptography.SHA256]::Create()
    try { $digest=[BitConverter]::ToString($h.ComputeHash([IO.File]::ReadAllBytes($LiteralPath))).Replace('-','') }
    finally {$h.Dispose()}
    [pscustomobject]@{Hash=$digest}
}
$integratorHash=(Get-FileHash -LiteralPath $integrator).Hash
function Get-CimInstance {}
function git {
    $global:LASTEXITCODE=0
    if($args -contains 'branch'){$branch}
}
function Invoke-IntegrationProbe {
    $global:LASTEXITCODE=0
    @{status='CI_REPAIR_AUTHOR';branch=$branch;token=$token;worktree=$candidate;
      repair_branch=('work/yoga6-ci-'+$token.Substring(0,16));failure=@{run=42}}|ConvertTo-Json -Compress
}
function Invoke-AuthoringProbe {
    if($args[[Array]::IndexOf($args,'--cd')+1] -cne $candidate){throw 'Authoring escaped reserved isolated source'}
    $journal=Get-Content -Raw -LiteralPath $statePath|ConvertFrom-Json
    if($journal.last.state -cne 'LAUNCH_RESERVED' -or $journal.ci_author_history[0].token -cne $token){
        throw 'Authoring began before durable reservation'
    }
    Add-Content -LiteralPath (Join-Path $root 'invoked.txt') 'actual fixture dispatch'
    $global:LASTEXITCODE=0
}
""" + functions + r"""
try { Invoke-ContinuationCycle }
catch { [Console]::Error.WriteLine($_.Exception.Message); exit 2 }
""", encoding="utf8", newline="\n")
    command = powershell_fixture_command(driver)
    first = subprocess.run(command, capture_output=True, text=True, timeout=30)
    assert first.returncode == 0, (first.stdout, first.stderr)
    receipt = tmp_path / "auto_1" / "launch_receipt.txt"
    text = receipt.read_text(encoding="utf-8-sig")
    assert "MODE=REPAIR_EXACT_HEAD_WINDOWS_CI" in text and "COMBINED_LIFETIME_CHARGED=1" in text
    assert len((tmp_path / "invoked.txt").read_text().splitlines()) == 1
    if restart == "uncertain":
        receipt.write_text(text.replace("EXIT=0", "OUTCOME_UNCERTAIN"), encoding="utf8", newline="\n")
    second = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if restart == "uncertain":
        assert second.returncode == 2 and "outcome uncertain" in second.stderr
    else:
        assert second.returncode == 0 and "CI_REPAIR_EXHAUSTED" in second.stdout
    assert len((tmp_path / "invoked.txt").read_text().splitlines()) == 1
    assert not (tmp_path / "auto_2").exists()
