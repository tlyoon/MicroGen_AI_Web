"""Disposable Windows Git, SQLite and scheduler fault tests for trust rollover."""
from __future__ import annotations

import base64
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import yoga6_native_reconcile_v1 as native
from scripts import yoga6_trust_anchor_rotation_v1 as rotation
from tests.test_yoga6_native_idle_classifier_v1 import FIXTURE
from tests.test_yoga6_native_reconcile_v1 import (
    GIT_EXE, REVIEW, SOURCE, TEST, Server, git, history, put, snapshot,
)


pytestmark = pytest.mark.skipif(os.name != "nt" or not GIT_EXE, reason="Windows Git and NTFS required")
LEDGER = b'{"launches":13,"last":{"state":"HELD","possible_send":true}}\n'


def encode_action(text):
    return rotation.ARGUMENTS + base64.b64encode(text.encode("utf-16-le")).decode("ascii")


def task_xml(arguments, *, enabled=True):
    return (
        '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task" version="1.4">'
        '<Triggers><TimeTrigger><StartBoundary>2026-12-01T10:00:00</StartBoundary>'
        '<Repetition><Interval>PT5M</Interval></Repetition></TimeTrigger></Triggers>'
        '<Principals><Principal id="Author"><UserId>YOGA6\\User</UserId>'
        '<LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel>'
        '</Principal></Principals><Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>'
        f'<Enabled>{str(enabled).lower()}</Enabled></Settings>'
        f'<Actions Context="Author"><Exec><Command>{native.PS}</Command><Arguments>{arguments}</Arguments>'
        '</Exec></Actions></Task>'
    )


class Interrupted(BaseException):
    pass


class TaskFixture:
    def __init__(self, task, run):
        self.task = task
        self.run = run
        self.idle = Mock()
        self.events = []
        self.fail_converge = False
        self.crash_after_converge = False

    def snapshot(self):
        return self.task

    def enabled(self, task, enabled):
        assert task == self.task
        self.events.append(("enabled", enabled))
        before, after = (str(value).lower() for value in (task.enabled, enabled))
        self.task = replace(task, enabled=enabled,
                            xml=task.xml.replace(f"<Enabled>{before}</Enabled>", f"<Enabled>{after}</Enabled>"))

    def action(self, task, arguments):
        assert task == self.task and not task.enabled
        self.events.append(("action",))
        _, previous = task.inspect(native)
        self.task = replace(task, xml=task.xml.replace(previous, arguments))

    def converge(self, target, engine_sha, policy_sha, proof):
        assert not self.task.enabled
        assert [row["pr"] for row in proof] == [762, 763]
        self.events.append(("converge",))
        if self.fail_converge:
            raise rotation.Hold("FIXTURE_CONVERGENCE_HELD")
        self.run(target, engine_sha, policy_sha)
        if self.crash_after_converge:
            raise Interrupted()


@pytest.fixture(scope="module")
def release(history, tmp_path_factory):
    initial, prompt, baseline, *_ = history
    repo = tmp_path_factory.mktemp("rotation-source")
    git(repo, "clone", "-q", "-c", "core.autocrlf=false", str(initial), ".")
    git(repo, "config", "user.name", "Rotation Windows fixture")
    git(repo, "config", "user.email", "fixture@example.invalid")
    git(repo, "switch", "-qC", "main", baseline)
    for name in rotation.ANCHORS + (native.CONTROLLER,):
        path = repo / name
        path.write_bytes(path.read_bytes() + b"\n# Protected rotation fixture\n")
    put(repo, TEST, b"assert 1 + 1 == 2\n")
    put(repo, REVIEW, json.dumps({"schema_version": 1, "kind": "new_capability",
                                "independent_test": TEST, "summary": "rotated fixture anchors"}).encode())
    generation = snapshot(repo, "rotate protected trust anchors")
    put(repo, rotation.SOURCE, (SOURCE / rotation.SOURCE).read_bytes())
    put(repo, TEST, b"assert 2 + 2 == 4\n")
    put(repo, REVIEW, json.dumps({"schema_version": 1, "kind": "new_capability",
                                "independent_test": TEST, "summary": "add fixture rollover tool"}).encode())
    target = snapshot(repo, "protected rollover implementation")
    return repo, prompt, baseline, generation, target


