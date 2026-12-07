"""Offline simulation using protected source blobs and real Windows pytest."""
from contextlib import closing
from copy import deepcopy
from dataclasses import replace
import json
import sqlite3
import subprocess

import pytest

from selenium_pipeline import development_yoga6_automatic_admission_v1 as automatic
from selenium_pipeline import development_yoga6_next_task_v1 as lane
from selenium_pipeline import development_yoga6_postworker_v1 as postworker
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from tests.test_development_yoga6_next_task_v1 import Fixture, LOG_HASH, ROOT, forbidden

PREVIOUS_MAIN = "75ecb49f5dda85e6b53996c27ad223c0909fe17d"


def protected_blob(path):
    # Match production: SHA-pinned Git object bytes, not checkout CRLF conversion.
    return subprocess.check_output(
        ["git", "-C", str(ROOT), "cat-file", "blob", PREVIOUS_MAIN + ":" + path])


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


@pytest.fixture
def exhausted_set_coverage(exhausted):
    fx = exhausted
    old_candidates = automatic.candidates(fx.files.__getitem__, automatic.OWNER)
    with closing(sqlite3.connect(fx.db_path)) as db, db:
        for candidate in old_candidates.values():
            task = candidate.task
            body = protected_blob(task["target"])
            assert body == candidate.target_body
            fx.files[task["target"]] = body
            db.execute("INSERT INTO tasks VALUES (?, ?, 'INTEGRATED', ?, ?)", (
                task["id"], task["target"], fx.day,
                lane.encode(dict(historical=task["id"], result_sha256=lane.sha(body))),
            ))
    # Preserve the earlier reviewed set-coverage scenario when the current
    # protected policy adds a new independent technical frontier later.
    set_policy = json.loads((ROOT / automatic.POLICY).read_bytes())
    if set_policy["schema_version"] == 3:
        set_policy["schema_version"] = 2
        del set_policy["frontier"]
    fx.files[automatic.POLICY] = lane.encode(set_policy)
    all_candidates = automatic.candidates(fx.files.__getitem__, automatic.OWNER)
    for candidate in all_candidates.values():
        for path in candidate.inputs:
            fx.files[path] = protected_blob(path)
    fx.discover.audit = lambda candidate, options: automatic.audit_reviewed_tree(
        ROOT, PREVIOUS_MAIN, candidate, options)
    return fx


