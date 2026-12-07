"""Offline Windows fault injection for the native reviewed Codex selector."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import subprocess
import threading

import pytest

from selenium_pipeline import development_yoga6_next_task_v1 as lane
from selenium_pipeline.development_five_gates_v1 import ContinuityHold
from selenium_pipeline.development_global_task_claim_v1 import reserve_task

ROOT = Path(__file__).resolve().parents[1]
MAIN = "a" * 40
PARENT = "b" * 40
LOG_HASH = lane.sha(b"independent Windows tests passed")


class Fixture:
    def __init__(self, path):
        self.path = path
        self.db_path = path / "selector.sqlite3"
        self.doc = json.loads((ROOT / lane.CATALOG).read_bytes())
        # Fixture isolates the original one-task transition scenario.
        self.doc['candidates'] = self.doc['candidates'][:1]
        self.permits = {"schema_version": 1, "kind": "YOGA6_REVIEWED_CODEX_AUTHORIZATIONS",
                        "approvals": [], "settlements": []}
        self.task = self.doc["candidates"][0]
        self.task_id = self.task["id"]
        self.calls = []
        self.refs = {}
        self.day = "2026-12-04"
        self.budget = (self.day, 0, 15)
        self.counters = threading.Lock()
        self.main = MAIN
        self.parent = PARENT
        self.files = {self.task[key]: (ROOT / self.task[key]).read_bytes() for key in ("source", "test")}

    def approve(self, task=None):
        task = task or self.task
        review_file = ("development_specs/source_reviews/test_yoga6_source_review_"
                       + task["id"].split("-")[1][:12] + ".json")
        review = {
            "schema_version": 1, "kind": "INDEPENDENT_CODEX_SOURCE_REVIEW",
            "reviewer": "reviewer", "author": "codex-gpt-6.2-sol",
            "task_id": task["id"], "task_sha256": lane.sha(lane.encode(task)),
            "reviewed_base": self.parent,
            "authorization_basis": "USER_STANDING_SOURCE_ONLY_LONG_HORIZON",
            "disposition": "REVIEWED_SOURCE_ONLY_CODEX_TASK",
            "student_publication_authorized": False, "paid_fallback_authorized": False,
        }
        body = lane.encode(review)
        self.files[review_file] = body
        permit = {"task_id": task["id"], "task_sha256": review["task_sha256"],
                  "owner_sid": lane.SID, "owner_pc": lane.OWNER, "reviewer": "reviewer",
                  "review_file": review_file, "review_sha256": lane.sha(body),
                  "purpose": "APPROVED_CODEX_MODEL_SEND", "reviewed_base": self.parent,
                  "student_publication_authorized": False}
        self.permits["approvals"].append(permit)
        return permit

    def create(self, path, ref, base):
        assert path.endswith("/git/refs")
        with self.counters:
            self.calls.append("create")
            if ref in self.refs:
                raise ContinuityHold("GITHUB_REF_ALREADY_EXISTS")
            self.refs[ref] = {"ref": ref, "object": {"sha": base}}
            return self.refs[ref]

    def claim(self, task_id, base):
        return reserve_task(task_id=task_id, owner_pc=lane.OWNER, verified_main_sha=base,
                            creator=self.create, reader=lambda url: self.refs["refs/heads/" + url.split("/heads/")[1]],
                            main_reader=lambda: self.main)

    def launch(self, task, worktree, started):
        # Local fixture process only. No Codex, browser, provider, or GitHub call.
        self.calls.append("launch")
        with subprocess.Popen(["cmd.exe", "/d", "/c", "exit", "0"]) as child:
            started(child.pid)
            assert child.wait(timeout=15) == 0
        return {"exit": 0, "log_sha256": LOG_HASH, "result_sha256": lane.sha(b"reviewable source")}

    def cycle(self, **overrides):
        tasks, approvals, settlements = lane.load_catalog(self.doc, self.permits, set())
        with closing(sqlite3.connect(self.db_path, timeout=15)) as db:
            ledger = lane.DispatchLedger(db)
            args = dict(ledger=ledger, main=self.main, parent=self.parent, catalog=tasks,
                        approvals=approvals, settlements=settlements, pin=self.files.__getitem__,
                        recheck=lambda: None, qa=lambda _: LOG_HASH,
                        budget=lambda: self.budget, review=lambda _: None, claim=self.claim,
                        prepare=lambda task: self.path / task["id"], launch=self.launch,
                        observe_claim=lambda ref, base: "CLAIM_REF_AT_EXPECTED_MAIN" if ref in self.refs else "UNKNOWN")
            args.update(overrides)
            return lane.select_and_dispatch(**args)

    def checkpoints(self):
        with closing(sqlite3.connect(self.db_path)) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT evidence FROM checkpoints ORDER BY rowid")]


@pytest.fixture
def fx(tmp_path):
    return Fixture(tmp_path)


def forbidden(*_args):
    pytest.fail("External effect reached before authorization")


def test_candidate_wait_is_durable_and_no_historical_request_is_scheduled(fx):
    first = fx.cycle(claim=forbidden, prepare=forbidden, launch=forbidden)
    assert first == fx.cycle(claim=forbidden, prepare=forbidden, launch=forbidden)
    assert first == {"status": "WAIT_FRESH_APPROVED_TASK", "main_sha": MAIN,
                     "candidate_id": fx.task_id, "candidate_qa_log_sha256": LOG_HASH,
                     "student_publication_authorized": False, "academic_progress": False}
    assert fx.checkpoints() == [first]
    assert fx.calls == []


def test_dry_run_validates_approval_but_cannot_claim_or_start(fx):
    fx.approve()
    result = fx.cycle(dry_run=True, claim=forbidden, prepare=forbidden, launch=forbidden)
    assert result["status"] == "DRY_RUN_ELIGIBLE"
    assert fx.checkpoints() == []


def test_competing_claims_and_restart_never_repeat_send(fx):
    fx.approve()
    other_path = fx.path / "other-local-store"
    other_path.mkdir()
    other = Fixture(other_path)
    other.approve()
    # Separate local ledgers share a simulated atomic GitHub ref service.
    # Force both callers to reach it before granting a single claim.
    barrier = threading.Barrier(2)
    def competing_claim(task_id, base):
        barrier.wait(timeout=10)
        return fx.claim(task_id, base)

    def cycle(instance):
        try:
            return instance.cycle(claim=competing_claim)["status"]
        except ContinuityHold as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = set(pool.map(cycle, (fx, other)))
    assert statuses == {"MODEL_EXITED", "GITHUB_REF_ALREADY_EXISTS"}
    assert fx.calls.count("create") == 2
    assert (fx.calls + other.calls).count("launch") == 1
    assert len(fx.refs) == 1
    for instance in (fx, other):
        before = instance.checkpoints()
        followup = instance.cycle(claim=forbidden, launch=forbidden)
        assert followup["status"] in {"HELD_TASK_RECONCILIATION", "HELD_CLAIM_NO_REPLAY"}
        assert followup == instance.cycle(claim=forbidden, launch=forbidden)
        assert instance.checkpoints()[:-1] == before
    checkpoints = fx.checkpoints() + other.checkpoints()
    start = next(row for row in checkpoints if row["status"] == "PROCESS_STARTED")
    assert start["pid"] > 0
    assert start["student_publication_authorized"] is start["academic_progress"] is False


@pytest.mark.parametrize("daily,lifetime,reason", [(10, 15, "DAILY"), (2, 64, "LIFETIME")])
def test_existing_quota_including_sidecars_stops_before_claim(fx, daily, lifetime, reason):
    fx.approve()
    fx.budget = (fx.day, daily, lifetime)
    with pytest.raises(ContinuityHold, match=reason + "_QUOTA_EXHAUSTED"):
        fx.cycle(claim=forbidden, prepare=forbidden, launch=forbidden)
    assert fx.calls == []


def test_lost_create_response_is_reconciled_read_only(fx):
    fx.approve()

    def lost_response(task_id, base):
        fx.claim(task_id, base)
        raise TimeoutError("connection lost after server created ref")

    with pytest.raises(TimeoutError):
        fx.cycle(claim=lost_response, launch=forbidden)
    result = fx.cycle(claim=forbidden, launch=forbidden)
    assert result["status"] == "HELD_CLAIM_NO_REPLAY"
    assert result["ref_observation"] == "CLAIM_REF_AT_EXPECTED_MAIN"
    assert fx.calls == ["create"]


def test_model_transport_uncertainty_charges_original_intent_and_never_replays(fx):
    fx.approve()

    def lose_start(_task, _worktree, started):
        with subprocess.Popen(["cmd.exe", "/d", "/c", "exit", "1"]) as child:
            started(child.pid)
        raise subprocess.TimeoutExpired("local fixture", 1)

    with pytest.raises(subprocess.TimeoutExpired):
        fx.cycle(launch=lose_start)
    assert fx.cycle(claim=forbidden, launch=forbidden)["phase"] == "PROCESS_STARTED"
    with closing(sqlite3.connect(fx.db_path)) as db:
        assert db.execute("SELECT local_day FROM tasks").fetchone() == (fx.day,)
    assert fx.calls == ["create"]


def test_restart_after_charged_intent_without_pid_holds(fx):
    fx.approve()

    def interrupted(*_):
        raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        fx.cycle(launch=interrupted)
    assert fx.cycle(launch=forbidden)["phase"] == "MODEL_INTENT"
    assert not any(row["status"] == "PROCESS_STARTED" for row in fx.checkpoints())


def test_restart_resumes_verified_claim_before_model_intent_without_new_create(fx):
    fx.approve()

    def stop_after_claim():
        if fx.refs:
            raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        fx.cycle(recheck=stop_after_claim, launch=forbidden)
    assert not any(row["status"] == "MODEL_INTENT" for row in fx.checkpoints())
    assert fx.cycle(claim=forbidden)["status"] == "MODEL_EXITED"
    assert fx.calls == ["create", "launch"]


def test_real_isolated_worktree_rejects_tampering_before_start(fx):
    repo = fx.path / "owner-checkout"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(repo), *args]).decode().strip()

    git("init", "-b", "main")
    git("config", "user.name", "Source-only fixture")
    git("config", "user.email", "fixture@example.invalid")
    (repo / ".gitattributes").write_bytes((ROOT / ".gitattributes").read_bytes())
    for name, body in fx.files.items():
        path = repo / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(body)
    git("add", ".")
    git("commit", "-m", "Independent source and test fixture")
    base = git("rev-parse", "HEAD")
    worktree = lane.prepare_worktree(repo, fx.path, base, fx.task)
    assert lane.prepare_worktree(repo, fx.path, base, fx.task) == worktree
    (worktree / fx.task["source"]).write_bytes(b"# changed after candidate preparation")
    with pytest.raises(ContinuityHold, match="ISOLATED_WORKTREE_CHANGED"):
        lane.verify_worktree(repo, worktree, base, fx.task)
    assert git("status", "--porcelain") == ""


def test_protected_main_advance_after_global_claim_cannot_start(fx):
    fx.approve()

    def advancing_claim(task_id, base):
        receipt = fx.claim(task_id, base)
        fx.main = "c" * 40
        return receipt

    def recheck():
        lane.require(fx.main == MAIN, "CODEX_MAIN_ADVANCED")

    with pytest.raises(ContinuityHold, match="MAIN_ADVANCED"):
        fx.cycle(claim=advancing_claim, recheck=recheck, launch=forbidden)
    fx.parent = MAIN
    assert fx.cycle(claim=forbidden, launch=forbidden)["phase"] == "CLAIM_VERIFIED"


def test_protected_main_advance_invalidates_old_review_base(fx):
    fx.approve()
    fx.main = "c" * 40
    fx.parent = MAIN
    assert fx.cycle(claim=forbidden, launch=forbidden)["status"] == "WAIT_FRESH_APPROVED_TASK"


@pytest.mark.parametrize("field", ["source", "test"])
def test_tampered_pinned_inputs_cannot_start(fx, field):
    fx.approve()
    fx.files[fx.task[field]] += b"# not independently reviewed"
    with pytest.raises(ContinuityHold, match="HASH_CHANGED"):
        fx.cycle(claim=forbidden, launch=forbidden)


def test_failed_qa_or_protected_ci_cannot_start(fx, monkeypatch):
    fx.approve()
    assert fx.cycle(qa=lambda _: None, claim=forbidden, launch=forbidden)["status"] == (
        "HELD_CODEX_APPROVED_TASKS_QA_UNACCEPTED")

    def failed_ci(args, **_):
        raise subprocess.CalledProcessError(
            2, args, output=b'{"status":"INTEGRATION_HELD","reason":"Windows exact-head CI failed"}')

    monkeypatch.setattr(lane, "command", failed_ci)
    with pytest.raises(ContinuityHold, match="Windows exact-head CI failed"):
        lane.verify_native_settlement(fx.path / "integrator.py", fx.path, MAIN)


def test_protected_source_review_succeeds_without_fake_github_reviewer(fx, monkeypatch):
    permit = fx.approve()
    pull = {"merged": True, "base": {"ref": "main"},
            "merge_commit_sha": MAIN, "head": {"sha": "d" * 40},
            "user": {"login": "author"}}
    calls = []
    def github_read(path):
        calls.append(path)
        assert "/reviews?" not in path
        return pull
    monkeypatch.setattr(lane, "gh_api", github_read)
    proof = {"main_pr": 735, "main_pr_head": "d" * 40, "main_sha": MAIN, "main_windows_run": 5432}
    attest = lambda path: fx.files[path]
    assert lane.native_review(permit, proof, attest) == {
        "review_kind": "PROTECTED_MAIN_PINNED_SOURCE_REVIEW",
        "review_sha256": permit["review_sha256"], "reviewer": "reviewer",
        "pr": 735, "head": "d" * 40, "windows_run": 5432}
    assert len(calls) == 1
    pull["merged"] = False
    with pytest.raises(ContinuityHold, match="MERGE_REVIEW_SOURCE_CHANGED"):
        lane.native_review(permit, proof, attest)
    pull["merged"] = True
    fx.files[permit["review_file"]] += b"changed"
    with pytest.raises(ContinuityHold, match="SOURCE_REVIEW_HASH_CHANGED"):
        lane.native_review(permit, proof, attest)
    review = json.loads(fx.files[permit["review_file"]][:-7])
    review["student_publication_authorized"] = True
    fx.files[permit["review_file"]] = lane.encode(review)
    permit["review_sha256"] = lane.sha(fx.files[permit["review_file"]])
    with pytest.raises(ContinuityHold, match="INDEPENDENT_SOURCE_REVIEW_UNATTESTED"):
        lane.native_review(permit, proof, attest)


def test_historical_tasks_and_selenium_authorizations_are_not_codex_tasks(fx):
    for legacy_id in ("c" * 64, "development_root_cause_work_v1", "g3_png_asset_coverage_v1"):
        task = deepcopy(fx.task)
        task["id"] = legacy_id
        with pytest.raises(ContinuityHold, match="CANDIDATE_INVALID"):
            lane.load_catalog({**fx.doc, "candidates": [task]}, fx.permits, set())
    with pytest.raises(ContinuityHold, match="CANDIDATE_INVALID"):
        lane.load_catalog(fx.doc, fx.permits, {fx.task["objective"]})
    row = fx.approve()
    row["student_publication_authorized"] = True
    with pytest.raises(ContinuityHold, match="APPROVAL_INVALID"):
        fx.cycle(claim=forbidden, launch=forbidden)


def test_certified_protected_result_admits_next_distinct_task_after_restart(fx):
    fx.approve()
    first = fx.cycle()
    assert first["status"] == "MODEL_EXITED"
    assert fx.cycle()["status"] == "HELD_TASK_RECONCILIATION"
    fx.main, fx.parent = "c" * 40, MAIN
    fx.permits["settlements"] = [{"task_id": fx.task_id, "result_sha256": first["result_sha256"]}]
    fx.files[fx.task["target"]] = b"reviewable source"
    next_task = {**fx.task, "objective": "different_scope_v1", "requires": [fx.task_id],
                 "target": "tests/test_different_scope_v1.py"}
    next_task["id"] = lane.identity(next_task["objective"])
    fx.doc["candidates"].append(next_task)
    fx.approve(next_task)
    assert fx.cycle()["task_id"] == next_task["id"]
    assert fx.calls == ["create", "launch", "create", "launch"]
    assert any(row["status"] == "INTEGRATED" and row["task_id"] == fx.task_id for row in fx.checkpoints())


def test_real_source_only_g3_qa_is_cached_without_provider(fx):
    log_sha = lane.run_qa(ROOT, fx.path, MAIN, fx.task)
    assert lane.matches(lane.SHA256, log_sha)
    result = next(fx.path.glob("qa_*/result_*.json"))
    witness = result.stat().st_mtime_ns
    assert lane.run_qa(ROOT, fx.path, MAIN, fx.task) == log_sha
    assert result.stat().st_mtime_ns == witness
    result.with_name("pytest.log").write_text("changed evidence", encoding="utf-8")
    with pytest.raises(ContinuityHold, match="RECEIPT_CHANGED"):
        lane.run_qa(ROOT, fx.path, MAIN, fx.task)


def test_postworker_exit_is_reconciled_through_existing_protected_pr_without_resend(fx):
    fx.approve()
    terminal=fx.cycle()
    assert terminal["status"]=="MODEL_EXITED"
    assert fx.calls.count("launch")==1
    review_calls=[]
    def pending(task,evidence,main):
        review_calls.append(("pending",task["id"],main))
        return {"status":"WAIT_PROTECTED_POSTWORKER_PR","pr":736}
    first=fx.cycle(promote=pending,launch=forbidden,claim=forbidden)
    second=fx.cycle(promote=pending,launch=forbidden,claim=forbidden)
    assert first==second
    assert first["status"]=="POSTWORKER_PROMOTION_PENDING"
    assert first["main_sha"]==MAIN  # current source is attested during CI wait
    assert len(review_calls)==2
    assert fx.calls.count("launch")==1
    fx.files[fx.task["target"]]=b"reviewable source"
    def merged(task,evidence,main):
        return {
          "status":"PROTECTED_POSTWORKER_INTEGRATED",
          "result_sha256":evidence["result_sha256"],
          "pr":736,
          "merge_sha":"c"*40,
          "ci_run":1337,
          "owner_refresh":"CLEAN_EXACT_MAIN_SOURCE_ONLY_NO_NATIVE_DELTA"
        }
    settled=fx.cycle(promote=merged,launch=forbidden,claim=forbidden)
    assert settled["status"]=="WAIT_FRESH_APPROVED_TASK"
    assert fx.calls.count("launch")==1
    with closing(sqlite3.connect(fx.db_path)) as db:
        phase,raw=db.execute("SELECT phase,evidence FROM tasks WHERE id=?",
                             (fx.task_id,)).fetchone()
        assert phase=="INTEGRATED"
        receipt=json.loads(raw)
        assert receipt["protected_pr"]==736
        assert receipt["exact_head_windows_ci"]==1337
        assert receipt["student_publication_authorized"] is False


def test_postworker_dry_run_never_promotes_or_writes_to_github(fx):
    fx.approve()
    assert fx.cycle()["status"]=="MODEL_EXITED"
    dry=fx.cycle(dry_run=True,promote=forbidden,claim=forbidden,launch=forbidden)
    assert dry["status"]=="DRY_RUN_POSTWORKER_RECONCILIATION_REQUIRED"
    assert fx.calls.count("launch")==1


def test_invalid_postworker_merge_attestation_fails_closed_without_replay(fx):
    fx.approve()
    assert fx.cycle()["status"]=="MODEL_EXITED"
    def bad_promote(task,evidence,main):
        return {
          "status":"PROTECTED_POSTWORKER_INTEGRATED",
          "result_sha256":"0"*64,
          "pr":736,"merge_sha":"c"*40,"ci_run":1337,
          "owner_refresh":"CLEAN_EXACT_MAIN_SOURCE_ONLY_NO_NATIVE_DELTA"
        }
    with pytest.raises(ContinuityHold,match="POSTWORKER_PROTECTED_RESULT_UNATTESTED"):
        fx.cycle(promote=bad_promote,claim=forbidden,launch=forbidden)
    with closing(sqlite3.connect(fx.db_path)) as db:
        assert db.execute("SELECT phase FROM tasks WHERE id=?",
                          (fx.task_id,)).fetchone()[0]=="MODEL_EXITED"

def test_verified_review_base_ancestry_allows_next_distinct_task_after_merge(fx):
    fx.approve()
    first = fx.cycle()
    assert first["status"] == "MODEL_EXITED"
    next_task = {**fx.task, "objective": "reviewed_source_successor_v1",
                 "requires": [fx.task_id], "target": "tests/test_reviewed_successor_v1.py"}
    next_task["id"] = lane.identity(next_task["objective"])
    fx.doc["candidates"].append(next_task)
    fx.approve(next_task)
    fx.permits["settlements"] = [{"task_id": fx.task_id, "result_sha256": first["result_sha256"]}]
    fx.files[fx.task["target"]] = b"reviewable source"
    fx.main, fx.parent = "c" * 40, MAIN
    assert fx.cycle(claim=forbidden, launch=forbidden)["status"] == "WAIT_FRESH_APPROVED_TASK"
    assert fx.cycle(reviewed_ancestor=lambda base: base == PARENT)["task_id"] == next_task["id"]
    assert fx.calls == ["create", "launch", "create", "launch"]

def test_unverified_ancestry_or_changed_source_cannot_launch(fx):
    fx.approve()
    fx.main, fx.parent = "c" * 40, MAIN
    assert fx.cycle(reviewed_ancestor=lambda _: False,
                    claim=forbidden, launch=forbidden)["status"] == "WAIT_FRESH_APPROVED_TASK"
    fx.files[fx.task["source"]] += b"# changed after independent review"
    with pytest.raises(ContinuityHold, match="HASH_CHANGED"):
        fx.cycle(reviewed_ancestor=lambda _: True, claim=forbidden, launch=forbidden)
