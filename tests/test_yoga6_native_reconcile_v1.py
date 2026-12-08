"""Protected-history and NTFS cutover faults in independent Windows sandboxes."""
import copy
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from unittest.mock import Mock

import pytest

from scripts import yoga6_native_reconcile_v1 as reconcile
from selenium_pipeline import development_session_bootstrap_v2 as bootstrap
from selenium_pipeline.recovery_registry import lookup_mechanism

SOURCE = Path(__file__).resolve().parents[1]
GIT_EXE = shutil.which("git")
TEST = "tests/test_source_only_fixture.py"
REVIEW = "development_specs/change_reviews/native_fixture.json"
STARTED = "2026-12-07T02:00:00Z"
COMPLETED = "2026-12-07T03:00:00Z"
MERGED = "2026-12-07T03:30:00Z"
pytestmark = pytest.mark.skipif(os.name != "nt" or not GIT_EXE, reason="Windows Git and NTFS required")


def git(repo, *args, data=None):
    result = subprocess.run([GIT_EXE, "-C", str(repo), *args], input=data,
                            capture_output=True, check=True, timeout=40)
    return result.stdout.decode().strip()


def put(repo, name, body):
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)


def snapshot(repo, note):
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", note)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture(scope="module")
def history(tmp_path_factory):
    remote = tmp_path_factory.mktemp("protected")
    git(remote, "init", "-qb", "main")
    git(remote, "config", "core.autocrlf", "false")
    git(remote, "config", "user.name", "Isolated Windows fixture")
    git(remote, "config", "user.email", "fixture@example.invalid")
    put(remote, "README.md", b"Fixture genesis\n")
    genesis = snapshot(remote, "genesis")
    # Keep every trusted hash-graph source present in isolated native tests.
    proof_sources = runpy.run_path(str(SOURCE / reconcile.PIN_POLICY))["PROOF_SOURCES"]
    sources = set(reconcile.PACKAGE) | set(proof_sources) | {reconcile.ANCHOR, reconcile.PIN_POLICY,
                                        "scripts/Run-Yoga6LongHorizonV10-Guard.ps1"}
    for name in sources:
        put(remote, name, (SOURCE / name).read_bytes())
    from tests.test_registry_pin_dependency_graph import registry_with_room_for_one_fixture_rule

    put(remote, reconcile.REGISTRY, registry_with_room_for_one_fixture_rule(SOURCE / reconcile.REGISTRY))
    put(remote, TEST, b"assert 0 == 0\n")
    put(remote, REVIEW, json.dumps({"schema_version": 1, "kind": "new_capability",
                                   "summary": "fixture initial runtime", "independent_test": TEST}).encode())
    prompt = b"fixture owned prompt\n"
    guard_path = remote / reconcile.GUARD
    guard = guard_path.read_bytes().replace(
        b"F52EB8E986DF905E96A1236B5181F9181DEB95664864495BB6AE78C71049B2EE",
        reconcile.sha(prompt).upper().encode())
    guard_path.write_bytes(guard)
    snapshot(remote, "enroll initial runtime")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run([sys.executable, str(SOURCE / reconcile.PIN_POLICY), "--repo", str(remote),
                    "--repair-existing-pins"], capture_output=True, check=True, env=env)
    git(remote, "add", "-A")
    git(remote, "commit", "--amend", "--no-edit", "-q")
    baseline = git(remote, "rev-parse", "HEAD")
    put(remote, "docs/concurrent.md", b"independent PR landed first\n")
    intervening = snapshot(remote, "intervening independent PR")
    put(remote, TEST, b"assert 1 + 1 == 2\n")
    put(remote, REVIEW, json.dumps({"schema_version": 1, "kind": "refactor",
                                   "summary": "fixture reviewed change", "independent_test": TEST}).encode())
    registry = json.loads((remote / reconcile.REGISTRY).read_bytes())
    rule = {**registry["entries"][-1], "id": "YOGA6_RUNTIME_WINDOWS_FIXTURE",
            "signature": "YOGA6_SECOND_RUNTIME_FIXTURE",
            "verification_test": TEST}
    updater = runpy.run_path(str(SOURCE / reconcile.PIN_POLICY))
    updater["append_reviewed_rule"](remote, rule)
    subprocess.run([sys.executable, str(SOURCE / reconcile.PIN_POLICY), "--repo", str(remote),
                    "--sync-reviewed-append"], capture_output=True, check=True, env=env)
    first = snapshot(remote, "first runtime squash")
    put(remote, "docs/independent.md", b"another independent PR landed first\n")
    middle = snapshot(remote, "second independent PR")
    put(remote, TEST, b"assert 2 + 2 == 4\n")
    review = json.loads((remote / REVIEW).read_bytes())
    review["summary"] = "second independently reviewed runtime change"
    put(remote, REVIEW, json.dumps(review).encode())
    controller = remote / reconcile.CONTROLLER
    controller.write_bytes(controller.read_bytes() + b"\n# Second isolated runtime update.\n")
    second = snapshot(remote, "second runtime squash")
    changes = [(101, genesis, baseline), (103, baseline, intervening), (102, intervening, first),
               (105, first, middle), (104, middle, second)]
    return remote, prompt, baseline, intervening, first, middle, second, changes