@pytest.fixture
def rig(release, tmp_path, monkeypatch):
    repo, prompt, baseline, generation, target = release
    owner = tmp_path / "owner"
    git(tmp_path, "clone", "-q", "-c", "core.autocrlf=false", str(repo), str(owner))
    git(owner, "switch", "-qc", native.BRANCH, baseline)
    owner_git = native.Git(owner, GIT_EXE)
    owner_git.fetch_main = Mock()
    source = native.Git(repo, GIT_EXE, read_only=True)
    root = tmp_path / "native"
    stable = root / "ProtectedNativeBootstrapV1"
    state = stable / "state"
    state.mkdir(parents=True)
    (state / "cycle.lock").touch()
    monkeypatch.setattr(native, "ROOT", root)
    monkeypatch.setattr(native, "STABLE", stable)
    monkeypatch.setattr(rotation, "PR762_BASE", baseline)
    for name in rotation.ANCHORS:
        put(stable, Path(name).name, source.blob(baseline, name))
    old = rotation.anchor_hashes(source, baseline)
    new = rotation.anchor_hashes(source, target)
    installed_policy = stable / Path(rotation.POLICY).name
    package, _ = native.package(source, baseline, native.policy_checker(installed_policy, old[rotation.POLICY]))
    for name, body in package.items():
        put(root, name, body)
    put(root, native.LONG + rotation.PROMPT, prompt)
    ledger = root / native.LONG / rotation.LEDGER
    put(root, native.LONG + rotation.LEDGER, LEDGER)
    journal_path = state / rotation.DB
    journal = native.Journal(journal_path, enroll=True)
    journal.record("COMPLETE", {"target": baseline, "after": native.hashes(package), "enrollment": True})
    journal.record("HELD", {"reason": "historical hold", "original_launches": 13})
    journal.db.close()
    server = Server(repo, target, [(762, baseline, generation), (763, generation, target)])
    for name in rotation.ANCHORS:
        blob_id = git(repo, "rev-parse", f"{target}:{name}")
        body = source.blob(target, name)
        server.resources[f"git/blobs/{blob_id}"] = {
            "sha": blob_id, "size": len(body), "encoding": "base64",
            "content": base64.encodebytes(body).decode("ascii"),
        }
    github = native.GitHub(server.request, sleep=Mock())
    entry = stable / Path(rotation.ENGINE).name
    original = rotation.wrapper(entry, rotation.PYTHON, old[rotation.ENGINE], old[rotation.POLICY])
    task = rotation.Task(task_xml(encode_action(original)), "O:ownerG:groupD:(fixture)", True, 0, native.SID)

    def run(expected, engine_sha, policy_sha):
        with native.lease(state):
            check = native.policy_checker(installed_policy, policy_sha)
            db = native.Journal(journal_path)
            try:
                reconciler = native.Reconciler(owner_git, github, root, db, check, windows.idle,
                                               {rotation.ENGINE: engine_sha, rotation.POLICY: policy_sha})
                assert reconciler.reconcile() == expected
                reconciler.before_dispatch(expected)
            finally:
                db.db.close()

    windows = TaskFixture(task, run)
    tool = rotation.Rotation(native, github, source, owner_git, windows, repo / rotation.SOURCE,
                             new[rotation.ENGINE])
    xml_sha = rotation.digest(task.xml.encode("utf-16-le"))
    yield SimpleNamespace(tool=tool, task=windows, server=server, target=target, generation=generation,
                          baseline=baseline, original=original, xml_sha=xml_sha, journal=journal_path,
                          old=old, new=new)
    assert ledger.read_bytes() == LEDGER


def plan(rig):
    result = rig.tool.plan(rig.target, rig.xml_sha)
    assert result["status"] == "ROTATION_PLAN_VERIFIED"
    assert result["academic_progress"] is False and result["model_sends"] == 0
    assert [row["pr"] for row in result["plan"]["proof"]] == [762, 763]
    return result["plan_sha256"], result["plan"]


def txn(rig, pin):
    return rig.tool.evidence / ("txn-" + pin)


