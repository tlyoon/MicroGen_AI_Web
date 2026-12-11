"""Offline regression: clean new PC must not claim already integrated tasks."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from tests.test_development_g2g3_requirement_task_factory_v1 import env, git, call
from selenium_pipeline import development_source_pinned_next_job_v1 as selector
from selenium_pipeline import development_g2g3_requirement_task_factory_v1 as factory
from selenium_pipeline import development_persistent_selenium_author_v1 as author
from selenium_pipeline.development_five_gates_v1 import ContinuityHold, global_claim_ref
from selenium_pipeline.development_global_task_claim_v1 import reserve_task

SOURCE = Path(__file__).resolve().parents[1]


def commit(env, message):
    main = env["main"]
    (main / ".gitattributes").write_bytes(b"tests/* -text\x0a")
    git(main, "add", ".")
    git(main, "commit", "-m", message)


def catalog(env):
    main = env["main"]
    root = main / "development_specs"
    original = SOURCE / "development_specs"
    path = root / "approved_source_jobs_v1.json"
    path.write_bytes((original / path.name).read_bytes())
    rows = json.loads(path.read_text(encoding="utf8"))["jobs"]
    for row in rows:
        spec = root / row["spec_path"]
        spec.parent.mkdir(exist_ok=True)
        spec.write_bytes((original / row["spec_path"]).read_bytes())
    return path, rows


def pair(main, target, test, original, variant="exact"):
    if variant != "test_only":
        (main / target).write_bytes((SOURCE / target).read_bytes())
    if variant != "target_only":
        (main / test).write_bytes(original if variant != "wrong_test" else b"# changed independent test\x0a")


def select(env, path):
    return selector.select(catalog_path=path, backlog_root=env["backlog"],
                           repo_root=env["main"], git=env["git"])


def assert_no_job(env):
    assert not list((env["backlog"] / "inbox").iterdir())
    assert not list((env["backlog"] / "state").iterdir())
    assert not list((env["backlog"].parent / "MICROGEN_AUTONOMOUS_CODE_WORKTREES_V1").iterdir())
    assert not (env["backlog"] / "derived_requirements_v1").exists()


def test_fresh_pc_skips_exact_integrated_catalog_and_derives_distinct_job(env):
    path, rows = catalog(env)
    for row in rows:
        pair(env["main"], row["target"], row["test"], (path.parent / row["spec_path"]).read_bytes())
    commit(env, "Previously integrated reviewed catalog")
    result = select(env, path)
    assert result["status"] == "SOURCE_GROUNDED_INDEPENDENT_TEST_JOB_STAGED"
    assert result["job"] not in {row["job_id"] for row in rows}
    assert set(result["reconciled_source_jobs"]) == {row["job_id"] for row in rows}
    assert result["model_sends"] == 0
    assert len(list((env["backlog"] / "inbox").glob("*.json"))) == 1


def test_fresh_pc_skips_first_exact_catalog_job_and_stages_next(env):
    path, rows = catalog(env)
    row = rows[0]
    pair(env["main"], row["target"], row["test"], (path.parent / row["spec_path"]).read_bytes())
    commit(env, "First reviewed catalog job integrated")
    result = select(env, path)
    assert result["job"] == rows[1]["job_id"]
    assert result["reconciled_source_jobs"] == [row["job_id"]]


@pytest.mark.parametrize("variant", ["target_only", "test_only", "wrong_test"])
def test_catalog_partial_or_mismatched_pair_holds_before_any_new_job(env, variant):
    path, rows = catalog(env)
    row = rows[0]
    pair(env["main"], row["target"], row["test"], (path.parent / row["spec_path"]).read_bytes(), variant)
    commit(env, "Ambiguous existing source evidence")
    with pytest.raises(ValueError, match="EXISTING_SOURCE_PAIR"):
        select(env, path)
    assert_no_job(env)


def requirements(env):
    return json.loads((env["main"] / factory.MANIFEST).read_text(encoding="utf8"))["requirements"]


def derived_pair(env, row, variant="exact"):
    name = row["id"]
    pair(env["main"], "selenium_pipeline/" + name + ".py", "tests/test_" + name + ".py",
         factory.compile_independent_test(row), variant)


def test_fresh_pc_reconciles_all_integrated_derived_jobs_without_new_send(env):
    rows = requirements(env)
    for row in rows:
        derived_pair(env, row)
    commit(env, "Previously integrated technical requirements")
    result = call(env)
    assert result["status"] == "SOURCE_G2G3_REQUIREMENT_TEST_JOBS_EXHAUSTED"
    assert set(result["reconciled_source_jobs"]) == {row["id"] for row in rows}
    assert result["model_sends"] == result["paid_api_requests"] == 0
    assert_no_job(env)


def test_derived_selector_continues_after_exact_integrated_pair(env):
    rows = requirements(env)
    derived_pair(env, rows[0])
    commit(env, "First derived source job integrated")
    result = call(env)
    assert result["job"] == rows[1]["id"]
    assert result["reconciled_source_jobs"] == [rows[0]["id"]]


@pytest.mark.parametrize("variant", ["target_only", "test_only", "wrong_test"])
def test_derived_partial_or_mismatched_pair_holds_without_mutation(env, variant):
    derived_pair(env, requirements(env)[0], variant)
    commit(env, "Ambiguous derived source evidence")
    with pytest.raises(ValueError, match="EXISTING_SOURCE_PAIR"):
        call(env)
    assert_no_job(env)


def test_fresh_backlog_and_missing_academic_checkpoint_reconcile_all_nine_pairs(env, monkeypatch):
    path, rows = catalog(env)
    derived = requirements(env)
    for row in rows:
        pair(env["main"], row["target"], row["test"], (path.parent / row["spec_path"]).read_bytes())
    for rule in derived:
        derived_pair(env, rule)
    commit(env, "Existing engineering source and independent technical tests")
    env["hb"].unlink()
    server = ClaimServer(env, monkeypatch)

    result = select(env, path)

    assert result["status"] == "SOURCE_G2G3_CHECKPOINT_UNAVAILABLE_NO_NEW_JOB"
    assert result["reconciled_source_jobs"] == [row["job_id"] for row in rows] + [row["id"] for row in derived]
    assert result["new_coding_jobs"] == result["model_sends"] == 0
    assert not server.lookups and not server.posts
    assert_no_job(env)


@pytest.mark.parametrize("lane", ["catalog", "derived"])
def test_worktree_changes_hidden_from_git_status_do_not_certify_pair(env, lane):
    if lane == "catalog":
        path, rows = catalog(env)
        row = rows[0]
        target = row["target"]
        pair(env["main"], target, row["test"], (path.parent / row["spec_path"]).read_bytes())
    else:
        row = requirements(env)[0]
        target = f"selenium_pipeline/{row['id']}.py"
        derived_pair(env, row)
    commit(env, "Previously integrated source pair")
    main = env["main"]
    git(main, "update-index", "--assume-unchanged", "--", target)
    (main / target).write_bytes(b"# changed worktree target\n")
    assert git(main, "status", "--porcelain") == ""

    with pytest.raises(selector.ExistingSourcePairHold, match="WORKTREE_BLOB_MISMATCH"):
        select(env, path) if lane == "catalog" else call(env)
    assert_no_job(env)


def test_unreviewed_catalog_bytes_hidden_from_git_status_hold(env):
    path, _ = catalog(env)
    commit(env, "Original reviewed catalog")
    git(env["main"], "update-index", "--assume-unchanged", "--", path.relative_to(env["main"]).as_posix())
    path.write_bytes(path.read_bytes() + b"\n")
    assert git(env["main"], "status", "--porcelain") == ""
    with pytest.raises(ValueError, match="differs from pinned Git source"):
        select(env, path)
    assert_no_job(env)


def test_catalog_file_and_pinned_bytes_parse_identically(env, monkeypatch):
    path, rows = catalog(env)
    commit(env, "Original reviewed catalog")
    main = env["main"]
    current = git(main, "rev-parse", "HEAD")
    data = path.read_bytes()
    monkeypatch.setattr(selector, "CATALOG_SHA256", hashlib.sha256(data).hexdigest())

    reviewed = selector.read_pinned_catalog(main, current, env["git"])
    assert reviewed["jobs"] == rows
    assert selector._catalog(data, reviewed_main=False) == reviewed

    with pytest.raises(ValueError, match="SHA differs"):
        selector._catalog(data + b"\n", reviewed_main=False)
    with pytest.raises(ValueError, match="nonempty bounded bytes"):
        selector._catalog(path, reviewed_main=True)


def test_pinned_catalog_rejects_missing_nonregular_and_oversized_files(env):
    path, _ = catalog(env)
    commit(env, "Original reviewed catalog")
    main = env["main"]
    current = git(main, "rev-parse", "HEAD")

    path.unlink()
    with pytest.raises(ValueError, match="Unsafe reviewed Git file"):
        selector.read_pinned_catalog(main, current, env["git"])

    path.mkdir()
    with pytest.raises(ValueError, match="Unsafe reviewed Git file"):
        selector.read_pinned_catalog(main, current, env["git"])

    path.rmdir()
    path.write_bytes(b" " * (selector.CATALOG_MAX_BYTES + 1))
    with pytest.raises(ValueError, match="Unsafe reviewed Git file"):
        selector.read_pinned_catalog(main, current, env["git"])


def test_ignored_source_path_is_not_an_absent_source_pair(env):
    path, rows = catalog(env)
    row = rows[0]
    main = env["main"]
    (main / ".gitignore").write_bytes((row["target"] + "\n").encode())
    commit(env, "Ignore file at target path")
    (main / row["target"]).write_bytes(b"# untracked original source\n")
    assert git(main, "status", "--porcelain") == ""
    with pytest.raises(selector.ExistingSourcePairHold, match="UNTRACKED_PATH"):
        select(env, path)
    assert_no_job(env)


class ClaimServer:
    """Local fault injection of the real create, read-back and current-main protocol."""

    def __init__(self, env, monkeypatch):
        self.git = env["git"]
        self.current = git(env["main"], "rev-parse", "HEAD")
        self.refs = {}
        self.posts = []
        self.lookups = []
        self.fail_after_post = False
        self.advance_after_post = False
        self.competing_task = None
        self.drift_on_main_read = None
        self.main_reads = 0
        env["git"] = self.command
        monkeypatch.setattr(selector, "cmd", env["git"])
        monkeypatch.setattr(selector, "reserve_task", self.reserve)
        monkeypatch.setattr(selector.socket, "gethostname", lambda: "zenbook")
        monkeypatch.delenv("COMPUTERNAME", raising=False)

    def command(self, args, timeout=60):
        if args == selector.MAIN_QUERY:
            self.main_reads += 1
            if self.main_reads == self.drift_on_main_read:
                self.current = "b" * 40
            return self.current
        if args[:2] == ["gh", "api"]:
            prefix = "refs/" + args[2].split("/matching-refs/", 1)[1]
            self.lookups.append(prefix)
            return json.dumps([self.refs[ref] for ref in self.refs if ref.startswith(prefix)])
        return self.git(args, timeout=timeout)

    def original(self, ident):
        ref = global_claim_ref(ident)
        self.refs[ref] = {"ref": ref, "object": {"sha": self.current, "type": "commit"}}

    def reserve(self, *, task_id, owner_pc, verified_main_sha):
        def create(path, ref, sha):
            self.posts.append((task_id, owner_pc, sha))
            if task_id == self.competing_task:
                self.original(task_id)
            if ref in self.refs:
                raise ContinuityHold("GLOBAL_CLAIM_EXISTS_NO_REPLAY")
            if self.fail_after_post:
                raise subprocess.TimeoutExpired("injected claim POST", 1)
            self.original(task_id)
            if self.advance_after_post:
                self.current = "b" * 40
            return self.refs[ref]

        return reserve_task(task_id=task_id, owner_pc=owner_pc, verified_main_sha=verified_main_sha,
                            creator=create, reader=lambda _: self.refs[global_claim_ref(task_id)],
                            main_reader=lambda: self.current)


def choose_lane(env, lane):
    if lane == "catalog":
        path, rows = catalog(env)
        commit(env, "Review catalog and original test specimens")
        return lambda: select(env, path), [row["job_id"] for row in rows]
    return lambda: call(env), [row["id"] for row in requirements(env)]


@pytest.mark.parametrize("lane", ["catalog", "derived"])
@pytest.mark.parametrize("prior", ["remote", "local_orphan"])
def test_existing_claim_holds_only_original_identity(env, monkeypatch, lane, prior):
    run, ids = choose_lane(env, lane)
    server = ClaimServer(env, monkeypatch)
    if prior == "remote":
        server.original(ids[0])
    else:
        (env["backlog"] / "state" / ids[0]).mkdir()
    # A longer matching ref is a different task, not this job's claim.
    server.original(ids[1] + "_other")

    result = run()

    kind = "GLOBAL" if prior == "remote" else "LOCAL"
    assert result["held_source_claims"] == {ids[0]: f"ORIGINAL_{kind}_CLAIM_RECONCILIATION_REQUIRED"}
    assert result["job"] == ids[1]
    assert server.posts == [(ids[1], "ZENBOOK", server.current)]
    assert global_claim_ref(ids[1]) in server.refs
    assert not (env["backlog"] / "inbox" / (ids[0] + ".json")).exists()
    assert result["model_sends"] == 0


@pytest.mark.parametrize("lane", ["catalog", "derived"])
@pytest.mark.parametrize("phase", ["before_post", "after_post", "before_inbox"])
def test_stale_main_never_stages_manifest(env, monkeypatch, lane, phase):
    run, ids = choose_lane(env, lane)
    server = ClaimServer(env, monkeypatch)
    server.drift_on_main_read = {"before_post": 2, "after_post": None, "before_inbox": 3}[phase]
    server.advance_after_post = phase == "after_post"

    with pytest.raises(ValueError, match="MAIN_CHANGED"):
        run()

    if phase == "before_post":
        assert not server.posts
        assert_no_job(env)
    else:
        assert [post[0] for post in server.posts] == [ids[0]]
        assert server.refs[global_claim_ref(ids[0])]["object"]["sha"] != server.current
        assert not list((env["backlog"] / "inbox").iterdir())


def test_uncertain_create_intent_is_preserved_when_no_ref_is_yet_visible(env, monkeypatch):
    run, ids = choose_lane(env, "catalog")
    server = ClaimServer(env, monkeypatch)
    server.fail_after_post = True
    with pytest.raises(subprocess.TimeoutExpired):
        run()
    assert not server.refs
    assert not list((env["backlog"] / "inbox").iterdir())
    attempt = env["backlog"] / "state" / (ids[0] + "_github_global_claim_attempt.json")
    original = attempt.read_bytes()
    server.fail_after_post = False

    result = run()

    assert result["job"] == ids[1]
    assert [post[0] for post in server.posts] == ids[:2]
    assert attempt.read_bytes() == original


def test_competing_pc_wins_after_absence_read_and_loser_cannot_stage(env, monkeypatch):
    run, ids = choose_lane(env, "derived")
    server = ClaimServer(env, monkeypatch)
    server.competing_task = ids[0]

    with pytest.raises(ContinuityHold, match="GLOBAL_CLAIM_EXISTS_NO_REPLAY"):
        run()

    assert not list((env["backlog"] / "inbox").iterdir())
    assert not (env["backlog"] / "derived_requirements_v1").exists()
    assert global_claim_ref(ids[0]) in server.refs
    assert run()["job"] == ids[1]
    assert [post[0] for post in server.posts] == ids[:2]


def test_conflicting_computername_cannot_claim(env, monkeypatch):
    run, _ = choose_lane(env, "catalog")
    server = ClaimServer(env, monkeypatch)
    monkeypatch.setenv("COMPUTERNAME", "YOGA6")
    with pytest.raises(ValueError, match="identity missing or conflicting"):
        run()
    assert not server.posts
    assert_no_job(env)


@pytest.mark.parametrize("fault", ["stale_main", "different_backlog", "missing_ref", "missing_receipt"])
def test_worker_first_send_holds_without_original_current_claim(env, monkeypatch, fault):
    run, ids = choose_lane(env, "catalog")
    server = ClaimServer(env, monkeypatch)
    assert run()["job"] == ids[0]
    root = env["backlog"]
    file = root / "inbox" / (ids[0] + ".json")
    if fault == "stale_main":
        server.current = "b" * 40
    if fault == "different_backlog":
        root = root.with_name("copied_backlog")
        shutil.copytree(env["backlog"], root)
        file = root / "inbox" / file.name
    if fault == "missing_ref":
        server.refs.clear()
    if fault == "missing_receipt":
        (root / "state" / (ids[0] + "_github_global_claim.json")).unlink()
    with pytest.raises(ValueError, match="claim|job evidence"):
        author.step(root=root, job_path=file, sender=lambda _: pytest.fail("unexpected Send"))
    assert not (root / "state" / ids[0] / "coding_state.json").exists()


def test_worker_uncertain_send_restarts_without_second_send(env, monkeypatch):
    run, ids = choose_lane(env, "derived")
    server = ClaimServer(env, monkeypatch)
    assert run()["job"] == ids[0]
    root = env["backlog"]
    file = root / "inbox" / (ids[0] + ".json")
    sends = []

    def uncertain(prompt):
        sends.append(prompt)
        raise TimeoutError("provider outcome uncertain")

    with pytest.raises(TimeoutError):
        author.step(root=root, job_path=file, sender=uncertain)
    server.current = "b" * 40
    assert author.step(root=root, job_path=file, sender=uncertain)["status"] == "PROVIDER_SEND_UNCERTAIN_NO_REPLAY"
    assert len(sends) == len(server.posts) == 1