def simulate_successors(fx, expected):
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

    for index, candidate in enumerate(expected):
        fx.main = str(index + 1) * 40
        result = fx.cycle(automatic=fx.discover, prepare=prepare, launch=launch, promote=promote)
        assert result["status"] == "MODEL_EXITED"
        assert result["task_id"] == candidate.task["id"]
        assert result["automatic_admission"] == candidate.permit(fx.main)
    fx.main = "f" * 40
    held = fx.cycle(automatic=fx.discover, promote=promote, launch=forbidden, claim=forbidden)
    assert held["status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
    assert held["reason"] == "NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP"
    assert held["model_send_authorized"] is False
    assert launched == merged == [candidate.task["id"] for candidate in expected]
    assert len(fx.refs) == len(expected)
    assert fx.doc == source_catalog
    checkpoints = fx.checkpoints()
    assert len([r for r in checkpoints if r["status"] == "PROCESS_STARTED"]) == len(expected)
    assert all(r["student_publication_authorized"] is r["academic_progress"] is False
               for r in checkpoints if r["status"] in {"PROCESS_STARTED", "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED", "INTEGRATED"})
    with closing(sqlite3.connect(fx.db_path)) as db:
        rows = db.execute("SELECT * FROM tasks ORDER BY rowid").fetchall()
    assert rows[:len(historical)] == historical
    assert len(rows) == len(historical) + len(expected)
    assert all(row[2] == "INTEGRATED" for row in rows)


def test_exhausted_catalog_stages_and_dispatches_distinct_requirements_after_integration(exhausted):
    simulate_successors(exhausted, list(automatic.candidates(exhausted.files.__getitem__,
                                                            automatic.OWNER).values()))


def test_eight_integrated_tasks_discover_and_settle_g2_and_g3_set_coverage(exhausted_set_coverage):
    fx = exhausted_set_coverage
    with closing(sqlite3.connect(fx.db_path)) as db:
        assert db.execute("SELECT phase, COUNT(*) FROM tasks GROUP BY phase").fetchall() == [
            ("INTEGRATED", 8)]
    proposals = [row for row in automatic.candidates(fx.files.__getitem__, automatic.OWNER).values()
                 if row.reviewed_base is not None]
    expected = [row for row in proposals if row.task["objective"].endswith("_missing_only_v1")]
    covered = [row for row in proposals if row not in expected]
    assert [row.task["objective"][:2] for row in expected] == ["g2", "g3"]
    assert len(covered) == 2
    for row in covered:
        assert not automatic.has_coverage_gap(row, fx.files.__getitem__, fx.path)
    simulate_successors(fx, expected)


def first_set_candidate(fx):
    return next(row for row in automatic.candidates(fx.files.__getitem__, automatic.OWNER).values()
                if row.reviewed_base is not None)


@pytest.mark.parametrize("tamper, reason", [
    ("source", "SOURCE_OR_TEST_PIN_CHANGED"),
    ("test", "SOURCE_OR_TEST_PIN_CHANGED"),
    ("target", "TARGET_BYTES_UNREVIEWED"),
    ("owner", "OWNER_REQUIRED"),
    ("unreviewed_family", "REQUIREMENT_OUTSIDE_REVIEWED_GRAMMAR"),
    ("acceptance_schema", "REQUIREMENT_OUTSIDE_REVIEWED_GRAMMAR"),
    ("review_base", "REVIEW_BASE_OR_TEST_INVENTORY_UNVERIFIED"),
])
def test_set_coverage_rejects_unreviewed_inputs_before_claim(exhausted_set_coverage, tamper, reason):
    fx = exhausted_set_coverage
    candidate = first_set_candidate(fx)
    policy = json.loads(fx.files[automatic.POLICY])
    scope = policy["set_coverage"]
    if tamper in {"source", "test", "target"}:
        path = candidate.task[tamper]
        fx.files[path] = fx.files.get(path, b"") + b"\n# changed bytes"
    elif tamper == "owner":
        fx.discover.owner = (automatic.OWNER[0], "S-1-5-21-0")
    elif tamper == "unreviewed_family":
        scope["profiles"]["g2_two_pass_source_provenance_v1"] = next(iter(scope["profiles"].values()))
    elif tamper == "acceptance_schema":
        spec = json.loads(fx.files[automatic.MANIFEST])
        rule = next(row for row in spec["requirements"] if row["kind"] == "set_coverage")
        rule["false_flags"][-1] = "scientific_acceptance_authorized"
        fx.files[automatic.MANIFEST] = lane.encode(spec)
        policy["requirements_sha256"] = lane.sha(fx.files[automatic.MANIFEST])
    elif tamper == "review_base":
        scope["reviewed_base"] = "0" * 40
    fx.files[automatic.POLICY] = lane.encode(policy)
    with pytest.raises(ContinuityHold, match=reason):
        fx.cycle(automatic=fx.discover, claim=forbidden, prepare=forbidden, launch=forbidden)
    assert not fx.refs and not fx.calls


def test_set_coverage_rejects_later_unreviewed_duplicate_and_accepts_exact_oracle(
        exhausted_set_coverage, tmp_path):
    fx = exhausted_set_coverage
    candidate = first_set_candidate(fx)
    repo = tmp_path / "offline-git-evidence"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo).decode().strip()

    def commit(message):
        git("add", "--all")
        git("commit", "-m", message)
        return git("rev-parse", "HEAD")

    git("init")
    git("config", "user.name", "Mutation QA Fixture")
    git("config", "user.email", "mutation@example.test")
    git("config", "core.autocrlf", "input")
    for path, body in candidate.read_inputs(fx.files.__getitem__).items():
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    base = commit("Frozen suite")
    candidate = replace(candidate, reviewed_base=base)
    assert automatic.audit_reviewed_tree(repo, base, candidate, [candidate]) == {}
    duplicate = repo / "tests/test_duplicate_coverage.py"
    duplicate.write_bytes(candidate.target_body)
    head = commit("Later unreviewed duplicate")
    with pytest.raises(ContinuityHold, match="UNREVIEWED_SET_COVERAGE_TEST"):
        automatic.audit_reviewed_tree(repo, head, candidate, [candidate])

    target = repo / candidate.task["target"]
    duplicate.rename(target)
    head = commit("Later exact reviewed oracle")
    assert automatic.audit_reviewed_tree(repo, head, candidate, [candidate]) == {}
    target.write_bytes(b"def test_modified():\n    assert True\n")
    head = commit("Later modified oracle")
    with pytest.raises(ContinuityHold, match="TARGET_BYTES_UNREVIEWED"):
        automatic.audit_reviewed_tree(repo, head, candidate, [candidate])