def test_plan_and_successful_single_cutover_keep_exact_journal_and_package(rig):
    original_db = rig.journal.read_bytes()
    pin, evidence = plan(rig)
    assert rig.journal.read_bytes() == original_db and rig.task.events == []
    assert rotation.hashes(rig.tool.installed()) == rig.old
    assert rig.tool.owner.owner() == rig.baseline
    assert evidence["backup_sha256"]["task.xml"] == rig.xml_sha
    assert evidence["package_changes"] == [native.PACKAGE[native.CONTROLLER]]
    result = rig.tool.apply(pin)
    assert result["status"] == "ROTATION_COMPLETE" and result["github_writes"] == 0
    assert rig.task.events == [("enabled", False), ("action",), ("converge",), ("enabled", True)]
    assert (txn(rig, pin) / rotation.DB).read_bytes() == original_db
    assert rig.tool.owner.owner() == rig.target
    assert rotation.hashes(rig.tool.installed()) == rig.new
    assert rig.tool.apply(pin)["status"] == "ROTATION_ALREADY_COMPLETE"
    assert rig.task.events.count(("converge",)) == 1


@pytest.mark.parametrize("fault,reason", [
    ("sid", "BOOTSTRAP_TASK_SECURITY_OR_PRINCIPAL_CHANGED"),
    ("foreign", "BOOTSTRAP_TASK_ACTION_OR_PRINCIPAL_CHANGED"),
    ("encoded", "BOOTSTRAP_ENCODED_ACTION_MALFORMED"),
    ("old_hash", "INSTALLED_OLD_ANCHOR_SHA_DIFFERS_FROM_ENROLLED_BASELINE"),
    ("busy", "OWNER_BUSY_FIXTURE"),
    ("native_bytes", "INSTALLED_NATIVE_PACKAGE_BYTES_CHANGED"),
    ("dirty", "OWNER_WORKTREE_DIRTY_OR_HIDDEN_INDEX_ENTRIES"),
    ("protection", "GITHUB_READ_ACCESS_REQUIRED"),
    ("weakened", "STRICT_MAIN_PROTECTION_UNVERIFIED"),
    ("blob", "LIVE_PROTECTED_ANCHOR_BYTES_DIFFER"),
    ("hot_journal", "RELEASE_JOURNAL_HOT_ROLLBACK_PRESENT"),
])
def test_plan_holds_before_scheduler_writes(rig, fault, reason):
    if fault == "sid":
        rig.task.task = replace(rig.task.task, sid="S-1-5-21-999")
    elif fault == "foreign":
        rig.task.task = replace(rig.task.task, xml=rig.task.task.xml.replace(native.PS, "foreign.exe"))
    elif fault == "encoded":
        good = encode_action(rig.original)
        bad = rotation.ARGUMENTS + "----"
        rig.task.task = replace(rig.task.task, xml=rig.task.task.xml.replace(good, bad))
    elif fault == "old_hash":
        rig.tool.entry.write_bytes(b"unknown")
    elif fault == "busy":
        rig.task.idle.side_effect = rotation.Hold("OWNER_BUSY_FIXTURE")
    elif fault == "native_bytes":
        (native.ROOT / native.PACKAGE[native.CONTROLLER]).write_bytes(b"unknown")
    elif fault == "dirty":
        (rig.tool.owner.repo / "untracked.txt").write_bytes(b"owner work")
    elif fault == "protection":
        rig.server.replies["branches/main/protection"] = [
            subprocess.CompletedProcess([], 1, b"", b"HTTP 403")
        ]
    elif fault == "weakened":
        rig.server.resources["branches/main/protection"]["allow_force_pushes"]["enabled"] = True
    elif fault == "hot_journal":
        rig.journal.with_name(rotation.DB + "-journal").write_bytes(b"unfinished")
    else:
        key = next(key for key in rig.server.resources if key.startswith("git/blobs/"))
        body = b"x" * rig.server.resources[key]["size"]
        rig.server.resources[key]["content"] = base64.b64encode(body).decode("ascii")
    task_sha = rotation.digest(rig.task.task.xml.encode("utf-16-le"))
    original = rig.journal.read_bytes()
    with pytest.raises((rotation.Hold, native.Held), match=reason):
        rig.tool.plan(rig.target, task_sha)
    assert rig.task.events == [] and rig.journal.read_bytes() == original
    assert any(json.loads(path.read_bytes())["reason"] == reason
               for path in rig.tool.evidence.glob("held-*.json"))


