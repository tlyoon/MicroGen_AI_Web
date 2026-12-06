"""Offline simulation using real pinned alignment sources and Windows pytest."""
from contextlib import closing
from copy import deepcopy
import json
import sqlite3
import subprocess

import pytest

from selenium_pipeline import development_yoga6_automatic_admission_v1 as automatic
from selenium_pipeline import development_yoga6_next_task_v1 as lane
from selenium_pipeline import development_yoga6_postworker_v1 as postworker
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from tests.test_development_yoga6_next_task_v1 import Fixture, LOG_HASH, ROOT, forbidden


def protected_blob(path):
    # Match production: SHA-pinned Git object bytes, not checkout CRLF conversion.
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "cat-file", "blob", "HEAD:" + path])


@pytest.fixture
def exhausted(tmp_path):
    fx = Fixture(tmp_path)
    fx.doc = json.loads((ROOT / lane.CATALOG).read_bytes())
    fx.files.update({name: protected_blob(name)
                     for name in (automatic.POLICY, automatic.MANIFEST)})
    policy = json.loads(fx.files[automatic.POLICY])
    for name, profile in policy["profiles"].items():
        for path in (f"selenium_pipeline/{name}.py", f"tests/test_{name}.py",
                     *profile["existing_tests"]):
            fx.files[path] = protected_blob(path)
    with closing(sqlite3.connect(fx.db_path)) as db, db:
        lane.DispatchLedger(db)
        db.executemany("INSERT INTO tasks VALUES (?, ?, 'INTEGRATED', ?, ?)", [
            (task["id"], task["target"], fx.day, lane.encode({"historical": task["id"]}))
            for task in fx.doc["candidates"]
        ])
    fx.discover = automatic.Discovery(fx.files.__getitem__, fx.files.get, tmp_path, automatic.OWNER)
    return fx


def test_exhausted_catalog_stages_and_dispatches_distinct_requirements_after_integration(exhausted):
    fx = exhausted
    source_catalog = deepcopy(fx.doc)
    with closing(sqlite3.connect(fx.db_path)) as db:
        historical = db.execute("SELECT * FROM tasks ORDER BY rowid").fetchall()
    before = fx.cycle(claim=forbidden, launch=forbidden)
    assert before["status"] == "WAIT_FRESH_APPROVED_TASK" and before["candidate_id"] is None
    proposals = automatic.candidates(fx.files.__getitem__, automatic.OWNER)
    dry_run = fx.cycle(automatic=fx.discover, dry_run=True,
                       claim=forbidden, prepare=forbidden, launch=forbidden)
    assert dry_run["status"] == "DRY_RUN_ELIGIBLE"
    first = proposals[dry_run["task_id"]]
    assert dry_run["automatic_admission"] == first.permit(fx.main)
    assert first.task["target"] not in fx.files

    launched = []
    merged = []

    def launch(task, worktree, started):
        candidate = proposals[task["id"]]
        with subprocess.Popen(["cmd.exe", "/d", "/c", "exit", "0"]) as child:
            started(child.pid)
            assert child.wait(timeout=15) == 0
        launched.append(task["id"])
        (worktree / task["target"]).write_bytes(candidate.target_body)
        return {"exit": 0, "log_sha256": LOG_HASH,
                "result_sha256": lane.sha(candidate.target_body)}

    def prepare(task):
        workspace = fx.path / task["id"]
        (workspace / "tests").mkdir(parents=True)
        return workspace

    def promote(task, evidence, main):
        assert task["id"] == launched[-1] and task["id"] not in merged
        candidate = fx.discover.restore(task["id"], evidence)
        body = (fx.path / task["id"] / task["target"]).read_bytes()
        assert postworker.trusted_test_only(task, evidence, body, automatic=candidate)
        fx.files[task["target"]] = body
        merged.append(task["id"])
        return {"status": "PROTECTED_POSTWORKER_INTEGRATED", "result_sha256": lane.sha(body),
                "merge_sha": main, "ci_run": 123, "pr": 999,
                "owner_refresh": "CLEAN_EXACT_MAIN_SOURCE_ONLY_NO_NATIVE_DELTA"}

    for index, candidate in enumerate(proposals.values()):
        fx.main = str(index + 1) * 40
        result = fx.cycle(automatic=fx.discover, prepare=prepare, launch=launch, promote=promote)
        assert result["status"] == "MODEL_EXITED"
        assert result["task_id"] == candidate.task["id"]
        assert result["automatic_admission"] == candidate.permit(fx.main)
    fx.main = "f" * 40
    held = fx.cycle(automatic=fx.discover, promote=promote, launch=forbidden, claim=forbidden)
    assert held["status"] == "HELD_REVIEW"
    assert held["reason"] == "NO_VERIFIED_UNRESOLVED_AUTOMATIC_REQUIREMENT"
    assert launched == merged == list(proposals)
    assert len(fx.refs) == len(proposals)
    assert fx.doc == source_catalog
    assert len([r for r in fx.checkpoints() if r["status"] == "PROCESS_STARTED"]) == len(proposals)
    with closing(sqlite3.connect(fx.db_path)) as db:
        assert db.execute("SELECT * FROM tasks ORDER BY rowid").fetchall()[:len(historical)] == historical