class Server:
    def __init__(self, repo, main, changes):
        self.main = main
        self.prs = {}
        self.resources = {}
        self.calls = []
        self.override = {}
        self.replies = {}
        self.resources["actions/workflows/microgen-reliability-tests.yml"] = {
            "id": 81, "name": reconcile.WORKFLOW_NAME, "path": reconcile.WORKFLOW, "state": "active"}
        self.resources["branches/main/protection"] = {
            "required_status_checks": {"strict": True, "contexts": sorted(reconcile.JOBS),
                "checks": [{"context": j, "app_id": 15368} for j in sorted(reconcile.JOBS)]},
            "enforce_admins": {"enabled": True}, "required_linear_history": {"enabled": True},
            "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False}}
        for number, parent, commit in changes:
            tree = git(repo, "rev-parse", commit + "^{tree}")
            head = git(repo, "commit-tree", tree, "-p", parent, "-m", f"Exact tested head #{number}")
            ref = f"fix/fixture-{number}"
            origin = {"full_name": reconcile.REPOSITORY}
            pr = {"number": number, "head": {"sha": head, "ref": ref, "repo": origin},
                  "base": {"sha": parent, "ref": "main", "repo": origin}, "state": "closed",
                  "merged": True, "draft": False, "merge_commit_sha": commit,
                  "created_at": STARTED, "merged_at": MERGED}
            self.prs[number] = pr
            self.resources[f"pulls/{number}"] = pr
            self.resources[f"commits/{commit}/pulls?per_page=100"] = [copy.deepcopy(pr)]
            for revision in (head, commit):
                self.resources[f"git/commits/{revision}"] = {
                    "sha": revision, "parents": [{"sha": parent}], "tree": {"sha": tree}}
            self.resources[f"compare/{parent}...{head}?per_page=1"] = {"merge_base_commit": {"sha": parent}}
            run = {"id": number, "workflow_id": 81, "head_sha": head, "head_branch": ref,
                   "name": reconcile.WORKFLOW_NAME, "path": reconcile.WORKFLOW, "event": "pull_request",
                   "run_attempt": 1, "status": "completed", "conclusion": "success", "created_at": STARTED,
                   "repository": origin, "head_repository": origin}
            self.resources[f"actions/runs?head_sha={head}&event=pull_request&per_page=100"] = {
                "total_count": 1, "workflow_runs": [run]}
            jobs = [{"name": job, "id": number * 100 + i, "status": "completed", "conclusion": "success",
                     "run_id": number, "head_sha": head, "workflow_name": reconcile.WORKFLOW_NAME,
                     "completed_at": COMPLETED} for i, job in enumerate(sorted(reconcile.JOBS))]
            self.resources[f"actions/runs/{number}/attempts/1/jobs?per_page=100"] = {"total_count": 2, "jobs": jobs}

    def request(self, args):
        assert args[1:6] == ["api", "--hostname", "github.com", "--method", "GET"]
        resource = args[6].removeprefix(f"repos/{reconcile.REPOSITORY}/")
        self.calls.append(resource)
        if self.replies.get(resource):
            return self.replies[resource].pop(0)
        if resource in self.override:
            value = self.override[resource]
        elif resource == "branches/main":
            value = {"name": "main", "protected": True, "commit": {"sha": self.main}}
        else:
            value = self.resources[resource]
        return subprocess.CompletedProcess(args, 0, json.dumps(value).encode(), b"")


@pytest.fixture
def owner(history, tmp_path):
    remote, prompt, baseline, intervening, first, middle, second, changes = history
    repo = tmp_path / "owner"
    git(tmp_path, "clone", "-q", "-c", "core.autocrlf=false", str(remote), str(repo))
    git(repo, "switch", "-qc", reconcile.BRANCH, baseline)
    adapter = reconcile.Git(repo, GIT_EXE)
    adapter.fetch_main = Mock()  # The independent clone already has the real fixture objects.
    native = tmp_path / "native"
    check = reconcile.policy_checker(SOURCE / reconcile.PIN_POLICY)
    initial, _ = reconcile.package(adapter, baseline, check)
    for name, body in initial.items():
        put(native, name, body)
    put(native, reconcile.LONG + "CODEX_V7_CONTINUE_PROMPT.txt", prompt)
    academic = reconcile.LONG + "automatic_continuation_v1.json"
    put(native, academic, b'{"launches":13,"student_publication_authorized":false}\n')
    server = Server(remote, baseline, changes)
    github = reconcile.GitHub(server.request, sleep=Mock())
    db = reconcile.Journal(tmp_path / "release.sqlite3", enroll=True)
    idle = Mock()
    anchors = {name: reconcile.sha(adapter.blob(baseline, name)) for name in (reconcile.ANCHOR, reconcile.PIN_POLICY)}
    cycle = reconcile.Reconciler(adapter, github, native, db, check, idle, anchors)
    cycle.enroll(baseline)
    yield cycle, server, initial, (baseline, intervening, first, middle, second)
    assert (native / academic).read_bytes() == b'{"launches":13,"student_publication_authorized":false}\n'
    db.db.close()


def test_native_convergence_across_rebased_heads_and_inverted_merge_order(owner):
    cycle, server, initial, (baseline, _, first, _, second) = owner
    for target, pr_numbers in ((first, [103, 102]), (second, [105, 104])):
        server.main = target
        assert cycle.reconcile() == target
        cycle.before_dispatch(target)
        assert cycle.git.owner() == target
        assert cycle.views(initial) == cycle.release(target)
        _, committed = cycle.journal.last("COMPLETE")
        assert [row["pr"] for row in committed["proof"]] == pr_numbers
        for row in committed["proof"]:
            assert row["head"] == server.prs[row["pr"]]["head"]["sha"]
            assert set(row["ci"]["jobs"]) == reconcile.JOBS
        assert cycle.reconcile() == target
        assert cycle.journal.last("COMPLETE")[1] == committed
    assert cycle.views(initial) != initial
    assert baseline != cycle.git.owner()


def test_closed_pr_head_disagrees_with_commit_association(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    server.prs[102]["head"]["sha"] = "a" * 40
    with pytest.raises(reconcile.Held, match="MERGED_PR_HEAD_OR_BASE_CHANGED"):
        cycle.reconcile()
    assert cycle.git.owner() == baseline and cycle.views(initial) == initial


@pytest.mark.parametrize(("fault", "reason"), [
    ("stale_job", "WINDOWS_JOB_NOT_SUCCESSFUL_ON_MERGED_HEAD_BEFORE_MERGE"),
    ("late_job", "WINDOWS_JOB_NOT_SUCCESSFUL_ON_MERGED_HEAD_BEFORE_MERGE"),
    ("untrusted_base", "MERGED_TREE_OR_TESTED_BASE_DIFFERS"),
    ("different_tree", "MERGED_TREE_OR_TESTED_BASE_DIFFERS"),
    ("weakened_protection", "STRICT_MAIN_PROTECTION_UNVERIFIED"),
    ("anchor_rotation", "BOOTSTRAP_TRUST_ANCHOR_ROTATION_REQUIRED"),
])
def test_protected_release_negative_witnesses(owner, fault, reason):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    pr = server.prs[102]
    head, parent = pr["head"]["sha"], pr["base"]["sha"]
    jobs = server.resources["actions/runs/102/attempts/1/jobs?per_page=100"]["jobs"]
    if fault == "stale_job":
        jobs[0]["head_sha"] = "d" * 40
    if fault == "late_job":
        jobs[0]["completed_at"] = "2026-12-07T04:00:00Z"
    if fault == "untrusted_base":
        server.resources[f"compare/{parent}...{head}?per_page=1"]["merge_base_commit"]["sha"] = baseline
    if fault == "different_tree":
        server.resources[f"git/commits/{head}"]["tree"]["sha"] = "e" * 40
    if fault == "weakened_protection":
        server.resources["branches/main/protection"]["enforce_admins"]["enabled"] = False
    if fault == "anchor_rotation":
        cycle.anchors[reconcile.ANCHOR] = "0" * 64
    with pytest.raises(reconcile.Held, match=reason):
        cycle.reconcile()
    assert cycle.git.owner() == baseline and cycle.views(initial) == initial
    assert cycle.journal.last("PREPARED") == (None, None)


def test_read_outage_retries_bounded_gets_and_next_cycle_converges(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    down = subprocess.CompletedProcess([], 1, b"", b"HTTP 503")
    server.replies["branches/main"] = [down] * 3
    with pytest.raises(reconcile.Held, match="GITHUB_READ_RETRY_NEXT_CYCLE"):
        cycle.reconcile()
    assert cycle.github.sleep.call_count == 2
    assert cycle.git.owner() == baseline and cycle.views(initial) == initial
    assert cycle.reconcile() == first


def test_existing_session_bootstrap_retries_reads_without_attempting_a_mutation(monkeypatch):
    down = subprocess.CompletedProcess([], 1, b"", b"HTTP 503")
    denied = subprocess.CompletedProcess([], 1, b"", b"HTTP 401")
    good = subprocess.CompletedProcess([], 0, b'{"protected":true}', b"")
    command = Mock(side_effect=[down, down, good, denied])
    delay = Mock()
    monkeypatch.setattr(bootstrap.subprocess, "run", command)
    monkeypatch.setattr(bootstrap.time, "sleep", delay)
    assert bootstrap.gh_api(f"repos/{reconcile.REPOSITORY}/branches/main") == {"protected": True}
    with pytest.raises(bootstrap.GitHubDiscoveryUnavailable, match="GITHUB_DISCOVERY_UNAVAILABLE"):
        bootstrap.gh_api(f"repos/{reconcile.REPOSITORY}/branches/main/protection")
    assert command.call_count == 4 and delay.call_count == 2
    assert all(call.args[0][2:4] == ["--method", "GET"] for call in command.call_args_list)


def test_closed_pr_moves_during_exact_ci_verification(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    observed = server.prs[102]
    changed = copy.deepcopy(observed)
    changed["head"]["sha"] = "f" * 40
    server.replies["pulls/102"] = [subprocess.CompletedProcess([], 0, json.dumps(row).encode(), b"")
                                  for row in (observed, changed)]
    with pytest.raises(reconcile.Held, match="MERGED_PR_CHANGED_DURING_VERIFICATION"):
        cycle.reconcile()
    assert cycle.git.owner() == baseline and cycle.views(initial) == initial


def test_dirty_and_hidden_index_owner_and_active_worker_refuse_install(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    dirty = cycle.git.repo / "unpublished-note.txt"
    dirty.write_bytes(b"preserve owner changes")
    with pytest.raises(reconcile.Held, match="OWNER_WORKTREE_DIRTY"):
        cycle.reconcile()
    assert dirty.read_bytes() == b"preserve owner changes"
    dirty.unlink()
    git(cycle.git.repo, "update-index", "--assume-unchanged", "README.md")
    with pytest.raises(reconcile.Held, match="HIDDEN_INDEX_ENTRIES"):
        cycle.reconcile()
    git(cycle.git.repo, "update-index", "--no-assume-unchanged", "README.md")
    cycle.idle.side_effect = reconcile.Held("ACTIVE_WORKER", "wait")
    with pytest.raises(reconcile.Held, match="ACTIVE_WORKER"):
        cycle.reconcile()
    assert cycle.git.owner() == baseline and cycle.views(initial) == initial


def test_owner_native_crlf_drift_is_unknown_despite_clean_git(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    path = reconcile.PACKAGE[reconcile.REGISTRY]
    amended = initial[path].replace(b"\n", b"\r\n")
    put(cycle.root, path, amended)
    with pytest.raises(reconcile.Held, match="INSTALLED_NATIVE_BYTES_CHANGED"):
        cycle.reconcile()
    assert (cycle.root / path).read_bytes() == amended and cycle.git.owner() == baseline


def test_windows_replacement_failure_rolls_back_completed_files(owner):
    cycle, server, initial, (baseline, _, first, _, _) = owner
    server.main = first
    real = cycle.replace
    fail_at = cycle.root / reconcile.PACKAGE[reconcile.GUARD]

    def replace(path, body):
        if path == fail_at and body != initial[reconcile.PACKAGE[reconcile.GUARD]]:
            raise PermissionError("simulated Windows sharing violation")
        real(path, body)

    cycle.replace = replace
    with pytest.raises(PermissionError, match="sharing violation"):
        cycle.reconcile()
    assert cycle.views(initial) == initial and cycle.git.owner() == baseline
    assert cycle.journal.last("ROLLED_BACK")[1]["target"] == first
    cycle.replace = real
    assert cycle.reconcile() == first


class Interrupted(BaseException):
    pass


@pytest.mark.parametrize("after_owner_ff", [False, True])
def test_restart_from_durable_interrupted_transaction(owner, after_owner_ff):
    cycle, server, initial, (baseline, _, first, _, second) = owner
    server.main = first
    replace, advance = cycle.replace, cycle.git.advance

    def interrupt_replace(path, body):
        replace(path, body)
        raise Interrupted()

    def interrupt_advance(before, after):
        advance(before, after)
        raise Interrupted()

    if after_owner_ff:
        cycle.git.advance = interrupt_advance
    else:
        cycle.replace = interrupt_replace
    with pytest.raises(Interrupted):
        cycle.reconcile()
    original = cycle.journal
    db_path = Path(original.db.execute("PRAGMA database_list").fetchone()[2])
    assert original.last("PREPARED")[1]["target"] == first
    restarted = reconcile.Journal(db_path)
    try:
        cycle.journal = restarted
        cycle.git.advance, cycle.replace = advance, replace
        server.main = second
        assert cycle.reconcile() == second
        assert restarted.last("PREPARED") == (None, None)
        assert restarted.last("COMPLETE")[1]["baseline"] == (first if after_owner_ff else baseline)
        assert bool(restarted.last("ROLLED_BACK")[1]) is not after_owner_ff
        assert cycle.views(initial) == cycle.release(second)
    finally:
        restarted.db.close()


def test_main_advance_after_native_replace_rolls_back_before_owner_ff(owner):
    cycle, server, initial, (baseline, _, first, _, second) = owner
    server.main = first
    real = cycle.replace

    def replace(path, body):
        real(path, body)
        server.main = second

    cycle.replace = replace
    with pytest.raises(reconcile.Held, match="PROTECTED_MAIN_ADVANCED_RETRY"):
        cycle.reconcile()
    assert cycle.views(initial) == initial and cycle.git.owner() == baseline
    cycle.replace = real
    assert cycle.reconcile() == second


def test_cross_process_lock_blocks_and_releases_after_process_exit(tmp_path):
    script = ("import sys;from pathlib import Path;"
              "from scripts.yoga6_native_reconcile_v1 import lease;"
              "ctx=lease(Path(sys.argv[1]));ctx.__enter__()")
    args = [sys.executable, "-B", "-c", script, str(tmp_path)]
    with reconcile.lease(tmp_path):
        blocked = subprocess.run(args, cwd=SOURCE, capture_output=True, timeout=15)
        assert blocked.returncode and b"OTHER_NATIVE_CYCLE_RUNNING" in blocked.stderr
    assert subprocess.run(args, cwd=SOURCE, capture_output=True, timeout=15).returncode == 0
    with reconcile.lease(tmp_path):
        pass


@pytest.mark.parametrize(("enabled", "worker", "cmdline", "watcher", "permits"), [
    ("$false", "unrelated.exe", "fixture", "$false", True),
    ("$true", "unrelated.exe", "fixture", "$false", False),
    ("$false", "codex.exe", r"C:\Codex\codex.exe app-server --daemon", "$false", True),
    ("$false", "codex.exe", r'"C:\Program Files\Codex\codex.exe" app-server', "$false", True),
    ("$false", "codex.exe", r"C:\Codex\codex.exe exec --description app-server", "$false", False),
    ("$false", "codex.exe", "", "$false", False),
    ("$false", "unrelated.exe", "fixture", "$true", False),
])
def test_windows_powershell_idle_gate_uses_task_enabled_and_worker_inventory(
        monkeypatch, enabled, worker, cmdline, watcher, permits):
    # Replace only the Windows cmdlets with structured fixtures. Run the real
    # PowerShell expressions and verify no scheduler action is even available.
    native = reconcile.run_ps
    fixtures = (
        "function Get-ScheduledTask { param($TaskPath,$TaskName) "
        f"if($TaskName){{[pscustomobject]@{{Settings=[pscustomobject]@{{Enabled={enabled}}};Actions=@()}}}}"
        f"elseif({watcher}){{[pscustomobject]@{{TaskName='MicroGen_AI_Web_Yoga6_PR725_PostMerge_AutoCutover';"
        "Settings=[pscustomobject]@{Enabled=$true};Actions=@()}}};"
        "function Get-CimInstance { param($ClassName) "
        f"[pscustomobject]@{{ ProcessId=424242; Name='{worker}'; CommandLine='{cmdline}' }} }};"
    )
    monkeypatch.setattr(reconcile, "run_ps", lambda script: native(fixtures + script))
    if permits:
        reconcile.require_idle()
    else:
        with pytest.raises(reconcile.Held, match="LEGACY_TASK_ENABLED_OR_OWNER_WORKER_ACTIVE"):
            reconcile.require_idle()


def test_registry_handler_and_scheduler_order():
    assert lookup_mechanism("yoga6_dev_code_supervisor", "CODEX_NATIVE_INTEGRATOR_REQUIRES_GUARDED_REFRESH") == reconcile.MECHANISM
    script = (SOURCE / reconcile.CONTROLLER).read_text("utf8")
    assert script.index("PROTECTED_NATIVE_BOOTSTRAP_REQUIRED") < script.index("OWNER_PINNED_V12_PACKAGE_CHANGED")
    assert script.index("OWNER_SOURCE_MOVED_AFTER_NATIVE_RECONCILIATION") < script.index("$witness=")
    assert script.index("$mutex.WaitOne(0)") < script.index("$witness=")