@pytest.mark.parametrize("fault,reason", [
    ("main", "ROTATION_TARGET_NO_LONGER_LIVE_MAIN"),
    ("changed_ci", "WINDOWS_JOB_NOT_SUCCESSFUL_ON_MERGED_HEAD_BEFORE_MERGE"),
    ("later_ci", "WINDOWS_JOB_NOT_SUCCESSFUL_ON_MERGED_HEAD_BEFORE_MERGE"),
    ("outage", "GITHUB_READ_RETRY_NEXT_CYCLE"),
    ("task_edit", "ORIGINAL_ENABLED_BOOTSTRAP_TASK_XML_SHA_OR_STATE_CHANGED"),
    ("wrong_pr", "REQUIRED_PROTECTED_ROTATION_PR_MISSING"),
])
def test_apply_rechecks_all_live_proof_before_disabling(rig, fault, reason):
    pin, _ = plan(rig)
    if fault == "main":
        rig.server.main = "a" * 40
    elif fault in ("changed_ci", "later_ci"):
        number = 762 if fault == "changed_ci" else 763
        rig.server.resources[f"actions/runs/{number}/attempts/1/jobs?per_page=100"]["jobs"][1]["conclusion"] = "failure"
    elif fault == "outage":
        rig.server.replies["branches/main"] = [subprocess.CompletedProcess([], 1, b"", b"network down")] * 3
    elif fault == "task_edit":
        rig.task.task = replace(rig.task.task, xml=rig.task.task.xml.replace("PT5M", "PT6M"))
    else:
        # Exercise the first-generation boundary without faking an incomplete merge.
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(native, "chain", lambda *_: [{"pr": 763, "merge": rig.target}])
            with pytest.raises(rotation.Hold, match=reason):
                rig.tool.apply(pin)
        assert rig.task.events == []
        return
    with pytest.raises((rotation.Hold, native.Held), match=reason):
        rig.tool.apply(pin)
    assert rig.task.events == [] and rotation.hashes(rig.tool.installed()) == rig.old


@pytest.mark.parametrize("missing_backup", [False, True])
def test_interrupted_anchor_pair_resumes_only_with_immutable_backup(rig, monkeypatch, missing_backup):
    pin, _ = plan(rig)
    atomic = native.atomic

    def cut_power(path, body):
        if path.name == Path(rotation.POLICY).name:
            raise Interrupted()
        atomic(path, body)

    with monkeypatch.context() as patch:
        patch.setattr(native, "atomic", cut_power)
        with pytest.raises(Interrupted):
            rig.tool.apply(pin)
    assert not rig.task.task.enabled
    assert rig.tool.owner.owner() == rig.baseline
    assert rotation.hashes(rig.tool.installed()) == {
        rotation.ENGINE: rig.new[rotation.ENGINE], rotation.POLICY: rig.old[rotation.POLICY],
    }
    before = rig.journal.read_bytes()
    put(txn(rig, pin), ".rotation-stage-inert", b"malformed temporary file")
    put(rig.tool.entry.parent, "yoga6_native_reconcile_v1.py.native-stage-inert", b"malformed temporary")
    if missing_backup:
        (txn(rig, pin) / "task.xml").unlink()
        with pytest.raises(rotation.Hold, match="IMMUTABLE_ROTATION_BACKUP_MISSING"):
            rig.tool.apply(pin)
        assert not rig.task.task.enabled and rig.journal.read_bytes() == before
        assert rig.task.events == [("enabled", False)]
    else:
        assert rig.tool.apply(pin)["status"] == "ROTATION_COMPLETE"
        assert rig.task.events == [("enabled", False), ("action",), ("converge",), ("enabled", True)]