def test_empty_catalog_and_already_covered_fault_selects_nothing(exhausted):
    fx = exhausted
    fx.doc["candidates"] = []
    policy = json.loads(fx.files[automatic.POLICY])
    profiles = policy["profiles"]
    profiles.pop("g3_wav_slide_alignment_v1")
    initial = list(automatic.candidates(fx.files.__getitem__, automatic.OWNER).values())
    mp4 = [row for row in initial if "mp4" in row.task["objective"]]
    # Simulate a separately reviewed test that already detects the same
    # faults under a different filename. Absence of the preferred target
    # alone must never create work.
    for index, candidate in enumerate(mp4):
        path = f"tests/test_g3_existing_{index}.py"
        fx.files[path] = candidate.target_body
        profiles["g3_mp4_page_alignment_v1"]["existing_tests"][path] = lane.sha(fx.files[path])
    fx.files[automatic.POLICY] = lane.encode(policy)
    report = fx.cycle(automatic=fx.discover, claim=forbidden, prepare=forbidden, launch=forbidden)
    assert report["reason"] == "NO_VERIFIED_UNRESOLVED_AUTOMATIC_REQUIREMENT"


def test_native_check_routes_empty_catalog_to_automatic_discovery(exhausted, monkeypatch):
    fx = exhausted
    repo = fx.path / "owner-fixture"
    repo.mkdir()
    owner = fx.path / "owner-fixture-state"
    owner.mkdir()
    journal = owner / "automatic_continuation_v1.json"
    journal.write_bytes(b"original isolated journal bytes")
    native = fx.path / "integrator-fixture"
    native.mkdir()
    integrator = native / "verified_git_integration_v1.py"
    integrator.write_bytes(b"pinned integration fixture")
    fx.doc["candidates"] = []
    fx.files.update({
        lane.CATALOG: lane.encode(fx.doc),
        lane.APPROVALS: lane.encode(fx.permits),
        "development_specs/approved_source_jobs_v1.json": b'{"jobs":[]}',
        "scripts/verified_git_integration_v1.py": integrator.read_bytes(),
    })

    def git(path, *args):
        assert path == repo
        if args == ("rev-parse", "HEAD"):
            return fx.main
        if args == ("rev-parse", "HEAD^"):
            return fx.parent
        assert args[0] in {"--no-optional-locks", "merge-base", "ls-tree"}
        return "present" if args[0] == "ls-tree" and args[-1] in fx.files else ""

    monkeypatch.setattr(lane, "OWNER_REPO", repo)
    monkeypatch.setattr(lane, "OWNER_ROOT", owner)
    monkeypatch.setattr(lane, "INTEGRATION", native)
    monkeypatch.setenv("COMPUTERNAME", lane.OWNER)
    monkeypatch.setattr(lane, "command", lambda args: f'"fixture","{lane.SID}"'.encode())
    monkeypatch.setattr(lane, "github_main", lambda: fx.main)
    monkeypatch.setattr(lane, "git", git)
    monkeypatch.setattr(lane, "pinned_blob", lambda root, main, name: fx.files[name])
    monkeypatch.setattr(lane, "compare_contract", lambda *args, **kwargs: None)
    monkeypatch.setattr(lane, "verify_native_settlement", lambda *args: {})
    monkeypatch.setattr(lane, "native_budget", lambda: fx.budget)
    monkeypatch.setattr(lane, "reserve_task", forbidden)
    monkeypatch.setattr(lane, "prepare_worktree", forbidden)
    monkeypatch.setattr(lane, "launch_codex", forbidden)

    result = lane.owner_cycle(owner / "check-fixture", dry_run=True)
    assert result["status"] == "DRY_RUN_ELIGIBLE"
    assert result["automatic_admission"]["main_sha"] == fx.main
    assert journal.read_bytes() == b"original isolated journal bytes"


@pytest.mark.parametrize("tamper, reason", [
    ("source", "SOURCE_OR_TEST_PIN_CHANGED"),
    ("test", "SOURCE_OR_TEST_PIN_CHANGED"),
    ("requirements", "REQUIREMENT_PIN_CHANGED"),
    ("policy_sha", "REQUIREMENT_PIN_CHANGED"),
    ("target", "TARGET_BYTES_UNREVIEWED"),
    ("publication", "POLICY_SCOPE_UNATTESTED"),
    ("paid", "POLICY_SCOPE_UNATTESTED"),
    ("instruction", "POLICY_INPUT_PINS_INVALID"),
    ("owner", "OWNER_REQUIRED"),
])
def test_automatic_admission_fails_closed_before_claim(exhausted, tamper, reason):
    fx = exhausted
    candidate = next(iter(automatic.candidates(fx.files.__getitem__, automatic.OWNER).values()))
    policy = json.loads(fx.files[automatic.POLICY])
    if tamper in {"source", "test", "target"}:
        key = candidate.task[tamper]
        fx.files[key] = fx.files.get(key, b"") + b"# changed bytes"
    elif tamper == "requirements":
        fx.files[automatic.MANIFEST] += b" "
    elif tamper == "policy_sha":
        policy["requirements_sha256"] = "0" * 64
    elif tamper == "publication":
        policy["student_publication_authorized"] = True
    elif tamper == "paid":
        policy["paid_fallback_authorized"] = True
    elif tamper == "instruction":
        policy["profiles"]["g3_mp4_page_alignment_v1"]["instruction"] = "Publish everything."
    elif tamper == "owner":
        fx.discover.owner = ("HP", automatic.OWNER[1])
    fx.files[automatic.POLICY] = lane.encode(policy)
    with pytest.raises(ContinuityHold, match=reason):
        fx.cycle(automatic=fx.discover, claim=forbidden, prepare=forbidden, launch=forbidden)
    assert not fx.refs and not fx.calls