def test_set_coverage_resume_reuses_claim_and_holds_uncertain_model_send(exhausted_set_coverage):
    fx = exhausted_set_coverage
    fx.budget = (fx.day, 10, 15)
    with pytest.raises(ContinuityHold, match="DAILY_QUOTA_EXHAUSTED"):
        fx.cycle(automatic=fx.discover, claim=forbidden, prepare=forbidden, launch=forbidden)
    fx.budget = (fx.day, 0, 15)

    def interrupt_after_claim():
        if fx.refs:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        fx.cycle(automatic=fx.discover, recheck=interrupt_after_claim, launch=forbidden)

    def uncertain_launch(task, _, started):
        fx.launch(task, _, started)
        raise subprocess.TimeoutExpired("stub model transport", 1)

    with pytest.raises(subprocess.TimeoutExpired):
        fx.cycle(automatic=fx.discover, claim=forbidden, launch=uncertain_launch)
    held = fx.cycle(automatic=fx.discover, claim=forbidden, prepare=forbidden, launch=forbidden)
    assert held["status"] == "HELD_TASK_RECONCILIATION" and held["phase"] == "PROCESS_STARTED"
    assert fx.calls == ["create", "launch"]
    assert held["student_publication_authorized"] is held["academic_progress"] is False


def test_set_coverage_postworker_independently_commits_two_files_and_holds_uncertain_writes(
        exhausted_set_coverage, monkeypatch):
    fx = exhausted_set_coverage
    initial = first_set_candidate(fx)
    worktree = fx.path / "offline-postworker"
    worktree.mkdir()
    execute = postworker.execute

    def git(*args):
        return execute(["git", *args], cwd=worktree).decode().strip()

    git("init", "-b", "work/yoga6-reviewed-" + initial.task["id"])
    git("config", "user.name", "Mutation QA Fixture")
    git("config", "user.email", "mutation@example.test")
    git("config", "core.autocrlf", "true")
    git("config", "core.longpaths", "true")
    (worktree / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
    for path, body in initial.read_inputs(fx.files.__getitem__).items():
        target = worktree / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    git("add", "--all")
    git("commit", "-m", "Frozen set coverage baseline")
    policy = json.loads(fx.files[automatic.POLICY])
    policy["set_coverage"]["reviewed_base"] = git("rev-parse", "HEAD")
    (worktree / automatic.POLICY).write_bytes(lane.encode(policy))
    git("add", "--", automatic.POLICY)
    git("commit", "-m", "Simulated protected policy")
    main = git("rev-parse", "HEAD")
    (worktree / "development_specs/change_reviews").mkdir()
    candidate = automatic.candidates(lambda path: (worktree / path).read_bytes(),
                                     automatic.OWNER)[initial.task["id"]]
    task = candidate.task
    permit = candidate.permit(main)
    log = b"isolated successful worker log"
    (fx.path / (task["id"] + ".log")).write_bytes(log)
    (worktree / task["target"]).write_bytes(candidate.target_body)
    evidence = {"task_id": task["id"], "main_sha": main, "worktree": str(worktree), "exit": 0,
                "automatic_admission": permit, "approval_sha256": lane.sha(lane.encode(permit)),
                "task_sha256": permit["task_sha256"], "result_sha256": permit["target_sha256"],
                "qa_log_sha256": lane.sha(lane.encode(permit["qa"])), "log_sha256": lane.sha(log)}
    forged = deepcopy(evidence)
    forged["automatic_admission"]["student_publication_authorized"] = 0
    with pytest.raises(ContinuityHold, match="STAGED_APPROVAL_CHANGED"):
        postworker.verify_or_prepare_pr(worktree, fx.path, main, task, forged, api=forbidden)

    writes = []
    remote = b""

    def intercept(args, **kwargs):
        if args[:2] == ["git", "ls-remote"]:
            return remote
        if args[:2] == ["git", "push"] or args[:3] == ["gh", "pr", "create"]:
            writes.append(args)
            raise subprocess.TimeoutExpired(args, 90)
        return execute(args, **kwargs)

    monkeypatch.setattr(postworker, "candidate_prs", lambda *_: [])
    monkeypatch.setattr(postworker, "execute", intercept)
    args = worktree, fx.path, main, task, evidence
    with pytest.raises(subprocess.TimeoutExpired):
        postworker.verify_or_prepare_pr(*args, api=forbidden)
    head = git("rev-parse", "HEAD")
    assert head != main
    delta = git("diff", "--name-status", main, head).splitlines()
    assert len(delta) == 2 and all(row.startswith("A\t") for row in delta)
    assert "A\t" + task["target"] in delta
    manifest = next(row[2:] for row in delta if "change_reviews/" in row)
    review_bytes = (worktree / manifest).read_bytes()
    assert json.loads(review_bytes) == postworker.reviewed_manifest(
        task, evidence, postworker.automatic_test_review(evidence["result_sha256"]))
    assert not git("status", "--porcelain")

    def pr_files(_):
        return [{"filename": path, "status": "added", "sha": postworker.git_blob(body)}
                for path, body in ((task["target"], candidate.target_body), (manifest, review_bytes))]

    remote_review = {task["target"]: candidate.target_body, manifest: review_bytes}
    monkeypatch.setattr(postworker, "get_file", lambda api, path, sha: remote_review[path])
    pr = {"number": 1, "state": "open", "merged": False, "base": {"ref": "main", "sha": main},
          "head": {"repo": {"full_name": postworker.REPO}, "sha": head}}
    assert postworker.verify_pr(pr_files, task, evidence, pr, main)["status"] == "WAIT_PROTECTED_POSTWORKER_PR"
    invalid_review = json.loads(review_bytes)
    invalid_review["technical_review"]["scientific_acceptance"] = 0
    remote_review[manifest] = lane.encode(invalid_review)
    with pytest.raises(ContinuityHold, match="AUTOMATIC_REVIEW_LINEAGE_CHANGED"):
        postworker.verify_pr(pr_files, task, evidence, pr, main)

    with pytest.raises(ContinuityHold, match="REMOTE_HEAD_NOT_RECONCILED"):
        postworker.verify_or_prepare_pr(*args, api=forbidden)
    remote = head.encode()
    with pytest.raises(subprocess.TimeoutExpired):
        postworker.verify_or_prepare_pr(*args, api=forbidden)
    with pytest.raises(ContinuityHold, match="UNCERTAIN_NO_REPLAY"):
        postworker.verify_or_prepare_pr(*args, api=forbidden)
    assert [row[:2] for row in writes] == [["git", "push"], ["gh", "pr"]]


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
    assert report["status"] == "VERIFIED_TECHNICAL_SCOPE_EXHAUSTED"
    assert report["reason"] == "NO_INDEPENDENTLY_VERIFIED_UNTESTED_SOURCE_GAP"
    assert report["model_send_authorized"] is False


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