@pytest.mark.parametrize("failure", ["unknown_anchor", "changed_task", "main_advanced"])
def test_interrupted_transaction_can_only_continue_forward_from_known_bytes(rig, monkeypatch, failure):
    pin, _ = plan(rig)
    with monkeypatch.context() as patch:
        patch.setattr(native, "atomic", Mock(side_effect=Interrupted))
        with pytest.raises(Interrupted):
            rig.tool.apply(pin)
    if failure == "unknown_anchor":
        rig.tool.entry.write_bytes(b"unreviewed bytes")
        reason = "INTERRUPTED_ROTATION_HAS_UNKNOWN_ANCHOR"
    elif failure == "changed_task":
        rig.task.task = replace(rig.task.task, xml=rig.task.task.xml.replace("PT5M", "PT6M"))
        reason = "BOOTSTRAP_TASK_IDENTITY_CHANGED"
    else:
        rig.server.main = "f" * 40
        reason = "ROTATION_TARGET_NO_LONGER_LIVE_MAIN"
    original = rig.tool.installed()
    with pytest.raises(rotation.Hold, match=reason):
        rig.tool.apply(pin)
    assert rig.tool.installed() == original and not rig.task.task.enabled
    assert rig.task.events == [("enabled", False)]


@pytest.mark.parametrize("finished", [False, True])
def test_convergence_intent_is_never_replayed(rig, finished):
    pin, _ = plan(rig)
    if finished:
        rig.task.crash_after_converge = True
        with pytest.raises(Interrupted):
            rig.tool.apply(pin)
        assert rig.tool.owner.owner() == rig.target
        assert rig.tool.apply(pin)["status"] == "ROTATION_COMPLETE"
    else:
        rig.task.fail_converge = True
        with pytest.raises(rotation.Hold, match="FIXTURE_CONVERGENCE_HELD"):
            rig.tool.apply(pin)
        rig.task.fail_converge = False
        with pytest.raises(rotation.Hold, match="INSTALLED_NATIVE_PACKAGE_BYTES_CHANGED"):
            rig.tool.apply(pin)
        assert rig.tool.owner.owner() == rig.baseline and not rig.task.task.enabled
    assert rig.task.events.count(("converge",)) == 1


def test_restarted_convergence_cannot_rewrite_preexisting_journal_rows(rig):
    pin, _ = plan(rig)
    rig.task.crash_after_converge = True
    with pytest.raises(Interrupted):
        rig.tool.apply(pin)
    journal = native.Journal(rig.journal)
    try:
        with journal.db:
            journal.db.execute("UPDATE checkpoints SET evidence='{}' WHERE phase='HELD'")
    finally:
        journal.db.close()
    modified = rig.journal.read_bytes()
    with pytest.raises(rotation.Hold, match="RELEASE_JOURNAL_HISTORY_CHANGED"):
        rig.tool.apply(pin)
    assert rig.journal.read_bytes() == modified and not rig.task.task.enabled


def test_sidecar_is_hashed_and_backed_up(rig):
    sidecar = rig.journal.with_name(rotation.DB + "-journal")
    sidecar.touch()
    pin, evidence = plan(rig)
    assert evidence["backup_sha256"][sidecar.name] == rotation.digest(b"")
    assert rig.tool.apply(pin)["status"] == "ROTATION_COMPLETE"
    assert (txn(rig, pin) / sidecar.name).read_bytes() == b""


def test_held_or_duplicate_attempt_cannot_take_either_lease(rig):
    pin, _ = plan(rig)
    with rotation.lock(rig.tool.evidence / "rotation.lock", create=True):
        with pytest.raises(rotation.Hold, match="NATIVE_OR_ROTATION_LEASE_BUSY"):
            rig.tool.apply(pin)
    with native.lease(rig.tool.state):
        with pytest.raises(rotation.Hold, match="NATIVE_OR_ROTATION_LEASE_BUSY"):
            rig.tool.apply(pin)
    assert rig.task.events == []


def test_resume_error_after_enable_disables_only_verified_task(rig, monkeypatch):
    pin, _ = plan(rig)
    original = rig.task.enabled

    def lose_response(task, enabled):
        original(task, enabled)
        if enabled:
            raise OSError("lost scheduler response")

    monkeypatch.setattr(rig.task, "enabled", lose_response)
    with pytest.raises(OSError, match="lost scheduler response"):
        rig.tool.apply(pin)
    assert not rig.task.task.enabled
    with pytest.raises(rotation.Hold, match="TASK_ENABLE_OUTCOME_REQUIRES_OWNER_REVIEW"):
        rig.tool.apply(pin)
    assert rig.task.events[-3:] == [("converge",), ("enabled", True), ("enabled", False)]