def test_postworker_rejects_arbitrary_test_and_changed_approval(exhausted):
    fx = exhausted
    candidate = next(iter(automatic.candidates(fx.files.__getitem__, automatic.OWNER).values()))
    approval = candidate.permit(fx.main)
    arbitrary = candidate.target_body + b"\nimport os\n"
    evidence = {"automatic_admission": approval, "main_sha": fx.main,
                "task_sha256": approval["task_sha256"], "exit": 0,
                "approval_sha256": lane.sha(lane.encode(approval)),
                "qa_log_sha256": lane.sha(lane.encode(approval["qa"])),
                "result_sha256": lane.sha(arbitrary)}
    with pytest.raises(ContinuityHold, match="ORACLE_BYTES_CHANGED"):
        postworker.trusted_test_only(candidate.task, evidence, arbitrary, automatic=candidate)
    with pytest.raises(ContinuityHold, match="STAGED_APPROVAL_CHANGED"):
        fx.discover.restore(candidate.task["id"], {**evidence, "main_sha": "0" * 40})
    postworker.reserve_automatic_write(fx.path, candidate.task, evidence, "pr", {"head": fx.main})
    with pytest.raises(ContinuityHold, match="UNCERTAIN_NO_REPLAY"):
        postworker.reserve_automatic_write(fx.path, candidate.task, evidence, "pr", {"head": fx.main})


def test_automatic_pr_waits_for_exact_ci_and_never_replays_uncertain_merge(exhausted, monkeypatch):
    fx = exhausted
    candidate = next(iter(automatic.candidates(fx.files.__getitem__, automatic.OWNER).values()))
    task = candidate.task
    approval = candidate.permit(fx.main)
    worktree = fx.path / task["id"]
    (worktree / "tests").mkdir(parents=True)
    (worktree / task["target"]).write_bytes(candidate.target_body)
    log = b"isolated worker exit witness"
    (fx.path / (task["id"] + ".log")).write_bytes(log)
    evidence = {"automatic_admission": approval, "task_id": task["id"], "main_sha": fx.main,
                "task_sha256": approval["task_sha256"], "exit": 0, "worktree": str(worktree),
                "approval_sha256": lane.sha(lane.encode(approval)), "log_sha256": lane.sha(log),
                "qa_log_sha256": lane.sha(lane.encode(approval["qa"])),
                "result_sha256": approval["target_sha256"]}
    head = "b" * 40
    pr = {"number": 1, "state": "open", "auto_merge": None}
    writes = []

    def api(path):
        if path.endswith("/branches/main"):
            return {"protected": True, "commit": {"sha": fx.main}}
        assert path.endswith("/pulls/1")
        return pr

    def execute(args, **kwargs):
        if args[:3] == ["git", "cat-file", "blob"]:
            return fx.files[args[3].split(":", 1)[1]]
        if args[:2] == ["git", "merge-base"]:
            return b""
        assert args[:3] == ["gh", "pr", "merge"] and args[-1] == head
        writes.append(args)
        raise subprocess.TimeoutExpired(args, 90)

    def pending(**kwargs):
        raise ValueError("Both exact-head Windows jobs are required.")

    monkeypatch.setattr(postworker, "candidate_prs", lambda *_: [pr])
    monkeypatch.setattr(postworker, "verify_pr", lambda *_: {
        "status": "WAIT_PROTECTED_POSTWORKER_PR", "head": head,
    })
    monkeypatch.setattr(postworker, "execute", execute)
    monkeypatch.setattr(postworker, "inspect_exact_head", pending)
    args = (fx.path, fx.path, fx.main, task, evidence)
    assert postworker.verify_or_prepare_pr(*args, api=api)["status"] == "WAIT_EXACT_HEAD_WINDOWS_CI"
    assert not writes

    monkeypatch.setattr(postworker, "inspect_exact_head", lambda **_: {
        "head_sha": head, "base_sha": fx.main, "workflow_run_id": 900,
    })
    with pytest.raises(subprocess.TimeoutExpired):
        postworker.verify_or_prepare_pr(*args, api=api)
    with pytest.raises(ContinuityHold, match="UNCERTAIN_NO_REPLAY"):
        postworker.verify_or_prepare_pr(*args, api=api)
    assert len(writes) == 1