def test_unverified_intermediate_anchor_generation_or_retired_bytes_still_holds(rig, monkeypatch):
    old_body = rig.tool.source.blob(rig.baseline, rotation.ENGINE)
    blob = rig.tool.source.blob

    def intermediary(commit, name):
        if commit == rig.generation and name == rotation.ENGINE:
            return old_body + b"\n# independent intermediate anchor\n"
        return blob(commit, name)

    with monkeypatch.context() as patch:
        patch.setattr(rig.tool.source, "blob", intermediary)
        with pytest.raises(rotation.Hold, match="LIVE_PROTECTED_ANCHOR_BYTES_DIFFER"):
            rig.tool.plan(rig.target, rig.xml_sha)

    text = rig.tool.source.text

    def history_has_retired_bytes(*args):
        if args == ("rev-list", "--first-parent", rig.baseline, "--", rotation.ENGINE):
            return rig.target  # Simulate a history entry whose bytes are reused.
        return text(*args)

    monkeypatch.setattr(rig.tool.source, "text", history_has_retired_bytes)
    with pytest.raises(rotation.Hold, match="ROTATION_REUSES_RETIRED_ANCHOR_BYTES"):
        rig.tool.plan(rig.target, rig.xml_sha)
    assert rig.task.events == []


@pytest.mark.parametrize("unsafe_parent", [False, True])
def test_child_and_parent_command_lines_pass_the_unmodified_windows_idle_classifier(
        tmp_path, monkeypatch, unsafe_parent):
    scripts = []
    monkeypatch.setattr(native, "run_ps", lambda script: scripts.append(script) or "IDLE")
    native.require_idle()
    parent_name = "guarded_native_cutover.py" if unsafe_parent else Path(rotation.SOURCE).name
    parent = subprocess.list2cmdline([sys.executable, "-B", "-I", str(tmp_path / parent_name),
                                     "--apply", "a" * 64, "--verifier-sha", "b" * 64])
    child = subprocess.list2cmdline(rotation.convergence_command(
        tmp_path / Path(rotation.ENGINE).name, "a" * 40, "b" * 64, "c" * 64, []))
    rows = "\nfunction Get-CimInstance {\n param([string]$ClassName)\n"
    for index, command in enumerate([parent, child], 401):
        encoded = base64.b64encode(command.encode("utf-8")).decode("ascii")
        rows += (f" [pscustomobject]@{{ProcessId={index};Name='python.exe';"
                 "CommandLine=[Text.Encoding]::UTF8.GetString("
                 f"[Convert]::FromBase64String('{encoded}'))}}\n")
    rows += "}\n"
    result = subprocess.run([native.PS, "-NoProfile", "-NonInteractive", "-Command",
                             FIXTURE + rows + scripts[0]],
                            capture_output=True, text=True, timeout=35, check=False)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ("ACTIVE" if unsafe_parent else "IDLE")


@pytest.mark.parametrize("fault", [None, "main", "engine", "mode", "proof"])
def test_isolated_convergence_child_runs_pinned_reconciler_with_exact_scope(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(rotation, "PYTHON", Path(sys.executable))
    target = "a" * 40
    live = "b" * 40 if fault == "main" else target
    engine = tmp_path / Path(rotation.ENGINE).name
    engine.write_text(f'''
class Held(RuntimeError):
    pass

def need(condition, reason):
    if not condition:
        raise Held(reason)

class GitHub:
    def main(self):
        return {live!r}

    def merge(self, git, commit, parent):
        return {{"merge": commit, "ci": "observed"}}

def owner_cycle(args, github):
    assert args.enroll is None and args.converge_only and args.policy_sha == "c" * 64
    assert github.main() == {target!r}
    github.merge(None, {target!r}, None)
    print("PINNED")
    return 0
''', encoding="utf-8")
    engine_sha = "f" * 64 if fault == "engine" else rotation.digest(engine.read_bytes())
    proof = [{"merge": target, "ci": "changed" if fault == "proof" else "observed"}]
    cmd = rotation.convergence_command(engine, target, engine_sha, "c" * 64, proof)
    if fault == "mode":
        cmd[-3] = "--scheduled"
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == (2 if fault else 0), result.stderr
    if fault in ("main", "proof"):
        reason = ("ROTATION_TARGET_NO_LONGER_LIVE_MAIN" if fault == "main"
                  else "ROTATION_CHILD_PROTECTED_PR_PROOF_CHANGED")
        assert json.loads(result.stdout) == {"status": "HELD", "reason": reason}
    else:
        assert result.stdout.strip() == ("" if fault else "PINNED")


def test_copied_journal_uses_explicit_sqlite_uri_mode(tmp_path, monkeypatch):
    # Windows sqlite3 must explicitly enable URI mode for file:///...?...mode=ro.
    # Otherwise the copied journal can fail to open.
    real_connect = rotation.sqlite3.connect
    observed = []

    def checked_connect(database, *args, **kwargs):
        if isinstance(database, str) and "mode=ro" in database:
            observed.append(kwargs.get("uri"))
            assert kwargs.get("uri") is True
        return real_connect(database, *args, **kwargs)

    journal = tmp_path / rotation.DB
    with real_connect(journal) as database:
        database.execute(
            "CREATE TABLE checkpoints (id INTEGER PRIMARY KEY, phase TEXT, "
            "evidence TEXT, recorded_utc TEXT, settled_utc TEXT)"
        )
        database.execute(
            "INSERT INTO checkpoints (phase,evidence) VALUES (?,?)",
            ("COMPLETE", '{"target":"verified-protected-main"}'),
        )
    monkeypatch.setattr(rotation.sqlite3, "connect", checked_connect)
    rows = rotation.journal_rows({rotation.DB: journal.read_bytes()})
    assert rows[0][1] == "COMPLETE"
    assert observed == [True]


def test_exact_enrolled_lowercase_wrapper_repin_preserves_original_owner_action(rig):
    entry, old, new = rig.tool.entry, rig.old, rig.new
    original = rotation.enrolled_lowercase_wrapper(
        entry, rotation.PYTHON, old[rotation.ENGINE], old[rotation.POLICY])
    action = rotation.ARGUMENTS + base64.b64encode(original.encode("utf-16-le")).decode("ascii")
    updated = rotation.repin(action, entry, rotation.PYTHON, old, new)
    script = base64.b64decode(updated[len(rotation.ARGUMENTS):]).decode("utf-16-le")
    expected = rotation.enrolled_lowercase_wrapper(
        entry, rotation.PYTHON, new[rotation.ENGINE], new[rotation.POLICY])
    assert script == expected
    assert "Hash.ToLowerInvariant()" in script
    assert old[rotation.ENGINE] not in script and old[rotation.POLICY] not in script
    assert updated != action
    malicious = original.replace("-ErrorAction Stop", "-ErrorAction Ignore")
    tampered = rotation.ARGUMENTS + base64.b64encode(malicious.encode("utf-16-le")).decode("ascii")
    with pytest.raises(rotation.Hold, match="BOOTSTRAP_ACTION_OR_OLD_PINS_CHANGED"):
        rotation.repin(tampered, entry, rotation.PYTHON, old, new)


def test_verified_multiple_anchor_generations_are_unique_and_bounded():
    a = {rotation.ENGINE: "a"*64, rotation.POLICY: "0"*64}
    b = {rotation.ENGINE: "b"*64, rotation.POLICY: "0"*64}
    c = {rotation.ENGINE: "b"*64, rotation.POLICY: "c"*64}
    assert rotation.protected_anchor_generation_chain(a, [b, c, c], c) == [b, c]
    for rows, target in (
        ([b, a, c], c), ([b, a], a), ([b, b, a, b], b),
        ([{rotation.ENGINE: f"{i:064x}", rotation.POLICY: "0"*64} for i in range(1, 11)], {rotation.ENGINE: f"{10:064x}", rotation.POLICY: "0"*64}), ([a, a], a), ([], b),
    ):
        with pytest.raises(rotation.Hold, match="ROTATION_PROTECTED_GENERATION_CHAIN_UNVERIFIED"):
            rotation.protected_anchor_generation_chain(a, rows, target)
